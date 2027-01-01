import type { ReactNode } from "react";
import { Skeleton } from "../components/ui/skeleton";
import { Emblem, type EmblemName } from "./Emblem";
import { Icon } from "./Icon";
import { Button } from "./primitives";

/** Standard row-shaped loading skeleton built on the shared Skeleton primitive. */
export function ListSkeleton({
  rows = 3,
  statusLabel = "در حال بارگذاری…",
}: {
  rows?: number;
  statusLabel?: string;
}) {
  return (
    <div className="space-y-3" aria-busy="true">
      <p className="sr-only" role="status">
        {statusLabel}
      </p>
      {Array.from({ length: rows }).map((_, index) => (
        <div
          key={index}
          className="rounded-card border border-line bg-surface p-4"
        >
          <div className="flex min-w-0 items-center justify-between gap-4">
            <div className="flex min-w-0 flex-1 flex-col gap-2.5">
              <Skeleton className="h-4 w-2/3 max-w-[260px]" />
              <Skeleton className="h-3.5 w-1/2 max-w-[180px]" />
            </div>
            <Skeleton className="h-7 w-16 shrink-0 rounded-full" />
          </div>
        </div>
      ))}
    </div>
  );
}

/** Avatar + two-line identity skeleton (RTL-aware via logical flex order). */
export function AvatarRowSkeleton({
  statusLabel = "در حال بارگذاری پروفایل…",
}: {
  statusLabel?: string;
}) {
  return (
    <div
      className="flex min-w-0 max-w-full items-center gap-3.5 rounded-card border border-line bg-surface p-4"
      aria-busy="true"
    >
      <p className="sr-only" role="status">
        {statusLabel}
      </p>
      <Skeleton className="h-14 w-14 shrink-0 rounded-full" />
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <Skeleton className="h-4 w-full max-w-[200px]" />
        <Skeleton className="h-3.5 w-full max-w-[150px]" />
      </div>
    </div>
  );
}

