/** Transcript-only submission. Audio/Blob/ASR state never crosses this boundary. */
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, saveBlob, type BookletJob, type StudyAsset } from "../../services/api";
import { useAsync } from "../../lib/useAsync";
import { toFa, formatCredits } from "../../lib/format";
import { sha256Hex } from "../../tinyasr/integrity";
import { Button, Card, SectionTitle, Segmented } from "../../ui/primitives";

const terminal = (job: BookletJob) => ["completed", "failed", "cancelled"].includes(job.status);
const labels: Record<string, string> = { queued: "در صف", running: "در حال پردازش", retry_wait: "انتظار تلاش خودکار", completed: "تکمیل شد", failed: "ناموفق", cancelled: "لغو شد" };
function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "insufficient_balance") return "اعتبار کافی نیست. لطفاً اعتبار حساب را افزایش دهید.";
    if (error.code === "queue_capacity") return "ظرفیت صف تکمیل است؛ کمی بعد دوباره تلاش کنید.";
    if (error.code === "user_banned") return "دسترسی این حساب محدود شده است.";
    if (error.kind === "network") return "ارتباط قطع شد. با همان متن دوباره تلاش کنید؛ شناسهٔ ثابت از ثبت تکراری جلوگیری می‌کند.";
    if (error.status === 401) return "برای ادامه وارد حساب شوید.";
  }
  return "دریافت یا ثبت وضعیت انجام نشد. دوباره تلاش کنید.";
}
function remember(key: string, id: string) { try { localStorage.setItem(key, id); } catch { /* storage unavailable */ } }
function recalled(key: string) { try { return localStorage.getItem(key); } catch { return null; } }

