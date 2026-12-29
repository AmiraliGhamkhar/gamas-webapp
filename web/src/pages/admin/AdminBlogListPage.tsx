import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, type AdminArticle } from "../../services/api";
import { describeError, useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Button, Chip, ScreenHeader, SectionTitle, Segmented } from "../../ui/primitives";
import { EmptyState, ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

type StatusFilter = "" | "draft" | "published" | "archived";

const STATUS_LABEL: Record<string, string> = {
  draft: "پیش‌نویس",
  published: "منتشرشده",
  archived: "بایگانی",
};

const STATUS_TONE: Record<string, "neutral" | "ok" | "brand"> = {
  draft: "neutral",
  published: "ok",
  archived: "brand",
};

/**
 * Article inventory plus content-category management, both driven by real
 * `/api/v1/admin/blog*` endpoints. Publishing, unpublishing, archiving and
 * deleting happen on the server; this screen only shows the state the
 * repository returned after the change committed.
 */
export function AdminBlogListPage() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<StatusFilter>("");
  const [query, setQuery] = useState("");
  const [applied, setApplied] = useState("");
  const articles = useAsync(
    () => api.admin.blogList({ status: status || undefined, q: applied || undefined }),
    [status, applied],
  );
  const categories = useAsync(() => api.admin.blogCategories(), []);
  const [rename, setRename] = useState<{ from: string; to: string } | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const act = async (fn: () => Promise<void>) => {
    if (busyId !== null) return;
    setNote(null);
    setError(null);
    try {
      await fn();
      articles.reload();
      categories.reload();
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusyId(null);
    }
  };

  const setStatusFor = (article: AdminArticle, action: "publish" | "unpublish" | "archive") =>
    act(async () => {
      setBusyId(article.article_id);
      await api.admin.blogSetStatus(article.article_id, action);
      setNote(
        action === "publish"
          ? `«${article.title}» منتشر شد.`
          : action === "unpublish"
            ? `«${article.title}» به پیش‌نویس بازگشت.`
            : `«${article.title}» بایگانی شد.`,
      );
    });

  const remove = (article: AdminArticle) =>
    act(async () => {
      if (!window.confirm(`«${article.title}» برای همیشه حذف شود؟`)) return;
      setBusyId(article.article_id);
      await api.admin.blogDelete(article.article_id);
      setNote(`«${article.title}» حذف شد.`);
    });

  const submitRename = async () => {
    if (!rename || !rename.from.trim() || !rename.to.trim()) return;
    setNote(null);
    setError(null);
    try {
      const result = await api.admin.renameCategory(rename.from.trim(), rename.to.trim());
      setNote(`دستهٔ «${rename.from}» با ${toFa(result.renamed)} مقاله به «${rename.to}» تغییر کرد.`);
      setRename(null);
      categories.reload();
      articles.reload();
    } catch (err) {
      setError(describeError(err));
    }
  };

  const data = articles.data;
  const items = data?.articles ?? [];

  return (
    <div className="space-y-5">
      <ScreenHeader
        title="مجلهٔ گاماس"
        subtitle="چرخهٔ کامل مقاله: ایجاد، ویرایش، انتشار، بایگانی و حذف"
        actions={
          <Button variant="primary" icon="spark" onClick={() => navigate("/admin/blog/new")}>
            مقالهٔ تازه
          </Button>
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <Segmented
          ariaLabel="فیلتر وضعیت مقاله"
          value={status}
          onChange={setStatus}
          options={[
            { value: "", label: `همه (${toFa((data?.counts.draft ?? 0) + (data?.counts.published ?? 0) + (data?.counts.archived ?? 0))})` },
            { value: "draft", label: `پیش‌نویس (${toFa(data?.counts.draft ?? 0)})` },
            { value: "published", label: `منتشر (${toFa(data?.counts.published ?? 0)})` },
            { value: "archived", label: `بایگانی (${toFa(data?.counts.archived ?? 0)})` },
          ]}
        />
        <form
          className="flex min-w-[220px] flex-1 gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            setApplied(query.trim());
          }}
        >
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="جست‌وجو در عنوان یا slug…"
            aria-label="جست‌وجوی مقاله"
            className="min-h-[40px] flex-1 rounded-field border border-line bg-surface px-3 text-sm focus:border-brand/50 focus:outline-none"
          />
          <Button type="submit" variant="secondary" icon="search">
            جست‌وجو
          </Button>
        </form>
      </div>

      {note && <InlineNote>{note}</InlineNote>}
      {error && <InlineNote>{error}</InlineNote>}

      {articles.loading && !data && <ListSkeleton rows={4} />}
      {articles.error && !data && (
        <ErrorState message={articles.error} onRetry={articles.reload} />
      )}
      {data && items.length === 0 && (
        <EmptyState
          emblem="book"
          title="مقاله‌ای پیدا نشد"
          description="از دکمهٔ «مقالهٔ تازه» شروع کنید یا فیلتر را تغییر دهید."
          action={
            <Button variant="secondary" onClick={() => navigate("/admin/blog/new")}>
              ایجاد مقاله
            </Button>
          }
        />
      )}
      {items.length > 0 && (
        <section className="space-y-2.5">
          <SectionTitle title={`${toFa(data?.total ?? 0)} مقاله`} />
          {items.map((article) => (
            <div
              key={article.article_id}
              className="flex flex-wrap items-center gap-3 rounded-card border border-line bg-surface px-4 py-3"
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    to={`/admin/blog/${article.article_id}`}
                    className="truncate text-sm font-medium text-text hover:text-brand"
                  >
                    {article.title}
                  </Link>
                  <Chip tone={STATUS_TONE[article.status] ?? "neutral"}>
                    {STATUS_LABEL[article.status] ?? article.status}
                  </Chip>
                  {article.category && <Chip tone="neutral">{article.category}</Chip>}
                </div>
                <p className="truncate text-[13px] text-faint" dir="ltr">
                  /{article.slug} · {article.reading_minutes} min ·{" "}
                  {article.updated_at.slice(0, 10)}
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant="ghost"
                  onClick={() => navigate(`/admin/blog/${article.article_id}`)}
                >
                  ویرایش
                </Button>
                {article.status !== "published" && (
                  <Button
                    variant="secondary"
                    disabled={busyId !== null}
                    onClick={() => void setStatusFor(article, "publish")}
                  >
                    {busyId === article.article_id ? "…" : "انتشار"}
                  </Button>
                )}
                {article.status === "published" && (
                  <Button
                    variant="secondary"
                    disabled={busyId !== null}
                    onClick={() => void setStatusFor(article, "unpublish")}
                  >
                    {busyId === article.article_id ? "…" : "لغو انتشار"}
                  </Button>
                )}
                {article.status !== "archived" && (
                  <Button
                    variant="secondary"
                    disabled={busyId !== null}
                    onClick={() => void setStatusFor(article, "archive")}
                  >
                    بایگانی
                  </Button>
                )}
                <Button
                  variant="danger"
                  icon="trash"
                  disabled={busyId !== null}
                  onClick={() => void remove(article)}
                  title="حذف — فقط مدیر ارشد"
                >
                  حذف
                </Button>
              </div>
            </div>
          ))}
        </section>
      )}

      <section className="space-y-2.5">
        <SectionTitle
          title="دسته‌های محتوا"
          hint="دسته‌ها از خود مقاله‌ها ساخته می‌شوند؛ تغییر نام، همهٔ مقاله‌ها را جابه‌جا می‌کند."
          action={
            rename ? (
              <Button variant="ghost" onClick={() => setRename(null)}>
                انصراف
              </Button>
            ) : undefined
          }
        />
        {categories.loading && !categories.data && <ListSkeleton rows={2} />}
        {categories.error && (
          <ErrorState message={categories.error} onRetry={categories.reload} compact />
        )}
        {categories.data && categories.data.categories.length === 0 && (
          <InlineNote>هنوز دسته‌ای ثبت نشده است.</InlineNote>
        )}
        {categories.data && categories.data.categories.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {categories.data.categories.map((category) => (
              <Chip key={category.name} tone="brand">
                {category.name} · {toFa(category.article_count)}
                {" / "}
                {toFa(category.published_count)} منتشر
                <button
                  type="button"
                  className="mr-1 underline hover:text-brand"
                  onClick={() => setRename({ from: category.name, to: category.name })}
                  aria-label={`تغییر نام دستهٔ ${category.name}`}
                >
                  تغییر نام
                </button>
              </Chip>
            ))}
          </div>
        )}
        {rename && (
          <form
            className="flex flex-wrap gap-2"
            onSubmit={(event) => {
              event.preventDefault();
              void submitRename();
            }}
          >
            <input
              value={rename.from}
              readOnly
              aria-label="نام فعلی دسته"
              className="min-h-[40px] rounded-field border border-line bg-surface2 px-3 text-sm text-faint"
            />
            <input
              value={rename.to}
              onChange={(event) => setRename({ ...rename, to: event.target.value })}
              aria-label="نام تازهٔ دسته"
              className="min-h-[40px] rounded-field border border-line bg-surface px-3 text-sm focus:border-brand/50 focus:outline-none"
            />
            <Button type="submit" variant="primary">
              ثبت تغییر نام
            </Button>
          </form>
        )}
      </section>
    </div>
  );
}
