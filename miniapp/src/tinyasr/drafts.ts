/**
 * Local transcript drafts.
 *
 * Drafts are the editable result of a local transcription. They are stored in
 * IndexedDB (memory-only fallback) and never uploaded; only the final edited
 * transcript is sent to the booklet generator as text.
 */

import type { Transcript } from "./protocol";

export interface TranscriptDraft {
  id: string;
  title: string;
  text: string;
  words: Transcript["words"];
  segments: Transcript["segments"];
  lang: string | null;
  sourceKind: "file" | "microphone";
  sourceName?: string;
  durationSec: number;
  createdAt: number;
  updatedAt: number;
}

const DB_NAME = "gamas-drafts";
const STORE = "drafts";

function openDb(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    if (typeof indexedDB === "undefined") {
      resolve(null);
      return;
    }
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE, { keyPath: "id" });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null);
    request.onblocked = () => resolve(null);
  });
}

const memory = new Map<string, TranscriptDraft>();

function put(db: IDBDatabase | null, draft: TranscriptDraft): Promise<void> {
  if (db) {
    return new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).put(draft);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error ?? new Error("پیش‌نویس در فضای مرورگر ذخیره نشد"));
      tx.onabort = () => reject(tx.error ?? new Error("ذخیرهٔ پیش‌نویس لغو شد"));
    });
  }
  memory.set(draft.id, draft);
  return Promise.resolve();
}

function get(db: IDBDatabase | null, id: string): Promise<TranscriptDraft | null> {
  if (db) {
    return new Promise((resolve) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).get(id);
      req.onsuccess = () => resolve((req.result as TranscriptDraft | undefined) ?? null);
      req.onerror = () => resolve(null);
    });
  }
  return Promise.resolve(memory.get(id) ?? null);
}

function all(db: IDBDatabase | null): Promise<TranscriptDraft[]> {
  if (db) {
    return new Promise((resolve) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).getAll();
      req.onsuccess = () => resolve((req.result as TranscriptDraft[]) ?? []);
      req.onerror = () => resolve([]);
    });
  }
  return Promise.resolve([...memory.values()]);
}

function remove(db: IDBDatabase | null, id: string): Promise<void> {
  if (db) {
    return new Promise((resolve) => {
      const tx = db.transaction(STORE, "readwrite");
      tx.objectStore(STORE).delete(id);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  }
  memory.delete(id);
  return Promise.resolve();
}

export async function draftStoragePersistent(): Promise<boolean> {
  const db = await openDb();
  if (!db) return false;
  db.close();
  return true;
}

export async function saveDraft(draft: TranscriptDraft): Promise<void> {
  const db = await openDb();
  await put(db, { ...draft, updatedAt: Date.now() });
}

export async function loadDraft(id: string): Promise<TranscriptDraft | null> {
  const db = await openDb();
  return get(db, id);
}

export async function listDrafts(): Promise<TranscriptDraft[]> {
  const db = await openDb();
  const drafts = await all(db);
  return drafts.sort((a, b) => b.updatedAt - a.updatedAt);
}

export async function deleteDraft(id: string): Promise<void> {
  const db = await openDb();
  await remove(db, id);
}

export function newDraftId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `draft-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
