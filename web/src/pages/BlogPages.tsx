import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { blog, type Article, type BlogPage } from "../services/blog";
import type { BlogTaxonomy } from "../services/contracts";
import { Markdown, safeUrl } from "../lib/markdown";
import { useSeo } from "../lib/seo";

function date(value: string) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf()) ? "" : new Intl.DateTimeFormat("fa-IR", { dateStyle: "long" }).format(parsed);
}

/** The article body in its declared format: safe Markdown or legacy text. */
function ArticleBody({ article }: { article: Article }) {
  if (article.body_format === "markdown") {
    return <Markdown source={article.body_text} />;
  }
  return <div className="article-body">{article.body_text}</div>;
}

function CoverImage({ url, title }: { url: string | null; title: string }) {
  const safe = url ? safeUrl(url) : null;
  if (!safe || safe.startsWith("mailto:")) return null;
  return (
    <img
      src={safe}
      alt={`کاور ${title}`}
      loading="lazy"
      decoding="async"
      className="mb-4 aspect-[16/9] w-full rounded-field object-cover"
    />
  );
}

export function BlogIndex() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<BlogPage | null>(null);
  const [taxonomy, setTaxonomy] = useState<BlogTaxonomy | null>(null);
  const [category, setCategory] = useState<string | null>(searchParams.get("category"));
  const [tag, setTag] = useState<string | null>(searchParams.get("tag"));
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  useSeo({
    title: "مجلهٔ گاماس",
    description: "یادداشت‌ها و مطالب گاماس برای مطالعه، یادگیری و پژوهش.",
    path: "/blog",
  });
  useEffect(() => {
    const controller = new AbortController();
    setPage(null); setError(false);
    blog.list(offset, controller.signal, { category, tag })
      .then(setPage)
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [offset, version, category, tag]);
  useEffect(() => {
    const controller = new AbortController();
    blog.taxonomy(controller.signal)
      .then(setTaxonomy)
      .catch(() => { /* filters are optional; the list still works */ });
    return () => controller.abort();
  }, [version]);

  const applyFilter = (next: { category?: string | null; tag?: string | null }) => {
    const nextCategory = next.category ?? null;
    const nextTag = next.tag ?? null;
    setCategory(nextCategory);
    setTag(nextTag);
    setOffset(0);
    // Keep the URL shareable: a filtered journal link restores its filter.
    setSearchParams(
      {
        ...(nextCategory ? { category: nextCategory } : {}),
        ...(nextTag ? { tag: nextTag } : {}),
      },
      { replace: true },
    );
  };

  const activeFilter = category ? `دسته: ${category}` : tag ? `برچسب: ${tag}` : null;

  return <div className="site-container page-section">
    <span className="section-number" dir="ltr">GAMAS JOURNAL / 01</span>
    <h1 className="page-heading">مجله آموزشی گاماس</h1>
    <p className="page-intro">یادداشت‌ها و مطالبی برای مطالعه، یادگیری و پژوهش.</p>
    <div className="section-rule" />
    {taxonomy && (taxonomy.categories.length > 0 || taxonomy.tags.length > 0) && (
      <div className="mb-8 space-y-3">
        {taxonomy.categories.length > 0 && (
          <div className="flex flex-wrap items-center gap-2" aria-label="دسته‌ها">
            <button
              type="button"
              onClick={() => applyFilter({})}
              className={`px-3 py-1.5 text-xs ${!category && !tag ? "font-bold text-teal underline" : "text-muted hover:text-ink"}`}
            >
              همه
            </button>
            {taxonomy.categories.map((item) => (
              <button
                key={item.name}
                type="button"
                onClick={() => applyFilter({ category: item.name })}
                className={`px-3 py-1.5 text-xs ${category === item.name ? "font-bold text-teal underline" : "text-muted hover:text-ink"}`}
              >
                {item.name} ({item.count})
              </button>
            ))}
          </div>
        )}
        {taxonomy.tags.length > 0 && (
          <div className="flex flex-wrap items-center gap-2" aria-label="برچسب‌ها">
            {taxonomy.tags.map((item) => (
              <button
                key={item.name}
                type="button"
                onClick={() => applyFilter({ tag: item.name })}
                className={`rounded-full border px-3 py-1 text-[11px] ${tag === item.name ? "border-teal font-bold text-teal" : "border-line text-muted hover:text-ink"}`}
              >
                #{item.name} ({item.count})
              </button>
            ))}
            {tag && (
              <button
                type="button"
                onClick={() => applyFilter({})}
                className="px-2 py-1 text-[11px] text-muted underline hover:text-ink"
              >
                حذف فیلتر برچسب
              </button>
            )}
          </div>
        )}
        {activeFilter && (
          <p className="text-xs text-muted">
            فیلتر فعال: {activeFilter}
          </p>
        )}
      </div>
    )}
    {!page && !error && <p role="status">در حال دریافت مقاله‌ها…</p>}
    {error && <div role="alert"><p>دریافت مقاله‌ها ممکن نشد. اتصال خود را بررسی کنید.</p><button className="site-button secondary" type="button" onClick={() => setVersion(v => v + 1)}>تلاش دوباره</button></div>}
    {page && page.articles.length === 0 && <p>{offset || activeFilter ? "مقاله‌ای با این فیلتر نیست." : "هنوز مقاله‌ای منتشر نشده است."}</p>}
    {page && page.articles.length > 0 && <div className="article-grid">{page.articles.map(article => <article className="article-item" key={article.slug}>
      <CoverImage url={article.cover_url} title={article.title} />
      <span className="article-category">{article.category || "مجله گاماس"}</span><h2><Link to={`/blog/${encodeURIComponent(article.slug)}`}>{article.title}</Link></h2><p>{article.excerpt}</p>
      <div className="article-meta"><span>{article.author_name}</span><time dateTime={article.published_at}>{date(article.published_at)}</time><span>{article.reading_minutes} دقیقه مطالعه</span></div>
      <Link className="text-link" to={`/blog/${encodeURIComponent(article.slug)}`}>خواندن مقاله ←</Link>
    </article>)}</div>}
    {page && page.total > page.limit && <div className="pager"><button type="button" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - page.limit))}>صفحه قبل</button><span>{offset + 1}–{Math.min(offset + page.articles.length, page.total)} / {page.total}</span><button type="button" disabled={offset + page.limit >= page.total} onClick={() => setOffset(offset + page.limit)}>صفحه بعد</button></div>}
  </div>;
}

