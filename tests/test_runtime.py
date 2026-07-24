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


def test_mouse_pause_skips_only_zero_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[tuple[str, float]] = []
    mouse = object.__new__(runtime.MouseController)
    mouse.delay = 0.0
    mouse.log = None
    monkeypatch.setattr(
        runtime,
        "logged_sleep",
        lambda log, category, seconds, **fields: sleeps.append(
            (fields["action"], seconds)
        ),
    )

    mouse._pause("move")

    assert sleeps == []

    mouse.delay = 0.14
    mouse._pause("right")

    assert sleeps == [("right", 0.14)]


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


def test_execute_current_can_defer_all_field_inference_until_note_end(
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

    first = Cell(0, 0)
    second = Cell(1, 0)
    gui = GuiLocation(100, 200, 3, 0.999, 388, 305)
    palette = {
        "aer": PaletteEntry("aer", 10, 0.99, 150, 250, "left", 0, 0),
        "ordo": PaletteEntry("ordo", 10, 0.99, 200, 250, "left", 1, 0),
    }
    before = Analysis(
        tmp_path / "before.png",
        gui,
        {
            first: DetectedHex(first, "free_hex", 0.99, 500, 600),
            second: DetectedHex(second, "free_hex", 0.99, 550, 600),
        },
        palette,
    )
    plan = ResearchPlan(
        [Placement(first, "aer"), Placement(second, "ordo")],
        {"aer": 1, "ordo": 1},
        2,
    )
    image = Image.new("RGB", (1200, 900))
    runner = object.__new__(runtime.LiveRunner)
    runner.mouse = FakeMouse()
    runner.minecraft = tmp_path
    runner.model_dir = tmp_path
    runner.allow_other_scale = False
    runner.final_verification_only = True
    runner.log = None
    runner._stable_gui = lambda expected: events.append("stable")
    runner._point = lambda pixel, source: pixel
    runner.capture = lambda: (tmp_path / "after.png", image)
    final_checks: list[Image.Image] = []
    sleeps: list[tuple[str, float]] = []
    monkeypatch.setattr(runtime, "locate_gui", lambda *args, **kwargs: gui)
    monkeypatch.setattr(
        runtime,
        "table_note_state",
        lambda checked, analysis: (
            final_checks.append(checked) or "completed",
            0.20,
            0.65,
        ),
    )
    monkeypatch.setattr(
        runtime,
        "logged_sleep",
        lambda log, category, seconds, **fields: sleeps.append(
            (category, seconds)
        ),
    )

    runner.execute_current(image, before, plan)

    assert events.count("stable") == 1
    assert events.count("right") == 2
    assert events.count("move") == 4
    assert sleeps == []
    assert final_checks == [image]
    assert events[-1] == "release"


def test_final_note_verification_retries_then_remains_fail_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gui = GuiLocation(100, 200, 3, 0.999, 388, 305)
    before = Analysis(tmp_path / "before.png", gui, {}, {})
    runner = object.__new__(runtime.LiveRunner)
    runner.minecraft = tmp_path
    runner.model_dir = tmp_path
    runner.log = None
    captures: list[int] = []
    runner.capture = lambda: (
        captures.append(len(captures) + 1) or tmp_path / "after.png",
        Image.new("RGB", (1200, 900)),
    )
    monkeypatch.setattr(runtime, "locate_gui", lambda *args, **kwargs: gui)
    monkeypatch.setattr(
        runtime,
        "table_note_state",
        lambda *args: ("pending", 0.45, 0.15),
    )
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)

    with pytest.raises(
        runtime.RecoverableAutomationAbort,
        match="final note scroll verification failed after 3 captures",
    ):
        runner._verify_completed_note(before)

    assert captures == [1, 2, 3]


def test_placement_evidence_accepts_expected_secondary_candidate() -> None:
    item = DetectedHex(
        Cell(0, 2),
        "saxum",
        0.851,
        500,
        600,
        (("saxum", 0.851), ("metallum", 0.704)),
    )

    confidence, basis = runtime._placement_evidence(item, "metallum")

    assert confidence == pytest.approx(0.704)
    assert basis == "compatible_candidate"


def test_research_completion_requires_hidden_grid_preserved_roots_and_connection(
    tmp_path: Path,
) -> None:
    gui = GuiLocation(100, 200, 3, 0.999, 388, 305)
    aer = Cell(-1, 0)
    bridge = Cell(0, 0)
    ignis = Cell(1, 0)
    before = Analysis(
        tmp_path / "before.png",
        gui,
        {
            aer: DetectedHex(aer, "aer", 0.99, 450, 600),
            bridge: DetectedHex(bridge, "free_hex", 0.99, 500, 600),
            ignis: DetectedHex(ignis, "ignis", 0.99, 550, 600),
        },
        {},
    )
    completed = Analysis(
        tmp_path / "completed.png",
        gui,
        {
            aer: DetectedHex(aer, "aer", 0.97, 450, 600),
            bridge: DetectedHex(bridge, "lux", 0.96, 500, 600),
            ignis: DetectedHex(ignis, "ignis", 0.97, 550, 600),
        },
        {},
    )

    assert runtime._research_completion_visible(before, completed)

    completed.hexes[bridge] = DetectedHex(
        bridge, "free_hex", 0.99, 500, 600
    )
    assert not runtime._research_completion_visible(before, completed)

    completed.hexes.pop(bridge)
    assert not runtime._research_completion_visible(before, completed)


