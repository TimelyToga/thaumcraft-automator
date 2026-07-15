from __future__ import annotations

import math
import zipfile
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .aspects import related
from .models import Detector, FIELD_MODEL, INVENTORY_MODEL, default_model_dir
from .types import (
    Analysis, Cell, DetectedHex, GuiLocation, PaletteEntry, Prediction, ResearchPlan,
)


GUI_WIDTH = 342
GUI_HEIGHT = 279
PARCHMENT_OFFSET = (96, 35)
PARCHMENT_SIZE = 150
PALETTE_Y = 12
PALETTE_WIDTH = 64
PALETTE_HEIGHT = 192
PALETTE_X = {"left": 12, "right": 266}
FIELD_ASPECT_CONFIDENCE = 0.64
HOVERED_FREE_HEX_CONFIDENCE = 0.30
AMBIGUOUS_ASPECT_CONFIDENCE = 0.90


class VisionError(RuntimeError):
    pass


def discover_minecraft(instance: Path | None = None) -> Path:
    if instance is not None:
        candidate = instance.expanduser().resolve()
        if (candidate / ".minecraft").is_dir():
            candidate /= ".minecraft"
        if not (candidate / "mods").is_dir():
            raise VisionError(f"not a Prism/Minecraft directory: {candidate}")
        return candidate

    roots = [
        Path.home() / "Library/Application Support/PrismLauncher/instances",
        Path.home() / ".local/share/PrismLauncher/instances",
    ]
    candidates: list[Path] = []
    for root in roots:
        if root.is_dir():
            candidates.extend(root.glob("*/.minecraft"))
    compatible = [
        path for path in candidates
        if list((path / "mods").glob("ThaumcraftResearchTweaks-1.4.0.jar"))
        and list((path / "mods").glob("Thaumcraft-1.7.10-4.2.3.5.jar"))
    ]
    if not compatible:
        raise VisionError(
            "could not find an instance with Thaumcraft 4.2.3.5 and "
            "ThaumcraftResearchTweaks 1.4.0; pass --instance"
        )
    # GTNH version numbers are embedded in the instance directory. Reverse
    # lexical order selects 2.9.x over the retained 2.8.x instances.
    return sorted(compatible, key=lambda path: path.parent.name, reverse=True)[0]


def load_parchment_template(minecraft: Path) -> tuple[np.ndarray, np.ndarray]:
    jars = sorted((minecraft / "mods").glob("Thaumcraft-1.7.10-4.2.3.5.jar"))
    if len(jars) != 1:
        raise VisionError(f"expected exactly one Thaumcraft 4.2.3.5 jar in {minecraft / 'mods'}")
    with zipfile.ZipFile(jars[0]) as archive:
        with archive.open("assets/thaumcraft/textures/misc/parchment3.png") as source:
            texture = np.asarray(Image.open(source).convert("RGBA"))
    template = np.ascontiguousarray(texture[:PARCHMENT_SIZE, :PARCHMENT_SIZE, :3])
    mask = np.where(texture[:PARCHMENT_SIZE, :PARCHMENT_SIZE, 3] > 0, 255, 0).astype(np.uint8)
    # The research-specific hexes and runes occupy this interior. Matching only
    # the static parchment rim avoids learning anything about a particular note.
    mask[10:141, 15:141] = 0
    return template, mask


