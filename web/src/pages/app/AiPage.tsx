import { useState } from "react";
import { BookletPanel } from "../../features/tinyasr/BookletPanel";
import { wordCount } from "../../features/tinyasr/TranscriptEditor";
import { toFa } from "../../lib/format";
import { Card, ScreenHeader } from "../../ui/primitives";

const FIELD =
  "w-full rounded-field border border-line bg-surface2 px-3 py-2 text-base text-text placeholder:text-faint focus:border-brand/50 focus:outline-none";

/**
 * AI workspace: paste study text and queue a cloud booklet.
 * Only the typed text is sent. Submission, queue state, cancel/retry and
 * credit reservation are owned by the shared BookletPanel and the server.
 */
export function AiPage() {
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const trimmed = text.trim();

  return (
    <div className="workspace-page space-y-6">
      <ScreenHeader
        title="AI"
        subtitle="متن درس را وارد کنید تا کتابچهٔ منبع‌دار در صف ساخته شود."
      />

      <Card className="space-y-3">
        <label className="block text-sm font-medium text-text" htmlFor="ai-title">
          عنوان کتابچه
        </label>
        <input
          id="ai-title"
          type="text"
          value={title}
          maxLength={200}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="مثلاً: فصل ۳ زیست‌شناسی"
          className={FIELD}
        />

        <label className="block text-sm font-medium text-text" htmlFor="ai-text">
          متن درس
        </label>
        <textarea
          id="ai-text"
          dir="auto"
          rows={10}
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="متن یا یادداشت خود را اینجا وارد کنید…"
          className={FIELD}
        />
        <p className="text-sm text-faint">
          واژه‌ها: <span className="nums">{toFa(wordCount(trimmed))}</span>
        </p>
      </Card>

      <BookletPanel
        transcript={text}
        title={title.trim() || "کتابچهٔ AI"}
        wordCount={wordCount(trimmed)}
        disabled={!trimmed}
      />
    </div>
  );
}
