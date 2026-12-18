import { mkdir, readdir, writeFile } from "node:fs/promises";
import path from "node:path";
import sharp from "sharp";

const root = process.cwd();
const assets = path.join(root, "src/assets");
const brandDir = path.join(assets, "brand");
const emblemsDir = path.join(assets, "emblems");
const publicDir = path.join(root, "public");
const iconsDir = path.join(publicDir, "icons");

const markPath = `M88 266h78l28-1 28-57 35 112 42-142 36 88h89`;

function monogramSvg(size = 512, safe = false) {
  const inset = safe ? 82 : 24;
  const tile = 512 - inset * 2;
  const radius = safe ? 92 : 112;
  const path = safe
    ? "M142 256h62l22-1 24-40 26 78 30-101 27 64h42"
    : markPath;
  const stroke = safe ? 20 : 27;
  const background = safe ? '<rect width="512" height="512" fill="#1A0E08"/>' : "";
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="${size}" height="${size}">
  ${background}<rect x="${inset}" y="${inset}" width="${tile}" height="${tile}" rx="${radius}" fill="#1A0E08"/>
  <path d="${path}" fill="none" stroke="#FF5B14" stroke-width="${stroke}" stroke-linecap="round" stroke-linejoin="round"/>
</svg>`;
}

const defs = `<defs>
  <linearGradient id="accentGlass" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#FF5B14" stop-opacity=".95"/><stop offset=".54" stop-color="#B8400C" stop-opacity=".95"/><stop offset="1" stop-color="#FF5B14" stop-opacity=".74"/></linearGradient>
  <linearGradient id="accentEdge" x1="0" y1="0" x2=".9" y2="1"><stop stop-color="#FFFFFF" stop-opacity=".82"/><stop offset=".18" stop-color="#FF5B14"/><stop offset=".58" stop-color="#B8400C"/><stop offset="1" stop-color="#C9B8A8" stop-opacity=".8"/></linearGradient>
  <linearGradient id="ceramic" x1="0" y1="0" x2=".9" y2="1"><stop stop-color="#FFFCF7"/><stop offset=".6" stop-color="#F3EEE7"/><stop offset="1" stop-color="#E6DACB"/></linearGradient>
  <linearGradient id="chrome" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#FFF1E6"/><stop offset=".26" stop-color="#8A6F5E"/><stop offset=".54" stop-color="#FFFCF7"/><stop offset=".8" stop-color="#C9B8A8"/><stop offset="1" stop-color="#5C4A40"/></linearGradient>
  <linearGradient id="paper" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#FFFFFF"/><stop offset="1" stop-color="#F8F4EE"/></linearGradient>
  <filter id="shadow" x="-35%" y="-35%" width="170%" height="190%"><feDropShadow dx="0" dy="14" stdDeviation="12" flood-color="#501E05" flood-opacity=".22"/></filter>
  <filter id="softGlow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="9"/></filter>
</defs>`;

const art = {
  bone: `<g filter="url(#shadow)" transform="rotate(-28 256 256)">
    <path d="M190 105c-33-30-82-13-88 25-5 31 18 50 49 56l93 137c-17 25-13 55 9 68 24 15 56 4 63-24l4-17 81-119c31 9 58-6 62-34 5-29-19-53-51-53l-17 1-65-91c13-25 8-52-13-66-24-17-57-7-67 21l-7 18-53 78Z" fill="url(#accentGlass)" stroke="url(#chrome)" stroke-width="10" stroke-linejoin="round"/>
    <path d="M153 155c28 9 41 24 53 41l84 120M335 116c-8 25-3 43 9 60" fill="none" stroke="#FFFFFF" stroke-opacity=".48" stroke-width="9" stroke-linecap="round"/>
    <path d="m211 199 82 116" fill="none" stroke="#FF5B14" stroke-opacity=".72" stroke-width="5" stroke-linecap="round"/>
  </g>`,
  book: `<g filter="url(#shadow)">
    <path d="M256 160c-48-42-118-49-173-30v218c60-19 121-9 173 33V160Z" fill="url(#paper)" stroke="url(#chrome)" stroke-width="10" stroke-linejoin="round"/>
    <path d="M256 160c48-42 118-49 173-30v218c-60-19-121-9-173 33V160Z" fill="url(#paper)" stroke="url(#chrome)" stroke-width="10" stroke-linejoin="round"/>
    <path d="M256 161v220" stroke="url(#accentEdge)" stroke-width="16" stroke-linecap="round"/>
    <path d="M112 190c44-12 83-7 112 9M112 226c44-12 83-7 112 9M112 263c44-12 83-7 112 9M288 199c30-16 69-21 112-9M288 235c30-16 69-21 112-9M288 272c30-16 69-21 112-9" fill="none" stroke="#FF5B14" stroke-opacity=".78" stroke-width="7" stroke-linecap="round"/>
    <path d="M96 145c50-16 109-12 154 15M263 160c46-27 101-31 153-15" fill="none" stroke="#FFFFFF" stroke-opacity=".7" stroke-width="6" stroke-linecap="round"/>
  </g>`,
  capsule: `<g filter="url(#shadow)" transform="rotate(-34 256 256)">
    <defs><clipPath id="capsuleClip"><rect x="112" y="196" width="288" height="120" rx="60"/></clipPath></defs>
    <rect x="112" y="196" width="288" height="120" rx="60" fill="url(#ceramic)" stroke="url(#chrome)" stroke-width="11"/>
    <g clip-path="url(#capsuleClip)"><path d="M100 185h161v145H100z" fill="url(#accentGlass)"/><path d="M260 185h152v145H260z" fill="url(#ceramic)"/><path d="M258 198v117" stroke="#FFFFFF" stroke-opacity=".62" stroke-width="7"/></g>
    <rect x="112" y="196" width="288" height="120" rx="60" fill="none" stroke="url(#chrome)" stroke-width="10"/>
    <path d="M142 224c29-17 64-19 96-9" fill="none" stroke="#FFFFFF" stroke-opacity=".56" stroke-width="8" stroke-linecap="round"/>
  </g>`,
  chart: `<g filter="url(#shadow)">
    <path d="M100 366h312l-28 37H126z" fill="url(#ceramic)" stroke="url(#chrome)" stroke-width="9" stroke-linejoin="round"/>
    <path d="M137 343V258h52v85M230 343V192h52v151M323 343V130h52v213" fill="url(#accentGlass)" stroke="url(#chrome)" stroke-width="8" stroke-linejoin="round"/>
    <path d="m122 225 70-45 55 28 91-87" fill="none" stroke="#FF5B14" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="m314 120 25-5-5 26" fill="none" stroke="#FFFFFF" stroke-opacity=".82" stroke-width="8" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M147 270h30M240 205h30M333 145h30" stroke="#FFFFFF" stroke-opacity=".52" stroke-width="5" stroke-linecap="round"/>
  </g>`,
  cross: `<g filter="url(#shadow)">
    <path d="M199 86h114v113h113v114H313v113H199V313H86V199h113z" fill="url(#accentGlass)" stroke="url(#chrome)" stroke-width="11" stroke-linejoin="round"/>
    <path d="M211 106v102M106 211h101M303 303h102M211 303v103" fill="none" stroke="#FFFFFF" stroke-opacity=".56" stroke-width="8" stroke-linecap="round"/>
    <path d="M223 112h66v110h110v66H289v110h-66V288H113v-66h110z" fill="none" stroke="#FF5B14" stroke-opacity=".36" stroke-width="5" stroke-linejoin="round"/>
  </g>`,
  flask: `<g filter="url(#shadow)">
    <path d="M210 86h92M225 93v104l-91 137c-19 29 2 67 36 67h172c34 0 55-38 36-67l-91-137V93" fill="url(#ceramic)" stroke="url(#chrome)" stroke-width="11" stroke-linejoin="round"/>
    <path d="M170 315c42-20 128-20 172 0l34 51c7 12-2 27-16 27H152c-14 0-23-15-16-27z" fill="url(#accentGlass)" stroke="#FF5B14" stroke-opacity=".8" stroke-width="5"/>
    <path d="M239 96v106l-66 99M284 99v91l33 47" fill="none" stroke="#FFFFFF" stroke-opacity=".56" stroke-width="8" stroke-linecap="round"/>
    <path d="M202 83h108v29H202z" fill="url(#chrome)" stroke="#FFFFFF" stroke-opacity=".38" stroke-width="5"/>
  </g>`,
  heart: `<g filter="url(#shadow)">
    <path d="M251 408c-20-19-70-59-102-96-37-42-74-82-66-136 7-48 53-74 97-58 29 10 52 31 75 58 22-28 46-49 76-59 46-16 92 10 99 58 7 52-28 93-67 137-32 36-75 73-112 106Z" fill="url(#accentGlass)" stroke="url(#chrome)" stroke-width="12" stroke-linejoin="round"/>
    <path d="M249 185c-16-42-10-76 11-101 15-18 38-23 55-12 18 12 17 37 4 60l-22 38M285 194c32-25 63-27 89-16 19 8 29 25 24 41" fill="none" stroke="url(#chrome)" stroke-width="18" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M151 217c5-33 32-49 59-39 18 6 32 19 47 36M165 282c23 37 59 72 90 99" fill="none" stroke="#FFFFFF" stroke-opacity=".48" stroke-width="8" stroke-linecap="round"/>
    <path d="M257 234c24-28 44-33 71-28" fill="none" stroke="#FF5B14" stroke-opacity=".78" stroke-width="7" stroke-linecap="round"/>
  </g>`,
  leaf: `<g filter="url(#shadow)" transform="rotate(-24 256 256)">
    <path d="M137 359c-7-142 54-251 243-246 2 184-99 258-243 246Z" fill="url(#accentGlass)" stroke="url(#chrome)" stroke-width="11" stroke-linejoin="round"/>
    <path d="M142 357c80-82 146-143 226-220M193 306l-12-88M242 260l67 10M286 219l-2-67M330 179l45 5" fill="none" stroke="#FFFFFF" stroke-opacity=".68" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="M162 338c30-31 56-58 80-81" fill="none" stroke="#FF5B14" stroke-width="10" stroke-linecap="round"/>
  </g>`,
  network: `<g filter="url(#shadow)" fill="none" stroke-linecap="round" stroke-linejoin="round">
    <path d="M137 181 255 119l112 67-5 140-117 68-110-69zM137 181l110 77 120-72M247 258l-2 136M247 258l115 68M247 258l-112 67" stroke="url(#chrome)" stroke-width="15"/>
    <path d="M143 179 254 121M251 255l112-67" stroke="#FF5B14" stroke-opacity=".82" stroke-width="7"/>
    <g stroke="url(#chrome)" stroke-width="8"><circle cx="137" cy="181" r="32" fill="url(#accentGlass)"/><circle cx="255" cy="119" r="33" fill="url(#accentGlass)"/><circle cx="367" cy="186" r="32" fill="url(#accentGlass)"/><circle cx="362" cy="326" r="31" fill="url(#accentGlass)"/><circle cx="245" cy="394" r="33" fill="url(#accentGlass)"/><circle cx="135" cy="325" r="31" fill="url(#accentGlass)"/><circle cx="247" cy="258" r="37" fill="url(#ceramic)"/></g>
    <g fill="none" stroke="#FFFFFF" stroke-opacity=".56" stroke-width="6"><path d="M120 168c8-10 18-14 28-12M238 105c9-7 18-9 29-5M351 173c8-5 15-4 22 1M230 242c11-8 22-9 32-5"/></g>
  </g>`,
};

async function saveSvg(file, svg) {
  await writeFile(file, svg, "utf8");
}

async function exportImage(svg, pngPath, webpPath, size = 512) {
  const buffer = Buffer.from(svg);
  await sharp(buffer, { density: 144 })
    .resize(size, size, { fit: "contain" })
    .png({ compressionLevel: 9, adaptiveFiltering: true })
    .toFile(pngPath);
  await sharp(buffer, { density: 144 })
    .resize(size, size, { fit: "contain" })
    .webp({ quality: 86, alphaQuality: 90, effort: 6 })
    .toFile(webpPath);
}

await mkdir(brandDir, { recursive: true });
await mkdir(emblemsDir, { recursive: true });
await mkdir(iconsDir, { recursive: true });

const monogram = monogramSvg(512, false);
await saveSvg(path.join(brandDir, "monogram.svg"), monogram);
await sharp(Buffer.from(monogram)).resize(512, 512).png({ compressionLevel: 9 }).toFile(path.join(brandDir, "monogram.png"));
await sharp(Buffer.from(monogram)).resize(512, 512).webp({ quality: 90, effort: 6 }).toFile(path.join(brandDir, "monogram.webp"));

for (const [name, body] of Object.entries(art)) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">${defs}<ellipse cx="256" cy="404" rx="125" ry="17" fill="#FF5B14" opacity=".12" filter="url(#softGlow)"/>${body}</svg>`;
  await saveSvg(path.join(emblemsDir, `${name}.svg`), svg);
  await exportImage(svg, path.join(emblemsDir, `${name}.png`), path.join(emblemsDir, `${name}.webp`));
}

