/**
 * Local TinyASR transcription workspace.
 *
 * The source file is decoded and recognized entirely in this browser; the
 * transcript is edited, previewed and stored as a local draft. Only the edited
 * text is sent to the booklet API only after explicit submission.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useTinyAsr } from "../../tinyasr/useTinyAsr";
import {
  inspectMedia,
  openMicrophone,
  type MicrophoneCapture,
  type MediaInspection,
} from "../../tinyasr/media";
import { builtinManifest } from "../../tinyasr/manifest";
import { saveBlob } from "../../services/api";
import { toFa, formatDate } from "../../lib/format";
import {
  Banner,
  Button,
  Card,
  Chip,
  Progress,
  Row,
  ScreenHeader,
  SectionTitle,
} from "../../ui/primitives";
import { megabytes, modelSize, statusChip } from "./shared";
import { TranscriptEditor, DraftsList, wordCount } from "./TranscriptEditor";
import { BookletPanel } from "./BookletPanel";
import type { Transcript } from "../../tinyasr/protocol";
import { draftStoragePersistent, type TranscriptDraft } from "../../tinyasr/drafts";

const ACCEPT = "audio/*,video/*,.mp3,.wav,.m4a,.aac,.flac,.ogg,.oga,.opus,.weba,.mp4,.m4v,.mkv,.mov,.webm,.avi,.ogv";

export function TinyAsrTranscribePage() {
  const tiny = useTinyAsr();
  const manifest = useMemo(() => builtinManifest(), []);
  const model = manifest.models[0];
  const view = tiny.models.find((row) => row.def.id === model.id);

  const [lang, setLang] = useState<string>(model.defaultLang);
  const [source, setSource] = useState<{ blob: Blob; name: string; inspection: MediaInspection } | null>(null);
  const [transcript, setTranscript] = useState<Transcript | null>(null);
  const [edited, setEdited] = useState("");
  const [progress, setProgress] = useState(0);
  const [live, setLive] = useState(false);
  const [rtf, setRtf] = useState(0);
  const [micOn, setMicOn] = useState(false);
  const [micError, setMicError] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");
  const [savedDraft, setSavedDraft] = useState<TranscriptDraft | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const micRef = useRef<MicrophoneCapture | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      micRef.current?.stop();
      abortRef.current?.abort();
    };
  }, []);

  const installed = view?.status === "installed" || view?.status === "ready" || view?.status === "ephemeral";
  const busy = ["downloading", "verifying", "initializing"].includes(view?.status ?? "") || tiny.phase === "decoding" || tiny.phase === "running";
  const [starting, setStarting] = useState(false);
  const startingRef = useRef(false);
  const requiredMb = megabytes(modelSize(model));

  const onTranscript = useCallback((next: Transcript, isLive: boolean) => {
    setTranscript(next);
    setEdited(next.text);
    setLive(isLive);
  }, []);

  // Keep a recoverable local copy while editing; writes are debounced and
  // remain in IndexedDB (or an explicitly ephemeral in-memory fallback).
  useEffect(() => {
    if (!edited.trim() || live) return;
    const timer = window.setTimeout(() => {
      void tiny.saveDraft({
        id: savedDraft?.id,
        createdAt: savedDraft?.createdAt,
        title: draftTitle.trim() || "رونوشت محلی",
        text: edited,
        words: transcript?.words ?? [],
        segments: transcript?.segments ?? [],
        lang: transcript?.lang ?? lang,
        sourceKind: source ? "file" : "microphone",
        sourceName: source?.name,
        durationSec: transcript?.segments.length ? transcript.segments[transcript.segments.length - 1].end : 0,
      }).then(async (draft) => {
        setSavedDraft(draft);
        if (!(await draftStoragePersistent())) setNotice("این پیش‌نویس فقط در حافظهٔ موقت است؛ IndexedDB در دسترس نیست و با بستن صفحه از بین می‌رود.");
      }).catch(() => setNotice("ذخیرهٔ محلی انجام نشد؛ فضای ذخیره‌سازی را بررسی کنید."));
    }, 900);
    return () => window.clearTimeout(timer);
  }, [edited, live, savedDraft?.id, savedDraft?.createdAt, draftTitle, transcript, lang, source, tiny.saveDraft]);

  const pickFile = useCallback((file: File) => {
    try {
      const inspection = inspectSafe(file);
      setSource({ blob: file, name: file.name, inspection });
      setDraftTitle(file.name.replace(/\.[^.]+$/, ""));
      setTranscript(null);
      setEdited("");
      setProgress(0);
      setRtf(0);
      setNotice(null);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "فرمت فایل پشتیبانی نمی‌شود.");
    }
  }, []);

  const ensureModel = useCallback(async () => {
    if (!installed) {
      await tiny.install(model.id);
    } else if (!tiny.session?.loadedModelKey) {
      await tiny.install(model.id);
    }
  }, [installed, model.id, tiny]);

  const runFile = useCallback(async () => {
    if (!source || startingRef.current || micOn) return;
    startingRef.current = true; setStarting(true);
    setNotice(null);
    try {
      await ensureModel();
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "دریافت یا بارگذاری مدل ممکن نشد.");
      startingRef.current = false; setStarting(false);
      return;
    }
    setProgress(0);
    try {
      const result = await tiny.transcribe(source.blob, [lang], {
        onTranscript,
        onProgress: (done) => setProgress(done),
      });
      setTranscript(result.transcript);
      setEdited(result.transcript.text);
      setRtf(result.rtf);
      setLive(false);
    } catch (error) {
      // The hook surfaces mediaError/error to the user; this log keeps the
      // failure diagnosable in the console as well.
      console.warn("[gamas] tinyasr: transcription attempt failed.", error);
    } finally { startingRef.current = false; setStarting(false); }
  }, [source, ensureModel, tiny, lang, onTranscript, micOn]);

  const startMic = useCallback(async () => {
    if (startingRef.current || micOn) return;
    startingRef.current = true; setStarting(true);
    setMicError(null);
    setNotice(null);
    try {
      await ensureModel();
    } catch (error) {
      setMicError(error instanceof Error ? error.message : "مدل آماده نیست.");
      startingRef.current = false; setStarting(false);
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      const capture = await openMicrophone(
        (chunk) => tiny.session?.pushAudio(chunk),
        controller.signal,
        () => { setMicOn(false); setLive(false); tiny.session?.stopLiveSession(); },
      );
      if (controller.signal.aborted) { capture.stop(); throw new DOMException("Cancelled", "AbortError"); }
      micRef.current = capture;
      setMicOn(true);
      setLive(true);
      tiny.session?.startLiveSession([lang], lang, { onTranscript, onError: message => {
        controller.abort(); setMicOn(false); setLive(false); setMicError(message);
      } });
    } catch (error) {
      controller.abort();
      setMicError(
        error instanceof Error ? error.message : "دسترسی به میکروفون ممکن نشد.",
      );
    } finally { startingRef.current = false; setStarting(false); }
  }, [ensureModel, tiny, lang, onTranscript, micOn]);

  const stopMic = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    micRef.current?.stop();
    micRef.current = null;
    setMicOn(false);
    tiny.session?.stopLiveSession();
    setLive(false);
  }, [tiny]);

  const saveLocalDraft = useCallback(async () => {
    if (!edited.trim()) return;
    const draft = await tiny.saveDraft({
      title: draftTitle.trim() || "رونوشت محلی",
      text: edited,
      words: transcript?.words ?? [],
      segments: transcript?.segments ?? [],
      lang: transcript?.lang ?? lang,
      sourceKind: source ? "file" : "microphone",
      sourceName: source?.name,
      durationSec: transcript?.segments.length
        ? transcript.segments[transcript.segments.length - 1].end
        : 0,
    });
    setSavedDraft(draft);
    setNotice(await draftStoragePersistent()
      ? "رونوشت در فضای محلی مرورگر ذخیره شد؛ مرورگر ممکن است داده‌ها را پاک کند."
      : "رونوشت فقط در حافظهٔ موقت است و با بستن صفحه از بین می‌رود.");
  }, [edited, draftTitle, tiny, transcript, lang, source]);

  const copyText = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(edited);
    } catch {
      const area = document.createElement("textarea");
      area.value = edited;
      document.body.appendChild(area);
      area.select();
      document.execCommand("copy");
      area.remove();
    }
  }, [edited]);

  const downloadText = useCallback(() => {
    saveBlob(new Blob([edited], { type: "text/plain;charset=utf-8" }), "transcript.txt");
  }, [edited]);

  const openDraft = useCallback((draft: TranscriptDraft) => {
    setEdited(draft.text);
    setTranscript({
      text: draft.text,
      words: draft.words,
      segments: draft.segments,
      lang: draft.lang,
    });
    setDraftTitle(draft.title);
    setSavedDraft(draft);
    setLive(false);
    setProgress(1);
  }, []);

  const modelStatus = view ? statusChip(view.status) : null;

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="تشخیص گفتار محلی"
        subtitle="فایل صوتی یا ویدیو را انتخاب کنید تا متن کلاس همین داخل مرورگر ساخته شود."
      />

      <Banner>
        <div className="flex items-start gap-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm font-semibold text-text">فایل صوتی هرگز به سرور ارسال نمی‌شود</p>
            <p className="mt-1 text-xs leading-5 text-muted">
              پردازش با WebAssembly در همین دستگاه انجام می‌شود؛ ارسال شبکه: ۰ بایت. فقط متن رونوشت
              قابل ارسال است و فقط اگر شما خودتان دستور دهید.
            </p>
          </div>
        </div>
      </Banner>

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <SectionTitle title="مدل محلی" />
          {modelStatus && <Chip tone={modelStatus.tone}>{modelStatus.label}</Chip>}
          <span className="text-[13px] text-faint">
            {model.name} · {requiredMb} مگابایت
          </span>
        </div>
        {!installed && (
          <div className="space-y-2 px-1">
            <p className="text-xs leading-5 text-faint">
              برای اجرای آفلاین، مدل یک بار دریافت و در حافظهٔ مرورگر ذخیره می‌شود. دریافت ناتمام با
              تلاش مجدد ادامه می‌یابد.
            </p>
            {view?.status === "downloading" && view.progress && (
              <div className="flex items-center gap-2 text-[13px] text-faint">
                <Progress value={view.progress.loaded} total={view.progress.total} label="پیشرفت دریافت مدل" />
                <span className="nums">
                  {toFa(Math.round((view.progress.loaded / view.progress.total) * 100))}٪
                </span>
              </div>
            )}
            <div>
              <Button
                variant="primary"
                icon="download"
                disabled={busy || view?.status === "unsupported"}
                onClick={() => void tiny.install(model.id)}
              >
                {view?.status === "partial" ? "تلاش مجدد دریافت" : "دریافت مدل"}
              </Button>
            </div>
            <Link to="/transcribe/models" className="text-[13px] text-brand hover:underline">
              مدیریت مدل‌ها و کش محلی
            </Link>
          </div>
        )}
        {installed && (
          <p className={`px-1 text-[13px] ${view?.status === "ephemeral" ? "text-brand" : "text-ok"}`}>
            {view?.status === "ephemeral"
              ? "این مرورگر ذخیره‌سازی پایدار در دسترس ندارد؛ مدل فقط تا زمان باز بودن صفحه در حافظه است و برای استفادهٔ آفلاین قابل اتکا نیست."
              : view?.status === "ready"
                ? "موتور محلی و مدل پس از بررسی فایل‌های لازم بارگذاری شده‌اند؛ پردازش روی همین دستگاه انجام می‌شود. مرورگر ممکن است داده‌ها را حذف کند."
                : "فایل مدل با SHA-256 تأیید شده است؛ موتور و وابستگی‌های لازم هنگام شروع نیز بررسی می‌شوند. هنوز وضعیت آمادهٔ آفلاین اعلام نمی‌شود."}
          </p>
        )}
      </Card>

      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragOver(false);
          const file = event.dataTransfer.files?.[0];
          if (file) pickFile(file);
        }}
      >
      <Card className={`space-y-3 ${dragOver ? "border-brand" : ""}`}>
        <SectionTitle
          title="ورودی"
          hint="حداکثر ۶۴ مگابایت و یک ساعت؛ پذیرش MP3، WAV، M4A، MP4 یا WebM به کدک مرورگر بستگی دارد."
        />
        <div className="rounded-field border border-dashed border-line bg-bg p-4 text-center">
          <p className="text-sm text-muted">فایل صوتی یا ویدیو را اینجا رها کنید</p>
          <p className="mt-1 text-[13px] text-faint">یا</p>
          <div className="mt-2">
            <Button variant="secondary" icon="audio" onClick={() => inputRef.current?.click()}>
              انتخاب فایل
            </Button>
          </div>
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPT}
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) pickFile(file);
              event.target.value = "";
            }}
          />
        </div>

        {source && (
          <div className="px-1">
            <Row
              icon={source.inspection.kind === "video" ? "video" : "audio"}
              title={source.name}
              meta={`${megabytes(source.inspection.size)} مگابایت · ${
                source.inspection.kind === "video" ? "ویدیو (صدا در مرورگر استخراج می‌شود)" : "صوت"
              }`}
            />
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2 px-1">
          <span className="text-[13px] text-faint">زبان گفتار:</span>
          {model.langs.map((code) => (
            <button
              key={code}
              type="button"
              onClick={() => setLang(code)}
              aria-pressed={lang === code}
              className={`pressable min-h-[44px] rounded-pill border px-3.5 text-[13px] font-medium ${
                lang === code
                  ? "border-brand/40 bg-brandSoft text-brand"
                  : "border-line bg-surface text-faint"
              }`}
            >
              {code === "fa" ? "فارسی" : "انگلیسی"}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2 px-1">
          <Button
            variant="primary"
            icon="spark"
            disabled={!source || busy || starting || micOn || !installed || !tiny.capabilities?.audioDecode}
            onClick={() => void runFile()}
          >
            {tiny.phase === "running" ? "در حال پردازش…" : "پردازش محلی"}
          </Button>
          {!micOn ? (
            <Button
              variant="secondary"
              icon="audio"
              disabled={busy || starting || !installed || !tiny.capabilities?.microphone}
              onClick={() => void startMic()}
            >
              ضبط از میکروفون
            </Button>
          ) : (
            <Button variant="danger" icon="close" onClick={stopMic}>
              پایان ضبط
            </Button>
          )}
          {tiny.phase === "running" && !micOn && (
            <Button variant="danger" onClick={() => tiny.session?.cancel()}>لغو پردازش محلی</Button>
          )}
        </div>

        {micOn && (
          <p className="px-1 text-[13px] text-ok">در حال ضبط و تشخیص زنده…</p>
        )}
        {micError && <p className="px-1 text-[13px] text-bad">{micError}</p>}
        {tiny.mediaError && <p className="px-1 text-[13px] text-bad">{tiny.mediaError}</p>}
        {!tiny.capabilities?.audioDecode && <p className="text-sm">رمزگشای لازم در دسترس نیست؛ مرورگر را به‌روز کنید یا از رونوشت متنی استفاده کنید.</p>}
        {tiny.error && <p className="px-1 text-[13px] text-bad">{tiny.error}</p>}
        {notice && <p className="px-1 text-[13px] text-faint">{notice}</p>}

        {(tiny.phase === "decoding" || tiny.phase === "running") && (
          <div className="space-y-1.5 px-1">
            <div className="flex items-center justify-between text-[13px] text-faint">
              <span>
                {tiny.phase === "decoding"
                  ? "در حال رمزگشایی و نمونه‌برداری مجدد در مرورگر…"
                  : "در حال استخراج جملات و زمان‌بندی…"}
              </span>
              <span className="nums">{toFa(Math.round(progress * 100))}٪</span>
            </div>
            <Progress value={progress} total={1} label="پیشرفت تشخیص گفتار" />
            <p className="text-[13px] text-faint">
              اجرای محلی WebAssembly · ارسال شبکه: ۰ بایت (کاملاً محلی)
              {rtf > 0 ? ` · ضریب زمانی ${toFa(rtf.toFixed(2))}` : ""}
            </p>
          </div>
        )}
      </Card>
      </div>

      {(transcript || live) && (
        <>
          <TranscriptEditor
            value={edited}
            onChange={setEdited}
            lang={transcript?.lang ?? lang}
            live={live}
            onCopy={copyText}
            onDownload={downloadText}
          />
          <Card className="space-y-2">
            <SectionTitle title="ذخیره محلی" hint="رونوشت‌ها فقط در همین مرورگر ذخیره می‌شوند." />
            <div className="flex flex-wrap items-center gap-2 px-1">
              <input
                value={draftTitle}
                onChange={(event) => setDraftTitle(event.target.value)}
                placeholder="عنوان رونوشت"
                className="min-w-0 flex-1 rounded-field border border-line bg-bg px-3 py-2 text-sm text-text outline-none focus:border-brand"
              />
              <Button variant="secondary" icon="check" onClick={() => void saveLocalDraft()}>
                ذخیره محلی
              </Button>
            </div>
            {savedDraft && (
              <p className="px-1 text-[13px] text-ok">
                ذخیره شد: {savedDraft.title} · {formatDate(new Date(savedDraft.updatedAt).toISOString())}
              </p>
            )}
          </Card>
          <DraftsList
            drafts={tiny.drafts}
            onOpen={openDraft}
            onDelete={(id) => void tiny.removeDraft(id)}
          />
        </>
      )}

      <BookletPanel transcript={edited} title={draftTitle || source?.name || "رونوشت"}
        wordCount={wordCount(edited)} disabled={live || !edited.trim()} />

      {!transcript && !live && (
        <Card className="px-4 py-3 text-[13px] leading-5 text-faint">
          <p>
            پس از پردازش، رونوشت در همین صفحه قابل ویرایش است. می‌توانید آن را کپی یا بهصورت متن
            ساده دریافت کنید؛ فایل صوتی یا ویدیو هرگز از دستگاه شما خارج نمی‌شود.
          </p>
          <p className="mt-1">
            نسخهٔ آفلاین بدون اینترنت کار می‌کند؛ تولید کتابچهٔ ابری به اینترنت نیاز دارد.
          </p>
        </Card>
      )}
    </div>
  );
}

function inspectSafe(file: File): MediaInspection {
  return inspectMedia(file, file.name);
}
