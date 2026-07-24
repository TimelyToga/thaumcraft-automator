from __future__ import annotations

import ctypes
import math
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image

from .models import default_model_dir
from .solver import roots_connected, solve
from .telemetry import RunLog, logged_sleep, measured
from .types import Analysis, Cell, DetectedHex, Placement, ResearchPlan
from .vision import (
    VisionError,
    analyze_image,
    discover_minecraft,
    locate_gui,
)


class AutomationAbort(RuntimeError):
    pass


class RecoverableAutomationAbort(AutomationAbort):
    """A fail-closed stop that is safe to retry from a fresh screenshot."""


@dataclass(frozen=True)
class PreparedBatch:
    image: Image.Image
    analysis: Analysis
    plan: ResearchPlan
    pending_slots: tuple[int, ...]
    completed_slots: tuple[int, ...]


@dataclass(frozen=True)
class ScreenGeometry:
    x: float
    y: float
    width: float
    height: float
    pixels_wide: int
    pixels_high: int

    def to_points(self, x: float, y: float, image_size: tuple[int, int]) -> tuple[float, float]:
        return (
            self.x + x * self.width / image_size[0],
            self.y + y * self.height / image_size[1],
        )


class MouseController:
    def __init__(
        self,
        cache: Path,
        delay: float = 0.14,
        log: RunLog | None = None,
    ):
        self.delay = delay
        self.log = log
        self.binary = cache / "mousectl"
        source = Path(__file__).with_name("mousectl.swift")
        if not self.binary.exists() or self.binary.stat().st_mtime < source.stat().st_mtime:
            self.binary.parent.mkdir(parents=True, exist_ok=True)
            with measured(self.log, "mouse.compile_helper"):
                subprocess.run(
                    ["xcrun", "swiftc", str(source), "-o", str(self.binary),
                     "-framework", "ApplicationServices"],
                    check=True,
                )
        if self._call("trusted") != "yes":
            # AXIsProcessTrustedWithOptions asks macOS to present the standard
            # Accessibility consent UI without blocking on a response.
            self._call("request-trusted")
            raise AutomationAbort(
                "macOS Accessibility permission is not granted to the local mouse "
                f"helper at {self.binary}. No input was sent. A consent prompt was "
                "requested; in System Settings > Privacy & Security > Accessibility, "
                "enable mousectl (or your terminal if that is what macOS lists), then retry."
            )
        values = self._call("screen").split()
        self.screen = ScreenGeometry(
            *(float(value) for value in values[:4]),
            *(int(value) for value in values[4:]),
        )
        self.expected: tuple[float, float] | None = None
        self.left_down = False

    def _call(self, *arguments: object) -> str:
        command = str(arguments[0]) if arguments else "unknown"
        with measured(self.log, f"mouse.helper.{command}"):
            result = subprocess.run(
                [str(self.binary), *(str(argument) for argument in arguments)],
                check=True,
                capture_output=True,
                text=True,
            )
        return result.stdout.strip()

    def position(self) -> tuple[float, float]:
        x, y = self._call("position").split()
        return float(x), float(y)

    def guard(self, expected: bool = True) -> None:
        current = self.position()
        screen = self.screen
        near_corner = (
            (current[0] - screen.x < 12 or screen.x + screen.width - current[0] < 12)
            and (current[1] - screen.y < 12 or screen.y + screen.height - current[1] < 12)
        )
        if near_corner:
            raise AutomationAbort("mouse reached an emergency-stop corner")
        if expected and self.expected is not None and math.dist(current, self.expected) > 10:
            raise AutomationAbort("mouse was moved by the user; automation stopped")

    def _pause(self, action: str) -> None:
        if self.delay > 0:
            logged_sleep(self.log, "delay.mouse", self.delay, action=action)

    def move(self, point: tuple[float, float]) -> None:
        self.guard(expected=self.expected is not None)
        self._call("drag" if self.left_down else "move", *point)
        self.expected = point
        self._pause("move")

    def down(self) -> None:
        if self.expected is None:
            raise AutomationAbort("cannot press at an unknown mouse position")
        self.guard()
        self._call("down", *self.expected)
        self.left_down = True
        self._pause("down")

    def up(self) -> None:
        point = self.position() if self.expected is None else self.expected
        self._call("up", *point)
        self.left_down = False
        self.expected = point
        self._pause("up")

    def right(self) -> None:
        if self.expected is None or not self.left_down:
            raise AutomationAbort("right-click placement requires an active left drag")
        self.guard()
        self._call("right", *self.expected)
        self._pause("right")

    def click(self, point: tuple[float, float]) -> None:
        self.move(point)
        self.guard()
        self._call("click", *point)
        self.expected = point
        self._pause("click")

    def emergency_release(self) -> None:
        if self.left_down:
            try:
                self.up()
            except Exception:
                pass


