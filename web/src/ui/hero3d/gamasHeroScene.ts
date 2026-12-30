import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

export type Hero3DMode = "booklet" | "review" | "summary";

export interface Hero3DController {
  setMode: (mode: Hero3DMode) => void;
  setPointer: (nx: number, ny: number) => void;
  dispose: () => void;
}

/** Deterministic PRNG (mulberry32) so particle layout is reproducible. */
function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** Create a rounded rectangle THREE.Shape centered at (0, 0). */
function roundedRectShape(w: number, h: number, r: number): THREE.Shape {
  const hw = w / 2;
  const hh = h / 2;
  const radius = Math.min(r, hw, hh);
  const s = new THREE.Shape();
  s.moveTo(-hw + radius, -hh);
  s.lineTo(hw - radius, -hh);
  s.quadraticCurveTo(hw, -hh, hw, -hh + radius);
  s.lineTo(hw, hh - radius);
  s.quadraticCurveTo(hw, hh, hw - radius, hh);
  s.lineTo(-hw + radius, hh);
  s.quadraticCurveTo(-hw, hh, -hw, hh - radius);
  s.lineTo(-hw, -hh + radius);
  s.quadraticCurveTo(-hw, -hh, -hw + radius, -hh);
  return s;
}

/** Procedural warm-paper editorial page texture (zero external image downloads). */
function createPageTexture(variant: "booklet" | "source"): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 384;
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.fillStyle = variant === "booklet" ? "#FFFCF7" : "#F3EEE7";
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    // Subtle top ECG divider rule
    ctx.strokeStyle = "rgba(184, 64, 12, 0.35)";
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(36, 46);
    ctx.lineTo(190, 46);
    ctx.lineTo(205, 28);
    ctx.lineTo(222, 64);
    ctx.lineTo(238, 38);
    ctx.lineTo(250, 46);
    ctx.lineTo(476, 46);
    ctx.stroke();

    // Editorial title bar + peach highlighter accent (RTL aligned on right)
    ctx.fillStyle = "rgba(255, 201, 163, 0.72)";
    ctx.fillRect(300, 74, 172, 16);
    ctx.fillStyle = "rgba(26, 14, 8, 0.85)";
    ctx.fillRect(268, 70, 204, 12);

    // Clean structured study lines
    const lineWidths = [360, 310, 390, 270, 340, 290, 370];
    lineWidths.forEach((lw, idx) => {
      const y = 118 + idx * 28;
      ctx.fillStyle = idx === 3 ? "rgba(184, 64, 12, 0.24)" : "rgba(26, 14, 8, 0.13)";
      ctx.fillRect(472 - lw, y, lw, idx === 3 ? 9 : 7);
    });

    // Citation badge chip at bottom-left
    ctx.fillStyle = "rgba(255, 236, 224, 0.95)";
    ctx.strokeStyle = "rgba(184, 64, 12, 0.45)";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    ctx.roundRect(38, 318, 126, 30, 15);
    ctx.fill();
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

/** Recursively dispose all GPU geometries, materials, and textures. */
function disposeObject(root: THREE.Object3D) {
  root.traverse((obj) => {
    const mesh = obj as THREE.Mesh;
    if (mesh.geometry) {
      mesh.geometry.dispose();
    }
    if (mesh.material) {
      const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
      for (const mat of mats) {
        for (const value of Object.values(mat)) {
          if (value && typeof value === "object" && "isTexture" in value) {
            (value as THREE.Texture).dispose();
          }
        }
        mat.dispose();
      }
    }
  });
}

