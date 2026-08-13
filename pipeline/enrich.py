"""Step 5 — repair glosses with an LLM, and fill the handful of missing examples.

Wiktionary's first sense is often the archaic or literal one, which makes for
useless cards: `doctora` comes out as "doctor's wife", `gafa` as "grapple",
`mama` as "mamma, breast". A few hundred glosses are also far too long to read on
a flashcard ("problem, issue, challenge (a difficulty or obstacle that has to
be...)").

So each word gets one grounded call: here are Wiktionary's candidate senses and a
real sentence using the word, pick the dominant modern meaning and state it in a
few words. Selecting from candidates rather than free-writing keeps the model
anchored to the dictionary instead of inventing meanings.

The API key is read from pipeline/.env and never leaves this machine. This is a
build step; the shipped app makes no network calls at all.

Reads:  data/interim/examples.json
Writes: data/interim/enriched.json  (+ resumable cache at data/interim/enrich_cache.jsonl)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from tqdm import tqdm

from common import INTERIM, ROOT, append_jsonl, read_json, read_jsonl, write_json

load_dotenv(ROOT / ".env")

CACHE = INTERIM / "enrich_cache.jsonl"

# Preference order, best first. Matched as prefixes against whatever the account
# actually exposes, so this degrades gracefully as model names change rather than
# hard-failing on a name that no longer exists.
MODEL_PREFERENCE = [
    "gpt-5.2", "gpt-5.1", "gpt-5-", "gpt-5",
    "gpt-4.1", "gpt-4o", "gpt-4-turbo", "gpt-4",
]

SYSTEM = """You write flashcards for an English speaker learning Spanish.

You are given a Spanish word, its part of speech, the candidate senses Wiktionary
lists for it, and real sentences using it.

Return JSON with these keys:
  "gloss":  the dominant, everyday modern meaning, in English. Keep it under 40
            characters. Prefer choosing from the candidate senses; only write your
            own if every candidate is archaic, wrong, or absurdly narrow. For verbs
            use the "to X" form. Give one or two near-synonyms at most, comma
            separated. No parentheses, no usage notes, no examples.
  "changed": true if your gloss differs in meaning from the first candidate,
            false if you simply kept or shortened it.
  "examples": [] normally. ONLY if asked to supply examples, return 2-3 objects
            {"es": "...", "en": "..."} using natural everyday Spanish, 5-12 words,
            each using the target word.

