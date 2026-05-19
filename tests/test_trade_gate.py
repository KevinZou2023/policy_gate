from datetime import UTC, datetime

import pytest

from policy_gate.gates import trade_gate
from policy_gate.schemas import PolicyState

NOW = datetime(2024, 9, 30, tzinfo=UTC)


def _state(state: str, confidence: float = 0.8) -> PolicyState:
    return PolicyState(
        industry="光伏设备",
        state=state,  # type: ignore[arg-type]
        long_bias=0.5 if "positive" in state else -0.5,
        mid_bias=0.0,
        short_bias=0.0,
        confidence=confidence,
        snapshot_at=NOW,
    )


@pytest.mark.parametrize(
    "state_name,action,expected_action,expected_mult,expected_veto",
    [
        # stable_positive
        ("stable_positive", "BUY", "BUY", 1.2, False),
        ("stable_positive", "OVERWEIGHT", "OVERWEIGHT", 1.2, False),
        ("stable_positive", "SELL", "SELL", 0.8, False),
        ("stable_positive", "UNDERWEIGHT", "UNDERWEIGHT", 0.8, False),
        ("stable_positive", "HOLD", "HOLD", 1.0, False),
        # stable_negative
        ("stable_negative", "BUY", "HOLD", 0.5, False),
        ("stable_negative", "OVERWEIGHT", "HOLD", 0.5, False),
        ("stable_negative", "SELL", "SELL", 1.2, False),
        ("stable_negative", "UNDERWEIGHT", "UNDERWEIGHT", 1.2, False),
        ("stable_negative", "HOLD", "HOLD", 1.0, False),
        # short_conflict
        ("short_conflict", "BUY", "BUY", 0.6, False),
        ("short_conflict", "SELL", "SELL", 0.8, False),
        # mid_reversal_watch (low conf)
        ("mid_reversal_watch", "SELL", "SELL", 0.7, False),
        # reversed
        ("reversed", "BUY", "HOLD", 0.2, True),
        ("reversed", "OVERWEIGHT", "HOLD", 0.2, True),
        ("reversed", "SELL", "SELL", 1.3, False),
        ("reversed", "HOLD", "HOLD", 1.0, False),
    ],
)
def test_table_full_coverage(state_name, action, expected_action, expected_mult, expected_veto):
    s = _state(state_name)
    adj = trade_gate.judge(s, action)
    assert adj.adjusted_action == expected_action
    assert abs(adj.confidence_multiplier - expected_mult) < 1e-9
    assert adj.veto is expected_veto
    assert adj.industry == "光伏设备"
    assert adj.original_action == action
    assert adj.reason  # non-empty


def test_reversed_to_positive_boosts_buy():
    """Industry reversed to a now-positive stance (e.g. 房地产 policy loosening) → BUY follows."""
    s = PolicyState(
        industry="房地产",
        state="reversed",
        long_bias=1.0,
        mid_bias=1.0,
        short_bias=0.0,
        confidence=1.0,
        snapshot_at=NOW,
    )
    adj = trade_gate.judge(s, "BUY")
    assert adj.adjusted_action == "BUY"
    assert adj.confidence_multiplier == pytest.approx(1.3)
    assert adj.veto is False

    adj_sell = trade_gate.judge(s, "SELL")
    assert adj_sell.adjusted_action == "HOLD"
    assert adj_sell.veto is True


def test_reversed_to_negative_vetoes_buy():
    """Plan archetype: positive→negative industry-wide reversal vetoes BUY."""
    s = PolicyState(
        industry="光伏设备",
        state="reversed",
        long_bias=-1.0,
        mid_bias=-1.0,
        short_bias=0.0,
        confidence=1.0,
        snapshot_at=NOW,
    )
    adj = trade_gate.judge(s, "BUY")
    assert adj.adjusted_action == "HOLD"
    assert adj.veto is True


def test_mid_reversal_watch_buy_high_confidence_forces_hold():
    s = _state("mid_reversal_watch", confidence=0.9)
    adj = trade_gate.judge(s, "BUY")
    assert adj.adjusted_action == "HOLD"
    assert adj.confidence_multiplier == pytest.approx(0.4)


def test_mid_reversal_watch_buy_low_confidence_keeps_action_but_dampens():
    s = _state("mid_reversal_watch", confidence=0.4)
    adj = trade_gate.judge(s, "BUY")
    assert adj.adjusted_action == "BUY"
    assert adj.confidence_multiplier == pytest.approx(0.4)


def test_case_insensitive_action():
    s = _state("stable_positive")
    adj = trade_gate.judge(s, "buy")
    assert adj.adjusted_action == "BUY"
    assert adj.confidence_multiplier == pytest.approx(1.2)
