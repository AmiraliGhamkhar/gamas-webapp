"use client";

import { useEffect, useRef, type CSSProperties } from "react";
import "./GradientASCII.css";

const MAX_COLORS = 8;
const MAX_CLICKS = 4;
const MAX_TRAIL = 24;
const CLICK_LIFE = 1.2;
const TRAIL_LIFE = 0.7;
const TRAIL_STEP = 0.015;
const INTRO_SECONDS = 2.4;
const ATLAS_CELL_W = 60;
const ATLAS_CELL_H = 100;
const ATLAS_COLUMNS = 16;
const FONT_SCALE = 0.78;
const DEFAULT_COLORS = [
  "rgb(30 63 216)",
  "rgb(246 248 255)",
  "rgb(165 216 255)",
  "rgb(56 189 248)",
];
const DEFAULT_CHARACTERS = " =+xX0S8#@";
const DEFAULT_FONT =
  '"Geist Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

const SHAPES = { horizon: 0, pinch: 1, rise: 2, eclipse: 3 } as const;
const CLICK_EFFECTS = { none: 0, wave: 1, burst: 2 } as const;

export type GradientASCIIShape = keyof typeof SHAPES;
export type GradientASCIIClickEffect = keyof typeof CLICK_EFFECTS;

export interface GradientASCIIProps {
  colors?: string[];
  shape?: GradientASCIIShape;
  characters?: string;
  cellSize?: number;
  density?: number;
  glyphOpacity?: number;
  gradientOpacity?: number;
  glow?: number;
  depthOfField?: number;
  flicker?: number;
  softness?: number;
  scale?: number;
  flow?: number;
  speed?: number;
  grain?: number;
  variation?: number;
  mouseInteraction?: boolean;
  scrambleRadius?: number;
  clickEffect?: GradientASCIIClickEffect;
  intro?: boolean;
  lightMode?: boolean;
  fontFamily?: string;
  dpr?: number;
  className?: string;
  style?: CSSProperties;
}

const VERTEX = `#version 300 es
out vec2 vUv;
void main() {
  vec2 p = vec2(float((gl_VertexID << 1) & 2), float(gl_VertexID & 2));
  vUv = p;
  gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}`;

const COMMON = `
float hash12(vec2 p) {
  vec3 q = fract(vec3(p.xyx) * 0.1031);
  q += dot(q, q.yzx + 33.33);
  return fract((q.x + q.y) * q.z);
}

float valueNoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(hash12(i + vec2(0.0, 0.0)), hash12(i + vec2(1.0, 0.0)), u.x),
    mix(hash12(i + vec2(0.0, 1.0)), hash12(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

float fbm(vec2 p) {
  float v = 0.0;
  float a = 0.5;
  mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
  for (int i = 0; i < 4; i++) {
    v += a * valueNoise(p);
    p = rot * p * 2.03 + vec2(13.1, 7.7);
    a *= 0.5;
  }
  return v;
}
`;

