import "./style.css";

import { initAudio, speak } from "./audio";
import {
  buildQueue,
  grade,
  initialProgress,
  previewIntervals,
  stats,
  type GradeName,
} from "./scheduler";
import {
  appendLog,
  clearAll,
  exportBundle,
  importBundle,
  kvGet,
  kvSet,
  progressMap,
  putProgress,
  reconcileDeck,
  requestPersistence,
} from "./store";
import { attachSwipe, type SwipeDirection } from "./swipe";
import type { DeckMeta, Progress, Word } from "./types";

const NEW_PER_DAY = 20;

interface AppState {
  words: Word[];
  meta: DeckMeta;
  progress: Map<string, Progress>;
  queue: Word[];
  current: Word | null;
  revealed: boolean;
  reviewedThisSession: number;
}

let state: AppState;

const $ = <T extends HTMLElement>(sel: string): T => {
  const el = document.querySelector<T>(sel);
  if (!el) throw new Error(`missing element: ${sel}`);
  return el;
};

const today = () => new Date().toISOString().slice(0, 10);

async function introducedToday(): Promise<number> {
  const rec = await kvGet<{ date: string; count: number }>("introduced");
  return rec && rec.date === today() ? rec.count : 0;
}

async function noteIntroduced(): Promise<void> {
  const rec = await kvGet<{ date: string; count: number }>("introduced");
  const count = rec && rec.date === today() ? rec.count + 1 : 1;
  await kvSet("introduced", { date: today(), count });
}

/**
 * Load the deck. The URLs are relative to the app's base so this works both at
 * the repo subpath on Pages and at the root locally. Both files are precached
 * by the service worker, so after the first visit this resolves offline.
 */
async function loadDeck(): Promise<{ words: Word[]; meta: DeckMeta }> {
  const base = import.meta.env.BASE_URL;
  const [words, meta] = await Promise.all([
    fetch(`${base}words.json`).then((r) => r.json() as Promise<Word[]>),
    fetch(`${base}meta.json`).then((r) => r.json() as Promise<DeckMeta>),
  ]);
  return { words, meta };
}

async function refreshQueue(): Promise<void> {
  state.progress = await progressMap();
  state.queue = buildQueue(state.words, state.progress, {
    newPerDay: NEW_PER_DAY,
    introducedToday: await introducedToday(),
  });
  nextCard();
}

function nextCard(): void {
  state.current = state.queue.shift() ?? null;
  state.revealed = false;
  render();
}

async function answer(name: GradeName): Promise<void> {
  const word = state.current;
  if (!word) return;

  const existing = state.progress.get(word.id) ?? initialProgress(word.id);
  const wasNew = existing.card.reps === 0;
  const updated = grade(existing, name);

  await putProgress(updated);
  await appendLog({ id: word.id, rating: updated.card.reps, at: new Date().toISOString() });
  if (wasNew) await noteIntroduced();

  state.progress.set(word.id, updated);
  state.reviewedThisSession++;

  // "Again" means it isn't learned — put it back at the end of this session.
  if (name === "again") state.queue.push(word);

  nextCard();
}

function onSwipe(dir: SwipeDirection): void {
  if (!state.revealed) return;
  if (dir === "left") void answer("again");
  else if (dir === "right") void answer("good");
  else if (dir === "up") void answer("easy");
}

function reveal(): void {
  if (!state.current || state.revealed) return;
  state.revealed = true;
  render();
  speak(state.current.es);
}

// ---------------------------------------------------------------- rendering

function render(): void {
  const card = $("#card");
  const done = $("#done");
  const s = stats(state.progress);

  $("#stat-due").textContent = String(s.dueNow);
  // Cards mid-learning belong to no other bucket; without this the counts
  // silently fail to add up to the deck size.
  $("#stat-learning").textContent = String(s.learning);
  $("#stat-unseen").textContent = String(s.unseen);
  $("#stat-review").textContent = String(s.review);
  $("#stat-session").textContent = String(state.reviewedThisSession);

  if (!state.current) {
    card.hidden = true;
    $("#answers").hidden = true;
    done.hidden = false;
    $("#done-count").textContent = String(state.reviewedThisSession);
    return;
  }

  done.hidden = true;
  card.hidden = false;
  card.classList.toggle("revealed", state.revealed);

  const w = state.current;
  const gender = w.gender ? `<span class="gender">${w.gender === "m" ? "el" : "la"}</span>` : "";
  const remaining = state.queue.length;

  card.innerHTML = `
    <div class="card-top">
      <span class="rank">#${w.rank}</span>
      <span class="pos">${w.pos}</span>
      <span class="remaining">${remaining} left</span>
    </div>
    <div class="prompt">${gender}<span class="word">${escapeHtml(w.es)}</span></div>
    ${
      state.revealed
        ? `<div class="answer">
             <div class="gloss">${escapeHtml(w.en)}</div>
             <ul class="examples">
               ${w.examples
                 .map(
                   (ex) => `<li>
                     <span class="ex-es">${escapeHtml(ex.es)}</span>
                     <span class="ex-en">${escapeHtml(ex.en)}</span>
                   </li>`,
                 )
                 .join("")}
             </ul>
           </div>`
        : `<div class="tap-hint">tap to reveal</div>`
    }`;

  const answers = $("#answers");
  answers.hidden = !state.revealed;
  if (state.revealed) {
    const p = state.progress.get(w.id) ?? initialProgress(w.id);
    const gaps = previewIntervals(p);
    $("#gap-again").textContent = gaps.again;
    $("#gap-good").textContent = gaps.good;
  }
}

