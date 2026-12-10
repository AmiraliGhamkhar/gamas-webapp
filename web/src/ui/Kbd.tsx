import type { HTMLAttributes, ReactNode } from "react";

export function Kbd({
  children,
  className = "",
  ...rest
}: HTMLAttributes<HTMLElement> & { children: ReactNode }) {
  return (
    <kbd className={`kbd ${className}`} {...rest}>
      {children}
    </kbd>
  );
}
