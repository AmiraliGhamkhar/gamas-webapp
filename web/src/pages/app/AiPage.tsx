import { useCallback, useEffect, useState } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { MediaPage } from "../../features/media/MediaPage";
import { ReviewTab } from "../../features/review/ReviewTab";
import { BookletPanel } from "../../features/tinyasr/BookletPanel";
import { TinyAsrTranscribePage } from "../../features/tinyasr/TinyAsrTranscribePage";
import { wordCount } from "../../features/tinyasr/TranscriptEditor";
import { formatRelative, toFa } from "../../lib/format";
import { useAsync } from "../../lib/useAsync";
import { api, type BookletVariant } from "../../services/api";
import { Icon, type IconName } from "../../ui/Icon";
import { Card, Segmented } from "../../ui/primitives";

export type StudioTab = "text" | "media" | "review" | "tinyasr";

const VALID_TABS: ReadonlySet<string> = new Set(["text", "media", "review", "tinyasr"]);

const STUDIO_TABS: { id: StudioTab; label: string; hint: string; icon: IconName }[] = [
  { id: "text", label: "متن به جزوه", hint: "تولید جزوهٔ کامل و خلاصهٔ علمی از متن", icon: "spark" },
  { id: "media", label: "فایل و صوت به جزوه", hint: "PDF، پاورپوینت، صوت و ویدیو", icon: "doc" },
  { id: "review", label: "مرور و سؤال‌ها", hint: "آزمون، مرور و پاسخ‌گویی به سؤال‌های جزوه", icon: "review" },
  { id: "tinyasr", label: "گفتار محلی", hint: "رونویسی آفلاین صوت روی دستگاه", icon: "audio" },
];

const FIELD =
  "w-full rounded-field border border-line bg-surface2 px-3.5 py-2.5 text-base text-text placeholder:text-faint focus:border-brand/60 focus:outline-none";

function resolveTab(paramTab: string | null, initialTab?: StudioTab): StudioTab {
  if (paramTab && VALID_TABS.has(paramTab)) return paramTab as StudioTab;
  return initialTab ?? "text";
}

/**
 * Unified AI, Booklet Conversion, Review/Questions & Local Speech Studio.
 * Combines `/app/ai`, `/app/media`, `/app/review`, and `/app/tinyasr` into one cohesive obsidian hub.
 */
export function AiPage({ initialTab }: { initialTab?: StudioTab } = {}) {
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const prefill = (location.state as { draftTitle?: string; draftText?: string; draftMode?: BookletVariant } | null) ?? null;

  const activeTab = resolveTab(searchParams.get("tab"), initialTab);

  const [text, setText] = useState(prefill?.draftText ?? "");
  const [title, setTitle] = useState(prefill?.draftTitle ?? "");
  const [defaultMode, setDefaultMode] = useState<BookletVariant>(prefill?.draftMode ?? "full");

  useEffect(() => {
    if (prefill?.draftText && !text) setText(prefill.draftText);
    if (prefill?.draftTitle && !title) setTitle(prefill.draftTitle);
    if (prefill?.draftMode) setDefaultMode(prefill.draftMode);
  }, [prefill?.draftMode, prefill?.draftText, prefill?.draftTitle, text, title]);

  const packs = useAsync(() => api.listPacks(8, 0), []);
  const trimmed = text.trim();
  const recentReady = (packs.data?.packs ?? []).filter((p) => p.status === "ready").slice(0, 6);

  const rawPack = searchParams.get("pack");
  const initialPackId = rawPack && /^\d+$/.test(rawPack) ? Number(rawPack) : null;
  const clearInitialPack = useCallback(() => {
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("pack");
        return next;
      },
      { replace: true },
    );
  }, [setSearchParams]);

  const selectTab = (nextTab: StudioTab) => {
    if (location.pathname !== "/app/ai") {
      navigate(nextTab === "text" ? "/app/ai" : `/app/ai?tab=${nextTab}`);
      return;
    }
    setSearchParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (nextTab === "text") next.delete("tab");
        else next.set("tab", nextTab);
        return next;
      },
      { replace: true },
    );
  };

  return (
    <div className="workspace-page gamas-studio-page" dir="rtl">
      <header className="gamas-studio-hero">
        <div className="gamas-studio-hero-copy">
          <div className="gamas-studio-title-row">
            <h1>AI</h1>
            <span className="gamas-studio-badge">استودیوی یکپارچهٔ گاماس</span>
          </div>
          <p>
            ساخت جزوه از متن یا فایل و صوت، مرور سؤال‌های تمرینی و رونویسی گفتار محلی؛ همه در یک فضای کار یکپارچه.
          </p>
        </div>

        <div className="gamas-studio-tab-rail" role="tablist" aria-label="ابزارهای استودیوی هوشمند">
          {STUDIO_TABS.map((tab) => {
            const isSelected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isSelected}
                onClick={() => selectTab(tab.id)}
                className={`gamas-studio-tab-pill${isSelected ? " is-active" : ""}`}
              >
                <Icon name={tab.icon} size={16} />
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>
      </header>

      {activeTab === "text" && (
        <div className="gamas-studio-panel space-y-5" role="tabpanel" aria-label="متن به جزوه">
          <Card className="space-y-3.5">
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
              rows={9}
              value={text}
              onChange={(event) => setText(event.target.value)}
              placeholder="متن جلسه، رونویسی یا یادداشت‌های درسی خود را اینجا وارد کنید…"
              className={FIELD}
            />
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-faint">
              <span>
                واژه‌ها: <span className="nums">{toFa(wordCount(trimmed))}</span>
              </span>
              <button
                type="button"
                onClick={() => selectTab("media")}
                className="inline-flex items-center gap-1.5 text-brand hover:underline"
              >
                <Icon name="audio" size={14} />
                <span>فایل PDF، پاورپوینت یا صوت دارید؟ تبدیل از فایل</span>
              </button>
            </div>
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
              <div className="grid gap-2.5 sm:grid-cols-2">
                {recentReady.map((pack) => (
                  <Link
                    key={pack.pack_id}
                    to={`/app/booklets/${pack.pack_id}${defaultMode === "summary" ? "?mode=summary" : ""}`}
                    className="flex items-center justify-between gap-2 rounded-xl border border-line bg-surface2/60 px-3.5 py-2.5 transition hover:border-brand/50 hover:bg-surface2"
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
      )}

      {activeTab === "media" && (
        <div className="gamas-studio-panel" role="tabpanel" aria-label="فایل و صوت به جزوه">
          <MediaPage />
        </div>
      )}

      {activeTab === "review" && (
        <div className="gamas-studio-panel" role="tabpanel" aria-label="مرور و سؤال‌ها">
          <ReviewTab initialPackId={initialPackId} onConsumedInitial={clearInitialPack} />
        </div>
      )}

      {activeTab === "tinyasr" && (
        <div className="gamas-studio-panel" role="tabpanel" aria-label="گفتار محلی">
          <TinyAsrTranscribePage />
        </div>
      )}
    </div>
  );
}