function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!,
  );
}

function toast(msg: string): void {
  const el = $("#toast");
  el.textContent = msg;
  el.classList.add("visible");
  window.setTimeout(() => el.classList.remove("visible"), 2800);
}

// ------------------------------------------------------------ export/import

/**
 * Save progress to a file.
 *
 * This is the insurance policy against iOS evicting IndexedDB, and it doubles
 * as the phone-to-desktop bridge, so it is wired up on day one rather than
 * "later". The anchor is clicked programmatically and revoked after.
 */
async function doExport(): Promise<void> {
  const bundle = await exportBundle(state.meta.deckId);
  const blob = new Blob([JSON.stringify(bundle)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `vocab-es-progress-${today()}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  toast(`Exported ${bundle.progress.length} words`);
}

async function doImport(file: File): Promise<void> {
  try {
    const parsed: unknown = JSON.parse(await file.text());
    const { imported, skipped } = await importBundle(parsed);
    await refreshQueue();
    toast(`Imported ${imported}${skipped ? `, kept ${skipped} newer` : ""}`);
  } catch (err) {
    toast(err instanceof Error ? err.message : "Import failed");
  }
}

// ------------------------------------------------------------------- wiring

function wireControls(): void {
  $("#btn-export").addEventListener("click", () => void doExport());

  const fileInput = $<HTMLInputElement>("#file-import");
  $("#btn-import").addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    const file = fileInput.files?.[0];
    if (file) void doImport(file);
    fileInput.value = "";
  });

  $("#btn-again").addEventListener("click", () => void answer("again"));
  $("#btn-good").addEventListener("click", () => void answer("good"));
  $("#btn-speak").addEventListener("click", () => {
    if (state.current) speak(state.current.es);
  });

  $("#btn-reset").addEventListener("click", () => {
    if (!confirm("Erase all progress on this device? Export first if you want a copy.")) return;
    void (async () => {
      await clearAll();
      await bootstrapProgress();
      await refreshQueue();
      toast("Progress cleared");
    })();
  });

  attachSwipe($("#card"), {
    onSwipe,
    onTap: reveal,
    // Up stays off until swipe-up = Easy is worth having; the grade already exists.
    enabled: () => (state.revealed ? (["left", "right"] as SwipeDirection[]) : []),
  });

  // Desktop equivalents. Space reveals, arrows answer.
  window.addEventListener("keydown", (e) => {
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      if (state.revealed) void answer("good");
      else reveal();
    } else if (e.key === "ArrowLeft" && state.revealed) {
      void answer("again");
    } else if (e.key === "ArrowRight" && state.revealed) {
      void answer("good");
    } else if (e.key.toLowerCase() === "s" && state.current) {
      speak(state.current.es);
    }
  });
}

async function bootstrapProgress(): Promise<void> {
  const result = await reconcileDeck(
    state.words.map((w) => w.id),
    initialProgress,
  );
  if (result.known > 0 && result.added > 0) {
    toast(`Deck updated: ${result.added} new words added`);
  }
}

async function main(): Promise<void> {
  initAudio();

  const { words, meta } = await loadDeck();
  state = {
    words,
    meta,
    progress: new Map(),
    queue: [],
    current: null,
    revealed: false,
    reviewedThisSession: 0,
  };

  await bootstrapProgress();
  wireControls();
  await refreshQueue();

  $("#deck-info").textContent = `${meta.count} words · built ${meta.built}`;

  // Nag about installing only in a browser tab: an installed PWA gets far
  // better storage persistence on iOS, which is the whole ballgame.
  const persisted = await requestPersistence();
  const installed = window.matchMedia("(display-mode: standalone)").matches;
  if (!installed) {
    $("#install-nag").hidden = false;
  } else if (!persisted) {
    console.warn("Storage persistence was declined; export regularly.");
  }
}

void main().catch((err: unknown) => {
  document.body.innerHTML =
    `<div class="fatal">Failed to start.<br><code>${
      escapeHtml(err instanceof Error ? err.message : String(err))
    }</code></div>`;
});