def screen_recording_allowed() -> bool:
    """Return whether macOS will include application windows in screenshots."""
    if sys_platform() != "darwin":
        return True
    try:
        core_graphics = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
        )
        preflight = core_graphics.CGPreflightScreenCaptureAccess
        preflight.argtypes = []
        preflight.restype = ctypes.c_bool
        return bool(preflight())
    except (AttributeError, OSError):
        # The API was added in macOS 10.15. Do not block older systems solely
        # because the preflight function is unavailable.
        return True


def sys_platform() -> str:
    # Kept behind a function so the permission behavior is testable without
    # changing process-global sys.platform.
    import sys
    return sys.platform


def _terminal_name() -> str:
    value = os.environ.get("TERM_PROGRAM", "your terminal app")
    return {
        "Apple_Terminal": "Terminal",
        "iTerm.app": "iTerm",
        "WarpTerminal": "Warp",
        "WezTerm": "WezTerm",
    }.get(value, value)


def capture_main(
    output: Path,
    delay: float = 0.0,
    *,
    announce_permission: bool = True,
    log: RunLog | None = None,
) -> Path:
    if announce_permission:
        print("Checking macOS Screen Recording permission...", flush=True)
    with measured(log, "permission.screen_recording"):
        recording_allowed = screen_recording_allowed()
    if not recording_allowed:
        terminal = _terminal_name()
        raise AutomationAbort(
            "macOS Screen Recording permission is missing. A denied capture shows "
            "the wallpaper but hides Minecraft windows. Open System Settings > "
            "Privacy & Security > Screen & System Audio Recording, enable "
            f"{terminal}, then fully quit and reopen {terminal} before retrying."
        )
    if delay > 0:
        print(
            f"Capturing in {delay:g} seconds; make the research table visible and "
            "park the cursor outside its GUI now...",
            flush=True,
        )
        logged_sleep(log, "delay.initial_focus", delay)
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with measured(log, "capture.screencapture", path=output):
            subprocess.run(
                ["screencapture", "-x", "-m", str(output)],
                check=True,
                timeout=15,
            )
    except subprocess.TimeoutExpired as error:
        raise AutomationAbort("macOS screencapture did not finish within 15 seconds") from error
    return output


def inventory_slot_center(analysis: Analysis, slot: int) -> tuple[float, float]:
    if not 0 <= slot < 27:
        raise ValueError(f"main inventory slot must be 0..26, got {slot}")
    row, column = divmod(slot, 9)
    scale = analysis.gui.scale
    return (
        analysis.gui.x + (99 + 18 * column) * scale,
        analysis.gui.y + (206 + 18 * row) * scale,
    )


def note_slot_center(analysis: Analysis) -> tuple[float, float]:
    scale = analysis.gui.scale
    return analysis.gui.x + 243 * scale, analysis.gui.y + 18 * scale


def _center_pixels(
    image: Image.Image,
    center: tuple[float, float],
    radius: float,
) -> np.ndarray:
    x, y = center
    pixels = np.asarray(image.convert("RGB"))
    return pixels[
        int(y - radius):int(y + radius),
        int(x - radius):int(x + radius),
    ]


