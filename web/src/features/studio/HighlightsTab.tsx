import { useMemo, useState } from "react";
import { useToast } from "../../ui/ToastProvider";
import { toFa } from "../../lib/format";
import type { StudioHighlight } from "../../services/api";
import { Icon } from "../../ui/Icon";
import { EmptyState } from "../../ui/states";

const FILTERS: { id: string; label: string }[] = [
  { id: "all", label: "همه" },
  { id: "professor", label: "تأکید استاد" },
  { id: "warning", label: "هشدارها" },
  { id: "exam", label: "نکات آزمونی" },
  { id: "mistake", label: "دام‌های رایج" },
  { id: "definition", label: "تعاریف و فرمول‌ها" },
  { id: "key", label: "نکات کلیدی" },
];

function badgeStyle(kind: StudioHighlight["kind"]): string {
  switch (kind) {
    case "professor":
      return "bg-amber-600 text-white";
    case "warning":
    case "mistake":
      return "bg-rose-600 text-white";
    case "exam":
      return "bg-indigo-600 text-white";
    case "definition":
    case "formula":
      return "bg-brand text-white";
    default:
      return "bg-teal-700 text-white";
  }
}

export function HighlightsTab({
  packId,
  highlights,
}: {
  packId: number;
  highlights: StudioHighlight[];
}) {
  const storageKey = `gamas:mastered:${packId}`;
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const toast = useToast();
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [mastered, setMastered] = useState<Record<string, boolean>>(() => {
    try {
      return JSON.parse(localStorage.getItem(storageKey) || "{}") as Record<string, boolean>;
    } catch {
      return {};
    }
  });

  const toggleMastered = (id: string) => {
    setMastered((prev) => {
      const next = { ...prev, [id]: !prev[id] };
      try {
        localStorage.setItem(storageKey, JSON.stringify(next));
      } catch {
        /* ignore storage quota */
      }
      return next;
    });
  };

  const copyText = async (item: StudioHighlight) => {
    try {
      await navigator.clipboard.writeText(`${item.title}: ${item.body}`);
      setCopiedId(item.id);
      toast.success("کپی شد", `نکتهٔ «${item.title}» در کلیپ‌بورد کپی شد.`);
      setTimeout(() => setCopiedId(null), 1800);
    } catch {
      /* clipboard unavailable */
    }
  };

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return highlights.filter((item) => {
      if (filter === "definition") {
        if (item.kind !== "definition" && item.kind !== "formula") return false;
      } else if (filter !== "all" && item.kind !== filter) {
        return false;
      }
      if (!q) return true;
      return (
        item.title.toLowerCase().includes(q) ||
        item.body.toLowerCase().includes(q) ||
        item.section_heading.toLowerCase().includes(q) ||
        (item.term_en ?? "").toLowerCase().includes(q)
      );
    });
  }, [highlights, filter, query]);

  const masteredCount = highlights.filter((h) => mastered[h.id]).length;

  if (highlights.length === 0) {
    return (
      <EmptyState
        emblem="book"
        title="هنوز نکته‌ای استخراج نشده است"
        description="پس از آماده شدن جزوه، تمام تأکیدهای استاد، هشدارها، تعاریف، فرمول‌ها و نکات آزمونی اینجا دسته‌بندی می‌شوند."
      />
    );
  }

  return (
    <div className="space-y-4" dir="rtl">
      {/* Search + Progress */}
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative min-w-[220px] flex-1">
          <span className="sr-only">جست‌وجو در نکته‌ها</span>
          <Icon
            name="search"
            size={16}
            className="pointer-events-none absolute end-3 top-1/2 -translate-y-1/2 text-faint"
          />
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="جست‌وجو در نکته‌ها، فرمول‌ها و تعاریف…"
            className="min-h-[42px] w-full rounded-field border border-line bg-surface pe-9 ps-3 text-sm text-text placeholder:text-faint focus:border-brand/50 focus:outline-none"
          />
        </label>
        <div className="rounded-field border border-line bg-surface px-3 py-2 text-xs text-muted">
          مرورشده: <strong className="nums text-brand">{toFa(masteredCount)}</strong> از{" "}
          <span className="nums">{toFa(highlights.length)}</span>
        </div>
      </div>

      {/* Category Filter Pills */}
      <div className="flex flex-wrap gap-1.5">
        {FILTERS.map((f) => {
          const active = filter === f.id;
          return (
            <button
              key={f.id}
              type="button"
              onClick={() => setFilter(f.id)}
              className={`rounded-full px-3 py-1.5 text-xs font-medium transition ${
                active
                  ? "bg-brand text-white shadow-sm"
                  : "border border-line bg-surface text-muted hover:bg-surface2"
              }`}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      {/* Highlight Cards */}
      {visible.length === 0 ? (
        <EmptyState
          emblem="leaf"
          title="نکته‌ای با این فیلتر پیدا نشد"
          description="فیلتر یا عبارت جست‌وجو را تغییر دهید."
        />
      ) : (
        <div className="space-y-2.5">
          {visible.map((item) => {
            const done = !!mastered[item.id];
            return (
              <div
                key={item.id}
                className={`rounded-card border p-4 transition ${
                  done
                    ? "border-emerald-400/50 bg-emerald-50/40 dark:bg-emerald-950/15"
                    : "border-line bg-surface"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${badgeStyle(item.kind)}`}>
                      {item.label}
                    </span>
                    {item.section_heading && (
                      <span className="text-[11px] text-faint">{item.section_heading}</span>
                    )}
                    {item.term_en && (
                      <span dir="ltr" className="rounded bg-surface2 px-1.5 py-0.5 text-[11px] font-medium text-brand">
                        {item.term_en}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => void copyText(item)}
                      className="rounded-lg px-2 py-1 text-xs text-muted hover:bg-surface2"
                      title="کپی نکته"
                    >
                      {copiedId === item.id ? "کپی شد" : "کپی"}
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleMastered(item.id)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                        done
                          ? "bg-emerald-600 text-white"
                          : "border border-line bg-surface2 text-muted hover:text-text"
                      }`}
                    >
                      {done ? "مرور شد ✓" : "تیک مرور"}
                    </button>
                  </div>
                </div>
                {item.title && item.title !== item.label && (
                  <h4 className="mt-2 text-sm font-bold text-text">{item.title}</h4>
                )}
                <p
                  dir={item.kind === "formula" && /^[A-Za-z0-9(]/.test(item.body) ? "ltr" : "rtl"}
                  className={`mt-1.5 text-sm leading-7 text-text ${item.kind === "formula" ? "font-mono font-semibold" : ""}`}
                >
                  {item.body}
                </p>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
