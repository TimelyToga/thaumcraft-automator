import json
from pathlib import Path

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
