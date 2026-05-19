"""Conflict detection — same-layer and cross-layer."""

from __future__ import annotations

from collections import defaultdict

from policy_gate.memory.store import MemoryStore
from policy_gate.schemas import ConflictReport, MemoryCell

_PERIOD_RANK = {"short": 0, "mid": 1, "long": 2}


def _dir_sign(direction: str) -> int:
    return {"positive": 1, "negative": -1, "neutral": 0}.get(direction, 0)


def _net_score(cells: list[MemoryCell]) -> float:
    return sum(_dir_sign(c.direction) * c.intensity for c in cells)


def detect(industry: str, store: MemoryStore) -> ConflictReport:
    active = store.find_cells(industry=industry)

    same_layer = _detect_same_layer(active)
    cross_layer = _detect_cross_layer(active)
    reversal_candidates = _detect_reversal_candidates(active)

    return ConflictReport(
        industry=industry,
        same_layer_conflicts=same_layer,
        cross_layer_conflicts=cross_layer,
        reversal_candidates=sorted(reversal_candidates),
    )


def _detect_same_layer(active: list[MemoryCell]) -> list[tuple[str, str]]:
    by_period: dict[str, list[MemoryCell]] = defaultdict(list)
    for c in active:
        by_period[c.period].append(c)

    out: list[tuple[str, str]] = []
    for cells in by_period.values():
        pos = [c for c in cells if c.direction == "positive"]
        neg = [c for c in cells if c.direction == "negative"]
        for p in pos:
            for n in neg:
                out.append(tuple(sorted((p.cell_id, n.cell_id))))  # type: ignore[arg-type]
    # dedupe
    return sorted(set(out))


def _detect_cross_layer(active: list[MemoryCell]) -> list[tuple[str, str]]:
    by_period: dict[str, list[MemoryCell]] = defaultdict(list)
    for c in active:
        by_period[c.period].append(c)

    nets = {p: _net_score(cells) for p, cells in by_period.items() if cells}
    layers = [p for p, score in nets.items() if abs(score) > 0]

    out: list[tuple[str, str]] = []
    for i, li in enumerate(layers):
        for lj in layers[i + 1 :]:
            if (nets[li] > 0) != (nets[lj] > 0):
                rep_i = max(by_period[li], key=lambda c: c.intensity)
                rep_j = max(by_period[lj], key=lambda c: c.intensity)
                out.append(tuple(sorted((rep_i.cell_id, rep_j.cell_id))))  # type: ignore[arg-type]
    return sorted(set(out))


def _detect_reversal_candidates(active: list[MemoryCell]) -> set[str]:
    """A cell is a 'reversal candidate' when, within its (industry, theme):
       - the OPPOSING side reaches a longer max-period AND
       - the OPPOSING side has greater total intensity.
    The weaker side's cells get marked."""
    out: set[str] = set()
    grouped: dict[tuple[str, str], list[MemoryCell]] = defaultdict(list)
    for c in active:
        grouped[(c.industry, c.theme)].append(c)

    for cells in grouped.values():
        pos = [c for c in cells if c.direction == "positive"]
        neg = [c for c in cells if c.direction == "negative"]
        if not pos or not neg:
            continue
        pos_max_p = max(_PERIOD_RANK[c.period] for c in pos)
        neg_max_p = max(_PERIOD_RANK[c.period] for c in neg)
        pos_intensity = sum(c.intensity for c in pos)
        neg_intensity = sum(c.intensity for c in neg)

        if pos_max_p > neg_max_p and pos_intensity > neg_intensity:
            out.update(c.cell_id for c in neg)
        elif neg_max_p > pos_max_p and neg_intensity > pos_intensity:
            out.update(c.cell_id for c in pos)
    return out
