# Gamas visual asset prompts

All generated product renders share this art direction: premium studio product render in the spirit of Raycast/Apple product renders; thick translucent teal glass (`#3FC0CB`), smoked dark glass, brushed dark chrome and warm cream paper; crisp specular highlights, soft teal rim light, low-key light, slight three-quarter angle; pure solid ink background (`#050E11`) or transparent cutout; no text, letters, logos, watermarks, purple or rainbow. The 3D app icon, booklet photo, microphone, quiz stack, keycaps and five blog still lifes were generated from the exact prompts below. PNGs are the master source files (kept in the repository, not imported by the app); the WebP companions generated from them are what the web build ships. The 3D emblem files are authored SVG renders following the per-object art-direction prompts below; the image-generation limit of ten assets was reached before the remaining emblem prompts could be sent to the image generator, so those prompt lines are regeneration-ready specifications rather than prompts already submitted.

## Shared brand assets

### `brand/gamas-icon-3d.png`

> Square 1:1 premium studio product render of one floating rounded-square app icon, thick translucent teal glass (#3FC0CB) shell, smoked dark glass inset, a single glowing warm-cream ECG line inside, brushed dark chrome edge, crisp specular highlights, soft teal rim light and a restrained glow directly beneath. Slight three-quarter angle. Pure solid #050E11 background. Centered with a clear silhouette and generous negative space. Raycast/Apple product-render quality, not a generic AI illustration. No text, no letters, no logo, no watermark, no purple, no rainbow. 1024 by 1024.

> The hero uses `brand/gamas-icon-cutout.webp` (the `.png` is kept as a lossless generator output and is not imported), deterministic transparent derivatives generated from this source. The asset generator estimates the ink background from the image border and flood-fills only connected background-colored pixels, keeping enclosed smoked-glass details intact. The original opaque render remains the source for the app-icon family.

### `brand/monogram.svg`

> Vector construction specification (hand-authored, not AI-generated): a simple rounded square in Gamas teal with an ink-colored ECG pulse, flat two-color geometry, clean path joins, accessible viewBox, no text, no gradient, no shadow. Export as SVG source and use it for the nav mark, favicon and PWA icon family.

## 3D emblems (`emblems/*.png`, 512×512 transparent)

The repeated style prefix is: “Premium studio product render, small single 3D emblem, thick translucent teal glass and smoked dark glass with brushed dark chrome details, crisp highlights, soft teal rim light, slight three-quarter angle, transparent background, centered with generous transparent padding, no text, no letters, no logos, no watermark, no purple, no rainbow, 512 by 512.” Append the individual subject below.

- `bone.png`: “An anatomical long bone emblem, clean educational object, one piece with gently rounded ends.”
- `book.png`: “An open hardback study booklet with cream paper leaves and a tiny teal ECG rule along the page edge.”
- `capsule.png`: “One two-part medicine capsule, half translucent teal glass and half smoked dark glass.”
- `chart.png`: “A compact clinical chart board with a rising line and three simple glass data bars, no numbers or labels.”
- `cross.png`: “A softly bevelled medical cross built from teal and smoked glass, one object.”
- `flask.png`: “A small laboratory conical flask with a little teal liquid visible through glass.”
- `heart.png`: “A tasteful simplified anatomical heart study model, non-gory, made from translucent teal and smoked glass.”
- `leaf.png`: “One botanical leaf specimen with visible glass veins, calm educational look.”
- `network.png`: “A small molecular network of connected glass nodes and fine chrome links, balanced and uncluttered.”

## Marketing images

### `marketing/booklet-photo.png`

> 16:9 premium product photograph of an open printed study booklet on a near-black ink desk. Thick warm-cream pages with abstract soft-grey text lines only (no readable text), fine teal ECG rules, exactly one small amber highlighter mark on a single line, and a deep navy cover peeking beneath with a teal ECG stroke. Low-key studio light, soft teal rim light, shallow depth of field, tactile paper grain, slight three-quarter camera angle. Gamas identity through material and color only; no readable words, no logos, no watermark, no hands or people, no purple, no rainbow. 1600 by 900.

### `marketing/mic-3d.png`

> Square 1:1 premium studio render of a retro condenser microphone, crafted from frosted translucent teal glass and brushed dark chrome, subtle smoked-glass grille, clean silhouette, small stand, crisp specular highlights and a soft teal rim light. Slight three-quarter angle, floating as a product object on a pure solid #050E11 background, centered with generous negative space. No text, no logo, no watermark, no purple, no rainbow. 1024 by 1024.

### `marketing/quiz-3d.png`

> 4:3 premium studio render of a stack of three smoked-glass study quiz tiles, slight three-quarter angle. The top tile has four simple cream answer pills; exactly one answer is teal-green with a small clear check mark. Teal glass edges, brushed dark chrome details, crisp specular highlights, soft teal rim light, centered on a pure solid #050E11 background. No other text, no letters, no numbers, no logo, no watermark, no purple, no rainbow. 1200 by 900.

### `marketing/keycaps-3d.png`

> Wide 4:1 premium studio render of exactly four large tactile dark-glass keycaps in a straight row, one keycap in translucent teal glass and the other three smoked dark glass, blank tops with no labels. Thick rounded edges, brushed dark chrome sides, crisp specular highlights, soft teal rim light, slight three-quarter angle, pure solid #050E11 background, centered with negative space. No letters, text, logo, watermark, purple or rainbow. 1600 by 400.

### `marketing/og-image.png`

> Generated background plate only (the final share image is composed by the repository build script): wide 1200×630 near-black ink canvas with subtle diagonal teal light beams, a quiet teal rim-lit atmospheric glow to the left, generous clean negative space on the right, premium product-render mood, no objects, no text, no lettering, no logo, no watermark, no purple, no rainbow. The build script adds the generated Gamas 3D icon on the left and sets the Persian headline in Lalezar on the right.

## Blog covers (`marketing/blog-*.png`, 16:9)

Each is a separate 1600×900 image. Shared style: premium low-key medical-study still life on a near-black ink desk, thick translucent teal glass and smoked dark glass, brushed dark chrome, warm cream paper, crisp specular highlights, soft teal rim light, shallow depth of field, slight three-quarter angle, no text or readable letters, no logo, no watermark, no purple, no rainbow.

- `blog-stethoscope.png`: “One carefully arranged stethoscope in smoked glass and dark chrome, teal rim light tracing the tubing.”
- `blog-capsules.png`: “A small considered arrangement of two glass medicine capsules beside a cream note page, no labels.”
- `blog-heart.png`: “One tasteful anatomical heart teaching model rendered in translucent teal and smoked glass, non-gory.”
- `blog-booklets.png`: “A short stack of cream study booklets with dark covers and fine teal rules, one page slightly open.”
- `blog-ecg.png`: “A sculptural ECG waveform made from teal glass tubing, resting beside a blank cream paper sheet.”

Empty-state art reuses the nine emblems; no additional people or face illustrations are needed.
