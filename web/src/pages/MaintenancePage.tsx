"use client";

import { useMemo } from "react";
import { Link } from "react-router-dom";
import monogram from "../assets/brand/monogram.svg";
import { AnimatedThemeToggler } from "../components/ui/animated-theme-toggler";
import { Magnetic } from "../components/ui/magnetic-button";
import "./maintenance.css";

const VIEW_W = 1440;
const VIEW_H = 900;
const CX = VIEW_W / 2;
const CY = VIEW_H / 2;
const BACK_X1 = 440;
const BACK_X2 = 1000;
const BACK_Y1 = 275;
const BACK_Y2 = 625;

type Segment = { x1: number; y1: number; x2: number; y2: number };

/**
 * Generates mathematically exact 1-point perspective room grid geometry:
 * back wall mesh, receding depth rings, and ray lines from the back wall out to the viewport edges.
 */
function buildRoomGeometry() {
  const backLines: Segment[] = [];
  const wallCols = 12;
  const wallRows = 7;

  for (let i = 0; i <= wallCols; i += 1) {
    const x = BACK_X1 + ((BACK_X2 - BACK_X1) * i) / wallCols;
    backLines.push({ x1: x, y1: BACK_Y1, x2: x, y2: BACK_Y2 });
  }
  for (let j = 0; j <= wallRows; j += 1) {
    const y = BACK_Y1 + ((BACK_Y2 - BACK_Y1) * j) / wallRows;
    backLines.push({ x1: BACK_X1, y1: y, x2: BACK_X2, y2: y });
  }

  // Projective depth rings from outer viewport to back wall (denser as they recede)
  const ringCount = 7;
  const rings: { x: number; y: number; w: number; h: number }[] = [];
  for (let k = 1; k <= ringCount; k += 1) {
    const u = k / (ringCount + 1);
    const depth = 1 - Math.pow(1 - u, 1.55);
    const x1 = BACK_X1 * depth;
    const x2 = VIEW_W - (VIEW_W - BACK_X2) * depth;
    const y1 = BACK_Y1 * depth;
    const y2 = VIEW_H - (VIEW_H - BACK_Y2) * depth;
    rings.push({ x: x1, y: y1, w: x2 - x1, h: y2 - y1 });
  }

  // Perspective rays extending from each back-wall edge tick outward to the viewport border
  const rays: Segment[] = [];
  const scaleToEdgeX = CX / (CX - BACK_X1);
  const scaleToEdgeY = CY / (CY - BACK_Y1);

  for (let i = 0; i <= wallCols; i += 1) {
    const bx = BACK_X1 + ((BACK_X2 - BACK_X1) * i) / wallCols;
    const ox = CX + (bx - CX) * scaleToEdgeY;
    // Ceiling ray
    rays.push({ x1: bx, y1: BACK_Y1, x2: ox, y2: 0 });
    // Floor ray
    rays.push({ x1: bx, y1: BACK_Y2, x2: ox, y2: VIEW_H });
  }

  for (let j = 1; j < wallRows; j += 1) {
    const by = BACK_Y1 + ((BACK_Y2 - BACK_Y1) * j) / wallRows;
    const oy = CY + (by - CY) * scaleToEdgeX;
    // Left wall ray
    rays.push({ x1: BACK_X1, y1: by, x2: 0, y2: oy });
    // Right wall ray
    rays.push({ x1: BACK_X2, y1: by, x2: VIEW_W, y2: oy });
  }

  return { backLines, rings, rays };
}

function ArrowUpLeft() {
  return (
    <svg
      width="15"
      height="15"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M17 17 7 7" />
      <path d="M17 7H7v10" />
    </svg>
  );
}

const SOCIALS = [
  {
    label: "تلگرام گاماس",
    href: "https://t.me/gamas_ir",
    icon: (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="m22 2-7 20-4-9-9-4Z" />
        <path d="M22 2 11 13" />
      </svg>
    ),
  },
  {
    label: "اینستاگرام گاماس",
    href: "https://instagram.com/gamas_ir",
    icon: (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect width="20" height="20" x="2" y="2" rx="5" ry="5" />
        <path d="M16 11.37A4 4 0 1 1 12.63 8 4 4 0 0 1 16 11.37z" />
        <line x1="17.5" x2="17.51" y1="6.5" y2="6.5" />
      </svg>
    ),
  },
  {
    label: "ایکس (توییتر) گاماس",
    href: "https://x.com/gamas_ir",
    icon: (
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M4 4l11.733 16h4.267l-11.733 -16z" />
        <path d="M4 20l6.768 -6.768m2.46 -2.46l6.772 -6.772" />
      </svg>
    ),
  },
  {
    label: "لینکدین گاماس",
    href: "https://linkedin.com/company/gamas",
    icon: (
      <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M16 8a6 6 0 0 1 6 6v7h-4v-7a2 2 0 0 0-2-2 2 2 0 0 0-2 2v7h-4v-7a6 6 0 0 1 6-6z" />
        <rect width="4" height="12" x="2" y="9" />
        <circle cx="4" cy="4" r="2" />
      </svg>
    ),
  },
];