/** Bento Dashboard structural skeleton matching desktop 2-column & mobile stacked grid. */
export function DashboardBentoSkeleton() {
  return (
    <div className="gamas-bento-page" dir="rtl" aria-busy="true">
      <p className="sr-only" role="status">
        در حال بارگذاری داشبورد…
      </p>
      <div className="gamas-bento-stage">
        <div className="gamas-bento-overview">
          <div className="gamas-bento-kpi-row">
            {[0, 1, 2].map((i) => (
              <div key={i} className="gamas-bento-kpi-card">
                <Skeleton className="h-3.5 w-24" />
                <Skeleton className="mt-4 h-9 w-28 rounded-lg" />
                <Skeleton className="mt-5 h-8 w-28 rounded-full" />
              </div>
            ))}
          </div>
          <div className="space-y-3">
            {[0, 1, 2].map((i) => (
              <div
                key={i}
                className="flex items-center justify-between gap-4 rounded-2xl border border-line bg-surface px-4 py-3.5"
              >
                <div className="flex min-w-0 flex-1 flex-col gap-2">
                  <Skeleton className="h-4 w-3/5 max-w-[240px]" />
                  <Skeleton className="h-3 w-2/5 max-w-[150px]" />
                </div>
                <Skeleton className="h-6 w-20 shrink-0 rounded-full" />
              </div>
            ))}
          </div>
          <div className="flex flex-wrap gap-2 pt-1">
            {[0, 1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-8 w-24 rounded-full" />
            ))}
          </div>
        </div>

        <div className="rounded-3xl border border-line bg-surface p-5">
          <div className="flex items-center justify-between gap-3">
            <Skeleton className="h-5 w-36" />
            <Skeleton className="h-8 w-28 rounded-full" />
          </div>
          <div className="mt-5 flex flex-col gap-4">
            <Skeleton className="h-10 w-full rounded-xl" />
            <Skeleton className="h-36 w-full rounded-2xl" />
            <div className="flex items-center justify-between gap-3 pt-2">
              <Skeleton className="h-9 w-32 rounded-full" />
              <Skeleton className="h-10 w-36 rounded-full" />
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Responsive media card grid skeleton for blog & explore feeds. */
export function CardGridSkeleton({
  cards = 3,
  statusLabel = "در حال بارگذاری کارت‌ها…",
}: {
  cards?: number;
  statusLabel?: string;
}) {
  return (
    <div aria-busy="true" className="w-full">
      <p className="sr-only" role="status">
        {statusLabel}
      </p>
      <div className="grid w-full grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
        {Array.from({ length: cards }).map((_, index) => (
          <div
            key={index}
            className="flex min-w-0 flex-col gap-3.5 rounded-card border border-line bg-surface p-4"
          >
            <Skeleton className="aspect-video w-full rounded-field" />
            <Skeleton className="h-3.5 w-20 rounded-full" />
            <Skeleton className="h-5 w-5/6" />
            <div className="flex flex-col gap-2">
              <Skeleton className="h-3.5 w-full" />
              <Skeleton className="h-3.5 w-3/4" />
            </div>
            <div className="mt-1 flex items-center gap-3">
              <Skeleton className="h-3 w-20" />
              <Skeleton className="h-3 w-16" />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/** Article detail page skeleton with 16:9 cover, headline, meta and body bars. */
export function ArticleDetailSkeleton({
  statusLabel = "در حال دریافت مقاله…",
}: {
  statusLabel?: string;
}) {
  return (
    <div className="article-detail space-y-5 pt-4" aria-busy="true">
      <p className="sr-only" role="status">
        {statusLabel}
      </p>
      <Skeleton className="aspect-video w-full rounded-field" />
      <Skeleton className="h-4 w-24 rounded-full" />
      <div className="space-y-2.5">
        <Skeleton className="h-7 w-4/5" />
        <Skeleton className="h-4 w-2/3" />
      </div>
      <div className="flex flex-wrap gap-3">
        <Skeleton className="h-3.5 w-24" />
        <Skeleton className="h-3.5 w-20" />
        <Skeleton className="h-3.5 w-24" />
      </div>
      <div className="space-y-2.5 pt-4">
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-full" />
        <Skeleton className="h-4 w-11/12" />
        <Skeleton className="h-4 w-3/4" />
      </div>
    </div>
  );
}

/** Column-aligned table rows skeleton for admin and transaction lists. */
export function TableRowsSkeleton({
  rows = 5,
  statusLabel = "در حال بارگذاری جدول…",
}: {
  rows?: number;
  statusLabel?: string;
}) {
  return (
    <div
      className="flex w-full min-w-0 flex-col gap-2.5 rounded-card border border-line bg-surface p-4"
      aria-busy="true"
    >
      <p className="sr-only" role="status">
        {statusLabel}
      </p>
      {Array.from({ length: rows }).map((_, index) => (
        <div
          key={index}
          className="flex min-w-0 items-center gap-4 border-b border-line2/60 py-2.5 last:border-b-0 last:pb-0 first:pt-0"
        >
          <Skeleton className="h-4 min-w-0 flex-1" />
          <Skeleton className="h-4 w-24 shrink-0" />
          <Skeleton className="hidden h-4 w-20 shrink-0 sm:block" />
        </div>
      ))}
    </div>
  );
}

/** Form fields + submit button skeleton. */
export function FormSkeleton({
  fields = 2,
  statusLabel = "در حال بارگذاری فرم…",
}: {
  fields?: number;
  statusLabel?: string;
}) {
  return (
    <div
      className="flex w-full min-w-0 max-w-md flex-col gap-6 rounded-card border border-line bg-surface p-5"
      aria-busy="true"
    >
      <p className="sr-only" role="status">
        {statusLabel}
      </p>
      {Array.from({ length: fields }).map((_, index) => (
        <div key={index} className="flex flex-col gap-2.5">
          <Skeleton className="h-4 w-24" />
          <Skeleton className="h-10 w-full rounded-field" />
        </div>
      ))}
      <Skeleton className="h-10 w-28 rounded-full" />
    </div>
  );
}

export function EmptyState({
  emblem,
  title,
  description,
  action,
}: {
  /** A booklet topic emblem — never a generic circle badge. */
  emblem: EmblemName;
  title: string;
  description?: string;
  action?: ReactNode;
}) {
  return (
    <div className="relative isolate flex flex-col items-center gap-3 overflow-hidden rounded-card border border-line bg-surface px-6 py-10 text-center">
      <div className="beams" aria-hidden="true" />
      <Emblem name={emblem} size={64} />
      <div className="relative z-10 space-y-1">
        <h2 className="text-[22px] text-text">{title}</h2>
        {description && (
          <p className="mx-auto max-w-[34ch] font-sans text-sm leading-7 text-muted">
            {description}
          </p>
        )}
      </div>
      {action && <div className="relative z-10">{action}</div>}
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
  compact = false,
}: {
  message: string;
  onRetry?: () => void;
  compact?: boolean;
}) {
  return (
    <div
      role="alert"
      className={`rounded-card border border-bad/25 bg-badSoft/40 ${compact ? "p-3" : "p-4"}`}
    >
      <div className="flex items-start gap-2.5">
        <Icon name="alert" size={18} className="mt-0.5 shrink-0 text-bad" />
        <div className="min-w-0 flex-1 space-y-2">
          <p className="font-sans text-xs leading-6 text-bad">{message}</p>
          {onRetry && (
            <Button variant="ghost" icon="refresh" onClick={onRetry} className="px-0">
              تلاش مجدد
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

export function InlineNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-field border border-line bg-surface2 px-3 py-2 font-sans text-[13px] leading-6 text-muted">
      {children}
    </p>
  );
}
