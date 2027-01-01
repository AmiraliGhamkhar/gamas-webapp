import { useState } from "react";
import { Link } from "react-router-dom";
import { describeError, useAsync } from "../../lib/useAsync";
import { api, type BookletJob, type GenerateQuestionsRequest, type QuestionFields } from "../../services/api";
import { Button } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { useToast } from "../../ui/ToastProvider";
import { ExportHistory } from "./ExportHistory";
import { GeneratorPanel } from "./GeneratorPanel";
import { FlushRegistryContext, flushAll, newIdempotencyKey, useJobWatch, type FlushRegistry } from "./hooks";
import { AddQuestion, QuestionEditor } from "./QuestionEditor";
import { SectionEditor } from "./SectionEditor";

const NOT_EDITABLE = "این جزوه هنوز ساختار قابل ویرایش ندارد.";

function jobMessage(job: BookletJob): string {
  const quality = job.result_reference?.quality?.summary;
  const detail = quality ? ` (${quality})` : "";
  if (job.status === "completed") {
    const made = job.result_reference?.generated;
    return made !== undefined ? `${made} سؤال ساخته شد.${detail}` : "خروجی تازه آماده شد.";
  }
  return (job.safe_error_message || "کار انجام نشد.") + detail;
}

/** Booklet section editor, question editor and question generator for one pack. */
export function BookletEditor({ packId }: { packId: number }) {
  const editor = useAsync(() => api.getBookletEditor(packId), [packId]);
  // A reload remounts every card so local drafts take the server's versions.
  const [generation, setGeneration] = useState(0);
  const toast = useToast();
  const [actionError, setActionError] = useState<string | null>(null);
  const [exportsVersion, setExportsVersion] = useState(0);
  const [pendingSaves] = useState<FlushRegistry>(() => new Set());
  const reload = () => { editor.reload(); setGeneration((value) => value + 1); };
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
    setExportsVersion((value) => value + 1);
  });

  const act = async (work: () => Promise<unknown>, refresh = true) => {
    setActionError(null);
    try {
      // Structural changes reload every card: save pending edits first.
      await flushAll(pendingSaves);
      await work();
      if (refresh) reload();
    } catch (error) {
      const msg = describeError(error);
      setActionError(msg);
      toast.error("عملیات انجام نشد", msg);
    }
  };

  if (editor.loading && !editor.data) return <ListSkeleton rows={4} />;
  if (editor.error && !editor.data) {
    return <ErrorState message={editor.status === 409 ? NOT_EDITABLE : editor.error} onRetry={editor.reload} />;
  }
  const data = editor.data;
  if (!data) return null;
  const questions = data.questions;

  const generate = (request: GenerateQuestionsRequest) => act(async () => {
    const admitted = await api.generateQuestions(packId, { ...request, idempotency_key: newIdempotencyKey("gen") });
    toast.info("در صف پردازش", "درخواست ساخت سؤال در صف قرار گرفت.");
    questionJob.watch(admitted.job);
  }, false);
  const regenerate = (questionId: number) => act(async () => {
    const admitted = await api.regenerateQuestion(packId, questionId, { idempotency_key: newIdempotencyKey("regen") });
    questionJob.watch(admitted.job);
  }, false);
  const move = (index: number, delta: -1 | 1) => act(() => {
    const order = questions.map((question) => question.question_id);
    const [moved] = order.splice(index, 1);
    order.splice(index + delta, 0, moved);
    return api.reorderQuestions(packId, order);
  });
  const add = (fields: QuestionFields) => act(() => api.createQuestion(packId, fields));
  const sections = data.sections;
  const moveSection = (index: number, delta: -1 | 1) => act(() => {
    const order = sections.map((section) => section.section_id);
    const [moved] = order.splice(index, 1);
    order.splice(index + delta, 0, moved);
    return api.reorderSections(packId, order);
  });
  const deleteSection = (sectionId: number, version: number) => {
    if (typeof window !== "undefined" && typeof window.confirm === "function"
      && !window.confirm("این بخش حذف شود؟ سؤال‌های آن نگه داشته می‌شوند و فقط از بخش جدا می‌شوند.")) return;
    void act(async () => {
      const result = await api.deleteSection(packId, sectionId, version);
      if (result.detached_questions > 0) toast.warning("بخش حذف شد", `${result.detached_questions} سؤال از بخش حذف‌شده جدا و نگه داشته شد.`);
      else toast.success("بخش حذف شد", "تغییرات جزوه ذخیره شد.");
    });
  };
  const addSection = () => act(() => api.createSection(packId, {
    heading: "بخش تازه", after_section_id: sections.length ? sections[sections.length - 1].section_id : null,
  }));
  const maxSections = data.limits.max_sections ?? 200;
  const exportBooklet = () => act(async () => {
    const admitted = await api.exportBooklet(packId, ["pdf", "docx"]);
    toast.info("ساخت خروجی آغاز شد", "ساخت خروجی PDF و Word در حال انجام است.");
    exportJob.watch(admitted.job);
  }, false);

  return (
    <FlushRegistryContext.Provider value={pendingSaves}>
    <div className="space-y-4" dir="rtl" key={generation}>
      <header className="space-y-1">
        <Link to="/app/library" className="text-xs text-brand">بازگشت به کتابخانه</Link>
        <h1 className="text-lg font-medium text-text">{data.pack.title}</h1>
        <p className="text-xs text-muted">تغییرات به‌طور خودکار ذخیره می‌شوند.</p>
      </header>

      {actionError && <p className="text-xs leading-6 text-bad" role="alert">{actionError}</p>}

      <section className="space-y-3" aria-label="بخش‌های جزوه">
        <h2 className="text-base font-medium text-text">بخش‌های جزوه</h2>
        {sections.map((section, index) => (
          <SectionEditor
            key={`${section.section_id}-${section.version}`}
            packId={packId}
            section={section}
            index={index}
            total={sections.length}
            onConflict={reload}
            onMove={(delta) => void moveSection(index, delta)}
            onDelete={() => deleteSection(section.section_id, section.version)}
          />
        ))}
        <Button variant="ghost" disabled={sections.length >= maxSections} onClick={() => void addSection()}>
          افزودن بخش
        </Button>
      </section>

      <GeneratorPanel sections={data.sections} limits={data.limits} busy={questionJob.running} onGenerate={generate} />

      <section className="space-y-3" aria-label="سؤال‌ها">
        <h2 className="text-base font-medium text-text">سؤال‌ها ({questions.length})</h2>
        {questions.length === 0 && <InlineNote>هنوز سؤالی برای این جزوه ثبت نشده است.</InlineNote>}
        {questions.map((question, index) => (
          <QuestionEditor
            key={`${question.question_id}-${question.version}`}
            packId={packId}
            question={question}
            index={index}
            total={questions.length}
            busy={questionJob.running}
            onMove={(delta) => void move(index, delta)}
            onDelete={() => void act(() => api.deleteQuestion(packId, question.question_id))}
            onRegenerate={() => void regenerate(question.question_id)}
            onConflict={reload}
          />
        ))}
        <AddQuestion onAdd={add} />
      </section>

      <Button block icon="download" disabled={exportJob.running} onClick={() => void exportBooklet()}>
        {exportJob.running ? "در حال ساخت خروجی…" : "خروجی PDF و Word با ویرایش‌ها"}
      </Button>
      <ExportHistory packId={packId} refreshKey={exportsVersion} />
    </div>
    </FlushRegistryContext.Provider>
  );
}
