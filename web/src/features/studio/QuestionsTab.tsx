import { useState } from "react";
import { toFa } from "../../lib/format";
import type {
  EditorLimits,
  EditorQuestion,
  EditorSection,
  GenerateQuestionsRequest,
  QuestionFields,
} from "../../services/api";
import { GeneratorPanel } from "../editor/GeneratorPanel";
import { AddQuestion, QuestionEditor } from "../editor/QuestionEditor";
import { Button, Segmented } from "../../ui/primitives";

const LETTERS = ["الف", "ب", "ج", "د"];

export function QuestionsTab({
  packId,
  sections,
  questions,
  limits,
  busy,
  onGenerate,
  onRegenerate,
  onMove,
  onDelete,
  onAdd,
  onReload,
}: {
  packId: number;
  sections: EditorSection[];
  questions: EditorQuestion[];
  limits: EditorLimits;
  busy: boolean;
  onGenerate: (request: GenerateQuestionsRequest) => void;
  onRegenerate: (questionId: number) => void;
  onMove: (index: number, delta: -1 | 1) => void;
  onDelete: (questionId: number) => void;
  onAdd: (fields: QuestionFields) => Promise<void>;
  onReload: () => void;
}) {
  const [mode, setMode] = useState<"practice" | "edit">("practice");
  const [revealed, setRevealed] = useState<Record<number, boolean>>({});
  const [selectedOption, setSelectedOption] = useState<Record<number, number>>({});
  const [selfScore, setSelfScore] = useState<Record<number, "known" | "review">>({});
  const [showCustomGen, setShowCustomGen] = useState(false);

  const quickGenerate = () => {
    onGenerate({
      counts: { mcq: 5, short_answer: 3, true_false: 2 },
      difficulty: "medium",
      explanations: true,
      section_ids: sections.map((s) => s.section_id),
    });
  };

  const knownCount = Object.values(selfScore).filter((v) => v === "known").length;

  return (
    <div className="space-y-4" dir="rtl">
      {questions.length === 0 ? (
        <div className="space-y-4">
          <div className="rounded-2xl border border-line bg-surface p-6 text-center">
            <h3 className="text-base font-bold text-text">سؤال‌های تمرین</h3>
            <p className="mx-auto mt-2 max-w-md text-xs leading-6 text-muted">
              این جلسه هنوز سؤال تمرین ندارد. با یک کلیک از روی محتوای علمی جزوه و حرف‌های خود استاد
              سؤال‌های تستی، تشریحی و مفهومی با پاسخ تشریحی می‌سازیم.
            </p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              <Button variant="primary" icon="spark" disabled={busy || sections.length === 0} onClick={quickGenerate}>
                {busy ? "در حال ساخت سؤال‌ها…" : "سؤال‌هاش رو بساز"}
              </Button>
              <Button variant="ghost" onClick={() => setShowCustomGen((v) => !v)}>
                تنظیم دستی تعداد و سختی
              </Button>
            </div>
          </div>
          {showCustomGen && (
            <GeneratorPanel sections={sections} limits={limits} busy={busy} onGenerate={onGenerate} />
          )}
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Segmented<"practice" | "edit">
              ariaLabel="حالت نمایش سؤال‌ها"
              value={mode}
              onChange={setMode}
              options={[
                { value: "practice", label: `تمرین و آزمون (${toFa(questions.length)})` },
                { value: "edit", label: "ویرایش و ساخت بیشتر" },
              ]}
            />
            {mode === "practice" && (
              <div className="rounded-field border border-line bg-surface px-3 py-1.5 text-xs text-muted">
                تسلط شما: <strong className="nums text-brand">{toFa(knownCount)}</strong> از{" "}
                <span className="nums">{toFa(questions.length)}</span>
              </div>
            )}
          </div>

          {mode === "practice" ? (
            <div className="space-y-3">
              {questions.map((q, idx) => {
                const isRevealed = !!revealed[q.question_id];
                const chosen = selectedOption[q.question_id];
                const mark = selfScore[q.question_id];
                return (
                  <div key={q.question_id} className="rounded-2xl border border-line bg-surface p-4 sm:p-5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="nums rounded-full bg-brand px-2.5 py-0.5 text-xs font-bold text-white">
                        پرسش {toFa(idx + 1)}
                      </span>
                      <span className="rounded-full bg-surface2 px-2.5 py-0.5 text-[11px] text-muted">
                        {q.difficulty === "easy" ? "آسان" : q.difficulty === "hard" ? "دشوار" : "متوسط"}
                      </span>
                    </div>

                    <p className="mt-3 text-sm font-semibold leading-7 text-text">{q.stem}</p>

                    {q.options.length > 0 && (
                      <div className="mt-3 space-y-2">
                        {q.options.map((opt, optIdx) => {
                          const isChosen = chosen === optIdx;
                          const isCorrect = q.correct_index === optIdx;
                          let cls = "border-line bg-surface2/50 text-text hover:border-brand/50";
                          if (isRevealed && isCorrect) {
                            cls = "border-emerald-500 bg-emerald-50 text-emerald-950 dark:bg-emerald-950/30 dark:text-emerald-100";
                          } else if (isRevealed && isChosen && !isCorrect) {
                            cls = "border-rose-500 bg-rose-50 text-rose-950 dark:bg-rose-950/30 dark:text-rose-100";
                          } else if (isChosen) {
                            cls = "border-brand bg-brand/10 text-text";
                          }
                          return (
                            <button
                              key={optIdx}
                              type="button"
                              onClick={() => {
                                setSelectedOption((prev) => ({ ...prev, [q.question_id]: optIdx }));
                                setRevealed((prev) => ({ ...prev, [q.question_id]: true }));
                              }}
                              className={`flex w-full items-center gap-2.5 rounded-xl border px-3.5 py-2.5 text-right text-sm transition ${cls}`}
                            >
                              <span className="font-bold text-brand">{LETTERS[optIdx] ?? toFa(optIdx + 1)})</span>
                              <span>{opt}</span>
                            </button>
                          );
                        })}
                      </div>
                    )}

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                      <Button
                        variant="ghost"
                        onClick={() =>
                          setRevealed((prev) => ({ ...prev, [q.question_id]: !prev[q.question_id] }))
                        }
                      >
                        {isRevealed ? "پنهان کردن پاسخ" : "نمایش پاسخ و توضیح"}
                      </Button>

                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => setSelfScore((prev) => ({ ...prev, [q.question_id]: "known" }))}
                          className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                            mark === "known"
                              ? "bg-emerald-600 text-white"
                              : "border border-line bg-surface2 text-muted"
                          }`}
                        >
                          بلد بودم ✓
                        </button>
                        <button
                          type="button"
                          onClick={() => setSelfScore((prev) => ({ ...prev, [q.question_id]: "review" }))}
                          className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                            mark === "review"
                              ? "bg-amber-600 text-white"
                              : "border border-line bg-surface2 text-muted"
                          }`}
                        >
                          نیاز به مرور
                        </button>
                      </div>
                    </div>

                    {isRevealed && (
                      <div className="mt-3 rounded-xl border border-teal-500/30 bg-teal-50/40 p-3 text-xs leading-6 text-text dark:bg-teal-950/20">
                        {q.answer && (
                          <p>
                            <strong className="text-brand">پاسخ:</strong> {q.answer}
                          </p>
                        )}
                        {q.explanation && (
                          <p className="mt-1 text-muted">
                            <strong className="text-text">توضیح:</strong> {q.explanation}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="space-y-4">
              <GeneratorPanel sections={sections} limits={limits} busy={busy} onGenerate={onGenerate} />
              {questions.map((question, index) => (
                <QuestionEditor
                  key={`${question.question_id}-${question.version}`}
                  packId={packId}
                  question={question}
                  index={index}
                  total={questions.length}
                  busy={busy}
                  onMove={(delta) => onMove(index, delta)}
                  onDelete={() => onDelete(question.question_id)}
                  onRegenerate={() => onRegenerate(question.question_id)}
                  onConflict={onReload}
                />
              ))}
              <AddQuestion onAdd={onAdd} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
