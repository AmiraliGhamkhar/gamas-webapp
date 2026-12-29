import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryProps {
  children: ReactNode;
  /** Optional custom fallback; defaults to the Gamas Persian recovery panel. */
  fallback?: (error: Error, reset: () => void) => ReactNode;
  /** Scope label for compact in-layout fallbacks vs full-viewport crashes. */
  scope?: "app" | "route";
}

interface ErrorBoundaryState {
  error: Error | null;
}

function isChunkLoadFailure(error: Error): boolean {
  const msg = `${error.name} ${error.message}`.toLowerCase();
  return (
    msg.includes("dynamically imported module") ||
    msg.includes("loading chunk") ||
    msg.includes("chunkloaderror") ||
    msg.includes("failed to fetch dynamically imported") ||
    msg.includes("importing a module script failed")
  );
}

/**
 * Catches render errors and failed lazy-route chunk loads (common right after a
 * deploy replaces hashed Vite assets) so the SPA recovers cleanly instead of
 * crashing to a blank screen.
 */
export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo): void {
    // Error details stay out of console.log in production; state drives the UI.
  }

  private readonly reset = (): void => {
    this.setState({ error: null });
  };

  private readonly reloadPage = (): void => {
    if (typeof window !== "undefined") {
      window.location.reload();
    }
  };

  render(): ReactNode {
    const { error } = this.state;
    if (!error) return this.props.children;
    if (this.props.fallback) {
      return this.props.fallback(error, this.reset);
    }

    const chunkError = isChunkLoadFailure(error);
    const fullScreen = this.props.scope !== "route";

    return (
      <div
        role="alert"
        dir="rtl"
        className={
          fullScreen
            ? "min-h-screen bg-bg text-text flex items-center justify-center p-6"
            : "my-8 mx-auto max-w-xl p-6"
        }
      >
        <div className="w-full max-w-md rounded-card border border-line2 bg-surface p-6 shadow-paper space-y-4">
          <div className="space-y-1.5">
            <h1 className="text-lg font-bold text-text">
              {chunkError ? "نسخهٔ تازهٔ گاماس آماده است" : "خطایی در نمایش این صفحه رخ داد"}
            </h1>
            <p className="text-sm leading-6 text-muted">
              {chunkError
                ? "فایل‌های این بخش به‌روزرسانی شده یا اتصال موقتاً قطع شده است. با بارگذاری دوباره، صفحه بدون از دست رفتن نشست شما باز می‌شود."
                : "بخشی از این صفحه هنگام رندر با خطای غیرمنتظره روبه‌رو شد. می‌توانید دوباره تلاش کنید یا صفحه را تازه کنید."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5 pt-1">
            <button
              type="button"
              onClick={this.reloadPage}
              className="rounded-field bg-primary px-4 py-2 text-sm font-medium text-onPrimary transition hover:bg-primaryHover"
            >
              بارگذاری دوبارهٔ صفحه
            </button>
            {!chunkError && (
              <button
                type="button"
                onClick={this.reset}
                className="rounded-field border border-line2 bg-surface2 px-4 py-2 text-sm font-medium text-text transition hover:border-line"
              >
                تلاش مجدد
              </button>
            )}
            <a
              href="/"
              className="rounded-field px-3 py-2 text-sm text-muted transition hover:text-text"
            >
              بازگشت به خانه
            </a>
          </div>
        </div>
      </div>
    );
  }
}
