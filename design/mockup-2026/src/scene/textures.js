// textures.js — printed marks for the papercraft props.
// Deliberately glyph-free: all "text" is abstract bars, rules and traces, so the
// scene never depends on canvas having a Persian font available. Persian copy
// lives in the DOM where the webfont is guaranteed.
import * as THREE from "three";

const PALETTE = {
  sheet: "#fbf6ec",
  sheetEdge: "#e2d5bd",
  ink: "#33231a",
  inkSoft: "rgba(51, 35, 26, 0.5)",
  inkFaint: "rgba(51, 35, 26, 0.2)",
  accent: "#c2490f",
  saffron: "#e9b44c",
  teal: "#4f7f92",
};

function canvas(w, h) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const ctx = c.getContext("2d");
  return { c, ctx };
}

function toTexture(c) {
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 4;
  return t;
}

function rules(ctx, x0, x1, yStart, yEnd, gap, color, width) {
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  for (let y = yStart; y <= yEnd; y += gap) {
    ctx.moveTo(x0, y);
    ctx.lineTo(x1, y);
  }
  ctx.stroke();
}

/* Desk: warm cream with a faint dot grid — scale cue for the diorama. */
export function deskTexture() {
  const { c, ctx } = canvas(1024, 1024);
  ctx.fillStyle = "#ece3d2";
  ctx.fillRect(0, 0, 1024, 1024);
  ctx.fillStyle = "rgba(51, 35, 26, 0.13)";
  for (let x = 32; x < 1024; x += 64) {
    for (let y = 32; y < 1024; y += 64) {
      ctx.beginPath();
      ctx.arc(x, y, 3.2, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  // soft printed margin frame, like a cutting mat
  ctx.strokeStyle = "rgba(51, 35, 26, 0.12)";
  ctx.lineWidth = 4;
  ctx.strokeRect(52, 52, 920, 920);
  return toTexture(c);
}

/* Booklet pages, three printed variants (RTL layout: heading on the right). */
export function pageTexture(variant = 0) {
  const { c, ctx } = canvas(512, 680);
  ctx.fillStyle = PALETTE.sheet;
  ctx.fillRect(0, 0, 512, 680);

  // heading band
  ctx.fillStyle = PALETTE.ink;
  ctx.fillRect(512 - 268, 64, 190, 20);
  ctx.fillStyle = PALETTE.accent;
  ctx.fillRect(512 - 90, 64, 64, 20);

  // printed body rules with ragged ends (right-aligned RTL)
  ctx.strokeStyle = PALETTE.inkSoft;
  ctx.lineWidth = 4.5;
  const ends = [0.32, 0.2, 0.44, 0.28, 0.4, 0.24, 0.36, 0.3];
  let y = 130;
  ends.forEach((e, i) => {
    const width = 300 - e * 300;
    ctx.beginPath();
    ctx.moveTo(512 - 26, y);
    ctx.lineTo(512 - 26 - width, y);
    ctx.stroke();
    y += i === 3 ? 58 : 40;
  });

  if (variant === 1) {
    // highlighter stroke over one line + a small source chip
    ctx.fillStyle = PALETTE.saffron;
    ctx.fillRect(512 - 326, y - 118, 300, 26);
    ctx.fillStyle = "rgba(51,35,26,0.55)";
    for (let x = 512 - 306; x < 512 - 60; x += 26) ctx.fillRect(x, y - 111, 16, 11);
    ctx.fillStyle = PALETTE.accent;
    ctx.fillRect(512 - 26 - 128, y - 20, 128, 34);
    ctx.fillStyle = PALETTE.sheet;
    ctx.fillRect(512 - 26 - 116, y - 10, 104, 14);
  }

  if (variant === 2) {
    // the brand ECG trace as a small figure
    ctx.strokeStyle = PALETTE.accent;
    ctx.lineWidth = 5;
    ctx.beginPath();
    ctx.moveTo(64, 470);
    ctx.lineTo(150, 470);
    ctx.lineTo(178, 440);
    ctx.lineTo(204, 510);
    ctx.lineTo(228, 420);
    ctx.lineTo(252, 496);
    ctx.lineTo(272, 470);
    ctx.lineTo(430, 470);
    ctx.stroke();
    ctx.strokeStyle = PALETTE.inkFaint;
    ctx.lineWidth = 2;
    ctx.strokeRect(52, 396, 392, 130);
  }

  // margin dot + page tab on the outer (left) edge
  ctx.fillStyle = PALETTE.accent;
  ctx.beginPath();
  ctx.arc(34, 96, 9, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = PALETTE.inkSoft;
  ctx.fillRect(26, 640, 40, 12);

  return toTexture(c);
}

/* Front cover: pasted title plate — abstract wordmark, no glyphs. */
export function coverPlateTexture() {
  const { c, ctx } = canvas(512, 640);
  ctx.fillStyle = PALETTE.sheet;
  ctx.fillRect(0, 0, 512, 640);
  ctx.strokeStyle = PALETTE.inkFaint;
  ctx.lineWidth = 3;
  ctx.strokeRect(24, 24, 464, 592);

  ctx.fillStyle = PALETTE.ink;
  ctx.fillRect(512 - 320, 120, 240, 30);
  ctx.fillStyle = PALETTE.accent;
  ctx.fillRect(512 - 320, 170, 150, 30);
  rules(ctx, 512 - 320, 512 - 90, 250, 330, 34, PALETTE.inkSoft, 3);

  // ECG trace down the plate
  ctx.strokeStyle = PALETTE.accent;
  ctx.lineWidth = 6;
  ctx.beginPath();
  ctx.moveTo(96, 470);
  ctx.lineTo(200, 470);
  ctx.lineTo(230, 434);
  ctx.lineTo(258, 516);
  ctx.lineTo(284, 430);
  ctx.lineTo(308, 470);
  ctx.lineTo(420, 470);
  ctx.stroke();

  ctx.fillStyle = PALETTE.saffron;
  ctx.fillRect(512 - 320, 548, 96, 22);
  return toTexture(c);
}

/* Index cards: three variants — orange header, teal header, check-list. */
export function cardTexture(variant = 0) {
  const { c, ctx } = canvas(512, 352);
  ctx.fillStyle = PALETTE.sheet;
  ctx.fillRect(0, 0, 512, 352);
  ctx.fillStyle = "rgba(51,35,26,0.08)";
  ctx.fillRect(0, 0, 512, 10);

  const header = variant === 1 ? PALETTE.teal : PALETTE.accent;
  ctx.fillStyle = header;
  ctx.fillRect(512 - 240, 36, 160, 24);

  if (variant === 2) {
    // checklist
    for (let i = 0; i < 4; i++) {
      const y = 110 + i * 56;
      ctx.strokeStyle = PALETTE.inkSoft;
      ctx.lineWidth = 4;
      ctx.strokeRect(512 - 130, y, 26, 26);
      ctx.beginPath();
      ctx.moveTo(512 - 168, y + 14);
      ctx.lineTo(512 - 330, y + 14);
      ctx.stroke();
    }
    ctx.strokeStyle = PALETTE.accent;
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(512 - 124, 118);
    ctx.lineTo(512 - 112, 132);
    ctx.lineTo(512 - 92, 100);
    ctx.stroke();
  } else {
    rules(ctx, 512 - 380, 512 - 40, 120, 300, 44, PALETTE.inkSoft, 4.5);
  }

  ctx.fillStyle = PALETTE.inkSoft;
  ctx.fillRect(40, 316, 56, 12);
  return toTexture(c);
}

/* Endpaper: the inside face of the opened front cover — cream with a printed
   kraft frame so the landed cover reads as paper, not a slab. */
export function endpaperTexture() {
  const { c, ctx } = canvas(512, 640);
  ctx.fillStyle = "#f3ead9";
  ctx.fillRect(0, 0, 512, 640);
  ctx.strokeStyle = "rgba(51, 35, 26, 0.14)";
  ctx.setLineDash([14, 10]);
  ctx.lineWidth = 4;
  ctx.strokeRect(36, 36, 440, 568);
  ctx.setLineDash([]);
  // faint corner folds
  ctx.fillStyle = "rgba(51, 35, 26, 0.07)";
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(120, 0);
  ctx.lineTo(0, 120);
  ctx.fill();
  ctx.beginPath();
  ctx.moveTo(512, 640);
  ctx.lineTo(392, 640);
  ctx.lineTo(512, 520);
  ctx.fill();
  // one printed rule block, like a title page
  ctx.fillStyle = "rgba(51, 35, 26, 0.35)";
  ctx.fillRect(512 - 240, 270, 160, 16);
  ctx.fillStyle = "rgba(194, 73, 15, 0.8)";
  ctx.fillRect(512 - 240, 302, 100, 16);
  return toTexture(c);
}

/* Small wordmark sticker for the desk — abstract mark, same as favicon. */
export function deskStickerTexture() {
  const { c, ctx } = canvas(256, 256);
  ctx.fillStyle = PALETTE.accent;
  ctx.beginPath();
  ctx.roundRect(16, 16, 224, 224, 56);
  ctx.fill();
  ctx.fillStyle = PALETTE.sheet;
  ctx.beginPath();
  ctx.roundRect(58, 62, 86, 132, 14);
  ctx.fill();
  ctx.fillStyle = PALETTE.sheetEdge;
  ctx.beginPath();
  ctx.roundRect(120, 62, 76, 132, 14);
  ctx.fill();
  ctx.strokeStyle = PALETTE.accent;
  ctx.lineWidth = 10;
  ctx.beginPath();
  ctx.moveTo(76, 136);
  ctx.lineTo(108, 136);
  ctx.lineTo(120, 112);
  ctx.lineTo(136, 158);
  ctx.lineTo(148, 122);
  ctx.lineTo(158, 136);
  ctx.lineTo(186, 136);
  ctx.stroke();
  return toTexture(c);
}
