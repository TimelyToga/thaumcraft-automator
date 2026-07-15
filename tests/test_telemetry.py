import json
from pathlib import Path

import pytest

from thaumcraft_automator.telemetry import RunLog


def test_run_log_is_append_only_and_writes_human_summary(tmp_path: Path) -> None:
    log = RunLog(tmp_path, {"execute": True, "model_dir": Path("models")})
    with log.measure("vision.full_analysis", note=1):
        pass
    log.event("placement_run.verified", aspect="ordo", placements=2)
    log.event("note.completed", note=1, placements=2)
    log.event("run.attempt.started", attempt=1)
    log.event("optimistic.retry_scheduled", failed_attempt=1, next_attempt=2)
    log.event("run.attempt.started", attempt=2)

    summary = log.finish("completed", requested_notes=1)

    events = [json.loads(line) for line in log.events_path.read_text().splitlines()]
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert events[0]["event"] == "run.started"
    assert events[-1]["event"] == "run.finished"
    assert summary["notes_completed"] == 1
    assert summary["placements_verified"] == 2
    assert summary["attempts"] == 2
    assert summary["optimistic_retries"] == 1
    assert summary["timings"]["vision.full_analysis"]["count"] == 1
    assert "Notes completed: 1" in log.text_path.read_text()


def test_failed_timing_is_recorded_before_error_is_reraised(tmp_path: Path) -> None:
    log = RunLog(tmp_path)

    with pytest.raises(RuntimeError, match="boom"):
        with log.measure("solver", note=2):
            raise RuntimeError("boom")

    timing = next(event for event in log.events if event["event"] == "timing")
    assert timing["category"] == "solver"
    assert timing["outcome"] == "error"
    assert timing["error_type"] == "RuntimeError"
