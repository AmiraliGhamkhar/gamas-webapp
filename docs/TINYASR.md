# Local TinyASR speech recognition

The miniapp can transcribe Persian (and English) speech **entirely in the
browser**. The audio or video file never leaves the device: it is decoded with
the browser's own demuxer/decoder, resampled to mono float32 16 kHz, and fed to
the TinyASR WebAssembly runtime inside a Web Worker. Only the edited transcript
text could ever be sent to the backend, and only when the user asks for it.

Upstream project: <https://github.com/dkaraush/tinyasr>, pinned commit
`70dc7786290e6481693242ab9f296b6e446576e1`. Every function, file name and
worker message below was read from that source (`include/tinyasr.h`,
`web/index.html`, `web/wasm/src/lib.rs`); nothing is invented.

The pinned wasm reports `tinyasr_version() == 9` (`src/lib.rs::version()`); the
header comment still says 8. The manifest therefore pins `apiVersion: 9`.

## Architecture

| Layer | File | Responsibility |
| --- | --- | --- |
| Manifest | `miniapp/src/tinyasr/manifest.ts` | Pinned commit, file names, byte sizes, SHA-256, default base URLs, storage keys. |
| Storage | `miniapp/src/tinyasr/storage.ts` | OPFS bytes with an IndexedDB blob fallback and in-memory last resort; metadata always in IndexedDB. |
| Integrity | `miniapp/src/tinyasr/integrity.ts` | SHA-256 (WebCrypto with a synchronous fallback). |
| Download | `miniapp/src/tinyasr/download.ts` | Resumable (`Range`), cancellable, hash-verified download; partial bytes kept under a `:part` key. |
| Media | `miniapp/src/tinyasr/media.ts` | Browser-side decode to mono f32 16 kHz, format inspection, AudioWorklet microphone resampler. |
| Worker | `miniapp/src/tinyasr/worker.ts` + `glue.ts` | WASM instantiation, model load, `tinyasr_file_*` and `tinyasr_session_*` calls, event streaming. |
| Protocol | `miniapp/src/tinyasr/protocol.ts` | The real worker messages and the library's JSON events; transcript assembly. |
| Session | `miniapp/src/tinyasr/session.ts` | Orchestration: capabilities, variant choice, install, file/live jobs, drafts. |
| UI | `miniapp/src/features/tinyasr/*` | Model manager, transcription workspace, transcript editor, booklet settings. |

### Worker protocol (mirrors the upstream demo)

To the worker: `init` `{wasm, vad?, para?, threads, shared}`, `model` `{id, key,
bytes, langs}`, `file` `{id, key, pcm, langs}`, `start` `{id, key, langs,
startLang?}`, `audio` `{id, pcm}`, `stop`, `cancel` `{id?}`.

From the worker: `ready` `{threads, version}`, `loaded` `{id, key, ms}`,
`events` `{id, ev}`, `progress` `{id, done, lang}`, `filedone` `{id, rtf, lang}`,
`stopped`, `error` `{text}`.

Events are the library's own JSON: `commit`, `replace` (paragraph rewrite),
`partial`, `language`, `eou`. `partial` is preview-only and never becomes part
of the saved text.

### Threading

`crossOriginIsolated` **and** `SharedArrayBuffer` are required before a `-mt`
build is selected. Otherwise the page uses `tinyasr.wasm` (or the
relaxed-SIMD build) single-threaded. The variant order is `mt-relaxed`, `mt`,
`relaxed`, `single`, and a failed instantiation falls through to the next
variant. Shared linear memory is only requested for the `mt` variants.

For an `-mt` build the worker starts up to three helper workers on the shared
memory (own stack + TLS, the documented six-slot control block). If any helper
fails to start, the build still runs with a serial host parallel-for — correct,
just single-threaded. A helper that dies mid-run makes the step fail loudly so
the page can retry rather than silently returning wrong text.

The upstream demo adds COOP/COEP response headers through a service worker to
obtain `crossOriginIsolated`. This app does not install that service worker;
multithreading is therefore opt-in by deployment headers, and the single-thread
path is the default. See `docs/DEPLOYMENT.md`.

### Persistence

Bytes are written to OPFS when `navigator.storage.getDirectory()` exists, to
IndexedDB blobs otherwise, and to memory as a last resort (the UI labels the
backend honestly). A completed file's metadata is written only after the full
SHA-256 matches, so an interrupted write can never be reported as installed.
Partial downloads keep their bytes plus a `partSize` metadata row; a retry
sends `Range: bytes=<partSize>-` and appends on `206`, or starts over on `200`.
The browser HTTP cache is never treated as permanent storage.

Transcript drafts live in a separate IndexedDB database and are never uploaded.

## License

TinyASR's library **and** model files are GPL-3.0-or-later. This repository is
`Proprietary`, so the GPL artifacts are **not** committed and **not** bundled
into the app build. `scripts/fetch_tinyasr_assets.py` downloads exactly the
pinned files (commit, size and SHA-256 verified) into the gitignored
`miniapp/public/tinyasr/` directory at development/deploy time. Any
redistribution of the fetched files must comply with GPL-3.0-or-later, including
source-release obligations. The upstream model also attributes YODAS v3
(CC BY 3.0) and Silero VAD (MIT).

## Booklet generation

`API_CONTRACT.md` § *Booklet jobs* is explicit: there are **no** `/api/v1/jobs`
endpoints, and no API may call the generation boundary synchronously or claim
web generation is available. The transcript editor therefore saves drafts
locally, offers copy/plain-text export, and the booklet panel states this
truth. Cloud generation would require internet plus a backend job endpoint that
does not exist yet. No endpoint was invented.

## Tests and what they do not prove

`miniapp/src/test/tinyasr.test.ts` covers SHA-256, the pinned manifest,
transcript assembly, the storage fallback, resumable/corrupt/cancelled
downloads, unsupported media, the single-thread fallback and worker failure
propagation. It runs in jsdom with an injected fake worker.

Outside jsdom, the glue was exercised against the real pinned artifacts in
Node: `tinyasr.wasm` instantiates with `{ env: { now } }`, reports version 9,
and `tinyasr_load` accepts the gunzipped `en-fa.tzf` + `silero_vad.onnx` and
rejects a corrupt model with a reason instead of crashing. That is not a
browser test.

It does **not** verify real browser behaviour: OPFS writes, IndexedDB fallback
selection, AudioWorklet microphone resampling, `decodeAudioData` of real media,
`crossOriginIsolated` threading, download resumption against a real server, or
transcription accuracy on real speech. Those need a real browser on
representative desktop and mobile hardware; the feature is not claimed
production-ready.

No device benchmark was run in this environment. The workspace reports the
real-time factor (`elapsed / audio duration`) and the transcript duration, but
memory use and absolute transcription time on representative phones and
desktops are still to be measured. The one-hour cap in `media.ts` is a memory
guard, not a measured limit.
