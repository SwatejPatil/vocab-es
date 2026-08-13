"""Step 4 — attach real example sentences from Tatoeba.

Corpus sentences written by native speakers beat generated ones, so Tatoeba gets
first pass at every word. Whatever it can't cover, enrich.py fills with an LLM.

Matching is done on surface forms, not lemmas: a sentence teaches `seguir` just
as well when it contains `sigue`. Step 2 already collected the forms that
collapsed into each lemma, so we reuse them as the index keys.

Reads:  data/interim/defined.json, data/raw/{spa_sentences,eng_sentences,spa-eng_links}.tsv.bz2
Writes: data/interim/examples.json
"""

from __future__ import annotations

import argparse
import bz2
import re
import sys
from collections import defaultdict

from tqdm import tqdm

from common import INTERIM, RAW, read_json, write_json

TOKEN_RE = re.compile(r"[a-záéíóúüñ]+")

# Sentences short enough to read on a phone, long enough to carry context.
MIN_WORDS = 4
MAX_WORDS = 14


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text.lower())


def load_links(path) -> dict[int, int]:
    """spa sentence id -> eng sentence id (first translation wins)."""
    links: dict[int, int] = {}
    with bz2.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) != 2:
                continue
            try:
                spa_id, eng_id = int(parts[0]), int(parts[1])
            except ValueError:
                continue
            links.setdefault(spa_id, eng_id)
    return links


def load_eng(path, wanted: set[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    with bz2.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            try:
                sid = int(parts[0])
            except ValueError:
                continue
            if sid in wanted:
                out[sid] = parts[2]
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Attach Tatoeba example sentences")
    ap.add_argument("--per-word", type=int, default=3, help="max examples to keep per word")
    args = ap.parse_args()

    defined_path = INTERIM / "defined.json"
    if not defined_path.exists():
        print(f"missing {defined_path} — run define.py first", file=sys.stderr)
        return 1

    words = read_json(defined_path)
    print(f"{len(words):,} words needing examples")

    # surface form -> indices into `words`. A form can point at more than one word.
    index: dict[str, list[int]] = defaultdict(list)
    for i, w in enumerate(words):
        for form in {w["lemma"], *w["forms"]}:
            index[form].append(i)
    print(f"Indexed {len(index):,} surface forms")

    print("Loading spa->eng links ...")
    links = load_links(RAW / "spa-eng_links.tsv.bz2")
    print(f"  {len(links):,} translated Spanish sentences")

    # Candidate sentences per word, kept with their length so we can prefer short ones.
    hits: dict[int, list[tuple[int, int, str]]] = defaultdict(list)

    print("Scanning Spanish sentences ...")
    with bz2.open(RAW / "spa_sentences.tsv.bz2", "rt", encoding="utf-8") as fh:
        for line in tqdm(fh, desc="sentences", unit=" lines"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3:
                continue
            try:
                sid = int(parts[0])
            except ValueError:
                continue
            # No English translation means no usable card.
            if sid not in links:
                continue
            text = parts[2]
            toks = tokens(text)
            if not (MIN_WORDS <= len(toks) <= MAX_WORDS):
                continue
            # A sentence can be an example for several words at once.
            for tok in set(toks):
                for wi in index.get(tok, ()):
                    if len(hits[wi]) < 40:
                        hits[wi].append((len(toks), sid, text))

    needed_eng = {links[sid] for cands in hits.values() for _, sid, _ in cands}
    print(f"Loading {len(needed_eng):,} English translations ...")
    eng = load_eng(RAW / "eng_sentences.tsv.bz2", needed_eng)

    out = []
    covered = 0
    for i, w in enumerate(words):
        lemma = w["lemma"]

        def priority(cand: tuple[int, int, str]) -> tuple[int, int]:
            """Exact lemma first, then shortest.

            Surface-form matching cannot tell homographs apart: `comas` is both
            the plural of `coma` (comma) and a form of `comer` (to eat), so
            "No comas como cerdo" was being served as the example for `coma`.
            Preferring sentences that contain the lemma itself resolves most of
            these in favour of the right word.
            """
            length, _, text = cand
            return (0 if lemma in tokens(text) else 1, length)

        cands = sorted(hits.get(i, []), key=priority)
        examples = []
        for _, sid, text in cands:
            en = eng.get(links[sid])
            if not en:
                continue
            examples.append({"es": text, "en": en, "src": "tatoeba"})
            if len(examples) >= args.per_word:
                break
        if examples:
            covered += 1
        out.append({**w, "examples": examples})

    write_json(INTERIM / "examples.json", out)

    full = sum(1 for w in out if len(w["examples"]) >= args.per_word)
    print(f"\nTatoeba coverage:")
    print(f"  {covered:,}/{len(out):,} words have at least one example "
          f"({100 * covered / len(out):.1f}%)")
    print(f"  {full:,} have the full {args.per_word} "
          f"({100 * full / len(out):.1f}%)")
    print(f"  {len(out) - covered:,} have none — enrich.py will fill these")

    print("\nSample:")
    for w in out[:3]:
        print(f"  {w['lemma']} ({w['gloss'][:30]})")
        for ex in w["examples"][:2]:
            print(f"     ES: {ex['es']}")
            print(f"     EN: {ex['en']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
