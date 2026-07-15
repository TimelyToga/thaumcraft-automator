# Experiments

Experiments are reproducible through `thaum-auto replay screenshots`. Generated
overlays and JSON are ignored under `artifacts/`; the input screenshots remain
versioned as regression fixtures.

## 2026-07-14: automatic GUI localization

Matching the full table or parchment interior was fragile because NEI and the
research itself change. Matching only the static rim of the parchment texture
from the installed jar found every supplied table without manual alignment.

Observed correct locations include:

| Fixture family | GUI scale | Result |
|---|---:|---|
| `research1-crop`, `research1-full` | 3 | same note localized in cropped and full-screen forms |
| `research2`–`research5` full window | 3 | exact table origin, confidence about 0.9975 |
| `research5_sm`, `research5_xs` | 3 | exact resized-window origin, confidence about 0.9975 |
| `research5_guiscale2` | 2 | correct scale and origin |
| `research5_guiscale4` | 4 | correct scale and origin |

## 2026-07-14: detector cropping

The inventory model recognized almost nothing when the 342×219 table was fed
as a single wide image. Cropping each exact GTNH 4×12 aspect panel yielded 58
trusted unique aspects on every supplied screenshot, generally at 0.97–0.99
confidence, plus usable digit OCR. Uncertain duplicate cells are excluded.

The field detector consistently identified the roots. The same `research5`
note at three window sizes and GUI scales 2/3/4 always produced
`arbor`, `instrumentum`, and `praecantatio`.

## Replay acceptance criteria

- parchment confidence at least 0.985 (fixtures exceed 0.997)
- at least two field roots and eight detected field cells
- at least 25 trusted palette aspects (fixtures produce 58)
- every planned connector is a detected available aspect
- all roots connected under the aspect relationship graph
- no fixture takes more than 20 placements

## 2026-07-14: first guarded live placement

The first live CoreGraphics action correctly dragged `telum` from its palette
cell and right-clicked axial hex `(-1,1)`. Its palette count decreased and the
icon appeared in the intended cell. Post-click verification initially stopped
because the field model scored this smaller non-root icon at `0.716`, just below
the original `0.72` intake threshold. The field threshold is now `0.65`; exact
grid snapping plus the separate `0.70` execution-verification threshold remain
in force. `live-telum-placed.png` preserves the event as a regression fixture.

## 2026-07-14: first batch attempt and cursor occlusion

The first batch stopped after placing two `ordo` aspects. The palette counter
fell from 654 to 652, and the unhovered first cell was classified as `ordo` at
`0.987`. The final cell remained under the cursor, where Research Tweaks drew a
green hover/drag overlay; that occluded cell was classified as `alienis` at only
`0.678`. Execution correctly rejected it because it was both the wrong class
and below the `0.70` verification threshold. Verification now moves the cursor
to an empty parchment margin after releasing the drag and before capturing.
`live-batch-before-ordo.png` and `live-batch-hovered-ordo.png` preserve the
before/after evidence, and a runtime test locks the move-before-capture order.

## 2026-07-14: multi-note batch and swap tooltip

The next live batch completely solved notes 1 and 2, reaching zero-placement
connected boards with 11 and 12 detected aspects. After the second three-click
note swap, the cursor remained on the table note slot and its large tooltip
covered the upper-right palette. The untouched third note had four roots, but
only 46 palette entries remained trusted, so the solver correctly refused to
invent a bridge. Reusing the unobscured 58-entry palette from the immediately
preceding capture produces a valid nine-placement plan for that same field.

Swaps now park the cursor on the inert parchment margin before capturing the
next note. Resume classification also separates the two completed dark notes
(live tan coverage `0.204`) from the four pending parchment notes (`0.461`), so
an interrupted batch does not queue completed notes again. The three states are
preserved under `screenshots/regressions/` and covered by replay tests.

## 2026-07-15: solver order versus global aspect grouping

The resumed batch completed the previously blocked four-root note with nine
placements, then began the next note. Its solver path contained
`praecantatio → potentia → praecantatio`; the old executor globally grouped
both `praecantatio` placements into one drag. The first placement succeeded,
but the second cell did not yet have its intervening `potentia` spatial bridge.
GTNH consumed both units (palette count `124 → 122`) while leaving the second
cell empty, and post-click verification stopped the batch.

Execution now follows solver order exactly and groups only immediately
consecutive repetitions. This retains efficient multi-click drags without
moving any aspect ahead of the bridge that makes its cell valid. The completed
prior note, new-note start, and before/after failure frames are preserved under
`screenshots/regressions/`; unit and model-backed tests lock both the ordering
and the observed live evidence.

## 2026-07-15: transient placement animation

A larger batch completed its first 17-aspect note, then stopped on `telum` in
the next note. The palette count fell from 22 to 21 and the target visibly
contained an early red/green placement animation, but the detector produced no
`telum` prediction even at confidence `0.10`. An unrelated previously verified
`vacuos` also disappeared from field detections in the same frame, confirming
that the snapshot was transient rather than evidence of a wrong click.

Verification now retries up to two additional screenshots after a short settle
delay. Retries never send another placement input and must still observe the
exact aspect in the exact cell at confidence `0.70` or higher. The completed
prior note, next-note start, and before/transient frames are preserved under
`screenshots/regressions/`.

## 2026-07-15: count-aware routing and run telemetry

Palette digit detections already supplied exact trusted counts, but the old
secondary solver cost capped abundance at 20. Routing is now lexicographic:
minimum placements remain absolute, then equal-length routes minimize summed
`1 / count`, so high-stock aspects are preferred without taking longer paths.

Every live invocation now creates `artifacts/runs/<run-id>/` with append-only
JSONL events, retained captures, initial preview artifacts, a machine-readable
summary, and a human timing table. It records actual palette counts, planned
usage, estimated remaining counts, verification attempts, note durations,
model inference, screen capture, solver time, native input calls, and deliberate
delays. This makes future speed changes evidence-driven rather than speculative.

Run the suite with the downloaded model directory:

```bash
THAUM_AUTO_TEST_MODELS="$HOME/.cache/thaumcraft-automator/models/v1.2.1" \
  uv run pytest
```
