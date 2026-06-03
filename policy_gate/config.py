"""Centralized config — env-overridable defaults for the whole module."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Literal

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    return float(raw) if raw else default


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    return int(raw) if raw else default


def _env_str(name: str, default: str) -> str:
    return os.getenv(name) or default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Config:
    # MongoDB — credentials must come from .env; default is unauth localhost,
    # which fails fast if the user forgot to configure their real URI.
    mongo_uri: str = _env_str("MONGO_URI", "mongodb://localhost:27017/")
    source_db: str = _env_str("SOURCE_DB", "policy_db")
    gate_db: str = _env_str("GATE_DB", "policy_gate_db")

    # write_gate
    write_gate_confidence_min: float = _env_float("WRITE_GATE_CONFIDENCE_MIN", 0.6)

    # forget_gate
    half_life_short_days: int = _env_int("HALF_LIFE_SHORT_DAYS", 14)
    half_life_mid_days: int = _env_int("HALF_LIFE_MID_DAYS", 90)
    half_life_long_days: int = _env_int("HALF_LIFE_LONG_DAYS", 365)
    intensity_historical_threshold: float = _env_float("INTENSITY_HISTORICAL_THRESHOLD", 0.1)
    intensity_reinforce_gain: float = _env_float("INTENSITY_REINFORCE_GAIN", 0.3)
    reversal_min_events: int = _env_int("REVERSAL_MIN_EVENTS", 3)
    reversal_window_days: int = _env_int("REVERSAL_WINDOW_DAYS", 180)
    reversal_min_period: Literal["short", "mid", "long"] = _env_str("REVERSAL_MIN_PERIOD", "mid")  # type: ignore[assignment]

    # state_machine
    state_confidence_high_threshold: float = _env_float("STATE_CONFIDENCE_HIGH_THRESHOLD", 0.7)
    state_reversal_watch_min_events: int = _env_int("STATE_REVERSAL_WATCH_MIN_EVENTS", 2)
    state_reversed_new_cell_intensity_min: float = _env_float(
        "STATE_REVERSED_NEW_CELL_INTENSITY_MIN", 0.5
    )
    state_reversed_min_supersedes: int = _env_int("STATE_REVERSED_MIN_SUPERSEDES", 2)

    # bias aggregation: compute long/mid/short_bias over active + recently
    # superseded/decayed cells (historical, suppressed) so opposing evidence
    # isn't erased from the bias. Without this, a sector whose active layer is
    # one-sided (e.g. policy-supported real estate / pharma, where positive
    # cells supersede negatives into 'historical') pins bias at ±1.0 all the
    # time — losing all resolution. Set BIAS_LEGACY_ACTIVE_ONLY=1 to restore the
    # old active-only behavior (for reproducing pre-fix backtests).
    bias_legacy_active_only: bool = _env_bool("BIAS_LEGACY_ACTIVE_ONLY", False)

    def half_life_days(self, period: str) -> int:
        return {
            "short": self.half_life_short_days,
            "mid": self.half_life_mid_days,
            "long": self.half_life_long_days,
        }[period]


_PERIOD_RANK = {"short": 0, "mid": 1, "long": 2}


def period_at_least(period: str, threshold: str) -> bool:
    return _PERIOD_RANK[period] >= _PERIOD_RANK[threshold]


CONFIG = Config()
