/**
 * Browser-side media decoding for local transcription.
 *
 * The source file never leaves the device: it is decoded with the browser's
 * own demuxer/decoder and resampled to the mono float32 16 kHz stream that
 * TinyASR consumes. Video files go through the same `decodeAudioData` path
 * (the browser extracts the audio track); an undecodable file is reported as a
 * retryable decode failure, never uploaded anywhere.
 */

export class UnsupportedMediaError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UnsupportedMediaError";
  }
}

export class MediaDecodeError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "MediaDecodeError";
  }
}

const AUDIO_EXTENSIONS = ["mp3", "wav", "m4a", "aac", "flac", "ogg", "oga", "opus", "weba"];
const VIDEO_EXTENSIONS = ["mp4", "m4v", "mkv", "mov", "webm", "avi", "ogv"];

/**
 * One hour. The library's file API takes the whole PCM buffer, so a longer
 * file would need roughly 230 MB of float32 samples plus the decoded buffer —
 * too much for a phone. This is a memory guard, not a speech limit.
 */
export const MAX_MEDIA_SECONDS = 60 * 60;
// Full-file WebAudio decoding is not streaming. Refuse large compressed input
// before arrayBuffer(), and bound decoded/resampled allocations separately.
export const MAX_MEDIA_BYTES = 64 * 1024 * 1024;
export const MAX_DECODED_BYTES = 256 * 1024 * 1024;

export function validatePcm(decoded: DecodedMedia): void {
  if (decoded.sampleRate !== 16000 || !Number.isFinite(decoded.durationSec) ||
      decoded.durationSec <= 0 || decoded.durationSec > MAX_MEDIA_SECONDS ||
      !decoded.pcm.length || decoded.pcm.length > MAX_MEDIA_SECONDS * 16000 ||
      Math.abs(decoded.pcm.length / 16000 - decoded.durationSec) > 0.1) {
    throw new MediaDecodeError("صدای خالی، نامعتبر یا طولانی‌تر از یک ساعت پذیرفته نمی‌شود.");
  }
}


export interface DecodedMedia {
  pcm: Float32Array;
  durationSec: number;
  sampleRate: 16000;
}

export interface MediaInspection {
  kind: "audio" | "video";
  name: string;
  size: number;
  durationSec?: number;
}

export function extensionOf(name: string): string {
  const clean = name.split("?")[0].split("#")[0];
  const dot = clean.lastIndexOf(".");
  return dot >= 0 ? clean.slice(dot + 1).toLowerCase() : "";
}

export function inspectMedia(blob: Blob, name = (blob as File).name || "source"): MediaInspection {
  if (!blob.size) throw new MediaDecodeError("فایل خالی است.");
  if (blob.size > MAX_MEDIA_BYTES) throw new MediaDecodeError("حجم فایل بیش از ۶۴ مگابایت است؛ ابتدا آن را کوتاه کنید.");
  const type = (blob.type || "").toLowerCase();
  const ext = extensionOf(name);
  let kind: "audio" | "video" | null = null;
  if (type.startsWith("audio/")) kind = "audio";
  else if (type.startsWith("video/")) kind = "video";
  else if (AUDIO_EXTENSIONS.includes(ext)) kind = "audio";
  else if (VIDEO_EXTENSIONS.includes(ext)) kind = "video";
  if (!kind) {
    throw new UnsupportedMediaError(
      "فرمت فایل پشتیبانی نمی‌شود. فایل صوتی یا ویدیویی انتخاب کنید (MP3، WAV، M4A، MP4، WebM و…).",
    );
  }
  return { kind, name, size: blob.size };
}

function audioContextCtor(): typeof AudioContext | null {
  if (typeof window === "undefined") return null;
  const ctor =
    window.AudioContext ??
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  return ctor ?? null;
}

/** Best-effort native metadata preflight; decodeAudioData remains authoritative.
 * This can refuse a known over-hour file without allocating its entire buffer.
 * Codec/metadata failure is not silently advertised as successful decoding.
 */
