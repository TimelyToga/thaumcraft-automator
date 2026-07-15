from pathlib import Path

import pytest

from thaumcraft_automator import solver
from thaumcraft_automator.solver import SolverError, roots_connected, solve
from thaumcraft_automator.types import (
    Analysis, Cell, DetectedHex, GuiLocation, PaletteEntry, Placement,
)


def synthetic_analysis(include_iter: bool = True) -> Analysis:
    roots = {Cell(0, 0): "aer", Cell(3, 0): "terra"}
    free = {Cell(1, 0), Cell(2, 0)}
    hexes = {
        cell: DetectedHex(cell, aspect, 0.99, 0, 0)
        for cell, aspect in roots.items()
    }
    hexes.update(
        {cell: DetectedHex(cell, "free_hex", 0.99, 0, 0) for cell in free}
    )
    names = ["motus"] + (["iter"] if include_iter else [])
    palette = {
        name: PaletteEntry(name, 10, 0.99, 0, 0, "left", 0, index)
        for index, name in enumerate(names)
    }
    return Analysis(
        Path("synthetic.png"), GuiLocation(0, 0, 3, 1.0, 0, 0), hexes, palette
    )


def test_solver_connects_spatial_and_aspect_graphs() -> None:
    analysis = synthetic_analysis()
    plan = solve(analysis)
    assert {item.cell: item.aspect for item in plan.placements} == {
        Cell(1, 0): "motus",
        Cell(2, 0): "iter",
    }
    assignment = analysis.roots | {item.cell: item.aspect for item in plan.placements}
    assert roots_connected(set(analysis.roots), assignment)


def test_solver_fails_instead_of_inventing_an_unavailable_aspect() -> None:
    with pytest.raises(SolverError, match="no valid"):
        solve(synthetic_analysis(include_iter=False))


def test_solver_prefers_actual_abundance_after_minimum_path_length() -> None:
    analysis = synthetic_analysis()
    analysis.palette = {
        "motus": PaletteEntry("motus", 25, 0.99, 0, 0, "left", 0, 0),
        "iter": PaletteEntry("iter", 25, 0.99, 0, 0, "left", 0, 1),
        "arbor": PaletteEntry("arbor", 500, 0.99, 0, 0, "left", 0, 2),
        "herba": PaletteEntry("herba", 500, 0.99, 0, 0, "left", 0, 3),
    }

    plan = solve(analysis)

    assert [placement.aspect for placement in plan.placements] == ["arbor", "herba"]


def test_bridge_avoids_potentia_lower_right_of_praecantatio_when_equal(
    monkeypatch,
) -> None:
    praecantatio = Cell(0, 0)
    target = Cell(1, 1)
    risky = Cell(1, 0)
    safe = Cell(0, 1)
    monkeypatch.setattr(
        solver,
        "RELATIONS",
        {
            "praecantatio": {"potentia", "safe"},
            "potentia": {"praecantatio", "target"},
            "safe": {"praecantatio", "target"},
            "target": {"potentia", "safe"},
        },
    )
    monkeypatch.setattr(
        solver,
        "related",
        lambda left, right: right in solver.RELATIONS[left],
    )

    bridge = solver._bridge(
        {praecantatio},
        {target},
        {praecantatio: "praecantatio", target: "target"},
        {risky, safe},
        {"potentia": 10, "safe": 10},
    )

    assert bridge is not None
    assert bridge[0][0] == 1
    assert bridge[0][1] == 0
    assert bridge[1] in (
        [Placement(risky, "safe")],
        [Placement(safe, "safe")],
    )
