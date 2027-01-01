"use client";

import React, { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import * as THREE from "three";
import { motion, useReducedMotion } from "motion/react";
import { IconBrandYoutubeFilled } from "@tabler/icons-react";
import { cn } from "../lib/utils";

import collageBooklet from "../assets/marketing/collage-booklet.webp";
import collageVideo from "../assets/marketing/collage-video.webp";
import collageMic from "../assets/marketing/collage-mic.webp";
import collageCards from "../assets/marketing/collage-cards.webp";
import collageLens from "../assets/marketing/collage-lens.webp";
import collageStack from "../assets/marketing/collage-stack.webp";

export default function FeaturesSectionDemo({ english = false }: { english?: boolean }) {
  const features = english
    ? [
        {
          title: "Structured synthesis from raw sources",
          description:
            "Bring scattered PDFs, lecture slides, and handwritten notes into one clean, page-cited booklet.",
          skeleton: <SkeletonOne english />,
          className:
            "col-span-1 lg:col-span-4 border-b lg:border-e border-line",
        },
        {
          title: "Your study collage in one workspace",
          description:
            "Local transcription, active recall cards, source lookup, and print-ready export side by side.",
          skeleton: <SkeletonTwo english />,
          className: "border-b col-span-1 lg:col-span-2 border-line",
        },
        {
          title: "Watch the Gamas workflow in action",
          description:
            "See how a lecture recording and slide deck turn into an exam-ready guide in minutes.",
          skeleton: <SkeletonThree english />,
          className:
            "col-span-1 lg:col-span-3 border-b lg:border-b-0 lg:border-e border-line",
        },
        {
          title: "Interactive 3D local-first core",
          description:
            "Powered by an on-device engine that processes audio and indexes concepts privately in real time.",
          skeleton: <SkeletonFour english />,
          className: "col-span-1 lg:col-span-3 border-b lg:border-none border-line",
        },
      ]
    : [
        {
          title: "ساختاردهی هوشمند جزوه و منابع",
          description:
            "فایل PDF، اسلایدها و یادداشت‌های پراکنده را در یک جزوهٔ یکپارچه با ارجاع دقیق به شماره صفحه جمع کن.",
          skeleton: <SkeletonOne english={false} />,
          className:
            "col-span-1 lg:col-span-4 border-b lg:border-e border-line",
        },
        {
          title: "کولاژ ابزارهای مطالعه در یک میز کار",
          description:
            "رونویسی محلی، کارت‌های مرور، جست‌وجوی منبع‌دار و خروجی آمادهٔ چاپ؛ همه کنار هم در یک فضا.",
          skeleton: <SkeletonTwo english={false} />,
          className: "border-b col-span-1 lg:col-span-2 border-line",
        },
        {
          title: "مرور تصویری جریان کار گاماس",
          description:
            "در چند دقیقه ببین چطور صدای کلاس و اسلایدها به جزوهٔ ساختاریافته و پرسش‌های مرور تبدیل می‌شوند.",
          skeleton: <SkeletonThree english={false} />,
          className:
            "col-span-1 lg:col-span-3 border-b lg:border-b-0 lg:border-e border-line",
        },
        {
          title: "هستهٔ سه‌بعدی پردازش سریع و محلی",
          description:
            "موتور پردازش و رونویسی گاماس بدون ارسال صوت به سرور، در لحظه و با حریم خصوصی کامل روی دستگاه اجرا می‌شود.",
          skeleton: <SkeletonFour english={false} />,
          className: "col-span-1 lg:col-span-3 border-b lg:border-none border-line",
        },
      ];

  return (
    <section
      className="relative z-20 mx-auto max-w-7xl py-16 lg:py-28 px-4 sm:px-6"
      aria-labelledby="gamas-bento-title"
    >
      <div className="px-4 sm:px-8">
        <h2
          id="gamas-bento-title"
          className="mx-auto max-w-5xl text-center text-3xl font-bold tracking-tight text-ink lg:text-5xl lg:leading-tight"
        >
          {english
            ? "From raw course files to exam-ready mastery"
            : "یکپارچه از فایل خام تا مرور شب امتحان"}
        </h2>

        <p className="mx-auto my-4 max-w-2xl text-center text-sm font-normal text-ink-muted lg:text-base leading-relaxed">
          {english
            ? "Every note, recording, and slide deck converges into a single structured workspace—built with tactile editorial clarity and a real-time 3D local engine."
            : "هر جزوه، صدای کلاس و اسلاید در یک فضای کار دقیق به هم می‌رسند؛ از کولاژ یادداشت‌ها تا هستهٔ سه‌بعدی پردازش محلی روی دستگاه."}
        </p>
      </div>

      <div className="relative">
        <div className="mt-12 grid grid-cols-1 rounded-2xl lg:grid-cols-6 border border-line bg-canvas overflow-hidden">
          {features.map((feature) => (
            <FeatureCard key={feature.title} className={feature.className}>
              <FeatureTitle>{feature.title}</FeatureTitle>
              <FeatureDescription>{feature.description}</FeatureDescription>
              <div className="h-full w-full">{feature.skeleton}</div>
            </FeatureCard>
          ))}
        </div>
      </div>
    </section>
  );
}

const FeatureCard = ({
  children,
  className,
}: {
  children?: React.ReactNode;
  className?: string;
}) => {
  return (
    <div className={cn("relative overflow-hidden p-5 sm:p-8 flex flex-col", className)}>
      {children}
    </div>
  );
};

const FeatureTitle = ({ children }: { children?: React.ReactNode }) => {
  return (
    <h3 className="mx-auto w-full max-w-5xl text-start text-xl font-bold tracking-tight text-ink md:text-2xl md:leading-snug">
      {children}
    </h3>
  );
};

const FeatureDescription = ({ children }: { children?: React.ReactNode }) => {
  return (
    <p
      className={cn(
        "my-2 max-w-md text-start text-sm font-normal text-ink-muted leading-relaxed",
      )}
    >
      {children}
    </p>
  );
};

export const SkeletonOne = ({ english = false }: { english?: boolean }) => {
  return (
    <div className="relative flex h-full gap-10 px-1 py-6">
      <div className="group mx-auto w-full rounded-xl bg-surface p-3 sm:p-4 border border-line shadow-2xl">
        <div className="flex h-full w-full flex-1 flex-col">
          <img
            src={collageBooklet}
            alt={
              english
                ? "Editorial collage of open textbook, brass pen, and layered study notes"
                : "کولاژ تحریری از کتاب باز، خودکار و برگه‌های یادداشت مطالعه"
            }
            width={960}
            height={720}
            loading="lazy"
            decoding="async"
            className="aspect-[16/10] h-full w-full rounded-lg object-cover object-center"
          />
        </div>
      </div>

      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 h-36 w-full bento-fade-bottom" />
      <div className="pointer-events-none absolute inset-x-0 top-0 z-20 h-20 w-full bento-fade-top" />
    </div>
  );
};

export const SkeletonThree = ({ english = false }: { english?: boolean }) => {
  return (
    <Link
      to="/features"
      className="group/image relative mt-4 flex h-full min-h-[260px] gap-10 rounded-xl overflow-hidden border border-line bg-surface"
      aria-label={english ? "Explore Gamas workflow" : "مشاهدهٔ جریان کار گاماس"}
    >
      <div className="group mx-auto h-full w-full bg-transparent">
        <div className="relative flex h-full w-full flex-1 flex-col">
          <span className="bento-play-badge absolute inset-0 z-10 m-auto flex h-16 w-16 items-center justify-center rounded-full transition-transform duration-200 group-hover/image:scale-110">
            <IconBrandYoutubeFilled className="h-9 w-9 text-brand" />
          </span>
          <img
            src={collageVideo}
            alt={
              english
                ? "Editorial collage of headphones, stopwatch, and acoustic waveform tape"
                : "کولاژ هدفون، کرنومتر و نوار صوتی جریان کار گاماس"
            }
            width={960}
            height={720}
            loading="lazy"
            decoding="async"
            className="aspect-[16/10] h-full w-full object-cover object-center blur-none transition-all duration-300 group-hover/image:blur-sm group-hover/image:scale-[1.03]"
          />
        </div>
      </div>
    </Link>
  );
};

const COLLAGE_ROTATIONS_A = [-8, 6, -5, 9, -6];
const COLLAGE_ROTATIONS_B = [7, -9, 5, -7, 8];

export const SkeletonTwo = ({ english = false }: { english?: boolean }) => {
  const prefersReducedMotion = useReducedMotion();

  const rowOne = [
    {
      src: collageMic,
      alt: english ? "Local audio transcription collage" : "کولاژ رونویسی محلی صدا",
    },
    {
      src: collageCards,
      alt: english ? "Active recall flashcards collage" : "کولاژ کارت‌های مرور فعال",
    },
    {
      src: collageLens,
      alt: english ? "Cited source lookup collage" : "کولاژ جست‌وجوی منبع‌دار",
    },
    {
      src: collageStack,
      alt: english ? "Print-ready booklet export collage" : "کولاژ خروجی آمادهٔ چاپ جزوه",
    },
  ];

  const rowTwo = [
    {
      src: collageLens,
      alt: english ? "Scientific sketch analysis collage" : "کولاژ تحلیل مفاهیم علمی",
    },
    {
      src: collageStack,
      alt: english ? "Manuscript organization collage" : "کولاژ دسته‌بندی جزوات",
    },
    {
      src: collageMic,
      alt: english ? "Lecture voice capture collage" : "کولاژ ضبط و پردازش صدای کلاس",
    },
    {
      src: collageCards,
      alt: english ? "Structured exam review collage" : "کولاژ تمرین و آمادگی امتحان",
    },
  ];

  const imageVariants = {
    whileHover: prefersReducedMotion
      ? { zIndex: 100 }
      : {
          scale: 1.12,
          rotate: 0,
          zIndex: 100,
        },
    whileTap: prefersReducedMotion
      ? { zIndex: 100 }
      : {
          scale: 1.08,
          rotate: 0,
          zIndex: 100,
        },
  };

  return (
    <div
      dir="ltr"
      className="relative flex h-full flex-col items-start justify-center gap-6 overflow-hidden py-6 px-2"
    >
      <div className="-ml-8 flex flex-row">
        {rowOne.map((item, idx) => (
          <motion.div
            variants={imageVariants}
            key={"collage-first-" + idx}
            style={{
              rotate: prefersReducedMotion ? 0 : COLLAGE_ROTATIONS_A[idx % COLLAGE_ROTATIONS_A.length],
            }}
            whileHover="whileHover"
            whileTap="whileTap"
            className="mt-2 -mr-4 shrink-0 overflow-hidden rounded-xl border border-line bg-surface-2 p-1.5 shadow-xl cursor-pointer"
          >
            <img
              src={item.src}
              alt={item.alt}
              width={240}
              height={240}
              loading="lazy"
              decoding="async"
              className="h-24 w-24 shrink-0 rounded-lg object-cover md:h-32 md:w-32"
            />
          </motion.div>
        ))}
      </div>

      <div className="-ml-2 flex flex-row">
        {rowTwo.map((item, idx) => (
          <motion.div
            key={"collage-second-" + idx}
            style={{
              rotate: prefersReducedMotion ? 0 : COLLAGE_ROTATIONS_B[idx % COLLAGE_ROTATIONS_B.length],
            }}
            variants={imageVariants}
            whileHover="whileHover"
            whileTap="whileTap"
            className="mt-2 -mr-4 shrink-0 overflow-hidden rounded-xl border border-line bg-surface-2 p-1.5 shadow-xl cursor-pointer"
          >
            <img
              src={item.src}
              alt={item.alt}
              width={240}
              height={240}
              loading="lazy"
              decoding="async"
              className="h-24 w-24 shrink-0 rounded-lg object-cover md:h-32 md:w-32"
            />
          </motion.div>
        ))}
      </div>

      <div className="pointer-events-none absolute inset-y-0 left-0 z-[100] h-full w-14 bento-fade-left" />
      <div className="pointer-events-none absolute inset-y-0 right-0 z-[100] h-full w-14 bento-fade-right" />
    </div>
  );
};

export const SkeletonFour = ({ english = false }: { english?: boolean }) => {
  return (
    <div className="relative mt-4 flex h-[280px] sm:h-[310px] w-full flex-col items-center justify-center rounded-xl border border-line bg-surface overflow-hidden">
      <Globe className="h-full w-full" english={english} />
      <span className="bento-3d-badge pointer-events-none absolute bottom-3 end-3 rounded-full px-3 py-1 text-xs font-medium">
        {english ? "Interactive 3D · Three.js" : "سه‌بعدی تعاملی · Three.js"}
      </span>
    </div>
  );
};

/**
 * Interactive Three.js 3D Knowledge Core (replaces Cobe Globe in SkeletonFour).
 * Uses deterministic time-based evaluation, pointer-reactive damping,
 * strict obsidian & tangerine palette, and clean WebGL fallback.
 */
export const Globe = ({
  className,
  english = false,
}: {
  className?: string;
  english?: boolean;
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [webglReady, setWebglReady] = useState(true);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const reducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: "high-performance",
      });
    } catch {
      setWebglReady(false);
      return;
    }

    const width = Math.max(container.clientWidth, 320);
    const height = Math.max(container.clientHeight, 260);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(width, height, false);
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.18;
    renderer.domElement.className = "h-full w-full block";
    renderer.domElement.setAttribute(
      "aria-label",
      english
        ? "Interactive 3D Gamas knowledge core sculpture"
        : "مدل سه‌بعدی تعاملی هستهٔ دانش گاماس",
    );
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, width / height, 0.1, 100);
    camera.position.set(0, 0.2, 6.2);

    // Studio 3-point lighting tailored to Obsidian & Tangerine palette
    const ambient = new THREE.AmbientLight(0xf7f5f2, 0.55);
    scene.add(ambient);

    const keyLight = new THREE.DirectionalLight(0xff6b35, 2.8);
    keyLight.position.set(4.5, 3.8, 4.2);
    scene.add(keyLight);

    const rimLight = new THREE.DirectionalLight(0xffb38a, 2.1);
    rimLight.position.set(-4.2, -2.5, 3.0);
    scene.add(rimLight);

    const topFill = new THREE.PointLight(0xf7f5f2, 1.4, 18);
    topFill.position.set(0, 4.5, 2.5);
    scene.add(topFill);

    const rootGroup = new THREE.Group();
    scene.add(rootGroup);

    // 1. Inner glowing ember octahedron
    const innerGeo = new THREE.OctahedronGeometry(0.76, 0);
    const innerMat = new THREE.MeshStandardMaterial({
      color: 0xff6b35,
      emissive: 0xff6b35,
      emissiveIntensity: 0.75,
      roughness: 0.28,
      metalness: 0.35,
    });
    const innerCore = new THREE.Mesh(innerGeo, innerMat);
    rootGroup.add(innerCore);

    // 2. Faceted dark obsidian icosahedron shell
    const shellGeo = new THREE.IcosahedronGeometry(1.32, 0);
    const shellMat = new THREE.MeshStandardMaterial({
      color: 0x202020,
      roughness: 0.32,
      metalness: 0.72,
      flatShading: true,
      transparent: true,
      opacity: 0.88,
    });
    const shellMesh = new THREE.Mesh(shellGeo, shellMat);
    rootGroup.add(shellMesh);

    // 3. Crisp tangerine wireframe edges around shell
    const edgesGeo = new THREE.EdgesGeometry(shellGeo);
    const edgesMat = new THREE.LineBasicMaterial({
      color: 0xff6b35,
      transparent: true,
      opacity: 0.9,
    });
    const shellEdges = new THREE.LineSegments(edgesGeo, edgesMat);
    shellMesh.add(shellEdges);

    // 4. Sculptural orbital rings
    const ringGeoA = new THREE.TorusGeometry(2.05, 0.024, 16, 96);
    const ringMatA = new THREE.MeshStandardMaterial({
      color: 0xffb38a,
      emissive: 0xff6b35,
      emissiveIntensity: 0.35,
      roughness: 0.25,
      metalness: 0.8,
    });
    const ringA = new THREE.Mesh(ringGeoA, ringMatA);
    ringA.rotation.x = Math.PI * 0.36;
    ringA.rotation.y = Math.PI * 0.14;
    rootGroup.add(ringA);

    const ringGeoB = new THREE.TorusGeometry(2.38, 0.018, 16, 96);
    const ringMatB = new THREE.MeshStandardMaterial({
      color: 0x383838,
      roughness: 0.35,
      metalness: 0.85,
    });
    const ringB = new THREE.Mesh(ringGeoB, ringMatB);
    ringB.rotation.x = -Math.PI * 0.28;
    ringB.rotation.z = Math.PI * 0.22;
    rootGroup.add(ringB);

    // 5. Orbiting modular voxel knowledge nodes (echoing the Hero cube)
    const nodeGeo = new THREE.BoxGeometry(0.18, 0.18, 0.18);
    const nodeMatAccent = new THREE.MeshStandardMaterial({
      color: 0xff6b35,
      emissive: 0xff6b35,
      emissiveIntensity: 0.45,
      roughness: 0.25,
      metalness: 0.5,
    });
    const nodeMatIvory = new THREE.MeshStandardMaterial({
      color: 0xf7f5f2,
      roughness: 0.3,
      metalness: 0.4,
    });

    const nodeConfigs = [
      { radius: 2.05, speed: 0.55, phase: 0.0, tilt: 0.65, accent: true },
      { radius: 2.05, speed: 0.55, phase: 2.1, tilt: 0.65, accent: false },
      { radius: 2.05, speed: 0.55, phase: 4.2, tilt: 0.65, accent: true },
      { radius: 2.38, speed: -0.42, phase: 0.8, tilt: -0.55, accent: false },
      { radius: 2.38, speed: -0.42, phase: 2.9, tilt: -0.55, accent: true },
      { radius: 2.38, speed: -0.42, phase: 5.0, tilt: -0.55, accent: false },
    ];

    const nodes = nodeConfigs.map((cfg) => {
      const mesh = new THREE.Mesh(nodeGeo, cfg.accent ? nodeMatAccent : nodeMatIvory);
      rootGroup.add(mesh);
      return { mesh, ...cfg };
    });

    // Pointer-reactive target tilt
    const pointer = { targetX: 0, targetY: 0, currentX: 0, currentY: 0 };

    const onPointerMove = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect();
      const nx = (e.clientX - rect.left) / rect.width - 0.5;
      const ny = (e.clientY - rect.top) / rect.height - 0.5;
      pointer.targetX = ny * 0.6;
      pointer.targetY = nx * 0.85;
    };

    const onPointerLeave = () => {
      pointer.targetX = 0;
      pointer.targetY = 0;
    };

    container.addEventListener("pointermove", onPointerMove);
    container.addEventListener("pointerleave", onPointerLeave);

    // Deterministic frame evaluation separated from scene setup
    const evaluateFrame = (t: number) => {
      pointer.currentX += (pointer.targetX - pointer.currentX) * 0.08;
      pointer.currentY += (pointer.targetY - pointer.currentY) * 0.08;

      shellMesh.rotation.y = t * 0.36;
      shellMesh.rotation.x = Math.sin(t * 0.45) * 0.24;

      innerCore.rotation.y = -t * 0.68;
      innerCore.rotation.z = t * 0.42;

      ringA.rotation.z = t * 0.28;
      ringB.rotation.y = -t * 0.22;

      for (const n of nodes) {
        const angle = t * n.speed + n.phase;
        n.mesh.position.set(
          Math.cos(angle) * n.radius,
          Math.sin(angle) * n.radius * Math.sin(n.tilt),
          Math.sin(angle) * n.radius * Math.cos(n.tilt),
        );
        n.mesh.rotation.x = t * 0.9 + n.phase;
        n.mesh.rotation.y = t * 0.7 + n.phase;
      }

      rootGroup.rotation.x = pointer.currentX;
      rootGroup.rotation.y = pointer.currentY;

      renderer.render(scene, camera);
    };

    // Resize observer for fluid responsive container sizing
    const resizeObserver =
      typeof ResizeObserver !== "undefined"
        ? new ResizeObserver((entries) => {
            const entry = entries[0];
            if (!entry) return;
            const w = Math.max(Math.floor(entry.contentRect.width), 200);
            const h = Math.max(Math.floor(entry.contentRect.height), 200);
            camera.aspect = w / h;
            camera.updateProjectionMatrix();
            renderer.setSize(w, h, false);
            evaluateFrame(elapsedSeconds);
          })
        : null;
    resizeObserver?.observe(container);

    let rafId = 0;
    let elapsedSeconds = 0.85;
    const startMs = performance.now();

    // Always render an immediate crisp hero pose
    evaluateFrame(elapsedSeconds);

    if (!reducedMotion) {
      const tick = (nowMs: number) => {
        elapsedSeconds = 0.85 + (nowMs - startMs) / 1000;
        evaluateFrame(elapsedSeconds);
        rafId = window.requestAnimationFrame(tick);
      };
      rafId = window.requestAnimationFrame(tick);
    }

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      resizeObserver?.disconnect();
      container.removeEventListener("pointermove", onPointerMove);
      container.removeEventListener("pointerleave", onPointerLeave);
      innerGeo.dispose();
      innerMat.dispose();
      shellGeo.dispose();
      shellMat.dispose();
      edgesGeo.dispose();
      edgesMat.dispose();
      ringGeoA.dispose();
      ringMatA.dispose();
      ringGeoB.dispose();
      ringMatB.dispose();
      nodeGeo.dispose();
      nodeMatAccent.dispose();
      nodeMatIvory.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [english]);

  return (
    <div
      ref={containerRef}
      className={cn(
        "relative flex h-full w-full items-center justify-center bento-3d-stage",
        className,
      )}
    >
      {!webglReady && (
        <div className="bento-3d-fallback flex h-36 w-36 items-center justify-center rounded-full border border-line text-xs text-ink-muted">
          3D Core
        </div>
      )}
    </div>
  );
};
