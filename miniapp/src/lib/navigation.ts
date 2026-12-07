/**
 * Same-window payment gateway navigation helper.
 *
 * Extracted so component tests can spy on or replace top-level gateway
 * redirects without fighting JSDOM's non-configurable `window.location`.
 */
let navigatorImpl: (url: string) => void = (url: string) => {
  const isSafeExternal = (url: string): boolean => {
    try {
      const parsed = new URL(url, window.location.origin);
      return parsed.protocol === "https:" || parsed.protocol === "http:";
    } catch {
      return false;
    }
  };
  if (isSafeExternal(url)) {
    window.location.assign(url);
  }
};

export function navigateToPaymentGateway(url: string): void {
  navigatorImpl(url);
}

/** Test-only override for `navigateToPaymentGateway`. */
export function setPaymentGatewayNavigator(fn: ((url: string) => void) | null): void {
  navigatorImpl =
    fn ??
    ((url: string) => {
      window.location.assign(url);
    });
}
