import { useCallback, useEffect, useRef, useState } from "react";

/** The non-standard `beforeinstallprompt` event (Chromium). */
export interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

export type InstallPromptState =
  /** Nothing to show (unsupported browser, already dismissed, standalone). */
  | "hidden"
  /** Chromium fired `beforeinstallprompt`: a native prompt can be offered. */
  | "prompt"
  /** iOS Safari: no programmatic prompt exists; show manual instructions. */
  | "ios"
  /** Already running installed (standalone display mode). */
  | "installed";

function safeMatchMedia(query: string): boolean {
  try {
    return (
      typeof window.matchMedia === "function" && window.matchMedia(query).matches
    );
  } catch {
    return false;
  }
}

export function isStandaloneDisplay(): boolean {
  if (typeof window === "undefined") return false;
  if (safeMatchMedia("(display-mode: standalone)")) return true;
  if (safeMatchMedia("(display-mode: fullscreen)")) return true;
  // iOS Safari exposes `navigator.standalone` instead of display-mode.
  const nav = window.navigator as Navigator & { standalone?: boolean };
  return nav.standalone === true;
}

/**
 * iOS Safari never fires `beforeinstallprompt`; installation is manual via
 * the Share sheet. iOS Chrome/Firefox/Edge wrap the same WebKit engine, so
 * they do not fire it either; only the share-sheet flow exists there.
 */
export function isIosLike(): boolean {
  if (typeof navigator === "undefined") return false;
  const ua = navigator.userAgent || "";
  const iOSDevice = /iPad|iPhone|iPod/.test(ua);
  const iPadOS =
    navigator.platform === "MacIntel" &&
    (navigator as Navigator & { maxTouchPoints?: number }).maxTouchPoints! > 1;
  return (iOSDevice || iPadOS) && !(window as { MSStream?: unknown }).MSStream;
}

export interface InstallPrompt {
  state: InstallPromptState;
  /** Fires the native prompt; resolves to the user's choice. */
  promptInstall: () => Promise<"accepted" | "dismissed" | "unavailable">;
  dismiss: () => void;
}

export function useInstallPrompt(): InstallPrompt {
  const [state, setState] = useState<InstallPromptState>(() =>
    isStandaloneDisplay() ? "installed" : "hidden",
  );
  const deferred = useRef<BeforeInstallPromptEvent | null>(null);

  useEffect(() => {
    // An already-installed standalone app never shows the prompt; later
    // `installed` transitions are handled by the event handlers themselves,
    // so this subscription stays mount-only.
    if (isStandaloneDisplay()) return undefined;
    const onBeforeInstallPrompt = (event: Event) => {
      event.preventDefault();
      deferred.current = event as BeforeInstallPromptEvent;
      setState("prompt");
    };
    const onAppInstalled = () => {
      deferred.current = null;
      setState("installed");
    };
    window.addEventListener("beforeinstallprompt", onBeforeInstallPrompt);
    window.addEventListener("appinstalled", onAppInstalled);
    if (isIosLike()) {
      setState("ios");
    }
    return () => {
      window.removeEventListener("beforeinstallprompt", onBeforeInstallPrompt);
      window.removeEventListener("appinstalled", onAppInstalled);
    };
  }, []);

  const promptInstall = useCallback(async () => {
    const event = deferred.current;
    if (!event) return "unavailable" as const;
    try {
      await event.prompt();
      const choice = await event.userChoice;
      deferred.current = null;
      setState(choice.outcome === "accepted" ? "installed" : "hidden");
      return choice.outcome;
    } catch {
      deferred.current = null;
      setState("hidden");
      return "unavailable" as const;
    }
  }, []);

  const dismiss = useCallback(() => setState("hidden"), []);

  return { state, promptInstall, dismiss };
}
