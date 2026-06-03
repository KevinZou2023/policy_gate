"""Policy state machine — compute PolicyState from current memory + conflict report."""

from __future__ import annotations

from datetime import datetime, timedelta

from policy_gate.config import CONFIG, period_at_least
from policy_gate.memory.store import MemoryStore
from policy_gate.schemas import ConflictReport, MemoryCell, PolicyState, State

_PERIOD_RANK = {"short": 0, "mid": 1, "long": 2}
_DIR_SIGN = {"positive": 1, "negative": -1, "neutral": 0}


def compute_state(
    industry: str,
    store: MemoryStore,
    conflict_report: ConflictReport,
    now: datetime,
) -> PolicyState:
    active = store.find_cells(industry=industry, statuses=("active",))

    # Bias reflects the recent balance of evidence, not just the cells that won
    # the supersede contest. In a policy-supported-but-falling sector (real
    # estate, pharma) frequent strong positives supersede negatives into
    # 'historical'/'suppressed', leaving the active layer one-sided → the
    # active-only bias pins at ±1.0 with no resolution. Including the non-active
    # cells (whose intensity is already forget-gate-decayed, so stale ones
    # contribute ~0) keeps opposing evidence in the signal. _decide_state and
    # _compute_confidence still use the active set only.
    if CONFIG.bias_legacy_active_only:
        bias_cells = active
    else:
        # active + non-active cells still above the forget threshold. Keeping
        # superseded-but-strong opposing cells is the whole point (they carry
        # the negative evidence that supersede pushed out of the active layer);
        # but cells decayed below the threshold are genuinely faded, so drop
        # them — otherwise a lone stale cell pegs the scale-invariant
        # score/total ratio at ±1.0 (regression caught by the long-decay test).
        floor = CONFIG.intensity_historical_threshold
        nonactive = [
            c
            for c in store.find_cells(
                industry=industry, statuses=("historical", "suppressed")
            )
            if c.intensity >= floor
        ]
        bias_cells = list(active) + nonactive
    by_period = _group_by_period(bias_cells)

    long_bias = _weighted_direction(by_period["long"])
    mid_bias = _weighted_direction(by_period["mid"])
    short_bias = _weighted_direction(by_period["short"])

    state = _decide_state(
        industry=industry,
        store=store,
        now=now,
        long_bias=long_bias,
        mid_bias=mid_bias,
        short_bias=short_bias,
    )
    confidence = _compute_confidence(active, long_bias, mid_bias, short_bias)

    return PolicyState(
        industry=industry,
        state=state,
        long_bias=long_bias,
        mid_bias=mid_bias,
        short_bias=short_bias,
        confidence=confidence,
        snapshot_at=now,
    )


def _group_by_period(cells: list[MemoryCell]) -> dict[str, list[MemoryCell]]:
    out: dict[str, list[MemoryCell]] = {"long": [], "mid": [], "short": []}
    for c in cells:
        out.setdefault(c.period, []).append(c)
    return out


def _weighted_direction(cells: list[MemoryCell]) -> float:
    if not cells:
        return 0.0
    total = sum(c.intensity for c in cells)
    if total == 0:
        return 0.0
    score = sum(_DIR_SIGN.get(c.direction, 0) * c.intensity for c in cells)
    return max(-1.0, min(1.0, score / total))


def _decide_state(
    *,
    industry: str,
    store: MemoryStore,
    now: datetime,
    long_bias: float,
    mid_bias: float,
    short_bias: float,
) -> State:
    # Count qualifying supersedes (direction flip in mid+ period, substantial new cell
    # intensity, new direction aligns with that period's current bias).
    period_bias = {"long": long_bias, "mid": mid_bias, "short": short_bias}
    min_intensity = CONFIG.state_reversed_new_cell_intensity_min
    qualifying = 0
    for h in store.find_cells(industry=industry, statuses=("historical",)):
        if not h.superseded_by:
            continue
        new_cell = store.get_cell(h.superseded_by)
        if not new_cell or new_cell.status != "active":
            continue
        if h.direction == new_cell.direction:
            continue
        if _PERIOD_RANK[new_cell.period] < _PERIOD_RANK["mid"]:
            continue
        if new_cell.intensity < min_intensity:
            continue
        new_sign = 1 if new_cell.direction == "positive" else -1
        if period_bias[new_cell.period] * new_sign > 0:
            qualifying += 1

    # 1. reversed — needs MULTIPLE qualifying supersedes (industry-wide direction shift)
    if qualifying >= CONFIG.state_reversed_min_supersedes:
        return "reversed"

    # 2. mid_reversal_watch — at least one supersede already happened (transition in flight),
    #    or accumulating mid+ opposing evidence against an active cell in the window.
    if qualifying >= 1 or _check_reversal_watch(industry, store, now):
        return "mid_reversal_watch"

    # 3. short_conflict — only short direction opposes mid/long net
    higher_net = mid_bias + long_bias
    if short_bias != 0 and higher_net != 0 and (short_bias > 0) != (higher_net > 0):
        return "short_conflict"

    # 4. stable_*
    overall = long_bias + mid_bias + short_bias
    if overall >= 0:
        return "stable_positive"
    return "stable_negative"


def _check_reversal_watch(industry: str, store: MemoryStore, now: datetime) -> bool:
    """True if any active cell faces accumulating mid+ opposing evidence in window."""
    cfg = CONFIG
    window_start = now - timedelta(days=cfg.reversal_window_days)
    for cell in store.find_cells(industry=industry, statuses=("active",)):
        opp_dir = {"positive": "negative", "negative": "positive"}.get(cell.direction)
        if opp_dir is None:
            continue
        opp_events = store.find_events(
            industry=industry,
            theme=cell.theme,
            direction=opp_dir,
            since=window_start,
            until=now,
        )
        if len(opp_events) < cfg.state_reversal_watch_min_events:
            continue
        if any(period_at_least(ev.period, cfg.reversal_min_period) for ev in opp_events):
            return True
    return False


def _compute_confidence(
    active: list[MemoryCell], long_b: float, mid_b: float, short_b: float
) -> float:
    if not active:
        return 0.0
    total_events = sum(len(c.supporting_event_ids) for c in active)
    nonzero = [b for b in (long_b, mid_b, short_b) if b != 0]
    if not nonzero:
        consistency = 1.0
    else:
        positives = sum(1 for b in nonzero if b > 0)
        negatives = sum(1 for b in nonzero if b < 0)
        # All same sign = 1.0; mixed = lower
        consistency = max(positives, negatives) / len(nonzero)
    raw = min(1.0, 0.3 + 0.05 * total_events) * consistency
    return min(1.0, max(0.0, raw))
