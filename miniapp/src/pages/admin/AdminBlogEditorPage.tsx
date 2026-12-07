import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { api, type AdminArticle, type AdminArticlePayload } from "../../services/api";
import { describeError, useAsync } from "../../lib/useAsync";
import { toFa } from "../../lib/format";
import { Markdown } from "../../lib/markdown";
import { Button, Chip, ScreenHeader, SectionTitle } from "../../ui/primitives";
import { ErrorState, InlineNote, ListSkeleton } from "../../ui/states";

/**
 * The article editor: Markdown body with a Persian/RTL toolbar and a live
 * preview rendered through the same allowlist renderer the public site uses,
 * so what the editor shows is exactly what readers will get — never a raw
 * HTML rendering path.
 */
export function AdminBlogEditorPage() {
  const { id } = useParams();
  const articleId = id && id !== "new" ? Number(id) : null;
  const navigate = useNavigate();
  const existing = useAsync(
    () => (articleId ? api.admin.blogGet(articleId) : Promise.resolve(null)),
    [articleId],
  );

  const [form, setForm] = useState<AdminArticlePayload>({
    title: "",
    slug: null,
    excerpt: "",
    body_text: "",
    category: "",
    tags: [],
    cover_url: null,
    seo_title: "",
    seo_description: "",
  });
  const [tagText, setTagText] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState<"save" | "publish" | "unpublish" | "archive" | "delete" | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState<AdminArticle | null>(null);
  const bodyRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    setLoaded(false);
    setCurrent(null);
  }, [articleId]);

  useEffect(() => {
    const article = existing.data?.article;
    if (!article || loaded) return;
    setForm({
      title: article.title,
      slug: article.slug,
      excerpt: article.excerpt,
      body_text: article.body_text,
      category: article.category,
      tags: article.tags,
      cover_url: article.cover_url,
      seo_title: article.seo_title,
      seo_description: article.seo_description,
    });
    setTagText(article.tags.join("، "));
    setCurrent(article);
    setLoaded(true);
  }, [existing.data, loaded]);

  const patch = (next: Partial<AdminArticlePayload>) =>
    setForm((prev) => ({ ...prev, ...next }));

  const tags = useMemo(
    () =>
      tagText
        .split(/[,،]\s*/)
        .map((tag) => tag.trim())
        .filter(Boolean)
        .slice(0, 12),
    [tagText],
  );

  /** Wrap the selection with a Markdown marker (toolbar buttons). */
  const wrap = (before: string, after = before, placeholder = "متن") => {
    const el = bodyRef.current;
    if (!el) return;
    const start = el.selectionStart;
    const end = el.selectionEnd;
    const value = form.body_text ?? "";
    const selected = value.slice(start, end) || placeholder;
    const next = `${value.slice(0, start)}${before}${selected}${after}${value.slice(end)}`;
    patch({ body_text: next });
    requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(
        start + before.length,
        start + before.length + selected.length,
      );
    });
  };

  const insertBlock = (snippet: string) => {
    const el = bodyRef.current;
    const value = form.body_text ?? "";
    const next = value ? `${value.replace(/\s*$/, "")}\n\n${snippet}\n` : `${snippet}\n`;
    patch({ body_text: next });
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(next.length, next.length);
    });
  };

  const payload = (): AdminArticlePayload => ({
    title: (form.title ?? "").trim(),
    slug: form.slug || null,
    excerpt: form.excerpt ?? "",
    body_text: form.body_text ?? "",
    category: (form.category ?? "").trim(),
    tags,
    cover_url: (form.cover_url ?? "").trim() || null,
    seo_title: form.seo_title ?? "",
    seo_description: form.seo_description ?? "",
  });

  const run = async (
    kind: typeof busy,
    fn: () => Promise<void>,
    success: string,
  ) => {
    if (busy) return;
    setBusy(kind);
    setNote(null);
    setError(null);
    try {
      await fn();
      setNote(success);
    } catch (err) {
      setError(describeError(err));
    } finally {
      setBusy(null);
    }
  };

  const save = () =>
    run(
      "save",
      async () => {
        const body = payload();
        if (articleId && current) {
          const result = await api.admin.blogUpdate(articleId, body);
          setCurrent(result.article);
        } else {
          const result = await api.admin.blogCreate(body);
          setCurrent(result.article);
          navigate(`/admin/blog/${result.article.article_id}`, { replace: true });
        }
      },
      "ذخیره شد.",
    );

  const setStatus = (action: "publish" | "unpublish" | "archive") =>
    run(
      action,
      async () => {
        // Persist current form edits before transitioning status so publishing
        // never silently publishes stale server content.
        let targetId = current?.article_id ?? articleId;
        if (!targetId) {
          const created = await api.admin.blogCreate(payload());
          setCurrent(created.article);
          setLoaded(true);
          targetId = created.article.article_id;
          navigate(`/admin/blog/${targetId}`, { replace: true });
        } else if (action === "publish") {
          const updated = await api.admin.blogUpdate(targetId, payload());
          setCurrent(updated.article);
        }
        const result = await api.admin.blogSetStatus(targetId, action);
        setCurrent(result.article);
        setLoaded(true);
      },
      action === "publish"
        ? "منتشر شد."
        : action === "unpublish"
          ? "به پیش‌نویس بازگشت."
          : "بایگانی شد.",
    );

  const remove = () => {
    const targetId = current?.article_id ?? articleId;
    if (!targetId) return;
    if (!window.confirm("مقاله برای همیشه حذف شود؟")) return;
    void run(
      "delete",
      async () => {
        await api.admin.blogDelete(targetId);
        navigate("/admin/blog", { replace: true });
      },
      "حذف شد.",
    );
  };

  if (existing.loading && articleId && !current) {
    return (
      <div className="space-y-4">
        <ScreenHeader title="بارگذاری مقاله…" />
        <ListSkeleton rows={6} />
      </div>
    );
  }
  if (existing.error && articleId && !current) {
    return <ErrorState message={existing.error} onRetry={existing.reload} />;
  }

  const status = current?.status;
  const toolbar: { label: string; title: string; onClick: () => void }[] = [
    { label: "H2", title: "عنوان", onClick: () => insertBlock("## عنوان") },
    { label: "ب", title: "تاکید", onClick: () => wrap("**") },
    { label: "I", title: "ایتالیک", onClick: () => wrap("*") },
    { label: "کد", title: "بلوک کد", onClick: () => insertBlock("```\nکد\n```") },
    { label: "لینک", title: "پیوند", onClick: () => wrap("[", "](https://example.com)", "متن پیوند") },
    { label: "تصویر", title: "تصویر", onClick: () => wrap("![", "](/covers/image.jpg)", "متن جایگزین") },
    { label: "فهرست", title: "فهرست", onClick: () => insertBlock("- نکتهٔ اول\n- نکتهٔ دوم") },
    { label: "شماره", title: "فهرست شماره‌دار", onClick: () => insertBlock("1. گام اول\n2. گام دوم") },
    { label: "نقل‌قول", title: "نقل‌قول", onClick: () => insertBlock("> متن نقل‌قول") },
    {
      label: "جدول",
      title: "جدول",
      onClick: () =>
        insertBlock("| ستون ۱ | ستون ۲ |\n| --- | --- |\n| مقدار | مقدار |"),
    },
  ];

  return (
    <div className="space-y-5">
      <ScreenHeader
        title={current ? "ویرایش مقاله" : "مقالهٔ تازه"}
        subtitle={
          status ? (
            <span className="inline-flex items-center gap-2">
              <Chip tone={status === "published" ? "ok" : "neutral"}>
                {status === "published"
                  ? "منتشرشده"
                  : status === "archived"
                    ? "بایگانی"
                    : "پیش‌نویس"}
              </Chip>
              <span dir="ltr">/{current?.slug}</span>
            </span>
          ) : (
            "پیش‌نویس ذخیره‌شده در سرور، سپس انتشار"
          )
        }
        onBack={() => navigate("/admin/blog")}
        actions={
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" disabled={!!busy} onClick={() => void save()}>
              {busy === "save" ? "در حال ذخیره…" : "ذخیرهٔ پیش‌نویس"}
            </Button>
            {status !== "published" && (
              <Button
                variant="primary"
                disabled={!!busy}
                onClick={() => void setStatus("publish")}
              >
                {busy === "publish" ? "…" : "انتشار"}
              </Button>
            )}
            {status === "published" && (
              <Button
                variant="secondary"
                disabled={!!busy}
                onClick={() => void setStatus("unpublish")}
              >
                لغو انتشار
              </Button>
            )}
            {status !== "archived" && (
              <Button
                variant="secondary"
                disabled={!!busy}
                onClick={() => void setStatus("archive")}
              >
                بایگانی
              </Button>
            )}
            {current && (
              <Button
                variant="danger"
                icon="trash"
                disabled={!!busy}
                onClick={() => void remove()}
                title="حذف — فقط مدیر ارشد"
              >
                حذف
              </Button>
            )}
          </div>
        }
      />

      {note && <InlineNote>{note}</InlineNote>}
      {error && <InlineNote>{error}</InlineNote>}

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-3">
          <Field label="عنوان">
            <input
              value={form.title ?? ""}
              onChange={(event) => patch({ title: event.target.value })}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
              placeholder="عنوان مقاله"
            />
          </Field>
          <Field label="Slug (یکتا و قابل پیش‌بینی)">
            <input
              value={form.slug ?? ""}
              onChange={(event) =>
                patch({ slug: event.target.value.trim().toLowerCase() || null })
              }
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
              placeholder="خالی بگذارید تا از عنوان ساخته شود"
              dir="ltr"
            />
          </Field>
          <Field label="خلاصه">
            <textarea
              value={form.excerpt ?? ""}
              onChange={(event) => patch({ excerpt: event.target.value })}
              rows={2}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
              placeholder="خلاصهٔ نمایش‌داده‌شده در فهرست مجله"
            />
          </Field>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <SectionTitle
                title="محتوا (Markdown)"
                hint="پشتیبانی از عنوان، فهرست، پیوند، تصویر، جدول، کد و نقل‌قول"
              />
              <Button variant="ghost" onClick={() => setPreview((value) => !value)}>
                {preview ? "ویرایش" : "پیش‌نمایش"}
              </Button>
            </div>
            {!preview && (
              <>
                <div className="flex flex-wrap gap-1 rounded-field border border-line bg-surface2 p-1.5">
                  {toolbar.map((item) => (
                    <button
                      key={item.label}
                      type="button"
                      title={item.title}
                      onClick={item.onClick}
                      className="min-h-[32px] rounded-field px-2.5 text-[11px] font-medium text-muted hover:bg-surface hover:text-text"
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
                <textarea
                  ref={bodyRef}
                  value={form.body_text ?? ""}
                  onChange={(event) => patch({ body_text: event.target.value })}
                  rows={16}
                  dir="rtl"
                  aria-label="متن مقاله"
                  className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm leading-7 focus:border-brand/50 focus:outline-none"
                  placeholder={"مقدمهٔ مقاله…\n\n## زیرعنوان\n\n- نکتهٔ اول"}
                />
              </>
            )}
            {preview && (
              <div className="min-h-[200px] rounded-card border border-line bg-surface p-4">
                <Markdown source={form.body_text ?? ""} />
              </div>
            )}
          </div>
        </div>

        <div className="space-y-3">
          <Field label="کاور (مسیر یا URL)">
            <input
              value={form.cover_url ?? ""}
              onChange={(event) => patch({ cover_url: event.target.value || null })}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
              placeholder="/covers/article.jpg"
              dir="ltr"
            />
          </Field>
          <Field label="دسته">
            <input
              value={form.category ?? ""}
              onChange={(event) => patch({ category: event.target.value })}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
              placeholder="مثلاً مطالعه"
            />
          </Field>
          <Field label="برچسب‌ها (با ویرگول)">
            <input
              value={tagText}
              onChange={(event) => setTagText(event.target.value)}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
              placeholder="یادگیری، برنامه‌ریزی"
            />
          </Field>
          <Field label="عنوان SEO">
            <input
              value={form.seo_title ?? ""}
              onChange={(event) => patch({ seo_title: event.target.value })}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
            />
          </Field>
          <Field label="توضیح متا">
            <textarea
              value={form.seo_description ?? ""}
              onChange={(event) => patch({ seo_description: event.target.value })}
              rows={2}
              className="w-full rounded-field border border-line bg-surface px-3 py-2.5 text-sm focus:border-brand/50 focus:outline-none"
            />
          </Field>
          <div className="rounded-card border border-line bg-surface2 p-3 text-[11px] leading-6 text-faint">
            خواندن زمان: حدود {toFa(toFaMinutes(form.body_text ?? ""))} دقیقه ·
            برچسب‌ها: {tags.length ? tags.join("، ") : "—"}
          </div>
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="text-[11px] font-medium text-faint">{label}</span>
      {children}
    </label>
  );
}

function toFaMinutes(body: string): number {
  const words = body.split(/\s+/).filter(Boolean).length;
  return Math.max(1, Math.ceil(words / 200));
}
