import { useEffect, useRef, useState } from "react";
import {
  createGamasHeroScene,
  type Hero3DController,
  type Hero3DMode,
} from "./gamasHeroScene";

interface Hero3DCanvasProps {
  mode: Hero3DMode;
  pointer: { x: number; y: number };
  fallbackImage: string;
  fallbackAlt: string;
}

function supportsWebGL(): boolean {
  if (typeof window === "undefined" || typeof document === "undefined") return false;
  try {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
    if (!gl) return false;
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return true;
  } catch {
    return false;
  }
}

export default function Hero3DCanvas({
  mode,
  pointer,
  fallbackImage,
  fallbackAlt,
}: Hero3DCanvasProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const controllerRef = useRef<Hero3DController | null>(null);
  const [fallback, setFallback] = useState<boolean>(() => !supportsWebGL());
  // The scene is built once; later mode updates flow through controller
  // methods (see the setMode effect below), so the constructor reads the
  // latest mode through a ref instead of becoming a dependency.
  const modeRef = useRef(mode);
  useEffect(() => {
    modeRef.current = mode;
  });

  useEffect(() => {
    if (fallback || !hostRef.current) return;
    const reducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const ctrl = createGamasHeroScene(hostRef.current, {
      initialMode: modeRef.current,
      reducedMotion,
      onContextLost: () => setFallback(true),
    });

    if (!ctrl) {
      setFallback(true);
      return;
    }

    controllerRef.current = ctrl;
    return () => {
      ctrl.dispose();
      controllerRef.current = null;
    };
    // Mount once; subsequent mode/pointer updates flow through controller methods.
  }, [fallback]);

  useEffect(() => {
    controllerRef.current?.setMode(mode);
  }, [mode]);

  useEffect(() => {
    controllerRef.current?.setPointer(pointer.x, pointer.y);
  }, [pointer.x, pointer.y]);

  if (fallback) {
    return (
      <div className="hero-3d-fallback">
        <img
          className="hero-icon"
          src={fallbackImage}
          alt={fallbackAlt}
          width={1024}
          height={1024}
          loading="eager"
          decoding="async"
        />
      </div>
    );
  }

  return (
    <div
      ref={hostRef}
      className="hero-3d-stage"
      aria-hidden="true"
      data-testid="gamas-hero-3d"
    />
  );
}
