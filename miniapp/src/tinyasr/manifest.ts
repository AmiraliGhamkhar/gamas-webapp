/**
 * The pinned TinyASR runtime and model manifest.
 *
 * Everything here is metadata about the upstream project
 * (https://github.com/dkaraush/tinyasr), not its code: the exact file names,
 * byte sizes and SHA-256 digests of the artifacts a deployment must serve.
 * The bytes themselves are GPL-3.0-or-later and are therefore **never**
 * committed to this repository; `scripts/fetch_tinyasr_assets.py` downloads
 * them at deploy time and the model manager fetches them at runtime.
 *
 * Audio contract of the library (include/tinyasr.h): mono float32, 16 kHz,
 * [-1, 1]. The recognizer model is uncompressed `.tzf`; the deployment serves
 * the upstream `.gz` and the client decompresses it before `tinyasr_load`.
 */

export interface AssetFile {
  /** File name inside the configured base URL. */
  file: string;
  sha256: string;
  size: number;
  /** Absolute URL once the manifest has been resolved against a base. */
  url?: string;
}

export interface ModelDefinition {
  id: string;
  name: string;
  /** Language codes the model file carries, in its own order. */
  langs: string[];
  defaultLang: string;
  asr: AssetFile;
  vad: AssetFile;
  para: AssetFile;
}

export interface RuntimeFiles {
  wasm: AssetFile;
  wasmRelaxed: AssetFile;
  wasmMt: AssetFile;
  wasmMtRelaxed: AssetFile;
}

export interface TinyAsrManifest {
  /** `tinyasr_version()` of the pinned library (API + model-file version). */
  apiVersion: number;
  // The pinned artifacts report 9 (the header comment still says 8; the source
  // `src/lib.rs::version()` and the shipped wasm both return 9).
  /** Upstream commit every hash below was taken from. */
  upstreamCommit: string;
  license: string;
  models: ModelDefinition[];
  runtime: RuntimeFiles;
}

/** Upstream revision this integration was written and pinned against. */
export const TINYASR_COMMIT = "70dc7786290e6481693242ab9f296b6e446576e1";

const MODEL_BASE_DEFAULT = "/tinyasr/models/";
const WASM_BASE_DEFAULT = "/tinyasr/wasm/";

function envBase(name: string, fallback: string): string {
  const raw = import.meta.env[name];
  const value = typeof raw === "string" ? raw.trim() : "";
  return value || fallback;
}

export function modelBaseUrl(): string {
  return envBase("VITE_TINYASR_MODEL_BASE_URL", MODEL_BASE_DEFAULT).replace(/\/?$/, "/");
}

export function wasmBaseUrl(): string {
  return envBase("VITE_TINYASR_WASM_BASE_URL", WASM_BASE_DEFAULT).replace(/\/?$/, "/");
}

export function resolveAsset(base: string, file: string): string {
  return `${base.replace(/\/?$/, "/")}${file}`;
}

function asset(file: string, sha256: string, size: number): AssetFile {
  return { file, sha256, size };
}

/**
 * The single Persian-capable model TinyASR ships (`en-fa`, English + Persian).
 * The UI offers Persian and English; it never claims a dedicated
 * `TinyASR-fa` build that upstream does not publish.
 */
export function builtinManifest(
  modelBase: string = modelBaseUrl(),
  wasmBase: string = wasmBaseUrl(),
): TinyAsrManifest {
  const model = (file: string, sha256: string, size: number): AssetFile => ({
    ...asset(file, sha256, size),
    url: resolveAsset(modelBase, file),
  });
  const wasm = (file: string, sha256: string, size: number): AssetFile => ({
    ...asset(file, sha256, size),
    url: resolveAsset(wasmBase, file),
  });
  return {
    apiVersion: 9,
    upstreamCommit: TINYASR_COMMIT,
    license: "GPL-3.0-or-later",
    models: [
      {
        id: "en-fa",
        name: "فارسی و انگلیسی (TinyASR en-fa)",
        langs: ["en", "fa"],
        defaultLang: "fa",
        asr: model(
          "en-fa.tzf.gz",
          "026ec5da9f9eede7619f2c18e1fe2766a389dd6368f998572d2edc7cb9e36411",
          30_111_631,
        ),
        vad: model(
          "silero_vad.onnx.gz",
          "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
          1_936_861,
        ),
        para: model(
          "tinypar.tpar.gz",
          "e8b35212b43fd673de7fd86ced813fe44a2b126132a52b1c394d227e04917f4c",
          714_848,
        ),
      },
    ],
    runtime: {
      wasm: wasm(
        "tinyasr.wasm",
        "ef3850040ecbe7a8bddca33b6329f5614d516246224b0dbefcd0df827918c3cf",
        753_167,
      ),
      wasmRelaxed: wasm(
        "tinyasr-relaxed.wasm",
        "1ba95803c4a957b3af683220f527506dcb4eb73cc696824ec12f636d325a68c7",
        752_804,
      ),
      wasmMt: wasm(
        "tinyasr-mt.wasm",
        "0bbc879d1ae18945d96794e90379cb745122ee1c33574136558209068214bf3b",
        795_542,
      ),
      wasmMtRelaxed: wasm(
        "tinyasr-mt-relaxed.wasm",
        "7f2231623ab343ce1165753fbf19b2d1c8606830fa35adeec6b12ad63c1d283d",
        795_882,
      ),
    },
  };
}

/** Storage keys used by the repository and the model manager. */
export const STORAGE_KEYS = {
  asr: (modelId: string) => `asr:${modelId}`,
  vad: "vad:silero",
  para: "para:tinypar",
  wasm: (name: string) => `wasm:${name}`,
  draft: (id: string) => `draft:${id}`,
} as const;

export function shortHash(hash: string): string {
  return hash ? `${hash.slice(0, 12)}…` : "—";
}
