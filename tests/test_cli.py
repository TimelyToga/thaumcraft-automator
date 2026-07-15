import json
from pathlib import Path

from PIL import Image

from thaumcraft_automator import cli
from thaumcraft_automator.types import (
    Analysis,
    Cell,
    DetectedHex,
    GuiLocation,
    PaletteEntry,
    Placement,
    ResearchPlan,
)


def test_dry_run_writes_durable_log_and_initial_artifacts(
    monkeypatch, tmp_path: Path
) -> None:
    artifacts = tmp_path / "live"
    runs = tmp_path / "runs"
    cell = Cell(0, 0)
    analysis = Analysis(
        tmp_path / "capture.png",
        GuiLocation(10, 20, 3, 0.999, 100, 100),
        {cell: DetectedHex(cell, "aer", 0.99, 200, 200)},
        {"ordo": PaletteEntry("ordo", 643, 0.99, 50, 50, "left", 0, 0)},
    )
    plan = ResearchPlan([Placement(Cell(1, 0), "ordo")], {"ordo": 1}, 1)

    monkeypatch.setattr(cli, "discover_minecraft", lambda instance: tmp_path)
    monkeypatch.setattr(cli, "analyze_image", lambda *args, **kwargs: analysis)
    monkeypatch.setattr(cli, "solve", lambda value: plan)
    monkeypatch.setattr(cli, "classify_input_notes", lambda *args: ([], []))

    def capture(output: Path, delay: float, *, log=None) -> Path:
        Image.new("RGB", (640, 480)).save(output)
        return output

    def overlay(source: Path, value: Analysis, output: Path, value_plan) -> None:
        Image.open(source).save(output)

    monkeypatch.setattr(cli, "capture_main", capture)
    monkeypatch.setattr(cli, "draw_overlay", overlay)

    result = cli.main([
        "run",
        "--artifacts", str(artifacts),
        "--run-log-root", str(runs),
    ])

    assert result == 0
    run = next(runs.iterdir())
    summary = json.loads((run / "summary.json").read_text())
    assert summary["status"] == "completed"
    assert summary["metadata"]["execute"] is False
    assert (run / "events.jsonl").is_file()
    assert (run / "timings.txt").is_file()
    assert (run / "initial" / "preview-overlay.png").is_file()
