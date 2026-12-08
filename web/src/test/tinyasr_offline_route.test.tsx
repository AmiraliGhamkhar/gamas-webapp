import { IDBFactory } from "fake-indexeddb";
import { render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { WebApp } from "../app/WebApp";

it("keeps the local transcription route accessible after offline auth restoration fails", async () => {
  window.history.pushState({}, "", "/app/tinyasr");
  vi.stubGlobal("navigator", { onLine: false, userAgent: "test browser", hardwareConcurrency: 2, mediaDevices: undefined, storage: undefined });
  vi.stubGlobal("indexedDB", new IDBFactory());
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
  render(<WebApp />);
  expect(await screen.findByText("تشخیص گفتار محلی")).toBeTruthy();
  await screen.findByText(/آفلاین هستید/);
  expect(window.location.pathname).toBe("/transcribe");
});

afterEach(() => vi.unstubAllGlobals());
