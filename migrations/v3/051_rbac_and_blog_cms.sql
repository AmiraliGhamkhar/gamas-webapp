-- Role-based access control (User / Admin / Super Admin) and the blog CMS
-- lifecycle. Roles live on internal_users keyed by the legacy ownership id
-- that both web sessions and Telegram initData resolve to, so an authorized
-- administrator is a database fact instead of a hidden button. Existing
-- ADMIN_IDS membership keeps working: web_rbac treats it as super_admin.
ALTER TABLE internal_users ADD COLUMN role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user','admin','super_admin'));

-- Blog articles gain the full editorial lifecycle (draft / published /
-- archived), a body format marker so the client renders Markdown through its
-- safe renderer while legacy plain-text rows keep their exact rendering, and
-- an author reference for attribution. SQLite cannot alter a CHECK constraint
-- in place, so the table is rebuilt preserving every id and row.
PRAGMA foreign_keys=OFF;
BEGIN IMMEDIATE;
DROP TABLE IF EXISTS blog_articles_rebuild;
CREATE TABLE blog_articles_rebuild (
    article_id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body_text TEXT NOT NULL,
    body_format TEXT NOT NULL DEFAULT 'markdown' CHECK (body_format IN ('plain','markdown')),
    excerpt TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    tags_json TEXT NOT NULL DEFAULT '[]',
    cover_url TEXT,
    reading_minutes INTEGER NOT NULL DEFAULT 1 CHECK (reading_minutes > 0),
    seo_title TEXT NOT NULL DEFAULT '',
    seo_description TEXT NOT NULL DEFAULT '',
    author_name TEXT NOT NULL DEFAULT '',
    author_user_id INTEGER,
    status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','archived')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    published_at TEXT,
    CHECK (status != 'published' OR published_at IS NOT NULL)
);
INSERT INTO blog_articles_rebuild
    (article_id, slug, title, body_text, body_format, excerpt, category,
     tags_json, cover_url, reading_minutes, seo_title, seo_description,
     author_name, author_user_id, status, created_at, updated_at, published_at)
    SELECT article_id, slug, title, body_text, 'plain', excerpt, category,
           tags_json, cover_url, reading_minutes, seo_title, seo_description,
           author_name, NULL, status, created_at, updated_at, published_at
    FROM blog_articles;
DROP TABLE blog_articles;
ALTER TABLE blog_articles_rebuild RENAME TO blog_articles;
CREATE INDEX IF NOT EXISTS idx_blog_publication
    ON blog_articles(status, published_at DESC, article_id DESC);
CREATE INDEX IF NOT EXISTS idx_blog_category ON blog_articles(category);
COMMIT;
PRAGMA foreign_keys=ON;
