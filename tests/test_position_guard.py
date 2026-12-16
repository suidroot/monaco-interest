"""Regression tests for the fastf1 position-completeness guard (features.py).

The guard must distinguish two very different situations:

  * DNS cars (2024 Monaco: HUL/MAG/OCO/PER never started — Laps == 0 in the
    results parquet). They legitimately have no lap positions; the race is
    healthy and must stay on the fastf1 tier. (2024's top 10 really did
    finish in grid order — a 0.0 score there is real, not an artifact.)
  * Genuinely broken timing: cars that RAN (Laps > 0) but whose Position
    column is empty. Those would silently zero order-change metrics, so the
    year must fall back to the TracingInsights tier.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from features import POSITION_COVERAGE_MIN, fastf1_laps_healthy  # noqa: E402


def _laps(n_drivers: int, cars_with_pos: int, laps: int = 10) -> pd.DataFrame:
    """Lap rows where only `cars_with_pos` of `n_drivers` carry a Position."""
    rows = []
    for lap in range(1, laps + 1):
        for d in range(n_drivers):
            rows.append({
                "Driver": f"D{d}",
                "LapNumber": lap,
                "Position": (d + 1) if d < cars_with_pos else None,
            })
    return pd.DataFrame(rows)


def _results(n_started: int, n_total: int) -> pd.DataFrame:
    """Results rows: first `n_started` drivers ran (Laps>0), rest are DNS."""
    rows = []
    for d in range(n_total):
        rows.append({"Driver": f"D{d}", "Laps": 50 if d < n_started else 0})
    return pd.DataFrame(rows)


def test_dns_cars_do_not_trigger_fallback():
    # 2024 Monaco shape: 20 in the parquets, 4 DNS stubs, 16 starters all
    # fully tracked -> 16/16 = 100% coverage among starters -> healthy.
    healthy, detail = fastf1_laps_healthy(_laps(20, 16), _results(16, 20))
    assert healthy is True
    assert "16/16" in detail


def test_broken_timing_triggers_fallback():
    # 20 starters (all Laps>0) but only 16 tracked -> 80% < 85% -> degraded.
    healthy, detail = fastf1_laps_healthy(_laps(20, 16), _results(20, 20))
    assert healthy is False
    assert "16/20" in detail


def test_threshold_boundary():
    # 17/20 = 85% exactly -> healthy (>=); 16/20 = 80% -> degraded
    assert fastf1_laps_healthy(_laps(20, 17), _results(20, 20))[0] is True
    assert fastf1_laps_healthy(_laps(20, 16), _results(20, 20))[0] is False
    assert POSITION_COVERAGE_MIN == 0.85


def test_early_dnf_does_not_trigger_fallback():
    # One car retires from lap 6 on (still a starter, Laps>0): early laps are
    # full-field, so the median stays high -> healthy.
    rows = []
    for lap in range(1, 11):
        for d in range(20):
            pos = (d + 1) if (d < 19 or lap <= 5) else None
            rows.append({"Driver": f"D{d}", "LapNumber": lap, "Position": pos})
    res = _results(20, 20)
    res.loc[res["Driver"] == "D19", "Laps"] = 5  # retired, but started
    healthy, _ = fastf1_laps_healthy(pd.DataFrame(rows), res)
    assert healthy is True


def test_no_starters_is_degraded():
    healthy, detail = fastf1_laps_healthy(_laps(20, 0), _results(0, 20))
    assert healthy is False
    assert "no starters" in detail
