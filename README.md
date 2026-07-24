# Thaumcraft Automator

A scale-aware, fail-closed research solver for **GT New Horizons 2.9.x**,
Thaumcraft 4.2.3.5, and Thaumcraft Research Tweaks 1.4.0 on macOS.

It automatically finds the table, reads the research field and both aspect
panels, constructs a valid aspect/spatial path, and can place it using Research
Tweaks' left-drag + right-click controls. There are no manually aligned screen
coordinates. GUI scale 3 is the live-execution target; scales 2 and 4 are
recognized and covered by offline replay.

> [!WARNING]
> Live runs capture the entire main display and retain raw screenshots plus
> absolute local paths under `artifacts/runs/`. Keep unrelated windows and
> notifications off that display. Review and redact run artifacts before
> attaching them to a public issue; do not upload a raw run directory.

## Safe first run

Python 3.12 and [`uv`](https://docs.astral.sh/uv/) are recommended:

```bash
uv sync --locked --all-extras --python 3.12
uv run thaum-auto setup
uv run thaum-auto replay screenshots --artifacts artifacts/replay
```

`setup` discovers the GTNH Prism instance and downloads two models from the
pinned upstream commit. Each file must match its committed SHA-256 and pass an
ONNX graph allowlist before ONNX Runtime can open it. Models are cached outside
the repository; this project does not redistribute the unlicensed upstream
files.

To inspect a fresh in-game note without sending input:

```bash
uv run thaum-auto run
```

The command waits three seconds before its first capture so you can focus
Minecraft and expose the research table. On macOS, enable the terminal app that
launches `thaum-auto` under **System Settings → Privacy & Security → Screen &
System Audio Recording**, then fully quit and reopen that terminal. Without
this permission macOS returns the desktop wallpaper while deliberately hiding
the Java/Minecraft window; the tool detects that condition before analysis.

This writes `artifacts/live/preview-overlay.png` and `preview.json`. Confirm the
roots, numbered magenta placements, and aspect names before enabling input.

Every `run` also creates a unique directory under `artifacts/runs/` containing:

- append-only `events.jsonl` with timestamps for every measured phase
- `summary.json` and a human-readable `timings.txt`
- the raw initial capture and analysis, even if inference or solving fails;
  successful previews also retain the overlay and plan JSON; separate
  `attempt-NNN` directories preserve every fresh-state retry
- every guarded execution screenshot under per-attempt `captures/` directories

The log separates screen capture, model inference, solving, native mouse-helper
calls, intentional safety/settle delays, note swaps, retries, and totals. Each
note records detected aspect-count estimates, planned consumption, and
estimated remaining counts. Digit OCR is useful as a secondary route hint but
is not trusted as placement-verification evidence. A failed run writes its
summary before returning the error.
Because every verification frame is retained, a large batch can use several
hundred MiB; `timings.txt` reports the run's artifact size, and old ignored
directories under `artifacts/runs/` may be deleted whenever no longer useful.

The retained action log can also produce a privacy-safe temporal training set:

```bash
thaum-auto build-dataset \
  --runs artifacts/runs \
  --output artifacts/datasets/live-actions-$(date +%Y%m%d)
```

Only target-centered parchment crops are copied; full desktop screenshots are
never included. The commanded aspect and exact axial cell are deterministic
labels. Failed visual verification remains explicitly `ambiguous` rather than
being silently promoted to a positive example, and repeated post-click frames
are emitted as animation/settling hard negatives.

## Inventory setup and batch mode

Thaumcraft Research Tweaks has two distinct scribing-tool requirements:

1. Creating/unlocking notes needs paper and a scribing tool.
2. Solving notes needs a research note and a scribing tool in the table.

This program starts at step 2. Keeping one tool for note creation and another
in the research table is the least annoying arrangement.

Before batch execution:

1. Put the first research note in the table and leave a working scribing tool
   in its table slot.
2. Put every additional **pending research note** in the top two rows of the
   player inventory, left-to-right. Do not put unrelated items there.
3. Leave at least one empty slot in the bottom player-inventory row.
4. Open the research table at GUI scale 3.
5. Keep the game fully visible on the main display.

Then run:

```bash
uv run thaum-auto run --execute
```

The program first performs another dry analysis, pauses for three seconds, and
then solves the current note plus every note-like item in the two input rows.
A three-click swap stores each completed note in the source slot and loads the
next one. The final completed note goes to the empty bottom-row slot. Use
`--max-notes N` to cap a batch or `--current-only` to leave the completed current
note in the table.

If intermediate aspect classification is unreliable for a particular note,
add `--verify-at-end` (also accepted as `--final-verification-only`). This still
checks that the GUI has not moved immediately before starting a note, but it
then executes the entire planned path without intermediate captures, cursor
parking, settle waits, or mouse-event delay. It then requires the Research
Tweaks completed-note state before swapping to the next note. This trades
earlier failure detection for tolerance of overlapped or visually confused
aspect icons and much faster execution. Pass `--delay SECONDS` explicitly if
the zero-delay input pace needs to be slowed down. The initial three-second
focus countdown is retained, while the preview image, analysis, solution, and
inventory classification are reused for the first note instead of repeating
them behind a second countdown. The final check does not run the aspect
detector: it verifies that the item in the research table's note slot changed
from the tan pending parchment to the dark completed scroll.

By default, live runs are optimistic about transient perception failures. If
GUI localization, field/palette detection, path generation, or post-click
verification fails in one frame, the program makes up to three bounded
fresh-state retries. Each retry takes a new screenshot and replans the current
table exactly as a manual rerun would; it never blindly repeats the failed
click. Mouse movement, an emergency-stop corner, missing permissions, invalid
inventory contents, and GUI movement remain immediate hard stops. Add
`--non-optimistic` to restore strict fail-on-first-error behavior.

Move the mouse to any screen corner to request an emergency stop between input
events. Moving the mouse away from the program's expected position also aborts.
For `--execute`, macOS also requires **Privacy & Security → Accessibility**
permission for the locally compiled `.cache/live/mousectl` helper (or the
terminal, if that is what macOS lists). The program requests the standard
consent prompt and sends no input until the helper reports that it is trusted.

### Important completion boundary

The batch **solves/completes** the research notes but leaves them in inventory.
Right-click the completed notes afterward to learn them. Automatically learning
would require closing the table, taking over hotbar contents, and reopening a
GUI that can no longer be localized from the table texture; this version
deliberately does not guess through that unsafe transition.

## Commands

```text
thaum-auto setup                  download/hash/validate models
thaum-auto analyze IMAGE         print detected GUI, roots, cells, palette
thaum-auto plan IMAGE            print a solution; optionally --overlay FILE
thaum-auto replay DIRECTORY      solve all PNG fixtures with overlays/report
thaum-auto build-dataset         crop action-labeled temporal training pairs
thaum-auto run                    capture and preview; no input by default
thaum-auto run --execute          guarded batch execution
thaum-auto run --execute --verify-at-end  verify only completed notes
thaum-auto run --execute --non-optimistic  disable fresh-state recovery
```

If auto-discovery selects the wrong retained Prism instance, add
`--instance '/path/to/instance/.minecraft'` after the subcommand.

## Tested target

- GTNH `2.9.0-beta-2` instance
- `Thaumcraft-1.7.10-4.2.3.5.jar`
- `ThaumcraftResearchTweaks-1.4.0.jar`
- macOS, windowed Minecraft
- GUI scales 2, 3, and 4; scale 3 receives the strictest live support
- thirteen supplied/live screenshots across 1040×859, 1155×1034, 2116×1210,
  3440×1440, and 3552×1527
- sixteen additional guarded-batch state captures under `screenshots/regressions/`

See [docs/DESIGN.md](docs/DESIGN.md) and
[experiments/README.md](experiments/README.md) for the architecture, evidence,
and remaining live-validation checklist.

## Licensing and project status

Original source code and documentation are licensed under the [MIT License](LICENSE).
Third-party data, externally downloaded model weights, and game screenshots
have separate or unknown rights described in [NOTICE.md](NOTICE.md); the MIT
license does not grant rights to those materials. This is an unofficial
community project and is not affiliated with or endorsed by Mojang, Microsoft,
Thaumcraft, or GT New Horizons.
