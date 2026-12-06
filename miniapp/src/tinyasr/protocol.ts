/**
 * The worker protocol and the pure transcript assembly around it.
 *
 * The request/response shapes mirror the actual TinyASR browser build's
 * messages (`init`, `model`, `file`, `start`, `audio`, `stop` plus an explicit
 * `cancel` for the app's own lifecycle). The event shapes are the library's
 * documented JSON events, not invented ones.
 */

export interface TranscriptWord {
  text: string;
  start: number;
  end: number;
  /** Word pieces joined without a space (e.g. Khmer syllables). */
  join?: boolean;
}

export type TinyAsrEvent =
  | { type: "commit"; words: TranscriptWord[] }
  | { type: "replace"; words: TranscriptWord[] }
  | { type: "partial"; open: TranscriptWord[]; tail: TranscriptWord[] }
  | { type: "language"; lang: string }
  | { type: "eou"; at: number; p: number };

export interface TranscriptSegment {
  start: number;
  end: number;
  text: string;
}

export interface Transcript {
  text: string;
  words: TranscriptWord[];
  segments: TranscriptSegment[];
  lang: string | null;
}

export interface WorkerInitMessage {
  type: "init";
  wasm: ArrayBuffer;
  /** Thread count; >1 requires a `-mt` build and a cross-origin isolated page. */
  threads: number;
  /** Whether the wasm linear memory may be shared across workers. */
  shared?: boolean;
}

export interface WorkerModelMessage {
  type: "model";
  id: string;
  key: string;
  bytes: ArrayBuffer;
  /** Language codes carried by the model, in the library's order. */
  langs: string[];
  /** Silero VAD model bytes, handed to `tinyasr_load`. */
  vad?: ArrayBuffer;
  /** tinypar paragraph-model bytes, handed to `tinyasr_set_para`. */
  para?: ArrayBuffer;
}

export interface WorkerFileMessage {
  type: "file";
  id: string;
  key: string;
  pcm: Float32Array;
  langs: string;
}

export interface WorkerStartMessage {
  type: "start";
  id: string;
  key: string;
  langs: string;
  startLang?: string;
}

export interface WorkerAudioMessage {
  type: "audio";
  id: string;
  pcm: Float32Array;
}

export interface WorkerStopMessage {
  type: "stop";
}

export interface WorkerCancelMessage {
  type: "cancel";
  id?: string;
}

export interface WorkerDisposeMessage {
  type: "dispose";
}

export type WorkerRequest =
  | WorkerInitMessage
  | WorkerModelMessage
  | WorkerFileMessage
  | WorkerStartMessage
  | WorkerAudioMessage
  | WorkerStopMessage
  | WorkerCancelMessage
  | WorkerDisposeMessage;

export interface WorkerReadyMessage {
  type: "ready";
  threads: number;
  version: number;
}

export interface WorkerLoadedMessage {
  type: "loaded";
  id: string;
  key: string;
  ms: number;
}

export interface WorkerEventsMessage {
  type: "events";
  id: string;
  ev: TinyAsrEvent[];
}

export interface WorkerProgressMessage {
  type: "progress";
  id: string;
  done: number;
  lang: string | null;
}

export interface WorkerFileDoneMessage {
  type: "filedone";
  id: string;
  rtf: number;
  lang: string | null;
}

export interface WorkerStoppedMessage {
  type: "stopped";
}

export interface WorkerErrorMessage {
  type: "error";
  text: string;
}

export type WorkerResponse =
  | WorkerReadyMessage
  | WorkerLoadedMessage
  | WorkerEventsMessage
  | WorkerProgressMessage
  | WorkerFileDoneMessage
  | WorkerStoppedMessage
  | WorkerErrorMessage;

export function wordsToText(words: TranscriptWord[]): string {
  let out = "";
  for (const word of words) {
    if (word.text === "\n") {
      out += "\n";
      continue;
    }
    if (word.text === "\n\n") {
      out += "\n\n";
      continue;
    }
    if (out && !word.join && !out.endsWith("\n") && !out.endsWith(" ")) out += " ";
    out += word.text;
  }
  return out;
}

function segmentsFromWords(words: TranscriptWord[]): TranscriptSegment[] {
  const out: TranscriptSegment[] = [];
  let group: TranscriptWord[] = [];
  const flush = () => {
    const segment = segmentFrom(group);
    if (segment) out.push(segment);
    group = [];
  };
  for (const word of words) {
    if (word.text === "\n\n") {
      flush();
      continue;
    }
    group.push(word);
  }
  flush();
  return out;
}

function segmentFrom(words: TranscriptWord[]): TranscriptSegment | null {
  const timed = words.filter((word) => word.text !== "\n" && word.text !== "\n\n");
  if (!timed.length) return null;
  const text = wordsToText(words).trim();
  if (!text) return null;
  return {
    start: timed[0].start,
    end: timed[timed.length - 1].end,
    text,
  };
}

/**
 * Fold the library's streaming events into one editable transcript.
 *
 * `commit` appends a finished piece, `replace` swaps the last paragraph (the
 * paragraph model's full-context rewrite), `partial` is shown live but never
 * becomes part of the saved text.
 */
export function eventsToTranscript(events: TinyAsrEvent[]): Transcript {
  let words: TranscriptWord[] = [];
  let segments: TranscriptSegment[] = [];
  let lang: string | null = null;

  for (const event of events) {
    switch (event.type) {
      case "commit": {
        words = words.concat(event.words);
        const segment = segmentFrom(event.words);
        if (segment) segments.push(segment);
        break;
      }
      case "replace": {
        // tinypar's rewrite replaces every committed word of the session with
        // full-context paragraphs, so both the words and the segment list are
        // rebuilt from the event.
        words = event.words.slice();
        segments = segmentsFromWords(words);
        break;
      }
      case "language":
        lang = event.lang;
        break;
      case "partial":
      case "eou":
        break;
    }
  }

  return {
    text: wordsToText(words).trim(),
    words,
    segments,
    lang,
  };
}

/** The words a live (not yet committed) view should append to the transcript. */
export function partialWords(events: TinyAsrEvent[]): TranscriptWord[] {
  let open: TranscriptWord[] = [];
  let tail: TranscriptWord[] = [];
  for (const event of events) {
    if (event.type === "partial") {
      open = event.open;
      tail = event.tail;
    }
  }
  return open.concat(tail);
}

export function isWorkerResponse(value: unknown): value is WorkerResponse {
  if (!value || typeof value !== "object") return false;
  const type = (value as { type?: unknown }).type;
  return (
    type === "ready" ||
    type === "loaded" ||
    type === "events" ||
    type === "progress" ||
    type === "filedone" ||
    type === "stopped" ||
    type === "error"
  );
}