def locate_gui(
    image: Image.Image,
    minecraft: Path,
    scales: tuple[int, ...] = (3, 2, 4, 1),
    minimum_confidence: float = 0.985,
) -> GuiLocation:
    screen = np.asarray(image.convert("RGB"))
    template, mask = load_parchment_template(minecraft)
    mask_rgb = np.repeat(mask[:, :, None], 3, axis=2)
    best: tuple[float, int, int, int] | None = None

    for scale in scales:
        if screen.shape[0] // scale < PARCHMENT_SIZE or screen.shape[1] // scale < PARCHMENT_SIZE:
            continue
        for phase_y in range(scale):
            for phase_x in range(scale):
                sampled = np.ascontiguousarray(screen[phase_y::scale, phase_x::scale])
                scores = cv2.matchTemplate(
                    sampled, template, cv2.TM_CCORR_NORMED, mask=mask_rgb
                )
                _, score, _, location = cv2.minMaxLoc(scores)
                candidate = (float(score), scale, location[0] * scale + phase_x,
                             location[1] * scale + phase_y)
                if best is None or candidate[0] > best[0]:
                    best = candidate
        # Scale 3 is the normal configuration and an essentially exact match
        # makes searching the lower-priority scales unnecessary during live use.
        if best is not None and best[0] >= 0.9975:
            break

    if best is None or best[0] < minimum_confidence:
        found = 0.0 if best is None else best[0]
        raise VisionError(
            f"research table not found confidently (best={found:.5f}, "
            f"required={minimum_confidence:.5f}); refusing to click"
        )
    confidence, scale, parchment_x, parchment_y = best
    gui_x = parchment_x - PARCHMENT_OFFSET[0] * scale
    gui_y = parchment_y - PARCHMENT_OFFSET[1] * scale
    if gui_x < 0 or gui_y < 0 or gui_x + GUI_WIDTH * scale > image.width \
            or gui_y + GUI_HEIGHT * scale > image.height:
        raise VisionError("matched parchment does not contain a complete GTNH research GUI")
    return GuiLocation(
        gui_x, gui_y, scale, confidence, parchment_x, parchment_y
    )


def hex_center(cell: Cell) -> tuple[float, float]:
    return (
        75.0 + 9.0 * 1.5 * cell.q,
        75.0 + 9.0 * math.sqrt(3.0) * (cell.r + cell.q / 2.0),
    )


def _snap_hex(x: float, y: float, scale: int) -> tuple[Cell, float]:
    logical_x, logical_y = x / scale, y / scale
    candidates = (Cell(q, r) for q in range(-8, 9) for r in range(-8, 9))
    cell = min(candidates, key=lambda item: math.dist((logical_x, logical_y), hex_center(item)))
    distance = math.dist((logical_x, logical_y), hex_center(cell))
    return cell, distance


