import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Markdown, parseBlocks, safeUrl } from "../lib/markdown";

/**
 * The article renderer is the XSS boundary for stored content: whatever an
 * editor (or an attacker with editor access) put in the body must come out
 * as inert text or as an allowlisted node — never as executable HTML.
 */
describe("safe markdown renderer", () => {
  it("renders the supported block structures", () => {
    const source = [
      "## زیرعنوان",
      "",
      "مقدمه با **تاکید** و `کد`.",
      "",
      "- نکتهٔ اول",
      "- نکتهٔ دوم",
      "",
      "1. گام اول",
      "2. گام دوم",
      "",
      "> نقل‌قول مهم",
      "",
      "```python",
      "print('hi')",
      "```",
      "",
      "| ستون ۱ | ستون ۲ |",
      "| --- | --- |",
      "| الف | ب |",
      "",
      "---",
    ].join("\n");
    render(<Markdown source={source} />);
    expect(screen.getByRole("heading", { level: 2 }).textContent).toBe("زیرعنوان");
    expect(screen.getByText("نکتهٔ اول")).toBeTruthy();
    expect(screen.getByText("گام اول")).toBeTruthy();
    expect(screen.getByText("نقل‌قول مهم").tagName).toBe("P");
    expect(screen.getByText("print('hi')").tagName).toBe("CODE");
    expect(screen.getByRole("table")).toBeTruthy();
    expect(screen.getByText("ب")).toBeTruthy();
    expect(document.querySelector("hr")).toBeTruthy();
    expect(screen.getByText("تاکید").tagName).toBe("STRONG");
  });

  it("keeps raw HTML inert: tags are text, scripts never become elements", () => {
    const payload =
      "<script>alert('xss')</script><img src=x onerror=alert(1)><b>بولد</b>";
    const { container } = render(<Markdown source={payload} />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
    // The payload is visible as the literal text the author typed.
    expect(container.textContent).toContain("<script>alert('xss')</script>");
    expect(container.textContent).toContain("onerror=alert(1)");
  });

  it("neutralizes javascript: and data: URLs in links and images", () => {
    const { container } = render(
      <Markdown source={"[کلیک](javascript:alert(1)) ![x](data:text/html,<script>)"} />,
    );
    expect(container.querySelector("a")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("javascript:alert(1)");
  });

  it("renders http(s), mailto, relative and anchor links with safe rel", () => {
    const { container } = render(
      <Markdown
        source={
          "[سایت](https://example.com) [پست](mailto:a@b.co) [داخلی](/blog/x) [لینک](#top)"
        }
      />,
    );
    const anchors = Array.from(container.querySelectorAll("a"));
    expect(anchors.map((a) => a.getAttribute("href"))).toEqual([
      "https://example.com",
      "mailto:a@b.co",
      "/blog/x",
      "#top",
    ]);
    for (const anchor of anchors) {
      expect(anchor.getAttribute("rel")).toContain("noopener");
      expect(anchor.getAttribute("rel")).toContain("noreferrer");
    }
  });

  it("never emits an html string for a hostile heading", () => {
    const { container } = render(
      <Markdown source={"## <img src=x onerror=alert(1)> عنوان"} />,
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("heading", { level: 2 }).textContent).toContain(
      "<img src=x onerror=alert(1)>",
    );
  });

  it("parses an unterminated code fence without losing the document", () => {
    const blocks = parseBlocks("متن\n\n```\nبدون بسته شدن");
    expect(blocks.map((block) => block.type)).toEqual(["paragraph", "code"]);
    const { container } = render(<Markdown source={"متن\n\n```\nبدون بسته شدن"} />);
    expect(container.textContent).toContain("بدون بسته شدن");
  });

  it("classifies url shapes", () => {
    expect(safeUrl("https://x.dev/a")).toBe("https://x.dev/a");
    expect(safeUrl("http://x.dev")).toBe("http://x.dev");
    expect(safeUrl("mailto:a@b.co")).toBe("mailto:a@b.co");
    expect(safeUrl("/covers/1.jpg")).toBe("/covers/1.jpg");
    expect(safeUrl("#sec")).toBe("#sec");
    expect(safeUrl("javascript:alert(1)")).toBeNull();
    expect(safeUrl("data:text/html,x")).toBeNull();
    expect(safeUrl("//evil.example")).toBeNull();
  });
});