const FIELD = `#version 300 es
precision highp float;
precision highp int;

in vec2 vUv;
out vec4 fragColor;

uniform float uTime;
uniform float uAspect;
uniform int uShape;
uniform float uSoftness;
uniform float uScale;
uniform float uFlow;
uniform float uVariation;
uniform vec3 uColors[${MAX_COLORS}];
uniform int uColorCount;

${COMMON}

vec3 sampleRamp(float t) {
  float x = clamp(t, 0.0, 1.0) * float(max(uColorCount - 1, 1));
  int idx = int(floor(x));
  int nextIdx = min(idx + 1, max(uColorCount - 1, 0));
  float f = smoothstep(0.0, 1.0, fract(x));
  return mix(uColors[idx], uColors[nextIdx], f);
}

void main() {
  vec2 p = vUv * 2.0 - 1.0;
  p.x *= uAspect;

  float seed = uVariation * 17.31;
  float t = uTime * 0.35;
  float invScale = 1.0 / max(uScale, 0.25);

  vec2 warp = vec2(
    fbm(p * 1.15 * invScale + vec2(t * 0.45, -t * 0.32) + seed) - 0.5,
    fbm(p * 1.15 * invScale + vec2(-t * 0.38, t * 0.41) + seed + 9.2) - 0.5
  ) * (0.42 * uFlow);

  vec2 q = (p + warp) * invScale;
  float soft = mix(0.18, 0.85, clamp(uSoftness, 0.0, 1.0));
  float intensity = 0.0;
  float rampPos = 0.0;

  if (uShape == 0) {
    // Horizon: luminous arc rising over a dark curved horizon
    float curve = -0.34 + 0.22 * q.x * q.x;
    float d = q.y - curve;
    float glowAbove = exp(-max(d, 0.0) / (0.36 + soft * 0.52));
    float darkBelow = smoothstep(-0.18 * soft, 0.08, d);
    float archFade = exp(-0.16 * q.x * q.x);
    intensity = glowAbove * darkBelow * archFade;
    rampPos = clamp(1.0 - max(d, 0.0) * 0.95 + 0.15 * warp.x, 0.0, 1.0);
  } else if (uShape == 1) {
    // Pinch: luminous band squeezed in the center
    float width = 0.16 + 0.34 * q.x * q.x + 0.18 * soft;
    float d = abs(q.y + 0.08 * sin(q.x * 2.2 + t));
    intensity = exp(-pow(d / max(width, 0.08), 1.65));
    rampPos = clamp(1.0 - d * 1.1 + 0.18 * abs(q.x), 0.0, 1.0);
  } else if (uShape == 2) {
    // Rise: radiant organic light ascending from the bottom-center plume
    float baseY = vUv.y + warp.y * 0.32;
    float sway = sin(q.x * 1.35 + t * 0.9 + seed) * 0.08 * uFlow;
    float column = exp(-0.34 * (q.x + sway) * (q.x + sway));
    float crest = fbm(vec2(q.x * 1.45 + t * 0.22 + seed, baseY * 1.6 - t * 0.42));
    float height = clamp(baseY - 0.14 * (crest - 0.5) * (0.4 + uFlow * 0.5), 0.0, 1.4);
    float vertical = exp(-pow(max(height, 0.0) / (0.54 + soft * 0.42), 1.45));
    float coreHotspot = exp(-1.15 * (q.x + sway) * (q.x + sway)) * exp(-height * 2.8);
    intensity = clamp(vertical * (0.34 + 0.68 * column) * (0.84 + 0.28 * crest), 0.0, 1.0);
    rampPos = clamp(intensity * 0.72 + coreHotspot * 0.42, 0.0, 1.0);
  } else {
    // Eclipse: glowing corona ring around a dark central disc
    float r = length(q);
    float radius = 0.52;
    float ring = exp(-pow((r - radius) / (0.14 + soft * 0.28), 2.0));
    float coreCut = smoothstep(radius - 0.12 * soft, radius + 0.04, r);
    intensity = ring * coreCut;
    rampPos = clamp(1.0 - abs(r - radius) * 1.6 + 0.15 * warp.y, 0.0, 1.0);
  }

  intensity = smoothstep(0.02, 0.98, clamp(intensity, 0.0, 1.0));
  vec3 col = sampleRamp(clamp(rampPos, 0.0, 1.0));
  fragColor = vec4(col, intensity);
}`;

