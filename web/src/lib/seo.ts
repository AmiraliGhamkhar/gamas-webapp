/**
 * Per-page document metadata for the public site.
 *
 * A single-page app has one HTML shell, so article SEO (title, description,
 * Open Graph tags) is applied when a route mounts and restored when it
 * unmounts. Only `<meta>`/`<title>` are touched — never scripts or links.
 */
import { useEffect } from "react";

export interface SeoMeta {
  title: string;
  description?: string;
  image?: string | null;
  /** Canonical path (e.g. `/blog/my-slug`); ignored when empty. */
  path?: string;
}

const DEFAULT_DESCRIPTION = "گاماس، فضایی برای یادگیری و مطالعه آگاهانه.";

function upsertMeta(name: string, content: string): HTMLMetaElement {
  let tag = document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`);
  if (!tag) {
    tag = document.createElement("meta");
    tag.setAttribute("name", name);
    document.head.appendChild(tag);
  }
  tag.setAttribute("content", content);
  return tag;
}

function upsertProperty(name: string, content: string): HTMLMetaElement {
  let tag = document.querySelector<HTMLMetaElement>(`meta[property="${name}"]`);
  if (!tag) {
    tag = document.createElement("meta");
    tag.setAttribute("property", name);
    document.head.appendChild(tag);
  }
  tag.setAttribute("content", content);
  return tag;
}

/** Apply `meta` for the lifetime of the calling component. */
export function useSeo(meta: SeoMeta): void {
  const { title, description, image, path } = meta;
  useEffect(() => {
    const previousTitle = document.title;
    document.title = title;
    const created: HTMLMetaElement[] = [];
    const remember = (tag: HTMLMetaElement) => {
      if (!tag.dataset.seoManaged) {
        tag.dataset.seoManaged = "1";
        created.push(tag);
      }
    };
    const descriptionTag = upsertMeta(
      "description",
      description?.trim() || DEFAULT_DESCRIPTION,
    );
    remember(descriptionTag);
    const ogTitle = upsertProperty("og:title", title);
    remember(ogTitle);
    const ogDescription = upsertProperty(
      "og:description",
      description?.trim() || DEFAULT_DESCRIPTION,
    );
    remember(ogDescription);
    if (image) {
      remember(upsertProperty("og:image", image));
    }
    if (path) {
      remember(upsertProperty("og:url", new URL(path, window.location.origin).href));
    }
    return () => {
      document.title = previousTitle;
      for (const tag of created) tag.remove();
    };
  }, [title, description, image, path]);
}