export function BookletPanel({ transcript, title, wordCount, disabled }: {
  transcript: string; title: string; wordCount: number; disabled: boolean;
}) {
  const [format, setFormat] = useState<"pdf" | "docx">("pdf");
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<BookletJob | null>(null);
  const [assets, setAssets] = useState<StudyAsset[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [online, setOnline] = useState(() => typeof navigator === "undefined" || navigator.onLine);
  const credits = useAsync(() => api.getMe(), []);
  const userId = credits.data?.user_id;
  const key = userId === undefined ? null : `gamas:booklet:${userId}`;
  const operation = useRef<AbortController | null>(null);
  const locked = useRef(false);
  const revision = useRef(0);
  useEffect(() => () => operation.current?.abort(), []);
  useEffect(() => {
    const onlineNow = () => setOnline(true);
    const offlineNow = () => setOnline(false);
    window.addEventListener("online", onlineNow);
    window.addEventListener("offline", offlineNow);
    return () => { window.removeEventListener("online", onlineNow); window.removeEventListener("offline", offlineNow); };
  }, []);

  // Restore by owner-scoped server lookup, even when no transcript draft is open.
  useEffect(() => {
    if (!key) return;
    const controller = new AbortController();
    const version = revision.current;
    const saved = recalled(key);
    if (saved) setJobId(saved);
    else void api.listJobs(controller.signal).then(({ jobs }) => {
      if (controller.signal.aborted || revision.current !== version) return;
      const recent = jobs.find((row) => row.job_type === "text_booklet");
      if (recent) { remember(key, recent.job_id); setJobId(recent.job_id); }
    }).catch(() => { /* no job is also a valid initial state */ });
    return () => controller.abort();
  }, [key]);

  useEffect(() => {
    if (!jobId || !key) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let delay = 2000;
    async function poll() {
      try {
        const { job: current } = await api.getJob(jobId!, controller.signal);
        if (controller.signal.aborted) return;
        setJob(current); setError(""); delay = 2000;
        if (current.status === "completed" && current.result_reference?.pack_id) {
          const pack = await api.getPack(current.result_reference.pack_id, controller.signal);
          if (!controller.signal.aborted) setAssets(pack.assets);
        }
        if (terminal(current)) {
          credits.reload();
        } else {
          timer = setTimeout(poll, delay);
        }
      } catch (failure) {
        if (controller.signal.aborted) return;
        setError(errorText(failure));
        if (failure instanceof ApiError && [401, 403, 404].includes(failure.status ?? 0)) return;
        delay = Math.min(delay * 2, 15000);
        timer = setTimeout(poll, delay);
      }
    }
    void poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [jobId, key, refresh]);

  async function act(action: "create" | "retry" | "cancel") {
    if (!key || locked.current) return;
    locked.current = true; revision.current += 1; setBusy(true); setError("");
    const controller = new AbortController(); operation.current = controller;
    try {
      let response;
      if (action === "create") {
        const body = { raw_text: transcript.trim(), title: title.trim(), language: "auto" as const,
          note_mode: "full" as const, output_formats: [format] };
        const bytes = new TextEncoder().encode(JSON.stringify(body));
        if (!body.raw_text || bytes.length > 1_000_000 || body.title.length > 200) {
          setError("متن خالی، عنوان بیش از ۲۰۰ نویسه یا حجم درخواست بیش از حد مجاز است."); return;
        }
        const idempotency_key = "web:" + (await sha256Hex(bytes));
        response = await api.createBookletJob({ ...body, idempotency_key }, controller.signal);
      } else if (action === "retry" && job) response = await api.retryJob(job.job_id, controller.signal);
      else if (job) response = await api.cancelJob(job.job_id, controller.signal);
      if (!response || controller.signal.aborted) return;
      remember(key, response.job.job_id); setAssets([]); setJob(response.job);
      setJobId(response.job.job_id); setRefresh(v => v + 1);
      credits.reload();
    } catch (failure) { if (!controller.signal.aborted) setError(errorText(failure)); }
    finally { locked.current = false; if (!controller.signal.aborted) setBusy(false); }
  }
  async function download(asset: StudyAsset) {
    const packId = job?.result_reference?.pack_id;
    if (!packId) return;
    try { const file = await api.downloadAsset(packId, asset.asset_id); saveBlob(file.blob, file.filename ?? asset.title); }
    catch (failure) { setError(errorText(failure)); }
  }
  return <Card className="space-y-3">
    <SectionTitle title="تولید کتابچه از رونوشت" hint="فقط متن ارسال می‌شود؛ صوت و ویدیو در مرورگر می‌مانند." />
    <Segmented<"pdf" | "docx"> ariaLabel="قالب کتابچه" value={format} onChange={setFormat}
      options={[{ value: "pdf", label: "PDF" }, { value: "docx", label: "DOCX" }]} />
    <p>واژه‌ها: {toFa(wordCount)} · اعتبار: {credits.data ? formatCredits(credits.data.credits) : "—"}</p>
    <p className="text-sm">هزینه هنگام ثبت درخواست محاسبه و رزرو می‌شود. ساخت آزمون جداگانه است.</p>
    {!online && <p role="status">شما آفلاین هستید؛ رونوشت محلی حفظ شده است. برای ساخت کتابچه به اینترنت نیاز است و هیچ محتوایی خودکار ارسال نمی‌شود.</p>}
    <Button variant="primary" disabled={!online || disabled || busy || !key || (!!job && !terminal(job))} onClick={() => void act("create")}>
      {busy ? "در حال ثبت…" : "تولید کتابچهٔ ابری"}
    </Button>
    {credits.error && <p role="alert">{credits.error}<Button onClick={credits.reload}>بررسی حساب</Button></p>}
    {error && <p role="alert">{error}</p>}
    {job && <div role="status" className="space-y-2">
      <p>{labels[job.status]} · <span dir="ltr">{job.job_id}</span>{!terminal(job) && typeof job.progress === "number" ? ` · ${toFa(Math.max(0, Math.min(100, Math.round(job.progress))))}٪` : ""}</p>
      {job.progress_message && <p>{job.progress_message}</p>}
      <p dir="ltr">{job.stage}</p>
      {(job.reserved_credits ?? 0) > 0 && <p>اعتبار رزروشده: {formatCredits(job.reserved_credits)}</p>}
      {job.safe_error_message && <p>{job.safe_error_message}</p>}
      {job.error_code && <p dir="ltr">{job.error_code}</p>}
      {["queued", "retry_wait"].includes(job.status) && <Button disabled={busy} onClick={() => void act("cancel")}>لغو کار</Button>}
      {job.can_retry && <Button disabled={busy} onClick={() => void act("retry")}>تلاش دوباره با رزرو اعتبار</Button>}
      {assets.map(asset => <Button key={asset.asset_id} onClick={() => void download(asset)}>دریافت {asset.kind.toUpperCase()}</Button>)}
      {job.status === "completed" && job.result_reference?.pack_id && (
        <div className="flex flex-wrap gap-2 pt-1">
          <Link
            to={`/app/booklets/${job.result_reference.pack_id}`}
            className="inline-flex items-center rounded-xl bg-brand px-3.5 py-2 text-xs font-semibold text-white hover:opacity-95"
          >
            باز کردن در استودیوی جزوه (کامل و خلاصه)
          </Link>
          <Link
            to={`/app/booklets/${job.result_reference.pack_id}?mode=summary`}
            className="inline-flex items-center rounded-xl border border-line bg-surface2 px-3 py-2 text-xs font-semibold text-text hover:bg-surface"
          >
            مشاهدهٔ نسخهٔ خلاصهٔ علمی
          </Link>
        </div>
      )}
      {job.status === "completed" && <Link to="/app/library">مشاهده در کتابخانه</Link>}
    </div>}
  </Card>;
}