const RENDER = `#version 300 es
precision highp float;
precision highp int;

in vec2 vUv;
out vec4 fragColor;

uniform sampler2D uField;
uniform sampler2D uAtlas;
uniform vec2 uResolution;
uniform float uTime;
uniform float uCellSize;
uniform float uDensity;
uniform float uGlyphOpacity;
uniform float uGradientOpacity;
uniform float uGlow;
uniform float uDepthOfField;
uniform float uFlicker;
uniform float uGrain;
uniform float uVariation;
uniform float uIntroProgress;
uniform int uShape;
uniform int uLightMode;
uniform int uCharCount;
uniform int uAtlasCols;
uniform int uAtlasRows;

uniform vec4 uTrail[${MAX_TRAIL}];
uniform int uTrailCount;
uniform float uScrambleRadius;
uniform vec4 uClicks[${MAX_CLICKS}];
uniform int uClickCount;
uniform int uClickEffect;

${COMMON}

float sampleGlyph(int glyphIdx, vec2 cellUv, float blurAmount) {
  int idx = clamp(glyphIdx, 0, max(uCharCount - 1, 0));
  int col = idx % uAtlasCols;
  int row = idx / uAtlasCols;
  vec2 tileSize = vec2(1.0 / float(uAtlasCols), 1.0 / float(uAtlasRows));
  // Flip local Y because WebGL vUv.y grows upward while 2D canvas atlas Y grows downward
  vec2 uprightUv = vec2(cellUv.x, 1.0 - cellUv.y);
  vec2 atlasUv = (vec2(float(col), float(row)) + clamp(uprightUv, 0.02, 0.98)) * tileSize;

  if (blurAmount <= 0.001) {
    return texture(uAtlas, atlasUv).a;
  }

  vec2 off = tileSize * (0.045 * blurAmount);
  float a = texture(uAtlas, atlasUv).a * 0.4;
  a += texture(uAtlas, atlasUv + vec2(off.x, 0.0)).a * 0.15;
  a += texture(uAtlas, atlasUv - vec2(off.x, 0.0)).a * 0.15;
  a += texture(uAtlas, atlasUv + vec2(0.0, off.y)).a * 0.15;
  a += texture(uAtlas, atlasUv - vec2(0.0, off.y)).a * 0.15;
  return a;
}

void main() {
  vec2 pixel = vUv * uResolution;
  float cellH = max(uCellSize, 6.0);
  float cellW = cellH * 0.6;
  vec2 cellDims = vec2(cellW, cellH);

  vec2 cellId = floor(pixel / cellDims);
  vec2 cellUv = fract(pixel / cellDims);
  vec2 cellCenterUv = (cellId + 0.5) * cellDims / uResolution;
  float aspect = uResolution.x / max(uResolution.y, 1.0);

  vec4 fieldPixel = texture(uField, vUv);
  vec4 fieldCell = texture(uField, clamp(cellCenterUv, 0.001, 0.999));

  // Intro reveal from light source outward
  float introOriginDist = vUv.y;
  if (uShape == 0) {
    introOriginDist = abs(vUv.y - 0.35) * 1.15 + abs(vUv.x - 0.5) * 0.35;
  } else if (uShape == 1) {
    introOriginDist = abs(vUv.y - 0.5) * 1.4 + abs(vUv.x - 0.5) * 0.4;
  } else if (uShape == 2) {
    introOriginDist = vUv.y * 0.85 + abs(vUv.x - 0.5) * 0.35;
  } else {
    introOriginDist = abs(length((vUv - 0.5) * vec2(aspect, 1.0)) - 0.26) * 1.6;
  }

  float cellNoise = hash12(cellId + uVariation * 31.7);
  float introEdge = uIntroProgress * 1.35 - introOriginDist * 0.72 - cellNoise * 0.22;
  float introAlpha = smoothstep(0.0, 0.28, introEdge);
  float introScramble = smoothstep(0.32, 0.0, introEdge) * step(0.01, introAlpha);

  float intensity = fieldCell.a * introAlpha;
  float bgIntensity = fieldPixel.a * introAlpha;

  // Pointer trail & click wave/burst scrambling
  float scramble = introScramble;
  vec2 cellNorm = vec2(cellCenterUv.x * aspect, cellCenterUv.y);

  for (int i = 0; i < ${MAX_TRAIL}; i++) {
    if (i >= uTrailCount) break;
    vec4 tr = uTrail[i];
    if (tr.z <= 0.0) continue;
    vec2 trNorm = vec2(tr.x * aspect, tr.y);
    float d = length(cellNorm - trNorm);
    float r = max(uScrambleRadius, 0.02);
    float influence = smoothstep(r, 0.0, d) * tr.z;
    scramble = max(scramble, influence);
  }

  if (uClickEffect != 0) {
    for (int i = 0; i < ${MAX_CLICKS}; i++) {
      if (i >= uClickCount) break;
      vec4 ck = uClicks[i];
      if (ck.z <= 0.0 || ck.z >= 1.0) continue;
      vec2 ckNorm = vec2(ck.x * aspect, ck.y);
      float d = length(cellNorm - ckNorm);
      float fade = 1.0 - ck.z;
      if (uClickEffect == 1) {
        // Expanding wave ring
        float waveR = ck.z * 0.78;
        float band = 0.095 + 0.04 * ck.z;
        float ring = smoothstep(band, 0.0, abs(d - waveR)) * fade;
        scramble = max(scramble, ring * 1.15);
      } else {
        // Radial burst patch
        float burstR = max(uScrambleRadius * 1.7, 0.14) * (0.4 + 0.6 * ck.z);
        float patchMask = smoothstep(burstR, 0.0, d) * fade;
        scramble = max(scramble, patchMask * 1.15);
      }
    }
  }

  // Density gating: brighter cells appear first
  float showThreshold = 1.0 - clamp(uDensity, 0.0, 1.0);
  float cellPresence = smoothstep(showThreshold * 0.65, showThreshold * 0.65 + 0.22, intensity + cellNoise * 0.14);

  // Subtle flicker between neighboring brightness glyphs
  float flickerTick = floor(uTime * 7.5 + cellNoise * 19.0);
  float flickRand = hash12(cellId + vec2(flickerTick, uVariation * 11.3));
  float flickOffset = (flickRand - 0.5) * 2.0 * clamp(uFlicker, 0.0, 1.0) * 1.35;

  float charFloat = intensity * float(max(uCharCount - 1, 1)) + flickOffset;
  if (scramble > 0.05) {
    float scrambleTick = floor(uTime * 18.0 + cellNoise * 23.0);
    float randGlyph = hash12(cellId + vec2(scrambleTick * 3.1, 5.7)) * float(max(uCharCount - 1, 1));
    charFloat = mix(charFloat, randGlyph, clamp(scramble, 0.0, 1.0));
  }

  int glyphIdx = clamp(int(round(charFloat)), 0, max(uCharCount - 1, 0));

  // Optional depth of field blur on a share of characters
  float dofActive = step(1.0 - clamp(uDepthOfField, 0.0, 1.0), cellNoise);
  float glyphAlpha = sampleGlyph(glyphIdx, cellUv, dofActive * 1.4) * cellPresence;

  // Soft bloom around glyphs
  float glowMask = 0.0;
  if (uGlow > 0.01 && cellPresence > 0.01) {
    glowMask = sampleGlyph(glyphIdx, cellUv, 2.2) * cellPresence * uGlow * 0.55;
  }

  vec3 gradColor = fieldPixel.rgb;
  vec3 glyphColor = uLightMode == 1
    ? fieldCell.rgb * 0.55
    : mix(fieldCell.rgb, vec3(1.0, 0.96, 0.92), 0.18 + 0.22 * scramble);

  float gradAlpha = bgIntensity * clamp(uGradientOpacity, 0.0, 1.0) * (uLightMode == 1 ? 0.55 : 0.62);
  float charAlpha = clamp((glyphAlpha + glowMask) * clamp(uGlyphOpacity, 0.0, 1.0) * (0.28 + 0.92 * intensity), 0.0, 1.0);

  vec3 outColor = gradColor * gradAlpha + glyphColor * charAlpha * (1.0 + glowMask * 0.45);
  float outAlpha = clamp(gradAlpha + charAlpha * (1.0 - gradAlpha * 0.45), 0.0, 1.0);

  // Film grain
  if (uGrain > 0.001) {
    float g = (hash12(pixel + fract(uTime * 19.3) * 100.0) - 0.5) * uGrain;
    outColor += g * outAlpha;
  }

  outColor = clamp(outColor, 0.0, 1.0);
  fragColor = vec4(outColor, outAlpha);
}`;

