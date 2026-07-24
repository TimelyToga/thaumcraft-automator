from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from PIL import Image

from .autolabel import build_action_dataset
from .models import default_model_dir, install_models
from .runtime import (
    AutomationAbort,
    LiveRunner,
    PreparedBatch,
    RecoverableAutomationAbort,
    capture_main,
    classify_input_notes,
)
from .solver import SolverError, solve
from .telemetry import RunLog, logged_sleep
from .vision import VisionError, analyze_image, discover_minecraft, draw_overlay


OPTIMISTIC_RETRIES = 3
OPTIMISTIC_RETRY_DELAY = 1.0
DEFAULT_MOUSE_DELAY = 0.14

_RETRYABLE_VISION_ERRORS = (
    "research table not found confidently",
    "matched parchment does not contain a complete GTNH research GUI",
    "field detector found only",
    "palette detector trusted only",
)
_RETRYABLE_SOLVER_ERRORS = (
    "a research note needs at least two detected roots",
    "no valid spatial/aspect bridge connects the detected roots",
    "candidate path exceeds conservatively detected aspect counts",
)


def _path(value: str) -> Path:
    return Path(value).expanduser()


def _context(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--instance", type=_path,
        help="Prism instance or .minecraft directory (auto-detected by default)",
    )
    parser.add_argument(
        "--model-dir", type=_path, default=default_model_dir(),
        help="verified ONNX model cache",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thaum-auto",
        description="Fail-closed GTNH Thaumcraft Research Tweaks automator",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    setup = commands.add_parser("setup", help="download and verify pinned ONNX models")
    _context(setup)

    analyze = commands.add_parser("analyze", help="read a screenshot without solving")
    _context(analyze)
    analyze.add_argument("screenshot", type=_path)
    analyze.add_argument("--overlay", type=_path)

    plan = commands.add_parser("plan", help="analyze and solve one screenshot")
    _context(plan)
    plan.add_argument("screenshot", type=_path)
    plan.add_argument("--overlay", type=_path)

    replay = commands.add_parser("replay", help="solve every PNG in a fixture directory")
    _context(replay)
    replay.add_argument("screenshots", type=_path)
    replay.add_argument("--artifacts", type=_path, default=Path("artifacts/replay"))

    dataset = commands.add_parser(
        "build-dataset",
        help="crop privacy-safe action-labeled training pairs from live run logs",
    )
    dataset.add_argument("--instance", type=_path)
    dataset.add_argument("--runs", type=_path, default=Path("artifacts/runs"))
    dataset.add_argument(
        "--output",
        type=_path,
        default=Path("artifacts/datasets/live-actions"),
    )
    dataset.add_argument("--context-size", type=int, default=48)
    dataset.add_argument("--output-pixels", type=int, default=192)

    run = commands.add_parser(
        "run", help="capture the main display; preview unless --execute is supplied"
    )
    _context(run)
    run.add_argument("--execute", action="store_true", help="allow guarded mouse input")
    run.add_argument(
        "--current-only", action="store_true",
        help="solve only the note already in the table (batch is the default)",
    )
    run.add_argument(
        "--verify-at-end",
        "--final-verification-only",
        dest="final_verification_only",
        action="store_true",
        help=(
            "skip intermediate aspect classification and require only the "
            "completed-note state after the full plan"
        ),
    )
    run.add_argument("--max-notes", type=int, default=19)
    run.add_argument(
        "--delay",
        type=float,
        default=None,
        help=(
            "seconds between mouse events (default: 0.14, or 0 with "
            "--verify-at-end)"
        ),
    )
    run.add_argument(
        "--capture-delay", type=float, default=3.0,
        help="seconds to focus Minecraft before the initial screenshot",
    )
    run.add_argument("--allow-other-scale", action="store_true")
    run.add_argument(
        "--non-optimistic",
        dest="optimistic",
        action="store_false",
        help=(
            "fail immediately instead of recapturing and replanning after a "
            "transient perception/verification failure"
        ),
    )
    run.set_defaults(optimistic=True)
    run.add_argument("--artifacts", type=_path, default=Path("artifacts/live"))
    run.add_argument(
        "--run-log-root",
        type=_path,
        default=Path("artifacts/runs"),
        help="directory for durable JSONL timing logs and verification captures",
    )
    return parser


def _analyze(args: argparse.Namespace):
    minecraft = discover_minecraft(args.instance)
    return analyze_image(args.screenshot, minecraft, args.model_dir)


def _mouse_delay(args: argparse.Namespace) -> float:
    delay = (
        args.delay
        if args.delay is not None
        else (0.0 if args.final_verification_only else DEFAULT_MOUSE_DELAY)
    )
    if delay < 0:
        raise ValueError("--delay must be non-negative")
    return delay


def command_setup(args: argparse.Namespace) -> int:
    minecraft = discover_minecraft(args.instance)
    print(f"GTNH instance: {minecraft}")
    for path in install_models(args.model_dir):
        print(f"verified: {path}")
    return 0


def command_analyze(args: argparse.Namespace) -> int:
    analysis = _analyze(args)
    if args.overlay:
        draw_overlay(args.screenshot, analysis, args.overlay)
    print(json.dumps(analysis.to_dict(), indent=2))
    return 0


def command_plan(args: argparse.Namespace) -> int:
    analysis = _analyze(args)
    plan = solve(analysis)
    if args.overlay:
        draw_overlay(args.screenshot, analysis, args.overlay, plan)
    print(json.dumps({"analysis": analysis.to_dict(), "plan": plan.to_dict()}, indent=2))
    return 0


def command_replay(args: argparse.Namespace) -> int:
    minecraft = discover_minecraft(args.instance)
    args.artifacts.mkdir(parents=True, exist_ok=True)
    results = []
    failures = 0
    screenshots = sorted(args.screenshots.glob("*.png"))
    if not screenshots:
        raise VisionError(f"no PNG fixtures found under {args.screenshots}")
    for screenshot in screenshots:
        try:
            analysis = analyze_image(screenshot, minecraft, args.model_dir)
            plan = solve(analysis)
            draw_overlay(
                screenshot, analysis, args.artifacts / f"{screenshot.stem}-overlay.png", plan
            )
            result = {
                "screenshot": screenshot.name,
                "ok": True,
                "scale": analysis.gui.scale,
                "gui_confidence": analysis.gui.confidence,
                "roots": sorted(analysis.roots.values()),
                "trusted_palette": len(analysis.palette),
                "placements": len(plan.placements),
                "used": plan.used,
                "warnings": analysis.warnings,
            }
            print(
                f"PASS {screenshot.name}: scale={analysis.gui.scale}, "
                f"roots={len(analysis.roots)}, placements={len(plan.placements)}"
            )
        except Exception as error:
            failures += 1
            result = {"screenshot": screenshot.name, "ok": False, "error": str(error)}
            print(f"FAIL {screenshot.name}: {error}", file=sys.stderr)
        results.append(result)
    report = args.artifacts / "report.json"
    report.write_text(json.dumps(results, indent=2) + "\n")
    print(f"report: {report}")
    return 1 if failures else 0


def command_build_dataset(args: argparse.Namespace) -> int:
    summary = build_action_dataset(
        args.runs,
        args.output,
        minecraft=args.instance,
        context_logical_size=args.context_size,
        output_pixels=args.output_pixels,
    )
    print(json.dumps(summary, indent=2))
    return 0


def _command_run(args: argparse.Namespace, log: RunLog, attempt: int = 1) -> int:
    print("Finding the GTNH instance...", flush=True)
    with log.measure("instance.discovery"):
        minecraft = discover_minecraft(args.instance)
    args.artifacts.mkdir(parents=True, exist_ok=True)
    # Avoid leaving a stale overlay or wallpaper capture that appears to belong
    # to a failed run.
    for generated in ("preview.png", "preview-overlay.png", "preview.json"):
        (args.artifacts / generated).unlink(missing_ok=True)
    capture = capture_main(
        args.artifacts / "preview.png",
        args.capture_delay,
        log=log,
    )
    # Preserve the raw input before either model inference or solving. A failed
    # analysis/solve is exactly when this screenshot is most valuable, and the
    # shared live preview will be overwritten by the next attempt.
    initial = log.directory / "initial" / f"attempt-{attempt:03d}"
    initial.mkdir(parents=True, exist_ok=True)
    shutil.copy2(capture, initial / "preview.png")
    log.event(
        "initial_capture.saved",
        attempt=attempt,
        path=initial / "preview.png",
    )
    print("Analyzing the captured research table...", flush=True)
    with log.measure("vision.full_analysis", purpose="preview"):
        analysis = analyze_image(capture, minecraft, args.model_dir)
    (initial / "analysis.json").write_text(
        json.dumps(analysis.to_dict(), indent=2) + "\n"
    )
    print("Generating a research solution...", flush=True)
    with log.measure("solver", note="preview"):
        plan = solve(analysis)
    with log.measure("overlay.render"):
        draw_overlay(capture, analysis, args.artifacts / "preview-overlay.png", plan)
    with log.measure("inventory.classify", purpose="preview"):
        with Image.open(capture) as opened:
            pending, completed = classify_input_notes(opened.convert("RGB"), analysis)
    preview = {
        "analysis": analysis.to_dict(),
        "plan": plan.to_dict(),
        "pending_note_slots": pending,
        "completed_note_slots": completed,
        "batch_note_count": 1 + len(pending),
    }
    with log.measure("artifacts.write_preview"):
        (args.artifacts / "preview.json").write_text(
            json.dumps(preview, indent=2) + "\n"
        )
        for filename in ("preview-overlay.png", "preview.json"):
            shutil.copy2(args.artifacts / filename, initial / filename)
    log.event(
        "preview.ready",
        scale=analysis.gui.scale,
        roots=len(analysis.roots),
        placements=len(plan.placements),
        pending_slots=pending,
        completed_slots=completed,
        used=plan.used,
        palette_before={
            aspect: analysis.palette[aspect].count for aspect in sorted(plan.used)
        },
        estimated_remaining={
            aspect: analysis.palette[aspect].count - count
            for aspect, count in sorted(plan.used.items())
        },
    )
    print(
        f"preview: scale={analysis.gui.scale}, roots={len(analysis.roots)}, "
        f"placements={len(plan.placements)}, pending={len(pending)}, "
        f"completed={len(completed)}"
    )
    print(f"inspect {args.artifacts / 'preview-overlay.png'}")
    if not args.execute:
        print("dry run only; no mouse input was sent")
        return 0

    runner = LiveRunner(
        minecraft, args.model_dir, Path(".cache/live"), _mouse_delay(args),
        args.allow_other_scale,
        log=log,
        capture_dir=log.directory / "captures" / f"attempt-{attempt:03d}",
        final_verification_only=args.final_verification_only,
    )
    if args.final_verification_only:
        print(
            "End-only verification enabled: executing the complete plan before "
            "checking that the note is solved.",
            flush=True,
        )
    if args.current_only:
        if args.final_verification_only:
            print(
                "About to solve the current note. Move the mouse to any screen "
                "corner to stop between actions. Starting now...",
                flush=True,
            )
        else:
            print(
                "About to solve the current note. Move the mouse to any screen "
                "corner to stop between actions. Starting in 3 seconds...",
                flush=True,
            )
            logged_sleep(log, "delay.execution_start", 3.0)
        note_started = time.perf_counter()
        log.event(
            "note.started",
            note=1,
            total_notes=1,
            roots=len(analysis.roots),
            placements=len(plan.placements),
            used=plan.used,
        )
        with Image.open(capture) as opened:
            runner.execute_current(opened.convert("RGB"), analysis, plan)
        log.event(
            "note.completed",
            note=1,
            placements=len(plan.placements),
            used=plan.used,
            duration_seconds=round(time.perf_counter() - note_started, 6),
        )
        print("current note completed and left in the table")
    else:
        completed_before = sum(
            event["event"] == "note.completed" for event in log.events
        )
        remaining_limit = max(1, args.max_notes - completed_before)
        if args.final_verification_only:
            with Image.open(capture) as opened:
                prepared = PreparedBatch(
                    image=opened.convert("RGB"),
                    analysis=analysis,
                    plan=plan,
                    pending_slots=tuple(pending),
                    completed_slots=tuple(completed),
                )
            runner.execute_batch(
                remaining_limit,
                prepared=prepared,
                execution_delay=0.0,
            )
        else:
            runner.execute_batch(remaining_limit)
        completed_total = sum(
            event["event"] == "note.completed" for event in log.events
        )
        print(
            f"completed {completed_total} notes; completed notes remain in inventory"
        )
    return 0


def _is_optimistic_retryable(error: Exception) -> bool:
    if isinstance(error, RecoverableAutomationAbort):
        return True
    message = str(error)
    if isinstance(error, VisionError):
        return any(fragment in message for fragment in _RETRYABLE_VISION_ERRORS)
    if isinstance(error, SolverError):
        return any(fragment in message for fragment in _RETRYABLE_SOLVER_ERRORS)
    return False


def command_run(args: argparse.Namespace) -> int:
    log = RunLog(
        args.run_log_root,
        {
            "execute": args.execute,
            "current_only": args.current_only,
            "final_verification_only": args.final_verification_only,
            "max_notes": args.max_notes,
            "mouse_delay_seconds": _mouse_delay(args),
            "initial_capture_delay_seconds": args.capture_delay,
            "allow_other_scale": args.allow_other_scale,
            "optimistic": args.optimistic,
            "optimistic_retries": OPTIMISTIC_RETRIES if args.optimistic else 0,
            "artifacts": args.artifacts,
            "model_dir": args.model_dir,
            "instance": args.instance,
        },
    )
    print(f"run log: {log.directory}", flush=True)
    try:
        maximum_attempts = 1 + (OPTIMISTIC_RETRIES if args.optimistic else 0)
        for attempt in range(1, maximum_attempts + 1):
            log.event(
                "run.attempt.started",
                attempt=attempt,
                maximum_attempts=maximum_attempts,
            )
            try:
                result = _command_run(args, log, attempt)
            except Exception as error:
                retryable = _is_optimistic_retryable(error)
                log.event(
                    "run.attempt.failed",
                    attempt=attempt,
                    error=str(error),
                    error_type=type(error).__name__,
                    retryable=retryable,
                )
                if not retryable or attempt >= maximum_attempts:
                    if retryable and args.optimistic:
                        print(
                            f"optimistic recovery exhausted after {attempt} attempts",
                            file=sys.stderr,
                            flush=True,
                        )
                    raise
                next_attempt = attempt + 1
                print(
                    "recoverable perception/verification failure: "
                    f"{error}\n"
                    "Recapturing the current table and replanning from its actual "
                    f"state (optimistic attempt {next_attempt}/{maximum_attempts})...",
                    flush=True,
                )
                log.event(
                    "optimistic.retry_scheduled",
                    failed_attempt=attempt,
                    next_attempt=next_attempt,
                    reason=str(error),
                )
                logged_sleep(
                    log,
                    "delay.optimistic_retry",
                    OPTIMISTIC_RETRY_DELAY,
                    failed_attempt=attempt,
                )
                continue
            log.event("run.attempt.completed", attempt=attempt)
            break
    except Exception as error:
        log.finish(
            "failed",
            error=str(error),
            error_type=type(error).__name__,
        )
        print(f"timings: {log.text_path}", file=sys.stderr, flush=True)
        raise
    log.finish("completed", execute=args.execute)
    print(f"timings: {log.text_path}", flush=True)
    return result


COMMANDS = {
    "setup": command_setup,
    "analyze": command_analyze,
    "plan": command_plan,
    "replay": command_replay,
    "build-dataset": command_build_dataset,
    "run": command_run,
}


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except (VisionError, SolverError, AutomationAbort, FileNotFoundError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
