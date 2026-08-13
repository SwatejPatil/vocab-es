# vocab-es

A Spanish vocabulary trainer for one user, on a phone, on a bus.

Frequency-ranked words with FSRS scheduling, real example sentences, and **zero
network calls at runtime**. The deck ships inside the app; nothing is fetched
while you use it.

```sh
npm install
npm run dev      # http://localhost:5173/vocab-es/
npm run build    # -> dist/
```

Rebuilding the word list is a separate, offline step — see [`pipeline/`](pipeline/README.md).

## How it works

| Concern | Choice |
|---|---|
| Scheduling | [`ts-fsrs`](https://github.com/open-spaced-repetition/ts-fsrs) — the algorithm Anki ships. Not hand-written |
| Storage | IndexedDB via `idb`, plus `navigator.storage.persist()` |
| Deck | Pre-built `public/words.json`, precached by the service worker |
| Audio | Browser `SpeechSynthesis`, local Spanish voice preferred |
| Hosting | Static, GitHub Pages, no backend, no auth, no bill |
| UI | Vanilla TypeScript. A flip-and-swipe card is ~200 lines of DOM |

**Controls.** Tap to flip, swipe left for *Again* and right for *Got it*. On
desktop, space reveals and arrow keys answer; `s` replays the audio.

## Three things that drove the design

**No API key ever reaches the browser.** GitHub Pages is static, so any secret in
the bundle is world-readable and gets scraped within days. Definitions and
examples are generated on the laptop as a build step and committed as JSON. This
is also just correct: an app that needs signal to show a word is useless on a
bus. The consequence is that *adding words is a desk activity*.

**Progress is the irreplaceable part.** The words rebuild from the pipeline in
minutes; the scheduling state represents weeks of real reviews and exists in
exactly one place. iOS Safari evicts IndexedDB after ~7 days without site
interaction, so two weeks away would otherwise mean an empty deck. Defences, in
order of how much they buy:

1. **Add to Home Screen** — installed PWAs get far better persistence than tabs.
   The app nags about this when running in a tab.
2. `navigator.storage.persist()` on boot.
3. **Export to a file** — the only defence that survives losing the device, and
   the reason the button exists from day one rather than "later".

Rebuilding a larger deck merges into existing progress rather than replacing it,
and importing an older backup keeps whichever copy of each word was reviewed more
recently — so restoring a stale desktop export cannot undo newer phone reviews.

**Phone and desktop are separate.** Two independent stores, diverging the moment
you review on the bus. That is accepted, not solved: the phone is the real
device, and export/import is the bridge when you want one.

## Deploying

Pushing to `main` builds and publishes via `.github/workflows/deploy.yml`. In the
repo settings, set **Pages → Source → GitHub Actions** once.

The workflow derives `BASE_PATH` from the repository name because Pages serves
project sites under `/<repo>/`. A free-account Pages site must be public, which
makes the deck public too — it is Wiktionary and Tatoeba content, so that is
fine, but worth knowing.

## Known ceilings

Accepted rather than solved, because the real risk on a project like this is
building the tool instead of learning the language.

- **Recognition, not production.** ES→EN cards train comprehension. Reverse cards
  are a later addition if speaking becomes the goal.
- **One sense per card.** `tomar` is take/drink/have; the card shows the dominant
  sense rather than cramming three.
- **Homographs.** `coma` is both "comma" and an imperative of *comer*. Example
  selection prefers sentences containing the exact lemma, which fixes most cases,
  but "Coma lo que quiera" is indistinguishable by any string method. Each card
  carries three examples, so a bad one is diluted rather than fatal.
- **Binary grading.** Swipe is Again/Good. All four FSRS grades exist in the data
  model, so wiring swipe-up to *Easy* later is a UI change, not a migration.
