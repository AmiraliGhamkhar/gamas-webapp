/**
 * Service worker registration and update lifecycle.
 *
 * The worker (public/sw.js) is only registered in production builds, at the
 * root scope, and only after the page is interactive. A new build shows up
 * as a waiting worker; `onUpdateReady` fires so the UI can offer the user an
 * explicit "update now" action instead of silently yanking the app from
 * under an open tab. `requestServiceWorkerUpdate` then posts SKIP_WAITING
 * and reloads once the new worker takes control.
 *
 * Nothing here talks to the network and nothing touches storage; the worst
 * failure mode is "no offline support", never a broken page.
 */
export interface RegisterServiceWorkerOptions {
  /** Register even outside production (used by tests and previews). */
  force?: boolean;
  swUrl?: string;
  scope?: string;
  onUpdateReady?: () => void;
}

let lastRegistration: ServiceWorkerRegistration | null = null;
let pendingRegistration: Promise<ServiceWorkerRegistration | null> | null = null;
let reloadArmed = false;
let updateFoundListener: (() => void) | null = null;
let updateFoundRegistration: ServiceWorkerRegistration | null = null;
let controllerChangeListener: (() => void) | null = null;
/** Installing workers we already attached a statechange watcher to. */
const watchedInstalling = new WeakSet<ServiceWorker>();

function reportUpdateReady(options: RegisterServiceWorkerOptions): void {
  options.onUpdateReady?.();
}

export async function registerServiceWorker(
  options: RegisterServiceWorkerOptions = {},
): Promise<ServiceWorkerRegistration | null> {
  if (!options.force && !import.meta.env.PROD) return null;
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
    return null;
  }
  // Idempotent: one registration per page. Repeat calls (strict mode
  // double-effects, HMR, route re-entry) join the in-flight or finished
  // attempt instead of stacking duplicate update watchers.
  if (pendingRegistration) return pendingRegistration;
  const swUrl = options.swUrl ?? "/sw.js";
  const scope = options.scope ?? "/";
  pendingRegistration = (async () => {
    try {
      const registration = await navigator.serviceWorker.register(swUrl, { scope });
      lastRegistration = registration;

      const watchInstalling = (installing: ServiceWorker | null): void => {
        if (!installing || watchedInstalling.has(installing)) return;
        watchedInstalling.add(installing);
        installing.addEventListener("statechange", () => {
          if (
            installing.state === "installed" &&
            navigator.serviceWorker.controller
          ) {
            reportUpdateReady(options);
          }
        });
      };

      updateFoundListener = () => watchInstalling(registration.installing);
      updateFoundRegistration = registration;
      registration.addEventListener("updatefound", updateFoundListener);
      watchInstalling(registration.installing);

      // A worker may already be waiting from a previous page load.
      if (registration.waiting && navigator.serviceWorker.controller) {
        reportUpdateReady(options);
      }
      return registration;
    } catch (error) {
      // Registration must never break the app (private mode, blocked
      // storage…); the cost is only "no offline support", so warn and move on.
      console.warn("[gamas] service worker registration failed; continuing without offline support.", error);
      return null;
    }
  })();
  return pendingRegistration;
}

/**
 * Drop all module state and remove the listeners this module installed.
 * Used by tests and hot reloads so a fresh call starts from a clean slate.
 */
export function teardownServiceWorkerRegistration(): void {
  if (
    updateFoundRegistration &&
    updateFoundListener &&
    typeof updateFoundRegistration.removeEventListener === "function"
  ) {
    updateFoundRegistration.removeEventListener("updatefound", updateFoundListener);
  }
  updateFoundRegistration = null;
  updateFoundListener = null;
  if (
    controllerChangeListener &&
    typeof navigator !== "undefined" &&
    "serviceWorker" in navigator &&
    typeof navigator.serviceWorker.removeEventListener === "function"
  ) {
    navigator.serviceWorker.removeEventListener("controllerchange", controllerChangeListener);
  }
  controllerChangeListener = null;
  lastRegistration = null;
  pendingRegistration = null;
  reloadArmed = false;
}

/** Ask the waiting worker to take over and reload once it controls the page. */
export function requestServiceWorkerUpdate(): void {
  const registration = lastRegistration;
  if (!registration?.waiting) return;
  if (
    typeof navigator !== "undefined" &&
    "serviceWorker" in navigator &&
    !reloadArmed
  ) {
    reloadArmed = true;
    controllerChangeListener = () => {
      try {
        window.location.reload();
      } catch (error) {
        /* jsdom / odd embeddings: the next navigation picks the new build up */
        console.warn("[gamas] reload after service worker takeover failed.", error);
      }
    };
    navigator.serviceWorker.addEventListener(
      "controllerchange",
      controllerChangeListener,
      { once: true },
    );
  }
  registration.waiting.postMessage({ type: "SKIP_WAITING" });
}
