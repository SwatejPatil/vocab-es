/**
 * FSRS scheduling. The algorithm is ts-fsrs (the same one Anki ships) — this
 * file only decides what to show next and records the answer.
 */

import { createEmptyCard, fsrs, generatorParameters, Rating, State } from "ts-fsrs";
import type { Grade } from "ts-fsrs";
import type { Progress, Word } from "./types";

const params = generatorParameters({ enable_fuzz: true, enable_short_term: true });
const scheduler = fsrs(params);

/**
 * All four FSRS grades exist from the start even though the UI only binds two.
 * Swiping is binary today (left = Again, right = Good); wiring swipe-up to Easy
 * later is then a UI change rather than a data migration.
 */
export const GRADE = {
  again: Rating.Again,
  hard: Rating.Hard,
  good: Rating.Good,
  easy: Rating.Easy,
} as const;

export type GradeName = keyof typeof GRADE;

export function initialProgress(id: string): Progress {
  return { id, card: createEmptyCard(), reps: 0, lastReview: null };
}

export function isDue(p: Progress, now = new Date()): boolean {
  return new Date(p.card.due).getTime() <= now.getTime();
}

export function isNew(p: Progress): boolean {
  return p.card.state === State.New;
}

/** Apply a grade and return the updated progress. Pure: caller persists it. */
export function grade(p: Progress, name: GradeName, now = new Date()): Progress {
  const result = scheduler.next(p.card, now, GRADE[name] as Grade);
  return {
    ...p,
    card: result.card,
    reps: p.reps + 1,
    lastReview: now.toISOString(),
  };
}

/** Human-readable "when will I see this again", for the answer buttons. */
export function previewIntervals(p: Progress, now = new Date()): Record<GradeName, string> {
  // repeat() returns an IPreview, which is a RecordLog keyed by Grade plus an
  // iterator. Index it with a Grade directly — widening the key to
  // `keyof typeof preview` drags Symbol.iterator into the union.
  const preview = scheduler.repeat(p.card, now);
  const out = {} as Record<GradeName, string>;
  for (const [name, rating] of Object.entries(GRADE) as [GradeName, Grade][]) {
    const item = preview[rating];
    out[name] = item ? formatGap(new Date(item.card.due).getTime() - now.getTime()) : "";
  }
  return out;
}

function formatGap(ms: number): string {
  const minutes = Math.round(ms / 60000);
  if (minutes < 60) return `${Math.max(1, minutes)}m`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days}d`;
  const months = Math.round(days / 30);
  if (months < 12) return `${months}mo`;
  return `${(months / 12).toFixed(1)}y`;
}

export interface QueueOptions {
  /** Cap on unseen words introduced per day. Without one, day 1 is 2000 cards. */
  newPerDay: number;
  /** How many new words have already been introduced today. */
  introducedToday: number;
}

/**
 * Build the review queue.
 *
 * Due cards come first and in due order — overdue reviews are the ones at risk
 * of being forgotten, and burying them behind new words is how a deck rots.
 * New words are introduced in frequency rank order, so the most useful
 * vocabulary lands first.
 */
export function buildQueue(
  words: Word[],
  progress: Map<string, Progress>,
  opts: QueueOptions,
  now = new Date(),
): Word[] {
  const byId = new Map(words.map((w) => [w.id, w]));
  const due: { word: Word; at: number }[] = [];
  const fresh: Word[] = [];

  for (const [id, p] of progress) {
    const word = byId.get(id);
    if (!word) continue; // progress for a word not in the current deck
    if (isNew(p)) {
      fresh.push(word);
    } else if (isDue(p, now)) {
      due.push({ word, at: new Date(p.card.due).getTime() });
    }
  }

  due.sort((a, b) => a.at - b.at);
  fresh.sort((a, b) => a.rank - b.rank);

  const room = Math.max(0, opts.newPerDay - opts.introducedToday);
  return [...due.map((d) => d.word), ...fresh.slice(0, room)];
}

export interface Stats {
  total: number;
  unseen: number;
  learning: number;
  review: number;
  dueNow: number;
}

export function stats(progress: Map<string, Progress>, now = new Date()): Stats {
  const s: Stats = { total: progress.size, unseen: 0, learning: 0, review: 0, dueNow: 0 };
  for (const p of progress.values()) {
    if (p.card.state === State.New) s.unseen++;
    else if (p.card.state === State.Review) s.review++;
    else s.learning++;
    if (!isNew(p) && isDue(p, now)) s.dueNow++;
  }
  return s;
}
