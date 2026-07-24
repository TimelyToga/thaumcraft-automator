from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from thaumcraft_automator.runtime import classify_input_notes
from thaumcraft_automator.solver import solve
from thaumcraft_automator.types import Analysis
from thaumcraft_automator.vision import (
    VisionError,
    analyze_field_image,
    analyze_image,
    discover_minecraft,
    locate_gui,
)


ROOT = Path(__file__).parents[1]
SCREENSHOTS = ROOT / "screenshots"
MODEL_DIR = Path(os.environ.get("THAUM_AUTO_TEST_MODELS", "__models_not_configured__"))


def minecraft_dir() -> Path:
    configured = os.environ.get("THAUM_AUTO_TEST_MINECRAFT")
    try:
        return discover_minecraft(Path(configured) if configured else None)
    except VisionError:
        pytest.skip(
            "set THAUM_AUTO_TEST_MINECRAFT to a compatible .minecraft directory"
        )


def fixture_files() -> list[Path]:
    return sorted(SCREENSHOTS.glob("*.png"))


@pytest.mark.parametrize("screenshot", fixture_files(), ids=lambda path: path.name)
def test_localizes_every_window_size_and_gui_scale(screenshot: Path) -> None:
    minecraft = minecraft_dir()
    with Image.open(screenshot) as image:
        gui = locate_gui(image, minecraft)
    expected = 2 if "guiscale2" in screenshot.name else (
        4 if "guiscale4" in screenshot.name else 3
    )
    assert gui.scale == expected
    assert gui.confidence >= 0.997


@pytest.mark.parametrize("screenshot", fixture_files(), ids=lambda path: path.name)
def test_models_and_solver_replay_every_fixture(screenshot: Path) -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    analysis = analyze_image(screenshot, minecraft_dir(), MODEL_DIR)
    plan = solve(analysis)
    assert len(analysis.roots) >= 3
    assert len(analysis.palette) >= 55
    assert plan.connected_roots == len(analysis.roots)
    assert 1 <= len(plan.placements) <= 20


def test_research5_roots_are_stable_across_resizing_and_gui_scales() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    fixtures = [path for path in fixture_files() if path.stem.startswith("research5")]
    root_sets = [
        set(analyze_image(path, minecraft_dir(), MODEL_DIR).roots.values())
        for path in fixtures
    ]
    assert root_sets
    assert all(roots == {"arbor", "instrumentum", "praecantatio"} for roots in root_sets)


def test_live_placed_telum_is_available_to_post_click_verification() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    screenshot = SCREENSHOTS / "live-telum-placed.png"
    if not screenshot.is_file():
        pytest.skip("live telum regression fixture is not present")
    from thaumcraft_automator.types import Cell

    analysis = analyze_image(screenshot, minecraft_dir(), MODEL_DIR)
    placed = analysis.hexes[Cell(-1, 1)]
    assert placed.kind == "telum"
    assert placed.confidence >= 0.70


def test_interrupted_batch_ignores_completed_notes_and_recovers_hidden_palette() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    regressions = SCREENSHOTS / "regressions"
    blocked_path = regressions / "live-batch-swap-tooltip.png"
    clear_path = regressions / "live-batch-note-2-complete.png"
    blocked = analyze_image(blocked_path, minecraft_dir(), MODEL_DIR)
    clear = analyze_image(clear_path, minecraft_dir(), MODEL_DIR)

    with Image.open(blocked_path) as image:
        pending, completed = classify_input_notes(image.convert("RGB"), blocked)

    assert pending == [2, 3, 4, 5]
    assert completed == [0, 1]
    assert len(blocked.palette) < len(clear.palette)

    recovered = Analysis(
        blocked.image,
        blocked.gui,
        blocked.hexes,
        clear.palette,
        blocked.warnings,
    )
    assert len(solve(recovered).placements) == 9


