import { useEffect, useState } from "react";

export function isBrowserOnline(): boolean {
  if (typeof navigator === "undefined") return true;
  return navigator.onLine !== false;
}

/** Reactive online/offline status for the current tab. */
export function useOnlineStatus(): boolean {
  const [online, setOnline] = useState<boolean>(isBrowserOnline);

  useEffect(() => {
    const goOnline = () => setOnline(true);
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    // The event may have fired between render and effect; re-sync once.
    setOnline(isBrowserOnline());
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
    };
  }, []);

  return online;
}