def table_note_state(
    image: Image.Image, analysis: Analysis
) -> tuple[str, float, float]:
    """Classify the table slot as pending, completed, missing, or unknown."""
    radius = 6 * analysis.gui.scale
    pixels = _center_pixels(
        image, note_slot_center(analysis), radius
    ).astype(np.float32)
    chroma = float((pixels.max(axis=2) - pixels.min(axis=2)).mean())
    spatial = float(np.std(pixels, axis=(0, 1)).mean())
    occupied = chroma > 5.0 or spatial > 12.0
    red, green, blue = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    tan = float((
        (red > 110)
        & (green > 60)
        & (red > green * 1.15)
        & (green > blue * 1.15)
    ).mean())
    dark = float((pixels.max(axis=2) < 90).mean())
    if not occupied:
        state = "missing"
    elif tan >= 0.35 and dark < 0.35:
        state = "pending"
    elif tan <= 0.30 and dark >= 0.45:
        state = "completed"
    else:
        state = "unknown"
    return state, tan, dark


def verification_rest_point(analysis: Analysis) -> tuple[float, float]:
    """Return an inert parchment-margin point that cannot obscure a hex."""
    scale = analysis.gui.scale
    return (
        analysis.gui.parchment_x + 8 * scale,
        analysis.gui.parchment_y + 8 * scale,
    )


def _slot_pixels(image: Image.Image, analysis: Analysis, slot: int) -> np.ndarray:
    radius = 6 * analysis.gui.scale
    return _center_pixels(
        image, inventory_slot_center(analysis, slot), radius
    )


def slot_metrics(image: Image.Image, analysis: Analysis, slot: int) -> tuple[bool, float]:
    pixels = _slot_pixels(image, analysis, slot).astype(np.float32)
    chroma = float((pixels.max(axis=2) - pixels.min(axis=2)).mean())
    spatial = float(np.std(pixels, axis=(0, 1)).mean())
    occupied = chroma > 5.0 or spatial > 12.0
    red, green, blue = pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2]
    tan = float((
        (red > 110) & (green > 60) & (red > green * 1.15) & (green > blue * 1.15)
    ).mean())
    return occupied, tan


def classify_input_notes(
    image: Image.Image, analysis: Analysis
) -> tuple[list[int], list[int]]:
    pending: list[int] = []
    completed: list[int] = []
    bad: list[int] = []
    for slot in range(18):
        occupied, tan = slot_metrics(image, analysis, slot)
        # At GUI scale 3, live uncompleted parchment notes measured 0.461 tan
        # coverage while completed blue/dark notes measured 0.204. Keep a wide
        # deadband so interrupted batches can safely resume without reloading
        # their completed source-slot notes.
        if occupied and tan >= 0.35:
            pending.append(slot)
        elif occupied and tan >= 0.15:
            completed.append(slot)
        elif occupied:
            bad.append(slot)
    if bad:
        raise AutomationAbort(
            "batch input area contains non-note items in slots "
            + ", ".join(map(str, bad))
            + "; use only the top two inventory rows for pending notes"
        )
    return pending, completed


def find_pending_notes(image: Image.Image, analysis: Analysis) -> list[int]:
    return classify_input_notes(image, analysis)[0]


def find_output_slot(image: Image.Image, analysis: Analysis) -> int:
    for slot in range(26, 17, -1):
        occupied, _ = slot_metrics(image, analysis, slot)
        if not occupied:
            return slot
    raise AutomationAbort("the bottom inventory row needs one empty final-output slot")


def placement_runs(
    placements: list[Placement],
) -> list[tuple[str, list[Placement]]]:
    """Group only adjacent equal aspects without changing solver path order."""
    runs: list[tuple[str, list[Placement]]] = []
    for placement in placements:
        if runs and runs[-1][0] == placement.aspect:
            runs[-1][1].append(placement)
        else:
            runs.append((placement.aspect, [placement]))
    return runs


PLACEMENT_VERIFICATION_CONFIDENCE = 0.64
ORIGINAL_ROOT_VERIFICATION_CONFIDENCE = 0.80


def _research_completion_visible(before: Analysis, after: Analysis) -> bool:
    """Recognize the state where Research Tweaks hides the completed grid."""
    if len(before.roots) < 2 or after.free_cells:
        return False
    for cell, aspect in before.roots.items():
        item = after.hexes.get(cell)
        if (
            item is None
            or item.confidence_for(aspect) < ORIGINAL_ROOT_VERIFICATION_CONFIDENCE
        ):
            return False
    return roots_connected(set(before.roots), after.roots)


