import { Navigate, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import { useAuth } from "./AuthContext";
import { LoaderOne } from "../components/ui/loader";
import { Button } from "../ui/primitives";

/** Full-page restore state while `GET /api/v1/auth/session` is in flight. */
export function AuthLoading() {
  return (
    <div
      className="gamas-route-loader"
      role="status"
      aria-busy="true"
      aria-live="polite"
      aria-label="در حال بازیابی نشست"
    >
      <LoaderOne />
      <span className="gamas-route-loader-label">در حال بازیابی نشست…</span>
    </div>
  );
}

/**
 * Route guard for authenticated areas. Anonymous visitors are redirected to
 * the login page with the intended destination preserved, and an expired
 * session lands there with an honest notice instead of a dead screen.
 */
export function RequireAuth({
  children,
  adminOnly = false,
}: {
  children: ReactNode;
  adminOnly?: boolean;
}) {
  const { status, user, expired, error, refresh } = useAuth();
  const location = useLocation();

  if (status === "loading") return <AuthLoading />;

  if (status === "anonymous") {
    // TinyASR and local drafts do not require an account or backend. If a
    // protected TinyASR URL is reloaded offline, route to its public local-only
    // entry instead of trapping the user behind session restoration.
    if (error && typeof navigator !== "undefined" && !navigator.onLine &&
        (location.pathname === "/app/tinyasr" || location.pathname === "/app/tinyasr-models")) {
      return <Navigate to={location.pathname.endsWith("models") ? "/transcribe/models" : "/transcribe"} replace />;
    }
    if (error) {
      // Session restoration itself failed — offer a retry, not a redirect
      // loop to a login page that would fail the same way.
      return (
        <div className="mx-auto w-full max-w-md space-y-4 px-6 py-16 text-center">
          <p className="text-sm font-medium text-text">بازیابی نشست ممکن نشد</p>
          <p className="text-xs leading-6 text-faint">{error}</p>
          <Button variant="secondary" icon="refresh" onClick={() => void refresh()}>
            تلاش مجدد
          </Button>
        </div>
      );
    }
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: location.pathname + location.search, expired }}
      />
    );
  }

  if (adminOnly && !user?.admin) {
    return (
      <div className="mx-auto w-full max-w-md px-6 py-16 text-center">
        <p className="text-sm font-medium text-text">دسترسی مدیریت باز نیست</p>
        <p className="mt-2 text-xs leading-6 text-faint">
          این بخش فقط برای حساب‌های مدیر در دسترس است.
        </p>
      </div>
    );
  }

  return <>{children}</>;
}
