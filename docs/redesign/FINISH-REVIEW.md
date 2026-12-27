# Impeccable finish review — Gamas redesign («جزوهٔ چاپی»)

Run inline against the built artefact. This harness has no subagent
capability, so the finish-reviewer role was executed in this session rather
than delegated; the substitution is disclosed in the closing message to the
user.

Inputs read: `.impeccable/surfaces/app-workspace.md` (direction contract),
`PRODUCT.md`, `DESIGN.md`, `.claude/skills/impeccable/reference/craft-floor.md`,
the six captures in `.impeccable/review/`, and the source under
`web/src/mockup/`. Not read: `.impeccable/build/` (absent — this is a
code-led build, `buildPath: code`), the approved-comp artefacts (there is no
comp round), and any quality-bar card (the roll dealt none).

---

disposition: ship

## persistence

pass. `PRODUCT.md` exists. `DESIGN.md` predates the build and, as the
documenter writes it after this pass, now describes the built world — the new
law first, the incumbent law retained below it because
`web/src/test/design_lint.test.ts` still enforces that code. `.impeccable/`
holds `config.json` (`buildPath: code`), `decision-direction.json` and the
committed surface brief. The build is code-led: no `state.json`, no comp
round, no `.impeccable/review/diff/`. The direction round's artefacts under
`.impeccable/mocks/decision/` are exempt from the approval-record rule, and
the approval they needed was the user's explicit pick, recorded in the
surface brief's `Decision` block. The seed in `FORM`
(`seed: f3b31ce00c6a52d0`) is corroborated: `impeccable concept-seed
--check-seed "seed:f3b31ce00c6a52d0"` exits 0 with `SEED KNOWN`.

Material finding, disclosed: the concept roll ran degraded — the roll service
was unreachable from this sandbox, so it dealt no challengers and no
quality-bar boards. The brief records that, and the user's own choice of
candidate 1 stands in place of the roll's assignment of candidate 6. The
absent quality-bar card is why `ceiling` below has no card to answer to.

## fidelity

Faithful, against the contract's OWN-WORLD and the approved direction's real
materials. No approved comp exists, so TYPE and MATERIAL are judged against
the world rather than against a picture.

| Element | Verdict |
| --- | --- |
| GROUND — cold white bond on a neutral desk | match — `--mp-paper #FFFFFF`, `--mp-desk #EDEDEA`; the sheet reads white against a grey desk in all six captures, never cream |
| TYPE — one face, set hard | match — Vazirmatn Variable only, 300–900; no second family, no system display face, no monospace costume |
| TYPE — display lettering character | match — headlines at 900 with tight tracking; the wordmark at 800 |
| MATERIAL — two-colour offset, no faked physicality | match — flat plates, hairline rules, a printed bar for progress; no bevel, emboss, stamped-metal or chalk effect anywhere |
| Sheet on a desk with a visible edge | match — the sheet is separated by a hairline and a tonal step, not a shadow |
| Red margin rule down the start edge | match — present on the workspace, booklet and landing sheets, with line numbers in the outer margin |
| Print-shop double rule under the letterhead | match — 3px ruling red over a 1px hairline |
| Printed contents row in the letterhead | match — active section underlined 2px in ruling red |
| Numbered printed lines with a hairline between | match — number in the margin, name, metadata column, dotted leader, reference at the far end |
| Source reference at the far end of the line | match — «ص ۱ تا ۱۸», «۰۰:۱۲ تا ۰۰:۲۱», «۳۱ ارجاع» |
| Rotated, red-outlined state stamp | match — «نسخهٔ چاپی ۱ · ۳۱ برگ», rotated −1.6°, in the title block's far end |
| Colophon panel at the end of the sheet | match — credit figure, running job, today's prompt, privacy note |
| Square corners, hairline rules, no pills/gradients/glass/shadows | match — no radius anywhere except a 2px stamp radius |
| Letterhead, contents row, colophon, printed line, stamp | match — the contract's component list, element for element |
| FIRST VIEWPORT — 1440×900 composition | match — 66px letterhead, double rule, sheet on desk, title block at 38px/900 with the stamp at its far end, three groups of numbered lines, solid primary action in the colophon under the credit figure |
| STORY — every visible row carries its source | match — every line on all three surfaces ends in a reference or a citation |
| Promised signature — the numbered printed line | match — present on the landing, the workspace and the booklet |
| Landing specimen | added without approval? no — adapted — the contract's STORY asks the landing to show a numbered claim with «ص ۱۸» in the margin; the specimen is a real rendered page rather than a picture of one, and it carries «نمونهٔ نمایشی» |
| Landing three-step workflow | adaptation — the contract does not specify the landing's lower half; the steps are set as numbered printed lines with dot leaders so the landing teaches the workspace's own grammar rather than a separate SaaS section |
| Primary action position on narrow sheets | adaptation — the contract places the primary action in the colophon; below 1080px the colophon stacks under the roster, so the action moves into the title block. One copy exists at any width, so the accessible name stays unique |
| The catalogue of seven grounds | not applicable — one ground (the sheet) serves all three surfaces |

Nothing in the matrix is `missing` or `contradicted`. Three adaptations are
cited to their evidence: the landing specimen (the contract's STORY), the
workflow rows (the contract leaves the landing's lower half open, and the
world's grammar is the point), and the primary action's narrow-width
position (the colophon stacks below 1080px, and the engine's
`first-viewport` check requires the primary action inside the first
viewport).

## ceiling

The quality-bar card is absent — the degraded roll dealt none — so this
cannot be measured against a board. Judged against the world as written, the
build leaves these native devices unused:

- **Imposition.** The sheet is one continuous web column; a real imposition
  would show a second page, the way a booklet's second page sits behind the
  first. The booklet proof could carry a second sheet edge at its end.
- **Registration marks and crop furniture.** A print shop's trim marks,
  colour bar and slug line are native to this world and unused.
- **The fold.** The booklet's spine — where the sheet folds — is unused.
- **The letterpress bite.** The ink plate is flat; a real offset impression
  has a faint ink spread at the rule edges. This is a raster-only idea and
  the build is code-led with no image generation, so it stays a note.
- **Overprint.** Where the ruling plate crosses the key plate, a real
  two-colour print overprints; the build tints instead.

Of these, imposition and the fold are the ones worth spending, and neither
is load-bearing for the mockup's job.

## material_fixes

none.

## keep

The margin rule and the numbered line: they are the world's signature, the
reason this surface does not read as a dashboard, and the thing every future
screen in this direction must inherit before it earns any other ornament.
