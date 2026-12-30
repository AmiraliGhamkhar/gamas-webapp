/**
 * Same-window payment gateway navigation helper.
 *
 * Extracted so component tests can spy on or replace top-level gateway
 * redirects without fighting JSDOM's non-configurable `window.location`.
 */
function defaultNavigate(url: string): void {
  try {
    const parsed = new URL(url, window.location.origin);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") {
      window.location.assign(url);
    }
  } catch {
    // Refuse malformed URLs silently.
  }
}

let navigatorImpl: (url: string) => void = defaultNavigate;

export function navigateToPaymentGateway(url: string): void {
  navigatorImpl(url);
}

/** Test-only override for `navigateToPaymentGateway`. */
export function setPaymentGatewayNavigator(fn: ((url: string) => void) | null): void {
  navigatorImpl = fn ?? defaultNavigate;
}
