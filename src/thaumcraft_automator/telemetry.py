from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator


def _json_value(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_value(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


class RunLog:
    """Append-only live-run events plus a compact timing summary."""

    def __init__(self, root: Path, metadata: dict[str, Any] | None = None):
        started = datetime.now().astimezone()
        self.run_id = f"{started:%Y%m%d-%H%M%S-%f}-{os.getpid()}"
        self.directory = root.expanduser().resolve() / self.run_id
        self.directory.mkdir(parents=True, exist_ok=False)
        self.events_path = self.directory / "events.jsonl"
        self.summary_path = self.directory / "summary.json"
        self.text_path = self.directory / "timings.txt"
        self.started_at = started
        self.started_perf = time.perf_counter()
        self.metadata = _json_value(metadata or {})
        self.events: list[dict[str, Any]] = []
        self.timings: dict[str, list[float]] = {}
        self.finished = False
        self.event("run.started", run_id=self.run_id, metadata=self.metadata)

    def event(self, name: str, **fields: Any) -> dict[str, Any]:
        record = {
            "sequence": len(self.events) + 1,
            "timestamp": datetime.now().astimezone().isoformat(),
            "elapsed_seconds": round(time.perf_counter() - self.started_perf, 6),
            "event": name,
            **_json_value(fields),
        }
        with self.events_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
            stream.flush()
        self.events.append(record)
        return record

    @contextmanager
    def measure(self, category: str, **fields: Any) -> Iterator[None]:
        started = time.perf_counter()
        try:
            yield
        except BaseException as error:
            duration = time.perf_counter() - started
            self._timing(
                category,
                duration,
                outcome="error",
                error_type=type(error).__name__,
                **fields,
            )
            raise
        else:
            self._timing(category, time.perf_counter() - started, **fields)

    def _timing(self, category: str, duration: float, **fields: Any) -> None:
        self.timings.setdefault(category, []).append(duration)
        self.event(
            "timing",
            category=category,
            duration_seconds=round(duration, 6),
            **fields,
        )

    def sleep(self, category: str, seconds: float, **fields: Any) -> None:
        with self.measure(category, requested_seconds=seconds, **fields):
            time.sleep(seconds)

    def finish(self, status: str, **outcome: Any) -> dict[str, Any]:
        if self.finished and self.summary_path.is_file():
            return json.loads(self.summary_path.read_text())
        elapsed = time.perf_counter() - self.started_perf
        self.event(
            "run.finished",
            status=status,
            duration_seconds=round(elapsed, 6),
            **outcome,
        )
        artifact_bytes = sum(
            path.stat().st_size
            for path in self.directory.rglob("*")
            if path.is_file()
        )
        summary = {
            "run_id": self.run_id,
            "status": status,
            "started_at": self.started_at.isoformat(),
            "finished_at": datetime.now().astimezone().isoformat(),
            "duration_seconds": round(elapsed, 6),
            "metadata": self.metadata,
            "outcome": _json_value(outcome),
            "event_count": len(self.events),
            "artifact_bytes": artifact_bytes,
            "notes_completed": sum(
                event["event"] == "note.completed" for event in self.events
            ),
            "placements_verified": sum(
                int(event.get("placements", 0))
                for event in self.events
                if event["event"] == "placement_run.verified"
            ),
            "captures": len(self.timings.get("capture.screencapture", [])),
            "attempts": sum(
                event["event"] == "run.attempt.started" for event in self.events
            ),
            "optimistic_retries": sum(
                event["event"] == "optimistic.retry_scheduled"
                for event in self.events
            ),
            "timings": {
                category: {
                    "count": len(values),
                    "total_seconds": round(sum(values), 6),
                    "mean_seconds": round(sum(values) / len(values), 6),
                    "max_seconds": round(max(values), 6),
                }
                for category, values in sorted(self.timings.items())
            },
        }
        temporary = self.summary_path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        temporary.replace(self.summary_path)
        self.text_path.write_text(self._text_summary(summary))
        self.finished = True
        return summary

    @staticmethod
    def _text_summary(summary: dict[str, Any]) -> str:
        lines = [
            f"Run: {summary['run_id']}",
            f"Status: {summary['status']}",
            f"Elapsed: {summary['duration_seconds']:.3f} s",
            f"Notes completed: {summary['notes_completed']}",
            f"Placements verified: {summary['placements_verified']}",
            f"Screenshots: {summary['captures']}",
            f"Fresh-state attempts: {summary['attempts']}",
            f"Optimistic retries: {summary['optimistic_retries']}",
            f"Artifacts: {summary['artifact_bytes'] / (1024 * 1024):.1f} MiB",
            "",
            "Timing category                         count    total s     mean s      max s",
        ]
        ordered = sorted(
            summary["timings"].items(),
            key=lambda item: item[1]["total_seconds"],
            reverse=True,
        )
        for category, values in ordered:
            lines.append(
                f"{category:<39} {values['count']:>5} "
                f"{values['total_seconds']:>10.3f} "
                f"{values['mean_seconds']:>10.3f} "
                f"{values['max_seconds']:>10.3f}"
            )
        return "\n".join(lines) + "\n"


@contextmanager
def measured(log: RunLog | None, category: str, **fields: Any) -> Iterator[None]:
    if log is None:
        yield
    else:
        with log.measure(category, **fields):
            yield


def logged_sleep(
    log: RunLog | None, category: str, seconds: float, **fields: Any
) -> None:
    if log is None:
        time.sleep(seconds)
    else:
        log.sleep(category, seconds, **fields)
