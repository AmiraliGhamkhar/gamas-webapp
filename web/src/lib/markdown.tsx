/**
 * Allowlist Markdown renderer for Persian/RTL article content.
 *
 * Security model: this module never produces an HTML string and never
 * touches `dangerouslySetInnerHTML`. Every node below is a React element, so
 * all text — including `<script>`, event-handler attributes and `javascript:`
 * URLs found inside the source — is escaped by React's own text binding and
 * is inert by construction. Links and images are additionally constrained to
 * a safe URL scheme; anything else renders as literal text.
 *
 * Supported blocks: headings, paragraphs, ordered/unordered lists, fenced
 * code blocks, block quotes, tables, horizontal rules. Inline: code spans,
 * links, images, bold, italic, strikethrough. Raw HTML is *not* parsed — it
 * displays as the text the author typed.
 */
import { Fragment, type ReactNode } from "react";

const MAX_INLINE_DEPTH = 3;

/** Only these URL shapes may become an href/src; `null` renders as text. */
export function safeUrl(raw: string): string | null {
  const url = raw.trim();
  if (!url) return null;
  if (/^https?:\/\//i.test(url) || /^mailto:/i.test(url)) return url;
  // Site-relative and anchor links cannot leave the origin or run script.
  if (url.startsWith("/") && !url.startsWith("//")) return url;
  if (url.startsWith("#")) return url;
  return null;
}

type Block =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph"; text: string }
  | { type: "code"; code: string }
  | { type: "quote"; lines: string[] }
  | { type: "list"; ordered: boolean; items: string[] }
  | { type: "table"; header: string[]; align: ("left" | "center" | "right" | null)[]; rows: string[][] }
  | { type: "hr" };

const HEADING_RE = /^(#{1,6})\s+(.*)$/;
const HR_RE = /^ {0,3}(-{3,}|\*{3,}|_{3,})\s*$/;
const UL_RE = /^[-*+]\s+(.*)$/;
const OL_RE = /^(\d{1,9})[.)]\s+(.*)$/;
const QUOTE_RE = /^>\s?(.*)$/;
const TABLE_SEP_RE = /^\s*\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?\s*$/;

function splitRow(line: string): string[] {
  let row = line.trim();
  if (row.startsWith("|")) row = row.slice(1);
  if (row.endsWith("|")) row = row.slice(0, -1);
  return row.split("|").map((cell) => cell.trim());
}

/** Parse the source into blocks; one flat pass, no HTML interpretation. */
export function parseBlocks(source: string): Block[] {
  const lines = String(source ?? "").replace(/\r\n?/g, "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }
    // Fenced code: consume verbatim until the closing fence or EOF.
    if (/^```/.test(line.trim())) {
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !/^```/.test(lines[i].trim())) {
        code.push(lines[i]);
        i += 1;
      }
      i += 1; // closing fence (or end of input)
      blocks.push({ type: "code", code: code.join("\n") });
      continue;
    }
    const heading = HEADING_RE.exec(line);
    if (heading) {
      blocks.push({
        type: "heading",
        level: Math.min(6, heading[1].length),
        text: heading[2].trim(),
      });
      i += 1;
      continue;
    }
    if (HR_RE.test(line)) {
      blocks.push({ type: "hr" });
      i += 1;
      continue;
    }
    if (QUOTE_RE.test(line)) {
      const quoted: string[] = [];
      while (i < lines.length && QUOTE_RE.test(lines[i])) {
        quoted.push(QUOTE_RE.exec(lines[i])![1]);
        i += 1;
      }
      blocks.push({ type: "quote", lines: quoted });
      continue;
    }
    const ul = UL_RE.exec(line);
    const ol = OL_RE.exec(line);
    if (ul || ol) {
      const ordered = Boolean(ol);
      const items: string[] = [];
      while (i < lines.length) {
        const nextOl = OL_RE.exec(lines[i]);
        const nextUl = UL_RE.exec(lines[i]);
        if (ordered && nextOl) items.push(nextOl[2]);
        else if (!ordered && nextUl) items.push(nextUl[1]);
        else break;
        i += 1;
      }
      blocks.push({ type: "list", ordered, items });
      continue;
    }
    // GFM table: a pipe row directly above a separator row.
    if (
      line.includes("|") &&
      i + 1 < lines.length &&
      TABLE_SEP_RE.test(lines[i + 1]) &&
      lines[i + 1].includes("-")
    ) {
      const header = splitRow(line);
      const align = splitRow(lines[i + 1]).map((cell) => {
        const left = cell.startsWith(":");
        const right = cell.endsWith(":");
        if (left && right) return "center" as const;
        if (right) return "right" as const;
        if (left) return "left" as const;
        return null;
      });
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].includes("|") && lines[i].trim()) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      blocks.push({ type: "table", header, align, rows });
      continue;
    }
    // Paragraph: consume until a blank line or the start of another block.
    const paragraph: string[] = [line.trim()];
    i += 1;
    while (i < lines.length && lines[i].trim() &&
        !HEADING_RE.test(lines[i]) && !HR_RE.test(lines[i]) &&
        !QUOTE_RE.test(lines[i]) && !UL_RE.test(lines[i]) &&
        !OL_RE.test(lines[i]) && !/^```/.test(lines[i].trim())) {
      paragraph.push(lines[i].trim());
      i += 1;
    }
    blocks.push({ type: "paragraph", text: paragraph.join(" ") });
  }
  return blocks;
}

const INLINE_SOURCE = [
  "(`[^`\\n]+`)", // code span
  "(!\\[[^\\]]*\\]\\([^)\\s]+\\))", // image
  "(\\[[^\\]]+\\]\\([^)\\s]+\\))", // link
  "(\\*\\*[^*\\n]+\\*\\*)", // bold **
  "(__[^_\\n]+__)", // bold __
  "(~~[^~\\n]+~~)", // strike
  "(\\*[^*\\s][^*\\n]*\\*)", // italic *
  "(_[^_\\s][^_\\n]*_)", // italic _
].join("|");