export function MaintenancePage() {
  const room = useMemo(() => buildRoomGeometry(), []);

  return (
    <div className="mt-page" dir="rtl">
      {/* 1-point perspective wireframe room backdrop */}
      <div className="mt-room-bg" aria-hidden="true">
        <svg
          className="mt-room-svg"
          viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
          preserveAspectRatio="xMidYMid slice"
        >
          <defs>
            <radialGradient id="mt-vignette-mask" cx="50%" cy="50%" r="58%">
              <stop offset="0%" stopColor="white" stopOpacity="1" />
              <stop offset="56%" stopColor="white" stopOpacity="0.88" />
              <stop offset="86%" stopColor="white" stopOpacity="0.24" />
              <stop offset="100%" stopColor="white" stopOpacity="0" />
            </radialGradient>
            <mask id="mt-room-fade">
              <rect width={VIEW_W} height={VIEW_H} fill="url(#mt-vignette-mask)" />
            </mask>
          </defs>

          <g mask="url(#mt-room-fade)">
            {room.rays.map((line, index) => (
              <line
                key={`ray-${index}`}
                className="mt-grid-line"
                x1={line.x1}
                y1={line.y1}
                x2={line.x2}
                y2={line.y2}
              />
            ))}

            {room.rings.map((ring, index) => (
              <rect
                key={`ring-${index}`}
                className="mt-grid-line"
                x={ring.x}
                y={ring.y}
                width={ring.w}
                height={ring.h}
              />
            ))}

            {room.backLines.map((line, index) => (
              <line
                key={`back-${index}`}
                className="mt-grid-line"
                x1={line.x1}
                y1={line.y1}
                x2={line.x2}
                y2={line.y2}
              />
            ))}

            <rect
              className="mt-grid-frame"
              x={BACK_X1}
              y={BACK_Y1}
              width={BACK_X2 - BACK_X1}
              height={BACK_Y2 - BACK_Y1}
            />
          </g>
        </svg>
      </div>

      {/* Centered Brand Header */}
      <header className="mt-header">
        <Link className="mt-brand" to="/" aria-label="خانه گاماس">
          <img src={monogram} alt="" width={36} height={36} />
          <span className="mt-brand-word">گاماس</span>
          <span className="mt-brand-latin" dir="ltr">
            GAMAS
          </span>
        </Link>
        <div className="mt-theme-slot">
          <AnimatedThemeToggler className="h-9 w-9" />
        </div>
      </header>

      {/* Main Centered Message & Dual Actions */}
      <main className="mt-main" aria-labelledby="mt-heading">
        <p className="mt-kicker">
          <span className="mt-status-dot" aria-hidden="true" />
          <span>سایت گاماس در حال</span>
        </p>

        <h1 id="mt-heading" className="mt-title">
          به‌روزرسانی هستیم
        </h1>

        <p className="mt-desc">
          داریم چند بخش فنی را به‌روزرسانی می‌کنیم تا سایت سریع‌تر و پایدارتر
          کار کند. چند دقیقهٔ دیگر برمی‌گردیم.
        </p>

        <div className="mt-actions">
          <Magnetic strength={0.25}>
            <Link className="mt-btn mt-btn-primary" to="/">
              <span>بازگشت به خانه</span>
              <ArrowUpLeft />
            </Link>
          </Magnetic>

          <Magnetic strength={0.25}>
            <Link className="mt-btn mt-btn-secondary" to="/app">
              <span>ورود به داشبورد</span>
              <ArrowUpLeft />
            </Link>
          </Magnetic>
        </div>
      </main>

      {/* Bottom Social Row */}
      <footer className="mt-footer">
        <ul className="mt-socials" aria-label="شبکه‌های اجتماعی گاماس">
          {SOCIALS.map((item) => (
            <li key={item.label}>
              <a
                className="mt-social-link"
                href={item.href}
                target="_blank"
                rel="noreferrer"
                aria-label={item.label}
                title={item.label}
              >
                {item.icon}
              </a>
            </li>
          ))}
        </ul>
      </footer>
    </div>
  );
}
