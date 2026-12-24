import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ProviderStatusSection } from "../pages/admin/ProviderStatusSection";
import type { AdminProviders } from "../services/contracts";

const PROVIDERS: AdminProviders = {
  llm: {
    mode: "explicit",
    primary: "openai_compatible",
    fallback: ["gemini"],
    order: ["openai_compatible", "gemini"],
    problems: [],
    providers: [
      { slug: "gemini", label: "Gemini", selected: true, position: 2, configured: true,
        model: "gemini-3.5-flash-lite", host: "generativelanguage.googleapis.com",
        credential_configured: true },
      { slug: "avalai", label: "AvalAI", selected: false, position: null, configured: false,
        model: "", host: "", credential_configured: false },
      { slug: "openai_compatible", label: "OpenAI-compatible", selected: true, position: 1,
        configured: true, model: "qwen3", host: "localhost", credential_configured: false },
    ],
  },
  asr: {
    mode: "explicit",
    primary: "deepgram",
    fallback: ["speechmatics"],
    order: ["deepgram", "speechmatics"],
    external_transfer_allowed: true,
    consent_required: true,
    providers: [
      { name: "tinyasr", external: false, selected: false, position: null,
        credentials_configured: true, model: "tinyasr", languages: ["en", "fa"],
        timeout_seconds: 1800, max_upload_bytes: 524288000, problems: [], health: null },
      { name: "deepgram", external: true, selected: true, position: 1,
        credentials_configured: true, model: "nova-3", languages: ["en", "fa"],
        timeout_seconds: 600, max_upload_bytes: 524288000, problems: [],
        health: { healthy: true, consecutive_failures: 0, last_error_at: null, last_error_code: null } },
      { name: "speechmatics", external: true, selected: true, position: 2,
        credentials_configured: false, model: "enhanced", languages: ["en", "fa"],
        timeout_seconds: 1800, max_upload_bytes: 524288000, problems: ["missing_credentials"],
        health: null },
    ],
  },
};

describe("ProviderStatusSection", () => {
  it("lists providers in attempt order with their state and no secrets", () => {
    render(<ProviderStatusSection providers={PROVIDERS} />);
    const region = screen.getByRole("region", { name: "ارائه‌دهندگان" });
    expect(within(region).getByText("OpenAI-compatible")).toBeTruthy();
    expect(within(region).getByText("qwen3 @ localhost")).toBeTruthy();
    expect(within(region).getAllByText("انتخاب صریح", { exact: false }).length).toBe(2);
    expect(within(region).getByText("کلید تنظیم نشده")).toBeTruthy();
    const items = within(region).getAllByRole("listitem");
    expect(items[0].textContent).toContain("OpenAI-compatible");
    expect(region.textContent).not.toMatch(/api_key|Bearer/i);
  });
});
