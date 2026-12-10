import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export interface KeyTileProps {
  title: string;
  description: string;
  glyph?: ReactNode;
  hot?: boolean;
  to?: string;
  href?: string;
  onClick?: () => void;
  className?: string;
  ariaLabel?: string;
}

/** Tactile feature tile with an optional route or button action. */
export function KeyTile({
  title,
  description,
  glyph = "↗",
  hot = false,
  to,
  href,
  onClick,
  className = "",
  ariaLabel,
}: KeyTileProps) {
  const classes = `key group relative flex min-h-[150px] flex-col justify-between overflow-hidden p-4 text-right text-text no-underline ${
    hot ? "key-hot" : ""
  } ${className}`;
  const content = (
    <>
      <span className="absolute left-4 top-4 text-brand transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden="true">
        {glyph}
      </span>
      <span className="mt-8 block">
        <span className="block font-display text-[27px] leading-tight">{title}</span>
        <span className="mt-1 block truncate font-sans text-xs leading-6 text-muted">
          {description}
        </span>
      </span>
    </>
  );

  if (to) {
    return (
      <Link to={to} className={classes} aria-label={ariaLabel}>
        {content}
      </Link>
    );
  }
  if (href) {
    return (
      <a href={href} className={classes} aria-label={ariaLabel}>
        {content}
      </a>
    );
  }
  if (onClick) {
    return (
      <button type="button" onClick={onClick} className={`${classes} cursor-pointer`} aria-label={ariaLabel}>
        {content}
      </button>
    );
  }
  return <article className={classes}>{content}</article>;
}
