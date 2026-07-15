from pathlib import Path

import pytest
from PIL import Image

from thaumcraft_automator import runtime
from thaumcraft_automator.types import (
    Analysis,
    Cell,
    DetectedHex,
    GuiLocation,
    PaletteEntry,
    Placement,
    ResearchPlan,
)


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


def test_execute_current_parks_cursor_before_verification(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[tuple[object, ...]] = []

    class FakeMouse:
        def move(self, point: tuple[float, float]) -> None:
            events.append(("move", point))

        def down(self) -> None:
            events.append(("down",))

        def right(self) -> None:
            events.append(("right",))

        def up(self) -> None:
            events.append(("up",))

        def emergency_release(self) -> None:
            events.append(("release",))

    gui = GuiLocation(100, 200, 3, 0.999, 388, 305)
    cells = (Cell(-1, 1), Cell(0, 0))
    analysis = Analysis(
        tmp_path / "before.png",
        gui,
        {
            cell: DetectedHex(cell, "free_hex", 0.99, 500 + index * 40, 600)
            for index, cell in enumerate(cells)
        },
        {
            "ordo": PaletteEntry("ordo", 10, 0.99, 150, 250, "left", 0, 0)
        },
    )
    verified = Analysis(
        tmp_path / "after.png",
        gui,
        {
            cell: DetectedHex(cell, "ordo", 0.99, 500 + index * 40, 600)
            for index, cell in enumerate(cells)
        },
        analysis.palette,
    )
    plan = ResearchPlan(
        [Placement(cell, "ordo") for cell in cells],
        {"ordo": 2},
        1,
    )
    image = Image.new("RGB", (1200, 900))
    runner = object.__new__(runtime.LiveRunner)
    runner.mouse = FakeMouse()
    runner.minecraft = tmp_path
    runner.model_dir = tmp_path
    runner.allow_other_scale = False
    runner.log = None
    runner._stable_gui = lambda expected: events.append(("stable",))
    runner._point = lambda pixel, source: pixel

    def capture() -> tuple[Path, Image.Image]:
        events.append(("capture",))
        return tmp_path / "after.png", image

    runner.capture = capture
    monkeypatch.setattr(runtime, "analyze_image", lambda *args, **kwargs: verified)
    monkeypatch.setattr(runtime, "roots_connected", lambda *args, **kwargs: True)
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)

    runner.execute_current(image, analysis, plan)

    rest = runtime.verification_rest_point(analysis)
    capture_index = events.index(("capture",))
    assert events[capture_index - 1] == ("move", rest)
    assert rest != (analysis.hexes[cells[-1]].x, analysis.hexes[cells[-1]].y)


def test_execute_current_recaptures_without_reclicking_transient_icon(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[str] = []

    class FakeMouse:
        def move(self, point: tuple[float, float]) -> None:
            events.append("move")

        def down(self) -> None:
            events.append("down")

        def right(self) -> None:
            events.append("right")

        def up(self) -> None:
            events.append("up")

        def emergency_release(self) -> None:
            events.append("release")

    cell = Cell(-3, 1)
    gui = GuiLocation(100, 200, 3, 0.999, 388, 305)
    palette = {
        "telum": PaletteEntry("telum", 21, 0.99, 150, 250, "right", 3, 6)
    }
    before = Analysis(
        tmp_path / "before.png",
        gui,
        {cell: DetectedHex(cell, "free_hex", 0.99, 500, 600)},
        palette,
    )
    transient = Analysis(tmp_path / "transient.png", gui, {}, palette)
    settled = Analysis(
        tmp_path / "settled.png",
        gui,
        {cell: DetectedHex(cell, "telum", 0.98, 500, 600)},
        palette,
    )
    plan = ResearchPlan([Placement(cell, "telum")], {"telum": 1}, 1)
    image = Image.new("RGB", (1200, 900))
    runner = object.__new__(runtime.LiveRunner)
    runner.mouse = FakeMouse()
    runner.minecraft = tmp_path
    runner.model_dir = tmp_path
    runner.allow_other_scale = False
    runner.log = None
    runner._stable_gui = lambda expected: None
    runner._point = lambda pixel, source: pixel
    captures = iter(
        [(tmp_path / "transient.png", image), (tmp_path / "settled.png", image)]
    )
    runner.capture = lambda: next(captures)
    analyses = iter([transient, settled])
    monkeypatch.setattr(runtime, "analyze_image", lambda *args, **kwargs: next(analyses))
    monkeypatch.setattr(runtime, "roots_connected", lambda *args, **kwargs: True)
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)

    runner.execute_current(image, before, plan)

    assert events.count("right") == 1
    assert events.count("down") == 1
    assert events.count("up") == 1


def test_note_swap_parks_cursor_before_next_analysis(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    events: list[tuple[str, tuple[float, float]]] = []

    class FakeMouse:
        def click(self, point: tuple[float, float]) -> None:
            events.append(("click", point))

        def move(self, point: tuple[float, float]) -> None:
            events.append(("move", point))

    analysis = Analysis(
        tmp_path / "swap.png",
        GuiLocation(100, 200, 3, 0.999, 388, 305),
        {},
        {},
    )
    runner = object.__new__(runtime.LiveRunner)
    runner.mouse = FakeMouse()
    runner.log = None
    runner._point = lambda pixel, source: pixel
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)

    runner.swap_completed_for_next(Image.new("RGB", (1200, 900)), analysis, 4)

    assert events[-1] == ("move", runtime.verification_rest_point(analysis))
    assert [event for event, _ in events] == ["click", "click", "click", "move"]


def test_placement_runs_preserve_intervening_spatial_bridge() -> None:
    aspects = [
        "praecantatio",
        "potentia",
        "praecantatio",
        "potentia",
        "potentia",
        "machina",
    ]
    placements = [
        Placement(Cell(index, 0), aspect)
        for index, aspect in enumerate(aspects)
    ]

    runs = runtime.placement_runs(placements)

    assert [(aspect, len(group)) for aspect, group in runs] == [
        ("praecantatio", 1),
        ("potentia", 1),
        ("praecantatio", 1),
        ("potentia", 2),
        ("machina", 1),
    ]
    assert [placement for _, group in runs for placement in group] == placements
