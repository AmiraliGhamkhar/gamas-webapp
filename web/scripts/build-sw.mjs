/**
 * Post-build service worker stamper and dist validator.
 *
 * Runs after `vite build` (see the `build` script in package.json):
 *   1. Validates the freshly built `dist/` — index.html, the offline
 *      fallback, the web app manifest and every icon it references must
 *      exist, and the manifest must carry the fields installability
 *      requires. A broken frontend can never be published silently.
 *   2. Computes `SW_VERSION` from the content of every file in dist
 *      (except sw.js itself) and stamps it into `dist/sw.js`. Any change
 *      to the built output therefore changes the worker's bytes, which
 *      makes every browser tab notice the update, and whose name also
 *      namespaces the runtime caches (old `gamas-*-*` caches are deleted
 *      on activate).
 *
 * The module exports its helpers so the vitest suite can exercise them
 * without shelling out.
 */
import { createHash } from "node:crypto";
import { promises as fs } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

export const SW_PLACEHOLDER = "__GAMAS_SW_VERSION__";
export const SW_ASSET_PLACEHOLDER = "__GAMAS_SW_ASSET_URLS__";
export const REQUIRED_DIST_FILES = [
  "index.html",
  "offline.html",
  "manifest.webmanifest",
  "sw.js",
];

/** Recursively list files under `dir`, relative to `dir`, POSIX separators. */
export async function collectDistEntries(dir) {
  const entries = [];
  async function walk(current, prefix) {
    const items = await fs.readdir(current, { withFileTypes: true });
    for (const item of items) {
      const rel = prefix ? `${prefix}/${item.name}` : item.name;
      if (item.isDirectory()) {
        await walk(path.join(current, item.name), rel);
      } else if (item.isFile()) {
        entries.push({ path: rel, file: path.join(current, item.name) });
      }
    }
  }
  await walk(dir, "");
  entries.sort((a, b) => a.path.localeCompare(b.path));
  return entries;
}

/**
 * Content hash of the whole build output (excluding the worker itself,
 * whose bytes we are about to replace). Deterministic across machines.
 */
export function computeBuildId(entries, contents) {
  const hash = createHash("sha256");
  for (const entry of entries) {
    if (entry.path === "sw.js") continue;
    hash.update(entry.path);
    hash.update("\0");
    hash.update(contents.get(entry.path));
    hash.update("\0");
  }
  return hash.digest("hex").slice(0, 16);
}

export function stampServiceWorker(source, version, assetUrls = []) {
  if (!/^[a-f0-9]{8,64}$/.test(version)) {
    throw new Error(`SW version must be a hex string, got: ${version}`);
  }
  const occurrences = source.split(SW_PLACEHOLDER).length - 1;
  if (occurrences !== 1) {
    throw new Error(`Expected exactly one ${SW_PLACEHOLDER} in sw.js, found ${occurrences}`);
  }
  const assetOccurrences = source.split(SW_ASSET_PLACEHOLDER).length - 1;
  if (assetOccurrences > 1) {
    throw new Error(`Expected at most one ${SW_ASSET_PLACEHOLDER} in sw.js, found ${assetOccurrences}`);
  }
  const shellReady = assetOccurrences === 1
    ? source.replace(SW_ASSET_PLACEHOLDER, JSON.stringify(JSON.stringify(assetUrls)).slice(1, -1))
    : source;
  return shellReady.replace(SW_PLACEHOLDER, version);
}

const REQUIRED_MANIFEST_FIELDS = [
  "name",
  "short_name",
  "start_url",
  "scope",
  "display",
  "theme_color",
  "background_color",
  "icons",
];

/** Throws with a precise message when the built manifest is not installable. */
export function validateManifest(manifest, _distDir) {
  for (const field of REQUIRED_MANIFEST_FIELDS) {
    if (manifest[field] === undefined || manifest[field] === null || manifest[field] === "") {
      throw new Error(`manifest.webmanifest is missing "${field}"`);
    }
  }
  if (!["standalone", "fullscreen", "minimal-ui"].includes(manifest.display)) {
    throw new Error(`manifest.webmanifest display must be standalone-like, got: ${manifest.display}`);
  }
  if (!Array.isArray(manifest.icons) || manifest.icons.length === 0) {
    throw new Error("manifest.webmanifest must declare icons");
  }
  const sizes = new Set();
  let maskable = false;
  for (const icon of manifest.icons) {
    if (!icon || typeof icon.src !== "string" || typeof icon.sizes !== "string") {
      throw new Error("every manifest icon needs src and sizes");
    }
    for (const size of icon.sizes.split(/\s+/)) sizes.add(size);
    if ((icon.purpose ?? "any").split(/\s+/).includes("maskable")) maskable = true;
    const rel = icon.src.startsWith("/") ? icon.src.slice(1) : icon.src;
    if (rel.includes("..") || path.posix.isAbsolute(rel)) {
      throw new Error(`manifest icon path escapes dist: ${icon.src}`);
    }
    // Validated synchronously by the caller (validateDist) to keep this pure.
  }
  for (const required of ["192x192", "512x512"]) {
    if (!sizes.has(required)) {
      throw new Error(`manifest.webmanifest needs a ${required} icon`);
    }
  }
  if (!maskable) {
    throw new Error("manifest.webmanifest needs at least one maskable icon");
  }
}

/** Validate dist; returns the computed SW version. Throws on any problem. */
export async function stampDist(distDir) {
  const dist = path.resolve(distDir);
  for (const rel of REQUIRED_DIST_FILES) {
    const file = path.join(dist, rel);
    try {
      await fs.access(file);
    } catch {
      throw new Error(`dist is missing ${rel} — run vite build first`);
    }
  }

  const manifest = JSON.parse(await fs.readFile(path.join(dist, "manifest.webmanifest"), "utf8"));
  validateManifest(manifest, dist);
  for (const icon of manifest.icons) {
    const rel = icon.src.startsWith("/") ? icon.src.slice(1) : icon.src;
    try {
      await fs.access(path.join(dist, rel));
    } catch {
      throw new Error(`manifest.webmanifest references missing file: ${icon.src}`);
    }
  }

  const entries = await collectDistEntries(dist);
  const contents = new Map();
  for (const entry of entries) {
    contents.set(entry.path, await fs.readFile(entry.file));
  }
  const version = computeBuildId(entries, contents);
  const swPath = path.join(dist, "sw.js");
  const shellAssets = entries
    .map((entry) => entry.path)
    .filter((rel) => rel.startsWith("assets/") &&
      !/\.(?:wasm|tzf|tpar|onnx)(?:\.gz)?$/i.test(rel))
    .map((rel) => `/${rel}`);
  const stamped = stampServiceWorker(await fs.readFile(swPath, "utf8"), version, shellAssets);
  await fs.writeFile(swPath, stamped);
  return version;
}

async function main() {
  const version = await stampDist(path.resolve(process.cwd(), "dist"));
  console.log(`[build-sw] service worker stamped with version ${version}`);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error(`[build-sw] ${error.message}`);
    process.exit(1);
  });
}
