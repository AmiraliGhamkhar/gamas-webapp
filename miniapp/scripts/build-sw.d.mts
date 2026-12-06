export const SW_PLACEHOLDER: string;
export const REQUIRED_DIST_FILES: string[];
export function collectDistEntries(
  dir: string,
): Promise<{ path: string; file: string }[]>;
export function computeBuildId(
  entries: { path: string }[],
  contents: Map<string, Buffer>,
): string;
export function stampServiceWorker(source: string, version: string): string;
export function validateManifest(manifest: unknown, distDir: string): void;
export function stampDist(distDir: string): Promise<string>;
