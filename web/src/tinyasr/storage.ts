/**
 * Local persistence for the TinyASR runtime, model and partial downloads.
 *
 * Bytes live in the Origin Private File System when the browser provides it
 * (large files, no serialization into JavaScript), with an IndexedDB blob
 * store as the fallback. Metadata always lives in IndexedDB so the manager can
 * show versions, hashes and interrupted downloads without reading a 30 MB
 * blob; an in-memory map keeps the code testable and safe in odd embedings.
 *
 * A completed file is only ever referenced by metadata written *after* the
 * bytes are complete and hash-verified, so an interrupted write can never be
 * mistaken for a usable model.
 */

export type StorageBackend = "opfs" | "indexeddb" | "memory";

export interface ModelMetadata {
  key: string;
  version: number;
  sha256: string;
  size: number;
  downloadedAt: number;
  storage: StorageBackend;
  /** Present while a download is incomplete: bytes kept for a ranged retry. */
  partSize?: number;
}

interface MetadataRow {
  key: string;
  version: number;
  sha256: string;
  size: number;
  downloadedAt: number;
  storage: StorageBackend;
  partSize?: number;
}

const DB_NAME = "gamas-tinyasr";
const DB_VERSION = 1;
const BLOB_STORE = "blobs";
const META_STORE = "metadata";
const MODEL_DIR = "gamas-tinyasr";

function fileNameFor(key: string): string {
  return `${key.replace(/[^a-zA-Z0-9_.-]/g, "_")}.bin`;
}

function partNameFor(key: string): string {
  return `${key.replace(/[^a-zA-Z0-9_.-]/g, "_")}.part`;
}

function openDatabase(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    let finished = false;
    const done = (db: IDBDatabase | null) => {
      if (finished) { db?.close(); return; }
      finished = true; clearTimeout(timer); resolve(db);
    };
    const timer = setTimeout(() => done(null), 3000);
    if (typeof indexedDB === "undefined") { done(null); return; }
    let request: IDBOpenDBRequest;
    try { request = indexedDB.open(DB_NAME, DB_VERSION); }
    catch { done(null); return; }
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(BLOB_STORE)) db.createObjectStore(BLOB_STORE);
      if (!db.objectStoreNames.contains(META_STORE)) db.createObjectStore(META_STORE, { keyPath: "key" });
    };
    request.onsuccess = () => done(request.result);
    request.onerror = () => done(null);
    request.onblocked = () => done(null);
  });
}

function idbGet<T>(db: IDBDatabase, store: string, key: string): Promise<T | null> {
  return new Promise((resolve) => {
    const tx = db.transaction(store, "readonly");
    const req = tx.objectStore(store).get(key);
    req.onsuccess = () => resolve((req.result as T | undefined) ?? null);
    req.onerror = () => resolve(null);
  });
}

function idbPut(db: IDBDatabase, store: string, value: unknown, key?: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, "readwrite");
    if (key === undefined) tx.objectStore(store).put(value);
    else tx.objectStore(store).put(value, key);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error("Browser storage write failed"));
    tx.onabort = () => reject(tx.error ?? new Error("Browser storage write aborted"));
  });
}

function idbDelete(db: IDBDatabase, store: string, key: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, "readwrite");
    tx.objectStore(store).delete(key);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error ?? new Error("Browser storage delete failed"));
    tx.onabort = () => reject(tx.error ?? new Error("Browser storage delete aborted"));
  });
}

function idbAll<T>(db: IDBDatabase, store: string): Promise<T[]> {
  return new Promise((resolve) => {
    const tx = db.transaction(store, "readonly");
    const req = tx.objectStore(store).getAll();
    req.onsuccess = () => resolve((req.result as T[]) ?? []);
    req.onerror = () => resolve([]);
  });
}

async function openOpfsDirectory(): Promise<FileSystemDirectoryHandle | null> {
  try {
    const storage = navigator.storage as
      | (StorageManager & { getDirectory?: () => Promise<FileSystemDirectoryHandle> })
      | undefined;
    if (!storage || typeof storage.getDirectory !== "function") return null;
    const root = await storage.getDirectory();
    const directory = await root.getDirectoryHandle(MODEL_DIR, { create: true });
    // Some browsers expose OPFS handles but no main-thread writable stream.
    // Probe the operation we actually use before choosing it over IndexedDB.
    const probe = `.write-probe-${Math.random().toString(16).slice(2)}`;
    try {
      const handle = await directory.getFileHandle(probe, { create: true });
      if (typeof handle.createWritable !== "function") return null;
      const writer = await handle.createWritable();
      await writer.close();
    } finally { await directory.removeEntry(probe).catch(() => undefined); }
    return directory;
  } catch {
    return null;
  }
}

export class TinyAsrRepository {
  readonly backend: StorageBackend;
  private readonly opfsDir: FileSystemDirectoryHandle | null;
  private readonly db: IDBDatabase | null;
  private readonly memoryBlobs = new Map<string, Uint8Array>();
  private readonly memoryMeta = new Map<string, MetadataRow>();

  private constructor(
    opfsDir: FileSystemDirectoryHandle | null,
    db: IDBDatabase | null,
    backend: StorageBackend,
  ) {
    this.opfsDir = opfsDir;
    this.db = db;
    this.backend = backend;
  }

  static async create(): Promise<TinyAsrRepository> {
    const [opfsDir, db] = await Promise.all([openOpfsDirectory(), openDatabase()]);
    const backend: StorageBackend = opfsDir ? "opfs" : db ? "indexeddb" : "memory";
    return new TinyAsrRepository(opfsDir, db, backend);
  }

