import { toFa } from "../../lib/format";
import type { BookletVariant, StudioBooklet, StudioCallout, StudioTable } from "../../services/api";
import { Icon } from "../../ui/Icon";

function calloutStyle(kind: string): { box: string; badge: string; label: string } {
  if (kind.includes("استاد") || kind.includes("تأکید") || kind.includes("تاکید")) {
    return {
      box: "border-amber-400/60 bg-amber-50/70 dark:bg-amber-950/25",
      badge: "bg-amber-700 text-white",
      label: "تأکید ویژهٔ استاد",
    };
  }
  if (kind.includes("هشدار") || kind.includes("خطر")) {
    return {
      box: "border-rose-400/60 bg-rose-50/70 dark:bg-rose-950/25",
      badge: "bg-rose-700 text-white",
      label: "هشدار مهم",
    };
  }
  if (kind.includes("یادآوری")) {
    return {
      box: "border-emerald-400/60 bg-emerald-50/70 dark:bg-emerald-950/25",
      badge: "bg-emerald-700 text-white",
      label: "یادآوری",
    };
  }
  return {
    box: "border-cyan-500/50 bg-cyan-50/60 dark:bg-cyan-950/25",
    badge: "bg-cyan-800 text-white",
    label: "نکتهٔ علمی",
  };
}

function renderBold(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*)/g);
  return parts.map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? (
      <strong key={i} className="font-semibold text-text">
        {part.slice(2, -2)}
      </strong>
    ) : (
      <span key={i}>{part}</span>
    ),
  );
}

