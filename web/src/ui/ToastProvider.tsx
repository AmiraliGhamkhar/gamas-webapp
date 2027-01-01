"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { AnimatePresence } from "motion/react";
import {
  AlertToast,
  type AlertToastStyleVariant,
  type AlertToastVariant,
} from "../components/ui/alert-toast";

export type ToastInput = {
  title: string;
  description?: string;
  variant?: AlertToastVariant;
  styleVariant?: AlertToastStyleVariant;
  /** Milliseconds before auto-dismiss. Omit for policy default (4000ms for success/info, null/persistent for warning/error). */
  duration?: number | null;
};

type ToastItem = {
  id: string;
  title: string;
  description?: string;
  variant: AlertToastVariant;
  styleVariant: AlertToastStyleVariant;
  duration: number | null;
};

export type ToastController = {
  show: (input: ToastInput) => string;
  success: (title: string, description?: string, opts?: Omit<ToastInput, "title" | "description" | "variant">) => string;
  info: (title: string, description?: string, opts?: Omit<ToastInput, "title" | "description" | "variant">) => string;
  warning: (title: string, description?: string, opts?: Omit<ToastInput, "title" | "description" | "variant">) => string;
  error: (title: string, description?: string, opts?: Omit<ToastInput, "title" | "description" | "variant">) => string;
  dismiss: (id: string) => void;
  clear: () => void;
};

const MAX_VISIBLE_TOASTS = 3;
const AUTO_DISMISS_MS = 4000;

const NOOP_CONTROLLER: ToastController = {
  show: () => "",
  success: () => "",
  info: () => "",
  warning: () => "",
  error: () => "",
  dismiss: () => {},
  clear: () => {},
};

const ToastContext = createContext<ToastController>(NOOP_CONTROLLER);

let nextToastSeq = 1;

function ManagedToast({
  item,
  onDismiss,
}: {
  item: ToastItem;
  onDismiss: (id: string) => void;
}) {
  const remainingRef = useRef<number>(item.duration ?? 0);
  const startedAtRef = useRef<number>(0);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearTimer = useCallback(() => {
    if (timerRef.current) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const startTimer = useCallback(() => {
    if (item.duration === null || item.duration <= 0) return;
    clearTimer();
    startedAtRef.current = Date.now();
    timerRef.current = setTimeout(() => {
      onDismiss(item.id);
    }, Math.max(80, remainingRef.current));
  }, [clearTimer, item.duration, item.id, onDismiss]);

  const pauseTimer = useCallback(() => {
    if (!timerRef.current || item.duration === null) return;
    const elapsed = Date.now() - startedAtRef.current;
    remainingRef.current = Math.max(80, remainingRef.current - elapsed);
    clearTimer();
  }, [clearTimer, item.duration]);

  useEffect(() => {
    remainingRef.current = item.duration ?? 0;
    startTimer();
    return clearTimer;
  }, [clearTimer, item.duration, startTimer]);

  return (
    <AlertToast
      variant={item.variant}
      styleVariant={item.styleVariant}
      title={item.title}
      description={item.description}
      autoDismissMs={item.duration}
      onClose={() => onDismiss(item.id)}
      onMouseEnter={pauseTimer}
      onMouseLeave={startTimer}
      onFocus={pauseTimer}
      onBlur={startTimer}
    />
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const dismiss = useCallback((id: string) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const clear = useCallback(() => {
    setItems([]);
  }, []);

  const show = useCallback((input: ToastInput) => {
    const variant: AlertToastVariant = input.variant ?? "info";
    const styleVariant: AlertToastStyleVariant = input.styleVariant ?? "default";
    const defaultDuration =
      variant === "success" || variant === "info" ? AUTO_DISMISS_MS : null;
    const duration =
      input.duration !== undefined ? input.duration : defaultDuration;
    const id = `toast-${nextToastSeq++}`;

    setItems((prev) => {
      const next: ToastItem = {
        id,
        title: input.title,
        description: input.description,
        variant,
        styleVariant,
        duration,
      };
      const merged = [...prev, next];
      return merged.length > MAX_VISIBLE_TOASTS
        ? merged.slice(merged.length - MAX_VISIBLE_TOASTS)
        : merged;
    });

    return id;
  }, []);

  const controller = useMemo<ToastController>(
    () => ({
      show,
      success: (title, description, opts) =>
        show({ ...opts, title, description, variant: "success" }),
      info: (title, description, opts) =>
        show({ ...opts, title, description, variant: "info" }),
      warning: (title, description, opts) =>
        show({ ...opts, title, description, variant: "warning" }),
      error: (title, description, opts) =>
        show({ ...opts, title, description, variant: "error" }),
      dismiss,
      clear,
    }),
    [clear, dismiss, show],
  );

  // Allow dismissing the newest toast with Escape for keyboard ergonomics.
  useEffect(() => {
    if (items.length === 0) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        const latest = items[items.length - 1];
        if (latest) dismiss(latest.id);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [dismiss, items]);

  return (
    <ToastContext.Provider value={controller}>
      {children}
      <div
        className="gamas-toast-viewport"
        aria-label="اعلان‌های سیستم"
      >
        <AnimatePresence mode="popLayout" initial={false}>
          {items.map((item) => (
            <ManagedToast key={item.id} item={item} onDismiss={dismiss} />
          ))}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastController {
  return useContext(ToastContext);
}
