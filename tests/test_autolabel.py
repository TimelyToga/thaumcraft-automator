import json
from pathlib import Path

import pytest
from PIL import Image

from thaumcraft_automator import autolabel
from thaumcraft_automator.types import GuiLocation


def test_build_action_dataset_keeps_failed_actions_ambiguous(
    monkeypatch, tmp_path: Path
) -> None:
    runs = tmp_path / "runs"
    run = runs / "run-001"
    captures = run / "captures"
    captures.mkdir(parents=True)
    pre = captures / "pre.png"
    post_one = captures / "post-one.png"
    post_two = captures / "post-two.png"
    Image.new("RGB", (600, 600), "tan").save(pre)
    Image.new("RGB", (600, 600), "purple").save(post_one)
    Image.new("RGB", (600, 600), "purple").save(post_two)
    events = [
        {"event": "run.attempt.started", "attempt": 2},
        {"event": "note.started", "note": 3},
        {
            "event": "placement_run.started",
            "run": 4,
            "aspect": "potentia",
            "cells": [{"q": 1, "r": 0}],
        },
        {"event": "capture.saved", "path": str(pre)},
        {"event": "capture.saved", "path": str(post_one)},
        {"event": "capture.saved", "path": str(post_two)},
        {
            "event": "placement_run.failed",
            "cell": {"q": 1, "r": 0},
            "expected": "potentia",
            "observed": "None",
            "candidates": [],
        },
    ]
    (run / "events.jsonl").write_text(
        "".join(json.dumps(event) + "\n" for event in events)
    )
    monkeypatch.setattr(autolabel, "discover_minecraft", lambda value: tmp_path)
    monkeypatch.setattr(
        autolabel,
        "locate_gui",
        lambda image, minecraft: GuiLocation(0, 0, 3, 1.0, 50, 50),
    )
    output = tmp_path / "dataset"

    summary = autolabel.build_action_dataset(runs, output)

    assert summary["samples"] == 1
    record = json.loads((output / "manifest.jsonl").read_text())
    assert record["commanded_aspect"] == "potentia"
    assert record["label_provenance"] == "commanded_action"
    assert record["render_status"] == "ambiguous_verification_failure"
    assert record["attempt"] == 2
    assert record["note"] == 3
    assert len(record["stationary_hard_negative_pairs"]) == 1
    generated = Image.open(output / record["pre_crop"])
    assert generated.size == (192, 192)

    with pytest.raises(ValueError, match="dataset output already exists"):
        autolabel.build_action_dataset(runs, output)


def test_build_action_dataset_rejects_capture_outside_run(
    monkeypatch, tmp_path: Path
) -> None:
    runs = tmp_path / "runs"
    run = runs / "run-001"
    run.mkdir(parents=True)
    outside = tmp_path / "private.png"
    Image.new("RGB", (600, 600), "tan").save(outside)
    events = [
        {
            "event": "placement_run.started",
            "run": 1,
            "aspect": "aer",
            "cells": [{"q": 0, "r": 0}],
        },
        {"event": "capture.saved", "path": str(outside)},
        {"event": "capture.saved", "path": str(outside)},
        {"event": "placement_run.verified"},
    ]
    (run / "events.jsonl").write_text(
        "".join(json.dumps(event) + "\n" for event in events)
    )
    monkeypatch.setattr(autolabel, "discover_minecraft", lambda value: tmp_path)

    with pytest.raises(ValueError, match="capture path escapes"):
        autolabel.build_action_dataset(runs, tmp_path / "dataset")