function compileShader(
  gl: WebGL2RenderingContext,
  type: number,
  source: string,
): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function createProgram(
  gl: WebGL2RenderingContext,
  vertSource: string,
  fragSource: string,
): WebGLProgram | null {
  const vert = compileShader(gl, gl.VERTEX_SHADER, vertSource);
  const frag = compileShader(gl, gl.FRAGMENT_SHADER, fragSource);
  if (!vert || !frag) {
    if (vert) gl.deleteShader(vert);
    if (frag) gl.deleteShader(frag);
    return null;
  }
  const program = gl.createProgram();
  if (!program) {
    gl.deleteShader(vert);
    gl.deleteShader(frag);
    return null;
  }
  gl.attachShader(program, vert);
  gl.attachShader(program, frag);
  gl.linkProgram(program);
  gl.deleteShader(vert);
  gl.deleteShader(frag);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    gl.deleteProgram(program);
    return null;
  }
  return program;
}

function parseColorToRgb(color: string): [number, number, number] {
  if (typeof document === "undefined") return [1, 0.42, 0.21];
  const probe = document.createElement("canvas");
  probe.width = 1;
  probe.height = 1;
  const ctx = probe.getContext("2d");
  if (!ctx) return [1, 0.42, 0.21];
  ctx.fillStyle = "rgb(0 0 0)";
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, 1, 1);
  const data = ctx.getImageData(0, 0, 1, 1).data;
  return [data[0] / 255, data[1] / 255, data[2] / 255];
}

