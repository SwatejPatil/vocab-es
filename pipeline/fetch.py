"""Step 1 — download the raw source corpora.

Everything is cached to data/raw/ and skipped if already present, so re-running
the pipeline costs nothing. Besides examples.py, this is the only step that
touches the network — and none of it ships to the app.
"""

from __future__ import annotations

import argparse
import sys

import httpx

from common import RAW

SOURCES = {
    # Subtitle-derived frequency list, 50k entries, "word count" per line. ~900 KB
    "es_50k.txt": "https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/es/es_50k.txt",
    # Tatoeba, per-language exports. The global links.tar.bz2 is 142 MB and covers
    # every language pair; the spa-eng pair file is a fraction of that.
    "spa_sentences.tsv.bz2": "https://downloads.tatoeba.org/exports/per_language/spa/spa_sentences_detailed.tsv.bz2",
    "eng_sentences.tsv.bz2": "https://downloads.tatoeba.org/exports/per_language/eng/eng_sentences_detailed.tsv.bz2",
    "spa-eng_links.tsv.bz2": "https://downloads.tatoeba.org/exports/per_language/spa/spa-eng_links.tsv.bz2",
    # Machine-readable Wiktionary extract. ~978 MB — the big one. Downloaded once,
    # stream-parsed line by line in define.py, never loaded into memory whole.
    "kaikki-es.jsonl": "https://kaikki.org/dictionary/Spanish/kaikki.org-dictionary-Spanish.jsonl",
}


def download(name: str, url: str, force: bool = False) -> None:
    dest = RAW / name
    if dest.exists() and not force:
        print(f"  ✓ {name} cached ({dest.stat().st_size:,} bytes)")
        return

    tmp = dest.with_name(dest.name + ".partial")
    tty = sys.stdout.isatty()
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=120.0) as r:
            r.raise_for_status()
            # content-length reflects the compressed transfer when the server gzips,
            # so treat it as a hint for the progress bar only, never as a target.
            total = int(r.headers.get("content-length", 0))
            done = 0
            next_mark = 0
            with tmp.open("wb") as fh:
                for chunk in r.iter_bytes(chunk_size=1 << 16):
                    fh.write(chunk)
                    done += len(chunk)
                    if tty:
                        print(f"\r  ↓ {name} {done / 1e6:8.1f} MB", end="", flush=True)
                    elif done >= next_mark:
                        # Non-interactive: one line per 25 MB instead of per chunk.
                        print(f"  ↓ {name} {done / 1e6:.0f} MB", flush=True)
                        next_mark = done + 25_000_000
            tmp.replace(dest)
    except httpx.HTTPError as e:
        tmp.unlink(missing_ok=True)
        print(f"\n  ✗ {name} FAILED: {e}")
        raise

    print(f"\r  ✓ {name} downloaded ({dest.stat().st_size:,} bytes)" + " " * 20)


def main() -> int:
    ap = argparse.ArgumentParser(description="Download raw corpora into data/raw/")
    ap.add_argument("--force", action="store_true", help="re-download even if cached")
    ap.add_argument("--only", action="append", help="download just this filename (repeatable)")
    ap.add_argument("--skip", action="append", default=[], help="skip this filename (repeatable)")
    args = ap.parse_args()

    items = list(SOURCES.items())
    if args.only:
        items = [(k, v) for k, v in items if k in args.only]
        unknown = set(args.only) - set(SOURCES)
        if unknown:
            print(f"unknown source(s): {', '.join(sorted(unknown))}", file=sys.stderr)
            print(f"available: {', '.join(SOURCES)}", file=sys.stderr)
            return 1
    items = [(k, v) for k, v in items if k not in args.skip]

    print("Fetching raw sources:")
    for name, url in items:
        download(name, url, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
