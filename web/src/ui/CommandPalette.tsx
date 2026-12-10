import { useEffect, useMemo, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { formatCredit } from "../lib/format";
import { api } from "../services/api";
import type { StudyPack } from "../services/contracts";
import { Icon, type IconName } from "./Icon";
import { Kbd } from "./Kbd";

interface PaletteItem {
  id: string;
  label: string;
  detail?: string;
  icon: IconName;
  to: string;
  keywords?: string;
  group: "suggestions" | "destinations" | "recent";
}

const SUGGESTIONS: PaletteItem[] = [
  { id: "make-booklet", label: "ساخت جزوه", detail: "از فایل یا متن درس", icon: "doc", to: "/app/library", keywords: "فایل pdf درس", group: "suggestions" },
  { id: "continue-review", label: "ادامهٔ مرور", detail: "سؤال‌های بسته‌های شما", icon: "review", to: "/app/review", keywords: "سؤال تمرین", group: "suggestions" },
  { id: "summary", label: "خلاصه یک‌صفحه‌ای", detail: "ساخت بستهٔ مطالعاتی", icon: "text", to: "/app/library", keywords: "جزوه خلاصه", group: "suggestions" },
  { id: "transcribe", label: "رونویسی صوت", detail: "پردازش محلی در مرورگر", icon: "audio", to: "/app/tinyasr", keywords: "گفتار صدا", group: "suggestions" },
  { id: "explore", label: "کاوش", detail: "پرسش‌های منبع‌دار", icon: "explore", to: "/app/explore", keywords: "اکسپلور", group: "suggestions" },
];

const DESTINATIONS: PaletteItem[] = [
  { id: "dashboard", label: "داشبورد", icon: "home", to: "/app", group: "destinations" },
  { id: "library", label: "کتابخانه", icon: "library", to: "/app/library", group: "destinations" },
  { id: "review", label: "مرور", icon: "review", to: "/app/review", group: "destinations" },
  { id: "explore-home", label: "کاوش", icon: "explore", to: "/app/explore", group: "destinations" },
  { id: "transcribe-home", label: "گفتار محلی", icon: "audio", to: "/app/tinyasr", group: "destinations" },
  { id: "transcribe-models", label: "مدل‌های محلی", icon: "download", to: "/app/tinyasr-models", group: "destinations" },
  { id: "wallet", label: "کیف پول", icon: "wallet", to: "/app/wallet", group: "destinations" },
  { id: "rewards", label: "جوایز و پاداش", icon: "gift", to: "/app/rewards", group: "destinations" },
  { id: "referrals", label: "دعوت دوستان", icon: "send", to: "/app/referrals", group: "destinations" },
  { id: "profile", label: "پروفایل", icon: "account", to: "/app/profile", group: "destinations" },
];

const GROUP_LABELS = {
  suggestions: "پیشنهادها",
  destinations: "رفتن به",
  recent: "بسته‌های اخیر",
} as const;

function packIcon(pack: StudyPack): IconName {
  if (pack.source_type === "audio" || pack.source_type === "voice") return "audio";
  if (pack.source_type === "video") return "video";
  if (pack.source_type === "text") return "text";
  return "doc";
}

export function CommandPalette({
  open,
  onClose,
  onToggle,
}: {
  open: boolean;
  onClose: () => void;
  onToggle: () => void;
}) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const inputRef = useRef<HTMLInputElement>(null);
  const dialogRef = useRef<HTMLDivElement>(null);
  const previouslyFocused = useRef<HTMLElement | null>(null);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const [creditSeconds, setCreditSeconds] = useState<number | null>(null);
  const [recentPacks, setRecentPacks] = useState<StudyPack[]>([]);
  const [recentLoaded, setRecentLoaded] = useState(false);

  const recentItems = useMemo<PaletteItem[]>(
    () =>
      recentPacks.map((pack) => ({
        id: `pack-${pack.pack_id}`,
        label: pack.title,
        detail: pack.source_filename || pack.source_type,
        icon: packIcon(pack),
        to: `/app/library?pack=${pack.pack_id}`,
        keywords: `${pack.title} ${pack.source_filename || ""} ${pack.source_type}`,
        group: "recent",
      })),
    [recentPacks],
  );

  const groups = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    const items = [...SUGGESTIONS, ...DESTINATIONS, ...recentItems];
    const filtered = normalized
      ? items.filter((item) =>
          `${item.label} ${item.detail ?? ""} ${item.keywords ?? ""}`
            .toLocaleLowerCase()
            .includes(normalized),
        )
      : items;
    return (Object.keys(GROUP_LABELS) as PaletteItem["group"][]).map((group) => ({
      group,
      label: GROUP_LABELS[group],
      items: filtered.filter((item) => item.group === group),
    }));
  }, [query, recentItems]);

  const visibleItems = groups.flatMap((group) => group.items);
  const activeItem = visibleItems[Math.min(activeIndex, Math.max(visibleItems.length - 1, 0))];
  const applePlatform =
    typeof navigator !== "undefined" && /Mac|iPhone|iPad|iPod/.test(navigator.platform);
  const shortcut = applePlatform ? "⌘" : "Ctrl";

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        onToggle();
      } else if (open && event.key === "Escape") {
        event.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, onToggle, open]);

  useEffect(() => {
    if (!open) return;
    previouslyFocused.current = document.activeElement instanceof HTMLElement
      ? document.activeElement
      : null;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    setQuery("");
    setActiveIndex(0);
    window.requestAnimationFrame(() => inputRef.current?.focus());

    return () => {
      document.body.style.overflow = previousOverflow;
      previouslyFocused.current?.focus?.();
    };
  }, [open]);

  useEffect(() => {
    if (!open || !user) return;
    const controller = new AbortController();
    setCreditSeconds(null);
    setRecentPacks([]);
    setRecentLoaded(false);
    void api
      .getMe(controller.signal)
      .then((result) => setCreditSeconds(result.credit_seconds))
      .catch(() => undefined);
    void api
      .listPacks(4, 0, controller.signal)
      .then((result) => setRecentPacks(result.packs))
      .catch(() => undefined)
      .finally(() => setRecentLoaded(true));
    return () => controller.abort();
  }, [open, user]);

  useEffect(() => {
    setActiveIndex((index) => Math.min(index, Math.max(visibleItems.length - 1, 0)));
  }, [visibleItems.length]);

  const choose = (item: PaletteItem) => {
    onClose();
    navigate(item.to);
  };

  const onDialogKeyDown = (event: ReactKeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowDown" && visibleItems.length > 0) {
      event.preventDefault();
      setActiveIndex((index) => (index + 1) % visibleItems.length);
    } else if (event.key === "ArrowUp" && visibleItems.length > 0) {
      event.preventDefault();
      setActiveIndex((index) => (index - 1 + visibleItems.length) % visibleItems.length);
    } else if (event.key === "Enter" && activeItem) {
      event.preventDefault();
      choose(activeItem);
    } else if (event.key === "Tab") {
      const focusable = Array.from(
        dialogRef.current?.querySelectorAll<HTMLElement>(
          'input:not([disabled]), button:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) ?? [],
      );
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
  };

  if (!open) return null;

  return (
    <div className="command-layer">
      <button
        type="button"
        tabIndex={-1}
        aria-hidden="true"
        onClick={onClose}
        className="command-scrim"
      />
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-label="فرمان‌های گاماس"
        className="glass command-palette animate-palette-in"
        onKeyDown={onDialogKeyDown}
        dir="rtl"
      >
        <div className="command-search">
          <Icon name="search" size={18} />
          <label className="sr-only" htmlFor="gamas-command-search">جست‌وجو در فرمان‌ها</label>
          <input
            ref={inputRef}
            id="gamas-command-search"
            type="search"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
            placeholder="چه کاری می‌خواهید انجام دهید؟"
            autoComplete="off"
            role="combobox"
            aria-autocomplete="list"
            aria-expanded="true"
            aria-controls="gamas-command-list"
            aria-activedescendant={activeItem ? `command-option-${activeItem.id}` : undefined}
          />
          <button type="button" aria-label="بستن فرمان‌ها" className="command-close" onClick={onClose}>
            <Kbd>Esc</Kbd>
          </button>
        </div>

        <div id="gamas-command-list" className="command-list" role="listbox" aria-label="فرمان‌ها">
          {groups.map(({ group, label, items }) => {
            if (group === "recent" && query.trim() && items.length === 0) return null;
            if (group !== "recent" && items.length === 0) return null;
            return (
              <div key={group} role="group" aria-label={label} className="command-group">
                <p className="command-group-label">{label}</p>
                {group === "recent" && items.length === 0 ? (
                  <p className="command-empty-recent">
                    {recentLoaded ? "هنوز بسته‌ای در کتابخانه ندارید." : "در حال خواندن کتابخانه…"}
                  </p>
                ) : (
                  items.map((item) => {
                    const itemIndex = visibleItems.findIndex((visible) => visible.id === item.id);
                    const selected = itemIndex === activeIndex;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        id={`command-option-${item.id}`}
                        role="option"
                        aria-selected={selected}
                        className={`command-option ${selected ? "is-active" : ""}`}
                        onMouseEnter={() => setActiveIndex(itemIndex)}
                        onClick={() => choose(item)}
                      >
                        <Icon name={item.icon} size={16} active={selected} />
                        <span className="command-option-copy">
                          <span className="command-option-title">{item.label}</span>
                          {item.detail && <span className="command-option-detail">{item.detail}</span>}
                        </span>
                        {selected && <Kbd>↵</Kbd>}
                      </button>
                    );
                  })
                )}
              </div>
            );
          })}
          {visibleItems.length === 0 && <p className="command-no-results">نتیجه‌ای پیدا نشد.</p>}
        </div>

        <footer className="command-footer">
          <span className="command-balance">
            <Icon name="wallet" size={15} />
            <span>اعتبار</span>
            <strong className="font-display nums">{creditSeconds === null ? "—" : formatCredit(creditSeconds)}</strong>
          </span>
          <span className="command-hints">
            <span dir="ltr"><Kbd>{shortcut}</Kbd><Kbd>K</Kbd></span>
            <span><Kbd>↑</Kbd><Kbd>↓</Kbd></span>
            <span><Kbd>↵</Kbd><span>انتخاب</span></span>
          </span>
        </footer>
      </div>
    </div>
  );
}