export function createGamasHeroScene(
  container: HTMLElement,
  options: {
    initialMode: Hero3DMode;
    reducedMotion: boolean;
    onContextLost?: () => void;
  },
): Hero3DController | null {
  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
  } catch {
    return null;
  }

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.06;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.domElement.style.width = "100%";
  renderer.domElement.style.height = "100%";
  renderer.domElement.style.display = "block";
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();

  // Studio PMREM reflections (zero network HDRI fetches)
  const pmrem = new THREE.PMREMGenerator(renderer);
  const roomEnv = new RoomEnvironment();
  const envRT = pmrem.fromScene(roomEnv, 0.04);
  roomEnv.dispose();
  scene.environment = envRT.texture;

  const camera = new THREE.PerspectiveCamera(32, 1, 0.1, 60);
  camera.position.set(0.35, 3.05, 5.55);
  camera.lookAt(0, 0.18, 0);

  // Studio three-point lighting calibrated for warm paper & dark ceramic
  const hemi = new THREE.HemisphereLight(0xfffaf3, 0xd9c5b2, 0.9);
  scene.add(hemi);

  const keyLight = new THREE.DirectionalLight(0xfff6ec, 2.25);
  keyLight.position.set(3.8, 6.2, 4.2);
  keyLight.castShadow = true;
  keyLight.shadow.mapSize.set(1024, 1024);
  keyLight.shadow.camera.near = 1;
  keyLight.shadow.camera.far = 18;
  keyLight.shadow.camera.left = -3.6;
  keyLight.shadow.camera.right = 3.6;
  keyLight.shadow.camera.top = 3.6;
  keyLight.shadow.camera.bottom = -3.6;
  keyLight.shadow.bias = -0.0005;
  keyLight.shadow.radius = 4;
  scene.add(keyLight);

  const rimLight = new THREE.DirectionalLight(0xd95a22, 1.15);
  rimLight.position.set(-4.2, 2.4, -2.6);
  scene.add(rimLight);

  // Ground shadow catcher
  const shadowPlane = new THREE.Mesh(
    new THREE.PlaneGeometry(10, 10),
    new THREE.ShadowMaterial({ opacity: 0.14 }),
  );
  shadowPlane.rotation.x = -Math.PI / 2;
  shadowPlane.position.y = -0.78;
  shadowPlane.receiveShadow = true;
  scene.add(shadowPlane);

  // Root architectural assembly
  const assembly = new THREE.Group();
  assembly.rotation.set(0.18, -0.34, 0.03);
  scene.add(assembly);

  // Shared sheet geometry (beveled paper slab)
  const sheetShape = roundedRectShape(2.95, 2.15, 0.14);
  const sheetGeo = new THREE.ExtrudeGeometry(sheetShape, {
    depth: 0.055,
    bevelEnabled: true,
    bevelThickness: 0.015,
    bevelSize: 0.015,
    bevelSegments: 3,
  });
  sheetGeo.rotateX(-Math.PI / 2);

  // Layer 1 (Bottom): Raw source material sheet
  const sourceTex = createPageTexture("source");
  const bottomGroup = new THREE.Group();
  const bottomMesh = new THREE.Mesh(
    sheetGeo,
    new THREE.MeshStandardMaterial({
      color: 0xf3eee7,
      roughness: 0.88,
      metalness: 0.02,
    }),
  );
  bottomMesh.castShadow = true;
  bottomMesh.receiveShadow = true;
  bottomGroup.add(bottomMesh);

  const sourceFace = new THREE.Mesh(
    new THREE.PlaneGeometry(2.74, 1.96),
    new THREE.MeshStandardMaterial({
      map: sourceTex,
      roughness: 0.9,
      metalness: 0.0,
    }),
  );
  sourceFace.rotation.x = -Math.PI / 2;
  sourceFace.position.y = 0.072;
  sourceFace.receiveShadow = true;
  bottomGroup.add(sourceFace);
  bottomGroup.position.set(-0.14, -0.38, -0.08);
  bottomGroup.rotation.y = 0.08;
  assembly.add(bottomGroup);

  // Layer 2 (Middle): Cited study booklet with burnt-terracotta binding spine
  const bookletTex = createPageTexture("booklet");
  const midGroup = new THREE.Group();
  const midMesh = new THREE.Mesh(
    sheetGeo,
    new THREE.MeshStandardMaterial({
      color: 0xfffcf7,
      roughness: 0.82,
      metalness: 0.02,
    }),
  );
  midMesh.castShadow = true;
  midMesh.receiveShadow = true;
  midGroup.add(midMesh);

  const bookletFace = new THREE.Mesh(
    new THREE.PlaneGeometry(2.74, 1.96),
    new THREE.MeshStandardMaterial({
      map: bookletTex,
      roughness: 0.86,
      metalness: 0.0,
    }),
  );
  bookletFace.rotation.x = -Math.PI / 2;
  bookletFace.position.y = 0.072;
  bookletFace.receiveShadow = true;
  midGroup.add(bookletFace);

  // Terracotta spine binding along right (RTL) edge
  const spineMesh = new THREE.Mesh(
    new THREE.BoxGeometry(0.11, 0.092, 2.08),
    new THREE.MeshStandardMaterial({
      color: 0xb8400c,
      roughness: 0.45,
      metalness: 0.06,
    }),
  );
  spineMesh.position.set(1.44, 0.03, 0);
  spineMesh.castShadow = true;
  midGroup.add(spineMesh);

  // Subtle GLSL ECG pulse aura ring on the booklet surface
  const auraUniforms = {
    u_time: { value: 0 },
    u_accent: { value: new THREE.Color(0xb8400c) },
  };
  const auraMat = new THREE.ShaderMaterial({
    uniforms: auraUniforms,
    transparent: true,
    depthWrite: false,
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      precision mediump float;
      varying vec2 vUv;
      uniform float u_time;
      uniform vec3 u_accent;
      void main() {
        vec2 p = vUv * 2.0 - 1.0;
        float d = length(p);
        float wave = fract(u_time * 0.28);
        float ring = smoothstep(0.06, 0.0, abs(d - wave * 0.92)) * (1.0 - wave);
        float softGlow = smoothstep(0.85, 0.15, d) * 0.14;
        float alpha = (ring * 0.36 + softGlow) * smoothstep(1.0, 0.72, d);
        gl_FragColor = vec4(u_accent, alpha);
      }
    `,
  });
  const auraPlane = new THREE.Mesh(new THREE.PlaneGeometry(2.1, 2.1), auraMat);
  auraPlane.rotation.x = -Math.PI / 2;
  auraPlane.position.set(0, 0.076, 0);
  midGroup.add(auraPlane);

  midGroup.position.set(0.06, 0.04, 0.04);
  assembly.add(midGroup);

  // Layer 3 (Hero Focal Object): Ink-Ceramic Gamas Medallion + 3D ECG Waveform
  const medallionGroup = new THREE.Group();
  const tileShape = roundedRectShape(1.42, 1.42, 0.28);
  const tileGeo = new THREE.ExtrudeGeometry(tileShape, {
    depth: 0.2,
    bevelEnabled: true,
    bevelThickness: 0.055,
    bevelSize: 0.055,
    bevelSegments: 5,
  });
  tileGeo.center();

  const ceramicMat = new THREE.MeshPhysicalMaterial({
    color: 0x1a0e08,
    roughness: 0.22,
    metalness: 0.12,
    clearcoat: 0.75,
    clearcoatRoughness: 0.18,
  });
  const tileMesh = new THREE.Mesh(tileGeo, ceramicMat);
  tileMesh.castShadow = true;
  tileMesh.receiveShadow = true;
  medallionGroup.add(tileMesh);

  // Recessed burnt-terracotta bezel border
  const frameOuter = roundedRectShape(1.18, 1.18, 0.2);
  const frameHole = roundedRectShape(1.06, 1.06, 0.15);
  frameOuter.holes.push(frameHole);
  const bezelGeo = new THREE.ExtrudeGeometry(frameOuter, {
    depth: 0.032,
    bevelEnabled: true,
    bevelThickness: 0.008,
    bevelSize: 0.008,
    bevelSegments: 2,
  });
  bezelGeo.center();
  const accentMat = new THREE.MeshStandardMaterial({
    color: 0xc94912,
    emissive: 0x7a2604,
    emissiveIntensity: 0.45,
    roughness: 0.3,
    metalness: 0.25,
  });
  const bezelMesh = new THREE.Mesh(bezelGeo, accentMat);
  bezelMesh.position.z = 0.148;
  medallionGroup.add(bezelMesh);

  // 3D Extruded ECG Pulse Tube across the ceramic tile
  const ecgPoints = [
    new THREE.Vector3(-0.46, 0.0, 0.165),
    new THREE.Vector3(-0.22, 0.0, 0.165),
    new THREE.Vector3(-0.13, 0.14, 0.172),
    new THREE.Vector3(-0.04, -0.26, 0.175),
    new THREE.Vector3(0.06, 0.34, 0.182),
    new THREE.Vector3(0.16, -0.14, 0.172),
    new THREE.Vector3(0.24, 0.04, 0.168),
    new THREE.Vector3(0.46, 0.0, 0.165),
  ];
  const ecgCurve = new THREE.CatmullRomCurve3(ecgPoints, false, "catmullrom", 0.18);
  const ecgGeo = new THREE.TubeGeometry(ecgCurve, 64, 0.036, 12, false);
  const ecgMat = new THREE.MeshStandardMaterial({
    color: 0xff6b2b,
    emissive: 0xb8400c,
    emissiveIntensity: 0.9,
    roughness: 0.24,
    metalness: 0.15,
  });
  const ecgMesh = new THREE.Mesh(ecgGeo, ecgMat);
  medallionGroup.add(ecgMesh);

  // Tilt medallion toward viewer like a crafted desk artifact
  medallionGroup.position.set(0.08, 0.94, 0.24);
  medallionGroup.rotation.set(-0.22, 0.22, -0.04);
  assembly.add(medallionGroup);

  // Subtle GPU dust motes (seeded, brand terracotta + ink)
  const particleCount = 72;
  const rng = mulberry32(20261229);
  const pPos = new Float32Array(particleCount * 3);
  const pSeed = new Float32Array(particleCount);
  for (let i = 0; i < particleCount; i++) {
    pPos[i * 3] = (rng() - 0.5) * 5.2;
    pPos[i * 3 + 1] = (rng() - 0.25) * 3.0;
    pPos[i * 3 + 2] = (rng() - 0.5) * 3.2;
    pSeed[i] = rng() * Math.PI * 2;
  }
  const pGeo = new THREE.BufferGeometry();
  pGeo.setAttribute("position", new THREE.BufferAttribute(pPos, 3));
  pGeo.setAttribute("a_seed", new THREE.BufferAttribute(pSeed, 1));
  const particleUniforms = {
    u_time: { value: 0 },
    u_dpr: { value: renderer.getPixelRatio() },
    u_color: { value: new THREE.Color(0xb8400c) },
  };
  const pMat = new THREE.ShaderMaterial({
    uniforms: particleUniforms,
    transparent: true,
    depthWrite: false,
    vertexShader: `
      attribute float a_seed;
      uniform float u_time;
      uniform float u_dpr;
      varying float v_alpha;
      void main() {
        vec3 p = position;
        p.y += sin(u_time * 0.55 + a_seed) * 0.14;
        p.x += cos(u_time * 0.35 + a_seed * 1.3) * 0.08;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_PointSize = (18.0 / max(-mv.z, 1.0)) * u_dpr;
        v_alpha = 0.22 + 0.18 * sin(u_time * 0.8 + a_seed);
        gl_Position = projectionMatrix * mv;
      }
    `,
    fragmentShader: `
      precision mediump float;
      uniform vec3 u_color;
      varying float v_alpha;
      void main() {
        float d = length(gl_PointCoord - 0.5);
        if (d > 0.5) discard;
        float soft = smoothstep(0.5, 0.1, d);
        gl_FragColor = vec4(u_color, soft * v_alpha);
      }
    `,
  });
  const particles = new THREE.Points(pGeo, pMat);
  scene.add(particles);

  // State for smooth mode transitions & pointer parallax
  let mode: Hero3DMode = options.initialMode;
  const pointerGoal = { x: 0, y: 0 };
  const pointerCurr = { x: 0, y: 0 };
  let modeSpreadCurr = 0;

  const MODE_TARGETS: Record<Hero3DMode, { spread: number; yaw: number }> = {
    booklet: { spread: 0.0, yaw: -0.34 },
    review: { spread: 0.26, yaw: -0.18 },
    summary: { spread: -0.12, yaw: -0.46 },
  };
  let yawCurr = MODE_TARGETS[mode].yaw;

  const resize = () => {
    const rect = container.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width));
    const h = Math.max(1, Math.floor(rect.height));
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
    particleUniforms.u_dpr.value = renderer.getPixelRatio();
  };
  resize();

  const ro = new ResizeObserver(() => {
    resize();
    if (options.reducedMotion) renderer.render(scene, camera);
  });
  ro.observe(container);

  let isVisible = true;
  const io = new IntersectionObserver(
    (entries) => {
      isVisible = entries[0]?.isIntersecting ?? true;
    },
    { threshold: 0.05 },
  );
  io.observe(container);

  let isTabVisible = !document.hidden;
  const onVis = () => {
    isTabVisible = !document.hidden;
  };
  document.addEventListener("visibilitychange", onVis);

  const onLost = (e: Event) => {
    e.preventDefault();
    renderer.setAnimationLoop(null);
    options.onContextLost?.();
  };
  renderer.domElement.addEventListener("webglcontextlost", onLost);

  const evaluateFrame = (elapsed: number, dt: number) => {
    const damp = 1 - Math.exp(-5.5 * Math.min(dt, 0.05));
    pointerCurr.x += (pointerGoal.x - pointerCurr.x) * damp;
    pointerCurr.y += (pointerGoal.y - pointerCurr.y) * damp;

    const target = MODE_TARGETS[mode];
    modeSpreadCurr += (target.spread - modeSpreadCurr) * damp;
    yawCurr += (target.yaw - yawCurr) * damp;

    const floatY = options.reducedMotion ? 0 : Math.sin(elapsed * 1.15) * 0.055;
    const subtleRoll = options.reducedMotion ? 0 : Math.cos(elapsed * 0.85) * 0.02;

    assembly.rotation.y = yawCurr + pointerCurr.x * 0.22;
    assembly.rotation.x = 0.18 + pointerCurr.y * 0.11 + subtleRoll;

    bottomGroup.position.y = -0.38 - modeSpreadCurr * 0.55;
    midGroup.position.y = 0.04 + modeSpreadCurr * 0.12;
    medallionGroup.position.y = 0.94 + modeSpreadCurr * 0.45 + floatY;
    medallionGroup.rotation.y = 0.22 + (options.reducedMotion ? 0 : Math.sin(elapsed * 0.7) * 0.06);

    ecgMat.emissiveIntensity = options.reducedMotion
      ? 0.9
      : 0.78 + 0.28 * Math.sin(elapsed * 2.4);

    auraUniforms.u_time.value = options.reducedMotion ? 0.35 : elapsed;
    particleUniforms.u_time.value = options.reducedMotion ? 0 : elapsed;

    renderer.render(scene, camera);
  };

  // Render initial frame immediately (never blank)
  evaluateFrame(0.35, 0.016);

  const clock = new THREE.Clock();
  if (!options.reducedMotion) {
    renderer.setAnimationLoop(() => {
      if (!isVisible || !isTabVisible) return;
      const dt = clock.getDelta();
      evaluateFrame(clock.getElapsedTime(), dt);
    });
  }

  return {
    setMode(next) {
      mode = next;
      if (options.reducedMotion) {
        modeSpreadCurr = MODE_TARGETS[next].spread;
        yawCurr = MODE_TARGETS[next].yaw;
        evaluateFrame(0.35, 0.016);
      }
    },
    setPointer(nx, ny) {
      if (options.reducedMotion) return;
      pointerGoal.x = nx;
      pointerGoal.y = ny;
    },
    dispose() {
      renderer.setAnimationLoop(null);
      ro.disconnect();
      io.disconnect();
      document.removeEventListener("visibilitychange", onVis);
      renderer.domElement.removeEventListener("webglcontextlost", onLost);
      disposeObject(scene);
      envRT.dispose();
      pmrem.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}
