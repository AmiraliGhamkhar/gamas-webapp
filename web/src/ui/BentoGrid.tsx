import type { HTMLAttributes, ReactNode } from "react";

export function BentoGrid({
  children,
  className = "",
  ...rest
}: HTMLAttributes<HTMLDivElement> & { children: ReactNode }) {
  return (
    <div
      className={`grid grid-cols-1 gap-3 md:grid-cols-12 ${className}`}
      {...rest}
    >
      {children}
    </div>
  );
}

export function BentoCard({
  children,
  className = "",
  as: Tag = "article",
  ...rest
}: HTMLAttributes<HTMLElement> & {
  children: ReactNode;
  as?: "article" | "section" | "div";
}) {
  return (
    <Tag
      className={`rounded-card border border-line bg-surface p-5 ${className}`}
      {...rest}
    >
      {children}
    </Tag>
  );
}
