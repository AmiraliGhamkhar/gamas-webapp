import { useState } from "react";
import { Link } from "react-router-dom";
import { describeError, useAsync } from "../../lib/useAsync";
import { api, type BookletJob, type GenerateQuestionsRequest, type QuestionFields } from "../../services/api";
import { Button } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";
import { GeneratorPanel } from "./GeneratorPanel";
import { newIdempotencyKey, useJobWatch } from "./hooks";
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
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const reload = () => { editor.reload(); setGeneration((value) => value + 1); };
  const questionJob = useJobWatch((job) => { setNotice(jobMessage(job)); reload(); });
  const exportJob = useJobWatch((job) => setNotice(jobMessage(job)));

  const act = async (work: () => Promise<unknown>, refresh = true) => {
    setActionError(null);
    try {
      await work();
      if (refresh) reload();
    } catch (error) {
      setActionError(describeError(error));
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
    setNotice("درخواست ساخت سؤال در صف قرار گرفت.");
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
  const exportBooklet = () => act(async () => {
    const admitted = await api.exportBooklet(packId, ["pdf", "docx"]);
    setNotice("ساخت خروجی PDF و Word آغاز شد.");
    exportJob.watch(admitted.job);
  }, false);

  return (
    <div className="space-y-4" dir="rtl" key={generation}>
      <header className="space-y-1">
        <Link to="/app/library" className="text-xs text-brand">بازگشت به کتابخانه</Link>
        <h1 className="text-lg font-medium text-text">{data.pack.title}</h1>
        <p className="text-xs text-muted">تغییرات به‌طور خودکار ذخیره می‌شوند.</p>
      </header>
      {notice && <InlineNote>{notice}</InlineNote>}
      {actionError && <p className="text-xs leading-6 text-bad" role="alert">{actionError}</p>}

      <section className="space-y-3" aria-label="بخش‌های جزوه">
        <h2 className="text-base font-medium text-text">بخش‌های جزوه</h2>
        {data.sections.map((section) => (
          <SectionEditor key={`${section.section_id}-${section.version}`} packId={packId} section={section} onConflict={reload} />
        ))}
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
    </div>
  );
}