  close(): void { this.db?.close(); }

  /** A human-readable label for the settings screen. */
  backendLabel(): string {
    if (this.backend === "opfs") return "OPFS";
    if (this.backend === "indexeddb") return "IndexedDB";
    return "حافظهٔ موقت (غیرقابل ذخیره)";
  }

  // ------------------------------------------------------------------ bytes
  async getBytes(key: string): Promise<Uint8Array | null> {
    if (this.opfsDir) {
      try {
        const handle = await this.opfsDir.getFileHandle(fileNameFor(key));
        const file = await handle.getFile();
        return new Uint8Array(await file.arrayBuffer());
      } catch {
        return null;
      }
    }
    if (this.db) return idbGet<Uint8Array>(this.db, BLOB_STORE, key);
    return this.memoryBlobs.get(key) ?? null;
  }

  async putBytes(key: string, bytes: Uint8Array): Promise<void> {
    if (this.opfsDir) {
      const handle = await this.opfsDir.getFileHandle(fileNameFor(key), { create: true });
      const writable = await handle.createWritable();
      try {
        await writable.write(bytes as unknown as BufferSource);
        await writable.close();
      } catch (error) {
        await writable.abort().catch(() => undefined);
        throw error;
      }
      return;
    }
    if (this.db) {
      await idbPut(this.db, BLOB_STORE, bytes, key);
      return;
    }
    this.memoryBlobs.set(key, bytes);
  }

  async deleteBytes(key: string): Promise<void> {
    await Promise.all([this.deleteFinal(key), this.deletePart(key)]);
  }

  private async deleteFinal(key: string): Promise<void> {
    if (this.opfsDir) {
      try {
        await this.opfsDir.removeEntry(fileNameFor(key));
      } catch {
        /* absent */
      }
      return;
    }
    if (this.db) await idbDelete(this.db, BLOB_STORE, key);
    this.memoryBlobs.delete(key);
  }

  // ------------------------------------------------------- partial download
  async getPart(key: string): Promise<Uint8Array | null> {
    if (this.opfsDir) {
      try {
        const handle = await this.opfsDir.getFileHandle(partNameFor(key));
        const file = await handle.getFile();
        return new Uint8Array(await file.arrayBuffer());
      } catch {
        return null;
      }
    }
    if (this.db) return idbGet<Uint8Array>(this.db, BLOB_STORE, partKey(key));
    return this.memoryBlobs.get(partKey(key)) ?? null;
  }

  async putPart(key: string, bytes: Uint8Array): Promise<void> {
    if (this.opfsDir) {
      const handle = await this.opfsDir.getFileHandle(partNameFor(key), { create: true });
      const writable = await handle.createWritable();
      try {
        await writable.write(bytes as unknown as BufferSource);
        await writable.close();
      } catch (error) {
        await writable.abort().catch(() => undefined);
        throw error;
      }
      return;
    }
    if (this.db) {
      await idbPut(this.db, BLOB_STORE, bytes, partKey(key));
      return;
    }
    this.memoryBlobs.set(partKey(key), bytes);
  }

  async deletePart(key: string): Promise<void> {
    if (this.opfsDir) {
      try {
        await this.opfsDir.removeEntry(partNameFor(key));
      } catch {
        /* absent */
      }
      return;
    }
    if (this.db) await idbDelete(this.db, BLOB_STORE, partKey(key));
    this.memoryBlobs.delete(partKey(key));
  }

  // --------------------------------------------------------------- metadata
  async getMetadata(key: string): Promise<ModelMetadata | null> {
    const row = await this.getRow(key);
    return row ? { ...row } : null;
  }

  async setMetadata(meta: ModelMetadata): Promise<void> {
    const row: MetadataRow = { ...meta };
    if (this.db) {
      await idbPut(this.db, META_STORE, row);
      return;
    }
    this.memoryMeta.set(row.key, row);
  }

  async deleteMetadata(key: string): Promise<void> {
    if (this.db) {
      await idbDelete(this.db, META_STORE, key);
      return;
    }
    this.memoryMeta.delete(key);
  }

  async listMetadata(): Promise<ModelMetadata[]> {
    const rows = await this.allRows();
    return rows.map((row) => ({ ...row }));
  }

  private async getRow(key: string): Promise<MetadataRow | null> {
    if (this.db) return idbGet<MetadataRow>(this.db, META_STORE, key);
    return this.memoryMeta.get(key) ?? null;
  }

  private async allRows(): Promise<MetadataRow[]> {
    if (this.db) return idbAll<MetadataRow>(this.db, META_STORE);
    return [...this.memoryMeta.values()];
  }

  // ------------------------------------------------------------- persistence
  async availableBytes(): Promise<number | null> {
    try {
      const estimate = await navigator.storage?.estimate?.();
      return estimate?.quota === undefined || estimate.usage === undefined
        ? null : Math.max(0, estimate.quota - estimate.usage);
    } catch { return null; }
  }

  async persisted(): Promise<boolean> {
    if (this.backend === "memory") return false;
    try {
      if (navigator.storage?.persisted) return await navigator.storage.persisted();
    } catch {
      /* ignore */
    }
    return false;
  }

  async requestPersistence(): Promise<boolean> {
    if (this.backend === "memory") return false;
    try {
      if (navigator.storage?.persist) return await navigator.storage.persist();
    } catch {
      /* ignore */
    }
    return false;
  }
}

function partKey(key: string): string {
  return `${key}:part`;
}
