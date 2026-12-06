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

export function inspectMedia(blob: Blob, name = "source"): MediaInspection {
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

export async function decodeToMono16k(blob: Blob): Promise<DecodedMedia> {
  const inspection = inspectMedia(blob);
  const Ctor = audioContextCtor();
  if (!Ctor) {
    throw new MediaDecodeError("مرورگر شما رمزگشایی صدا را پشتیبانی نمی‌کند.");
  }

  let decoded: AudioBuffer;
  const context = new Ctor();
  try {
    const raw = await blob.arrayBuffer();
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
    void context.close().catch(() => undefined);
  }

  if (!Number.isFinite(decoded.duration) || decoded.duration <= 0) {
    throw new MediaDecodeError("مدت فایل معتبر نیست یا صدایی در آن نیست.");
  }
  if (decoded.duration > MAX_MEDIA_SECONDS) {
    throw new MediaDecodeError("فایل طولانی‌تر از یک ساعت است؛ برای حفاظت از حافظهٔ مرورگر پذیرفته نمی‌شود.");
  }

  const length = Math.max(1, Math.ceil(decoded.duration * 16000));
  const offline = new OfflineAudioContext(1, length, 16000);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start(0);
  const rendered = await offline.startRendering();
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
): Promise<MicrophoneCapture> {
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
  const context = new Ctor();
  try {
    const url = URL.createObjectURL(
      new Blob([RESAMPLER_WORKLET], { type: "text/javascript" }),
    );
    await context.audioWorklet.addModule(url);
    URL.revokeObjectURL(url);
    const source = context.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(context, "gamas-resampler");
    node.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (!signal?.aborted) onChunk(event.data);
    };
    source.connect(node);
    if (context.state === "suspended") await context.resume();

    let stopped = false;
    const stop = () => {
      if (stopped) return;
      stopped = true;
      signal?.removeEventListener("abort", stop);
      source.disconnect();
      node.disconnect();
      for (const track of stream.getTracks()) track.stop();
      void context.close().catch(() => undefined);
    };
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
