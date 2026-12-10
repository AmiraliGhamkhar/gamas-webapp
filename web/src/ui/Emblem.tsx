/**
 * Topic emblems from the Gamas booklet asset set. Each 3D-style render has an
 * SVG source, a WebP delivery image and a PNG fallback for older browsers.
 */
import bonePng from "../assets/emblems/bone.png";
import boneWebp from "../assets/emblems/bone.webp";
import bookPng from "../assets/emblems/book.png";
import bookWebp from "../assets/emblems/book.webp";
import capsulePng from "../assets/emblems/capsule.png";
import capsuleWebp from "../assets/emblems/capsule.webp";
import chartPng from "../assets/emblems/chart.png";
import chartWebp from "../assets/emblems/chart.webp";
import crossPng from "../assets/emblems/cross.png";
import crossWebp from "../assets/emblems/cross.webp";
import flaskPng from "../assets/emblems/flask.png";
import flaskWebp from "../assets/emblems/flask.webp";
import heartPng from "../assets/emblems/heart.png";
import heartWebp from "../assets/emblems/heart.webp";
import leafPng from "../assets/emblems/leaf.png";
import leafWebp from "../assets/emblems/leaf.webp";
import networkPng from "../assets/emblems/network.png";
import networkWebp from "../assets/emblems/network.webp";

export type EmblemName =
  | "bone"
  | "book"
  | "capsule"
  | "chart"
  | "cross"
  | "flask"
  | "heart"
  | "leaf"
  | "network";

const EMBLEMS: Record<EmblemName, { png: string; webp: string }> = {
  bone: { png: bonePng, webp: boneWebp },
  book: { png: bookPng, webp: bookWebp },
  capsule: { png: capsulePng, webp: capsuleWebp },
  chart: { png: chartPng, webp: chartWebp },
  cross: { png: crossPng, webp: crossWebp },
  flask: { png: flaskPng, webp: flaskWebp },
  heart: { png: heartPng, webp: heartWebp },
  leaf: { png: leafPng, webp: leafWebp },
  network: { png: networkPng, webp: networkWebp },
};

export function Emblem({
  name,
  size = 48,
}: {
  name: EmblemName;
  size?: number;
}) {
  const asset = EMBLEMS[name];
  return (
    <picture className="relative z-10 block shrink-0">
      <source srcSet={asset.webp} type="image/webp" />
      <img
        src={asset.png}
        alt=""
        aria-hidden="true"
        width={size}
        height={size}
        loading="lazy"
        decoding="async"
        className="select-none object-contain"
        style={{ width: size, height: size }}
      />
    </picture>
  );
}