/** Inline source → React nodes. Unmatched text stays literal (escaped). */
export function renderInline(text: string, depth = 0): ReactNode[] {
  const nodes: ReactNode[] = [];
  if (depth > MAX_INLINE_DEPTH) return [text];
  // A fresh regex per call: recursion would otherwise clobber a shared
  // `lastIndex` and loop forever on the outer scan.
  const pattern = new RegExp(INLINE_SOURCE, "g");
  let last = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match[0].length === 0) {
      pattern.lastIndex += 1; // defensive: never spin on an empty match
      continue;
    }
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    const push = (node: ReactNode) => {
      nodes.push(<Fragment key={`i${key++}`}>{node}</Fragment>);
    };
    if (token.startsWith("`")) {
      push(<code className="rounded bg-surface2 px-1.5 py-0.5 text-[0.9em]" dir="ltr">{token.slice(1, -1)}</code>);
    } else if (token.startsWith("![")) {
      const split = token.indexOf("](");
      const alt = split >= 2 ? token.slice(2, split) : "";
      const href = split >= 2 ? safeUrl(token.slice(split + 2, -1)) : null;
      push(
        href && !href.startsWith("mailto:") ? (
          <img src={href} alt={alt} loading="lazy" className="my-2 max-w-full rounded-field" />
        ) : (
          token
        ),
      );
    } else if (token.startsWith("[")) {
      const split = token.indexOf("](");
      const label = split >= 1 ? token.slice(1, split) : "";
      const href = split >= 1 ? safeUrl(token.slice(split + 2, -1)) : null;
      push(
        href ? (
          <a href={href} target="_blank" rel="noopener noreferrer nofollow">
            {renderInline(label, depth + 1)}
          </a>
        ) : (
          token
        ),
      );
    } else if (token.startsWith("**") || token.startsWith("__")) {
      push(<strong>{renderInline(token.slice(2, -2), depth + 1)}</strong>);
    } else if (token.startsWith("~~")) {
      push(<s>{renderInline(token.slice(2, -2), depth + 1)}</s>);
    } else {
      push(<em>{renderInline(token.slice(1, -1), depth + 1)}</em>);
    }
    last = match.index + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function renderBlock(block: Block, key: number): ReactNode {
  switch (block.type) {
    case "heading": {
      const content = renderInline(block.text);
      const className = "mt-6 mb-3 font-bold text-text";
      if (block.level <= 2) return <h2 key={key} className={`${className} text-xl leading-8`}>{content}</h2>;
      if (block.level === 3) return <h3 key={key} className={`${className} text-lg leading-7`}>{content}</h3>;
      return <h4 key={key} className={`${className} text-base leading-7`}>{content}</h4>;
    }
    case "paragraph":
      return (
        <p key={key} className="my-3 leading-8 text-text">
          {renderInline(block.text)}
        </p>
      );
    case "code":
      return (
        <pre
          key={key}
          dir="ltr"
          className="my-4 overflow-x-auto rounded-field border border-line bg-surface2 p-4 text-left text-[13px] leading-6"
        >
          <code>{block.code}</code>
        </pre>
      );
    case "quote":
      return (
        <blockquote
          key={key}
          className="my-4 border-r-4 border-brand/60 bg-surface2 px-4 py-2 text-muted leading-8"
        >
          {block.lines.map((line, index) => (
            <p key={index} className="my-1">{renderInline(line)}</p>
          ))}
        </blockquote>
      );
    case "list": {
      const items = block.items.map((item, index) => (
        <li key={index} className="leading-8">{renderInline(item)}</li>
      ));
      return block.ordered ? (
        <ol key={key} className="my-3 list-decimal space-y-1 ps-6 marker:font-semibold">{items}</ol>
      ) : (
        <ul key={key} className="my-3 list-disc space-y-1 ps-6 marker:font-semibold">{items}</ul>
      );
    }
    case "table":
      return (
        <div key={key} className="my-4 overflow-x-auto">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr>
                {block.header.map((cell, index) => (
                  <th
                    key={index}
                    className="border border-line bg-surface2 px-3 py-2 text-start font-semibold"
                    style={{ textAlign: block.align[index] ?? "start" }}
                  >
                    {renderInline(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, rowIndex) => (
                <tr key={rowIndex}>
                  {row.map((cell, cellIndex) => (
                    <td
                      key={cellIndex}
                      className="border border-line px-3 py-2 align-top"
                      style={{ textAlign: block.align[cellIndex] ?? "start" }}
                    >
                      {renderInline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
    case "hr":
      return <hr key={key} className="my-6 border-line" />;
  }
}

/** Render article Markdown as React elements (never an HTML string). */
export function Markdown({
  source,
  className = "",
}: {
  source: string;
  className?: string;
}) {
  const blocks = parseBlocks(source);
  return (
    <div className={`article-markdown ${className}`}>
      {blocks.map((block, index) => renderBlock(block, index))}
    </div>
  );
}
