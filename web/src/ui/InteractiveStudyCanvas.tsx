import { useEffect, useRef } from "react";

interface InteractiveStudyCanvasProps {
  className?: string;
}

/**
 * Lightweight, pointer-reactive warm-paper dot grid + live ECG waveform trace.
 * Reads RGB tokens from CSS custom properties so it stays 100% aligned with the
 * Gamas palette and passes design_lint (zero raw hex literals).
 */
export function InteractiveStudyCanvas({ className = "" }: InteractiveStudyCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    if (typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent)) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const host = canvas.parentElement;
    if (!host) return;

    const reduceMotion =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const finePointer =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(hover: hover) and (pointer: fine)").matches;

    const readRgb = (token: string, fallback: [number, number, number]): [number, number, number] => {
      const raw = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
      const parts = raw.split(/\s+/).map(Number);
      if (parts.length >= 3 && parts.every((n) => Number.isFinite(n))) {
        return [parts[0], parts[1], parts[2]];
      }
      return fallback;
    };

    const fg = readRgb("--fg", [26, 14, 8]);
    const accent = readRgb("--accent", [184, 64, 12]);
    const marker = readRgb("--marker", [255, 201, 163]);

    let width = 0;
    let height = 0;
    let dpr = 1;
    let rafId = 0;
    let visible = true;

    const pointer = {
      tx: -999,
      ty: -999,
      x: -999,
      y: -999,
      active: false,
      energy: 0,
    };

    const resize = () => {
      const rect = host.getBoundingClientRect();
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    // P-QRS-T cardiac waveform pulse centered at u = 0
    const ecgShape = (u: number): number => {
      const p = 0.14 * Math.exp(-Math.pow((u + 0.24) / 0.065, 2));
      const q = -0.18 * Math.exp(-Math.pow((u + 0.07) / 0.024, 2));
      const r = 1.0 * Math.exp(-Math.pow(u / 0.026, 2));
      const s = -0.34 * Math.exp(-Math.pow((u - 0.065) / 0.028, 2));
      const t = 0.26 * Math.exp(-Math.pow((u - 0.26) / 0.095, 2));
      return p + q + r + s + t;
    };

    const draw = (now: number) => {
      ctx.clearRect(0, 0, width, height);

      const time = now * 0.001;
      const targetEnergy = pointer.active ? 1 : 0;
      pointer.energy += (targetEnergy - pointer.energy) * (reduceMotion ? 1 : 0.08);

      if (pointer.active) {
        if (pointer.x < -500) {
          pointer.x = pointer.tx;
          pointer.y = pointer.ty;
        } else {
          pointer.x += (pointer.tx - pointer.x) * (reduceMotion ? 1 : 0.11);
          pointer.y += (pointer.ty - pointer.y) * (reduceMotion ? 1 : 0.11);
        }
      }

      // 1. Subtle warm parchment pointer aura (no harsh neon, purely tonal)
      if (pointer.energy > 0.01 && pointer.x > -200) {
        const grad = ctx.createRadialGradient(
          pointer.x,
          pointer.y,
          0,
          pointer.x,
          pointer.y,
          260,
        );
        grad.addColorStop(0, `rgba(${marker[0]}, ${marker[1]}, ${marker[2]}, ${(0.22 * pointer.energy).toFixed(3)})`);
        grad.addColorStop(0.55, `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, ${(0.045 * pointer.energy).toFixed(3)})`);
        grad.addColorStop(1, `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, 0)`);
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, width, height);
      }

      // 2. Architectural paper dot grid that subtly reacts to pointer proximity
      const step = width < 640 ? 34 : 38;
      const influenceRadius = 210;
      const influenceSq = influenceRadius * influenceRadius;
      const padX = (width % step) / 2;
      const padY = (height % step) / 2;

      for (let gx = padX; gx <= width; gx += step) {
        for (let gy = padY; gy <= height; gy += step) {
          let boost = 0;
          if (pointer.energy > 0.01 && pointer.x > -200) {
            const dx = gx - pointer.x;
            const dy = gy - pointer.y;
            const dSq = dx * dx + dy * dy;
            if (dSq < influenceSq) {
              const norm = 1 - Math.sqrt(dSq) / influenceRadius;
              boost = norm * norm * pointer.energy;
            }
          }

          // Fade dots near top and bottom edges so the hero melts cleanly into canvas
          const edgeY = Math.min(gy / 90, (height - gy) / 110, 1);
          const edgeAlpha = Math.max(0, edgeY);
          if (edgeAlpha <= 0.02) continue;

          if (boost > 0.04) {
            const r = 1.15 + boost * 1.45;
            ctx.fillStyle = `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, ${((0.12 + boost * 0.34) * edgeAlpha).toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(gx, gy, r, 0, Math.PI * 2);
            ctx.fill();
          } else {
            ctx.fillStyle = `rgba(${fg[0]}, ${fg[1]}, ${fg[2]}, ${(0.075 * edgeAlpha).toFixed(3)})`;
            ctx.fillRect(gx - 0.8, gy - 0.8, 1.6, 1.6);
          }
        }
      }

      // 3. Signature Gamas ECG horizon trace (quiet burnt-terracotta line with travelling pulse)
      const baseY = height * 0.84;
      const cycleW = Math.max(320, Math.min(480, width * 0.36));
      const travel = reduceMotion ? 0.32 : (time * 0.14) % 1;
      const sweepX = travel * (width + 180) - 90;

      ctx.beginPath();
      ctx.lineWidth = 1.35;
      ctx.strokeStyle = `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, 0.24)`;

      const samples = Math.ceil(width / 4);
      for (let i = 0; i <= samples; i++) {
        const px = (i / samples) * width;
        const localPhase = ((px % cycleW) / cycleW) - 0.5;
        let amp = 22;

        if (pointer.energy > 0.01 && pointer.x > -200) {
          const dist = Math.abs(px - pointer.x);
          if (dist < 220) {
            const k = 1 - dist / 220;
            amp += k * k * 14 * pointer.energy;
          }
        }

        const y = baseY - ecgShape(localPhase * 1.45) * amp;
        if (i === 0) ctx.moveTo(px, y);
        else ctx.lineTo(px, y);
      }
      ctx.stroke();

      // Highlighted travelling beat segment along the ECG trace
      if (!reduceMotion) {
        const highlightGrad = ctx.createLinearGradient(sweepX - 110, 0, sweepX + 24, 0);
        highlightGrad.addColorStop(0, `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, 0)`);
        highlightGrad.addColorStop(0.75, `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, 0.62)`);
        highlightGrad.addColorStop(1, `rgba(${accent[0]}, ${accent[1]}, ${accent[2]}, 0)`);

        ctx.beginPath();
        ctx.lineWidth = 2;
        ctx.strokeStyle = highlightGrad;
        const startX = Math.max(0, Math.floor((sweepX - 110) / 4) * 4);
        const endX = Math.min(width, Math.ceil((sweepX + 24) / 4) * 4);
        let started = false;
        for (let px = startX; px <= endX; px += 4) {
          const localPhase = ((px % cycleW) / cycleW) - 0.5;
          let amp = 22;
          if (pointer.energy > 0.01 && pointer.x > -200) {
            const dist = Math.abs(px - pointer.x);
            if (dist < 220) {
              const k = 1 - dist / 220;
              amp += k * k * 14 * pointer.energy;
            }
          }
          const y = baseY - ecgShape(localPhase * 1.45) * amp;
          if (!started) {
            ctx.moveTo(px, y);
            started = true;
          } else {
            ctx.lineTo(px, y);
          }
        }
        ctx.stroke();
      }
    };

    const tick = (now: number) => {
      if (!visible) {
        rafId = 0;
        return;
      }
      draw(now);
      if (!reduceMotion) {
        rafId = window.requestAnimationFrame(tick);
      } else {
        rafId = 0;
      }
    };

    const startLoop = () => {
      if (!rafId && visible) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    const onPointerMove = (e: PointerEvent) => {
      const rect = host.getBoundingClientRect();
      pointer.tx = e.clientX - rect.left;
      pointer.ty = e.clientY - rect.top;
      pointer.active = true;
      if (reduceMotion) draw(performance.now());
      else startLoop();
    };

    const onPointerLeave = () => {
      pointer.active = false;
    };

    resize();
    draw(performance.now());
    if (!reduceMotion) startLoop();

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => {
      resize();
      draw(performance.now());
    }) : null;
    ro?.observe(host);

    const io = typeof IntersectionObserver !== "undefined" ? new IntersectionObserver(
      (entries) => {
        visible = entries[0]?.isIntersecting ?? true;
        if (visible && !reduceMotion) startLoop();
      },
      { threshold: 0.01 },
    ) : null;
    io?.observe(host);

    if (finePointer) {
      host.addEventListener("pointermove", onPointerMove, { passive: true });
      host.addEventListener("pointerleave", onPointerLeave, { passive: true });
    }

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      ro?.disconnect();
      io?.disconnect();
      if (finePointer) {
        host.removeEventListener("pointermove", onPointerMove);
        host.removeEventListener("pointerleave", onPointerLeave);
      }
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      className={`interactive-study-canvas ${className}`.trim()}
      aria-hidden="true"
    />
  );
}
