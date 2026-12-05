-- Blog content is plain text. Publishing is not exposed as an API until
-- independent web authentication and role-based authorization are available.
CREATE TABLE IF NOT EXISTS blog_articles (
    article_id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body_text TEXT NOT NULL,
    excerpt TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    cover_url TEXT,
    reading_minutes INTEGER NOT NULL DEFAULT 1 CHECK (reading_minutes > 0),
    seo_title TEXT NOT NULL DEFAULT '',
    seo_description TEXT NOT NULL DEFAULT '',
    author_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT,
    CHECK (status != 'published' OR published_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_blog_publication
ON blog_articles(status, published_at DESC, article_id DESC);
