import { useState } from "react";
import { Link } from "react-router-dom";
import { BookletPanel } from "../../features/tinyasr/BookletPanel";
import { wordCount } from "../../features/tinyasr/TranscriptEditor";
import { formatRelative, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { api, type BookletVariant } from "../../services/api";
import { Icon } from "../../ui/Icon";
import { Card, ScreenHeader, Segmented } from "../../ui/primitives";

const FIELD =
  "w-full rounded-field border border-line bg-surface2 px-3 py-2 text-base text-text placeholder:text-faint focus:border-brand/50 focus:outline-none";

/**
 * Unified Booklet Creation & Quick-Studio Hub:
 * Create a scientifically lossless booklet from text/notes (or jump to audio/file upload),
 * choose Complete or Scientific Summary view, and open any booklet directly in the 5-tab Studio.
 */
export function AiPage() {
  const [text, setText] = useState("");
  const [title, setTitle] = useState("");
  const [defaultMode, setDefaultMode] = useState<BookletVariant>("full");
  const packs = useAsync(() => api.listPacks(8, 0), []);
  const trimmed = text.trim();
  const recentReady = (packs.data?.packs ?? []).filter((p) => p.status === "ready").slice(0, 6);

  return (
    <div className="workspace-page space-y-6" dir="rtl">
      <ScreenHeader
        title="AI"
        subtitle="متن کلاس یا یادداشت را وارد کنید تا جزوهٔ کامل علمی همراه با نسخهٔ خلاصه، نکته‌ها، متن قابل ویرایش، دستیار بپرس و سؤال‌های تمرینی در یک صفحه ساخته شود."
        actions={
          <Link
            to="/app/media"
            className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface px-3 py-2 text-xs font-semibold text-brand hover:bg-surface2"
          >
            <Icon name="audio" size={15} />
            <span>ساخت از صوت / ویدیو</span>
          </Link>
        }
      />

      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label className="block text-sm font-medium text-text" htmlFor="ai-title">
            عنوان جزوه
          </label>
          <Segmented<BookletVariant>
            ariaLabel="حالت نمایش پیش‌فرض جزوه"
            value={defaultMode}
            onChange={setDefaultMode}
            options={[
              { value: "full", label: "حالت کامل" },
              { value: "summary", label: "خلاصهٔ علمی" },
            ]}
          />
        </div>
        <p className="text-xs leading-6 text-muted">
          در هر دو حالت <strong>۱۰۰٪ مطالب علمی</strong> (تعاریف، فرمول‌ها، جداول، تأکیدهای استاد و
          هشدارها) حفظ می‌شوند و پس از ساخت می‌توانید با یک کلیک بین نسخهٔ کامل و خلاصهٔ علمی جابه‌جا شوید.
        </p>

        <input
          id="ai-title"
          type="text"
          value={title}
          maxLength={200}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="مثلاً: فارماکوگنوزی جلسهٔ ۸ — آلکالوئیدها"
          className={FIELD}
        />

        <label className="block text-sm font-medium text-text" htmlFor="ai-text">
          متن کلاس یا یادداشت
        </label>
        <textarea
          id="ai-text"
          dir="auto"
          rows={10}
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="متن جلسه، رونویسی یا یادداشت‌های درسی خود را اینجا وارد کنید…"
          className={FIELD}
        />
        <p className="text-sm text-faint">
          واژه‌ها: <span className="nums">{toFa(wordCount(trimmed))}</span>
        </p>
      </Card>

      <BookletPanel
        transcript={text}
        title={title.trim() || "جزوهٔ علمی گاماس"}
        wordCount={wordCount(trimmed)}
        disabled={!trimmed}
      />

      {recentReady.length > 0 && (
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-text">جزوه‌های آماده برای مطالعهٔ یک‌صفحه‌ای</h2>
            <Link to="/app/library" className="text-xs font-medium text-brand">
              همهٔ جزوه‌ها
            </Link>
          </div>
          <div className="grid gap-2 sm:grid-cols-2">
            {recentReady.map((pack) => (
              <Link
                key={pack.pack_id}
                to={`/app/booklets/${pack.pack_id}${defaultMode === "summary" ? "?mode=summary" : ""}`}
                className="flex items-center justify-between gap-2 rounded-xl border border-line bg-surface2/50 px-3.5 py-2.5 transition hover:border-brand/50 hover:bg-surface2"
              >
                <div className="min-w-0">
                  <div className="truncate text-sm font-semibold text-text">{pack.title}</div>
                  <div className="text-[11px] text-faint">{formatRelative(pack.created_at)}</div>
                </div>
                <Icon name="forward" size={16} className="shrink-0 text-brand" />
              </Link>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