export async function probeMediaDuration(blob: Blob, signal?: AbortSignal): Promise<number | null> {
  if (signal?.aborted) throw new DOMException("Cancelled", "AbortError");
  if (typeof Audio === "undefined" || typeof URL.createObjectURL !== "function") return null;
  const audio = new Audio();
  if (!audio.canPlayType(blob.type)) return null;
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    let finished = false;
    const finish = (error?: Error) => {
      if (finished) return;
      finished = true;
      const duration = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : null;
      clearTimeout(timer);
      signal?.removeEventListener("abort", abort);
      audio.onloadedmetadata = null; audio.onerror = null;
      audio.removeAttribute("src"); audio.load();
      URL.revokeObjectURL(url);
      if (error) reject(error); else resolve(duration);
    };
    const abort = () => finish(new DOMException("Cancelled", "AbortError"));
    const timer = setTimeout(() => finish(), 5000);
    signal?.addEventListener("abort", abort, { once: true });
    audio.preload = "metadata";
    audio.onloadedmetadata = () => finish(); audio.onerror = () => finish();
    audio.src = url;
  });
}

export async function decodeToMono16k(blob: Blob, signal?: AbortSignal): Promise<DecodedMedia> {
  const inspection = inspectMedia(blob, (blob as File).name || "source");
  const checkCancelled = () => { if (signal?.aborted) throw new DOMException("Cancelled", "AbortError"); };
  checkCancelled();
  const duration = await probeMediaDuration(blob, signal);
  checkCancelled();
  if (duration !== null && duration > MAX_MEDIA_SECONDS) {
    throw new MediaDecodeError("فایل طولانی‌تر از یک ساعت است؛ ابتدا آن را کوتاه کنید.");
  }
  const Ctor = audioContextCtor();
  if (!Ctor) {
    throw new MediaDecodeError("مرورگر شما رمزگشایی صدا را پشتیبانی نمی‌کند.");
  }

  let decoded: AudioBuffer;
  let context: AudioContext;
  try { context = new Ctor(); }
  catch { throw new MediaDecodeError("حافظه یا رمزگشای صوتی در دسترس نیست."); }
  try {
    const raw = await blob.arrayBuffer();
    checkCancelled();
    try {
      decoded = await context.decodeAudioData(raw);
    } catch (error) {
      throw new MediaDecodeError(
        `رمزگشایی ${inspection.kind === "video" ? "صدای ویدیو" : "فایل صوتی"} ممکن نشد: ${
          error instanceof Error ? error.message : "کدک پشتیبانی نمی‌شود"
        }`,
      );
    }
  } finally {
    await context.close().catch(() => undefined);
  }
  checkCancelled();

  if (!decoded.numberOfChannels || !decoded.length || !Number.isFinite(decoded.duration) || decoded.duration <= 0) {
    throw new MediaDecodeError("مدت فایل معتبر نیست یا صدایی در آن نیست.");
  }
  if (decoded.duration > MAX_MEDIA_SECONDS) {
    throw new MediaDecodeError("فایل طولانی‌تر از یک ساعت است؛ برای حفاظت از حافظهٔ مرورگر پذیرفته نمی‌شود.");
  }

  if (decoded.length * decoded.numberOfChannels * 4 > MAX_DECODED_BYTES) {
    throw new MediaDecodeError("صدای رمزگشایی‌شده برای حافظهٔ مرورگر بزرگ است؛ فایل را کوتاه کنید.");
  }
  if (typeof OfflineAudioContext === "undefined") throw new MediaDecodeError("بازنمونه‌برداری صوت در این مرورگر در دسترس نیست.");
  const length = Math.max(1, Math.ceil(decoded.duration * 16000));
  const offline = new OfflineAudioContext(1, length, 16000);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start(0);
  const rendered = await offline.startRendering();
  source.disconnect();
  source.buffer = null;
  checkCancelled();
  // getChannelData returns a view on the rendered buffer; copy it so the caller
  // owns the only reference before the buffer is collected.
  return {
    pcm: new Float32Array(rendered.getChannelData(0)),
    durationSec: decoded.duration,
    sampleRate: 16000,
  };
}

