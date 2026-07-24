import json
from pathlib import Path

import pytest
from PIL import Image

from thaumcraft_automator import cli
from thaumcraft_automator.runtime import AutomationAbort, RecoverableAutomationAbort
from thaumcraft_automator.types import (
    Analysis,
    Cell,
    DetectedHex,
    GuiLocation,
    PaletteEntry,
    Placement,
    ResearchPlan,
)


def test_verify_at_end_flag_and_long_alias() -> None:
    short = cli.build_parser().parse_args(["run", "--verify-at-end"])
    long = cli.build_parser().parse_args(
        ["run", "--final-verification-only"]
    )

    assert short.final_verification_only
    assert long.final_verification_only


def test_verify_at_end_defaults_to_zero_mouse_delay() -> None:
    normal = cli.build_parser().parse_args(["run"])
    fast = cli.build_parser().parse_args(["run", "--verify-at-end"])
    overridden = cli.build_parser().parse_args(
        ["run", "--verify-at-end", "--delay", "0.05"]
    )

    assert cli._mouse_delay(normal) == cli.DEFAULT_MOUSE_DELAY
    assert cli._mouse_delay(fast) == 0.0
    assert cli._mouse_delay(overridden) == 0.05

    negative = cli.build_parser().parse_args(["run", "--delay", "-0.01"])
    with pytest.raises(ValueError, match="--delay must be non-negative"):
        cli._mouse_delay(negative)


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
    assert (run / "initial" / "attempt-001" / "preview-overlay.png").is_file()


def test_verify_at_end_executes_prepared_preview_without_second_delay(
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
    calls: dict[str, object] = {}

    monkeypatch.setattr(cli, "discover_minecraft", lambda instance: tmp_path)
    monkeypatch.setattr(cli, "analyze_image", lambda *args, **kwargs: analysis)
    monkeypatch.setattr(cli, "solve", lambda value: plan)
    monkeypatch.setattr(
        cli, "classify_input_notes", lambda *args: ([4], [6])
    )

    def capture(output: Path, delay: float, *, log=None) -> Path:
        Image.new("RGB", (640, 480)).save(output)
        return output

    def overlay(source: Path, value: Analysis, output: Path, value_plan) -> None:
        Image.open(source).save(output)

    class FakeRunner:
        def __init__(self, *args, **kwargs) -> None:
            calls["mouse_delay"] = args[3]
            calls["final_verification_only"] = kwargs[
                "final_verification_only"
            ]

        def execute_batch(
            self,
            max_notes: int,
            *,
            prepared,
            execution_delay: float,
        ) -> int:
            calls["max_notes"] = max_notes
            calls["prepared"] = prepared
            calls["execution_delay"] = execution_delay
            return 2

    monkeypatch.setattr(cli, "capture_main", capture)
    monkeypatch.setattr(cli, "draw_overlay", overlay)
    monkeypatch.setattr(cli, "LiveRunner", FakeRunner)
    monkeypatch.setattr(
        cli,
        "logged_sleep",
        lambda *args, **kwargs: pytest.fail(
            "end-only execution must not add a second countdown"
        ),
    )

    result = cli.main([
        "run",
        "--execute",
        "--verify-at-end",
        "--artifacts", str(artifacts),
        "--run-log-root", str(runs),
    ])

    prepared = calls["prepared"]
    assert result == 0
    assert calls["mouse_delay"] == 0.0
    assert calls["final_verification_only"] is True
    assert calls["max_notes"] == 19
    assert calls["execution_delay"] == 0.0
    assert prepared.analysis is analysis
    assert prepared.plan is plan
    assert prepared.pending_slots == (4,)
    assert prepared.completed_slots == (6,)
    assert prepared.image.size == (640, 480)


def test_run_retries_recoverable_failure_from_fresh_state(
    monkeypatch, tmp_path: Path
) -> None:
    runs = tmp_path / "runs"
    attempts: list[int] = []
    sleeps: list[float] = []

    def flaky(args, log, attempt: int) -> int:
        attempts.append(attempt)
        if attempt < 3:
            raise RecoverableAutomationAbort("transient placement verification")
        return 0

    monkeypatch.setattr(cli, "_command_run", flaky)
    monkeypatch.setattr(
        cli,
        "logged_sleep",
        lambda log, category, seconds, **fields: sleeps.append(seconds),
    )

    result = cli.main(["run", "--run-log-root", str(runs)])

    assert result == 0
    assert attempts == [1, 2, 3]
    assert sleeps == [cli.OPTIMISTIC_RETRY_DELAY] * 2
    summary = json.loads((next(runs.iterdir()) / "summary.json").read_text())
    assert summary["status"] == "completed"
    assert summary["attempts"] == 3
    assert summary["optimistic_retries"] == 2


def test_non_optimistic_disables_fresh_state_retry(
    monkeypatch, tmp_path: Path
) -> None:
    attempts: list[int] = []

    def fail(args, log, attempt: int) -> int:
        attempts.append(attempt)
        raise RecoverableAutomationAbort("transient placement verification")

    monkeypatch.setattr(cli, "_command_run", fail)

    result = cli.main([
        "run",
        "--non-optimistic",
        "--run-log-root", str(tmp_path / "runs"),
    ])

    assert result == 2
    assert attempts == [1]


def test_optimistic_mode_never_retries_user_abort(
    monkeypatch, tmp_path: Path
) -> None:
    attempts: list[int] = []

    def fail(args, log, attempt: int) -> int:
        attempts.append(attempt)
        raise AutomationAbort("mouse was moved by the user; automation stopped")

    monkeypatch.setattr(cli, "_command_run", fail)

    result = cli.main(["run", "--run-log-root", str(tmp_path / "runs")])

    assert result == 2
    assert attempts == [1]


def test_only_transient_vision_and_solver_errors_are_optimistic() -> None:
    assert cli._is_optimistic_retryable(
        cli.VisionError("research table not found confidently")
    )
    assert cli._is_optimistic_retryable(
        cli.SolverError("no valid spatial/aspect bridge connects the detected roots")
    )
    assert not cli._is_optimistic_retryable(
        cli.VisionError("expected exactly one Thaumcraft jar")
    )
