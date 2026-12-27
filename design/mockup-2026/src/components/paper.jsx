/* Small shared paper primitives + inline icons for the mockup. */

export function Icon({ name, size = 18, className = "" }) {
  const paths = {
    book: (
      <>
        <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z" />
        <path d="M4 20.5A2.5 2.5 0 0 1 6.5 18H20" />
      </>
    ),
    review: (
      <>
        <rect x="3.5" y="3.5" width="17" height="17" rx="3.5" />
        <path d="m8 12.4 2.6 2.6L16 9.6" />
      </>
    ),
    compass: (
      <>
        <circle cx="12" cy="12" r="8.5" />
        <path d="m15.2 8.8-1.8 4.6-4.6 1.8 1.8-4.6z" />
      </>
    ),
    mic: (
      <>
        <rect x="9" y="3" width="6" height="11" rx="3" />
        <path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" />
      </>
    ),
    wallet: (
      <>
        <rect x="3" y="6" width="18" height="13" rx="3" />
        <path d="M3 10h18M16.5 14.5h.01" />
      </>
    ),
    gift: (
      <>
        <rect x="3.5" y="8" width="17" height="12" rx="2.5" />
        <path d="M12 8v12M3.5 12.5h17M12 8s-1-4-4-4a2 2 0 0 0 0 4M12 8s1-4 4-4a2 2 0 0 1 0 4" />
      </>
    ),
    invite: <path d="M22 2 11 13M22 2 15 22l-4-9-9-4z" />,
    user: (
      <>
        <circle cx="12" cy="8" r="4" />
        <path d="M4.5 20.5a7.5 7.5 0 0 1 15 0" />
      </>
    ),
    home: <path d="M4 11.5 12 4l8 7.5V20a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 20z" />,
    clock: (
      <>
        <circle cx="12" cy="12" r="8.5" />
        <path d="M12 7.5V12l3 2.2" />
      </>
    ),
    file: (
      <>
        <path d="M6 3.5h8L19 8.5v12a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-16a1 1 0 0 1 1-1z" />
        <path d="M13.5 3.5v5.5H19" />
      </>
    ),
    spark: <path d="M12 3.5c.8 4.6 2.4 6.4 7 7.3-4.6.9-6.2 2.7-7 7.3-.8-4.6-2.4-6.4-7-7.3 4.6-.9 6.2-2.7 7-7.3zM19 15.5c.3 1.8 1 2.5 2.8 2.8-1.8.3-2.5 1-2.8 2.8-.3-1.8-1-2.5-2.8-2.8 1.8-.3 2.5-1 2.8-2.8z" />,
    send: <path d="M22 2 11 13M22 2 15 22l-4-9-9-4z" />,
    search: (
      <>
        <circle cx="11" cy="11" r="6.5" />
        <path d="m20 20-3.8-3.8" />
      </>
    ),
    pen: <path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z" />,
    check: <path d="m4.5 12.8 4.7 4.7L19.5 6.7" />,
    doc: (
      <>
        <rect x="4.5" y="3" width="15" height="18" rx="2.5" />
        <path d="M8.5 8h7M8.5 12h7M8.5 16h4.5" />
      </>
    ),
    layers: <path d="m12 3 9 5-9 5-9-5zM3.5 12.5 12 17l8.5-4.5M3.5 16.5 12 21l8.5-4.5" />,
  };
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {paths[name] || paths.spark}
    </svg>
  );
}

/* The brand ECG trace — burnt orange pencil line. */
export function Ecg({ height = 34, opacity = 1, strokeWidth = 2 }) {
  const seg = "l14 -10 l9 18 l9 -24 l9 30 l9 -22 l7 8 h20";
  return (
    <div className="trace" style={{ height }} aria-hidden="true">
      <svg viewBox="0 0 480 34" preserveAspectRatio="none" style={{ opacity }}>
        {[0, 96, 192, 288].map((x, i) => (
          <path
            key={i}
            className={i === 3 ? "glow" : ""}
            d={`M${x} 20 ${seg}`}
            fill="none"
            stroke="currentColor"
            strokeWidth={strokeWidth}
            strokeLinecap="round"
            strokeLinejoin="round"
            style={{ color: i === 3 ? undefined : "currentColor" }}
          />
        ))}
      </svg>
    </div>
  );
}

export function CutButton({ hot, ghost, small, className = "", children, ...rest }) {
  const cls = ["cut-btn", hot && "hot", ghost && "ghost", small && "small", className]
    .filter(Boolean)
    .join(" ");
  return (
    <button className={cls} {...rest}>
      {children}
    </button>
  );
}

export function Sheet({ as: As = "div", stack, d2, d3, kraft, hoverable, fold, tape, className = "", children, style, ...rest }) {
  const cls = [
    "sheet",
    stack && "stack",
    d2 && "d2",
    d3 && "d3",
    kraft && "kraft",
    hoverable && "hoverable",
    fold && "fold",
    className,
  ]
    .filter(Boolean)
    .join(" ");
  return (
    <As className={cls} style={style} {...rest}>
      {tape && <span className={`tape ${tape}`} aria-hidden="true" />}
      {children}
    </As>
  );
}

export function BrandMark({ size = 38 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect x="1" y="1" width="30" height="30" rx="9" fill="var(--accent)" />
      <rect x="1" y="1" width="30" height="30" rx="9" fill="none" stroke="var(--accent-deep)" strokeWidth="1.6" />
      <rect x="5.5" y="6.5" width="13" height="19" rx="2.5" fill="var(--sheet)" />
      <rect x="13.5" y="6.5" width="12" height="19" rx="2.5" fill="var(--sheet-3)" />
      <path d="M9 20h4.6l1.7-3.8 1.7 6.6 1.5-4.8h4" fill="none" stroke="var(--accent)" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function FoldProgress({ value }) {
  return (
    <div className="fold-progress" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
      <i style={{ width: `${value}%` }} />
    </div>
  );
}
