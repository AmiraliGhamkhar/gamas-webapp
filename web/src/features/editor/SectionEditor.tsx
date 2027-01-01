import { useEffect, useMemo, useRef, useState } from "react";
import { Markdown } from "../../lib/markdown";
import { api, type EditorSection, type EditorTable } from "../../services/api";
import { Button } from "../../ui/primitives";
import { draftKey, readDraft } from "./drafts";
import { useAutosave } from "./hooks";
import { CONFLICT_NOTICE, RESTORED_NOTICE, SAVE_LABELS } from "./labels";
import { TableEditor } from "./TableEditor";
import { TABLE_LIMITS, tableProblem } from "./tableModel";

const MAX_BODY = 40_000;
const MAX_TABLES = 10;

interface SectionValue {
  heading: string;
  body: string;
  tables: EditorTable[];
}


const same = (a: SectionValue, b: SectionValue) => JSON.stringify(a) === JSON.stringify(b);

/** One booklet section: heading, safe Markdown body and tables, RTL, with preview and autosave. */
export function SectionEditor({
  packId,
  section,
  index,
  total,
  busy,
  onConflict,
  onMove,
  onDelete,
}: {
  packId: number;
  section: EditorSection;
  index?: number;
  total?: number;
  busy?: boolean;
  onConflict: () => void;
  onMove?: (delta: -1 | 1) => void;
  onDelete?: () => void;
}) {
  const key = draftKey(packId, "section", section.section_id);
  const server: SectionValue = { heading: section.heading, body: section.body_md, tables: section.tables ?? [] };
  // A draft left by a closed tab or a refused save is restored over the server copy.
  const [restored] = useState(() => {
    const draft = readDraft<SectionValue>(key);
    return draft && !same(draft.value, server) ? draft : null;
  });
  const initial = restored?.value ?? server;
  const [heading, setHeading] = useState(initial.heading);
  const [body, setBody] = useState(initial.body);
  const [tables, setTables] = useState<EditorTable[]>(initial.tables);
  const [preview, setPreview] = useState(false);
  const autosave = useAutosave(async (version, options) => {
    const saved = await api.saveSection(packId, {
      section_id: section.section_id, heading, body_md: body, version, tables,
    }, options);
    return saved.section.version;
  }, restored?.base ?? section.version, { draftKey: key });

  const tableIssue = useMemo(() => tables.map((table) => tableProblem(table, TABLE_LIMITS)).find(Boolean) ?? null, [tables]);
  const tooLong = body.length > MAX_BODY;

  const change = (next: Partial<SectionValue>) => {
    const value = { heading, body, tables, ...next };
    if (next.heading !== undefined) setHeading(next.heading);
    if (next.body !== undefined) setBody(next.body);
    if (next.tables !== undefined) setTables(next.tables);
    const valid = value.body.length <= MAX_BODY && !value.tables.some((table) => tableProblem(table, TABLE_LIMITS));
    if (valid) autosave.schedule(value);
  };

  // Run once on mount: a restored draft is saved right away. The scheduler is
  // read through a ref because the autosave callbacks are recreated on every
  // render and the mount-only run must not depend on them.
  const scheduleRef = useRef(autosave.schedule);
  useEffect(() => {
    scheduleRef.current = autosave.schedule;
  });
  useEffect(() => {
    if (restored) scheduleRef.current(restored.value);
  }, [restored]);

  const reloadServerCopy = () => {
    autosave.discard();
    onConflict();
  };
  const overwrite = async () => {
    const latest = await api.getBookletEditor(packId);
    const current = latest.sections.find((item) => item.section_id === section.section_id);
    if (current) await autosave.overwrite(current.version);
  };

  const inputId = `section-${section.section_id}`;
  return (
    <article className="space-y-2 rounded-card border border-line bg-surface p-4" dir="rtl" aria-label={`بخش ${(index ?? 0) + 1}`}>
      <label className="sr-only" htmlFor={`${inputId}-heading`}>عنوان بخش</label>
      <input
        id={`${inputId}-heading`}
        dir="auto"
        value={heading}
        maxLength={200}
        onChange={(event) => change({ heading: event.target.value })}
        className="min-h-[44px] w-full rounded-field border border-line bg-surface2 px-3 text-base font-medium text-text focus:border-brand/50 focus:outline-none"
      />
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        <Button variant="ghost" onClick={() => setPreview((value) => !value)}>
          {preview ? "ویرایش متن" : "پیش‌نمایش"}
        </Button>
        {onMove && (
          <>
            <Button variant="ghost" disabled={busy || index === 0} onClick={() => onMove(-1)}>انتقال بخش به بالا</Button>
            <Button variant="ghost" disabled={busy || index === (total ?? 1) - 1} onClick={() => onMove(1)}>انتقال بخش به پایین</Button>
          </>
        )}
        {onDelete && (
          <Button variant="ghost" disabled={busy || (total ?? 1) <= 1} onClick={onDelete}>حذف بخش</Button>
        )}
        <span role="status">{SAVE_LABELS[autosave.state]}</span>
      </div>
      {restored && autosave.state !== "conflict" && <p className="text-xs text-muted">{RESTORED_NOTICE}</p>}
      {autosave.state === "conflict" && (
        <div className="space-y-2 rounded-field border border-bad/40 p-3" role="alert">
          <p className="text-xs leading-6 text-bad">{CONFLICT_NOTICE}</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="ghost" onClick={reloadServerCopy}>بارگذاری نسخهٔ تازه</Button>
            <Button variant="ghost" onClick={() => void overwrite()}>جایگزینی با نسخهٔ من</Button>
          </div>
        </div>
      )}
      {preview ? (
        <Markdown source={body} className="text-sm leading-7 text-text" />
      ) : (
        <>
          <label className="sr-only" htmlFor={`${inputId}-body`}>متن بخش</label>
          <textarea
            id={`${inputId}-body`}
            dir="auto"
            rows={8}
            value={body}
            onChange={(event) => change({ body: event.target.value })}
            className="w-full rounded-field border border-line bg-surface2 p-3 text-sm leading-7 text-text focus:border-brand/50 focus:outline-none"
          />
          <p className="text-[13px] text-faint">
            پاراگراف‌ها را با یک خط خالی جدا کنید؛ خط‌هایی که با «- » شروع می‌شوند فهرست می‌شوند.
          </p>
        </>
      )}
      {tooLong && <p className="text-xs text-bad">متن این بخش از سقف مجاز طولانی‌تر است و ذخیره نمی‌شود.</p>}
      {tables.map((table, tableIndex) => (
        <div key={tableIndex} className="space-y-1">
          <TableEditor
            table={table}
            index={tableIndex}
            onChange={(next) => change({ tables: tables.map((item, i) => (i === tableIndex ? next : item)) })}
          />
          <Button variant="ghost" onClick={() => change({ tables: tables.filter((_, i) => i !== tableIndex) })}>
            {`حذف جدول ${tableIndex + 1}`}
          </Button>
        </div>
      ))}
      {tableIssue && <p className="text-xs text-bad">تا رفع ایراد جدول، تغییرات این بخش ذخیره نمی‌شود.</p>}
      <Button
        variant="ghost"
        disabled={tables.length >= MAX_TABLES}
        onClick={() => change({ tables: [...tables, { caption: "", headers: ["ستون 1", "ستون 2"], rows: [["", ""]] }] })}
      >
        افزودن جدول
      </Button>
    </article>
  );
}
