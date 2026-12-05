import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { blog, type Article, type BlogPage } from "../services/blog";

function date(value: string) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf()) ? "" : new Intl.DateTimeFormat("fa-IR", { dateStyle: "long" }).format(parsed);
}

export function BlogIndex() {
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<BlogPage | null>(null);
  const [error, setError] = useState(false);
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    setPage(null); setError(false);
    blog.list(offset, controller.signal).then(setPage).catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [offset, version]);
  return <div className="site-container page-section">
    <span className="section-number" dir="ltr">GAMAS JOURNAL / 01</span>
    <h1 className="page-heading">مجله آموزشی گاماس</h1>
    <p className="page-intro">یادداشت‌ها و مطالبی برای مطالعه، یادگیری و پژوهش.</p>
    <div className="section-rule" />
    {!page && !error && <p role="status">در حال دریافت مقاله‌ها…</p>}
    {error && <div role="alert"><p>دریافت مقاله‌ها ممکن نشد. اتصال خود را بررسی کنید.</p><button className="site-button secondary" type="button" onClick={() => setVersion(v => v + 1)}>تلاش دوباره</button></div>}
    {page && page.articles.length === 0 && <p>{offset ? "مقاله دیگری در این صفحه نیست." : "هنوز مقاله‌ای منتشر نشده است."}</p>}
    {page && page.articles.length > 0 && <div className="article-grid">{page.articles.map(article => <article className="article-item" key={article.slug}>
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
    blog.detail(slug, controller.signal).then(({ article: item }) => { setArticle(item); document.title = `${item.title} | گاماس`; }).catch((err: Error) => { if (!controller.signal.aborted) setError(err.message); });
    return () => { controller.abort(); document.title = "گاماس"; };
  }, [slug, version]);
  return <div className="site-container page-section"><Link className="text-link" to="/blog">→ بازگشت به مجله</Link>
    {!article && !error && <p role="status">در حال دریافت مقاله…</p>}
    {error && <div role="alert"><p>{error === "not_found" ? "این مقاله پیدا نشد." : "دریافت مقاله ممکن نشد."}</p>{error !== "not_found" && <button type="button" className="site-button secondary" onClick={() => setVersion(v => v + 1)}>تلاش دوباره</button>}</div>}
    {article && <article className="article-detail"><span className="article-category">{article.category || "مجله گاماس"}</span><h1 className="page-heading">{article.title}</h1><p className="page-intro">{article.excerpt}</p><div className="article-meta"><span>{article.author_name}</span><time dateTime={article.published_at}>{date(article.published_at)}</time><span>{article.reading_minutes} دقیقه مطالعه</span></div><div className="section-rule" /><div className="article-body">{article.body_text}</div></article>}
  </div>;
}
