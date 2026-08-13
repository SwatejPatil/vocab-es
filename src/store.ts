/**
 * Progress storage. This is the file that matters most.
 *
 * The words are replaceable — they rebuild from the pipeline in minutes. The
 * scheduling state is not: it represents weeks of actual reviews, and there is
 * no server holding a copy. iOS Safari evicts script-writable storage
 * (IndexedDB included) after roughly 7 days without site interaction, so two
 * weeks away from the app would otherwise mean an empty deck.
 *
 * Three defences, in order of how much they buy:
 *   1. Add to Home Screen — installed PWAs get far better persistence than tabs.
 *      Nothing here can force that; the UI nags about it instead.
 *   2. navigator.storage.persist() on boot.
 *   3. Export to a file. The only defence that survives losing the device.
 */

import { openDB, type IDBPDatabase } from "idb";
import type { ExportBundle, Progress, ReviewLogEntry } from "./types";

const DB_NAME = "vocab-es";
const DB_VERSION = 1;
const PROGRESS = "progress";
const LOG = "log";
const KV = "kv";

let dbPromise: Promise<IDBPDatabase> | null = null;

function db(): Promise<IDBPDatabase> {
  dbPromise ??= openDB(DB_NAME, DB_VERSION, {
    upgrade(database) {
      if (!database.objectStoreNames.contains(PROGRESS)) {
        database.createObjectStore(PROGRESS, { keyPath: "id" });
      }
      if (!database.objectStoreNames.contains(LOG)) {
        database.createObjectStore(LOG, { autoIncrement: true });
      }
      if (!database.objectStoreNames.contains(KV)) {
        database.createObjectStore(KV);
      }
    },
  });
  return dbPromise;
}

/** Ask the browser not to evict us. Best-effort; Safari often declines. */
export async function requestPersistence(): Promise<boolean> {
  if (!navigator.storage?.persist) return false;
  try {
    if (await navigator.storage.persisted()) return true;
    return await navigator.storage.persist();
  } catch {
    return false;
  }
}

export async function allProgress(): Promise<Progress[]> {
  return (await db()).getAll(PROGRESS);
}

export async function progressMap(): Promise<Map<string, Progress>> {
  const rows = await allProgress();
  return new Map(rows.map((p) => [p.id, p]));
}

export async function putProgress(p: Progress): Promise<void> {
  await (await db()).put(PROGRESS, p);
}

export async function appendLog(entry: ReviewLogEntry): Promise<void> {
  await (await db()).add(LOG, entry);
}

export async function getLog(): Promise<ReviewLogEntry[]> {
  return (await db()).getAll(LOG);
}

export async function kvGet<T>(key: string): Promise<T | undefined> {
  return (await db()).get(KV, key);
}

export async function kvSet(key: string, value: unknown): Promise<void> {
  await (await db()).put(KV, value, key);
}

/**
 * Merge a freshly built deck into existing progress.
 *
 * Rebuilding the deck with more words must never cost review history, so this
 * only ever adds rows for word ids it has not seen. Words that vanish from a
 * rebuild keep their progress rows: they are harmless, and dropping them would
 * make an accidental rebuild destructive.
 */
export async function reconcileDeck(
  wordIds: string[],
  makeInitial: (id: string) => Progress,
): Promise<{ added: number; known: number; orphaned: number }> {
  const existing = await progressMap();
  const deckIds = new Set(wordIds);
  const missing = wordIds.filter((id) => !existing.has(id));

  if (missing.length) {
    const database = await db();
    const tx = database.transaction(PROGRESS, "readwrite");
    await Promise.all([
      ...missing.map((id) => tx.store.put(makeInitial(id))),
      tx.done,
    ]);
  }

  let orphaned = 0;
  for (const id of existing.keys()) if (!deckIds.has(id)) orphaned++;

  return { added: missing.length, known: existing.size, orphaned };
}

export async function exportBundle(deckId: string): Promise<ExportBundle> {
  return {
    format: "vocab-es-progress",
    version: 1,
    exportedAt: new Date().toISOString(),
    deckId,
    progress: await allProgress(),
    log: await getLog(),
  };
}

/**
 * Restore from an exported file.
 *
 * Imports keep whichever copy of a word was reviewed more recently, so
 * importing an old backup cannot silently undo newer reviews. That matters
 * because import is also the phone/desktop bridge, and the desktop's copy is
 * usually the staler one.
 */
export async function importBundle(
  raw: unknown,
): Promise<{ imported: number; skipped: number }> {
  const bundle = raw as ExportBundle;
  if (!bundle || bundle.format !== "vocab-es-progress") {
    throw new Error("Not a vocab-es progress file.");
  }
  if (!Array.isArray(bundle.progress)) {
    throw new Error("Progress file is missing its progress array.");
  }

  const existing = await progressMap();
  const database = await db();
  const tx = database.transaction(PROGRESS, "readwrite");
  let imported = 0;
  let skipped = 0;

  for (const incoming of bundle.progress) {
    if (!incoming?.id) continue;
    const current = existing.get(incoming.id);
    if (current && newerThan(current, incoming)) {
      skipped++;
      continue;
    }
    // Dates survive JSON as strings; ts-fsrs expects real Date objects.
    void tx.store.put(reviveDates(incoming));
    imported++;
  }
  await tx.done;

  if (Array.isArray(bundle.log) && bundle.log.length) {
    const logTx = database.transaction(LOG, "readwrite");
    await Promise.all([
      ...bundle.log.map((e) => logTx.store.add(e)),
      logTx.done,
    ]);
  }

  return { imported, skipped };
}

function newerThan(a: Progress, b: Progress): boolean {
  const at = a.lastReview ? Date.parse(a.lastReview) : 0;
  const bt = b.lastReview ? Date.parse(b.lastReview) : 0;
  return at > bt;
}

function reviveDates(p: Progress): Progress {
  const card: Record<string, unknown> = { ...p.card };
  for (const key of ["due", "last_review"]) {
    const v = card[key];
    if (typeof v === "string") card[key] = new Date(v);
  }
  // Round-tripping through JSON erases the Date types the Card interface
  // declares, so this rebuild has to go via unknown.
  return { ...p, card: card as unknown as Progress["card"] };
}

/** Wipe everything. Used by the reset button, which confirms first. */
export async function clearAll(): Promise<void> {
  const database = await db();
  await Promise.all([
    database.clear(PROGRESS),
    database.clear(LOG),
    database.clear(KV),
  ]);
}
