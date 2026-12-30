/** Resumable, chunked upload of one file. The session survives a failed attempt. */
import { api, ApiError } from "../../services/api";

export interface UploadSession {
  file: File;
  uploadId: string;
  chunkSize: number;
  chunkCount: number;
  /** First chunk the server has not acknowledged. */
  next: number;
  committed: boolean;
}

const RETRIES = 2;

export function isTransient(error: unknown): boolean {
  return error instanceof ApiError && (error.kind === "network" || (error.status ?? 0) >= 502);
}

export async function openSession(file: File, signal: AbortSignal): Promise<UploadSession> {
  const created = await api.media.createUpload(
    { filename: file.name, mime_type: file.type, total_bytes: file.size },
    signal,
  );
  return {
    file,
    uploadId: created.upload_id,
    chunkSize: created.chunk_size,
    chunkCount: created.chunk_count,
    next: 0,
    committed: false,
  };
}

/** `onSent` reports bytes the server has acknowledged: real progress only. */
export async function sendFile(
  session: UploadSession,
  signal: AbortSignal,
  onSent: (bytes: number) => void,
  retryDelayMs = 1000,
): Promise<void> {
  const { file, chunkSize } = session;
  onSent(Math.min(session.next * chunkSize, file.size));
  while (session.next < session.chunkCount) {
    const start = session.next * chunkSize;
    const chunk = file.slice(start, start + chunkSize);
    for (let attempt = 0; ; attempt += 1) {
      try {
        await api.media.putChunk(session.uploadId, session.next, chunk, signal);
        break;
      } catch (error) {
        if (signal.aborted || attempt >= RETRIES || !isTransient(error)) throw error;
        await new Promise<void>((resolve, reject) => {
          const onAbort = () => {
            clearTimeout(timer);
            reject(signal.reason ?? new DOMException("Aborted", "AbortError"));
          };
          const timer = setTimeout(() => {
            signal.removeEventListener("abort", onAbort);
            resolve();
          }, retryDelayMs);
          if (signal.aborted) {
            onAbort();
            return;
          }
          signal.addEventListener("abort", onAbort, { once: true });
        });
      }
    }
    session.next += 1;
    onSent(Math.min(session.next * chunkSize, file.size));
  }
}
