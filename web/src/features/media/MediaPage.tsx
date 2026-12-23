/** Audio/video → server transcription → booklet. Tracking uses the ordinary job API. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, ApiError, saveBlob, type BookletJob, type StudyAsset } from "../../services/api";
import { formatCredit, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { Button, Card, Progress, ScreenHeader, Segmented } from "../../ui/primitives";
import { openSession, sendFile, type UploadSession } from "./upload";

const FIELD =
  "w-full rounded-field border border-line bg-surface px-3 py-2.5 font-sans text-sm text-text";
const MB = 1024 * 1024;
const terminal = (job: BookletJob) => ["completed", "failed", "cancelled"].includes(job.status);

const STATUS: Record<string, string> = {
  queued: "در صف پردازش",
  running: "در حال پردازش",
  retry_wait: "در انتظار تلاش دوبارهٔ خودکار",
  completed: "جزوه آماده است",
  failed: "پردازش ناموفق بود",
  cancelled: "لغو شد",
};
const STAGE: Record<string, string> = {
  preparing_audio: "آماده‌سازی صدا",
  waiting_for_transcriber: "در انتظار آزاد شدن مدل تشخیص گفتار",
  transcribing: "تبدیل گفتار به متن",
  generating_notes: "تولید جزوه",
  outline: "طرح‌ریزی جزوه",
  chunking: "بخش‌بندی متن",
  structuring: "ساختاردهی جزوه",
  merging: "یکپارچه‌سازی",
  verifying: "بازبینی",
  repairing: "اصلاح",
  saving_result: "ذخیرهٔ خروجی",
};
const BEFORE_TRANSCRIPT = new Set([
  "queued", "loading_input", "preparing_audio", "waiting_for_transcriber", "transcribing",
]);
const ERRORS: Record<string, string> = {
  insufficient_balance: "اعتبار کافی نیست. لطفاً اعتبار حساب را افزایش دهید.",
  queue_capacity: "ظرفیت صف تکمیل است؛ کمی بعد دوباره تلاش کنید. فایل بارگذاری‌شده حفظ می‌شود.",
  user_banned: "دسترسی این حساب محدود شده است.",
  consent_required: "برای پردازش این فایل، تأیید ارسال به سرویس بیرونی لازم است.",
  provider_not_configured: "سرویس تبدیل گفتار به متن اکنون در دسترس نیست.",
  unsupported_media_type: "این نوع فایل پشتیبانی نمی‌شود.",
  file_too_large: "حجم فایل بیش از حد مجاز است.",
  unreadable_media: "فایل خوانده نشد. یک فایل صوتی یا تصویری سالم انتخاب کنید.",
  media_no_audio: "این فایل صدا ندارد.",
  media_too_long: "مدت فایل بیش از حد مجاز است.",
  storage_full: "فضای سرور کافی نیست؛ بعداً دوباره تلاش کنید.",
  upload_not_found: "بارگذاری قبلی منقضی شده است. دوباره تلاش کنید.",
  upload_finalized: "بارگذاری قبلی معتبر نیست. دوباره تلاش کنید.",
};
const SESSION_LOST = new Set(["upload_not_found", "upload_finalized", "unreadable_media", "media_no_audio", "media_too_long"]);

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "نشست شما پایان یافته است. دوباره وارد شوید.";
    if (error.code && ERRORS[error.code]) return ERRORS[error.code];
    if (error.kind === "network") return "ارتباط قطع شد. دوباره تلاش کنید؛ بارگذاری از همان‌جا ادامه می‌یابد.";
  }
  return "انجام نشد. کمی بعد دوباره تلاش کنید.";
}

type Phase = "idle" | "uploading" | "checking" | "submitting";

export function MediaPage() {
  const info = useAsync(() => api.media.info(), []);
  const me = useAsync(() => api.getMe(), []);
  const [params, setParams] = useSearchParams();
  const jobId = params.get("job");

  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [language, setLanguage] = useState<"fa" | "en">("fa");
  const [format, setFormat] = useState<"pdf" | "docx">("pdf");
  const [consent, setConsent] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [sent, setSent] = useState(0);
  const [error, setError] = useState("");

  const session = useRef<UploadSession | null>(null);
  const abort = useRef<AbortController | null>(null);
  const locked = useRef(false);
  const busy = phase !== "idle";

  const showJob = useCallback(
    (id: string | null) => setParams(id ? { job: id } : {}, { replace: true }),
    [setParams],
  );

  // Coming back without a link must not invite a second upload of the same work.
  useEffect(() => {
    if (jobId) return;
    const controller = new AbortController();
    void api.listJobs(controller.signal).then(({ jobs }) => {
      const active = jobs.find((j) => j.job_type === "media_transcription" && !terminal(j));
      if (active && !controller.signal.aborted && !locked.current) showJob(active.job_id);
    }).catch(() => { /* starting fresh is fine */ });
    return () => controller.abort();
    // Only on first mount: later "new file" actions clear the job deliberately.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (phase !== "uploading") return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [phase]);

  useEffect(() => () => abort.current?.abort(), []);

  function discardSession() {
    const current = session.current;
    session.current = null;
    setSent(0);
    if (current) void api.media.abandon(current.uploadId).catch(() => { /* already gone */ });
  }

  const limits = info.data;
  const extension = file ? file.name.slice(file.name.lastIndexOf(".")).toLowerCase() : "";
  const invalid = !file || !limits
    ? ""
    : !limits.extensions.includes(extension)
      ? ERRORS.unsupported_media_type
      : file.size === 0
        ? "فایل خالی است."
        : file.size > limits.max_file_size_bytes
          ? `حجم فایل بیش از ${toFa(Math.floor(limits.max_file_size_bytes / MB))} مگابایت است.`
          : "";
  const lowCredit = !!limits && !!me.data && me.data.credit_seconds < limits.price_seconds;
  const consentMissing = !!limits && !limits.local_available && !consent;

  async function start() {
    if (!file || invalid || lowCredit || consentMissing || locked.current) return;
    locked.current = true;
    setError("");
    const controller = new AbortController();
    abort.current = controller;
    try {
      if (session.current && session.current.file !== file) discardSession();
      setPhase("uploading");
      session.current ??= await openSession(file, controller.signal);
      const upload = session.current;
      if (!upload.committed) {
        await sendFile(upload, controller.signal, setSent);
        setPhase("checking");
        await api.media.commit(upload.uploadId, controller.signal);
        upload.committed = true;
      }
      setPhase("submitting");
      const { job } = await api.media.transcribe(
        {
          upload_id: upload.uploadId,
          language,
          title: title.trim(),
          output_formats: [format],
          external_consent: consent,
        },
        controller.signal,
      );
      session.current = null;
      setFile(null);
      setSent(0);
      showJob(job.job_id);
      me.reload();
    } catch (failure) {
      if (!controller.signal.aborted) {
        if (failure instanceof ApiError && failure.code && SESSION_LOST.has(failure.code)) {
          session.current = null;
          setSent(0);
        }
        setError(errorText(failure));
      }
    } finally {
      locked.current = false;
      setPhase("idle");
    }
  }

  function cancelUpload() {
    abort.current?.abort();
    discardSession();
  }

  return (
    <div className="space-y-4">
      <ScreenHeader
        title="صوت و ویدیو به جزوه"
        subtitle="فایل درس را بارگذاری کنید؛ متن آن استخراج و جزوه ساخته می‌شود."
      />
      {jobId ? (
        <JobTracker key={jobId} jobId={jobId} onJob={showJob} onSettled={me.reload} />
      ) : info.loading ? (
        <p role="status">در حال بررسی سرویس…</p>
      ) : !limits ? (
        <Card className="space-y-2">
          <p role="alert">وضعیت سرویس دریافت نشد.</p>
          <Button onClick={info.reload}>تلاش دوباره</Button>
        </Card>
      ) : !limits.available ? (
        <Card className="space-y-2">
          <p role="status">تبدیل گفتار روی سرور اکنون در دسترس نیست.</p>
          <Link to="/app/tinyasr">تبدیل گفتار در مرورگر خودتان</Link>
        </Card>
      ) : (
        <Card className="space-y-3">
          <p className="text-sm leading-6 text-muted">
            فایل شما به سرور گاماس بارگذاری می‌شود و آن‌جا به متن تبدیل می‌شود. فایل و صدای استخراج‌شده به‌صورت
            خصوصی روی سرور نگه داشته می‌شوند. متن برای ساخت جزوه به سرویس هوش مصنوعی فرستاده می‌شود.
          </p>
          <label className="block text-sm font-medium" htmlFor="media-file">
            فایل صوتی یا تصویری (حداکثر {toFa(Math.floor(limits.max_file_size_bytes / MB))} مگابایت و{" "}
            {toFa(Math.floor(limits.max_duration_seconds / 60))} دقیقه)
          </label>
          <input
            id="media-file"
            type="file"
            className={FIELD}
            accept={limits.extensions.join(",")}
            disabled={busy}
            onChange={(event) => {
              const next = event.target.files?.[0] ?? null;
              discardSession();
              setError("");
              setFile(next);
            }}
          />
          {invalid && <p role="alert">{invalid}</p>}
          <label className="block text-sm font-medium" htmlFor="media-title">عنوان جزوه (اختیاری)</label>
          <input
            id="media-title"
            className={FIELD}
            maxLength={200}
            value={title}
            disabled={busy}
            onChange={(event) => setTitle(event.target.value)}
          />
          <div className="flex flex-wrap gap-2">
            <Segmented<"fa" | "en">
              ariaLabel="زبان گفتار"
              value={language}
              onChange={setLanguage}
              options={[{ value: "fa", label: "گفتار فارسی" }, { value: "en", label: "گفتار انگلیسی" }]}
            />
            <Segmented<"pdf" | "docx">
              ariaLabel="قالب جزوه"
              value={format}
              onChange={setFormat}
              options={[{ value: "pdf", label: "PDF" }, { value: "docx", label: "DOCX" }]}
            />
          </div>
          {limits.external_available && (
            <label className="flex items-start gap-2 text-sm leading-6">
              <input
                type="checkbox"
                className="mt-1.5"
                checked={consent}
                disabled={busy}
                onChange={(event) => setConsent(event.target.checked)}
              />
              <span>
                {limits.local_available
                  ? "اگر مدل سرور گاماس مشغول یا ناتوان از پردازش فایل بود، اجازه می‌دهم صدای فایل برای تبدیل به متن به یک سرویس بیرونی (شخص ثالث) فرستاده شود. بدون این اجازه، فایل در صف مدل سرور می‌ماند."
                  : "اجازه می‌دهم صدای فایل برای تبدیل به متن به یک سرویس بیرونی (شخص ثالث) فرستاده شود. بدون این اجازه پردازش ممکن نیست."}
              </span>
            </label>
          )}
          <p className="text-sm">
            هزینه: {formatCredit(limits.price_seconds)} اعتبار · موجودی:{" "}
            {me.data ? formatCredit(me.data.credit_seconds) : "—"}
          </p>
          {lowCredit && (
            <p role="alert">
              {ERRORS.insufficient_balance} <Link to="/app/wallet">کیف پول</Link>
            </p>
          )}
          {phase === "uploading" && file && (
            <div role="status" className="space-y-1">
              <Progress value={sent} total={file.size} label="پیشرفت بارگذاری" />
              <p className="text-sm">
                بارگذاری: {toFa((sent / MB).toFixed(1))} از {toFa((file.size / MB).toFixed(1))} مگابایت
              </p>
            </div>
          )}
          {phase === "checking" && <p role="status">بررسی فایل روی سرور…</p>}
          {phase === "submitting" && <p role="status">ثبت درخواست…</p>}
          {error && <p role="alert">{error}</p>}
          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              disabled={busy || !file || !!invalid || lowCredit || consentMissing}
              onClick={() => void start()}
            >
              {session.current && error ? "ادامه و تلاش دوباره" : "بارگذاری و ساخت جزوه"}
            </Button>
            {phase === "uploading" && <Button onClick={cancelUpload}>لغو بارگذاری</Button>}
          </div>
        </Card>
      )}
    </div>
  );
}

