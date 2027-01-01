import { useState } from "react";
import { Link } from "react-router-dom";
import { toFa } from "../../lib/format";
import { describeError, useAsync } from "../../lib/useAsync";
import {
  api,
  saveBlob,
  type BookletJob,
  type BookletVariant,
  type GenerateQuestionsRequest,
  type QuestionFields,
  type StudioTranscript,
} from "../../services/api";
import { ExportHistory } from "../editor/ExportHistory";
import { FlushRegistryContext, flushAll, newIdempotencyKey, useJobWatch, type FlushRegistry } from "../editor/hooks";
import { SectionEditor } from "../editor/SectionEditor";
import { Icon, type IconName } from "../../ui/Icon";
import { Button, Segmented } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { useToast } from "../../ui/ToastProvider";
import { AskTab } from "./AskTab";
import { BookletReader } from "./BookletReader";
import { HighlightsTab } from "./HighlightsTab";
import { QuestionsTab } from "./QuestionsTab";
import { TranscriptTab } from "./TranscriptTab";

type StudioTab = "booklet" | "highlights" | "transcript" | "ask" | "questions";

const TABS: { id: StudioTab; label: string; icon: IconName }[] = [
  { id: "booklet", label: "جزوه", icon: "doc" },
  { id: "highlights", label: "نکته‌ها", icon: "spark" },
  { id: "transcript", label: "متن کلاس", icon: "text" },
  { id: "ask", label: "بپرس", icon: "send" },
  { id: "questions", label: "سؤال‌ها", icon: "review" },
];

function jobMessage(job: BookletJob): string {
  const quality = job.result_reference?.quality?.summary;
  const detail = quality ? ` (${quality})` : "";
  if (job.status === "completed") {
    const made = job.result_reference?.generated;
    return made !== undefined ? `${toFa(made)} سؤال ساخته شد.${detail}` : "خروجی تازه آماده شد.";
  }
  return (job.safe_error_message || "کار انجام نشد.") + detail;
}

/**
 * Unified single-page Gamas Booklet Studio:
 * Complete/Summary lossless scientific booklet, Highlights, Editable Transcript,
 * Grounded Ask AI with timestamps, Practice Questions, Instant Downloads & Share.
 */
