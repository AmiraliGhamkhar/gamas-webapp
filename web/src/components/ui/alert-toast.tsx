"use client";

import * as React from "react";
import { motion, type HTMLMotionProps } from "motion/react";
import { cn } from "../../lib/utils";
import "./alert-toast.css";

export type AlertToastVariant = "success" | "warning" | "info" | "error";
export type AlertToastStyleVariant = "default" | "filled";

export function alertToastVariants({
  variant = "info",
  styleVariant = "default",
}: {
  variant?: AlertToastVariant;
  styleVariant?: AlertToastStyleVariant;
} = {}): string {
  return cn(
    "gamas-toast",
    styleVariant === "filled" ? "is-filled" : "is-default",
    `is-${variant}`,
  );
}

function StatusIcon({ variant }: { variant: AlertToastVariant }) {
  switch (variant) {
    case "success":
      return (
        <svg
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="10" />
          <path d="m9 12 2 2 4-4" />
        </svg>
      );
    case "warning":
      return (
        <svg
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z" />
          <path d="M12 9v4" />
          <path d="M12 17h.01" />
        </svg>
      );
    case "error":
      return (
        <svg
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2" />
          <path d="m15 9-6 6" />
          <path d="m9 9 6 6" />
        </svg>
      );
    case "info":
    default:
      return (
        <svg
          width="17"
          height="17"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="10" />
          <path d="M12 16v-4" />
          <path d="M12 8h.01" />
        </svg>
      );
  }
}

function CloseIcon() {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M18 6 6 18" />
      <path d="m6 6 12 12" />
    </svg>
  );
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export interface AlertToastProps
  extends Omit<HTMLMotionProps<"div">, "children" | "title"> {
  /** Semantic status variant. */
  variant?: AlertToastVariant;
  /** Visual surface style: `default` (bordered surface) or `filled`. */
  styleVariant?: AlertToastStyleVariant;
  /** Concise headline of the toast. */
  title: string;
  /** Optional supporting detail. */
  description?: string;
  /** Duration in ms for the progress hairline when auto-dismissing (`null` = persistent). */
  autoDismissMs?: number | null;
  /** Called when the user dismisses the toast. */
  onClose: () => void;
}

const AlertToast = React.forwardRef<HTMLDivElement, AlertToastProps>(
  (
    {
      className,
      variant = "info",
      styleVariant = "default",
      title,
      description,
      autoDismissMs = null,
      onClose,
      ...props
    },
    ref,
  ) => {
    const reduced = prefersReducedMotion();
    const isAssertive = variant === "error" || variant === "warning";

    return (
      <motion.div
        ref={ref}
        role={isAssertive ? "alert" : "status"}
        aria-live={isAssertive ? "assertive" : "polite"}
        layout={!reduced}
        initial={reduced ? { opacity: 0 } : { opacity: 0, y: 24, scale: 0.94 }}
        animate={reduced ? { opacity: 1 } : { opacity: 1, y: 0, scale: 1 }}
        exit={reduced ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.96 }}
        transition={
          reduced
            ? { duration: 0.12 }
            : { type: "spring", stiffness: 320, damping: 26, mass: 0.8 }
        }
        className={cn(alertToastVariants({ variant, styleVariant }), className)}
        {...props}
      >
        <div className="gamas-toast-icon">
          <StatusIcon variant={variant} />
        </div>

        <div className="gamas-toast-body">
          <p className="gamas-toast-title">{title}</p>
          {description ? (
            <p className="gamas-toast-desc">{description}</p>
          ) : null}
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label="بستن اعلان"
          className="gamas-toast-close"
        >
          <CloseIcon />
        </button>

        {autoDismissMs && autoDismissMs > 0 ? (
          <span
            className="gamas-toast-progress"
            style={{ animationDuration: `${autoDismissMs}ms` }}
            aria-hidden="true"
          />
        ) : null}
      </motion.div>
    );
  },
);

AlertToast.displayName = "AlertToast";

export { AlertToast };
