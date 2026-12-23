# cPanel deployment guide

This guide covers running Gamas Web on a shared cPanel host. The
cPanel-specific concerns are **memory caps**, **disk free space** and **private
data layout**.

## Layout and secrets

Keep all mutable data **outside `public_html`**. Relative paths in `.env`
resolve from the project directory, so a layout like the following is safe:

```
/home/cpaneluser/gamas/            # project checkout (not web-reachable)
/home/cpaneluser/gamas/.env        # chmod 600, never under public_html
/home/cpaneluser/gamas/data/       # database, job_inputs, tmp, receipts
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

`scripts/cpanel_preflight` **warns** (it does not fail) when the data or temp
directory has less than 3 GiB free.

## Speech recognition

Browser-local TinyASR needs no server configuration. Server transcription
(`/app/media`) is off until configured:

1. `pip install -r requirements.txt` (includes `wasmtime`).
2. `python scripts/fetch_tinyasr_assets.py --out data/tinyasr_models` to put the
   pinned runtime and models in `TINYASR_MODEL_DIR` (use that path instead if you
   set it). Without `--out` the script writes the browser copy, which the server
   does not read.
3. Set `TINYASR_ENABLED=true`.
4. Optional fallback: `DEEPGRAM_ENABLED`/`DEEPGRAM_API_KEY` or the
   `SPEECHMATICS_*` equivalents, plus `ASR_ALLOW_EXTERNAL_TRANSFER=true`.
5. Restart web **and** worker.

Local recognition runs one job at a time per host, in a separate process. In a
2-core development sandbox it used about 215 MiB peak memory for clips under
10 seconds; long recordings have not been measured, so test one of
representative length under your account's memory limit before enabling it, and
lower `TINYASR_MAX_DURATION_SECONDS` if needed. Longer files need the external
fallback. Uploaded media is never deleted automatically; watch disk usage
([retention](../ARCHITECTURE.md#media-privacy-and-retention)).

## Data left by server transcription

An installation that ran the earlier upload routes may hold media under
`ASR_MEDIA_DIR` (default `data/media_audio`). Back up, decide under your privacy
policy whether to keep the files, and delete them manually. Do not drop tables
or edit applied migrations.

## Preflight gate

Before starting services, run the preflight and require zero `FAIL` lines:

```bash
python -m scripts.cpanel_preflight
```

It checks the Python version, host platform, required packages, project location
outside the web root, configuration, `MAX_ACTIVE_JOBS` sizing, booklet queue
sizing, data/temp directory writability, the private receipt directory, file
locking, the media worker's libraries and (unless `--offline`) reachability of
the configured LLM providers. It requires no speech-recognition credential and does not check the server
transcription setup.

## Starting the services

Apply migrations and start the worker/web process with the profile above set in
`.env`. Keep `.env` at `chmod 600` and outside any web-reachable directory.