// ------------------------------------------------------------------- microphone
// A 16 kHz resampler worklet: the model was trained on raw microphone audio at
// the device rate, so we keep the browser's processing off and resample here.
const RESAMPLER_WORKLET = `
class GamasResampler extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.buf = new Float32Array(0);
    this.pos = 0;
  }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel || !channel.length) return true;
    const merged = new Float32Array(this.buf.length + channel.length);
    merged.set(this.buf);
    merged.set(channel, this.buf.length);
    this.buf = merged;
    let out = [];
    while (this.pos + 1 < this.buf.length) {
      const i = Math.floor(this.pos);
      const f = this.pos - i;
      const a = this.buf[i];
      const b = this.buf[i + 1];
      out.push(a + (b - a) * f);
      this.pos += this.ratio;
      if (out.length >= 640) {
        const chunk = Float32Array.from(out);
        this.port.postMessage(chunk, [chunk.buffer]);
        out = [];
      }
    }
    if (this.pos > 4096) {
      const keep = Math.max(0, Math.floor(this.pos) - 4);
      this.buf = this.buf.subarray(keep);
      this.pos -= keep;
    }
    if (out.length) {
      const chunk = Float32Array.from(out);
      this.port.postMessage(chunk, [chunk.buffer]);
    }
    return true;
  }
}
registerProcessor("gamas-resampler", GamasResampler);
`;

export interface MicrophoneCapture {
  stop: () => void;
}

export async function openMicrophone(
  onChunk: (pcm: Float32Array) => void,
  signal?: AbortSignal,
  onEnded?: () => void,
): Promise<MicrophoneCapture> {
  if (signal?.aborted) throw new DOMException("Cancelled", "AbortError");
  if (!navigator.mediaDevices?.getUserMedia) {
    throw new MediaDecodeError("میکروفون در این مرورگر در دسترس نیست.");
  }
  const Ctor = audioContextCtor();
  if (!Ctor) {
    throw new MediaDecodeError("AudioContext در این مرورگر در دسترس نیست.");
  }
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      echoCancellation: false,
      noiseSuppression: false,
      autoGainControl: false,
    },
  });
  if (signal?.aborted) { stream.getTracks().forEach(track => track.stop()); throw new DOMException("Cancelled", "AbortError"); }
  let context: AudioContext;
  try { context = new Ctor(); } catch (error) { stream.getTracks().forEach(track => track.stop()); throw error; }
  try {
    const url = URL.createObjectURL(
      new Blob([RESAMPLER_WORKLET], { type: "text/javascript" }),
    );
    try {
      if (!context.audioWorklet || typeof AudioWorkletNode === "undefined") throw new MediaDecodeError("AudioWorklet در دسترس نیست؛ از فایل صوتی استفاده کنید.");
      await context.audioWorklet.addModule(url);
    } finally { URL.revokeObjectURL(url); }
    if (signal?.aborted) throw new DOMException("Cancelled", "AbortError");
    const source = context.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(context, "gamas-resampler");
    let samples = 0;
    let stopped = false;
    node.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (stopped || signal?.aborted) return;
      samples += event.data.length;
      if (samples > MAX_MEDIA_SECONDS * 16000) { stop(); return; }
      onChunk(event.data);
    };
    source.connect(node);
    if (context.state === "suspended") await context.resume();

    const stop = () => {
      if (stopped) return;
      stopped = true;
      signal?.removeEventListener("abort", stop);
      window.removeEventListener("pagehide", stop);
      clearTimeout(limitTimer);
      node.port.onmessage = null;
      node.port.close();
      source.disconnect();
      node.disconnect();
      for (const track of stream.getTracks()) track.stop();
      void context.close().catch(() => undefined);
      onEnded?.();
    };
    const limitTimer = setTimeout(stop, MAX_MEDIA_SECONDS * 1000);
    window.addEventListener("pagehide", stop, { once: true });
    if (signal) {
      if (signal.aborted) stop();
      else signal.addEventListener("abort", stop, { once: true });
    }
    return { stop };
  } catch (error) {
    for (const track of stream.getTracks()) track.stop();
    void context.close().catch(() => undefined);
    throw error;
  }
}
