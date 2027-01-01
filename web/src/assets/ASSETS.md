# Gamas visual assets

All shipped web imagery under `web/src/assets/` is delivered as optimized WebP
(2K studio renders for marketing visuals) matching the **Obsidian & Tangerine**
art direction: dark obsidian and smoked-glass materials (`#151515` to `#292929`),
warm tangerine/amber specular accents (`#FF6B35`, `#FFB38A`), crisp studio rim
lighting, and clean silhouettes with no embedded text, letters, watermarks, or
purple/rainbow casts.

## Brand marks (`brand/`)

- `brand/gamas-icon-3d.webp`: 3D rounded-square app icon on dark obsidian.
- `brand/gamas-icon-cutout.webp`: transparent cutout derivative of the 3D icon
  for hero and showcase overlays.
- `brand/monogram.svg` (+ `monogram.png`, `monogram.webp`): vector monogram used
  for navigation, favicons, and the PWA icon family under `web/public/icons/`
  and `web/public/apple-touch-icon.{png,webp}`.

## Topic emblems (`emblems/`)

Nine subject emblems (`bone`, `book`, `capsule`, `chart`, `cross`, `flask`,
`heart`, `leaf`, `network`), each stored with `.svg`, `.png`, and `.webp`
variants for library categories, empty states, and booklet covers.

## Marketing and UI visuals (`marketing/*.webp`)

2K WebP assets imported by public, auth, and error screens:

- **Hero and editorial**: `hero-cube-cutout.webp`, `hero-glass-sculpture.webp`,
  `hero-editorial-bg.webp`, `booklet-photo.webp`, `mic-3d.webp`,
  `auth-art-panel.webp`, `soraya-quote-source.webp`.
- **Feature carousel (`GamasFeatureCarousel`)**: `carousel-ask.webp`,
  `carousel-booklet.webp`, `carousel-export.webp`, `carousel-review.webp`,
  `carousel-tinyasr.webp`.
- **Interactive drag showcase (`LiquidDrag`)**: `liquid-ask.webp`,
  `liquid-booklet.webp`, `liquid-export.webp`, `liquid-review.webp`,
  `liquid-tinyasr.webp`.
- **Feature collage**: `collage-booklet.webp`, `collage-cards.webp`,
  `collage-lens.webp`, `collage-mic.webp`, `collage-stack.webp`,
  `collage-video.webp`.
- **Blog still lifes**: `blog-booklets.webp`, `blog-capsules.webp`,
  `blog-ecg.webp`, `blog-heart.webp`, `blog-stethoscope.webp`.
- **404 scene (`NotFoundPage`)**: `notfound-arc.webp`, `notfound-prism.webp`,
  `notfound-sphere.webp`, `notfound-torus.webp`.

## Shipping rules

- Import `.webp` assets in TSX components; do not import multi-MB `.png` masters
  into the Vite bundle.
- Lazy-load below-the-fold marketing imagery (`loading="lazy"`); preload only
  the primary above-the-fold hero visual.
- Regenerate PWA icons (`web/public/icons/favicon-*.png`, `icon-192.*`,
  `icon-512.*`, `icon-maskable-*`, `apple-touch-icon.*`) whenever
  `brand/monogram.svg` changes.
