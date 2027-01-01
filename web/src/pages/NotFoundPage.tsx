"use client";

import type { PointerEvent } from "react";
import { motion, useMotionValue, useSpring, useTransform } from "motion/react";
import { Link } from "react-router-dom";
import arcWebp from "../assets/marketing/notfound-arc.webp";
import prismWebp from "../assets/marketing/notfound-prism.webp";
import sphereWebp from "../assets/marketing/notfound-sphere.webp";
import torusWebp from "../assets/marketing/notfound-torus.webp";
import { AnimatedThemeToggler } from "../components/ui/animated-theme-toggler";
import { Magnetic } from "../components/ui/magnetic-button";
import "./not-found.css";

const SPRING = { stiffness: 120, damping: 22, mass: 0.7 } as const;

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

export function NotFoundPage() {
  const px = useMotionValue(0);
  const py = useMotionValue(0);
  const sx = useSpring(px, SPRING);
  const sy = useSpring(py, SPRING);

  const sphereX = useTransform(sx, [-0.5, 0.5], [-14, 14]);
  const sphereY = useTransform(sy, [-0.5, 0.5], [-12, 12]);
  const arcX = useTransform(sx, [-0.5, 0.5], [16, -16]);
  const arcY = useTransform(sy, [-0.5, 0.5], [12, -12]);
  const prismX = useTransform(sx, [-0.5, 0.5], [-18, 18]);
  const prismY = useTransform(sy, [-0.5, 0.5], [-14, 14]);
  const torusX = useTransform(sx, [-0.5, 0.5], [24, -24]);
  const torusY = useTransform(sy, [-0.5, 0.5], [18, -18]);

  const handleMove = (event: PointerEvent<HTMLElement>) => {
    if (event.pointerType !== "mouse" || prefersReducedMotion()) return;
    const rect = event.currentTarget.getBoundingClientRect();
    px.set((event.clientX - rect.left) / rect.width - 0.5);
    py.set((event.clientY - rect.top) / rect.height - 0.5);
  };

  const handleLeave = () => {
    px.set(0);
    py.set(0);
  };

  return (
    <div className="nf-shell">
      <section
        className="nf-stage"
        aria-labelledby="nf-heading"
        onPointerMove={handleMove}
        onPointerLeave={handleLeave}
      >
        <span className="nf-kicker" dir="ltr" aria-hidden="true">
          ERROR 404
        </span>

        <div className="nf-theme-slot">
          <AnimatedThemeToggler className="h-9 w-9" />
        </div>

        {/* Floating 3D geometric satellites */}
        <motion.div
          className="nf-sat nf-sat-arc"
          style={{ x: arcX, y: arcY }}
          aria-hidden="true"
        >
          <img src={arcWebp} alt="" width={152} height={142} decoding="async" />
        </motion.div>

        <motion.div
          className="nf-sat nf-sat-prism"
          style={{ x: prismX, y: prismY }}
          aria-hidden="true"
        >
          <img src={prismWebp} alt="" width={186} height={186} decoding="async" />
        </motion.div>

        <motion.div
          className="nf-sat nf-sat-torus"
          style={{ x: torusX, y: torusY }}
          aria-hidden="true"
        >
          <img src={torusWebp} alt="" width={310} height={336} decoding="async" />
        </motion.div>

        {/* Central 4 [3D Sphere] 4 sculptural composition */}
        <div className="nf-center">
          <h1 id="nf-heading" className="sr-only">
            صفحه پیدا نشد (خطای ۴۰۴)
          </h1>

          <div className="nf-lockup" aria-hidden="true">
            <span className="nf-digit nf-digit-left">4</span>
            <motion.div
              className="nf-sphere-wrap"
              style={{ x: sphereX, y: sphereY }}
            >
              <img
                className="nf-sphere-img"
                src={sphereWebp}
                alt=""
                width={320}
                height={320}
                decoding="async"
              />
            </motion.div>
            <span className="nf-digit nf-digit-right">4</span>
          </div>

          <p className="nf-copy">
            این صفحه اینجا نیست یا آدرسش عوض شده است.
            <br />
            برگردید به صفحهٔ اصلی تا از آنجا ادامه بدهید.
          </p>

          <div className="nf-cta-wrap">
            <Magnetic strength={0.28}>
              <Link className="nf-cta" to="/">
                بازگشت به صفحهٔ اصلی
              </Link>
            </Magnetic>
          </div>
        </div>
      </section>
    </div>
  );
}
