"use client";

import { motion, useMotionValue, useSpring, type HTMLMotionProps } from "motion/react";
import type { PointerEvent, ReactNode } from "react";

const SPRING = { stiffness: 260, damping: 18, mass: 0.6 } as const;

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export type MagneticButtonProps = {
  children: ReactNode;
  /** How strongly the button follows the pointer, 0 to 1. */
  strength?: number;
  className?: string;
  onClick?: () => void;
  type?: "button" | "submit" | "reset";
  disabled?: boolean;
  "aria-label"?: string;
  title?: string;
};

export function MagneticButton({
  children,
  strength = 0.35,
  className = "",
  onClick,
  type = "button",
  disabled = false,
  "aria-label": ariaLabel,
  title,
}: MagneticButtonProps) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const sx = useSpring(x, SPRING);
  const sy = useSpring(y, SPRING);

  function onMove(e: PointerEvent<HTMLButtonElement>) {
    if (disabled || e.pointerType !== "mouse" || prefersReducedMotion()) return;
    const rect = e.currentTarget.getBoundingClientRect();
    x.set((e.clientX - (rect.left + rect.width / 2)) * strength);
    y.set((e.clientY - (rect.top + rect.height / 2)) * strength);
  }

  function reset() {
    x.set(0);
    y.set(0);
  }

  return (
    <motion.button
      type={type}
      disabled={disabled}
      aria-label={ariaLabel}
      title={title}
      onClick={onClick}
      onPointerMove={onMove}
      onPointerLeave={reset}
      style={{ x: sx, y: sy }}
      whileTap={disabled ? undefined : { scale: 0.95 }}
      className={`rounded-full bg-text px-7 py-3.5 font-display font-semibold text-bg transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${className}`}
    >
      <motion.span className="block" style={{ x: sx, y: sy }}>
        {children}
      </motion.span>
    </motion.button>
  );
}

export type MagneticProps = {
  children: ReactNode;
  /** How strongly the control follows the pointer, 0 to 1. */
  strength?: number;
  disabled?: boolean;
  className?: string;
} & Omit<HTMLMotionProps<"span">, "children" | "className" | "style">;

/**
 * Magnetic spring wrapper for link-buttons and custom CTA pills so they share
 * the exact same pointer-following physics and tap spring as MagneticButton.
 */
export function Magnetic({
  children,
  strength = 0.35,
  disabled = false,
  className = "",
  ...rest
}: MagneticProps) {
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const sx = useSpring(x, SPRING);
  const sy = useSpring(y, SPRING);

  function onMove(e: PointerEvent<HTMLSpanElement>) {
    if (disabled || e.pointerType !== "mouse" || prefersReducedMotion()) return;
    const rect = e.currentTarget.getBoundingClientRect();
    x.set((e.clientX - (rect.left + rect.width / 2)) * strength);
    y.set((e.clientY - (rect.top + rect.height / 2)) * strength);
  }

  function reset() {
    x.set(0);
    y.set(0);
  }

  return (
    <motion.span
      tabIndex={-1}
      {...rest}
      onPointerMove={onMove}
      onPointerLeave={reset}
      style={{ x: sx, y: sy }}
      whileTap={disabled ? undefined : { scale: 0.95 }}
      className={`inline-flex ${className}`}
    >
      {children}
    </motion.span>
  );
}

export default MagneticButton;
