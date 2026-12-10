import type { ReactNode } from "react";
import { Emblem, type EmblemName } from "./Emblem";
import { Icon } from "./Icon";
import { Button } from "./primitives";

/** A skeleton mirrors row rhythm while the ECG remains the signature loader. */
export function ListSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div className="space-y-3" aria-busy="true" aria-live="polite">
      <span className="sr-only">در حال بارگذاری…</span>
      {Array.from({ length: rows }).map((_, index) => (
        <div
          key={index}
          className="rounded-card border border-line bg-surface p-4"
        >
          <div className="skeleton mb-3 h-4 w-2/3" />
          <div className="skeleton h-3 w-1/3" />
        </div>
      ))}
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
    <p className="rounded-field border border-line bg-surface2 px-3 py-2 font-sans text-[11px] leading-6 text-muted">
      {children}
    </p>
  );
}
