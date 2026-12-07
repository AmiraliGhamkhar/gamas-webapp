/**
 * Web-native sharing and clipboard helpers.
 *
 * The web build shares through the browser (Web Share API / clipboard), never
 * through a messenger client's own sheet or link handler. Every helper reports
 * its outcome so the caller can show honest feedback instead of assuming.
 */

export type ShareOutcome = "shared" | "copied" | "failed";

/** Copy text to the clipboard; `false` when the browser refused. */
export async function copyText(value: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value);
      return true;
    }
  } catch {
    /* fall through to the legacy path */
  }
  try {
    const area = document.createElement("textarea");
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const done = document.execCommand("copy");
    area.remove();
    return done;
  } catch {
    return false;
  }
}

/**
 * Share a link through the browser's share sheet where available, falling
 * back to copying it to the clipboard.
 */
export async function shareLink(url: string, text?: string): Promise<ShareOutcome> {
  try {
    if (typeof navigator !== "undefined" && "share" in navigator && navigator.share) {
      await navigator.share(text ? { title: text, url } : { url });
      return "shared";
    }
  } catch (error) {
    // A user who dismissed the sheet did not fail; only abort the fallback
    // when the share itself was cancelled.
    if (error instanceof DOMException && error.name === "AbortError") return "failed";
  }
  return (await copyText(url)) ? "copied" : "failed";
}

/** Open an external reference in a new tab, web-style (http/https only). */
export function openExternal(url: string): void {
  try {
    const parsed = new URL(url, window.location.origin);
    if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return;
  } catch {
    return;
  }
  const link = document.createElement("a");
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  document.body.appendChild(link);
  link.click();
  link.remove();
}