def _placement_evidence(
    item: DetectedHex | None, aspect: str
) -> tuple[float, str]:
    if item is None:
        return 0.0, "missing"
    confidence = item.confidence_for(aspect)
    if confidence < PLACEMENT_VERIFICATION_CONFIDENCE:
        return confidence, "insufficient"
    return confidence, "primary" if item.kind == aspect else "compatible_candidate"


class LiveRunner:
    def __init__(
        self,
        minecraft: Path | None = None,
        model_dir: Path | None = None,
        cache: Path = Path(".cache/live"),
        delay: float = 0.14,
        allow_other_scale: bool = False,
        log: RunLog | None = None,
        capture_dir: Path | None = None,
        final_verification_only: bool = False,
    ):
        self.minecraft = discover_minecraft(minecraft)
        self.model_dir = model_dir or default_model_dir()
        self.cache = cache.resolve()
        self.log = log
        self.capture_dir = (
            capture_dir.resolve() if capture_dir is not None else self.cache
        )
        self.mouse = MouseController(self.cache, delay, log)
        self.allow_other_scale = allow_other_scale
        self.final_verification_only = final_verification_only
        self.capture_number = 0

    def capture(self) -> tuple[Path, Image.Image]:
        self.capture_number += 1
        path = capture_main(
            self.capture_dir / f"capture-{self.capture_number:03d}.png",
            announce_permission=False,
            log=self.log,
        )
        with measured(self.log, "capture.decode", path=path):
            image = Image.open(path).convert("RGB")
        if self.log is not None:
            self.log.event(
                "capture.saved",
                number=self.capture_number,
                path=path,
                width=image.width,
                height=image.height,
            )
        return path, image

    def _point(self, pixel: tuple[float, float], image: Image.Image) -> tuple[float, float]:
        return self.mouse.screen.to_points(*pixel, image.size)

    def _check_scale(self, analysis: Analysis) -> None:
        if analysis.gui.scale != 3 and not self.allow_other_scale:
            raise AutomationAbort(
                f"live execution is focused on GUI scale 3; detected {analysis.gui.scale}. "
                "Use --allow-other-scale only after inspecting a dry-run overlay."
            )

    def _stable_gui(self, expected: Analysis) -> None:
        _, image = self.capture()
        with measured(self.log, "vision.locate_gui"):
            current = locate_gui(
                image,
                self.minecraft,
                scales=(expected.gui.scale,),
                minimum_confidence=0.985,
            )
        if current.scale != expected.gui.scale or math.dist(
            (current.x, current.y), (expected.gui.x, expected.gui.y)
        ) > 3:
            raise AutomationAbort("research GUI moved or resized during execution")

    def _verify_completed_note(self, before: Analysis) -> int:
        """Require the table note to turn from parchment into a scroll."""
        last_observation = "completed scroll was not visible"
        for attempt in range(1, 4):
            if attempt > 1:
                logged_sleep(
                    self.log,
                    "delay.final_verification_retry",
                    0.25,
                    attempt=attempt,
                )
            _, image = self.capture()
            try:
                with measured(
                    self.log,
                    "vision.locate_gui",
                    purpose="final_note_scroll_verification",
                    attempt=attempt,
                ):
                    current = locate_gui(
                        image,
                        self.minecraft,
                        scales=(before.gui.scale,),
                        minimum_confidence=0.985,
                    )
                if current.scale != before.gui.scale or math.dist(
                    (current.x, current.y), (before.gui.x, before.gui.y)
                ) > 3:
                    raise AutomationAbort(
                        "research GUI moved or resized during execution"
                    )
                state, tan, dark = table_note_state(image, before)
                complete = state == "completed"
                last_observation = (
                    f"table_note={state}, tan={tan:.3f}, dark={dark:.3f}"
                )
            except VisionError as error:
                complete = False
                last_observation = str(error)
            if self.log is not None:
                self.log.event(
                    "note.final_verification.observed",
                    attempt=attempt,
                    complete=complete,
                    observation=last_observation,
                )
            if complete:
                if self.log is not None:
                    self.log.event(
                        "note.final_verification.verified",
                        attempt=attempt,
                    )
                return attempt
        if self.log is not None:
            self.log.event(
                "note.final_verification.failed",
                attempts=3,
                observation=last_observation,
            )
        raise RecoverableAutomationAbort(
            "final note scroll verification failed after 3 captures: "
            f"{last_observation}"
        )

    def execute_current(
        self,
        image: Image.Image,
        analysis: Analysis,
        plan: ResearchPlan,
    ) -> None:
        self._check_scale(analysis)
        for aspect, count in plan.used.items():
            entry = analysis.palette.get(aspect)
            if entry is None or entry.count < count:
                raise AutomationAbort(f"trusted palette count changed for {aspect}")
        completed: dict[Cell, str] = {}
        research_complete = False
        final_verification_only = getattr(
            self, "final_verification_only", False
        )
        try:
            if final_verification_only:
                # End-only verification deliberately executes one uninterrupted
                # plan. Confirm the GUI once immediately before input, then rely
                # on the mouse guard until the final completed-scroll check.
                self._stable_gui(analysis)
            # Spatial validity is incremental. A later occurrence of the same
            # aspect may depend on intervening placements, so global grouping
            # can consume an aspect on a not-yet-connected cell. Consecutive
            # runs preserve the solver's path while retaining safe multi-click
            # drags where the path genuinely repeats an aspect.
            for run_index, (aspect, placements) in enumerate(
                placement_runs(plan.placements), start=1
            ):
                run_started = time.perf_counter()
                if self.log is not None:
                    self.log.event(
                        "placement_run.started",
                        run=run_index,
                        aspect=aspect,
                        placements=len(placements),
                        cells=[{"q": item.cell.q, "r": item.cell.r} for item in placements],
                        palette_count_before=analysis.palette[aspect].count,
                        planned_total_for_aspect=plan.used[aspect],
                    )
                if not final_verification_only:
                    self._stable_gui(analysis)
                entry = analysis.palette[aspect]
                self.mouse.move(self._point((entry.x, entry.y), image))
                self.mouse.down()
                for placement in placements:
                    target = analysis.hexes[placement.cell]
                    self.mouse.move(self._point((target.x, target.y), image))
                    self.mouse.right()
                self.mouse.up()

                if final_verification_only:
                    for placement in placements:
                        completed[placement.cell] = placement.aspect
                    if self.log is not None:
                        self.log.event(
                            "placement_run.verification_deferred",
                            run=run_index,
                            aspect=aspect,
                            placements=len(placements),
                            duration_seconds=round(
                                time.perf_counter() - run_started, 6
                            ),
                        )
                    continue

                # Research Tweaks draws a hover/drag overlay on the cell under
                # the cursor. It can substantially occlude the aspect that was
                # just placed, so park on the empty parchment margin before the
                # verification screenshot.
                self.mouse.move(self._point(verification_rest_point(analysis), image))
                logged_sleep(self.log, "delay.hover_settle", 0.35, aspect=aspect)

                verified: Analysis | None = None
                mismatches: list[tuple[Placement, str]] = []
                evidence_by_cell: dict[str, tuple[float, str]] = {}
                attempt = 0
                for attempt in range(1, 4):
                    if attempt > 1:
                        # A freshly placed icon can be captured during its
                        # animation, where even the correct class has no usable
                        # model prediction. Waiting and recapturing is safe;
                        # never repeat the input event on ambiguous evidence.
                        logged_sleep(
                            self.log,
                            "delay.verification_retry",
                            0.25,
                            aspect=aspect,
                            attempt=attempt,
                        )
                    verify_path, _ = self.capture()
                    with measured(
                        self.log,
                        "vision.full_analysis",
                        purpose="placement_verification",
                        aspect=aspect,
                        attempt=attempt,
                    ):
                        verified = analyze_image(
                            verify_path, self.minecraft, self.model_dir
                        )
                    mismatches = []
                    evidence_by_cell = {}
                    research_complete = _research_completion_visible(analysis, verified)
                    if not research_complete:
                        for placement in placements:
                            item = verified.hexes.get(placement.cell)
                            confidence, basis = _placement_evidence(
                                item, placement.aspect
                            )
                            evidence_by_cell[
                                f"{placement.cell.q},{placement.cell.r}"
                            ] = (confidence, basis)
                            if confidence >= PLACEMENT_VERIFICATION_CONFIDENCE:
                                continue
                            observed = "None" if item is None else (
                                f"{item.kind} at confidence {item.confidence:.3f}"
                            )
                            mismatches.append((placement, observed))
                    if not mismatches:
                        break
                    if self.log is not None and attempt < 3:
                        self.log.event(
                            "placement_run.retrying_verification",
                            run=run_index,
                            aspect=aspect,
                            attempt=attempt,
                            mismatches=[
                                {
                                    "cell": {
                                        "q": item.cell.q,
                                        "r": item.cell.r,
                                    },
                                    "expected": item.aspect,
                                    "observed": observed,
                                }
                                for item, observed in mismatches
                            ],
                        )
                if mismatches:
                    placement, observed = mismatches[0]
                    if self.log is not None:
                        self.log.event(
                            "placement_run.failed",
                            run=run_index,
                            aspect=aspect,
                            attempts=attempt,
                            cell={"q": placement.cell.q, "r": placement.cell.r},
                            expected=placement.aspect,
                            observed=observed,
                            candidates=(
                                []
                                if verified is None
                                or verified.hexes.get(placement.cell) is None
                                else verified.hexes[placement.cell].candidates
                            ),
                            free_hexes=(
                                None if verified is None else len(verified.free_cells)
                            ),
                            duration_seconds=round(
                                time.perf_counter() - run_started, 6
                            ),
                        )
                    raise RecoverableAutomationAbort(
                        f"post-click verification failed after {attempt} captures "
                        f"at {placement.cell}: expected {placement.aspect}, "
                        f"saw {observed}"
                    )
                assert verified is not None
                for placement in placements:
                    completed[placement.cell] = placement.aspect
                if self.log is not None:
                    after_entry = verified.palette.get(aspect)
                    self.log.event(
                        "placement_run.verified",
                        run=run_index,
                        aspect=aspect,
                        placements=len(placements),
                        verification_attempts=attempt,
                        duration_seconds=round(
                            time.perf_counter() - run_started, 6
                        ),
                        palette_count_before=entry.count,
                        palette_count_after=(
                            None if after_entry is None else after_entry.count
                        ),
                        research_complete=research_complete,
                        confidence_by_cell={
                            key: round(value[0], 6)
                            for key, value in evidence_by_cell.items()
                        },
                        verification_basis_by_cell={
                            key: value[1] for key, value in evidence_by_cell.items()
                        },
                    )
                if research_complete:
                    break
            if final_verification_only:
                attempts = self._verify_completed_note(analysis)
                research_complete = True
                if self.log is not None:
                    self.log.event(
                        "note.final_verification.completed",
                        attempts=attempts,
                        planned_placements=len(plan.placements),
                    )
            final_assignment = dict(analysis.roots) | completed
            if not research_complete and not roots_connected(
                set(analysis.roots), final_assignment
            ):
                raise AutomationAbort("post-click graph verification did not connect every original root")
        finally:
            self.mouse.emergency_release()

    def swap_completed_for_next(
        self,
        image: Image.Image,
        analysis: Analysis,
        source_slot: int,
    ) -> None:
        # This three-click swap stores the completed note in the source slot and
        # places the pending note into the table without needing a spare slot.
        table = self._point(note_slot_center(analysis), image)
        source = self._point(inventory_slot_center(analysis, source_slot), image)
        self.mouse.click(table)
        self.mouse.click(source)
        self.mouse.click(table)
        # The last click leaves the cursor over the new note and opens a large
        # tooltip across the aspect palette. Clear it before analyzing the next
        # note, just as placement verification clears hex hover overlays.
        self.mouse.move(self._point(verification_rest_point(analysis), image))
        logged_sleep(self.log, "delay.swap_settle", 0.75, source_slot=source_slot)
        if self.log is not None:
            self.log.event("note.swapped", source_slot=source_slot)

    def move_final_to_output(
        self,
        image: Image.Image,
        analysis: Analysis,
        output_slot: int,
    ) -> None:
        self.mouse.click(self._point(note_slot_center(analysis), image))
        self.mouse.click(self._point(inventory_slot_center(analysis, output_slot), image))

    def execute_batch(
        self,
        max_notes: int = 19,
        *,
        prepared: PreparedBatch | None = None,
        execution_delay: float = 3.0,
    ) -> int:
        if prepared is None:
            first_path, first_image = self.capture()
            with measured(
                self.log,
                "vision.full_analysis",
                purpose="batch_initial",
            ):
                analysis = analyze_image(
                    first_path, self.minecraft, self.model_dir
                )
            with measured(self.log, "inventory.classify"):
                pending, completed = classify_input_notes(
                    first_image, analysis
                )
                output_slot = find_output_slot(first_image, analysis)
            first_plan: ResearchPlan | None = None
        else:
            first_image = prepared.image
            analysis = prepared.analysis
            pending = list(prepared.pending_slots)
            completed = list(prepared.completed_slots)
            first_plan = prepared.plan
            with measured(self.log, "inventory.find_output"):
                output_slot = find_output_slot(first_image, analysis)
        self._check_scale(analysis)
        sources = pending[:max(0, max_notes - 1)]
        total = 1 + len(sources)
        if self.log is not None:
            self.log.event(
                "batch.started",
                notes=total,
                pending_slots=sources,
                completed_slots=completed,
                output_slot=output_slot,
                roots=len(analysis.roots),
                palette_counts={
                    aspect: entry.count
                    for aspect, entry in sorted(analysis.palette.items())
                },
            )
        if execution_delay > 0:
            print(
                f"About to solve {total} note(s). Move the mouse to any screen "
                f"corner to stop between actions. Starting in "
                f"{execution_delay:g} seconds...",
                flush=True,
            )
            logged_sleep(
                self.log, "delay.execution_start", execution_delay
            )
        else:
            print(
                f"About to solve {total} note(s). Move the mouse to any screen "
                "corner to stop between actions. Starting now...",
                flush=True,
            )
        current_image = first_image
        current_analysis = analysis
        for index in range(total):
            note_number = index + 1
            note_started = time.perf_counter()
            if index == 0 and first_plan is not None:
                current_plan = first_plan
            else:
                with measured(self.log, "solver", note=note_number):
                    current_plan = solve(current_analysis)
            print(
                f"note {note_number}/{total}: {len(current_plan.placements)} placements",
                flush=True,
            )
            if self.log is not None:
                self.log.event(
                    "note.started",
                    note=note_number,
                    total_notes=total,
                    roots=len(current_analysis.roots),
                    placements=len(current_plan.placements),
                    used=current_plan.used,
                    palette_before={
                        aspect: current_analysis.palette[aspect].count
                        for aspect in sorted(current_plan.used)
                    },
                )
            self.execute_current(current_image, current_analysis, current_plan)
            if self.log is not None:
                self.log.event(
                    "note.completed",
                    note=note_number,
                    placements=len(current_plan.placements),
                    used=current_plan.used,
                    duration_seconds=round(
                        time.perf_counter() - note_started, 6
                    ),
                    estimated_remaining={
                        aspect: current_analysis.palette[aspect].count - count
                        for aspect, count in sorted(current_plan.used.items())
                    },
                )
            if index < len(sources):
                self.swap_completed_for_next(
                    current_image, current_analysis, sources[index]
                )
                next_path, current_image = self.capture()
                with measured(
                    self.log,
                    "vision.full_analysis",
                    purpose="next_note",
                    note=note_number + 1,
                ):
                    current_analysis = analyze_image(
                        next_path, self.minecraft, self.model_dir
                    )
            else:
                self.move_final_to_output(current_image, current_analysis, output_slot)
                if self.log is not None:
                    self.log.event("batch.final_note_stored", output_slot=output_slot)
        return total