def _detect_field(
    image: Image.Image,
    gui: GuiLocation,
    detector: Detector,
) -> tuple[dict[Cell, DetectedHex], list[str]]:
    scale = gui.scale
    crop = image.crop((
        gui.parchment_x,
        gui.parchment_y,
        gui.parchment_x + PARCHMENT_SIZE * scale,
        gui.parchment_y + PARCHMENT_SIZE * scale,
    ))
    # Newly placed (non-root) icons render less prominently than roots. Live
    # evidence includes a correct potentia at 0.648. A hovered free hex is a
    # second special case: its yellow outline scored 0.323 instead of ~0.99.
    # Only free_hex may use that lower band, with a much tighter grid snap.
    predictions = detector.predict(crop, confidence=HOVERED_FREE_HEX_CONFIDENCE)
    by_cell: dict[Cell, list[Prediction]] = defaultdict(list)
    warnings: list[str] = []
    for prediction in predictions:
        cell, distance = _snap_hex(prediction.x, prediction.y, scale)
        weak_hovered_free = (
            prediction.name == "free_hex"
            and prediction.confidence < FIELD_ASPECT_CONFIDENCE
        )
        if prediction.confidence < FIELD_ASPECT_CONFIDENCE and not weak_hovered_free:
            continue
        maximum_distance = 1.0 if weak_hovered_free else 4.0
        if distance > maximum_distance:
            warnings.append(
                f"ignored off-grid field detection {prediction.name} "
                f"({prediction.confidence:.3f}, distance={distance:.2f})"
            )
            continue
        by_cell[cell].append(prediction)

    detected: dict[Cell, DetectedHex] = {}
    for cell, options in by_cell.items():
        prediction = max(options, key=lambda item: item.confidence)
        candidate_scores: dict[str, float] = {}
        for option in options:
            candidate_scores[option.name] = max(
                candidate_scores.get(option.name, 0.0), option.confidence
            )
        center_x, center_y = hex_center(cell)
        detected[cell] = DetectedHex(
            cell,
            prediction.name,
            prediction.confidence,
            gui.parchment_x + center_x * scale,
            gui.parchment_y + center_y * scale,
            tuple(sorted(candidate_scores.items(), key=lambda item: item[1], reverse=True)),
        )

    # The pinned detector sometimes ranks a visually similar label above the
    # correct one for a small placed icon. Resolve only low-confidence winners,
    # and only when an alternate candidate creates a relationship to an
    # adjacent, confidently detected aspect while the winner does not. This
    # recovered a 0.704 metallum mislabeled as 0.851 saxum next to vitreus,
    # without ever rewriting the ~0.98 original research roots.
    for cell, item in list(detected.items()):
        if (
            item.kind in {"free_hex", "script"}
            or item.confidence >= AMBIGUOUS_ASPECT_CONFIDENCE
        ):
            continue
        neighbors = [
            detected[neighbor]
            for neighbor in cell.neighbors()
            if neighbor in detected
            and detected[neighbor].kind not in {"free_hex", "script"}
            and detected[neighbor].confidence >= AMBIGUOUS_ASPECT_CONFIDENCE
        ]
        if not neighbors:
            continue
        winner_links = sum(related(item.kind, neighbor.kind) for neighbor in neighbors)
        alternatives = [
            (name, confidence)
            for name, confidence in item.candidates
            if name not in {"free_hex", "script"}
            and confidence >= FIELD_ASPECT_CONFIDENCE
            and sum(related(name, neighbor.kind) for neighbor in neighbors) > winner_links
        ]
        if not alternatives:
            continue
        replacement, confidence = max(
            alternatives,
            key=lambda candidate: (
                sum(related(candidate[0], neighbor.kind) for neighbor in neighbors),
                candidate[1],
            ),
        )
        detected[cell] = DetectedHex(
            item.cell,
            replacement,
            confidence,
            item.x,
            item.y,
            item.candidates,
        )
        warnings.append(
            f"resolved ambiguous field cell {cell} from {item.kind} "
            f"({item.confidence:.3f}) to {replacement} ({confidence:.3f}) "
            "using adjacent aspect compatibility"
        )
    roots = [item for item in detected.values() if item.kind not in {"free_hex", "script"}]
    if len(roots) < 2:
        raise VisionError(f"field detector found only {len(roots)} research roots")
    if len(detected) < 8:
        raise VisionError(f"field detector found only {len(detected)} hexes")
    return detected, warnings


def _cell_digits(predictions: list[Prediction], scale: int) -> int:
    digits = sorted(
        (item for item in predictions if item.name.isdigit()),
        key=lambda item: item.x,
    )
    deduplicated: list[Prediction] = []
    for digit in digits:
        if deduplicated and abs(digit.x - deduplicated[-1].x) < max(2.0, 0.8 * scale):
            if digit.confidence > deduplicated[-1].confidence:
                deduplicated[-1] = digit
        else:
            deduplicated.append(digit)
    if not deduplicated:
        return 1
    return int("".join(item.name for item in deduplicated))


