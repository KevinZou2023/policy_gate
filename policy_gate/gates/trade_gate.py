"""Trade gate — translate PolicyState + an original action into a TradeAdjustment."""

from __future__ import annotations

from policy_gate.config import CONFIG
from policy_gate.schemas import PolicyState, TradeAdjustment

BUY_LIKE = {"BUY", "OVERWEIGHT"}
SELL_LIKE = {"SELL", "UNDERWEIGHT"}


def judge(state: PolicyState, original_action: str) -> TradeAdjustment:
    action = original_action.upper()
    s = state.state

    if s == "stable_positive":
        if action in BUY_LIKE:
            return _adj(state, action, action, 1.2, False, "stable_positive_boost_buy")
        if action in SELL_LIKE:
            return _adj(state, action, action, 0.8, False, "stable_positive_dampen_sell")
        return _adj(state, action, action, 1.0, False, "stable_positive_passthrough")

    if s == "stable_negative":
        if action in BUY_LIKE:
            return _adj(state, action, "HOLD", 0.5, False, "stable_negative_reject_buy")
        if action in SELL_LIKE:
            return _adj(state, action, action, 1.2, False, "stable_negative_boost_sell")
        return _adj(state, action, action, 1.0, False, "stable_negative_passthrough")

    if s == "short_conflict":
        if action in BUY_LIKE:
            return _adj(state, action, action, 0.6, False, "short_conflict_dampen_buy")
        return _adj(state, action, action, 0.8, False, "short_conflict_general_dampen")

    if s == "mid_reversal_watch":
        if action in BUY_LIKE:
            high_conf = state.confidence > CONFIG.state_confidence_high_threshold
            adj_action = "HOLD" if high_conf else action
            return _adj(
                state,
                action,
                adj_action,
                0.4,
                False,
                "mid_reversal_watch_conservative",
            )
        return _adj(state, action, action, 0.7, False, "mid_reversal_watch_general")

    if s == "reversed":
        # "Reversed" means the dominant industry direction recently flipped.
        # Whether to veto BUY or boost it depends on which direction is now dominant.
        overall = state.long_bias + state.mid_bias + state.short_bias
        if overall > 0:  # reversal landed on the positive side — new policy favorable
            if action in BUY_LIKE:
                return _adj(state, action, action, 1.3, False, "policy_reversed_to_positive_boost_buy")
            if action in SELL_LIKE:
                return _adj(state, action, "HOLD", 0.3, True, "policy_reversed_to_positive_veto_sell")
            return _adj(state, action, action, 1.0, False, "policy_reversed_to_positive_passthrough")
        # overall <= 0 — reversal landed on the negative side (the plan's archetype case)
        if action in BUY_LIKE:
            return _adj(state, action, "HOLD", 0.2, True, "policy_reversed_to_negative_veto_buy")
        if action in SELL_LIKE:
            return _adj(state, action, action, 1.3, False, "policy_reversed_to_negative_boost_sell")
        return _adj(state, action, action, 1.0, False, "policy_reversed_to_negative_passthrough")

    return _adj(state, action, action, 1.0, False, "no_policy_signal")


def _adj(
    state: PolicyState,
    original: str,
    adjusted: str,
    multiplier: float,
    veto: bool,
    reason: str,
) -> TradeAdjustment:
    return TradeAdjustment(
        industry=state.industry,
        original_action=original,
        adjusted_action=adjusted,
        confidence_multiplier=multiplier,
        veto=veto,
        reason=reason,
    )
