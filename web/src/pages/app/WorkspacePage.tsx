import { Link, useParams } from "react-router-dom";
import { useAsync, describeError } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { api } from "../../services/api";
import { ErrorState } from "../../ui/states";

/**
 * Unified study workspace shell (Phase 1). Hidden: not linked from navigation
 * and not in the command palette. For one owned pack it shows the header and
 * counts, and hands off to the existing Notes and Questions surfaces.
 */
export function WorkspacePage() {
  const { packId } = useParams();
  const id = packId && /^\d{1,15}$/.test(packId) ? Number(packId) : null;
  const detail = useAsync(
    () => (id === null ? Promise.reject(new Error("invalid")) : api.getPack(id)),
    [id],
  );

  if (id === null) {
    return <p className="text-sm text-muted">جزوه یافت نشد.</p>;
  }
  if (detail.error && !detail.data) {
    return <ErrorState message={describeError(detail.error)} onRetry={detail.reload} />;
  }
  if (!detail.data) {
    return <p className="text-sm text-muted" role="status">در حال بارگذاری…</p>;
  }

  const { pack, assets, question_count: questionCount } = detail.data;
  const assetCount = assets.length;

  return (
    <section className="space-y-4" aria-labelledby="workspace-title">
      <header className="space-y-1">
        <h1 id="workspace-title" className="text-[22px] text-text">{pack.title}</h1>
        <p className="text-sm text-muted">
          وضعیت: {pack.status} · منابع: {toFa(assetCount)} · سوال‌ها: {toFa(questionCount)}
        </p>
      </header>

      <nav aria-label="بخش‌های جزوه" className="flex flex-wrap gap-2">
        <Link
          to={`/app/booklets/${id}/edit`}
          className="rounded-card border border-line bg-surface px-4 py-2 text-sm text-text"
        >
          جزوه
        </Link>
        {questionCount > 0 ? (
          <Link
            to={`/app/review?pack=${id}`}
            className="rounded-card border border-line bg-surface px-4 py-2 text-sm text-text"
          >
            سوال‌ها
          </Link>
        ) : (
          <span
            aria-disabled="true"
            className="rounded-card border border-line px-4 py-2 text-sm text-muted"
          >
            سوال‌ها (هنوز ساخته نشده)
          </span>
        )}
      </nav>
    </section>
  );
}
