"""Step 6 — assemble words.json for the app, and refuse to ship a broken deck.

This is the only point where the pipeline hands anything to the app. Everything
upstream stays in data/. The output is deliberately small and dumb: the app does
no processing at runtime beyond reading it.

meta.json carries a build date and a stable deck id. When you rebuild with more
words later, the app uses it to merge new cards into your existing IndexedDB
progress instead of clobbering the scheduling state — which is the part that
actually took time to earn.

Reads:  data/interim/enriched.json (falls back to examples.json if enrich was skipped)
Writes: ../public/words.json, ../public/meta.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date

from common import APP_PUBLIC, INTERIM, read_json, write_json

MAX_GLOSS = 60


def validate(words: list[dict]) -> tuple[list[str], list[str]]:
    """Return (fatal errors, warnings). Fatal means the deck does not ship."""
    errors, warnings = [], []
    seen: set[str] = set()

    for w in words:
        lemma = w.get("lemma", "<missing>")
        if not w.get("lemma"):
            errors.append("entry with no lemma")
        if lemma in seen:
            errors.append(f"{lemma}: duplicate entry")
        seen.add(lemma)
        if not w.get("gloss"):
            errors.append(f"{lemma}: no definition")
        if not w.get("examples"):
            errors.append(f"{lemma}: no example sentences")
        for ex in w.get("examples", []):
            if not ex.get("es") or not ex.get("en"):
                errors.append(f"{lemma}: example missing a side")
        if len(w.get("gloss", "")) > MAX_GLOSS:
            warnings.append(f"{lemma}: gloss is {len(w['gloss'])} chars — long for a card")
    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="Build words.json for the app")
    ap.add_argument("--allow-incomplete", action="store_true",
                    help="ship even if validation finds fatal problems")
    args = ap.parse_args()

    src = INTERIM / "enriched.json"
    if not src.exists():
        src = INTERIM / "examples.json"
        print(f"! enriched.json not found, falling back to {src.name} "
              f"(glosses will be raw Wiktionary)", file=sys.stderr)
    if not src.exists():
        print("no input found — run the pipeline steps first", file=sys.stderr)
        return 1

    words = read_json(src)
    print(f"Assembling {len(words):,} words from {src.name}")

    errors, warnings = validate(words)
    if warnings:
        print(f"\n{len(warnings)} warnings (shipping anyway):")
        for w in warnings[:8]:
            print(f"  - {w}")
        if len(warnings) > 8:
            print(f"  ... and {len(warnings) - 8} more")
    if errors:
        print(f"\n{len(errors)} FATAL problems:", file=sys.stderr)
        for e in errors[:15]:
            print(f"  - {e}", file=sys.stderr)
        if len(errors) > 15:
            print(f"  ... and {len(errors) - 15} more", file=sys.stderr)
        if not args.allow_incomplete:
            print("\nRefusing to build. Fix these or pass --allow-incomplete.",
                  file=sys.stderr)
            return 1

    # Trim to what the app actually renders. Frequency rank stays because it is
    # the introduction order; everything else is dead weight on a phone.
    deck = []
    for i, w in enumerate(words):
        deck.append({
            "id": w["lemma"],
            "es": w["lemma"],
            "en": w["gloss"],
            "pos": w["pos"].lower(),
            "gender": w.get("gender"),
            "rank": i + 1,
            "examples": [{"es": e["es"], "en": e["en"]} for e in w["examples"][:3]],
        })

    APP_PUBLIC.mkdir(parents=True, exist_ok=True)
    words_path = APP_PUBLIC / "words.json"
    # Compact: this file is downloaded once over a phone connection.
    words_path.write_text(json.dumps(deck, ensure_ascii=False, separators=(",", ":")),
                          encoding="utf-8")

    digest = hashlib.sha256(words_path.read_bytes()).hexdigest()[:12]
    write_json(APP_PUBLIC / "meta.json", {
        "deckId": "es-frequency",
        "built": date.today().isoformat(),
        "count": len(deck),
        "checksum": digest,
        "sources": ["hermitdave/FrequencyWords", "kaikki.org (Wiktionary)", "Tatoeba"],
    })

    size = words_path.stat().st_size
    llm_examples = sum(1 for w in words for e in w["examples"] if e.get("src") == "llm")
    print(f"\nWrote {words_path}")
    print(f"  {len(deck):,} cards, {size:,} bytes ({size / 1024 / 1024:.2f} MB)")
    print(f"  {sum(len(d['examples']) for d in deck):,} example sentences "
          f"({llm_examples:,} generated, rest from Tatoeba)")
    print(f"  checksum {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