export function BookletStudio({
  packId,
  initialVariant = "full",
}: {
  packId: number;
  initialVariant?: BookletVariant;
}) {
  const studio = useAsync(() => api.getBookletStudio(packId), [packId]);
  const [activeTab, setActiveTab] = useState<StudioTab>("booklet");
  const [variant, setVariant] = useState<BookletVariant>(initialVariant);
  const [editingBooklet, setEditingBooklet] = useState(false);
  const [showDownloadMenu, setShowDownloadMenu] = useState(false);
  const [showSettings, setShowSettings] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);
  const toast = useToast();
  const [actionError, setActionError] = useState<string | null>(null);
  const [generation, setGeneration] = useState(0);
  const [exportsVersion, setExportsVersion] = useState(0);
  const [localTranscript, setLocalTranscript] = useState<StudioTranscript | null>(null);
  const [focusSegmentId, setFocusSegmentId] = useState<string | null>(null);
  const [pendingSaves] = useState<FlushRegistry>(() => new Set());

  const reload = () => {
    studio.reload();
    setGeneration((v) => v + 1);
  };

  const questionJob = useJobWatch((job) => {
    const msg = jobMessage(job);
    if (job.status === "failed") toast.error("ساخت سؤال ناموفق بود", msg);
    else toast.success("سؤال‌ها آماده شدند", msg);
    reload();
  });
  const exportJob = useJobWatch((job) => {
    const msg = jobMessage(job);
    if (job.status === "failed") toast.error("ساخت خروجی ناموفق بود", msg);
    else toast.success("خروجی آماده شد", msg);
    setExportsVersion((v) => v + 1);
  });

  const act = async (work: () => Promise<unknown>, refresh = true) => {
    setActionError(null);
    try {
      await flushAll(pendingSaves);
      await work();
      if (refresh) reload();
    } catch (error) {
      const msg = describeError(error);
      setActionError(msg);
      toast.error("عملیات انجام نشد", msg);
    }
  };

  if (studio.loading && !studio.data) return <ListSkeleton rows={4} />;
  if (studio.error && !studio.data) {
    return <ErrorState message={studio.error} onRetry={studio.reload} />;
  }
  const data = studio.data;
  if (!data) return null;

  const transcript = localTranscript ?? data.transcript;
  const activeBooklet = variant === "summary" ? data.summary_booklet ?? data.booklet : data.booklet;
  const audioAsset = data.assets.find((a) => a.kind === "audio" || a.mime_type.startsWith("audio/"));

  const instantDownload = async (format: "pdf" | "docx" | "txt", targetVariant: BookletVariant) => {
    const key = `${format}-${targetVariant}`;
    setDownloading(key);
    setActionError(null);
    setShowDownloadMenu(false);
    try {
      await flushAll(pendingSaves);
      const res = await api.downloadStudioFile(packId, format, targetVariant);
      const fallback = `${targetVariant === "summary" ? "خلاصه_" : ""}${data.pack.title}.${format}`;
      saveBlob(res.blob, res.filename || fallback);
      toast.success("فایل دانلود شد", "نسخهٔ انتخاب‌شده روی دستگاه شما ذخیره شد.");
    } catch (err) {
      const msg = describeError(err) || "دانلود فایل انجام نشد.";
      setActionError(msg);
      toast.error("دانلود ناموفق بود", msg);
    } finally {
      setDownloading(null);
    }
  };

  const shareSession = async () => {
    const url = typeof window !== "undefined" ? window.location.href : "";
    const text = `جزوهٔ «${data.pack.title}» در گاماس\n${url}`;
    try {
      if (typeof navigator !== "undefined" && typeof navigator.share === "function") {
        await navigator.share({ title: data.pack.title, text, url });
      } else if (typeof navigator !== "undefined" && navigator.clipboard) {
        await navigator.clipboard.writeText(text);
        toast.success("کپی شد", "لینک و عنوان جزوه برای اشتراک‌گذاری کپی شد.");
      }
    } catch {
      /* user cancelled share */
    }
  };

  const generateQuestions = (request: GenerateQuestionsRequest) =>
    void act(async () => {
      const admitted = await api.generateQuestions(packId, {
        ...request,
        idempotency_key: newIdempotencyKey("gen"),
      });
      toast.info("در صف پردازش", "درخواست ساخت سؤال در صف قرار گرفت.");
      questionJob.watch(admitted.job);
    }, false);

  const regenerateQuestion = (questionId: number) =>
    void act(async () => {
      const admitted = await api.regenerateQuestion(packId, questionId, {
        idempotency_key: newIdempotencyKey("regen"),
      });
      questionJob.watch(admitted.job);
    }, false);

  const moveQuestion = (index: number, delta: -1 | 1) =>
    void act(() => {
      const order = data.questions.map((q) => q.question_id);
      const [moved] = order.splice(index, 1);
      order.splice(index + delta, 0, moved);
      return api.reorderQuestions(packId, order);
    });

  const addQuestion = (fields: QuestionFields) =>
    act(() => api.createQuestion(packId, fields));

  const moveSection = (index: number, delta: -1 | 1) =>
    void act(() => {
      const order = data.sections.map((s) => s.section_id);
      const [moved] = order.splice(index, 1);
      order.splice(index + delta, 0, moved);
      return api.reorderSections(packId, order);
    });

  const deleteSection = (sectionId: number, version: number) => {
    if (
      typeof window !== "undefined" &&
      typeof window.confirm === "function" &&
      !window.confirm("این بخش حذف شود؟ سؤال‌های آن نگه داشته می‌شوند.")
    ) {
      return;
    }
    void act(async () => {
      await api.deleteSection(packId, sectionId, version);
    });
  };

  const addSection = () =>
    void act(() =>
      api.createSection(packId, {
        heading: "بخش تازه",
        after_section_id: data.sections.length ? data.sections[data.sections.length - 1].section_id : null,
      }),
    );

  const exportDurable = (targetVariant: BookletVariant) =>
    void act(async () => {
      const admitted = await api.exportBooklet(packId, ["pdf", "docx"], newIdempotencyKey("exp"), targetVariant);
      toast.info(
        "ساخت خروجی آغاز شد",
        targetVariant === "summary"
          ? "ساخت نسخهٔ بایگانی خلاصه (PDF و Word) آغاز شد."
          : "ساخت نسخهٔ بایگانی کامل (PDF و Word) آغاز شد.",
      );
      exportJob.watch(admitted.job);
    }, false);

  return (
    <FlushRegistryContext.Provider value={pendingSaves}>
      <div className="mx-auto max-w-4xl space-y-4 pb-8" dir="rtl" key={generation}>
        {/* Sticky Unified Top Action Bar */}
        <header className="sticky top-0 z-20 space-y-3 rounded-2xl border border-line bg-surface/95 p-3 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2">
              <Link
                to="/app/library"
                className="inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold text-brand hover:bg-brand/10"
              >
                <Icon name="back" size={14} />
                <span>درس‌ها</span>
              </Link>
              <h1 className="truncate text-sm font-bold text-text sm:text-base">{data.pack.title}</h1>
            </div>

            <div className="flex flex-wrap items-center gap-1.5">
              {/* Download dropdown */}
              <div className="relative">
                <Button
                  variant="secondary"
                  icon={downloading ? "refresh" : "download"}
                  disabled={!!downloading}
                  onClick={() => {
                    setShowDownloadMenu((v) => !v);
                    setShowSettings(false);
                  }}
                >
                  {downloading ? "در حال آماده…" : "دانلود"}
                </Button>
                {showDownloadMenu && (
                  <div className="absolute left-0 top-full z-30 mt-1.5 w-60 rounded-2xl border border-line bg-surface p-1.5 shadow-lg">
                    <button
                      type="button"
                      onClick={() => void instantDownload("pdf", "full")}
                      className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-right text-xs font-medium text-text hover:bg-surface2"
                    >
                      <span>جزوهٔ کامل (PDF)</span>
                      <span className="text-brand">پیشنهادی</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void instantDownload("pdf", "summary")}
                      className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-right text-xs font-medium text-text hover:bg-surface2"
                    >
                      <span>جزوهٔ خلاصهٔ علمی (PDF)</span>
                      <span className="text-amber-600">شب امتحان</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void instantDownload("docx", "full")}
                      className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-right text-xs text-text hover:bg-surface2"
                    >
                      <span>جزوهٔ کامل (Word)</span>
                      <span className="text-muted">DOCX</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void instantDownload("docx", "summary")}
                      className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-right text-xs text-text hover:bg-surface2"
                    >
                      <span>جزوهٔ خلاصهٔ علمی (Word)</span>
                      <span className="text-muted">DOCX</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => void instantDownload("txt", "full")}
                      className="flex w-full items-center justify-between rounded-xl px-3 py-2 text-right text-xs text-text hover:bg-surface2"
                    >
                      <span>متن کامل کلاس (TXT)</span>
                      <span className="text-muted">متن</span>
                    </button>
                  </div>
                )}
              </div>

              <Button variant="primary" icon="share" onClick={() => void shareSession()}>
                اشتراک
              </Button>

              <button
                type="button"
                aria-label="تنظیمات جزوه"
                onClick={() => {
                  setShowSettings((v) => !v);
                  setShowDownloadMenu(false);
                }}
                className={`flex h-10 w-10 items-center justify-center rounded-full border transition ${
                  showSettings
                    ? "border-brand bg-brand/10 text-brand"
                    : "border-line bg-surface2 text-muted hover:text-text"
                }`}
              >
                <Icon name="info" size={18} />
              </button>
            </div>
          </div>

          {/* 5-Tab Bar (all competitor features + Gamas upgrades in one bar) */}
          <nav
            aria-label="بخش‌های استودیوی جزوه"
            className="grid grid-cols-5 gap-1 rounded-2xl bg-surface2 p-1"
          >
            {TABS.map((tab) => {
              const active = activeTab === tab.id;
              const badge =
                tab.id === "highlights"
                  ? data.highlights.length
                  : tab.id === "questions"
                    ? data.questions.length
                    : null;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setActiveTab(tab.id)}
                  className={`flex flex-col items-center justify-center gap-0.5 rounded-xl px-1.5 py-2 text-xs font-semibold transition sm:flex-row sm:gap-1.5 ${
                    active
                      ? "bg-brand text-white shadow-sm"
                      : "text-muted hover:bg-surface hover:text-text"
                  }`}
                >
                  <Icon name={tab.icon} size={16} />
                  <span>{tab.label}</span>
                  {badge !== null && badge > 0 && (
                    <span
                      className={`nums hidden rounded-full px-1.5 text-[10px] sm:inline-block ${
                        active ? "bg-white/20 text-white" : "bg-surface text-muted"
                      }`}
                    >
                      {toFa(badge)}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        </header>

        {/* Settings / Export Archive Panel */}
        {showSettings && (
          <section className="space-y-3 rounded-2xl border border-line bg-surface p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-text">تنظیمات و بایگانی خروجی‌ها</h2>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" disabled={exportJob.running} onClick={() => exportDurable("full")}>
                  بایگانی نسخهٔ کامل
                </Button>
                <Button variant="ghost" disabled={exportJob.running} onClick={() => exportDurable("summary")}>
                  بایگانی نسخهٔ خلاصه
                </Button>
              </div>
            </div>
            <ExportHistory packId={packId} refreshKey={exportsVersion} />
          </section>
        )}


        {actionError && (
          <p className="text-xs leading-6 text-bad" role="alert">
            {actionError}
          </p>
        )}

        {/* TAB 1: BOOKLET (Complete vs Lossless Summary + Inline Edit) */}
        {activeTab === "booklet" && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-line bg-surface p-3">
              <Segmented<BookletVariant>
                ariaLabel="حالت مطالعهٔ جزوه"
                value={variant}
                onChange={setVariant}
                options={[
                  { value: "full", label: "حالت کامل" },
                  { value: "summary", label: "خلاصهٔ علمی (بدون حذف مطلب)" },
                ]}
              />
              {data.sections.length > 0 && (
                <Button
                  variant={editingBooklet ? "primary" : "ghost"}
                  onClick={() => setEditingBooklet((v) => !v)}
                >
                  {editingBooklet ? "بازگشت به نمای مطالعه" : "ویرایش بخش‌ها و جداول"}
                </Button>
              )}
            </div>

            {editingBooklet ? (
              <section className="space-y-3" aria-label="ویرایش بخش‌های جزوه">
                {data.sections.map((section, index) => (
                  <SectionEditor
                    key={`${section.section_id}-${section.version}`}
                    packId={packId}
                    section={section}
                    index={index}
                    total={data.sections.length}
                    onConflict={reload}
                    onMove={(delta) => moveSection(index, delta)}
                    onDelete={() => deleteSection(section.section_id, section.version)}
                  />
                ))}
                <Button
                  variant="ghost"
                  disabled={data.sections.length >= (data.limits.max_sections ?? 200)}
                  onClick={addSection}
                >
                  افزودن بخش تازه
                </Button>
              </section>
            ) : activeBooklet ? (
              <BookletReader booklet={activeBooklet} variant={variant} />
            ) : (
              <InlineNote>ساختار جزوه هنوز آماده نشده است.</InlineNote>
            )}
          </div>
        )}

        {/* TAB 2: HIGHLIGHTS */}
        {activeTab === "highlights" && (
          <HighlightsTab packId={packId} highlights={data.highlights} />
        )}

        {/* TAB 3: TRANSCRIPT */}
        {activeTab === "transcript" && (
          <TranscriptTab
            packId={packId}
            transcript={transcript}
            audioAsset={audioAsset}
            focusSegmentId={focusSegmentId}
            onTranscriptUpdated={(next) => setLocalTranscript(next)}
          />
        )}

        {/* TAB 4: ASK AI */}
        {activeTab === "ask" && (
          <AskTab
            packId={packId}
            quickPrompts={data.quick_prompts}
            onJumpToSegment={(segId) => {
              setFocusSegmentId(segId);
              setActiveTab("transcript");
            }}
          />
        )}

        {/* TAB 5: QUESTIONS */}
        {activeTab === "questions" && (
          <QuestionsTab
            packId={packId}
            sections={data.sections}
            questions={data.questions}
            limits={data.limits}
            busy={questionJob.running}
            onGenerate={generateQuestions}
            onRegenerate={regenerateQuestion}
            onMove={moveQuestion}
            onDelete={(qid) => void act(() => api.deleteQuestion(packId, qid))}
            onAdd={addQuestion}
            onReload={reload}
          />
        )}
      </div>
    </FlushRegistryContext.Provider>
  );
}
