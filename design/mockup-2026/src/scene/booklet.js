// booklet.js — the «کاغذی» hero diorama.
// Construction follows knowledge.style-papercraft: the booklet is built from
// sheets with visible boundaries and small thickness, fold behaviour belongs to
// the model (pages pivot on the spine of an RTL book — right-to-left flipping),
// and printed colour is selective (one warm accent, one cool, one highlighter).
// Lighting comes from rigs/studio-daylight.js (adapted studio record).
// Interaction contract for capture: window.__sceneReady, window.__viewer,
// window.__booklet (flip / reset / state).
import * as THREE from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { createStudioRig } from "../rigs/studio-daylight.js";
import { cardTexture, coverPlateTexture, deskStickerTexture, deskTexture, endpaperTexture, pageTexture } from "./textures.js";

const M = THREE.MathUtils;

const PALETTE = {
  sheet: 0xfbf6ec,
  sheetEdge: 0xe6d8bd,
  sheet2: 0xf3ead9,
  kraft: 0xcdb48e,
  cover: 0xc2490f,
  coverDeep: 0x8f3208,
  ink: 0x33231a,
  desk: 0xece3d2,
};

const easeInOut = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

/* A print map for the underside face of a sheet: after the sheet flips by PI,
   this face becomes the visible top, so its print must be pre-rotated 180°. */
function flippedPrint(map) {
  const t = map.clone();
  t.center.set(0.5, 0.5);
  t.rotation = Math.PI;
  t.needsUpdate = true;
  return t;
}

function paperMaterial(color, opts = {}) {
  return new THREE.MeshStandardMaterial({
    color,
    roughness: 0.66,
    metalness: 0,
    ...opts,
  });
}

/* A flipping sheet: a pivot group at the spine plus the thin sheet mesh. */
function makeSheet({ width, height, thickness, materials, pivotY, restAngle }) {
  const group = new THREE.Group();
  group.position.y = pivotY;
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(width, thickness, height), materials);
  mesh.position.set(width / 2 + thickness / 2, 0, 0);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  group.add(mesh);
  group.rotation.z = restAngle;
  return { group, mesh, restAngle, current: restAngle, flipping: null };
}