function buildGlyphAtlas(
  characters: string,
  fontFamily: string,
): { canvas: HTMLCanvasElement; cols: number; rows: number; count: number } {
  const chars = Array.from(characters.length > 0 ? characters : DEFAULT_CHARACTERS);
  const count = chars.length;
  const cols = Math.min(ATLAS_COLUMNS, Math.max(1, count));
  const rows = Math.max(1, Math.ceil(count / cols));

  const atlas = document.createElement("canvas");
  atlas.width = cols * ATLAS_CELL_W;
  atlas.height = rows * ATLAS_CELL_H;

  const ctx = atlas.getContext("2d");
  if (ctx) {
    ctx.clearRect(0, 0, atlas.width, atlas.height);
    ctx.fillStyle = "rgb(255 255 255)";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = `600 ${Math.round(ATLAS_CELL_H * FONT_SCALE)}px ${fontFamily}`;

    chars.forEach((ch, idx) => {
      const col = idx % cols;
      const row = Math.floor(idx / cols);
      const cx = col * ATLAS_CELL_W + ATLAS_CELL_W * 0.5;
      const cy = row * ATLAS_CELL_H + ATLAS_CELL_H * 0.52;
      ctx.fillText(ch, cx, cy);
    });
  }

  return { canvas: atlas, cols, rows, count };
}

interface TrailPoint {
  x: number;
  y: number;
  born: number;
}

interface ClickPoint {
  x: number;
  y: number;
  born: number;
}

