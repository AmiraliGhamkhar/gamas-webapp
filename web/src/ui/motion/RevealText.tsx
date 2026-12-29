import type { CSSProperties, ReactNode } from "react";

interface RevealWordsProps {
  text: string;
  accentWord?: string;
  renderAccent?: (word: string) => ReactNode;
  className?: string;
}

/**
 * Accessible word-level baseline mask reveal.
 * Preserves full text for screen readers via aria-label while animating each word visually.
 */
export function RevealWords({ text, accentWord, renderAccent, className }: RevealWordsProps) {
  const words = text.split(/\s+/).filter(Boolean);
  const fullLabel = accentWord ? `${text} ${accentWord}`.trim() : text;

  return (
    <span className={className} aria-label={fullLabel}>
      {words.map((word, index) => (
        <span
          key={`${word}-${index}`}
          className="word-mask"
          aria-hidden="true"
          style={{ "--word-i": index } as CSSProperties}
        >
          <span className="word-inner">{word}</span>
        </span>
      ))}
      {accentWord ? (
        <span
          className="word-mask word-mask-accent"
          aria-hidden="true"
          style={{ "--word-i": words.length } as CSSProperties}
        >
          <span className="word-inner">
            {renderAccent ? renderAccent(accentWord) : accentWord}
          </span>
        </span>
      ) : null}
    </span>
  );
}