export function createScene(container) {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Adaptive quality: on software renderers (headless capture, weak devices)
  // drop the expensive paths — the papercraft look survives flat shadows.
  const glProbe = document.createElement("canvas").getContext("webgl2") || document.createElement("canvas").getContext("webgl");
  let softwareGL = false;
  try {
    const ext = glProbe?.getExtension("WEBGL_debug_renderer_info");
    const gpu = ext ? glProbe.getParameter(ext.UNMASKED_RENDERER_WEBGL) : "";
    softwareGL = /swiftshader|llvmpipe|software/i.test(String(gpu));
  } catch {}
  glProbe?.getExtension("WEBGL_lose_context")?.loseContext();

  const renderer = new THREE.WebGLRenderer({ antialias: !softwareGL, alpha: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, softwareGL ? 1 : 1.75));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = softwareGL ? THREE.BasicShadowMap : THREE.PCFSoftShadowMap;
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.toneMappingExposure = 1.0;
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 60);

  const rig = createStudioRig(scene, renderer);

  // ---- desk (the craft table) --------------------------------------------
  const deskGeo = new RoundedBoxGeometry(14, 0.36, 9.4, 3, 0.16);
  const deskMat = paperMaterial(PALETTE.desk, { map: deskTexture(), roughness: 0.8 });
  const desk = new THREE.Mesh(deskGeo, deskMat);
  desk.position.y = -0.18;
  desk.receiveShadow = true;
  scene.add(desk);

  const sticker = new THREE.Mesh(
    new THREE.PlaneGeometry(0.66, 0.66),
    paperMaterial(0xffffff, { map: deskStickerTexture(), roughness: 0.6 }),
  );
  sticker.rotation.set(-Math.PI / 2, 0, -0.3);
  sticker.position.set(-3.5, 0.011, -1.15);
  sticker.castShadow = true;
  scene.add(sticker);

  // ---- the booklet (RTL: spine along Z at x=0, pages flip right -> left) --
  const booklet = new THREE.Group();
  booklet.position.y = 0.02;
  booklet.rotation.y = 0.09;
  scene.add(booklet);

  const backCover = new THREE.Mesh(
    new RoundedBoxGeometry(3.0, 0.09, 3.75, 2, 0.05),
    paperMaterial(PALETTE.kraft),
  );
  backCover.position.y = 0.045;
  backCover.castShadow = true;
  backCover.receiveShadow = true;
  booklet.add(backCover);

  const PIVOT_Y = 0.1;
  const pageW = 2.62;
  const pageH = 3.42;
  const pageT = 0.03;
  const pageTex = [pageTexture(0), pageTexture(1), pageTexture(2)];
  const pageSideMat = paperMaterial(PALETTE.sheetEdge, { roughness: 0.72 });

  const rightStack = []; // flip groups, index 0 = top of the right pile
  const leftStack = [];

  const cover = makeSheet({
    width: 2.92,
    height: 3.72,
    thickness: 0.085,
    // outer face = printed orange cover, inner face = printed endpaper:
    // when the cover lands on the left pile it must read as a lined sheet,
    // not an orange slab (style-papercraft: layered panels stay readable).
    materials: [
      paperMaterial(PALETTE.coverDeep, { roughness: 0.58 }),
      paperMaterial(PALETTE.coverDeep, { roughness: 0.58 }),
      paperMaterial(PALETTE.cover, { roughness: 0.58 }),
      paperMaterial(0xffffff, { map: flippedPrint(endpaperTexture()), roughness: 0.7 }),
      paperMaterial(PALETTE.coverDeep, { roughness: 0.58 }),
      paperMaterial(PALETTE.coverDeep, { roughness: 0.58 }),
    ],
    pivotY: PIVOT_Y + 0.28,
    restAngle: 0.03,
  });
  const plate = new THREE.Mesh(
    new THREE.PlaneGeometry(1.55, 1.95),
    paperMaterial(0xffffff, { map: coverPlateTexture(), roughness: 0.62 }),
  );
  // pasted on the outer face of the closed front cover (+y before flipping)
  plate.rotation.x = -Math.PI / 2;
  plate.position.set(1.5, 0.046, 0);
  cover.mesh.add(plate);
  booklet.add(cover.group);
  rightStack.push(cover);

  for (let i = 0; i < 6; i++) {
    const tex = pageTex[i % 3];
    const mats = [
      pageSideMat,
      pageSideMat,
      paperMaterial(0xffffff, { map: tex }),
      paperMaterial(0xffffff, { map: flippedPrint(tex) }),
      pageSideMat,
      pageSideMat,
    ];
    const page = makeSheet({
      width: pageW,
      height: pageH,
      thickness: pageT,
      materials: mats,
      pivotY: PIVOT_Y,
      restAngle: 0.02,
    });
    booklet.add(page.group);
    rightStack.push(page);
  }

  function layoutStacks() {
    // fan angles: index 0 is the top sheet of each pile
    rightStack.forEach((s, i) => {
      if (!s.flipping) {
        s.restAngle = 0.024 + i * 0.017;
        s.group.rotation.z = s.restAngle;
        s.group.position.y = PIVOT_Y + 0.02 + (rightStack.length - 1 - i) * 0.012;
      }
    });
    leftStack.forEach((s, i) => {
      if (!s.flipping) {
        s.restAngle = Math.PI - 0.024 - i * 0.017;
        s.group.rotation.z = s.restAngle;
        s.group.position.y = PIVOT_Y + 0.02 + (leftStack.length - 1 - i) * 0.012;
      }
    });
  }
  layoutStacks();

  let flipDir = 1; // 1 = right->left, -1 = back
  let flipCooldown = 0;
  let autoTimer = reducedMotion ? Infinity : 1.6;

  function flipPage() {
    const pool = flipDir === 1 ? rightStack : leftStack;
    // the cover only ever moves in the scripted intro — never via flips
    const idx = pool.findIndex((s) => s !== cover);
    if (idx === -1) {
      flipDir *= -1;
      return;
    }
    const sheet = pool[idx];
    pool.splice(idx, 1);
    const dest = flipDir === 1 ? leftStack : rightStack;
    const from = sheet.group.rotation.z;
    sheet.flipping = { from, to: null, t: 0, dur: 0.9, dest, destIdx: flipDir === 1 ? dest.length : dest.length };
    dest.push(sheet);
    layoutStacks(); // retarget rests of the others
    sheet.flipping.to = flipDir === 1 ? Math.PI - 0.024 - (dest.length - 1) * 0.017 : 0.024 + (dest.length - 1) * 0.017;
    flipCooldown = 0.45;
  }

  // ---- props ---------------------------------------------------------------
  const floaters = [];

  function addIndexCard(x, y, z, rotY, rotZ, variant) {
    const card = new THREE.Mesh(
      new THREE.BoxGeometry(1.52, 0.032, 1.04),
      [
        paperMaterial(PALETTE.sheetEdge), paperMaterial(PALETTE.sheetEdge),
        paperMaterial(0xffffff, { map: cardTexture(variant) }), paperMaterial(0xffffff, { map: cardTexture(variant) }),
        paperMaterial(PALETTE.sheetEdge), paperMaterial(PALETTE.sheetEdge),
      ],
    );
    card.position.set(x, y, z);
    card.rotation.set(0, rotY, rotZ);
    card.castShadow = true;
    scene.add(card);
    floaters.push({ mesh: card, baseY: y, phase: x * 1.7 + z, amp: 0.07, speed: 0.8 });
    return card;
  }
  addIndexCard(-2.35, 1.5, 1.05, 0.3, 0.1, 0);
  addIndexCard(2.35, 1.85, 0.2, -0.35, -0.09, 1);
  addIndexCard(1.4, 2.75, -1.4, -0.14, 0.07, 2);

  // paper stack, front corner
  const stackSheets = [
    { s: [1.9, 0.05, 2.5], r: 0.14, c: PALETTE.sheet2, y: 0.09 },
    { s: [1.8, 0.05, 2.4], r: 0.05, c: PALETTE.sheet, y: 0.14 },
    { s: [1.7, 0.05, 2.3], r: -0.03, c: PALETTE.kraft, y: 0.19 },
  ];
  const stackGroup = new THREE.Group();
  stackGroup.position.set(3.05, 0, 2.35);
  stackSheets.forEach(({ s, r, c, y }) => {
    const m = new THREE.Mesh(new THREE.BoxGeometry(...s), paperMaterial(c));
    m.position.y = y;
    m.rotation.y = r;
    m.castShadow = true;
    m.receiveShadow = true;
    stackGroup.add(m);
  });
  scene.add(stackGroup);

  // pen
  const pen = new THREE.Group();
  const penBody = new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 1.5, 20), paperMaterial(PALETTE.ink, { roughness: 0.4 }));
  const penTip = new THREE.Mesh(new THREE.ConeGeometry(0.05, 0.22, 20), paperMaterial(0xd8c8b4, { roughness: 0.5 }));
  const penRing = new THREE.Mesh(new THREE.CylinderGeometry(0.055, 0.055, 0.14, 20), paperMaterial(PALETTE.cover));
  penTip.position.y = -0.86;
  penRing.position.y = 0.5;
  pen.add(penBody, penTip, penRing);
  pen.rotation.set(Math.PI / 2 - 0.04, 0.55, 0.25);
  pen.position.set(-2.9, 0.13, 2.1);
  pen.traverse((o) => { o.castShadow = true; });
  scene.add(pen);

  // paper plane
  const planeGeo = new THREE.BufferGeometry();
  const v = new Float32Array([
    1.3, 0, 0, -0.8, 0.42, 0.72, -0.75, 0, 0,
    1.3, 0, 0, -0.75, 0, 0, -0.8, 0.42, -0.72,
    1.3, 0, 0, -0.8, 0.42, -0.72, -0.68, -0.16, 0,
    1.3, 0, 0, -0.68, -0.16, 0, -0.8, 0.42, 0.72,
  ]);
  planeGeo.setAttribute("position", new THREE.BufferAttribute(v, 3));
  planeGeo.computeVertexNormals();
  const plane = new THREE.Mesh(planeGeo, paperMaterial(0xffffff, { roughness: 0.62, flatShading: true, side: THREE.DoubleSide }));
  plane.scale.setScalar(0.62);
  plane.position.set(-2.3, 2.5, -1.5);
  plane.rotation.set(0.15, 0.7, -0.18);
  plane.castShadow = true;
  scene.add(plane);
  floaters.push({ mesh: plane, baseY: 2.5, phase: 2.4, amp: 0.12, speed: 0.55, orbit: 0.45 });

  // cut-paper clouds
  const cloudMat = paperMaterial(0xfdfaf3, { roughness: 0.75 });
  const clouds = [];
  function addCloud(x, y, z, s) {
    const g = new THREE.Group();
    [[0, 0, 0, 0.55], [0.5, 0.1, 0.1, 0.42], [-0.5, 0.06, -0.05, 0.38]].forEach(([cx, cy, cz, r]) => {
      const b = new THREE.Mesh(new THREE.SphereGeometry(r, 18, 14), cloudMat);
      b.position.set(cx, cy, cz);
      b.scale.y = 0.42;
      b.castShadow = true;
      g.add(b);
    });
    g.position.set(x, y, z);
    g.scale.setScalar(s);
    scene.add(g);
    clouds.push({ g, baseX: x, speed: 0.16 + s * 0.06 });
  }
  addCloud(-4.2, 3.7, -2.3, 1.0);
  addCloud(4.4, 4.1, -2.8, 0.8);

  // ---- camera & interaction ------------------------------------------------
  const TARGET = new THREE.Vector3(0, 0.72, 0);
  const orbit = { radius: 9.9, phi: M.degToRad(57), theta: M.degToRad(-30) };
  const orbitTarget = { ...orbit };
  const BASE_VFOV = M.degToRad(34);
  const HFOV_TAN = Math.tan(BASE_VFOV / 2) * 1.28; // horizontal half-tan at the desktop stage aspect
  const VIEWS = {
    overview: { radius: 9.9, phi: M.degToRad(57), theta: M.degToRad(-30) },
    closeup: { radius: 6.1, phi: M.degToRad(52), theta: M.degToRad(-22) },
    top: { radius: 9.2, phi: M.degToRad(34), theta: M.degToRad(-12) },
  };

  function applyCamera() {
    const p = new THREE.Vector3().setFromSphericalCoords(orbit.radius, orbit.phi, orbit.theta).add(TARGET);
    camera.position.copy(p);
    camera.lookAt(TARGET);
  }

  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let hoverCooldown = 0;
  let bookletHovered = false;
  const bookletMeshes = [cover.mesh, backCover, ...rightStack, ...leftStack].map((s) => s.mesh || s);

  function onPointerDown(e) {
    dragging = true;
    lastX = e.clientX;
    lastY = e.clientY;
    renderer.domElement.setPointerCapture?.(e.pointerId);
  }
  function onPointerMove(e) {
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    raycaster.setFromCamera(pointer, camera);
    bookletHovered = raycaster.intersectObjects(bookletMeshes, false).length > 0;
    renderer.domElement.style.cursor = bookletHovered ? "grab" : dragging ? "grabbing" : "default";
    if (!dragging) return;
    const dx = e.clientX - lastX;
    const dy = e.clientY - lastY;
    lastX = e.clientX;
    lastY = e.clientY;
    orbitTarget.theta = M.clamp(orbitTarget.theta - dx * 0.005, M.degToRad(-78), M.degToRad(30));
    orbitTarget.phi = M.clamp(orbitTarget.phi + dy * 0.004, M.degToRad(36), M.degToRad(74));
  }
  function onPointerUp() {
    dragging = false;
  }

  renderer.domElement.style.touchAction = "pan-y";
  renderer.domElement.addEventListener("pointerdown", onPointerDown);
  renderer.domElement.addEventListener("pointermove", onPointerMove);
  renderer.domElement.addEventListener("pointerup", onPointerUp);
  renderer.domElement.addEventListener("pointerleave", onPointerUp);

  // ---- loop ----------------------------------------------------------------
  const clock = new THREE.Clock();
  let running = false;
  let rafId = 0;
  let elapsed = 0;
  let coverOpened = reducedMotion;
  if (coverOpened) {
    cover.group.rotation.z = Math.PI - 0.03;
    const i = rightStack.indexOf(cover);
    if (i !== -1) {
      rightStack.splice(i, 1);
      leftStack.push(cover);
      layoutStacks();
    }
  }
  let introCoverFlip = null;

  function tickFrame() {
    const dt = Math.min(clock.getDelta(), 0.05);
    elapsed += dt;

    // intro: open the front cover once
    if (!coverOpened && elapsed > 0.55 && !introCoverFlip && !cover.flipping) {
      const i = rightStack.indexOf(cover);
      if (i !== -1) {
        rightStack.splice(i, 1);
        cover.flipping = { from: cover.group.rotation.z, to: Math.PI - 0.024, t: 0, dur: 1.25, dest: leftStack, destIdx: 0 };
        leftStack.push(cover);
        coverOpened = true;
        layoutStacks();
        cover.flipping.to = Math.PI - 0.024 - 0 * 0.017;
      }
    }

    // auto page flips
    flipCooldown = Math.max(0, flipCooldown - dt);
    autoTimer -= dt;
    if (autoTimer <= 0 && flipCooldown === 0 && !dragging) {
      const pool = flipDir === 1 ? rightStack : leftStack;
      const movable = pool.filter((s) => s !== cover);
      if (movable.length === 0) flipDir *= -1;
      else flipPage();
      autoTimer = 2.5;
    }

    // animate flips
    for (const s of [cover, ...rightStack, ...leftStack]) {
      if (s.flipping) {
        s.flipping.t += dt;
        const p = Math.min(s.flipping.t / s.flipping.dur, 1);
        s.group.rotation.z = M.lerp(s.flipping.from, s.flipping.to, easeInOut(p));
        if (p >= 1) {
          s.restAngle = s.flipping.to;
          s.flipping = null;
          layoutStacks();
        }
      }
    }

    // booklet idle float
    if (!reducedMotion) {
      booklet.position.y = 0.02 + Math.sin(elapsed * 0.85) * 0.045;
      booklet.rotation.z = Math.sin(elapsed * 0.5) * 0.012;
    }

    // hover flip
    hoverCooldown = Math.max(0, hoverCooldown - dt);
    if (bookletHovered && hoverCooldown === 0 && !dragging && flipCooldown === 0) {
      flipPage();
      hoverCooldown = 0.75;
    }

    // floaters
    for (const f of floaters) {
      if (reducedMotion) continue;
      f.mesh.position.y = f.baseY + Math.sin(elapsed * f.speed + f.phase) * f.amp;
      if (f.orbit) {
        f.mesh.position.x = -2.3 + Math.cos(elapsed * 0.3) * f.orbit;
        f.mesh.position.z = -1.5 + Math.sin(elapsed * 0.3) * f.orbit * 0.6;
        f.mesh.rotation.y = 0.7 + Math.sin(elapsed * 0.3) * 0.3;
      }
    }
    if (!reducedMotion) {
      for (const c of clouds) {
        c.g.position.x = c.baseX + Math.sin(elapsed * c.speed) * 0.6;
      }
    }

    // camera damping
    orbit.radius = M.lerp(orbit.radius, orbitTarget.radius, 0.08);
    orbit.phi = M.lerp(orbit.phi, orbitTarget.phi, 0.1);
    orbit.theta = M.lerp(orbit.theta, orbitTarget.theta, 0.1);
    applyCamera();

    renderer.render(scene, camera);
  }

  function loop() {
    if (!running) return;
    rafId = requestAnimationFrame(loop);
    tickFrame();
  }
  function setRunning(on) {
    if (on && !running) {
      running = true;
      clock.getDelta();
      loop();
    } else if (!on && running) {
      running = false;
      cancelAnimationFrame(rafId);
    }
  }

  const io = new IntersectionObserver(
    (entries) => setRunning(entries.some((e) => e.isIntersecting) && document.visibilityState === "visible"),
    { threshold: 0.02 },
  );
  io.observe(container);
  document.addEventListener("visibilitychange", () =>
    setRunning(document.visibilityState === "visible"),
  );

  // resize — keep the horizontal framing constant across stage aspect ratios
  function resize() {
    const w = container.clientWidth || 1;
    const h = container.clientHeight || 1;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    const vfov = 2 * Math.atan(HFOV_TAN / Math.max(camera.aspect, 0.4));
    camera.fov = M.clamp(M.radToDeg(vfov), 26, 52);
    camera.updateProjectionMatrix();
  }
  const ro = new ResizeObserver(resize);
  ro.observe(container);
  resize();

  // first paint + viewer contract
  applyCamera();
  renderer.render(scene, camera);
  window.__sceneReady = true;
  window.__viewer = {
    views: Object.keys(VIEWS),
    setView(name, snap = false) {
      const v = VIEWS[name];
      if (!v) return;
      Object.assign(orbitTarget, v);
      if (snap) Object.assign(orbit, v);
    },
  };
  window.__booklet = {
    flip: () => flipPage(),
    get state() {
      return {
        right: rightStack.length,
        left: leftStack.length,
        dir: flipDir,
        opened: coverOpened && !cover.flipping,
        flipping: [cover, ...rightStack, ...leftStack].some((s) => s.flipping),
      };
    },
  };

  return {
    dispose() {
      setRunning(false);
      io.disconnect();
      ro.disconnect();
      rig.dispose();
      renderer.dispose();
      renderer.domElement.remove();
      delete window.__sceneReady;
      delete window.__viewer;
      delete window.__booklet;
    },
  };
}