// Tab-size favicon: the full monogram's thin ECG line blurs below 32 px, so
// small sizes use a bolder, simpler line on a full-bleed ink tile.
const faviconSvg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <rect width="64" height="64" rx="14" fill="#1A0E08"/>
  <path d="M8 34h13l6-14 9 26 7-19h13" fill="none" stroke="#FF5B14" stroke-width="6.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
`;
await writeFile(path.join(iconsDir, "favicon.svg"), faviconSvg);
await sharp(Buffer.from(faviconSvg)).resize(16, 16).png({ compressionLevel: 9 }).toFile(path.join(iconsDir, "favicon-16.png"));

for (const [name, size, safe] of [
  ["favicon-32.png", 32, false],
  ["icon-192.png", 192, false],
  ["icon-512.png", 512, false],
  ["icon-maskable-192.png", 192, true],
  ["icon-maskable-512.png", 512, true],
]) {
  const svg = monogramSvg(size, safe);
  const destination = name === "favicon-32.png"
    ? path.join(iconsDir, name)
    : path.join(iconsDir, name);
  await sharp(Buffer.from(svg)).resize(size, size).png({ compressionLevel: 9 }).toFile(destination);
  await sharp(Buffer.from(svg)).resize(size, size).webp({ quality: 90, effort: 6 }).toFile(destination.replace(/\.png$/, ".webp"));
}
const appleSvg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="180" height="180"><rect width="512" height="512" fill="#E6DACB"/><g transform="translate(0 0)">${monogramSvg(512, true).replace(/^<svg[^>]*>|<\/svg>$/g, "")}</g></svg>`;
await sharp(Buffer.from(appleSvg)).resize(180, 180).png({ compressionLevel: 9 }).toFile(path.join(publicDir, "apple-touch-icon.png"));
await sharp(Buffer.from(appleSvg)).resize(180, 180).webp({ quality: 90, effort: 6 }).toFile(path.join(publicDir, "apple-touch-icon.webp"));

