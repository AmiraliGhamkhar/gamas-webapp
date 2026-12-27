import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";
import { channelsToHex } from "../ui/HeroField";

function visit(path: string) {
  window.history.pushState({}, "", path);
  return render(<WebApp />);
}

function stubSession() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: RequestInfo | URL) => {
      if (String(url) === "/api/v1/auth/session") {
        return Response.json({
          authenticated: false,
          user: null,
          csrf_token: "token",
          session_expired: false,
        });
      }
      return Response.json({ error: "unmapped" }, { status: 404 });
    }),
  );
}

describe("homepage study grid", () => {
  it("converts colour-token channels to hex and rejects malformed values", () => {
    expect(channelsToHex("26 14 8")).toBe("#1a0e08");
    expect(channelsToHex(" 184 64 12 ")).toBe("#b8400c");
    expect(channelsToHex("")).toBeNull();
    expect(channelsToHex("300 0 0")).toBeNull();
    expect(channelsToHex("a b c")).toBeNull();
  });

  it("falls back to the static CSS ruling when WebGL is unavailable", () => {
    stubSession();
    const { container } = visit("/");
    const field = container.querySelector(".hero-field");
    expect(field).not.toBeNull();
    expect(field?.getAttribute("aria-hidden")).toBe("true");
    expect(field?.querySelector(".hero-dot-fallback")).not.toBeNull();
    expect(field?.querySelector("canvas")).toBeNull();
  });

  it("lists the three workflow steps in order on the Persian homepage", () => {
    stubSession();
    visit("/");
    const steps = screen.getByRole("list");
    const items = within(steps).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0].textContent).toContain("ورود منبع");
    expect(items[1].textContent).toContain("ساخت جزوه");
    expect(items[2].textContent).toContain("مرور");
    expect(items[0].querySelector(".step-index")?.textContent).toBe("۰۱");
  });

  it("keeps the H1 visible and in the hero, not inside a reveal wrapper", () => {
    stubSession();
    visit("/en");
    const heading = screen.getByRole("heading", { level: 1 });
    expect(heading.closest(".hero-field")).toBeNull();
    expect(heading.textContent).toContain("booklet");
    expect(screen.getByText("From file to review, in three steps")).toBeTruthy();
  });
});
