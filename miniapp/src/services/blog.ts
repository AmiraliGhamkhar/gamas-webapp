import { ApiError, apiClient } from "./apiClient";
import type { BlogTaxonomy } from "./contracts";

export interface ArticleSummary {
  slug: string;
  title: string;
  excerpt: string;
  category: string;
  tags: string[];
  author_name: string;
  published_at: string;
  reading_minutes: number;
  cover_url: string | null;
  seo_title: string;
  seo_description: string;
  updated_at: string;
}
export interface Article extends ArticleSummary {
  body_text: string;
  /** Server-declared rendering mode; absent on legacy payloads (plain text). */
  body_format?: "plain" | "markdown";
}
export interface BlogPage { articles: ArticleSummary[]; total: number; limit: number; offset: number; }

function isSummary(value: unknown): value is ArticleSummary {
  if (!value || typeof value !== "object") return false;
  const article = value as Record<string, unknown>;
  return typeof article.slug === "string" && typeof article.title === "string" &&
    typeof article.excerpt === "string" && typeof article.category === "string" &&
    typeof article.author_name === "string" && typeof article.published_at === "string" &&
    typeof article.reading_minutes === "number" && Array.isArray(article.tags);
}

export interface BlogFilter {
  category?: string | null;
  tag?: string | null;
}

function filterQuery(filter?: BlogFilter): string {
  const params = new URLSearchParams();
  if (filter?.category) params.set("category", filter.category);
  if (filter?.tag) params.set("tag", filter.tag);
  const query = params.toString();
  return query ? `&${query}` : "";
}

export const blog = {
  async list(offset: number, signal: AbortSignal, filter?: BlogFilter): Promise<BlogPage> {
    const result = await apiClient.json<BlogPage>(
      `/api/v1/blog?limit=9&offset=${offset}${filterQuery(filter)}`,
      { signal },
    );
    if (!result || !Array.isArray(result.articles) || !result.articles.every(isSummary) ||
        !Number.isInteger(result.total) || !Number.isInteger(result.offset) ||
        !Number.isInteger(result.limit) || result.limit < 1) throw new ApiError("invalid_response");
    return result;
  },
  async detail(slug: string, signal: AbortSignal): Promise<{ article: Article }> {
    const result = await apiClient.json<{ article: Article }>(`/api/v1/blog/${encodeURIComponent(slug)}`, { signal });
    if (!result || !isSummary(result.article) || typeof result.article.body_text !== "string") throw new ApiError("invalid_response");
    return result;
  },
  /** Published-only categories and tags; never leaks draft taxonomy. */
  async taxonomy(signal: AbortSignal): Promise<BlogTaxonomy> {
    const result = await apiClient.json<BlogTaxonomy>("/api/v1/blog/taxonomy", { signal });
    if (!result || !Array.isArray(result.categories) || !Array.isArray(result.tags)) {
      throw new ApiError("invalid_response");
    }
    return result;
  },
};