function TableCard({ table }: { table: StudioTable }) {
  if (!table.headers?.length) return null;
  return (
    <div className="overflow-hidden rounded-card border border-line bg-surface">
      {table.caption && (
        <div className="border-b border-line bg-surface2/70 px-3.5 py-2 text-xs font-semibold text-text">
          {table.caption}
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-right text-sm">
          <thead>
            <tr className="bg-brand text-white">
              {table.headers.map((header, idx) => (
                <th key={idx} className="px-3 py-2 text-xs font-semibold">
                  {header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map((row, rIdx) => (
              <tr
                key={rIdx}
                className={rIdx % 2 === 1 ? "bg-surface2/50" : "bg-surface"}
              >
                {row.map((cell, cIdx) => (
                  <td key={cIdx} className="border-t border-line px-3 py-2 text-xs leading-6 text-text">
                    {renderBold(cell)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CalloutCard({ callout }: { callout: StudioCallout }) {
  const style = calloutStyle(callout.kind);
  return (
    <div className={`rounded-card border border-r-4 p-3.5 ${style.box}`}>
      <span className={`inline-block rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${style.badge}`}>
        {style.label}
      </span>
      <p className="mt-2 text-sm leading-7 text-text">{renderBold(callout.text)}</p>
    </div>
  );
}

export function BookletReader({
  booklet,
  variant,
}: {
  booklet: StudioBooklet;
  variant: BookletVariant;
}) {
  const defCount = booklet.sections.reduce((acc, s) => acc + (s.definitions?.length ?? 0), 0);
  const formulaCount = booklet.sections.reduce((acc, s) => acc + (s.formulas?.length ?? 0), 0);
  const tableCount = booklet.sections.reduce(
    (acc, s) => acc + (s.table ? 1 : 0) + (s.tables?.length ?? 0),
    0,
  );

  return (
    <article className="space-y-5" dir="rtl">
      {/* Editorial Hero Header */}
      <div className="overflow-hidden rounded-2xl border border-line bg-brand p-5 text-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="rounded-full bg-white/15 px-3 py-1 text-[11px] font-medium text-cyan-100">
            {variant === "summary"
              ? "حالت خلاصهٔ علمی · تمام مطالب علمی حفظ شده"
              : "حالت کامل جزوه · شرح جامع درسنامه"}
          </span>
          <span className="font-mono text-xs tracking-widest text-amber-300" dir="ltr">
            GAMAS
          </span>
        </div>
        <h2 className="mt-3 text-xl font-bold leading-snug">{booklet.title}</h2>
        {booklet.subtitle && (
          <p className="mt-1 text-xs leading-6 text-cyan-100/90">{booklet.subtitle}</p>
        )}
        <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
          <div className="rounded-xl bg-white/10 px-3 py-2 text-center">
            <div className="nums text-base font-bold text-amber-300">{toFa(booklet.sections.length)}</div>
            <div className="text-[11px] text-cyan-100">فصل آموزشی</div>
          </div>
          <div className="rounded-xl bg-white/10 px-3 py-2 text-center">
            <div className="nums text-base font-bold text-cyan-200">{toFa(defCount)}</div>
            <div className="text-[11px] text-cyan-100">تعریف علمی</div>
          </div>
          <div className="rounded-xl bg-white/10 px-3 py-2 text-center">
            <div className="nums text-base font-bold text-cyan-200">{toFa(formulaCount)}</div>
            <div className="text-[11px] text-cyan-100">فرمول و رابطه</div>
          </div>
          <div className="rounded-xl bg-white/10 px-3 py-2 text-center">
            <div className="nums text-base font-bold text-cyan-200">{toFa(tableCount)}</div>
            <div className="text-[11px] text-cyan-100">جدول مقایسه‌ای</div>
          </div>
        </div>
      </div>

      {/* Learning Objectives & Summary */}
      {(booklet.learning_objectives?.length || booklet.summary) && (
        <div className="grid gap-3 md:grid-cols-2">
          {booklet.learning_objectives && booklet.learning_objectives.length > 0 && (
            <section className="rounded-card border border-line bg-surface p-4">
              <h3 className="flex items-center gap-2 text-sm font-bold text-text">
                <Icon name="spark" size={16} className="text-brand" />
                اهداف یادگیری جلسه
              </h3>
              <ul className="mt-2.5 space-y-1.5 text-sm leading-7 text-text">
                {booklet.learning_objectives.map((obj, idx) => (
                  <li key={idx} className="flex gap-2">
                    <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-brand" />
                    <span>{renderBold(obj)}</span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {booklet.summary && (
            <section className="rounded-card border border-line bg-surface p-4">
              <h3 className="flex items-center gap-2 text-sm font-bold text-text">
                <Icon name="doc" size={16} className="text-brand" />
                خلاصهٔ اجرایی جلسه
              </h3>
              <p className="mt-2.5 text-sm leading-7 text-muted">{renderBold(booklet.summary)}</p>
            </section>
          )}
        </div>
      )}

      {/* Chapters / Sections */}
      {booklet.sections.map((section, idx) => {
        const allTables = [...(section.table ? [section.table] : []), ...(section.tables ?? [])];
        return (
          <section
            key={idx}
            className="overflow-hidden rounded-2xl border border-line bg-surface shadow-sm"
          >
            <div className="flex items-center gap-3 border-b-2 border-amber-400/70 bg-brand px-4 py-3 text-white">
              <span className="nums flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-400 text-sm font-bold text-brand">
                {toFa(idx + 1)}
              </span>
              <div className="min-w-0">
                <div className="text-[11px] text-cyan-200">فصل {toFa(idx + 1)}</div>
                <h3 className="text-base font-bold leading-snug">{section.heading}</h3>
              </div>
            </div>

            <div className="space-y-4 p-4 sm:p-5">
              {/* Paragraphs (full mode) */}
              {section.paragraphs && section.paragraphs.length > 0 && (
                <div className="space-y-2.5">
                  {section.paragraphs.map((para, pIdx) => (
                    <p key={pIdx} className="text-sm leading-8 text-text">
                      {renderBold(para)}
                    </p>
                  ))}
                </div>
              )}

              {/* Definitions */}
              {section.definitions && section.definitions.length > 0 && (
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {section.definitions.map((defn, dIdx) => (
                    <div
                      key={dIdx}
                      className="rounded-card border border-cyan-500/30 bg-surface2/60 p-3.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-sm font-bold text-text">{defn.term}</span>
                        {defn.term_en && (
                          <span
                            dir="ltr"
                            className="rounded bg-cyan-900/10 px-2 py-0.5 text-[11px] font-semibold text-brand"
                          >
                            {defn.term_en}
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 text-xs leading-6 text-muted">{renderBold(defn.definition)}</p>
                    </div>
                  ))}
                </div>
              )}

              {/* Bullets (High-yield scientific bullets in both full & summary) */}
              {section.bullets && section.bullets.length > 0 && (
                <ul className="space-y-2 rounded-card bg-surface2/40 p-3.5 text-sm leading-7 text-text">
                  {section.bullets.map((bullet, bIdx) => (
                    <li key={bIdx} className="flex gap-2.5">
                      <span className="mt-2 h-2 w-2 shrink-0 rounded-full bg-brand" />
                      <span>{renderBold(bullet)}</span>
                    </li>
                  ))}
                </ul>
              )}

              {/* Steps */}
              {section.steps && section.steps.length > 0 && (
                <div className="space-y-2">
                  <h4 className="text-xs font-bold text-muted">مراحل و روند انجام</h4>
                  <ol className="space-y-2">
                    {section.steps.map((step, sIdx) => (
                      <li key={sIdx} className="flex items-start gap-2.5 text-sm leading-7 text-text">
                        <span className="nums mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-brand text-xs font-bold text-white">
                          {toFa(sIdx + 1)}
                        </span>
                        <span>{renderBold(step)}</span>
                      </li>
                    ))}
                  </ol>
                </div>
              )}

              {/* Formulas */}
              {section.formulas && section.formulas.length > 0 && (
                <div className="space-y-2">
                  {section.formulas.map((formula, fIdx) => {
                    const isLtr = /^[A-Za-z0-9(\s]/.test(formula.trim());
                    return (
                      <div
                        key={fIdx}
                        className="rounded-card border border-cyan-600/35 bg-surface2 px-4 py-3 text-center"
                      >
                        <div className="mb-1 text-[11px] font-semibold text-brand">فرمول / رابطهٔ علمی</div>
                        <div
                          dir={isLtr ? "ltr" : "rtl"}
                          className="font-mono text-sm font-bold text-text"
                        >
                          {formula}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}

              {/* Examples */}
              {section.examples && section.examples.length > 0 && (
                <div className="space-y-2">
                  {section.examples.map((ex, eIdx) => (
                    <div
                      key={eIdx}
                      className="rounded-card border border-line bg-surface2/40 p-3.5 text-sm leading-7 text-text"
                    >
                      <span className="me-2 inline-block rounded bg-brand px-2 py-0.5 text-[11px] font-bold text-white">
                        مثال {toFa(eIdx + 1)}
                      </span>
                      {renderBold(ex)}
                    </div>
                  ))}
                </div>
              )}

              {/* Callouts */}
              {section.callouts && section.callouts.length > 0 && (
                <div className="space-y-2.5">
                  {section.callouts.map((callout, cIdx) => (
                    <CalloutCard key={cIdx} callout={callout} />
                  ))}
                </div>
              )}

              {/* Tables */}
              {allTables.map((tbl, tIdx) => (
                <TableCard key={tIdx} table={tbl} />
              ))}

              {/* Section Key Points */}
              {section.key_points && section.key_points.length > 0 && (
                <div className="rounded-card border border-teal-500/30 bg-teal-50/40 p-3.5 dark:bg-teal-950/20">
                  <div className="text-xs font-bold text-brand">نکات کلیدی این فصل</div>
                  <ul className="mt-1.5 space-y-1 text-sm leading-7 text-text">
                    {section.key_points.map((kp, kIdx) => (
                      <li key={kIdx}>• {renderBold(kp)}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </section>
        );
      })}

      {/* Glossary */}
      {booklet.glossary && booklet.glossary.length > 0 && (
        <section className="rounded-2xl border border-line bg-surface p-4 sm:p-5">
          <h3 className="text-base font-bold text-text">واژه‌نامهٔ اصطلاح‌ها</h3>
          <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
            {booklet.glossary.map((entry, idx) => (
              <div key={idx} className="rounded-card border border-line bg-surface2/50 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-bold text-text">{entry.term}</span>
                  {entry.term_en && (
                    <span dir="ltr" className="text-xs font-medium text-brand">
                      {entry.term_en}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs leading-6 text-muted">{entry.definition}</p>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Final Exam Review */}
      {booklet.final_review && booklet.final_review.length > 0 && (
        <section className="rounded-2xl border-2 border-amber-400/50 bg-amber-50/50 p-4 dark:bg-amber-950/20 sm:p-5">
          <h3 className="flex items-center gap-2 text-base font-bold text-text">
            <Icon name="spark" size={18} className="text-amber-600" />
            مرور نهایی شب امتحان
          </h3>
          <ul className="mt-2.5 space-y-1.5 text-sm leading-7 text-text">
            {booklet.final_review.map((item, idx) => (
              <li key={idx}>• {renderBold(item)}</li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}
