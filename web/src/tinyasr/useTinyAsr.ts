/**
 * React binding for the local TinyASR session: model availability, install
 * progress/cancellation, transcription and local drafts.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AsrSession,
  createSession,
  type AsrCapabilities,
  type FileJobResult,
  type InstallProgress,
  type WorkerFactory,
} from "./session";
import { tinyAsrRuntime } from "./runtimeManager";
import { builtinManifest, type ModelDefinition } from "./manifest";
import type { ModelMetadata } from "./storage";
import type { SessionCallbacks } from "./session";
import {
  deleteDraft,
  listDrafts,
  newDraftId,
  saveDraft,
  type TranscriptDraft,
} from "./drafts";
import {
  decodeToMono16k,
  inspectMedia,
  MediaDecodeError,
  type DecodedMedia,
} from "./media";

export type ModelStatus = "not-installed" | "partial" | "downloading" | "verifying" | "installed" | "ephemeral" | "update-available" | "corrupt" | "initializing" | "ready" | "error" | "unsupported";

export interface ModelView {
  def: ModelDefinition;
  meta: ModelMetadata | null;
  status: ModelStatus;
  progress: { loaded: number; total: number } | null;
  error: string | null;
}

export type TranscribePhase = "idle" | "decoding" | "running" | "done" | "error";

export interface UseTinyAsr {
  session: AsrSession | null;
  capabilities: AsrCapabilities | null;
  models: ModelView[];
  install: (modelId: string) => Promise<void>;
  cancelInstall: () => void;
  removeModel: (modelId: string) => Promise<void>;
  verifyModel: (modelId: string) => Promise<void>;
  clearCache: () => Promise<void>;
  transcribe: (
    source: Blob,
    langs: string[],
    callbacks?: SessionCallbacks,
  ) => Promise<FileJobResult>;
  phase: TranscribePhase;
  error: string | null;
  mediaError: string | null;
  drafts: TranscriptDraft[];
  saveDraft: (draft: Omit<TranscriptDraft, "id" | "createdAt" | "updatedAt"> & Partial<Pick<TranscriptDraft, "id" | "createdAt">>) => Promise<TranscriptDraft>;
  removeDraft: (id: string) => Promise<void>;
  refreshDrafts: () => Promise<void>;
  dispose: () => void;
}

export function useTinyAsr(workerFactory?: WorkerFactory): UseTinyAsr {
  const manifest = useMemo(() => builtinManifest(), []);
  const sessionRef = useRef<AsrSession | null>(null);
  const transcribing = useRef(false);
  const decodeAbort = useRef<AbortController | null>(null);
  const installControllers = useRef(new Map<string, AbortController>());
  const [session, setSession] = useState<AsrSession | null>(null);
  const [capabilities, setCapabilities] = useState<AsrCapabilities | null>(null);
  const [models, setModels] = useState<ModelView[]>([]);
  const [phase, setPhase] = useState<TranscribePhase>("idle");
  const [error, setError] = useState<string | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<TranscriptDraft[]>([]);

  // Session bootstrap runs once per mount. The injected worker factory is
  // read through a ref (captured at mount) so the effect does not depend on
  // it; `manifest` is memoized empty, so its models never change.
  const factoryRef = useRef(workerFactory);
  useEffect(() => {
    factoryRef.current = workerFactory;
  });
  useEffect(() => {
    let cancelled = false;
    const factory = factoryRef.current;
    const acquired = factory ? createSession(factory) : tinyAsrRuntime.acquire();
    void (async () => {
      try {
        const created = await acquired;
        if (cancelled) {
          if (factory) created.dispose();
          return;
        }
        sessionRef.current = created;
        setSession(created);
        const caps = created.capabilities();
        setCapabilities(caps);
        if (!caps.worker || !caps.wasm) setError("مرورگر از WebAssembly یا Web Worker پشتیبانی نمی‌کند؛ از مرورگر به‌روز یا رونوشت متنی استفاده کنید.");
        await refreshModels(created, manifest.models, setModels);
      } catch (error) {
        if (!cancelled) {
          setError(error instanceof Error ? error.message : String(error));
        }
      }
    })();
    void refreshDraftList(setDrafts);
    return () => {
      cancelled = true;
      for (const controller of installControllers.current.values()) controller.abort();
      decodeAbort.current?.abort();
      // Navigation cancels active work but retains an idle loaded model briefly.
      if (transcribing.current) sessionRef.current?.cancel();
      if (factory) sessionRef.current?.dispose();
      else tinyAsrRuntime.release();
      sessionRef.current = null;
    };
  }, [manifest.models]);

  const install = useCallback(
    async (modelId: string) => {
      const current = sessionRef.current;
      if (!current || installControllers.current.size) return;
      const controller = new AbortController();
      installControllers.current.set(modelId, controller);
      setModels((rows) =>
        rows.map((row) =>
          row.def.id === modelId
            ? { ...row, status: "downloading", error: null, progress: { loaded: 0, total: row.def.asr.size } }
            : row,
        ),
      );
      try {
        await current.installModel(modelId, (progress: InstallProgress) => {
          setModels((rows) =>
            rows.map((row) =>
              row.def.id === modelId
                ? { ...row, status: progress.phase === "initializing" ? "initializing" : progress.phase === "verifying" ? "verifying" : "downloading", progress: { loaded: progress.loaded, total: progress.total } }
                : row,
            ),
          );
        }, controller.signal);
        await refreshModels(current, manifest.models, setModels);
      } catch (installError) {
        const message = installError instanceof Error ? installError.message : String(installError);
        setModels((rows) =>
          rows.map((row) => (row.def.id === modelId ? { ...row, status: controller.signal.aborted ? "partial" : "error", error: message } : row)),
        );
      } finally {
        installControllers.current.delete(modelId);
      }
    },
    [manifest.models],
  );

  const cancelInstall = useCallback(() => {
    for (const controller of installControllers.current.values()) controller.abort();
    // Keep admission closed until each aborted operation settles in finally.
  }, []);

  const removeModel = useCallback(
    async (modelId: string) => {
      const current = sessionRef.current;
      if (!current) return;
      await current.deleteModel(modelId);
      await refreshModels(current, manifest.models, setModels);
    },
    [manifest.models],
  );

  const verifyModel = useCallback(
    async (_modelId: string) => {
      const current = sessionRef.current;
      if (!current) return;
      await refreshModels(current, manifest.models, setModels);
    },
    [manifest.models],
  );

  const clearCache = useCallback(async () => {
    const current = sessionRef.current;
    if (!current) return;
    await current.clearCache();
    await refreshModels(current, manifest.models, setModels);
  }, [manifest.models]);

  const transcribe = useCallback(
    async (source: Blob, langs: string[], callbacks?: SessionCallbacks) => {
      const current = sessionRef.current;
      if (!current) throw new Error("موتور محلی آماده نیست");
      if (transcribing.current) throw new Error("پردازش دیگری در حال اجرا است.");
      transcribing.current = true;
      const controller = new AbortController();
      decodeAbort.current = controller;
      setPhase("decoding");
      setError(null);
      setMediaError(null);
      try {
        inspectMedia(source);
      } catch (error) {
        const message = error instanceof Error ? error.message : "فرمت فایل پشتیبانی نمی‌شود.";
        setMediaError(message);
        setPhase("error");
        transcribing.current = false;
        throw error;
      }
      // Warm the decoder before reporting progress: a decode failure must be
      // retryable and must never reach the recognizer.
      let decoded: DecodedMedia;
      try {
        decoded = await decodeToMono16k(source, controller.signal);
      } catch (error) {
        const message =
          error instanceof MediaDecodeError
            ? error.message
            : "رمزگشایی فایل ممکن نشد. فرمت را بررسی کنید و دوباره تلاش کنید.";
        setMediaError(message);
        setPhase("error");
        transcribing.current = false;
        throw error instanceof Error ? error : new Error(message);
      }
      setPhase("running");
      try {
        const result = await current.transcribePcm(decoded, langs, callbacks);
        setPhase("done");
        return result;
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        setError(message);
        setModels(rows => rows.map(row => row.status === "ready" ? { ...row, status: "installed" } : row));
        setPhase("error");
        throw error;
      } finally { transcribing.current = false; decodeAbort.current = null; }
    },
    [],
  );

  const persistDraft = useCallback(
    async (draft: Omit<TranscriptDraft, "id" | "createdAt" | "updatedAt"> & Partial<Pick<TranscriptDraft, "id" | "createdAt">>) => {
      const now = Date.now();
      const saved: TranscriptDraft = {
        ...draft,
        id: draft.id ?? newDraftId(),
        createdAt: draft.createdAt ?? now,
        updatedAt: now,
      };
      await saveDraft(saved);
      await refreshDraftList(setDrafts);
      return saved;
    },
    [],
  );

  const removeDraft = useCallback(async (id: string) => {
    await deleteDraft(id);
    await refreshDraftList(setDrafts);
  }, []);

  const refreshDrafts = useCallback(async () => {
    await refreshDraftList(setDrafts);
  }, []);

  const dispose = useCallback(() => {
    if (workerFactory) {
      sessionRef.current?.dispose();
    } else {
      tinyAsrRuntime.reset();
    }
    sessionRef.current = null;
  }, [workerFactory]);

  return {
    session,
    capabilities,
    models,
    install,
    cancelInstall,
    removeModel,
    verifyModel,
    clearCache,
    transcribe,
    phase,
    error,
    mediaError,
    drafts,
    saveDraft: persistDraft,
    removeDraft,
    refreshDrafts,
    dispose,
  };
}

async function refreshDraftList(setDrafts: (drafts: TranscriptDraft[]) => void): Promise<void> {
  setDrafts(await listDrafts());
}

async function refreshModels(
  session: AsrSession,
  defs: ModelDefinition[],
  setModels: (rows: ModelView[]) => void,
): Promise<void> {
  const allMetadata = await session.repo.listMetadata();
  const rows = await Promise.all(
    defs.map(async (def): Promise<ModelView> => {
      const verified = await session.verifyInstalled(def.id);
      const prior = allMetadata.filter((row) => (row.key === `asr:${def.id}` || row.key.startsWith(`asr:${def.id}:`)) && row.key !== verified.metadata?.key)
        .sort((a, b) => b.downloadedAt - a.downloadedAt)[0] ?? null;
      const meta = verified.metadata ?? prior;
      const caps = session.capabilities();
      const status: ModelStatus = !caps.worker || !caps.wasm ? "unsupported"
        : verified.metadata?.partSize ? "partial"
        : verified.installed ? (session.repo.backend === "memory" ? "ephemeral" : session.loadedModelKey?.startsWith(`asr:${def.id}:`) && session.isReady() ? "ready" : "installed")
        : verified.corrupted ? "corrupt" : prior ? "update-available" : "not-installed";
      return { def, meta, status, progress: null, error: null };
    }),
  );
  setModels(rows);
}
