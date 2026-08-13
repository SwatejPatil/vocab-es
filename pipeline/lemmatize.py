"""Step 2 — collapse inflected surface forms to lemmas and filter to content words.

The raw frequency list treats `tengo`, `tienes`, `tuve`, `tendria` as four
separate entries. They are one word to learn. Same for `bonito/bonita/bonitos`.
Without this step a "top 2000 words" deck is really ~700 words wearing costumes.

We also drop function words (de, que, no, la, se...) by part of speech. A card
saying "de = of/from" teaches nothing and clogs the deck.

Output: data/interim/lemmas.json
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict

import spacy
from tqdm import tqdm

from common import INTERIM, RAW, write_json

MODEL = "es_core_news_sm"

# Content words only. Everything else (DET, ADP, PRON, CONJ, AUX, PROPN, NUM...)
# is either a function word or a name, neither of which belongs in a vocab deck.
KEEP_POS = {"NOUN", "VERB", "ADJ", "ADV"}

# Letters only, including Spanish diacritics. Kills numbers, punctuation, and the
# subtitle artefacts that litter the raw list.
WORD_RE = re.compile(r"^[a-záéíóúüñ]+$")

# spaCy tags these as content words often enough to be a nuisance, but they are
# function words in practice and every learner has them from day one.
STOP_LEMMAS = {
    "ser", "estar", "haber", "tener", "hacer", "ir", "poder", "querer", "deber",
    "no", "si", "sí", "más", "muy", "ya", "aquí", "allí", "ahí", "así", "bien",
    "todo", "todos", "toda", "todas", "otro", "otra", "mismo", "tan", "solo",
    "sólo", "también", "tampoco", "siempre", "nunca", "entonces", "cuando",
    "donde", "como", "porque", "pero", "aunque", "mientras", "menos", "algo",
    "nada", "alguien", "nadie", "cada", "mucho", "poco", "tanto", "cosa",
}


def load_frequencies(path) -> list[tuple[str, int]]:
    """Parse `word count` lines, preserving order (already frequency-ranked)."""
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) != 2:
            continue
        word, count = parts
        if not WORD_RE.match(word) or len(word) < 2:
            continue
        try:
            out.append((word, int(count)))
        except ValueError:
            continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Lemmatize + POS-filter the frequency list")
    ap.add_argument("--start", type=int, default=50,
                    help="skip this many top content lemmas (default 50: ser/estar/"
                         "tener/hacer etc. that any learner already has)")
    # Single-word lemmatization guesses without sentence context, so this list
    # still contains junk (`va` from `vas`, function words mis-tagged as nouns).
    # define.py validates every candidate against Wiktionary and takes the first
    # N survivors, so emit the whole ranked list here rather than guessing at a
    # buffer size.
    ap.add_argument("--count", type=int, default=0,
                    help="how many lemmas to keep (0 = all; define.py does the trimming)")
    ap.add_argument("--limit-input", type=int, default=0,
                    help="only process the top N raw entries (0 = all 50k)")
    args = ap.parse_args()

    src = RAW / "es_50k.txt"
    if not src.exists():
        print(f"missing {src} — run fetch.py first", file=sys.stderr)
        return 1

    freqs = load_frequencies(src)
    if args.limit_input:
        freqs = freqs[: args.limit_input]
    print(f"Loaded {len(freqs):,} usable surface forms from es_50k.txt")

    print(f"Loading {MODEL} ...")
    # parser and NER contribute nothing to lemma/POS on single-word docs.
    nlp = spacy.load(MODEL, exclude=["parser", "ner"])

    words = [w for w, _ in freqs]
    counts = dict(freqs)

    # (lemma, pos) -> summed frequency, plus the surface forms that collapsed into it
    agg: dict[tuple[str, str], int] = defaultdict(int)
    forms: dict[tuple[str, str], list[str]] = defaultdict(list)

    docs = nlp.pipe(words, batch_size=1000)
    for word, doc in tqdm(zip(words, docs), total=len(words), desc="lemmatizing", unit="w"):
        if len(doc) == 0:
            continue
        tok = doc[0]
        pos = tok.pos_
        if pos not in KEEP_POS:
            continue
        lemma = tok.lemma_.lower().strip()
        if not WORD_RE.match(lemma) or len(lemma) < 2:
            continue
        if lemma in STOP_LEMMAS:
            continue
        key = (lemma, pos)
        agg[key] += counts[word]
        forms[key].append(word)

    # One lemma can surface under two POS (`bajo` NOUN vs ADJ). Keep the dominant
    # reading only — one card per word, per the no-polysemy-cramming rule.
    best: dict[str, tuple[str, int]] = {}
    for (lemma, pos), freq in agg.items():
        if lemma not in best or freq > best[lemma][1]:
            best[lemma] = (pos, freq)

    ranked = sorted(best.items(), key=lambda kv: kv[1][1], reverse=True)
    print(f"Collapsed to {len(ranked):,} distinct content lemmas")

    if args.start:
        skipped = [w for w, _ in ranked[: args.start]]
        print(f"\nSkipping the top {args.start} as already-known:")
        print("  " + ", ".join(skipped))

    if args.count:
        window = ranked[args.start : args.start + args.count]
        if len(window) < args.count:
            print(f"\n! only {len(window):,} lemmas available after --start {args.start}",
                  file=sys.stderr)
    else:
        window = ranked[args.start :]

    out = []
    for i, (lemma, (pos, freq)) in enumerate(window):
        surface = sorted(set(forms[(lemma, pos)]), key=lambda w: -counts[w])
        out.append({
            "lemma": lemma,
            "pos": pos,
            "freq": freq,
            "rank": i + 1,
            "forms": surface[:8],
        })

    dest = INTERIM / "lemmas.json"
    write_json(dest, out)
    print(f"\nWrote {len(out):,} lemmas -> {dest}")

    print("\nSample (first 15):")
    for w in out[:15]:
        print(f"  {w['rank']:4d}  {w['lemma']:<16} {w['pos']:<5} "
              f"freq={w['freq']:>9,}  forms={', '.join(w['forms'][:5])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
