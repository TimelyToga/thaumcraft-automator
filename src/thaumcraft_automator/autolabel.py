from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image

from .types import Cell, GuiLocation
from .vision import discover_minecraft, hex_center, locate_gui


DEFAULT_CONTEXT_LOGICAL_SIZE = 48
DEFAULT_OUTPUT_PIXELS = 192


def _json_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _source_id(path: Path, run_directory: Path) -> str:
    try:
        return str(path.resolve().relative_to(run_directory.resolve()))
    except ValueError:
        return path.name


def _capture_path(path_text: str, run_directory: Path) -> Path:
    candidate = Path(path_text).expanduser()
    if not candidate.is_absolute():
        candidate = run_directory / candidate
    resolved = candidate.resolve()
    if not resolved.is_relative_to(run_directory.resolve()):
        raise ValueError(
            f"capture path escapes its run directory: {path_text}"
        )
    return resolved


def build_action_dataset(
    runs_root: Path,
    output: Path,
    *,
    minecraft: Path | None = None,
    context_logical_size: int = DEFAULT_CONTEXT_LOGICAL_SIZE,
    output_pixels: int = DEFAULT_OUTPUT_PIXELS,
) -> dict[str, Any]:
    """Build privacy-safe temporal crops labeled by commanded live actions.

    The action supplies an exact aspect and cell label, but a failed detector
    does not prove whether the game rendered the placement. The manifest keeps
    that distinction explicit instead of turning ambiguous failures into noisy
    positive training labels.
    """
    runs_root = runs_root.expanduser().resolve()
    output = output.expanduser().resolve()
    manifest_path = output / "manifest.jsonl"
    summary_path = output / "summary.json"
    if manifest_path.exists() or summary_path.exists():
        raise ValueError(
            f"dataset output already exists: {output}; choose a new directory"
        )
    if context_logical_size <= 0 or output_pixels <= 0:
        raise ValueError("dataset crop sizes must be positive")
    minecraft = discover_minecraft(minecraft)
    crops = output / "crops"
    crops.mkdir(parents=True, exist_ok=True)

    @lru_cache(maxsize=8)
    def frame(path_text: str) -> tuple[Image.Image, GuiLocation]:
        image = Image.open(path_text).convert("RGB")
        return image, locate_gui(image, minecraft)

    def save_crop(source: Path, cell: Cell, destination: Path) -> int:
        image, gui = frame(str(source.resolve()))
        logical_x, logical_y = hex_center(cell)
        center_x = gui.parchment_x + logical_x * gui.scale
        center_y = gui.parchment_y + logical_y * gui.scale
        radius = context_logical_size * gui.scale / 2
        crop = image.crop((
            round(center_x - radius),
            round(center_y - radius),
            round(center_x + radius),
            round(center_y + radius),
        ))
        crop.resize(
            (output_pixels, output_pixels),
            Image.Resampling.NEAREST,
        ).save(destination)
        return gui.scale

    records: list[dict[str, Any]] = []
    skipped = 0
    for events_path in sorted(runs_root.glob("*/events.jsonl")):
        run_directory = events_path.parent
        events = _json_lines(events_path)
        note: int | None = None
        attempt = 1
        for index, event in enumerate(events):
            if event.get("event") == "run.attempt.started":
                attempt = int(event["attempt"])
                continue
            if event.get("event") == "note.started":
                note = int(event["note"])
                continue
            if event.get("event") != "placement_run.started":
                continue
            outcome_index = next(
                (
                    candidate
                    for candidate in range(index + 1, len(events))
                    if events[candidate].get("event")
                    in {"placement_run.verified", "placement_run.failed"}
                ),
                None,
            )
            if outcome_index is None:
                skipped += len(event.get("cells", []))
                continue
            outcome = events[outcome_index]
            capture_paths = [
                _capture_path(item["path"], run_directory)
                for item in events[index + 1:outcome_index]
                if item.get("event") == "capture.saved"
            ]
            # The first capture is the stable pre-click frame; later captures
            # are post-click verification attempts.
            if len(capture_paths) < 2 or any(not path.is_file() for path in capture_paths):
                skipped += len(event.get("cells", []))
                continue
            pre, posts = capture_paths[0], capture_paths[1:]
            failed_cell = (
                Cell(**outcome["cell"])
                if outcome["event"] == "placement_run.failed"
                else None
            )
            for raw_cell in event["cells"]:
                cell = Cell(**raw_cell)
                sample_id = f"sample-{len(records) + 1:06d}"
                pre_name = f"{sample_id}-pre.png"
                scales = [save_crop(pre, cell, crops / pre_name)]
                post_names: list[str] = []
                for post_index, post in enumerate(posts, start=1):
                    name = f"{sample_id}-post-{post_index:02d}.png"
                    scales.append(save_crop(post, cell, crops / name))
                    post_names.append(name)
                if outcome["event"] == "placement_run.verified":
                    render_status = "detector_verified"
                elif cell == failed_cell:
                    render_status = "ambiguous_verification_failure"
                else:
                    render_status = "co_run_unresolved"
                records.append({
                    "sample_id": sample_id,
                    "run_id": run_directory.name,
                    "attempt": attempt,
                    "note": note,
                    "placement_run": event.get("run"),
                    "commanded_aspect": event["aspect"],
                    "cell": {"q": cell.q, "r": cell.r},
                    "label_provenance": "commanded_action",
                    "render_status": render_status,
                    "detector_observed": (
                        outcome.get("observed") if cell == failed_cell else None
                    ),
                    "detector_candidates": (
                        outcome.get("candidates") if cell == failed_cell else None
                    ),
                    "pre_crop": f"crops/{pre_name}",
                    "post_crops": [f"crops/{name}" for name in post_names],
                    "stationary_hard_negative_pairs": [
                        [f"crops/{post_names[0]}", f"crops/{name}"]
                        for name in post_names[1:]
                    ],
                    "source_pre": _source_id(pre, run_directory),
                    "source_posts": [
                        _source_id(path, run_directory) for path in posts
                    ],
                    "gui_scales": scales,
                })

    if not records:
        raise ValueError(f"no complete placement sequences found under {runs_root}")
    with manifest_path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
    status_counts: dict[str, int] = {}
    aspect_counts: dict[str, int] = {}
    for record in records:
        status = record["render_status"]
        aspect = record["commanded_aspect"]
        status_counts[status] = status_counts.get(status, 0) + 1
        aspect_counts[aspect] = aspect_counts.get(aspect, 0) + 1
    summary = {
        "samples": len(records),
        "skipped_incomplete_samples": skipped,
        "status_counts": dict(sorted(status_counts.items())),
        "aspect_counts": dict(sorted(aspect_counts.items())),
        "context_logical_size": context_logical_size,
        "output_pixels": output_pixels,
        "manifest": str(manifest_path),
        "privacy": "Only target-centered parchment crops are emitted; full screens are not copied.",
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary
