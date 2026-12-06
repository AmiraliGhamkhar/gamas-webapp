/**
 * The editable transcript: live preview, word count, copy, plain-text export
 * and local drafts. The text is the only thing that can ever leave the device,
 * and only when the user explicitly sends it.
 */

import { useMemo, useState } from "react";
import { toFa } from "../../lib/format";
import { Button, Card, Group, Row, SectionTitle } from "../../ui/primitives";
import type { TranscriptDraft } from "../../tinyasr/drafts";
import { formatDate } from "../../lib/format";

export function wordCount(text: string): number {
  const trimmed = text.trim();
  if (!trimmed) return 0;
  return trimmed.split(/\s+/).length;
}

export function TranscriptEditor({
  value,
  onChange,
  lang,
  live,
  onCopy,
  onDownload,
}: {
  value: string;
  onChange: (next: string) => void;
  lang: string | null;
  live: boolean;
  onCopy: () => void;
  onDownload: () => void;
}) {
  const words = useMemo(() => wordCount(value), [value]);
  const [copied, setCopied] = useState(false);
  return (
    <Card className="space-y-3">
      <SectionTitle
        title={live ? "پیش‌نمایش زنده" : "ویرایشگر رونوشت"}
        hint={`${toFa(words)} واژه${lang ? ` · زبان: ${lang}` : ""}`}
      />
      <textarea
        value={value}
        onChange={(event) => onChange(event.target.value)}
        rows={8}
        dir="rtl"
        placeholder="رونوشت اینجا ظاهر می‌شود…"
        className="w-full resize-y rounded-field border border-line bg-bg p-3 text-sm leading-7 text-text outline-none placeholder:text-faint focus:border-brand"
      />
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant="secondary"
          icon="copy"
          onClick={() => {
            void onCopy();
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1600);
          }}
        >
          {copied ? "کپی شد" : "کپی رونوشت"}
        </Button>
        <Button variant="secondary" icon="doc" onClick={onDownload}>
          دریافت متن
        </Button>
      </div>
    </Card>
  );
}

export function DraftsList({
  drafts,
  onOpen,
  onDelete,
}: {
  drafts: TranscriptDraft[];
  onOpen: (draft: TranscriptDraft) => void;
  onDelete: (id: string) => void;
}) {
  return (
    <Group title={`رونوشت‌های محلی (${toFa(drafts.length)})`}>
      {drafts.length === 0 && (
        <div className="px-4 py-4 text-xs text-faint">
          هنوز رونوشتی ذخیره نشده است. رونوشت‌ها فقط در همین مرورگر می‌مانند.
        </div>
      )}
      {drafts.map((draft) => (
        <div key={draft.id} className="px-4 py-3">
          <Row
            icon="text"
            title={draft.title}
            meta={`${formatDate(new Date(draft.updatedAt).toISOString())} · ${toFa(
              wordCount(draft.text),
            )} واژه`}
            trailing={
              <div className="flex items-center gap-1">
                <Button variant="ghost" onClick={() => onOpen(draft)}>
                  بازکردن
                </Button>
                <Button variant="danger" icon="trash" aria-label="حذف رونوشت" onClick={() => onDelete(draft.id)} />
              </div>
            }
          />
        </div>
      ))}
    </Group>
  );
}
