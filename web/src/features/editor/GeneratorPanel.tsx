import { useState } from "react";
import { formatCredits, toFa } from "../../lib/format";
import type {
  Difficulty, EditorLimits, EditorSection, GenerateQuestionsRequest, QuestionType,
} from "../../services/api";
import { Button } from "../../ui/primitives";
import { TYPE_LABELS } from "./labels";

const DIFFICULTIES: { value: Difficulty; label: string }[] = [
  { value: "easy", label: "آسان" },
  { value: "medium", label: "متوسط" },
  { value: "hard", label: "دشوار" },
];
const FIELD = "min-h-[40px] w-20 rounded-field border border-line bg-surface2 px-2 text-sm text-text focus:border-brand/50 focus:outline-none";

/** Choose types, counts, difficulty, explanations and source sections. */
export function GeneratorPanel({
  sections,
  limits,
  busy,
  onGenerate,
}: {
  sections: EditorSection[];
  limits: EditorLimits;
  busy: boolean;
  onGenerate: (request: GenerateQuestionsRequest) => void;
}) {
  const [counts, setCounts] = useState<Record<QuestionType, number>>({
    mcq: 5, true_false: 0, short_answer: 0, essay: 0, fill_blank: 0,
  });
  const [difficulty, setDifficulty] = useState<Difficulty>("medium");
  const [explanations, setExplanations] = useState(true);
  const [selected, setSelected] = useState<number[]>([]);

  const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
  const overLimit = total > limits.max_total;
  const priceCredits = total * limits.price_per_question_credits;
  const toggle = (id: number) =>
    setSelected((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]));

  return (
    <section className="space-y-3 rounded-card border border-line bg-surface p-4" dir="rtl" aria-label="ساخت سؤال">
      <h2 className="text-base font-medium text-text">ساخت سؤال از جزوه</h2>
      <div className="grid gap-2 sm:grid-cols-2">
        {limits.question_types.map((qtype) => (
          <label key={qtype} className="flex items-center justify-between gap-2 text-sm text-text">
            <span>{TYPE_LABELS[qtype]}</span>
            <input type="number" min={0} max={limits.max_per_type} className={FIELD} aria-label={`تعداد ${TYPE_LABELS[qtype]}`}
              value={counts[qtype]}
              onChange={(event) => {
                const value = Math.max(0, Math.min(limits.max_per_type, Number(event.target.value) || 0));
                setCounts((current) => ({ ...current, [qtype]: value }));
              }} />
          </label>
        ))}
      </div>
      <fieldset className="flex flex-wrap items-center gap-3 text-sm text-text">
        <legend className="text-xs text-muted">سطح دشواری</legend>
        {DIFFICULTIES.map((item) => (
          <label key={item.value} className="flex items-center gap-1">
            <input type="radio" name="difficulty" checked={difficulty === item.value}
              onChange={() => setDifficulty(item.value)} />
            {item.label}
          </label>
        ))}
      </fieldset>
      <label className="flex items-center gap-2 text-sm text-text">
        <input type="checkbox" checked={explanations} onChange={(event) => setExplanations(event.target.checked)} />
        همراه با توضیح پاسخ
      </label>
      <details className="text-sm text-text">
        <summary className="cursor-pointer text-xs text-muted">
          بخش‌های منبع ({selected.length ? `${toFa(selected.length)} بخش` : "همهٔ بخش‌ها"})
        </summary>
        <div className="mt-2 space-y-1">
          {sections.map((section) => (
            <label key={section.section_id} className="flex items-center gap-2">
              <input type="checkbox" checked={selected.includes(section.section_id)}
                onChange={() => toggle(section.section_id)} />
              {section.heading}
            </label>
          ))}
        </div>
      </details>
      <p className="text-xs text-muted">
        {overLimit
          ? `حداکثر ${toFa(limits.max_total)} سؤال در هر درخواست.`
          : `${toFa(total)} سؤال · هزینهٔ حداکثر ${formatCredits(priceCredits)} (هر سؤال ${formatCredits(limits.price_per_question_credits)})؛ فقط سؤال‌های پذیرفته‌شده محاسبه می‌شوند.`}
      </p>
      <Button variant="primary" block disabled={busy || total === 0 || overLimit}
        onClick={() => onGenerate({ counts, difficulty, explanations, section_ids: selected })}>
        {busy ? "در حال ساخت سؤال…" : "ساخت سؤال"}
      </Button>
    </section>
  );
}