Respond with JSON only."""


MAX_GLOSS = 60

# A few Spanish verbs have no natural "to X" English equivalent — `soler` is best
# glossed "used to, usually" — so they are exempt from the infinitive check.
VERBLESS_OK = {"soler", "haber", "hay"}


def gloss_fits_pos(gloss: str, pos: str, lemma: str) -> bool:
    """Reject a repair whose grammatical shape contradicts the word's POS.

    The model occasionally glosses a noun with the meaning of a phrase the noun
    appears in: `cabo` (end, cape, corporal) came back as "to carry out, do",
    which is what `llevar a cabo` means. The word is still a noun, and an
    infinitive gloss on a noun card is simply wrong.
    """
    infinitive = gloss.lower().startswith("to ")
    if pos == "VERB":
        return infinitive or lemma in VERBLESS_OK
    return not infinitive


def shorten(gloss: str) -> str:
    """Trim a Wiktionary gloss to card length by dropping its parenthetical."""
    head = gloss.split("(")[0].strip().rstrip(",;")
    return (head or gloss)[:MAX_GLOSS]


def build_prompt(w: dict, need_examples: bool) -> str:
    cands = [w["gloss"], *w.get("other_glosses", [])]
    lines = [
        f"Spanish word: {w['lemma']}",
        f"Part of speech: {w['pos'].lower()}" + (f" ({w['gender']})" if w.get("gender") else ""),
        f"Also appears as: {', '.join(w['forms'][:6])}",
        "Wiktionary candidate senses:",
    ]
    lines += [f"  {i + 1}. {g}" for i, g in enumerate(cands)]
    if w.get("examples"):
        lines.append("Real sentences using it:")
        lines += [f"  - {ex['es']}" for ex in w["examples"][:2]]
    if need_examples:
        lines.append("No example sentences were found for this word. "
                     "Supply 2-3 in the \"examples\" field.")
    return "\n".join(lines)


def pick_model(client) -> str:
    """Ask the account what it can actually use, rather than hardcoding a name."""
    try:
        available = sorted(m.id for m in client.models.list())
    except Exception as e:
        print(f"! could not list models ({e}); falling back to gpt-4o-mini", file=sys.stderr)
        return "gpt-4o-mini"
    for pref in MODEL_PREFERENCE:
        matches = [m for m in available if m.startswith(pref) and "audio" not in m
                   and "realtime" not in m and "image" not in m]
        if matches:
            # Shortest match is the plain model rather than a dated snapshot.
            return sorted(matches, key=len)[0]
    print(f"! no preferred model found among {len(available)} available; "
          f"using the first one", file=sys.stderr)
    return available[0]


async def enrich_one(client, model: str, w: dict, sem: asyncio.Semaphore,
                     bar: tqdm) -> dict | None:
    need_examples = not w.get("examples")
    async with sem:
        for attempt in range(4):
            try:
                resp = await client.chat.completions.create(
                    model=model,
                    messages=[
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": build_prompt(w, need_examples)},
                    ],
                    response_format={"type": "json_object"},
                )
                data = json.loads(resp.choices[0].message.content)
                out = {
                    "lemma": w["lemma"],
                    "model": model,
                    "gloss": str(data.get("gloss", "")).strip(),
                    "changed": bool(data.get("changed")),
                    "examples": data.get("examples") or [],
                }
                if not out["gloss"]:
                    raise ValueError("empty gloss")
                append_jsonl(CACHE, out)
                bar.update(1)
                return out
            except Exception as e:
                if attempt == 3:
                    print(f"\n! {w['lemma']} failed after 4 tries: {e}", file=sys.stderr)
                    bar.update(1)
                    return None
                await asyncio.sleep(2 ** attempt)
    return None


async def run(words: list[dict], model: str, concurrency: int, base_url: str | None,
              api_key: str) -> dict[str, dict]:
    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=api_key, base_url=base_url)
    sem = asyncio.Semaphore(concurrency)
    with tqdm(total=len(words), desc="enriching", unit="w") as bar:
        results = await asyncio.gather(
            *(enrich_one(client, model, w, sem, bar) for w in words)
        )
    return {r["lemma"]: r for r in results if r}


def main() -> int:
    ap = argparse.ArgumentParser(description="LLM gloss repair + example gap-fill")
    ap.add_argument("--provider", choices=["openai", "ollama"], default="openai")
    ap.add_argument("--model", help="override model selection")
    ap.add_argument("--concurrency", type=int, default=15)
    ap.add_argument("--limit", type=int, default=0, help="only process N words (for testing)")
    ap.add_argument("--force", action="store_true", help="ignore the cache and redo everything")
    ap.add_argument("--any-cache", action="store_true",
                    help="reuse cached rows regardless of which model produced them")
    args = ap.parse_args()

    src = INTERIM / "examples.json"
    if not src.exists():
        print(f"missing {src} — run examples.py first", file=sys.stderr)
        return 1
    words = read_json(src)

    if args.provider == "ollama":
        base_url, api_key = "http://localhost:11434/v1", "ollama"
        model = args.model or "hermes3:8b"
        concurrency = min(args.concurrency, 4)  # 8 GB VRAM, one model resident
    else:
        base_url, api_key = None, os.environ.get("OPENAI_API_KEY", "")
        if not api_key:
            print("OPENAI_API_KEY is not set.\n"
                  f"  cp {ROOT}/.env.example {ROOT}/.env  and put your key in it,\n"
                  "  or run with --provider ollama to use the local model instead.",
                  file=sys.stderr)
            return 1
        from openai import OpenAI
        model = args.model or pick_model(OpenAI(api_key=api_key))
        concurrency = args.concurrency

    if args.force:
        CACHE.unlink(missing_ok=True)

    # Cache rows record which model wrote them. Without this, a cheap local test
    # run would silently satisfy a later production run against a better model.
    all_cached = list(read_jsonl(CACHE))
    cached = {r["lemma"]: r for r in all_cached
              if args.any_cache or r.get("model") == model}
    stale = len(all_cached) - len(cached)
    if stale:
        print(f"ignoring {stale:,} cached rows from a different model "
              f"(--any-cache to reuse them)")

    todo = [w for w in words if w["lemma"] not in cached]
    if args.limit:
        todo = todo[: args.limit]

    print(f"provider={args.provider} model={model} concurrency={concurrency}")
    print(f"{len(cached):,} cached, {len(todo):,} to do")

    if todo:
        fresh = asyncio.run(run(todo, model, concurrency, base_url, api_key))
        cached.update(fresh)

    out, repaired, filled, rejected = [], [], 0, []
    for w in words:
        r = cached.get(w["lemma"])
        if not r:
            out.append(w)  # keep the Wiktionary gloss if the call failed
            continue
        if not gloss_fits_pos(r["gloss"], w["pos"], w["lemma"]):
            rejected.append((w["lemma"], w["pos"], r["gloss"]))
            out.append({**w, "gloss": shorten(w["gloss"]), "gloss_wikt": w["gloss"]})
            continue
        if r["changed"] and r["gloss"].lower() != w["gloss"].lower():
            repaired.append((w["lemma"], w["gloss"], r["gloss"]))
        examples = w["examples"]
        if not examples and r["examples"]:
            examples = [{"es": e.get("es", ""), "en": e.get("en", ""), "src": "llm"}
                        for e in r["examples"] if e.get("es") and e.get("en")]
            filled += 1
        out.append({**w, "gloss": r["gloss"], "gloss_wikt": w["gloss"], "examples": examples})

    write_json(INTERIM / "enriched.json", out)
    print(f"\n{len(repaired):,} glosses changed meaning, {filled:,} words got generated examples")
    if rejected:
        print(f"{len(rejected):,} repairs rejected as contradicting the word's POS "
              f"(kept Wiktionary instead):")
        for lemma, pos, gloss in rejected[:8]:
            print(f"  {lemma:<16} {pos:<5} {gloss!r}")
    print("\nBiggest repairs:")
    for lemma, old, new in sorted(repaired, key=lambda r: -len(r[1]))[:12]:
        print(f"  {lemma:<16} {old[:52]!r}\n{'':<18}-> {new!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
