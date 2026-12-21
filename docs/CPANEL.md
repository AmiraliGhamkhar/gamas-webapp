# cPanel deployment guide

This guide covers running Gamas Web on a shared cPanel host. The same binary
runs anywhere; the only cPanel-specific concerns are **memory caps**, **disk
free space**, **private data layout**, and the **server-side transcription**
ceilings described below.

## Layout and secrets

Keep all mutable data **outside `public_html`**. Relative paths in `.env`
resolve from the project directory, so a layout like the following is safe:

```
/home/cpaneluser/gamas/            # project checkout (not web-reachable)
/home/cpaneluser/gamas/.env        # chmod 600, never under public_html
/home/cpaneluser/gamas/data/       # media_audio, tinyasr_models, tmp, receipts
```

The web server (or WSGI/Passenger process) must be able to read the project
and write to `data/`, but the HTTP document root must **not** include `data/`.

## Resource profile

Shared cPanel accounts are frequently capped at 1–2 GiB of RAM even though
`/proc/meminfo` may report the whole machine. Pick a conservative profile:

| Setting | 1–2 GiB host | >= 2 GiB available |
| --- | --- | --- |
| `MAX_ACTIVE_JOBS` | 1–3 | 6 |
| `MAX_QUEUED_JOBS` | 6–8 | 20 |
| `MEDIA_WORKER_CONCURRENCY` | 1 | 1–2 |
| `MAX_CONCURRENT_DOWNLOADS` | 2 | 2 |
| `NOTE_CONCURRENCY` | 2–3 | 3 |
| `LEARNING_CHUNK_CONCURRENCY` | 2 | 4 |

The preflight (below) prints a concrete `MAX_ACTIVE_JOBS` recommendation from
available memory (3 on a memory-capped host, 6 when >= 2 GiB is free). The
`MAX_ACTIVE_JOBS` environment variable is always what the worker actually uses.

`scripts/cpanel_preflight` refuses to pass when any data directory has less than
`MIN_FREE_BYTES` (3 GiB) free — large lectures need several GB during
extraction and build.

## Server-side transcription (media → transcript → booklet)

Audio and video are uploaded to the **Gamas server** and transcribed there. An
external provider (Deepgram / Speechmatics) is only used when **explicitly
enabled** *and* the user grants per-request consent; TinyASR runs locally on
the server with no external transfer. Provider secrets live only in
`gamas/settings` and are never logged, serialized, or sent to the browser.

Recommended starting values for a cPanel host (add to `.env`):

```ini
# Default policy keeps every external provider disabled. Enable only what you
# have credentials for.
ASR_PROVIDERS=tinyasr,deepgram,speechmatics
ASR_PROVIDER_WEIGHTS=
#   (empty = built-in weights: tinyasr:3, deepgram:5, speechmatics:2)

# Local TinyASR — no external transfer. Requires the model directory populated.
TINYASR_ENABLED=false
TINYASR_MODEL_DIR=data/tinyasr_models
TINYASR_THREADS=2
TINYASR_BATCH_SIZE=1
TINYASR_MAX_DURATION_SECONDS=1800

# Deepgram (external). Persian uses model nova-3 via language=fa.
DEEPGRAM_ENABLED=false
DEEPGRAM_API_KEY=
DEEPGRAM_BASE_URL=https://api.deepgram.com
DEEPGRAM_MODEL=nova-2

# Speechmatics (external). Persian uses language "fa".
SPEECHMATICS_ENABLED=false
SPEECHMATICS_API_KEY=
SPEECHMATICS_BASE_URL=https://asr.api.speechmatics.com/v2

# Files leave the server for an external provider only when BOTH are true:
#   ASR_ALLOW_EXTERNAL_TRANSFER=true  AND  a per-submission consent record exists.
ASR_ALLOW_EXTERNAL_TRANSFER=false
ASR_CONSENT_REQUIRED=true

# Bounded resource ceilings for the resumable upload + transcription pipeline.
ASR_EXTERNAL_REQUEST_TIMEOUT=1800
ASR_AMBIGUOUS_OUTCOME_TIMEOUT=300
ASR_RETRY_BASE_SECONDS=30
ASR_RETRY_MAX_SECONDS=1800
ASR_RETRY_MAX_ATTEMPTS=3
ASR_CHUNK_SIZE_BYTES=8388608
ASR_MIN_FREE_BYTES=268435456
ASR_MAX_CONCURRENT_UPLOADS=2
ASR_MAX_FILE_SIZE_BYTES=524288000
ASR_RETAINED_AUDIO_DAYS=0
#   (0 = keep retained audio indefinitely; set > 0 to cap retention in days)
ASR_MEDIA_DIR=data/media_audio
```

`ASR_MAX_FILE_SIZE_BYTES` (default 500 MiB) and `TINYASR_MAX_DURATION_SECONDS`
(30 min) are the hard caps applied before a job is admitted; they should stay
comfortably under the host's free space and memory. `ASR_MIN_FREE_BYTES`
(256 MiB) is the floor the uploader enforces before accepting more chunks.

## Preflight gate

Before starting services, run the preflight and require it to pass:

```bash
python -m scripts.cpanel_preflight
```

It checks: the Python version, the host platform, required packages, that the
private receipt directory is private and non-web-reachable, that the project
lives outside `public_html`, that the filesystem supports file locking, that
each data directory has at least `MIN_FREE_BYTES` free, that `MAX_ACTIVE_JOBS`
fits available memory, the booklet queue sizing, network reachability of any
enabled provider, and that the media worker entrypoint is importable. Secrets
are only tested for *presence*, never printed.

## Starting the services

Apply migrations and start the worker/web process with the profile above set in
`.env`. Keep `.env` at `chmod 600` and outside any web-reachable directory.