function JobTracker({ jobId, onJob, onSettled }: {
  jobId: string; onJob: (id: string | null) => void; onSettled: () => void;
}) {
  const [job, setJob] = useState<BookletJob | null>(null);
  const [transcript, setTranscript] = useState("");
  const [assets, setAssets] = useState<StudyAsset[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const locked = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let delay = 3000;
    let haveTranscript = false;
    async function poll() {
      try {
        const { job: current } = await api.getJob(jobId, controller.signal);
        if (controller.signal.aborted) return;
        setJob(current);
        setError("");
        delay = 3000;
        if (!haveTranscript && !(current.status === "running" && BEFORE_TRANSCRIPT.has(current.stage))
            && current.status !== "queued") {
          try {
            const { text } = await api.media.transcript(jobId, controller.signal);
            haveTranscript = true;
            if (!controller.signal.aborted) setTranscript(text);
          } catch { /* not produced (yet): the job status already explains why */ }
        }
        const packId = current.result_reference?.pack_id;
        if (current.status === "completed" && packId) {
          const pack = await api.getPack(packId, controller.signal);
          if (!controller.signal.aborted) setAssets(pack.assets);
        }
        if (controller.signal.aborted) return;
        if (terminal(current)) onSettled();
        else timer = setTimeout(poll, delay);
      } catch (failure) {
        if (controller.signal.aborted) return;
        const status = failure instanceof ApiError ? failure.status : null;
        setError(status === 404 ? "این درخواست یافت نشد." : errorText(failure));
        if (status === 401 || status === 403 || status === 404) return;
        delay = Math.min(delay * 2, 15000);
        timer = setTimeout(poll, delay);
      }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
    // `onSettled` only refreshes the balance; it must not restart polling.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, refresh]);

  async function act(action: "cancel" | "retry") {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    try {
      const response = action === "cancel" ? await api.cancelJob(jobId) : await api.retryJob(jobId);
      if (action === "retry") onJob(response.job.job_id);
      else { setJob(response.job); setRefresh((v) => v + 1); }
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }

  async function download(asset: StudyAsset) {
    const packId = job?.result_reference?.pack_id;
    if (!packId) return;
    try {
      const downloaded = await api.downloadAsset(packId, asset.asset_id);
      saveBlob(downloaded.blob, downloaded.filename ?? asset.title);
    } catch (failure) {
      setError(errorText(failure));
    }
  }

  return (
    <Card className="space-y-3">
      {!job && !error && <p role="status">دریافت وضعیت…</p>}
      {job && (
        <div role="status" className="space-y-1">
          <p className="font-medium">{STATUS[job.status]}</p>
          {job.status === "running" && STAGE[job.stage] && <p className="text-sm text-muted">{STAGE[job.stage]}</p>}
          {!terminal(job) && (
            <p className="text-xs text-faint">می‌توانید این صفحه را ببندید؛ پردازش روی سرور ادامه دارد.</p>
          )}
          {["failed", "retry_wait"].includes(job.status) && job.safe_error_message && <p>{job.safe_error_message}</p>}
          {job.status === "failed" && <p className="text-sm">اعتبار رزروشده آزاد شد.</p>}
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {transcript && (
        <details>
          <summary className="min-h-[44px] cursor-pointer text-sm font-medium">پیش‌نمایش متن گفتار</summary>
          <p dir="auto" className="max-h-72 overflow-y-auto whitespace-pre-wrap text-sm leading-7">{transcript}</p>
        </details>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {job && ["queued", "retry_wait"].includes(job.status) && (
          <Button disabled={busy} onClick={() => void act("cancel")}>لغو درخواست</Button>
        )}
        {job?.can_retry && (
          <Button disabled={busy} onClick={() => void act("retry")}>تلاش دوباره با رزرو اعتبار</Button>
        )}
        {assets.map((asset) => (
          <Button key={asset.asset_id} variant="primary" onClick={() => void download(asset)}>
            دریافت {asset.kind.toUpperCase()}
          </Button>
        ))}
        {job?.status === "completed" && <Link to="/app/library">مشاهده در کتابخانه</Link>}
        {(!job || terminal(job)) && <Button onClick={() => onJob(null)}>فایل جدید</Button>}
      </div>
    </Card>
  );
}