// Export modern web companions for the generated hero render and marketing
// imagery. The PNGs are the full-resolution masters kept in the repository;
// the app imports only these WebP companions, so the PNGs never ship in dist.
const heroIcon = path.join(brandDir, "gamas-icon-3d.png");
await sharp(heroIcon)
  .resize({ width: 1024, withoutEnlargement: true })
  .webp({ quality: 82, effort: 6, alphaQuality: 88 })
  .toFile(path.join(brandDir, "gamas-icon-3d.webp"));

// The hero render is photographed on the cream canvas (#F8F4EE), and the landing
// page needs the object itself to sit naturally over its responsive ambient
// light. Flood-fill only background-colored pixels connected to the canvas
// edge, which preserves enclosed smoked-glass details inside the icon.
const heroMeta = await sharp(heroIcon).metadata();
const heroWidth = heroMeta.width ?? 1024;
const heroHeight = heroMeta.height ?? 1024;
const { data: heroRgb, info: heroInfo } = await sharp(heroIcon)
  .removeAlpha()
  .raw()
  .toBuffer({ resolveWithObject: true });
const heroChannels = heroInfo.channels;
const pixelOffset = (x, y) => (y * heroWidth + x) * heroChannels;
const edgeSamples = [];
for (let x = 0; x < heroWidth; x += 4) {
  for (const y of [0, heroHeight - 1]) {
    const offset = pixelOffset(x, y);
    edgeSamples.push([heroRgb[offset], heroRgb[offset + 1], heroRgb[offset + 2]]);
  }
}
for (let y = 4; y < heroHeight - 1; y += 4) {
  for (const x of [0, heroWidth - 1]) {
    const offset = pixelOffset(x, y);
    edgeSamples.push([heroRgb[offset], heroRgb[offset + 1], heroRgb[offset + 2]]);
  }
}
const medianChannel = (channel) => {
  const values = edgeSamples.map((sample) => sample[channel]).sort((a, b) => a - b);
  return values[Math.floor(values.length / 2)];
};
const background = [0, 1, 2].map(medianChannel);
const pixelCount = heroWidth * heroHeight;
const backgroundMask = new Uint8Array(pixelCount);
const queue = new Int32Array(pixelCount);
let queueHead = 0;
let queueTail = 0;
const isBackgroundPixel = (x, y) => {
  const offset = pixelOffset(x, y);
  const red = heroRgb[offset] - background[0];
  const green = heroRgb[offset + 1] - background[1];
  const blue = heroRgb[offset + 2] - background[2];
  return red * red + green * green + blue * blue <= 34 * 34;
};
const enqueueBackgroundPixel = (x, y) => {
  const index = y * heroWidth + x;
  if (!backgroundMask[index] && isBackgroundPixel(x, y)) {
    backgroundMask[index] = 1;
    queue[queueTail++] = index;
  }
};
for (let x = 0; x < heroWidth; x++) {
  enqueueBackgroundPixel(x, 0);
  enqueueBackgroundPixel(x, heroHeight - 1);
}
for (let y = 1; y < heroHeight - 1; y++) {
  enqueueBackgroundPixel(0, y);
  enqueueBackgroundPixel(heroWidth - 1, y);
}
while (queueHead < queueTail) {
  const index = queue[queueHead++];
  const x = index % heroWidth;
  const y = Math.floor(index / heroWidth);
  if (x > 0) enqueueBackgroundPixel(x - 1, y);
  if (x + 1 < heroWidth) enqueueBackgroundPixel(x + 1, y);
  if (y > 0) enqueueBackgroundPixel(x, y - 1);
  if (y + 1 < heroHeight) enqueueBackgroundPixel(x, y + 1);
}
const heroRgba = Buffer.alloc(pixelCount * 4);
for (let index = 0; index < pixelCount; index++) {
  const inputOffset = index * heroChannels;
  const outputOffset = index * 4;
  heroRgba[outputOffset] = heroRgb[inputOffset];
  heroRgba[outputOffset + 1] = heroRgb[inputOffset + 1];
  heroRgba[outputOffset + 2] = heroRgb[inputOffset + 2];
  if (!backgroundMask[index]) {
    heroRgba[outputOffset + 3] = 255;
    continue;
  }
  const red = heroRgb[inputOffset] - background[0];
  const green = heroRgb[inputOffset + 1] - background[1];
  const blue = heroRgb[inputOffset + 2] - background[2];
  const distance = Math.sqrt(red * red + green * green + blue * blue);
  const edge = Math.max(0, Math.min(1, (distance - 15) / 29));
  heroRgba[outputOffset + 3] = Math.round(edge * edge * (3 - 2 * edge) * 255);
}
const heroCutout = sharp(heroRgba, {
  raw: { width: heroWidth, height: heroHeight, channels: 4 },
});
await heroCutout.clone().png({ compressionLevel: 9, adaptiveFiltering: true })
  .toFile(path.join(brandDir, "gamas-icon-cutout.png"));
await heroCutout.webp({ quality: 86, alphaQuality: 94, effort: 6 })
  .toFile(path.join(brandDir, "gamas-icon-cutout.webp"));

const marketingDir = path.join(assets, "marketing");
for (const entry of await readdir(marketingDir, { withFileTypes: true })) {
  if (!entry.isFile() || !entry.name.endsWith(".png")) continue;
  const source = path.join(marketingDir, entry.name);
  const destination = path.join(marketingDir, entry.name.replace(/\.png$/, ".webp"));
  const metadata = await sharp(source).metadata();
  const maxWidth = entry.name.startsWith("blog-") ? 1200 : entry.name === "booklet-photo.png" ? 1200 : 1024;
  const pipeline = sharp(source).resize({ width: Math.min(metadata.width ?? maxWidth, maxWidth), withoutEnlargement: true });
  await pipeline.webp({ quality: 82, effort: 6, alphaQuality: 88 }).toFile(destination);
}

console.log("Generated monogram, PWA icon family, nine emblems and WebP marketing companions.");
