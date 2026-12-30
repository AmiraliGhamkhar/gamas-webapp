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
let reloadArmed = false;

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
  const swUrl = options.swUrl ?? "/sw.js";
  const scope = options.scope ?? "/";
  try {
    const registration = await navigator.serviceWorker.register(swUrl, { scope });
    lastRegistration = registration;

    const watchInstalling = (installing: ServiceWorker | null): void => {
      if (!installing) return;
      installing.addEventListener("statechange", () => {
        if (
          installing.state === "installed" &&
          navigator.serviceWorker.controller
        ) {
          reportUpdateReady(options);
        }
      });
    };

    registration.addEventListener("updatefound", () => {
      watchInstalling(registration.installing);
    });
    watchInstalling(registration.installing);

    // A worker may already be waiting from a previous page load.
    if (registration.waiting && navigator.serviceWorker.controller) {
      reportUpdateReady(options);
    }
    return registration;
  } catch {
    // Registration must never break the app (private mode, blocked storage…).
    return null;
  }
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
    navigator.serviceWorker.addEventListener(
      "controllerchange",
      () => {
        try {
          window.location.reload();
        } catch {
          /* jsdom / odd embeddings: the next navigation picks the new build up */
        }
      },
      { once: true },
    );
  }
  registration.waiting.postMessage({ type: "SKIP_WAITING" });
}
