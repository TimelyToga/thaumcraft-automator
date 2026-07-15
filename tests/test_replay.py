from __future__ import annotations

import os
from pathlib import Path

import pytest
from PIL import Image

from thaumcraft_automator.runtime import classify_input_notes
from thaumcraft_automator.solver import solve
from thaumcraft_automator.types import Analysis
from thaumcraft_automator.vision import analyze_image, discover_minecraft, locate_gui


ROOT = Path(__file__).parents[1]
SCREENSHOTS = ROOT / "screenshots"
MODEL_DIR = Path(os.environ.get("THAUM_AUTO_TEST_MODELS", "__models_not_configured__"))


def fixture_files() -> list[Path]:
    return sorted(SCREENSHOTS.glob("*.png"))


@pytest.mark.parametrize("screenshot", fixture_files(), ids=lambda path: path.name)
def test_localizes_every_window_size_and_gui_scale(screenshot: Path) -> None:
    minecraft = discover_minecraft()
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
    analysis = analyze_image(screenshot, discover_minecraft(), MODEL_DIR)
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
        set(analyze_image(path, discover_minecraft(), MODEL_DIR).roots.values())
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

    analysis = analyze_image(screenshot, discover_minecraft(), MODEL_DIR)
    placed = analysis.hexes[Cell(-1, 1)]
    assert placed.kind == "telum"
    assert placed.confidence >= 0.70


def test_interrupted_batch_ignores_completed_notes_and_recovers_hidden_palette() -> None:
    if not MODEL_DIR.is_dir():
        pytest.skip("set THAUM_AUTO_TEST_MODELS to the verified model directory")
    regressions = SCREENSHOTS / "regressions"
    blocked_path = regressions / "live-batch-swap-tooltip.png"
    clear_path = regressions / "live-batch-note-2-complete.png"
    blocked = analyze_image(blocked_path, discover_minecraft(), MODEL_DIR)
    clear = analyze_image(clear_path, discover_minecraft(), MODEL_DIR)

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
        discover_minecraft(),
        MODEL_DIR,
    )
    after = analyze_image(
        regressions / "live-batch-order-after-praecantatio.png",
        discover_minecraft(),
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
        discover_minecraft(),
        MODEL_DIR,
    )
    transient = analyze_image(
        regressions / "live-batch-transient-telum.png",
        discover_minecraft(),
        MODEL_DIR,
    )

    from thaumcraft_automator.types import Cell

    assert before.palette["telum"].count == 22
    assert transient.palette["telum"].count == 21
    assert transient.hexes.get(Cell(-3, 1)) is None
    assert before.hexes[Cell(4, -3)].kind == "vacuos"
    assert transient.hexes.get(Cell(4, -3)) is None