def _detect_palette(
    image: Image.Image,
    gui: GuiLocation,
    detector: Detector,
) -> tuple[dict[str, PaletteEntry], list[str]]:
    scale = gui.scale
    entries: dict[str, PaletteEntry] = {}
    warnings: list[str] = []
    for side, logical_x in PALETTE_X.items():
        left = gui.x + logical_x * scale
        top = gui.y + PALETTE_Y * scale
        crop = image.crop((
            left, top,
            left + PALETTE_WIDTH * scale,
            top + PALETTE_HEIGHT * scale,
        ))
        predictions = detector.predict(crop, confidence=0.40)
        cells: dict[tuple[int, int], list[Prediction]] = defaultdict(list)
        for prediction in predictions:
            column = int(prediction.x // (16 * scale))
            row = int(prediction.y // (16 * scale))
            if 0 <= column < 4 and 0 <= row < 12:
                cells[column, row].append(prediction)
        for (column, row), options in cells.items():
            aspects = [item for item in options if not item.name.isdigit()]
            if not aspects:
                continue
            aspect = max(aspects, key=lambda item: item.confidence)
            # Unknown cells are excluded. The solver can route around them and
            # never turns a weak classification into an input event.
            if aspect.confidence < 0.75:
                warnings.append(
                    f"omitted uncertain palette cell {side}[{column},{row}] "
                    f"({aspect.name}, {aspect.confidence:.3f})"
                )
                continue
            count = _cell_digits(options, scale)
            entry = PaletteEntry(
                aspect.name,
                count,
                aspect.confidence,
                left + (column * 16 + 8) * scale,
                top + (row * 16 + 8) * scale,
                side,
                column,
                row,
            )
            previous = entries.get(entry.aspect)
            if previous is None or entry.confidence > previous.confidence:
                entries[entry.aspect] = entry
    if len(entries) < 25:
        raise VisionError(f"palette detector trusted only {len(entries)} aspects")
    return entries, warnings


def analyze_image(
    image_path: Path,
    minecraft: Path,
    model_dir: Path | None = None,
) -> Analysis:
    image_path = image_path.expanduser().resolve()
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    gui = locate_gui(image, minecraft)
    models = model_dir or default_model_dir()
    field, field_warnings = _detect_field(image, gui, Detector(FIELD_MODEL, models))
    palette, palette_warnings = _detect_palette(image, gui, Detector(INVENTORY_MODEL, models))
    return Analysis(image_path, gui, field, palette, field_warnings + palette_warnings)


def analyze_field_image(
    image_path: Path,
    minecraft: Path,
    model_dir: Path | None = None,
) -> Analysis:
    """Analyze only the research field, without unrelated palette inference."""
    image_path = image_path.expanduser().resolve()
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    gui = locate_gui(image, minecraft)
    models = model_dir or default_model_dir()
    field, warnings = _detect_field(image, gui, Detector(FIELD_MODEL, models))
    return Analysis(image_path, gui, field, {}, warnings)


def draw_overlay(
    image_path: Path,
    analysis: Analysis,
    output: Path,
    plan: ResearchPlan | None = None,
) -> None:
    with Image.open(image_path) as opened:
        image = opened.convert("RGB")
    draw = ImageDraw.Draw(image)
    scale = analysis.gui.scale
    for cell, item in analysis.hexes.items():
        radius = max(5, 4 * scale)
        color = "#21d45b" if item.kind == "free_hex" else (
            "#777777" if item.kind == "script" else "#ffcc33"
        )
        draw.ellipse((item.x - radius, item.y - radius, item.x + radius, item.y + radius),
                     outline=color, width=max(1, scale))
        if item.kind not in {"free_hex", "script"}:
            draw.text((item.x + radius, item.y - radius), item.kind, fill=color,
                      stroke_width=2, stroke_fill="black")
    for entry in analysis.palette.values():
        radius = 5 * scale
        draw.rectangle((entry.x - radius, entry.y - radius, entry.x + radius, entry.y + radius),
                       outline="#3ad5ff", width=max(1, scale))
    if plan is not None:
        for index, placement in enumerate(plan.placements, 1):
            item = analysis.hexes[placement.cell]
            radius = 6 * scale
            draw.ellipse((item.x - radius, item.y - radius, item.x + radius, item.y + radius),
                         outline="#ff3df2", width=max(2, scale))
            draw.text((item.x - radius, item.y - radius), f"{index}:{placement.aspect}",
                      fill="#ff9cf8", stroke_width=2, stroke_fill="black")
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
