/**
 * Local backup of unsaved editor changes.
 *
 * Every pending edit is mirrored to `sessionStorage` (per tab, cleared with the
 * tab) before the debounced save runs, so a crash, a closed tab or a refused
 * save never loses typing. A draft remembers the server version it was based
 * on; it is cleared only once the server accepted that exact edit. Storage
 * failures (private mode, quota) are ignored: the autosave still runs.
 */
const PREFIX = "gamas-editor-draft:";

export interface EditorDraft<T> {
  /** Server version the local edit was based on. */
  base: number;
  value: T;
  savedAt: number;
}

function store(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null;
  }
}

export function draftKey(packId: number, kind: "section" | "question", id: number): string {
  return `${PREFIX}${packId}:${kind}:${id}`;
}

export function readDraft<T>(key: string): EditorDraft<T> | null {
  try {
    const raw = store()?.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as EditorDraft<T>;
    return parsed && typeof parsed.base === "number" && "value" in parsed ? parsed : null;
  } catch {
    return null;
  }
}

export function writeDraft<T>(key: string, base: number, value: T): void {
  try {
    store()?.setItem(key, JSON.stringify({ base, value, savedAt: Date.now() } satisfies EditorDraft<T>));
  } catch {
    /* quota or disabled storage: the server save still runs */
  }
}

export function clearDraft(key: string): void {
  try {
    store()?.removeItem(key);
  } catch {
    /* ignore */
  }
}
