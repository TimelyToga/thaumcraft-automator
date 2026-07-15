from __future__ import annotations

import heapq
import itertools
from collections import Counter, deque

from .aspects import RELATIONS, related
from .types import Analysis, Cell, Placement, ResearchPlan


class SolverError(RuntimeError):
    pass


def _components(assignment: dict[Cell, str]) -> list[set[Cell]]:
    unseen = set(assignment)
    result: list[set[Cell]] = []
    while unseen:
        first = unseen.pop()
        component = {first}
        queue = deque([first])
        while queue:
            current = queue.popleft()
            for neighbor in current.neighbors():
                if neighbor in unseen and related(assignment[current], assignment[neighbor]):
                    unseen.remove(neighbor)
                    component.add(neighbor)
                    queue.append(neighbor)
        result.append(component)
    return result


def roots_connected(roots: set[Cell], assignment: dict[Cell, str]) -> bool:
    if not roots:
        return False
    for component in _components(assignment):
        if roots <= component:
            return True
    return False


def _bridge(
    source: set[Cell],
    target: set[Cell],
    assignment: dict[Cell, str],
    free: set[Cell],
    available: dict[str, int],
) -> tuple[float, list[Placement]] | None:
    usable_aspects = {name for name, count in available.items() if count > 0}
    serial = itertools.count()
    heap: list[tuple[float, int, Cell, str]] = []
    distance: dict[tuple[Cell, str], float] = {}
    parent: dict[tuple[Cell, str], tuple[Cell, str] | None] = {}
    for cell in source:
        state = (cell, assignment[cell])
        distance[state] = 0.0
        parent[state] = None
        heapq.heappush(heap, (0.0, next(serial), *state))

    while heap:
        cost, _, cell, aspect = heapq.heappop(heap)
        state = (cell, aspect)
        if cost != distance.get(state):
            continue
        for neighbor in cell.neighbors():
            if neighbor in assignment:
                if neighbor in target and related(aspect, assignment[neighbor]):
                    path: list[Placement] = []
                    cursor: tuple[Cell, str] | None = state
                    while cursor is not None and cursor[0] not in source:
                        path.append(Placement(cursor[0], cursor[1]))
                        cursor = parent[cursor]
                    path.reverse()
                    return cost, path
                # All source cells are already seeded. Entering some other
                # occupied component before the target could make the chosen
                # pair and count accounting ambiguous, so do not traverse it.
                continue
            if neighbor not in free:
                continue
            for next_aspect in RELATIONS.get(aspect, set()) & usable_aspects:
                next_state = (neighbor, next_aspect)
                # Prefer abundant aspects while making number of placed hexes
                # overwhelmingly dominant in the objective.
                next_cost = cost + 1.0 + 0.2 / min(available[next_aspect], 20)
                if next_cost >= distance.get(next_state, float("inf")):
                    continue
                distance[next_state] = next_cost
                parent[next_state] = state
                heapq.heappush(
                    heap, (next_cost, next(serial), neighbor, next_aspect)
                )
    return None


def solve(analysis: Analysis) -> ResearchPlan:
    roots = analysis.roots
    if len(roots) < 2:
        raise SolverError("a research note needs at least two detected roots")
    missing = sorted({aspect for aspect in roots.values() if aspect not in RELATIONS})
    if missing:
        raise SolverError(f"aspect relationship data is missing roots: {', '.join(missing)}")

    assignment = dict(roots)
    free = set(analysis.free_cells)
    remaining = {name: entry.count for name, entry in analysis.palette.items()}
    placements: list[Placement] = []
    root_cells = set(roots)

    for _ in range(len(root_cells) - 1):
        components = _components(assignment)
        root_components = [component for component in components if component & root_cells]
        if len(root_components) == 1 and root_cells <= root_components[0]:
            break
        best: tuple[float, list[Placement]] | None = None
        for index, source in enumerate(root_components):
            for target in root_components[index + 1:]:
                candidate = _bridge(source, target, assignment, free, remaining)
                if candidate is not None and (best is None or candidate[0] < best[0]):
                    best = candidate
        if best is None:
            raise SolverError(
                "no valid spatial/aspect bridge connects the detected roots using "
                "trusted palette entries"
            )
        bridge = best[1]
        use = Counter(item.aspect for item in bridge)
        exhausted = [name for name, count in use.items() if count > remaining.get(name, 0)]
        if exhausted:
            raise SolverError(
                "candidate path exceeds conservatively detected aspect counts: "
                + ", ".join(exhausted)
            )
        for item in bridge:
            if item.cell in assignment:
                raise SolverError(f"internal solver collision at {item.cell}")
            assignment[item.cell] = item.aspect
            free.remove(item.cell)
            remaining[item.aspect] -= 1
            placements.append(item)

    if not roots_connected(root_cells, assignment):
        raise SolverError("solver stopped without connecting every root")
    used = dict(Counter(item.aspect for item in placements))
    return ResearchPlan(placements, used, len(root_cells))