def test_execute_current_stops_when_completed_grid_hides_final_placement(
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

    gui = GuiLocation(100, 200, 3, 0.999, 388, 305)
    aer = Cell(-1, 0)
    bridge = Cell(0, 0)
    ignis = Cell(1, 0)
    unnecessary = Cell(0, 1)
    palette = {
        "lux": PaletteEntry("lux", 10, 0.99, 150, 250, "left", 0, 0),
        "aer": PaletteEntry("aer", 10, 0.99, 200, 250, "left", 1, 0),
    }
    before = Analysis(
        tmp_path / "before.png",
        gui,
        {
            aer: DetectedHex(aer, "aer", 0.99, 450, 600),
            bridge: DetectedHex(bridge, "free_hex", 0.99, 500, 600),
            ignis: DetectedHex(ignis, "ignis", 0.99, 550, 600),
            unnecessary: DetectedHex(
                unnecessary, "free_hex", 0.99, 500, 650
            ),
        },
        palette,
    )
    completed = Analysis(
        tmp_path / "completed.png",
        gui,
        {
            aer: DetectedHex(aer, "aer", 0.97, 450, 600),
            bridge: DetectedHex(bridge, "lux", 0.96, 500, 600),
            ignis: DetectedHex(ignis, "ignis", 0.97, 550, 600),
        },
        palette,
    )
    plan = ResearchPlan(
        [Placement(bridge, "lux"), Placement(unnecessary, "aer")],
        {"lux": 1, "aer": 1},
        2,
    )
    image = Image.new("RGB", (1200, 900))
    runner = object.__new__(runtime.LiveRunner)
    runner.mouse = FakeMouse()
    runner.minecraft = tmp_path
    runner.model_dir = tmp_path
    runner.allow_other_scale = False
    runner.log = None
    runner._stable_gui = lambda expected: None
    runner._point = lambda pixel, source: pixel
    runner.capture = lambda: (tmp_path / "completed.png", image)
    monkeypatch.setattr(runtime, "analyze_image", lambda *args, **kwargs: completed)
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


def test_prepared_batch_reuses_preview_without_countdown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    image = Image.new("RGB", (1200, 900))
    analysis = Analysis(
        tmp_path / "preview.png",
        GuiLocation(100, 200, 3, 0.999, 388, 305),
        {},
        {},
    )
    plan = ResearchPlan([], {}, 0)
    prepared = runtime.PreparedBatch(
        image=image,
        analysis=analysis,
        plan=plan,
        pending_slots=(),
        completed_slots=(),
    )
    events: list[tuple[object, ...]] = []
    runner = object.__new__(runtime.LiveRunner)
    runner.log = None
    runner._check_scale = lambda value: events.append(("scale", value))
    runner.capture = lambda: pytest.fail("prepared batch must not recapture")
    runner.execute_current = (
        lambda current_image, current_analysis, current_plan:
        events.append(
            ("execute", current_image, current_analysis, current_plan)
        )
    )
    runner.move_final_to_output = (
        lambda current_image, current_analysis, output_slot:
        events.append(
            ("store", current_image, current_analysis, output_slot)
        )
    )
    monkeypatch.setattr(
        runtime,
        "analyze_image",
        lambda *args, **kwargs: pytest.fail(
            "prepared batch must not repeat analysis"
        ),
    )
    monkeypatch.setattr(
        runtime,
        "classify_input_notes",
        lambda *args, **kwargs: pytest.fail(
            "prepared batch must not repeat inventory classification"
        ),
    )
    monkeypatch.setattr(
        runtime,
        "solve",
        lambda *args, **kwargs: pytest.fail(
            "prepared first note must not be solved again"
        ),
    )
    monkeypatch.setattr(runtime, "find_output_slot", lambda *args: 25)
    monkeypatch.setattr(
        runtime,
        "logged_sleep",
        lambda *args, **kwargs: pytest.fail(
            "zero execution delay must not sleep"
        ),
    )

    assert runner.execute_batch(
        prepared=prepared,
        execution_delay=0.0,
    ) == 1

    assert events == [
        ("scale", analysis),
        ("execute", image, analysis, plan),
        ("store", image, analysis, 25),
    ]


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
