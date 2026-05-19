from policy_gate.config import CONFIG, period_at_least


def test_defaults_reasonable():
    assert CONFIG.half_life_short_days == 14
    assert CONFIG.half_life_mid_days == 90
    assert CONFIG.half_life_long_days == 365
    assert 0 < CONFIG.write_gate_confidence_min < 1
    assert CONFIG.gate_db != CONFIG.source_db


def test_half_life_days_lookup():
    assert CONFIG.half_life_days("short") == 14
    assert CONFIG.half_life_days("mid") == 90
    assert CONFIG.half_life_days("long") == 365


def test_period_at_least():
    assert period_at_least("long", "mid")
    assert period_at_least("mid", "mid")
    assert not period_at_least("short", "mid")
    assert period_at_least("long", "short")
