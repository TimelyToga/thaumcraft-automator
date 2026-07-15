from pathlib import Path

import pytest

from thaumcraft_automator import runtime


def test_capture_refuses_wallpaper_only_permission_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runtime, "screen_recording_allowed", lambda: False)
    requested: list[bool] = []
    monkeypatch.setattr(
        runtime, "request_screen_recording_access", lambda: requested.append(True) or False
    )
    monkeypatch.setenv("TERM_PROGRAM", "Apple_Terminal")

    def unexpected_run(*args, **kwargs):
        raise AssertionError("screencapture must not run without permission")

    monkeypatch.setattr(runtime.subprocess, "run", unexpected_run)
    with pytest.raises(runtime.AutomationAbort, match="Screen Recording.*Terminal"):
        runtime.capture_main(tmp_path / "preview.png")
    assert requested == [True]


def test_capture_uses_main_display_after_delay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(runtime, "screen_recording_allowed", lambda: True)
    delays: list[float] = []
    commands: list[list[str]] = []
    monkeypatch.setattr(runtime.time, "sleep", delays.append)

    def record(command, check):
        commands.append(command)

    monkeypatch.setattr(runtime.subprocess, "run", record)
    output = tmp_path / "preview.png"
    assert runtime.capture_main(output, delay=3.0) == output
    assert delays == [3.0]
    assert commands == [["screencapture", "-x", "-m", str(output)]]
