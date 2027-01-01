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
    } else {
      console.warn(`[gamas] refused non-HTTP payment gateway URL: ${parsed.protocol}`);
    }
  } catch (error) {
    // Refuse malformed URLs, but leave a trace for diagnosis.
    console.warn("[gamas] refused malformed payment gateway URL.", error);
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
