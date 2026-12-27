import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { MockupLanding } from "../mockup/MockupLanding";
import { MockupWorkspace } from "../mockup/MockupWorkspace";
import { MockupBooklet } from "../mockup/MockupBooklet";

/**
 * The redesign mockup ("جزوهٔ چاپی") — structural checks plus the colour
 * contract the new world promises. These run without a browser, so they
 * guard the markup and the palette, not the pixels.
 */

function renderAt(node: React.ReactElement, path: string) {
  return render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>);
}

describe("redesign mockup — landing", () => {
  it("leads with the promise and a real booklet page, not a picture of one", () => {
    renderAt(<MockupLanding />, "/mockup");
    expect(
      screen.getByRole("heading", { level: 1, name: /میانبر تو به هر جزوه‌ای/ }),
    ).toBeTruthy();
    // The specimen is a real page of a booklet: numbered claims with citations.
    expect(screen.getAllByText(/منبع: ص/).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/نمونهٔ نمایشی/)).toBeTruthy();
  });

  it("offers both the primary action and a route to the sample booklet", () => {
    renderAt(<MockupLanding />, "/mockup");
    expect(screen.getByRole("link", { name: /شروع رایگان/ })).toBeTruthy();
    expect(screen.getByRole("link", { name: /یک نمونهٔ واقعی ببین/ })).toBeTruthy();
  });

  it("states the privacy promise plainly", () => {
    renderAt(<MockupLanding />, "/mockup");
    expect(screen.getByText(/فایل صدا از دستگاه بیرون نمی‌رود/)).toBeTruthy();
  });
});

describe("redesign mockup — workspace", () => {
  it("numbers every unit of work and cites its source at the end of the line", () => {
    renderAt(<MockupWorkspace />, "/mockup/workspace");
    const lines = document.querySelectorAll(".mp-line");
    expect(lines.length).toBeGreaterThanOrEqual(8);
    // Every line carries a number in the margin.
    for (const line of lines) {
      const no = line.querySelector(".no");
      expect(no?.textContent?.trim()).toBeTruthy();
    }
    expect(screen.getByText("منبع: ص ۱ تا ۱۸")).toBeTruthy();
  });

  it("keeps the credit figure, the running job and the primary action on screen", () => {
    renderAt(<MockupWorkspace />, "/mockup/workspace");
    expect(screen.getAllByText("۱٬۲۴۰").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/در حال ساخت/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "افزودن منبع" })).toBeTruthy();
  });

  it("groups the roster into the three real product areas", () => {
    renderAt(<MockupWorkspace />, "/mockup/workspace");
    expect(screen.getByRole("heading", { name: "منابع" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "جزوه‌ها" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "مرور" })).toBeTruthy();
  });
});

describe("redesign mockup — booklet", () => {
  it("cites every claim to a source page", () => {
    renderAt(<MockupBooklet />, "/mockup/booklet");
    const claims = document.querySelectorAll(".mp-claim");
    expect(claims.length).toBeGreaterThanOrEqual(5);
    for (const claim of claims) {
      expect(claim.querySelector(".mp-cite")?.textContent).toMatch(/منبع:/);
    }
  });

  it("prints the source list at the head of the sheet", () => {
    renderAt(<MockupBooklet />, "/mockup/booklet");
    const heading = screen.getByRole("heading", { name: "منابع این جزوه" });
    const group = heading.closest(".mp-group");
    expect(group).toBeTruthy();
    expect(within(group as HTMLElement).getByText("چرخهٔ قلب.pdf")).toBeTruthy();
  });

  it("keeps the download actions and the privacy note reachable", () => {
    renderAt(<MockupBooklet />, "/mockup/booklet");
    expect(screen.getByRole("button", { name: "دانلود PDF" })).toBeTruthy();
    expect(screen.getByText(/رونویسی صوت در مرورگر انجام می‌شود/)).toBeTruthy();
  });

  it("answers the download with a real state instead of a dead button", async () => {
    renderAt(<MockupBooklet />, "/mockup/booklet");
    const button = screen.getByRole("button", { name: "دانلود PDF" });
    fireEvent.click(button);
    expect(await screen.findByRole("button", { name: /در حال آماده‌سازی/ })).toBeTruthy();
    expect(await screen.findByText(/نسخهٔ چاپی با ۳۱ ارجاع آماده شد/)).toBeTruthy();
  });
});

describe("redesign mockup — one primary action per sheet", () => {
  // The action moves between the title block (narrow sheet) and the colophon
  // (wide sheet). Exactly one copy may exist at a time, or the screen reader
  // hears two buttons with the same name.
  it("renders a single 'افزودن منبع' action in the workspace", () => {
    renderAt(<MockupWorkspace />, "/mockup/workspace");
    expect(screen.getAllByRole("link", { name: "افزودن منبع" })).toHaveLength(1);
  });

  it("renders a single 'دانلود PDF' action in the booklet", () => {
    renderAt(<MockupBooklet />, "/mockup/booklet");
    expect(screen.getAllByRole("button", { name: "دانلود PDF" })).toHaveLength(1);
  });
});

describe("redesign mockup — palette contract", () => {
  const PAPER = "#ffffff";

  function luminance(hex: string): number {
    const value = hex.replace("#", "");
    const channels = [0, 2, 4].map((offset) => {
      const part = parseInt(value.slice(offset, offset + 2), 16) / 255;
      return part <= 0.03928 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
  }

  function contrast(foreground: string, background: string): number {
    const a = luminance(foreground);
    const b = luminance(background);
    const light = Math.max(a, b);
    const dark = Math.min(a, b);
    return (light + 0.05) / (dark + 0.05);
  }

  it("keeps every text plate at or above 4.5:1 on paper", () => {
    // The two print plates and the two greys that carry body copy.
    expect(contrast("#16202e", PAPER)).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#515c6b", PAPER)).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#6f7784", PAPER)).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#c8342a", PAPER)).toBeGreaterThanOrEqual(4.5);
    expect(contrast("#12603d", PAPER)).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps the ink and the ruling plate apart on paper", () => {
    expect(contrast("#16202e", "#c8342a")).toBeGreaterThan(3);
  });
});