export function BlogArticle() {
  const { slug = "" } = useParams();
  const [article, setArticle] = useState<Article | null>(null);
  const [error, setError] = useState("");
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setArticle(null); setError("");
    blog.detail(slug, controller.signal).then(({ article: item }) => { setArticle(item); }).catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [slug, version]);
  useSeo({
    title: article ? `${article.seo_title || article.title} | گاماس` : "گاماس",
    description: article?.seo_description || article?.excerpt,
    image: article?.cover_url,
    path: article ? `/blog/${article.slug}` : undefined,
  });
  return <div className="site-container page-section"><Link className="text-link" to="/blog">→ بازگشت به مجله</Link>
    {!article && !error && <p role="status">در حال دریافت مقاله…</p>}
    {error && <div role="alert"><p>{error === "not_found" ? "این مقاله پیدا نشد." : "دریافت مقاله ممکن نشد."}</p>{error !== "not_found" && <button className="site-button secondary" type="button" onClick={() => setVersion(v => v + 1)}>تلاش دوباره</button>}</div>}
    {article && <article className="article-detail">
      <CoverImage url={article.cover_url} title={article.title} />
      <span className="article-category">{article.category || "مجله گاماس"}</span>
      <h1 className="page-heading">{article.title}</h1>
      <p className="page-intro">{article.excerpt}</p>
      <div className="article-meta"><span>{article.author_name}</span><time dateTime={article.published_at}>{date(article.published_at)}</time><span>{article.reading_minutes} دقیقه مطالعه</span></div>
      <div className="section-rule" />
      <div className="article-body" dir="rtl"><ArticleBody article={article} /></div>
      {article.tags.length > 0 && (
        <div className="mt-8 flex flex-wrap gap-2" aria-label="برچسب‌ها">
          {article.tags.map((tag) => (
            <Link key={tag} className="text-link text-xs" to={`/blog?tag=${encodeURIComponent(tag)}`}>#{tag}</Link>
          ))}
        </div>
      )}
    </article>}
  </div>;
}
