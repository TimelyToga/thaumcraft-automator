# Design

## Why a hybrid approach

The pixels contain two different problems. Stable geometry is better solved
classically; icon identity is the part for which a detector is useful. The
pipeline therefore avoids a model for facts the installed game can tell us
exactly.

1. Extract `parchment3.png` from the installed Thaumcraft 4.2.3.5 jar.
2. Match only its static transparent rim at candidate GUI scales 3, 2, 4, 1.
   The research-specific center is masked out.
3. Derive every GUI rectangle from the official Research Tweaks 1.4.0 logical
   layout: parchment `(96,35)`, aspect panels `(12,12)` and `(266,12)`, and
   inventory origin `(83,191)`.
4. Crop the 150×150 parchment for the field detector. Snap every prediction to
   the nearest mathematically generated axial hex center and discard off-grid
   predictions.
5. Crop each 4×12 aspect panel separately for the inventory detector. Group
   aspects and digits by their known 16×16 cell. A whole-GUI inference makes the
   icons too small; exact crops produce high-confidence aspect and count reads.
6. Solve on the product of the spatial hex graph and the Thaumcraft aspect
   relationship graph. A bridge may advance only to an adjacent free hex and a
   directly related aspect that is present in the palette.
7. Preserve solver order, grouping only immediately consecutive equal aspects.
   Start a left drag on the panel cell and use the Research Tweaks
   right-click-while-dragging operation on each target hex in that run.
8. Recapture and verify each run before continuing. Verification accepts an
   exact expected-class prediction, a graph-consistent secondary prediction,
   or the distinctive completed-note state where the free grid disappears and
   the preserved roots are connected. Ambiguous animation frames may be
   recaptured, but the input event is never repeated.

The exact GUI behavior and layout are grounded in the
[`GTNewHorizons/thaumcraft-research-tweaks`](https://github.com/GTNewHorizons/thaumcraft-research-tweaks)
1.4.0 source. The aspect data is based on Thaumcraft 4.2.3.5 and the GTNH/addon
relationships; the independently published
[`jimmon89/tcresearch`](https://github.com/jimmon89/tcresearch) dataset was used
as a CC BY 4.0 cross-check.

## Coordinates and scales

Research Tweaks uses a 342×279 logical GUI. A hex at axial `(q,r)` has a center
relative to the parchment of:

```text
x = 75 + 9 × 1.5 × q
y = 75 + 9 × sqrt(3) × (r + q/2)
```

The screenshots show nearest-neighbor integer GUI scaling. Localization samples
each possible pixel phase for a candidate integer scale before template
matching, so a one-pixel window origin offset is handled without calibration.

CoreGraphics mouse coordinates are display points, while screenshots may be
device pixels. The native helper reports main-display point and pixel bounds;
runtime mapping performs the conversion explicitly.

## Solver behavior

Roots begin as separate connected components. For each pair of components, a
multi-source Dijkstra search walks `(hex, aspect)` states. Moving to a vacant
neighbor costs one placed aspect and must follow an aspect-recipe edge. Moving
into the target component must also satisfy that edge. The cheapest bridge is
committed, detected counts are decremented, and components are recomputed until
all original roots share a valid path.

The objective lexicographically minimizes placed hexes first, then known visual
occlusion risk, then the sum of `1 / detected_count` across otherwise equal
paths. The current risk table contains one strongly evidenced arrangement:
Potentia one lower-right axial step from Praecantatio. This never adds a hex for
model comfort; it only selects a different equal-length route. Palette digit
OCR remains a strict secondary preference: it will never add a hex merely to
conserve an aspect, but it prefers a larger detected count when both routes
require the same number of placements and visibility risk. Live telemetry
shows that the digit OCR is noisier than icon identity, so count changes are
not used to declare a placement successful. If trusted aspect detections cannot
produce a route, the solver fails instead of guessing.

This is a greedy Steiner approximation, not a globally minimal proof. It is
small, deterministic, count-aware at bridge boundaries, and solved all supplied
fixtures in 6–11 placements.

## Batch state machine

Pending notes are constrained to the top two player-inventory rows. A tan-paper
test distinguishes notes from empty gray slots; any occupied non-note in the
input area aborts. After a note completes:

```text
table completed note -> cursor
cursor <-> next pending source slot
pending note on cursor -> table
```

This stores the completed note where the pending note was and avoids needing a
large output area. Only the final note requires one empty bottom-row slot.

The process stops before in-world learning. Once the table closes, the exact
table landmark disappears and hotbar/inventory state becomes a separate vision
and input problem. Keeping that boundary explicit is safer than trying to
reopen the table by a remembered world coordinate.

## Durable run evidence

Each live run has an append-only JSONL event stream plus JSON/text summaries.
Leaf timings distinguish screen capture, image decoding, full ONNX analysis,
GUI-only stability checks, solver time, native mouse-helper calls, and every
intentional delay. Per-note and per-placement-run records add the plan,
aspect-count estimates, verification candidates, completion-state evidence,
attempts, and outcomes. The raw initial screenshot and analysis are saved
before solving, so even a solver failure retains its input. Execution frames
are retained in the same ignored artifact directory, allowing a later
optimization to be based on measured bottlenecks without weakening the
fail-closed checks.

`--verify-at-end` is an explicit alternative verification policy. GUI position
is checked once immediately before a note's input sequence and mouse fail-safes
remain active, but post-placement field inference is deferred until the
complete plan has been entered. The uninterrupted sequence omits intermediate
captures, cursor parking, hover-settle waits, and (unless explicitly overridden
with `--delay`) mouse-event sleeps. It also treats the initial preview as the
prepared first batch state, reusing its image, analysis, plan, and inventory
classification without a second full inference or execution countdown. The
single GUI-location preflight remains immediately before input. The final state
must match Research Tweaks' completed-note presentation; otherwise the attempt
remains a recoverable failure. The mode can therefore tolerate intermediate
aspect-class confusion without silently declaring an unsolved note successful.
Completion is read directly from the table's item slot: the high-tan pending
parchment must become the dark completed scroll. GUI template localization is
retained, but the field and palette models are not invoked for this final
decision.
