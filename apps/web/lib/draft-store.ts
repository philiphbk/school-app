// Unsaved marksheet edits kept on this device until the server has them.
//
// Only pupil IDs and the typed values are stored: no names, no other pupil
// records. Drafts belong to one signed-in user, expire after 14 days, and
// are removed when saved and on sign-out, so a shared school computer
// doesn't keep them.

import type { Entry } from "@/lib/scores";

const PREFIX = "gisl.marks-draft.v1:";
const MAX_AGE_MS = 14 * 24 * 60 * 60 * 1000;

export type Draft = {
  /** The marksheet version the edits were made against. */
  version: number;
  updatedAt: string;
  rows: Record<string, Entry>;
};

function key(userId: string, marksheetId: string): string {
  return `${PREFIX}${userId}:${marksheetId}`;
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // Private mode or storage disabled: edits stay in memory only.
  }
}

export function readDraft(userId: string, marksheetId: string): Draft | null {
  const store = storage();
  const raw = store?.getItem(key(userId, marksheetId));
  if (!raw) return null;
  try {
    const draft = JSON.parse(raw) as Draft;
    if (Date.now() - Date.parse(draft.updatedAt) > MAX_AGE_MS || typeof draft.rows !== "object") {
      store?.removeItem(key(userId, marksheetId));
      return null;
    }
    return draft;
  } catch {
    store?.removeItem(key(userId, marksheetId));
    return null;
  }
}

export function writeDraft(userId: string, marksheetId: string, version: number, rows: Record<string, Entry>): boolean {
  const store = storage();
  if (!store) return false;
  if (Object.keys(rows).length === 0) {
    store.removeItem(key(userId, marksheetId));
    return true;
  }
  try {
    const draft: Draft = { version, updatedAt: new Date().toISOString(), rows };
    store.setItem(key(userId, marksheetId), JSON.stringify(draft));
    return true;
  } catch {
    return false; // Storage full: the page still holds the edits.
  }
}

export function clearDraft(userId: string, marksheetId: string): void {
  storage()?.removeItem(key(userId, marksheetId));
}

/** Remove every saved draft on this device, for example on sign-out. */
export function clearAllDrafts(): void {
  const store = storage();
  if (!store) return;
  for (let i = store.length - 1; i >= 0; i--) {
    const k = store.key(i);
    if (k?.startsWith(PREFIX)) store.removeItem(k);
  }
}