def test_live_global_group_consumed_disconnected_duplicate() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    regressions = SCREENSHOTS / "regressions"
    before = analyze_image(
        regressions / "live-batch-order-before-praecantatio.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    after = analyze_image(
        regressions / "live-batch-order-after-praecantatio.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    assert before.palette["praecantatio"].count == 124
    assert after.palette["praecantatio"].count == 122

    from thaumcraft_automator.types import Cell

    assert after.hexes[Cell(1, 1)].kind == "praecantatio"
    assert after.hexes.get(Cell(2, -1)) is None


def test_transient_telum_frame_is_not_accepted_as_verified() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    regressions = SCREENSHOTS / "regressions"
    before = analyze_image(
        regressions / "live-batch-before-transient-telum.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    transient = analyze_image(
        regressions / "live-batch-transient-telum.png",
        minecraft_dir(),
        MODEL_DIR,
    )

    from thaumcraft_automator.types import Cell

    assert before.palette["telum"].count == 22
    assert transient.palette["telum"].count == 21
    assert transient.hexes.get(Cell(-3, 1)) is None
    assert before.hexes[Cell(4, -3)].kind == "vacuos"
    assert transient.hexes.get(Cell(4, -3)) is None


def test_live_low_confidence_and_secondary_placement_regressions() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    from thaumcraft_automator.types import Cell

    regressions = SCREENSHOTS / "regressions"
    potentia = analyze_image(
        regressions / "live-batch-potentia-low-confidence.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    metallum = analyze_image(
        regressions / "live-batch-metallum-secondary-class.png",
        minecraft_dir(),
        MODEL_DIR,
    )

    potentia_item = potentia.hexes[Cell(1, 1)]
    assert potentia_item.kind == "potentia"
    assert potentia_item.confidence_for("potentia") >= 0.64

    metallum_item = metallum.hexes[Cell(0, 2)]
    assert metallum_item.kind == "metallum"
    assert metallum_item.confidence_for("metallum") >= 0.64
    assert any(name == "saxum" for name, _ in metallum_item.candidates)


def test_live_completed_grid_and_hovered_hex_regressions() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    from thaumcraft_automator import runtime
    from thaumcraft_automator.types import Cell

    regressions = SCREENSHOTS / "regressions"
    completed = analyze_image(
        regressions / "live-batch-completed-aer-grid-hidden.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    field_only_completed = analyze_field_image(
        regressions / "live-batch-completed-aer-grid-hidden.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    before_completed = analyze_image(
        regressions / "live-batch-before-completed-aer.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    hovered = analyze_image(
        regressions / "live-batch-hovered-free-hex.png",
        minecraft_dir(),
        MODEL_DIR,
    )

    assert not completed.free_cells
    assert runtime._research_completion_visible(before_completed, completed)
    assert not field_only_completed.palette
    with Image.open(
        regressions / "live-batch-completed-aer-grid-hidden.png"
    ) as image:
        state, _, _ = runtime.table_note_state(
            image.convert("RGB"), before_completed
        )
    assert state == "completed"
    assert hovered.hexes[Cell(0, 2)].kind == "free_hex"
    assert hovered.hexes[Cell(0, 2)].confidence >= 0.30
    assert len(solve(hovered).placements) == 6


def test_final_only_completion_tolerates_original_root_class_confusion() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    from thaumcraft_automator import runtime
    from thaumcraft_automator.types import Cell

    regressions = SCREENSHOTS / "regressions"
    before = analyze_image(
        regressions / "final-only-root-confusion-before.png",
        minecraft_dir(),
        MODEL_DIR,
    )
    completed = analyze_field_image(
        regressions / "final-only-root-confusion-completed.png",
        minecraft_dir(),
        MODEL_DIR,
    )

    assert before.roots[Cell(-2, 0)] == "cognitio"
    assert completed.roots[Cell(-2, 0)] == "strontio"
    assert before.roots[Cell(-3, 2)] == "vacuos"
    assert completed.roots[Cell(-3, 2)] == "coralos"
    assert not completed.free_cells
    assert not runtime._research_completion_visible(before, completed)
    with Image.open(
        regressions / "final-only-root-confusion-before.png"
    ) as image:
        pending_state, _, _ = runtime.table_note_state(
            image.convert("RGB"), before
        )
    with Image.open(
        regressions / "final-only-root-confusion-completed.png"
    ) as image:
        completed_state, _, _ = runtime.table_note_state(
            image.convert("RGB"), before
        )
    assert pending_state == "pending"
    assert completed_state == "completed"


def test_completed_scroll_is_authoritative_when_field_has_spatial_gap() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    from thaumcraft_automator import runtime

    regressions = SCREENSHOTS / "regressions"
    before_path = regressions / "final-only-scroll-before.png"
    completed_path = (
        regressions / "final-only-scroll-completed-spatial-gap.png"
    )
    before = analyze_image(before_path, minecraft_dir(), MODEL_DIR)
    completed = analyze_field_image(
        completed_path, minecraft_dir(), MODEL_DIR
    )

    original_roots = set(before.roots)
    occupied = set(completed.roots)
    start = next(iter(original_roots))
    visited = {start}
    frontier = [start]
    while frontier:
        cell = frontier.pop()
        for neighbor in cell.neighbors():
            if neighbor in occupied and neighbor not in visited:
                visited.add(neighbor)
                frontier.append(neighbor)
    assert not original_roots <= visited
    assert not completed.free_cells

    with Image.open(before_path) as image:
        pending_state, _, _ = runtime.table_note_state(
            image.convert("RGB"), before
        )
    with Image.open(completed_path) as image:
        completed_state, _, _ = runtime.table_note_state(
            image.convert("RGB"), before
        )
    assert pending_state == "pending"
    assert completed_state == "completed"
