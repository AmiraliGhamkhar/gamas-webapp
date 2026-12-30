# Providers

## Approved text-generation routes

For the results-screen and billing behavior after transcription, see
[Features](FEATURES.md) and [Billing](BILLING.md#web-booklet-charges).

Four providers are routable: **Gemini**, **AvalAI**, **OpenRouter** and the
generic **OpenAI-compatible** gateway (`openai_compatible`: any
`POST {base}/chat/completions` server such as OpenAI, OpenRouter, a local vLLM
or Ollama). The shared OpenAI-compatible HTTP/schema code serves AvalAI,
OpenRouter and the generic gateway; Gemini keeps its native contract. Speech
recognition is a separate pipeline documented below.

Their environment variable names, defaults and API-base overrides are listed
once in [`.env.example`](../.env.example). Missing keys skip a hosted route;
the generic gateway is routable only once `OPENAI_COMPAT_BASE_URL` and
`OPENAI_COMPAT_MODEL` are set (its key is optional for a local server, and it
never defaults to a third-party host). Removed/unknown slugs and retired
credentials (`OPENAI_API_KEY`, `NOTE_API_KEY`, …) are ignored with safe
warnings from `.env` or the process environment; they cannot activate a
provider or brick startup. See [Configuration](CONFIGURATION.md) for the setup
map.

### Choosing the provider: `LLM_PROVIDER` and `LLM_FALLBACK`

`LLM_PROVIDER=gemini|avalai|openrouter|openai_compatible` pins the primary
provider for **every** task, and `LLM_FALLBACK` (comma list, or `none`) the
ordered fallbacks. In this explicit mode the configured order is used exactly:
the task priorities below, `prefer_provider`/`NOTE_COMPILE_PROVIDER` and the
OpenRouter-last rule do not reorder it. A selected provider that cannot route
(missing key, base URL or model) is skipped and reported by name in
`--check`/startup diagnostics and on the admin status page. An unknown
`LLM_PROVIDER` is ignored with a names-only warning and the policy mode
applies.

```env
# Local Ollama first, Gemini as the fallback
LLM_PROVIDER=openai_compatible
LLM_FALLBACK=gemini
OPENAI_COMPAT_BASE_URL=http://127.0.0.1:11434/v1
OPENAI_COMPAT_MODEL=qwen3:32b
OPENAI_COMPAT_CONTEXT_TOKENS=131072
OPENAI_COMPAT_MAX_OUTPUT_TOKENS=16384
GEMINI_API_KEY=...
```

Without `LLM_PROVIDER`, `NOTE_PROVIDERS` and the task priorities apply exactly
as before.

### The generic OpenAI-compatible gateway

- **Wire contract:** `POST {OPENAI_COMPAT_BASE_URL}/chat/completions` with
  `Authorization: Bearer {OPENAI_COMPAT_API_KEY}` (omitted when no key is set),
  `messages` with a system role, `max_tokens` and `temperature`. A pasted full
  endpoint (`…/v1/chat/completions`) is healed to its base. Include the API
  version in the base URL (`https://api.openai.com/v1`,
  `https://openrouter.ai/api/v1`, `http://127.0.0.1:8000/v1`).
- **Structured output:** `OPENAI_COMPAT_STRUCTURED_OUTPUT=json_object`
  (default, the most portable), `json_schema` (non-strict
  `response_format.json_schema`), or `none` for a server that rejects
  `response_format`. The existing bounded compatibility ladder still applies:
  a documented rejection of `json_schema`, `max_tokens` (renamed to
  `max_completion_tokens`) or `temperature` is answered by one adjusted retry,
  and every answer passes the same local JSON/domain validation as the other
  providers. `stream_options`, reasoning fields and provider-routing fields are
  never sent.
- **Capacity:** no reference limits are assumed for an operator-named model.
  Declare `OPENAI_COMPAT_CONTEXT_TOKENS` and `OPENAI_COMPAT_MAX_OUTPUT_TOKENS`;
  otherwise the conservative `NOTE_UNKNOWN_MODEL_*` ceilings (32,768 / 4,096)
  drive chunking and the output budget.
- **Headers and timeouts:** `OPENAI_COMPAT_HEADERS` is a bounded JSON object
  (at most 16 headers, values ≤ 2,048 characters; `Authorization`,
  `Content-Type`, `Host` and other transport headers are reserved). Any invalid
  entry makes the whole value ignored with a warning naming only the variable.
  Header values are treated as secrets: redacted from logs, never shown on the
  admin page. `OPENAI_COMPAT_TIMEOUT_SECONDS` overrides
  `NOTE_REQUEST_TIMEOUT_SECONDS` for this route only.
- **Quotas and retries:** `OPENAI_COMPAT_RPM_LIMIT`/`_TPM_LIMIT`/`_RPD_LIMIT`
  and `OPENAI_COMPAT_MAX_IN_FLIGHT` feed the same shared quota ledger, circuit
  breaker, bounded rate-limit retry with capped exponential backoff and
  `Retry-After` handling as the hosted providers.
- **Transport safety:** credentials in the URL (`https://user:pass@…`) refuse
  startup. Plain `http://` is accepted only for loopback, private-network,
  `.internal` or single-label (Docker service) hosts; a public host must use
  HTTPS.

### Task priorities

These priorities apply in the `NOTE_PROVIDERS` policy mode (no
`LLM_PROVIDER`):

| Task | Eligible attempt order |
| --- | --- |
| Booklet generation, repair, compile; 20-question and difficult quizzes | AvalAI → Gemini → OpenAI-compatible → OpenRouter |
| Key points, compact notes, smaller quizzes, booklet-editor review questions (`QUESTION_GENERATION`), Office tables/slides/documents | Gemini → AvalAI → OpenAI-compatible → OpenRouter |
| Unspecified/custom task | Configured approved primaries, then OpenRouter |

`QUESTION_GENERATION` also has its own budget: `QUESTION_MAX_OUTPUT_TOKENS`
(default 8192, per round) caps the requested output, and
`QUESTION_REQUEST_TIMEOUT_SECONDS` (default 0 = `NOTE_REQUEST_TIMEOUT_SECONDS`)
is its per-request deadline; a per-provider deadline such as
`OPENAI_COMPAT_TIMEOUT_SECONDS` still wins on its own route. An explicit
`LLM_PROVIDER`/`LLM_FALLBACK` order applies to it like every other task.

Task policy takes priority over list ordering and preferences. OpenRouter is
always a last fallback, never promoted by `prefer_provider` or
`NOTE_COMPILE_PROVIDER`. Capacity/quota exhaustion and provider failure may
skip to the next configured route. Educational source content is not classified
to block or exclude a configured provider.

### Structured output and model capabilities

Per-model and per-provider wire contracts live in `gamas/llm_profiles.py`
(`MODEL_PROFILES` and `PROVIDER_PROFILES`), so new models or providers can be
added via `register_model_profile`, `register_provider_profile`, and
`register_llm_dialect` without rewriting the transport loop.

- **Gemini (`gemini-3.5-flash-lite`)**: Native `generateContent` /
  `streamGenerateContent?alt=sse` with `x-goog-api-key` auth, `systemInstruction`,
  `generationConfig.maxOutputTokens` clamped to `65536`,
  `generationConfig.responseFormat.text` (`mimeType: "APPLICATION_JSON"` plus
  optional lowercase JSON Schema with unsupported keywords stripped), and
  `generationConfig.thinkingConfig.thinkingLevel` (`MINIMAL` default, `LOW`,
  `MEDIUM`, `HIGH`). Deprecated sampling parameters (`temperature`, `topP`,
  `topK`), `candidateCount`, and prefilled `model` turns are never sent.
- **AvalAI (`deepseek-v4.1-flash`)**: OpenAI-compatible
  `POST /v1/chat/completions` (`Authorization: Bearer ...`) with output clamped
  to `393216`, portable non-strict `response_format.json_schema` and a bounded
  fallback ladder (`json_schema` → `json_object` → prompt-only), implicit
  prompt-cache usage logging (`cached_tokens` + `avalai-request-id`), and
  `reasoning_content` exhaustion detection. Unverified `reasoning_effort` and
  `stream_options` fields are omitted per AvalAI's DeepSeek V4.1 Flash
  documentation.
- **OpenRouter (`nvidia/nemotron-3.5-super-vl:free`)**: OpenAI-compatible
  `POST /api/v1/chat/completions` with `1048576` context and output clamped to
  `131072`, prompt caching support, optional `provider.sort="throughput"`,
  `response_format: {"type": "json_object"}` on `:free` endpoints (preventing
  HTTP 404 endpoint filtering while still enforcing valid JSON), and
  OpenRouter's unified `reasoning` object when `NOTE_REASONING_EFFORT` is set
  (`{"enabled": false}` for `none`, or `{"effort": "<level>", "exclude": true}`
  for `minimal`/`low`/`medium`/`high`/`xhigh`/`max`). Deprecated
  `stream_options.include_usage` is omitted. Response parsing inspects
  `reasoning`, `reasoning_content`, `reasoning_details`, and
  `completion_tokens_details.reasoning_tokens` to detect output-budget
  exhaustion.

Streaming, usage parsing (including `cached_tokens` and `reasoning_tokens`),
finish-reason/truncation checks, and bounded local JSON/domain validation remain
in place. A malformed or truncated answer is never silently accepted or
delivered as a partial booklet. Requests are dispatched serially. A fallback
starts only after an unambiguous rejection and release of the selected route's
lease; ambiguous timeouts, disconnects and server errors stop the chain to avoid
a duplicate completion. Only explicit rate-limit rejections may be retried,
within a bounded budget. No hedge mode or hedge-delay setting is supported.

The checked-in reference profiles distinguish model context, input and output
caps from application budgets:

| Profile | Reference model | Reference context / input tokens | Reference output cap |
| --- | --- | --- | --- |
| Gemini | `gemini-3.5-flash-lite` | 1048576 / 1048576 | 65536 |
| AvalAI | `deepseek-v4.1-flash` | 1000000 / 1000000 | 393216 |
| OpenRouter | `nvidia/nemotron-3.5-super-vl:free` | 1048576 / 1048576 | 131072 |

These are repository metadata, **not** current provider/account guarantees.
The capacity registry matches the exact provider/model pair; unknown overrides
use configurable deployment ceilings rather than inheriting these limits. The
native Google route can use [`models.countTokens`](https://ai.google.dev/api/tokens)
with the sanitized generation request; failure or an unsupported endpoint falls
back to estimation. The counter is not sent to custom proxies.
The request-budget defaults, chunking rules and synthesis switch are described
in [the booklet pipeline](BOOKLET_PIPELINE.md#4-the-limit-taxonomy) and
[Configuration](CONFIGURATION.md#durable-job-queue). Never substitute a reference context
window for the output budget. Verify current model documentation and entitlement
before changing a deployment; offline tests do not verify live compatibility.

These are **model request / model output** budgets, not a source limit. A
provider that cannot accept the whole source does not cause the source to be
truncated: the pipeline chunks it deterministically, processes every chunk and
merges the outputs. The limit taxonomy (SOURCE / MODEL REQUEST / MODEL OUTPUT
/ PACKING / DELIVERY / UI) and the full catalogue are in
[BOOKLET_PIPELINE.md §4](BOOKLET_PIPELINE.md#4-the-limit-taxonomy).

### Quota budgets and reliability

The per-provider request/token/daily caps and their defaults are listed in
[`.env.example`](../.env.example). Configure Gemini caps from the actual AI
Studio project, not an assumed free-tier guarantee. The local pool and shared
ledger use the tighter of provider limits and primary/fallback role limits; this
lets an in-process job wait for a real provider slot instead of being admitted
locally and immediately denied by the ledger. The exact values remain in the
environment inventory rather than being copied here.

The shared SQLite/WAL ledger uses `BEGIN IMMEDIATE` to reserve request/token
budgets and in-flight capacity atomically across processes sharing the same
database. Reservations include conservative input estimates and the full output
cap plus a bounded retry allowance against RPM/RPD. Reported total usage is
reconciled; absent usage on success retains the full token estimate. Failure
releases unused tokens and in-flight capacity; request allowances remain
counted conservatively. Conservative reservations can underutilize budget.
Bounded transport/compatibility retries still consume provider requests.
This LLM quota ledger is separate from user credits. The web product has no
server media-transcription charge; approved transcript text enters the flat-rate
booklet job lifecycle documented in [Billing](BILLING.md#web-booklet-charges).
Legacy duration-based accounting records are retained for history only.

The SQLite circuit breaker opens after three consecutive transient/auth
failures and permits one recovery probe after cooldown. Invalid requests and
context/output-budget errors do not count as provider-health failures. Metrics
aggregate task/provider/model counts, outcomes, estimates, usage and latency
without storing prompts or user identifiers. Internal `llm request` records
cover each completion attempt and native token-count request: stage, provider,
model, retry count (within that provider), duration, error category, and actual
input/output counts when provided. Otherwise the client estimates from the
submitted request or received completion text; an unavailable output is logged
as unknown, not as usage equal to the reserved maximum. `BOOKLET_PLAN` identifies
optional LLM planning separately from `BOOKLET_GENERATION`, `BOOKLET_COMPILE`,
`BOOKLET_VERIFY`, and `BOOKLET_REPAIR`. Booklet renderers make no provider calls;
quiz and Office routes remain independent. Bounded booklet chunk/split/repair
and grounding/completeness checks are unchanged.

### Prompt handling

There is no document-content sensitivity classifier or route gate: the configured
providers may receive educational source text in the task-specific attempt order.
This is not de-identification or a consent guarantee. Before a request is built,
the client removes configured provider credentials, values of secret-named
environment variables, common API/bearer token patterns, and explicitly labelled
password/key/secret assignments from prompt text.
Names, identifiers, case narratives, email addresses and other ordinary source
content are otherwise passed through unchanged. Review provider terms and obtain
any consent your deployment requires; never use live credentials or real user
material in tests.

### Booklet acceptance

A rendered booklet must be **faithful and structurally valid**; only a booklet
that also meets the completeness checks is announced as complete. Long-source
metadata is generated per chunk and merged in source order, so the optional
`NOTE_COMPILE` pass is not required for a summary, key points or glossary. The
editorial pass receives the draft and a structural plan, not the raw source.
It returns a patch: complete ID permutations, source-preserving headings,
extractive summaries/comparisons, exact deduplication, or structural links.
Detected literal value variants are possible conflicts, not factual verdicts;
both variants remain. Large drafts are edited in whole-section topic groups,
then chapter and final outlines. Over-budget or invalid proposals never
truncate or replace the approved baseline. A failed map unit uses its local
source-preserving fallback when enabled; otherwise the booklet is withheld
rather than silently delivering only the successful sections.

The full generation workflow — including the source-coverage invariant that
guarantees the canonical source is processed completely, the Global Outline
stage, the section contract, the repair loop and the failure behaviour — is
documented in **[BOOKLET_PIPELINE.md](BOOKLET_PIPELINE.md)**.

| Outcome | Rule | Result |
| --- | --- | --- |
| Recovered/scrubbed | Unsupported signals or claims are removed locally; if that cannot leave a safe booklet, the default source-only fallback is audited instead | Safe booklet delivered as `partial`, with a `notes_recovered` or `notes_degraded` notice |
| Delivered, incomplete | The safe booklet has unresolved plan, structural, or evidence findings after bounded repair | Booklet delivered as `partial`; the notice names the gap (or says coverage is incomplete) |
| Structure unavailable | The source is unusable or no renderable structure can be recovered | Raw transcript retained; no booklet is rendered, and the results screen explains the failure |
| Delivered, complete | Mandatory structure is valid, no fabricated signal or unsupported claim remains, and no diagnostic completeness gap remains | `done` |

Synthesis acceptance checks actual educational items and their owning source
references rather than section or character counts. This protects generated
content, not a claim that the baseline covered every source fact. Source
omissions are measured separately by the evidence and completeness audit.

The deterministic report is available at `StructuredNotes.verification_report`
in memory, or via `gamas.booklet.verification.verify_booklet` without any
provider. `passed` means no findings remain under the policy; the scores are
ratios of explicit topic/dimension/fact, structural, and evidence checks, not
arbitrary acceptance thresholds. With no plan, lexical/unit coverage is an
informational fallback score. Deterministic word overlap is an evidence screen,
not semantic entailment. Strict `repair` mode can ask the provider about
ambiguous high-risk, quantitative, definition or procedure claims using exact
local excerpts. A reply cannot mark unreviewed or unresolved claims as supported.
Only stage, counts and status are logged; the report carries IDs rather than
claim or source text. Stored booklet JSON and provider routing order are unchanged.

### Request diagnostics

A failed route logs `note provider failed; trying the next one provider=<slug>
error=<ExceptionClass> detail=<sanitized>`, where the detail carries the HTTP
status and the provider's own bounded message. When every configured route fails,
one `every configured note provider failed task=… categories=… detail=…` line
lists the whole chain. The message shown to the user names only the classes
(`AvalAI: LLMAuthError؛ Gemini: LLMResponseError`), because a provider may echo
credential-like text in its error body; the sanitized details stay in the log.
A log detail is reduced to printable ASCII, so HTTP status, error code and
request id survive while any echoed lecture text (or credential-shaped string)
cannot reach `bot.log`.
Truncated (`finish_reason=length`), empty and malformed answers raise
`LLMResponseError` and fall through to the next eligible route instead of
producing a partial booklet.

Completeness is judged on positive evidence, not on the absence of an error:

- a streamed answer that ends without any terminal `finish_reason`/
  `finishReason` is **not** labelled `stop`/`STOP`; the stream is reported as
  cut off and the next route is tried (a dropped connection looks exactly like
  that, so "it just stopped" can never pass as "it finished");
- one unparsable `data:` line inside a stream also marks the answer incomplete,
  because that line carried a piece of the text;
- a `finish_reason`/`finishReason` this build does not recognise (`incomplete`,
  `error`, `OTHER`, a new enum value) is a hard error rather than an assumed
  success;
- when a response contains two *different* complete JSON payloads (for example
  the documented contract example echoed before the real answer) the answer is
  rejected as ambiguous instead of silently picking the first one, and a
  duplicated top-level key is an error in both strict and permissive parsing.

On the prompt side, credential redaction removes only credential-shaped values:
a configured provider secret is always removed, but an environment value is
removed only when its name says secret *and* its value looks like one (a digit,
a symbol, or at least twelve characters). Ordinary lesson words such as
`test`/`demo` therefore survive even when they sit in a `*_PASS` variable, and
schema-flavoured text (`password: str`, `PRIMARY KEY: student_id`) is not
mistaken for a credential.

### Safe probes

```bash
python -m scripts.probe_note_providers --show-config
```

`--show-config` is offline: it shows the configured provider chain and effective
output budgets without printing credentials. Task priorities can reorder the
configured chain while keeping OpenRouter last. Without the flag, the script makes metadata
requests (models/entitlement/limits), **not** generation requests. Metadata PASS
does not establish that a model can generate usable notes.

`python -m scripts.probe_note_providers --generate SYNTHETIC_TRANSCRIPT.txt`
is a separate, explicit operator action that sends one map-style request per
configured route, with bounded retries, and **consumes quota**. Use synthetic
text only. Neither live metadata nor generation probes belong in
routine CI. Never paste keys, private text or provider bodies into a report.

## Speech recognition boundary

TinyASR in the browser is the only supported speech recognizer that runs on
the user's device: audio/video is decoded and transcribed on-device and is not
uploaded from that path, and transcript text reaches booklet generation only
after the user reviews and explicitly submits it. The Persian/English
recognizer, model storage and offline behavior are documented in
[TinyASR](TINYASR.md).

## Server speech-to-text providers

Server transcription (`/app/media`, `gamas/asr/`) supports three providers:
`tinyasr` (local, never transfers audio), `deepgram` and `speechmatics`.
External providers receive audio only with `ASR_ALLOW_EXTERNAL_TRANSFER=true`,
their server-side key and the user's per-request consent; see
[cPanel: speech recognition](CPANEL.md#speech-recognition).

### Selection

- **Policy mode (default):** `ASR_PROVIDERS` + the `*_ENABLED` flags. The local
  model runs first when its single slot is free; consented external providers
  follow by `ASR_PROVIDER_WEIGHTS`; otherwise the job waits for the local slot.
- **Explicit mode:** `ASR_PROVIDER=tinyasr|deepgram|speechmatics` and
  `ASR_FALLBACK` (comma list or `none`) give the exact attempt order; the named
  providers count as enabled. A busy local slot is skipped while a later
  eligible provider exists and is waited for only when nothing else succeeded.
  An external provider without its key, without the transfer switch or without
  consent is skipped; `--check` and the admin status page name the cause
  (`DEEPGRAM_API_KEY is empty`, `ASR_ALLOW_EXTERNAL_TRANSFER is off`).

A provider is also skipped when its model cannot take the language, when the
file exceeds `ASR_MAX_FILE_SIZE_BYTES` or the provider's documented upload cap,
or when it is in its shared health cooldown. Ambiguous outcomes (a timeout or
disconnect after the upload started) are never resubmitted automatically.

### Wire contracts (checked against the official references)

| Provider | Request | Persian | Limits |
| --- | --- | --- | --- |
| Deepgram | `POST {DEEPGRAM_BASE_URL}/v1/listen?model=…&language=fa&smart_format=true&mip_opt_out=true&diarize_model=latest` (`diarize_model` omitted for `whisper*`), `Authorization: Token …`, binary audio body | `nova-3` (default) or `whisper*`; **Nova-2 has no Persian** and is refused for `fa` | 2 GB per file; processing over 10 minutes answers 504 (not retried) |
| Speechmatics | `POST {SPEECHMATICS_BASE_URL}/jobs` multipart `config` (`{"type":"transcription","transcription_config":{"model":"enhanced","language":"fa","diarization":"speaker","speaker_diarization_config":{"prefer_current_speaker":true}}}`; for `melia-1`/`oak-1`: `"language":"multi"` + `"language_hints"`) + `data_file`; poll `GET /jobs/{id}` (`job.status`); `GET /jobs/{id}/transcript?format=json-v2`; then `DELETE /jobs/{id}` (with `force=true` after a failed/timed-out poll or fetch) | `language: fa` with `model: enhanced` / `standard`, or `model: melia-1` (`language: multi`, `language_hints: ["fa", "en"]`) | file in the POST body must be < 1 GB; default host `eu1.asr.api.speechmatics.com` |

References: [Deepgram models & languages](https://developers.deepgram.com/docs/models-languages-overview),
[Deepgram pre-recorded limits](https://developers.deepgram.com/docs/pre-recorded-audio),
[Speechmatics create job](https://docs.speechmatics.com/api-ref/batch/create-a-new-job),
[job details](https://docs.speechmatics.com/api-ref/batch/get-job-details),
[transcript](https://docs.speechmatics.com/api-ref/batch/get-the-transcript-for-a-transcription-job),
[delete a job](https://docs.speechmatics.com/api-ref/batch/delete-a-job),
[batch limits](https://docs.speechmatics.com/speech-to-text/batch/limits),
[endpoints](https://docs.speechmatics.com/get-started/authentication#supported-endpoints).

Remote cleanup: once Speechmatics returns a job id, the worker deletes the
remote job (and with it the uploaded audio and transcript) right after the
transcript is fetched, and best-effort with `force=true` when polling or
fetching fails or times out. On cancellation the delete runs as a tracked
background task so the cancellation is not delayed. The delete is an async
request with its own 15 s ceiling; 404/410 count as already deleted, and any
other failure is logged as `speechmatics_job_delete_failed job_id=… status=…`
(no key, no audio) and never changes the job's outcome; such a job stays on
Speechmatics until the service expires it.

`--check` and the admin status warn (advisory) whenever Deepgram is a
configured provider and `DEEPGRAM_MODEL` has no Persian (`nova-2*`, domain
models such as `nova-3-medical`; `nova-3`, `nova-3-general` and `whisper*` are
fine), when a Persian request would not reach Deepgram as `language=fa`, and
when `DEEPGRAM_BASE_URL` carries `model`/`language`/`detect_language` in its
query string.

`DEEPGRAM_TIMEOUT_SECONDS` / `SPEECHMATICS_TIMEOUT_SECONDS` override
`ASR_EXTERNAL_REQUEST_TIMEOUT` per provider (the Speechmatics deadline covers
upload, polling and download). Provider JSON responses are read under a 64 MiB
ceiling and refused, never truncated, beyond it. Keys are read only from the
environment, stripped of a pasted `Token`/`Bearer` prefix, redacted from logs
and never sent to the browser. The adapters are verified with mocked HTTP only;
a live call against each service is a separate operator validation.

The LLM routes above are the external services that receive user content: they
get the study text that users submit. See
[Media, privacy and retention](../ARCHITECTURE.md#media-privacy-and-retention).

## Provider status (admin)

`GET /api/v1/admin/status` includes a credential-free `providers` block, shown
on the admin **وضعیت** page: the LLM selection mode, effective order, each
provider's model and hostname and whether it is configured, plus each ASR
provider's position, model, credential presence (boolean), limits, problems and
shared health (consecutive failures, last error code). No key, header value,
full base URL or user content is included.
