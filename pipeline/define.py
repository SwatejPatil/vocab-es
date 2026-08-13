"""Step 3 — attach Wiktionary definitions, and use them to validate the lemma list.

This step does double duty. Obviously it joins English glosses onto each Spanish
lemma. Less obviously it is the quality gate for step 2: spaCy lemmatizes bare
words without sentence context, so its output contains artefacts (`va` guessed
from `vas`, truncations like `quier`, function words mis-tagged as nouns).

Wiktionary catches all of those, because it tags inflected forms `form-of` with
a gloss like "third-person singular present indicative of ir". Anything whose
only senses are form-of is not a word to learn, and anything absent from
Wiktionary entirely was never a word at all. We walk the ranked candidate list
and take the first --target survivors.

Reads:  data/interim/lemmas.json, data/raw/kaikki-es.jsonl (~978 MB, streamed)
Writes: data/interim/defined.json
"""

from __future__ import annotations

import argparse
import json
import sys

from tqdm import tqdm

from common import INTERIM, RAW, read_json, write_json

# spaCy's universal POS tags -> the pos strings kaikki uses.
POS_MAP = {"NOUN": "noun", "VERB": "verb", "ADJ": "adj", "ADV": "adv"}

# Wiktionary POS values that are never worth a vocab card, even if spaCy
# disagreed. Keeps determiners and pronouns out of the deck.
BAD_POS = {"det", "pron", "prep", "conj", "article", "contraction", "num",
           "character", "symbol", "prefix", "suffix", "name"}

GENDER_TAGS = {"masculine": "m", "feminine": "f"}


# Tags marking a sense as a pointer at some other headword rather than a meaning.
# `form-of` covers inflections (va -> ir). `alt-of` covers spelling redirects,
# which read as ordinary definitions and otherwise sail through: `ay` is an
# obsolete spelling of `hay`, `guión` was deprecated in favour of `guion` in 2010.
# Neither is a word to put on a card.
REDIRECT_TAGS = {"form-of", "inflection-of", "alt-of"}


def is_form_of(sense: dict) -> bool:
    return bool(REDIRECT_TAGS & set(sense.get("tags") or []))


def first_gloss(sense: dict) -> str | None:
    glosses = sense.get("glosses") or []
    return glosses[0].strip() if glosses else None


def scan_kaikki(path, wanted: set[str]) -> dict[str, list[dict]]:
    """Stream the dictionary once, keeping only entries for words we care about.

    The file is ~978 MB and has an entry per conjugated form, so it is read line
    by line and never held in memory whole.
    """
    found: dict[str, list[dict]] = {}
    size = path.stat().st_size
    with path.open(encoding="utf-8") as fh, tqdm(
        total=size, unit="B", unit_scale=True, desc="scanning wiktionary"
    ) as bar:
        for line in fh:
            bar.update(len(line.encode("utf-8")))
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            word = d.get("word")
            if word not in wanted:
                continue
            found.setdefault(word, []).append({
                "pos": d.get("pos"),
                "senses": d.get("senses") or [],
            })
    return found


def pick_entry(entries: list[dict], want_pos: str | None, lax: bool = False) -> dict | None:
    """Find the entry whose part of speech matches what spaCy tagged.

    The POS match is the second half of the quality gate, and it has to be strict.
    `va` was tagged NOUN by spaCy (from the surface form `vas`); its verb entry is
    correctly rejected as form-of, but Wiktionary also carries an unrelated
    interjection `va` = "okay", and a lax fallback would happily serve that as a
    top-5 vocab card. Same story for `tal` (NOUN per spaCy, adj/pron in Wiktionary).

    If spaCy's POS finds no matching entry, the tag was probably wrong about the
    word too, so we drop it. There are ~30k candidates competing for 2k slots, so
    throwing away the ambiguous ones costs nothing.
    """
    usable = []
    for e in entries:
        if e["pos"] in BAD_POS:
            continue
        # An entry whose every sense is form-of describes an inflection, not a word.
        if all(is_form_of(s) for s in e["senses"]):
            continue
        if any(first_gloss(s) for s in e["senses"] if not is_form_of(s)):
            usable.append(e)
    if not usable:
        return None
    if want_pos:
        for e in usable:
            if e["pos"] == want_pos:
                return e
        if not lax:
            return None
    return usable[0]


def extract(entry: dict) -> tuple[str, list[str], str | None]:
    """Return (dominant gloss, other glosses, gender)."""
    glosses: list[str] = []
    gender = None
    for s in entry["senses"]:
        if is_form_of(s):
            continue
        g = first_gloss(s)
        if g and g not in glosses:
            glosses.append(g)
        if gender is None:
            for t in s.get("tags") or []:
                if t in GENDER_TAGS:
                    gender = GENDER_TAGS[t]
                    break
    # Dominant sense only. `tomar` = take/drink/have goes on one card as "to take",
    # not as three senses crammed together.
    return glosses[0], glosses[1:4], gender


def main() -> int:
    ap = argparse.ArgumentParser(description="Join Wiktionary definitions + validate lemmas")
    ap.add_argument("--target", type=int, default=2000, help="how many validated words to keep")
    ap.add_argument("--lax-pos", action="store_true",
                    help="accept a Wiktionary entry even when its POS disagrees with spaCy "
                         "(looser, lets through things like `va` = okay)")
    args = ap.parse_args()

    lemma_path = INTERIM / "lemmas.json"
    kaikki_path = RAW / "kaikki-es.jsonl"
    for p in (lemma_path, kaikki_path):
        if not p.exists():
            print(f"missing {p} — run the earlier steps first", file=sys.stderr)
            return 1

    candidates = read_json(lemma_path)
    print(f"{len(candidates):,} candidate lemmas from step 2")

    wanted = {c["lemma"] for c in candidates}
    found = scan_kaikki(kaikki_path, wanted)
    print(f"Wiktionary has entries for {len(found):,} of them")

    out = []
    dropped = {"absent": [], "form_only": []}

    for c in candidates:
        if len(out) >= args.target:
            break
        entries = found.get(c["lemma"])
        if not entries:
            dropped["absent"].append(c["lemma"])
            continue
        entry = pick_entry(entries, POS_MAP.get(c["pos"]), lax=args.lax_pos)
        if entry is None:
            dropped["form_only"].append(c["lemma"])
            continue
        gloss, others, gender = extract(entry)
        out.append({
            **c,
            "pos_wikt": entry["pos"],
            "gloss": gloss,
            "other_glosses": others,
            "gender": gender,
        })

    scanned = candidates.index(next(c for c in candidates if c["lemma"] == out[-1]["lemma"])) + 1
    print(f"\nKept {len(out):,} validated words "
          f"(walked {scanned:,} candidates to get there)")
    print(f"  dropped {len(dropped['absent']):,} not in Wiktionary: "
          f"{', '.join(dropped['absent'][:12])}")
    print(f"  dropped {len(dropped['form_only']):,} inflected forms / function words: "
          f"{', '.join(dropped['form_only'][:12])}")

    dest = INTERIM / "defined.json"
    write_json(dest, out)
    print(f"\nWrote -> {dest}")

    print("\nSample (first 15):")
    for w in out[:15]:
        g = f" [{w['gender']}]" if w["gender"] else ""
        print(f"  {w['rank']:4d}  {w['lemma']:<16}{g:<4} {w['pos']:<5} {w['gloss'][:58]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
