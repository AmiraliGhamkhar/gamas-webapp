# Local TinyASR speech recognition

The web app can transcribe Persian (and English) speech **entirely in the
browser**. The audio or video file never leaves the device: it is decoded with
the browser's own demuxer/decoder, resampled to mono float32 16 kHz, and fed to
the TinyASR WebAssembly runtime inside a Web Worker. Only the edited transcript
text could ever be sent to the backend, and only when the user asks for it.

This guide covers the browser path. The separate `/app/media` page uploads a
file for server-side recognition; see
[Media, privacy and retention](../ARCHITECTURE.md#media-privacy-and-retention).

Upstream project: <https://github.com/dkaraush/tinyasr>, pinned commit
`70dc7786290e6481693242ab9f296b6e446576e1`. Every function, file name and
worker message below was read from that source (`include/tinyasr.h`,
`web/index.html`, `web/wasm/src/lib.rs`); nothing is invented.

The pinned wasm reports `tinyasr_version() == 9` (`src/lib.rs::version()`); the
header comment still says 8. The manifest therefore pins `apiVersion: 9`.

## Architecture

| Layer | File | Responsibility |
| --- | --- | --- |
| Manifest | `web/src/tinyasr/manifest.ts` | Pinned commit, file names, byte sizes, SHA-256, default base URLs, storage keys. |
| Storage | `web/src/tinyasr/storage.ts` | OPFS bytes with an IndexedDB blob fallback and in-memory last resort; metadata always in IndexedDB. |
| Integrity | `web/src/tinyasr/integrity.ts` | SHA-256 (WebCrypto with a synchronous fallback). |
| Download | `web/src/tinyasr/download.ts` | Resumable (`Range`), cancellable, hash-verified download; partial bytes kept under a `:part` key. |
| Media | `web/src/tinyasr/media.ts` | Browser-side decode to mono f32 16 kHz, format inspection, AudioWorklet microphone resampler. |
| Worker | `web/src/tinyasr/worker.ts` + `glue.ts` | WASM instantiation, model load, `tinyasr_file_*` and `tinyasr_session_*` calls, event streaming. |
| Protocol | `web/src/tinyasr/protocol.ts` | The real worker messages and the library's JSON events; transcript assembly. |
| Runtime manager | `web/src/tinyasr/runtimeManager.ts` | One leased runtime per tab, navigation reuse, idle/page-hide resource release. |
| Session | `web/src/tinyasr/session.ts` | Orchestration: capabilities, variant choice, install, file/live jobs, drafts. |
| UI | `web/src/features/tinyasr/*` | Model manager, transcription workspace, transcript editor, booklet settings. |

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

Bytes are written to OPFS only after a real writable-stream probe succeeds, to
IndexedDB blobs otherwise, and to memory as a last resort (the UI labels the
backend honestly). A completed file's metadata is written only after the full
SHA-256 matches, so an interrupted write can never be reported as installed.
Partial downloads keep their bytes plus a `partSize` metadata row; a retry
sends `Range: bytes=<partSize>-` and appends only after validating the `206`
`Content-Range` against the pinned file size and stored offset, or starts over
on `200`. Incompatible-version partials are discarded. Oversized streamed
responses are refused. Checkpoints grow geometrically to avoid repeatedly
copying/writing the full growing buffer every megabyte.
The browser HTTP cache is never treated as permanent storage.

Transcript drafts live in a separate IndexedDB database and are never uploaded. The editor autosaves a debounced local draft and the draft list restores it after reload; if IndexedDB is unavailable, the UI explicitly warns that the in-memory draft will be lost when the page closes.

Installation requests `navigator.storage.persist()` where supported and checks
`navigator.storage.estimate()` before downloads. OPFS is preferred, IndexedDB is
the persistent fallback, and memory is explicitly marked ephemeral (never
called offline-ready). Browser persistence is best-effort, not a guarantee:
users, browser policy, private browsing, OS pressure, or quota can still remove
data. Insufficient quota is reported and never produces a ready model.

Assets use content-addressed, versioned repository keys. An update downloads to
its own partial/final key and cannot overwrite the previous verified model;
the previous data remains until the user clears local model storage. Same-key
concurrent downloads serialize through Web Locks when the browser supports it.
The ready indicator is only set after the selected WASM runtime and all model
support files pass integrity checks and the WASM worker/model handshake succeeds.

The PWA build injects all built `/assets/*` shell chunks into the new service
worker's precache list (excluding TinyASR/model binaries). The worker keeps
private/auth APIs network-only and bypasses model paths and Range requests;
OPFS/IndexedDB is the only authoritative model store. On the first model install,
network access is required. After install, `/transcribe` and `/transcribe/models`
are public, local-only routes so offline reload does not depend on cookie-session
restoration; protected `/app/tinyasr*` paths redirect to those local routes when
offline session restoration fails. Booklet generation remains an explicit,
online-only action and is disabled offline; reconnecting never submits a draft.

## License

TinyASR's library **and** model files are GPL-3.0-or-later. This repository is
`Proprietary`, so the GPL artifacts are **not** committed and **not** bundled
into the app build. `scripts/fetch_tinyasr_assets.py` downloads exactly the
pinned files (commit, size and SHA-256 verified) into the gitignored
`web/public/tinyasr/` directory at development/deploy time. Any
redistribution of the fetched files must comply with GPL-3.0-or-later, including
source-release obligations. The upstream model also attributes YODAS v3
(CC BY 3.0) and Silero VAD (MIT).

## Runtime lifecycle and UI states

The application-level manager shares one `AsrSession` per tab. Install/model-load
requests for the same model are single-flight; repeated warm installation does
not create another worker or redownload assets. Other inference/install operations
are refused while busy. Navigation aborts downloads and inference, but an idle
loaded model may be reused for 30 seconds. Idle expiry disposes the worker and
closes its database connection. Page hide unloads worker state; the next use can
reload verified persistent bytes. Persisting a model **does not** mean keeping it
permanently resident in RAM. Tabs do not share an inference session.

Initialization/model handshakes have a 120-second deadline; file inference has a
two-hour wall-clock deadline independent of the one-hour input limit. Worker
`error`/`messageerror`, silent timeouts and cancellation reject pending callers.
Cancelling synchronous file inference terminates the worker rather than waiting
for a queued message that cannot run during a WASM call. The next attempt reloads
verified local assets. Worker initialization and model messages are serialized;
model error-buffer lifetime, paragraph-load errors and NULL-next file completion
are regression-tested with an ABI double.

The UI distinguishes cached-on-disk from initialized/ready, downloading from
initializing, paused/partial from corrupt/error, and unsupported capabilities.
Microphone support is detected separately from file decoding. Unsupported browsers
are told to update/switch browsers or use a text transcript; there is no hidden
server-audio fallback. Storage persistence is reported only when the browser
confirms it, never inferred from OPFS/IndexedDB availability. Browser eviction,
private browsing, user cache clearing and per-origin quota remain possible.

Verified bytes are re-hashed before a cold load. Missing/old metadata can be
rebuilt from bytes matching the current pinned manifest, without a download.
A storage write/quota failure must not publish installed metadata. IndexedDB
fallback uses its real inline-key schema and propagates failed transactions.
Models, runtime and drafts are separate from raw media: raw media is not written
to OPFS/IndexedDB by transcription.

## Media bounds and codec compatibility

- Compressed source: at most **64 MiB**, checked before `arrayBuffer()`.
- Duration: at most **one hour**, checked in native metadata preflight when
  available, after decode, at the PCM session boundary and inside the worker.
- Decoded audio: at most **256 MiB** of samples before allocating a resample.
- PCM must be nonempty 16 kHz mono with duration/length consistency. Microphone
  capture has both wall-clock/sample limits and closes tracks, ports and contexts.
- Worklet and metadata object URLs are revoked on success, failure and abort.
- A native metadata probe is best-effort; codec/metadata errors never count as a
  successful decode. `decodeAudioData` remains the authoritative decoder.

The current engine's file ABI takes the **whole PCM file**. This implementation
therefore still uses whole-file WebAudio decoding/resampling, not streaming video
demuxing or arbitrary segmented inference. Main-thread JS does orchestration;
WebAudio performs native decoding and the recognizer runs in the Worker. The
256 MiB decoded-size guard is necessarily **after native decoding**: a small,
highly compressed file can exhaust a low-memory device during native decode
before JS regains control. These limits reduce risk, not guarantee peak RAM.
One hour is an upper admission limit, not a promise that all one-hour files fit
all phones. Shorten/convert locally when decoding fails. No server upload fallback
or new inference engine was introduced without measurements.

| Candidate input | Actual support rule |
| --- | --- |
| MP3, WAV | Native decode must succeed; WAV bit depth/codec may still be unsupported. |
| M4A, AAC | Container/profile must be supported by the browser/OS decoder. |
| OGG/Opus/Vorbis | Browser/OS and codec dependent; no blanket Safari claim. |
| MP4, WebM | Only when WebAudio can decode the contained audio track. Video playback support alone is insufficient. |
| MOV, MKV, AVI, other selected video | Candidate extensions only, **not certified supported**. Missing audio tracks, unsupported demuxers and corrupt containers produce decode errors. Convert to a supported audio file locally. |

## Booklet generation and privacy

The edited transcript can be explicitly sent through the cookie/CSRF-authenticated
`POST /api/v1/jobs` workflow documented in `API_CONTRACT.md`. `BookletPanel` receives
text/title/count only, never the source Blob, microphone stream or PCM. It submits
text, title and allowlisted settings. The title is the draft title, falling back
to the source file name. The server stores the text and the worker sends it to
the configured LLM provider
([data flow and retention](../ARCHITECTURE.md#media-privacy-and-retention)). Models/runtime may be downloaded from the
configured asset origins; audio decoding and inference do not upload media.
Local source references exist only while the workspace needs them; navigation
stops capture and aborts active work. Draft persistence stores the transcript,
not source audio. Only finalized file inference is reported complete; cancelling
or crashing cannot turn partial transcript events into a successful file result.

## Tests, compatibility matrix and measurements

The automated suites include tests for verified reuse/resume, integrity mismatch,
corrupted data, OPFS and IndexedDB storage, volatile fallback labeling, quota
errors, update-key isolation, offline route reload, transcript autosave, offline
booklet blocking, and transcript-only API submission. Relevant suites are
`tinyasr.test.ts`, `tinyasr_production.test.ts`, `tinyasr_worker.test.ts`,
`tinyasr_offline_route.test.tsx`, and `booklet_jobs.test.tsx`.
`fake-indexeddb` is a test-only dependency used to execute real IndexedDB schema
operations and repository recreation. Network, WebAudio, OPFS handles, Worker and
WASM ABI behavior are simulated where browser/device execution is unavailable.
Tests cover corruption repair, verified reuse, partial resume/range mismatch,
mid-stream abort, quota/persistence failure, OPFS-to-IDB selection, model/cache
reuse, Worker crash/timeout/cancel/concurrency, decode/codec failure, empty/large/
over-hour media, microphone cleanup and transcript-only API delivery.

| Target | Automated capability profile | Real browser/device execution |
| --- | --- | --- |
| Android Chrome | Non-isolated, single-thread profile passed | Not run |
| iOS Safari | No SAB/non-isolated fallback profile passed | Not run |
| Desktop Chrome | Isolated/SAB multi-thread selection profile passed | Not run |
| Desktop Firefox | Isolated/SAB selection plus IDB fallback simulations passed | Not run |
| Desktop Edge | Isolated/SAB selection profile passed | Not run |

These profiles test **feature decisions**, not actual browser compatibility or
successful real WASM/audio recognition. The pinned binaries/models were not
fetched or benchmarked in this change. No physical device benchmark, peak-memory
measurement or production failure rate is claimed.

For a deployment/device qualification run:

1. Fetch pinned assets using `scripts/fetch_tinyasr_assets.py`, serve them over
   HTTPS, and use the browser's actual storage backend. Serve `.gz` artifacts as
   the pinned compressed bytes, not with transparent `Content-Encoding: gzip`.
   A cross-origin asset host needs CORS and readable `Content-Range` for resume.
2. Test MP3/WAV/M4A/AAC/OGG plus MP4/WebM/MOV with supported/unsupported codecs,
   no-audio/corrupt files, near-boundary sizes/durations and short real speech on
   each target above. Verify microphone permission denial, background/page-hide,
   navigation, refresh/reuse, download cancellation, lost network and recovery.
3. Record `session.timings`: download+verification time, WASM initialization,
   model load, cold-start time, warm-reuse time and inference time (milliseconds).
   Warm reuse is the already-loaded fast path, not a claimed warm inference
   benchmark. File results report measured RTF (inference elapsed/audio duration),
   excluding download/model initialization and WebAudio decode. Record total
   end-to-end duration separately with `performance.now()` around the full flow.
4. Capture whole-process peak memory with browser/device profiling tools; JS heap
   alone omits native decoded audio and WASM memory. Count observed failures and
   successes over representative runs, not just unit tests. In-memory file
   counters are diagnostic only, not a production failure-rate estimate.
5. Record browser/OS/device, file/codec/duration, selected runtime variant, storage
   backend, cold/warm condition, times, peak memory and exact failure stage. Do
   not publish performance numbers until those measurements exist.
