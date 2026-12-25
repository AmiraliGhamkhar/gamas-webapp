import { useState } from "react";
import { api, type EditorQuestion, type QuestionFields, type QuestionType } from "../../services/api";
import { Button } from "../../ui/primitives";
import { useAutosave } from "./hooks";
import { SAVE_LABELS, TYPE_LABELS } from "./labels";

const DIFFICULTY_LABELS = { easy: "آسان", medium: "متوسط", hard: "دشوار" } as const;

const FIELD = "w-full rounded-field border border-line bg-surface2 p-2 text-sm leading-7 text-text focus:border-brand/50 focus:outline-none";

function fieldsOf(question: EditorQuestion): QuestionFields {
  return {
    qtype: question.qtype, difficulty: question.difficulty, stem: question.stem,
    options: [...question.options], correct_index: question.correct_index,
    answer: question.answer, explanation: question.explanation,
  };
}

/** Edit one question in place; changes autosave with the question's version. */
export function QuestionEditor({
  packId,
  question,
  index,
  total,
  busy,
  onMove,
  onDelete,
  onRegenerate,
  onConflict,
}: {
  packId: number;
  question: EditorQuestion;
  index: number;
  total: number;
  busy: boolean;
  onMove: (delta: -1 | 1) => void;
  onDelete: () => void;
  onRegenerate: () => void;
  onConflict: () => void;
}) {
  const [fields, setFields] = useState<QuestionFields>(() => fieldsOf(question));
  const autosave = useAutosave(async (version, options) => {
    const saved = await api.saveQuestion(packId, question.question_id, { ...fields, version }, options);
    return saved.question.version;
  }, question.version);

  const update = (patch: Partial<QuestionFields>) => {
    setFields((current) => ({ ...current, ...patch }));
    autosave.schedule();
  };
  const hasOptions = fields.qtype === "mcq" || fields.qtype === "true_false";
  const prefix = `q-${question.question_id}`;

  return (
    <article className="space-y-2 rounded-card border border-line bg-surface p-4" dir="rtl" aria-label={`سؤال ${index + 1}`}>
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <span className="font-medium text-text">{index + 1}. {TYPE_LABELS[fields.qtype]}</span>
        <span>{DIFFICULTY_LABELS[fields.difficulty]}</span>
        <span>{question.origin === "generated" ? "تولید خودکار" : "دستی"}</span>
        <span role="status">{SAVE_LABELS[autosave.state]}</span>
        {autosave.state === "conflict" && (
          <Button variant="ghost" onClick={() => { autosave.discard(); onConflict(); }}>بارگذاری نسخهٔ تازه</Button>
        )}
      </div>
      <label className="sr-only" htmlFor={`${prefix}-stem`}>صورت سؤال</label>
      <textarea id={`${prefix}-stem`} dir="auto" rows={2} maxLength={500} className={FIELD}
        value={fields.stem} onChange={(event) => update({ stem: event.target.value })} />
      {hasOptions ? (
        <fieldset className="space-y-1">
          <legend className="text-xs text-muted">گزینه‌ها (گزینهٔ درست را انتخاب کنید)</legend>
          {fields.options.map((option, optionIndex) => (
            <div key={optionIndex} className="flex items-center gap-2">
              <input type="radio" name={`${prefix}-correct`} aria-label={`گزینهٔ درست ${optionIndex + 1}`}
                checked={fields.correct_index === optionIndex}
                onChange={() => update({ correct_index: optionIndex })} />
              {fields.qtype === "mcq" ? (
                <input dir="auto" maxLength={200} aria-label={`گزینهٔ ${optionIndex + 1}`} className={FIELD}
                  value={option}
                  onChange={(event) => update({
                    options: fields.options.map((item, i) => (i === optionIndex ? event.target.value : item)),
                  })} />
              ) : (
                <span className="text-sm text-text">{option}</span>
              )}
            </div>
          ))}
        </fieldset>
      ) : (
        <>
          <label className="text-xs text-muted" htmlFor={`${prefix}-answer`}>پاسخ</label>
          <textarea id={`${prefix}-answer`} dir="auto" rows={fields.qtype === "essay" ? 4 : 2} className={FIELD}
            value={fields.answer} onChange={(event) => update({ answer: event.target.value })} />
        </>
      )}
      <label className="text-xs text-muted" htmlFor={`${prefix}-explanation`}>توضیح</label>
      <textarea id={`${prefix}-explanation`} dir="auto" rows={2} maxLength={800} className={FIELD}
        value={fields.explanation} onChange={(event) => update({ explanation: event.target.value })} />
      <div className="flex flex-wrap gap-2">
        <Button variant="ghost" disabled={index === 0} onClick={() => onMove(-1)}>بالا</Button>
        <Button variant="ghost" disabled={index === total - 1} onClick={() => onMove(1)}>پایین</Button>
        <Button variant="ghost" disabled={busy} onClick={onRegenerate}>بازتولید</Button>
        <Button variant="danger" onClick={onDelete}>حذف</Button>
      </div>
    </article>
  );
}

const BLANK_OPTIONS = ["گزینهٔ ۱", "گزینهٔ ۲", "گزینهٔ ۳", "گزینهٔ ۴"];

/** Minimal "add question" form; details are then edited in the question card. */
export function AddQuestion({ onAdd }: { onAdd: (fields: QuestionFields) => Promise<void> }) {
  const [qtype, setQtype] = useState<QuestionType>("mcq");
  const [stem, setStem] = useState("");
  const [saving, setSaving] = useState(false);
  const submit = async () => {
    setSaving(true);
    try {
      await onAdd({
        qtype, difficulty: "medium", stem: stem.trim(),
        options: qtype === "mcq" ? BLANK_OPTIONS : [],
        correct_index: qtype === "mcq" || qtype === "true_false" ? 0 : null,
        answer: "", explanation: "",
      });
      setStem("");
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="space-y-2 rounded-card border border-line bg-surface p-4" dir="rtl">
      <label className="text-xs text-muted" htmlFor="add-question-type">نوع سؤال</label>
      <select id="add-question-type" value={qtype} className={FIELD}
        onChange={(event) => setQtype(event.target.value as QuestionType)}>
        {Object.entries(TYPE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
      </select>
      <label className="text-xs text-muted" htmlFor="add-question-stem">صورت سؤال</label>
      <textarea id="add-question-stem" dir="auto" rows={2} maxLength={500} className={FIELD}
        value={stem} onChange={(event) => setStem(event.target.value)} />
      <Button disabled={saving || !stem.trim()} onClick={() => void submit()}>افزودن سؤال</Button>
    </div>
  );
}
