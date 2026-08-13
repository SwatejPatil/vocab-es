# vocab-es pipeline

Builds `public/words.json` — the entire dataset the app ships with. Runs on the
laptop only. **The app itself never makes a network call**, which is the whole
point: it has to work on a bus.

## Run it

```sh
cd pipeline
uv run python fetch.py        # ~1 GB of sources, cached in data/raw/
uv run python lemmatize.py    # collapse inflections, filter to content words
uv run python define.py       # attach Wiktionary glosses + validate the lemma list
uv run python examples.py     # match real Tatoeba sentences
uv run python enrich.py       # LLM gloss repair + fill missing examples
uv run python build.py        # emit ../public/words.json
```

Every step writes to `data/interim/` and can be re-run independently. `fetch.py`
skips anything already downloaded; `enrich.py` resumes from its cache.

## The API key

`enrich.py` needs one:

```sh
cp .env.example .env    # then put your key in it
```

`.env` is gitignored. **The key is used at build time only and never enters the
app bundle** — GitHub Pages is static, so any secret in the shipped JS is public
and gets scraped within days. `words.json` is the only artifact that crosses over.

No key? `uv run python enrich.py --provider ollama` uses the local model instead.
Slower and rougher, costs nothing.

## What each step actually does

| Step | In → Out | Notes |
|---|---|---|
| `fetch.py` | network → `data/raw/` | Frequency list, Tatoeba (spa/eng/links), kaikki Wiktionary (~978 MB) |
| `lemmatize.py` | `es_50k.txt` → `lemmas.json` | spaCy `es_core_news_sm`. 49.5k surface forms → 29.8k lemmas |
| `define.py` | `lemmas.json` → `defined.json` | Wiktionary glosses **and** the quality gate — see below |
| `examples.py` | `defined.json` → `examples.json` | Native-written sentences, 4–14 words, needing an English translation |
| `enrich.py` | `examples.json` → `enriched.json` | One grounded LLM call per word |
| `build.py` | `enriched.json` → `../public/words.json` | Validates, then emits compact JSON + `meta.json` |

## Two things worth knowing

**`define.py` is the quality gate, not just a dictionary join.** spaCy lemmatizes
bare words with no sentence context, so its output contains artefacts: `va`
guessed from `vas`, truncations like `quier` and `entiend`, function words
mis-tagged as nouns. Wiktionary catches these — inflected forms are tagged
`form-of`, and junk has no entry at all. Anything whose part of speech disagrees
with spaCy is dropped too, because that disagreement usually means the tag was
wrong. Roughly 22% of candidates get rejected, so `lemmatize.py` emits the whole
ranked list and `define.py` takes the first `--target` survivors.

**Rebuilding a bigger deck won't cost you your progress.** `meta.json` carries a
deck id and checksum so the app merges new cards into the existing IndexedDB
store rather than replacing it. The words are replaceable; the scheduling state
is the part that took weeks to earn.

## Useful flags

```sh
uv run python lemmatize.py --start 0        # keep the top-50 "already known" words
uv run python define.py --target 500        # smaller deck
uv run python define.py --lax-pos           # looser validation, lets through `va` = okay
uv run python enrich.py --limit 20          # try it on 20 words first
uv run python enrich.py --model gpt-4o      # override model auto-selection
uv run python build.py --allow-incomplete   # ship despite validation errors
```