export default function GradientASCII({
  colors = DEFAULT_COLORS,
  shape = "horizon",
  characters = DEFAULT_CHARACTERS,
  cellSize = 18,
  density = 0.8,
  glyphOpacity = 0.85,
  gradientOpacity = 0.9,
  glow = 0.2,
  depthOfField = 0,
  flicker = 0.2,
  softness = 0.5,
  scale = 1,
  flow = 0.5,
  speed = 1,
  grain = 0.08,
  variation = 0,
  mouseInteraction = true,
  scrambleRadius = 0.1,
  clickEffect = "wave",
  intro = true,
  lightMode = false,
  fontFamily = DEFAULT_FONT,
  dpr,
  className = "",
  style,
}: GradientASCIIProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const colorKey = colors.join("|");

  useEffect(() => {
    const container = containerRef.current;
    const canvas = canvasRef.current;
    if (!container || !canvas) return undefined;

    let gl: WebGL2RenderingContext | null = null;
    try {
      gl = canvas.getContext("webgl2", {
        alpha: true,
        antialias: false,
        premultipliedAlpha: true,
        powerPreference: "high-performance",
      });
    } catch {
      return undefined;
    }
    if (!gl) return undefined;

    const fieldProgram = createProgram(gl, VERTEX, FIELD);
    const renderProgram = createProgram(gl, VERTEX, RENDER);
    if (!fieldProgram || !renderProgram) {
      if (fieldProgram) gl.deleteProgram(fieldProgram);
      if (renderProgram) gl.deleteProgram(renderProgram);
      return undefined;
    }

    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);

    // Build & upload glyph atlas
    const atlasData = buildGlyphAtlas(characters, fontFamily);
    const atlasTex = gl.createTexture();
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, atlasTex);
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texImage2D(
      gl.TEXTURE_2D,
      0,
      gl.RGBA,
      gl.RGBA,
      gl.UNSIGNED_BYTE,
      atlasData.canvas,
    );

    // Field offscreen framebuffer
    const fieldTex = gl.createTexture();
    const fieldFbo = gl.createFramebuffer();
    let fieldW = 2;
    let fieldH = 2;

    const setupFieldTarget = (w: number, h: number) => {
      fieldW = Math.max(2, Math.floor(w * 0.5));
      fieldH = Math.max(2, Math.floor(h * 0.5));
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, fieldTex);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.texImage2D(
        gl.TEXTURE_2D,
        0,
        gl.RGBA,
        fieldW,
        fieldH,
        0,
        gl.RGBA,
        gl.UNSIGNED_BYTE,
        null,
      );
      gl.bindFramebuffer(gl.FRAMEBUFFER, fieldFbo);
      gl.framebufferTexture2D(
        gl.FRAMEBUFFER,
        gl.COLOR_ATTACHMENT0,
        gl.TEXTURE_2D,
        fieldTex,
        0,
      );
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    };

    // Parse palette
    const parsedColors = (colors.length >= 2 ? colors : DEFAULT_COLORS)
      .slice(0, MAX_COLORS)
      .map(parseColorToRgb);
    const flatColors = new Float32Array(MAX_COLORS * 3);
    parsedColors.forEach(([r, g, b], i) => {
      flatColors[i * 3] = r;
      flatColors[i * 3 + 1] = g;
      flatColors[i * 3 + 2] = b;
    });

    // Uniform locations
    const fLoc = {
      uTime: gl.getUniformLocation(fieldProgram, "uTime"),
      uAspect: gl.getUniformLocation(fieldProgram, "uAspect"),
      uShape: gl.getUniformLocation(fieldProgram, "uShape"),
      uSoftness: gl.getUniformLocation(fieldProgram, "uSoftness"),
      uScale: gl.getUniformLocation(fieldProgram, "uScale"),
      uFlow: gl.getUniformLocation(fieldProgram, "uFlow"),
      uVariation: gl.getUniformLocation(fieldProgram, "uVariation"),
      uColors: gl.getUniformLocation(fieldProgram, "uColors"),
      uColorCount: gl.getUniformLocation(fieldProgram, "uColorCount"),
    };

    const rLoc = {
      uField: gl.getUniformLocation(renderProgram, "uField"),
      uAtlas: gl.getUniformLocation(renderProgram, "uAtlas"),
      uResolution: gl.getUniformLocation(renderProgram, "uResolution"),
      uTime: gl.getUniformLocation(renderProgram, "uTime"),
      uCellSize: gl.getUniformLocation(renderProgram, "uCellSize"),
      uDensity: gl.getUniformLocation(renderProgram, "uDensity"),
      uGlyphOpacity: gl.getUniformLocation(renderProgram, "uGlyphOpacity"),
      uGradientOpacity: gl.getUniformLocation(renderProgram, "uGradientOpacity"),
      uGlow: gl.getUniformLocation(renderProgram, "uGlow"),
      uDepthOfField: gl.getUniformLocation(renderProgram, "uDepthOfField"),
      uFlicker: gl.getUniformLocation(renderProgram, "uFlicker"),
      uGrain: gl.getUniformLocation(renderProgram, "uGrain"),
      uVariation: gl.getUniformLocation(renderProgram, "uVariation"),
      uIntroProgress: gl.getUniformLocation(renderProgram, "uIntroProgress"),
      uShape: gl.getUniformLocation(renderProgram, "uShape"),
      uLightMode: gl.getUniformLocation(renderProgram, "uLightMode"),
      uCharCount: gl.getUniformLocation(renderProgram, "uCharCount"),
      uAtlasCols: gl.getUniformLocation(renderProgram, "uAtlasCols"),
      uAtlasRows: gl.getUniformLocation(renderProgram, "uAtlasRows"),
      uTrail: gl.getUniformLocation(renderProgram, "uTrail"),
      uTrailCount: gl.getUniformLocation(renderProgram, "uTrailCount"),
      uScrambleRadius: gl.getUniformLocation(renderProgram, "uScrambleRadius"),
      uClicks: gl.getUniformLocation(renderProgram, "uClicks"),
      uClickCount: gl.getUniformLocation(renderProgram, "uClickCount"),
      uClickEffect: gl.getUniformLocation(renderProgram, "uClickEffect"),
    };

    const reducedMotion =
      typeof window !== "undefined" &&
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    const trail: TrailPoint[] = [];
    const clicks: ClickPoint[] = [];
    const trailBuf = new Float32Array(MAX_TRAIL * 4);
    const clickBuf = new Float32Array(MAX_CLICKS * 4);
    let lastTrailX = -10;
    let lastTrailY = -10;

    let canvasW = 1;
    let canvasH = 1;
    let currentDpr = 1;

    const resize = () => {
      const rect = container.getBoundingClientRect();
      const maxDpr = Math.min(dpr ?? (window.devicePixelRatio || 1), 2);
      currentDpr = Math.max(1, maxDpr);
      canvasW = Math.max(1, Math.round(rect.width * currentDpr));
      canvasH = Math.max(1, Math.round(rect.height * currentDpr));
      if (canvas.width !== canvasW || canvas.height !== canvasH) {
        canvas.width = canvasW;
        canvas.height = canvasH;
        setupFieldTarget(canvasW, canvasH);
      }
    };

    resize();

    const resizeObserver =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    resizeObserver?.observe(container);

    const getNormalizedPoint = (ev: PointerEvent): [number, number] | null => {
      const rect = container.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return null;
      const x = (ev.clientX - rect.left) / rect.width;
      const y = 1.0 - (ev.clientY - rect.top) / rect.height;
      return [x, y];
    };

    const startTime = performance.now();

    const onPointerMove = (ev: PointerEvent) => {
      if (!mouseInteraction || reducedMotion) return;
      const pt = getNormalizedPoint(ev);
      if (!pt) return;
      const [x, y] = pt;
      const dx = x - lastTrailX;
      const dy = y - lastTrailY;
      if (dx * dx + dy * dy < TRAIL_STEP * TRAIL_STEP) return;
      lastTrailX = x;
      lastTrailY = y;
      const nowSec = (performance.now() - startTime) * 0.001;
      trail.push({ x, y, born: nowSec });
      if (trail.length > MAX_TRAIL) trail.shift();
    };

    const onPointerDown = (ev: PointerEvent) => {
      if (clickEffect === "none" || reducedMotion) return;
      const pt = getNormalizedPoint(ev);
      if (!pt) return;
      const [x, y] = pt;
      const nowSec = (performance.now() - startTime) * 0.001;
      clicks.push({ x, y, born: nowSec });
      if (clicks.length > MAX_CLICKS) clicks.shift();
    };

    container.addEventListener("pointermove", onPointerMove, { passive: true });
    container.addEventListener("pointerdown", onPointerDown, { passive: true });

    let rafId = 0;
    let disposed = false;

    const renderFrame = (nowMs: number) => {
      if (disposed || !gl) return;
      const elapsed = (nowMs - startTime) * 0.001;
      const simTime = reducedMotion ? 0 : elapsed * speed;
      const introProgress =
        !intro || reducedMotion ? 1.0 : Math.min(1.0, elapsed / INTRO_SECONDS);

      // Update active trail points
      trailBuf.fill(0);
      let activeTrail = 0;
      for (let i = trail.length - 1; i >= 0; i--) {
        const age = elapsed - trail[i].born;
        if (age >= TRAIL_LIFE) {
          trail.splice(i, 1);
          continue;
        }
        const strength = 1.0 - age / TRAIL_LIFE;
        const base = activeTrail * 4;
        trailBuf[base] = trail[i].x;
        trailBuf[base + 1] = trail[i].y;
        trailBuf[base + 2] = strength;
        trailBuf[base + 3] = 0;
        activeTrail++;
      }

      // Update active clicks
      clickBuf.fill(0);
      let activeClicks = 0;
      for (let i = clicks.length - 1; i >= 0; i--) {
        const age = elapsed - clicks[i].born;
        if (age >= CLICK_LIFE) {
          clicks.splice(i, 1);
          continue;
        }
        const progress = age / CLICK_LIFE;
        const base = activeClicks * 4;
        clickBuf[base] = clicks[i].x;
        clickBuf[base + 1] = clicks[i].y;
        clickBuf[base + 2] = progress;
        clickBuf[base + 3] = 0;
        activeClicks++;
      }

      // Pass 1: Field FBO
      gl.bindFramebuffer(gl.FRAMEBUFFER, fieldFbo);
      gl.viewport(0, 0, fieldW, fieldH);
      gl.useProgram(fieldProgram);
      gl.uniform1f(fLoc.uTime, simTime);
      gl.uniform1f(fLoc.uAspect, canvasW / Math.max(canvasH, 1));
      gl.uniform1i(fLoc.uShape, SHAPES[shape] ?? 0);
      gl.uniform1f(fLoc.uSoftness, softness);
      gl.uniform1f(fLoc.uScale, scale);
      gl.uniform1f(fLoc.uFlow, flow);
      gl.uniform1f(fLoc.uVariation, variation);
      gl.uniform3fv(fLoc.uColors, flatColors);
      gl.uniform1i(fLoc.uColorCount, parsedColors.length);
      gl.drawArrays(gl.TRIANGLES, 0, 3);

      // Pass 2: ASCII Render to Screen
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.viewport(0, 0, canvasW, canvasH);
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(renderProgram);

      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, fieldTex);
      gl.uniform1i(rLoc.uField, 0);

      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, atlasTex);
      gl.uniform1i(rLoc.uAtlas, 1);

      gl.uniform2f(rLoc.uResolution, canvasW, canvasH);
      gl.uniform1f(rLoc.uTime, simTime);
      gl.uniform1f(rLoc.uCellSize, cellSize * currentDpr);
      gl.uniform1f(rLoc.uDensity, density);
      gl.uniform1f(rLoc.uGlyphOpacity, glyphOpacity);
      gl.uniform1f(rLoc.uGradientOpacity, gradientOpacity);
      gl.uniform1f(rLoc.uGlow, glow);
      gl.uniform1f(rLoc.uDepthOfField, depthOfField);
      gl.uniform1f(rLoc.uFlicker, reducedMotion ? 0 : flicker);
      gl.uniform1f(rLoc.uGrain, grain);
      gl.uniform1f(rLoc.uVariation, variation);
      gl.uniform1f(rLoc.uIntroProgress, introProgress);
      gl.uniform1i(rLoc.uShape, SHAPES[shape] ?? 0);
      gl.uniform1i(rLoc.uLightMode, lightMode ? 1 : 0);
      gl.uniform1i(rLoc.uCharCount, atlasData.count);
      gl.uniform1i(rLoc.uAtlasCols, atlasData.cols);
      gl.uniform1i(rLoc.uAtlasRows, atlasData.rows);
      gl.uniform4fv(rLoc.uTrail, trailBuf);
      gl.uniform1i(rLoc.uTrailCount, activeTrail);
      gl.uniform1f(rLoc.uScrambleRadius, scrambleRadius);
      gl.uniform4fv(rLoc.uClicks, clickBuf);
      gl.uniform1i(rLoc.uClickCount, activeClicks);
      gl.uniform1i(rLoc.uClickEffect, CLICK_EFFECTS[clickEffect] ?? 0);

      gl.drawArrays(gl.TRIANGLES, 0, 3);

      if (!reducedMotion) {
        rafId = window.requestAnimationFrame(renderFrame);
      }
    };

    if (reducedMotion) {
      renderFrame(startTime);
    } else {
      rafId = window.requestAnimationFrame(renderFrame);
    }

    return () => {
      disposed = true;
      if (rafId) window.cancelAnimationFrame(rafId);
      resizeObserver?.disconnect();
      container.removeEventListener("pointermove", onPointerMove);
      container.removeEventListener("pointerdown", onPointerDown);
      gl?.deleteFramebuffer(fieldFbo);
      gl?.deleteTexture(fieldTex);
      gl?.deleteTexture(atlasTex);
      gl?.deleteVertexArray(vao);
      gl?.deleteProgram(fieldProgram);
      gl?.deleteProgram(renderProgram);
    };
  }, [
    colorKey,
    shape,
    characters,
    cellSize,
    density,
    glyphOpacity,
    gradientOpacity,
    glow,
    depthOfField,
    flicker,
    softness,
    scale,
    flow,
    speed,
    grain,
    variation,
    mouseInteraction,
    scrambleRadius,
    clickEffect,
    intro,
    lightMode,
    fontFamily,
    dpr,
  ]);

  return (
    <div
      ref={containerRef}
      className={`gradient-ascii-container ${className}`.trim()}
      style={style}
    >
      <canvas ref={canvasRef} className="gradient-ascii-canvas" aria-hidden="true" />
    </div>
  );
}
