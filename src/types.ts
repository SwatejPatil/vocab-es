import type { Card as FsrsCard } from "ts-fsrs";

/** One entry from the pre-built deck (public/words.json). Read-only, ships with the app. */
export interface Word {
  id: string;
  es: string;
  en: string;
  pos: "noun" | "verb" | "adj" | "adv";
  gender: "m" | "f" | null;
  rank: number;
  examples: { es: string; en: string }[];
}

export interface DeckMeta {
  deckId: string;
  built: string;
  count: number;
  checksum: string;
  sources: string[];
}

/** Per-word scheduling state. This is the part worth protecting. */
export interface Progress {
  id: string;
  card: FsrsCard;
  /** Total times reviewed, for stats. */
  reps: number;
  /** ISO timestamp of the last review. */
  lastReview: string | null;
}

export interface ReviewLogEntry {
  id: string;
  rating: number;
  at: string;
}

export interface ExportBundle {
  format: "vocab-es-progress";
  version: 1;
  exportedAt: string;
  deckId: string;
  progress: Progress[];
  log: ReviewLogEntry[];
}
