/**
 * Floating chrome for the PWA lifecycle: offline notice, install offer and
 * the update-available toast. Rendered once, fixed to the viewport, safe-area
 * aware, and independent of the public/authenticated shells so it works on
 * every route. Everything degrades gracefully when the platform offers no
 * install flow (Firefox, iOS share-sheet manual flow, installed sessions).
 */
import { useEffect, useState } from "react";
import { registerServiceWorker, requestServiceWorkerUpdate } from "./register";
import { useOnlineStatus } from "./useOnlineStatus";
import { useInstallPrompt } from "./useInstallPrompt";
import "./pwa.css";

function WifiOffIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M3 3l18 18" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      <path d="M8.7 10.2a10.4 10.4 0 0 1 5-1.2c1.35 0 2.66.26 3.9.75M5.1 13.4A14.6 14.6 0 0 1 12 10.6M9.6 16.6a19 19 0 0 1 2.4-.6M12 20h.01" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function DownloadIcon() {
  return (
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 3v12" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
      <path d="m7.5 11.5 4.5 4.5 4.5-4.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M4 18.5h16" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function RefreshIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M20 11a8 8 0 1 0-2.3 6.3" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M20 5v6h-6" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
    </svg>
  );
}

function ShareIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <path d="M12 3v12" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
      <path d="m8 7 4-4 4 4" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function PwaControls() {
  const online = useOnlineStatus();
  const { state: installState, promptInstall, dismiss } = useInstallPrompt();
  const [updateReady, setUpdateReady] = useState(false);

  useEffect(() => {
    void registerServiceWorker({ onUpdateReady: () => setUpdateReady(true) });
  }, []);

  return (
    <>
      {!online && (
        <div className="pwa-offline-bar" role="status">
          <WifiOffIcon />
          <span>اتصال اینترنت برقرار نیست؛ داده‌ها همگام‌سازی نمی‌شوند.</span>
        </div>
      )}

      {(installState !== "hidden" || updateReady) && (
        <div className="pwa-dock">
          {updateReady && (
            <div className="pwa-card" role="status" aria-label="به‌روزرسانی گاماس">
              <span className="pwa-card-icon"><RefreshIcon /></span>
              <span className="pwa-card-body">نسخهٔ تازهٔ گاماس آماده است.</span>
              <button type="button" className="pwa-primary" onClick={() => requestServiceWorkerUpdate()}>
                به‌روزرسانی
              </button>
            </div>
          )}

          {installState === "prompt" && (
            <div className="pwa-card" role="complementary" aria-label="نصب گاماس">
              <span className="pwa-card-icon"><DownloadIcon /></span>
              <span className="pwa-card-body">
                <strong>نصب گاماس</strong>
                <small>با نصب، گاماس مثل یک برنامه باز می‌شود و آفلاین هم در دسترس است.</small>
              </span>
              <button type="button" className="pwa-primary" onClick={() => void promptInstall()}>
                نصب
              </button>
              <button type="button" className="pwa-icon-btn" onClick={dismiss} aria-label="بستن">
                <CloseIcon />
              </button>
            </div>
          )}

          {installState === "ios" && (
            <div className="pwa-card" role="complementary" aria-label="راهنمای نصب گاماس">
              <span className="pwa-card-icon"><ShareIcon /></span>
              <span className="pwa-card-body">
                <strong>افزودن گاماس به صفحهٔ اصلی</strong>
                <small>
                  در Safari روی دکمهٔ «اشتراک‌گذاری» بزنید و سپس «Add to Home Screen»
                  را انتخاب کنید.
                </small>
              </span>
              <button type="button" className="pwa-icon-btn" onClick={dismiss} aria-label="بستن">
                <CloseIcon />
              </button>
            </div>
          )}
        </div>
      )}
    </>
  );
}
