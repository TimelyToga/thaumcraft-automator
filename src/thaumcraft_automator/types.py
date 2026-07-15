from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True, order=True)
class Cell:
    q: int
    r: int

    def neighbors(self) -> tuple["Cell", ...]:
        return tuple(Cell(self.q + dq, self.r + dr) for dq, dr in (
            (1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)
        ))


@dataclass(frozen=True)
class Prediction:
    name: str
    confidence: float
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class GuiLocation:
    x: int
    y: int
    scale: int
    confidence: float
    parchment_x: int
    parchment_y: int


@dataclass(frozen=True)
class DetectedHex:
    cell: Cell
    kind: str
    confidence: float
    x: float
    y: float
    candidates: tuple[tuple[str, float], ...] = ()

    def confidence_for(self, kind: str) -> float:
        """Return the detector confidence for a specific interpretation."""
        scores = [score for name, score in self.candidates if name == kind]
        if self.kind == kind:
            scores.append(self.confidence)
        return max(scores, default=0.0)


@dataclass(frozen=True)
class PaletteEntry:
    aspect: str
    count: int
    confidence: float
    x: float
    y: float
    side: str
    column: int
    row: int


@dataclass
class Analysis:
    image: Path
    gui: GuiLocation
    hexes: dict[Cell, DetectedHex]
    palette: dict[str, PaletteEntry]
    warnings: list[str] = field(default_factory=list)

    @property
    def roots(self) -> dict[Cell, str]:
        return {
            cell: item.kind
            for cell, item in self.hexes.items()
            if item.kind not in {"free_hex", "script"}
        }

    @property
    def free_cells(self) -> set[Cell]:
        return {cell for cell, item in self.hexes.items() if item.kind == "free_hex"}

    def to_dict(self) -> dict[str, Any]:
        return {
            "image": str(self.image),
            "gui": asdict(self.gui),
            "roots": [
                {"q": cell.q, "r": cell.r, "aspect": aspect,
                 "confidence": self.hexes[cell].confidence}
                for cell, aspect in sorted(self.roots.items())
            ],
            "free_hexes": [
                {"q": cell.q, "r": cell.r,
                 "confidence": self.hexes[cell].confidence}
                for cell in sorted(self.free_cells)
            ],
            "scripts": [
                {"q": cell.q, "r": cell.r,
                 "confidence": item.confidence}
                for cell, item in sorted(self.hexes.items()) if item.kind == "script"
            ],
            "palette": {
                name: asdict(entry) for name, entry in sorted(self.palette.items())
            },
            "warnings": self.warnings,
        }


@dataclass(frozen=True)
class Placement:
    cell: Cell
    aspect: str


@dataclass
class ResearchPlan:
    placements: list[Placement]
    used: dict[str, int]
    connected_roots: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "connected_roots": self.connected_roots,
            "placements": [
                {"q": p.cell.q, "r": p.cell.r, "aspect": p.aspect}
                for p in self.placements
            ],
            "used": dict(sorted(self.used.items())),
        }
