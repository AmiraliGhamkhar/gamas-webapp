import { useState } from "react";
import { Markdown } from "../../lib/markdown";
import { api, type EditorSection } from "../../services/api";
import { Button } from "../../ui/primitives";
import { useAutosave } from "./hooks";
import { SAVE_LABELS } from "./labels";

const MAX_BODY = 40_000;

/** One booklet section: heading + safe Markdown body, RTL, with preview and autosave. */
export function SectionEditor({
  packId,
  section,
  onConflict,
}: {
  packId: number;
  section: EditorSection;
  onConflict: () => void;
}) {
  const [heading, setHeading] = useState(section.heading);
  const [body, setBody] = useState(section.body_md);
  const [preview, setPreview] = useState(false);
  const autosave = useAutosave(async (version) => {
    const saved = await api.saveSection(packId, {
      section_id: section.section_id, heading, body_md: body, version,
    });
    return saved.section.version;
  }, section.version);

  const tooLong = body.length > MAX_BODY;
  const inputId = `section-${section.section_id}`;
  return (
    <article className="space-y-2 rounded-card border border-line bg-surface p-4" dir="rtl">
      <label className="sr-only" htmlFor={`${inputId}-heading`}>عنوان بخش</label>
      <input
        id={`${inputId}-heading`}
        dir="auto"
        value={heading}
        maxLength={200}
        onChange={(event) => { setHeading(event.target.value); autosave.schedule(); }}
        className="min-h-[44px] w-full rounded-field border border-line bg-surface2 px-3 text-base font-medium text-text focus:border-brand/50 focus:outline-none"
      />
      <div className="flex items-center gap-2 text-xs text-muted">
        <Button variant="ghost" onClick={() => setPreview((value) => !value)}>
          {preview ? "ویرایش متن" : "پیش‌نمایش"}
        </Button>
        <span role="status">{SAVE_LABELS[autosave.state]}</span>
        {autosave.state === "conflict" && (
          <Button variant="ghost" onClick={onConflict}>بارگذاری نسخهٔ تازه</Button>
        )}
      </div>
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
            onChange={(event) => { setBody(event.target.value); if (event.target.value.length <= MAX_BODY) autosave.schedule(); }}
            className="w-full rounded-field border border-line bg-surface2 p-3 text-sm leading-7 text-text focus:border-brand/50 focus:outline-none"
          />
          <p className="text-[11px] text-faint">
            پاراگراف‌ها را با یک خط خالی جدا کنید؛ خط‌هایی که با «- » شروع می‌شوند فهرست می‌شوند.
          </p>
        </>
      )}
      {tooLong && <p className="text-xs text-bad">متن این بخش از سقف مجاز طولانی‌تر است و ذخیره نمی‌شود.</p>}
    </article>
  );
}
