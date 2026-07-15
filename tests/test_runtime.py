from pathlib import Path

import pytest

from thaumcraft_automator import runtime


def test_capture_refuses_wallpaper_only_permission_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runtime, "screen_recording_allowed", lambda: False)
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")

    def unexpected_run(*args, **kwargs):
        raise AssertionError("screencapture must not run without permission")

    monkeypatch.setattr(runtime.subprocess, "run", unexpected_run)
    with pytest.raises(runtime.AutomationAbort, match="Screen Recording.*Terminal"):
        runtime.capture_main(tmp_path / "preview.png")


def test_capture_uses_main_display_after_delay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runtime, "screen_recording_allowed", lambda: True)
    delays: list[float] = []
    commands: list[list[str]] = []
    monkeypatch.setattr(runtime.time, "sleep", delays.append)

    def record(command, check, timeout):
        commands.append(command)

    monkeypatch.setattr(runtime.subprocess, "run", record)
    output = tmp_path / "preview.png"
    assert runtime.capture_main(output, delay=3.0) == output
    assert delays == [3.0]
    assert commands == [["screencapture", "-x", "-m", str(output)]]
    assert "Checking macOS Screen Recording permission" in capsys.readouterr().out


def test_internal_capture_keeps_permission_preflight_quiet(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(runtime, "screen_recording_allowed", lambda: True)
    monkeypatch.setattr(runtime.subprocess, "run", lambda *args, **kwargs: None)

    runtime.capture_main(tmp_path / "verification.png", announce_permission=False)

    assert capsys.readouterr().out == ""


def test_capture_timeout_becomes_a_clear_abort(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runtime, "screen_recording_allowed", lambda: True)

    def timeout(command, check, timeout):
        raise runtime.subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(runtime.subprocess, "run", timeout)
    with pytest.raises(runtime.AutomationAbort, match="within 15 seconds"):
        runtime.capture_main(tmp_path / "preview.png")
