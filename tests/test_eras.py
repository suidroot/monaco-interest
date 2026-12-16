"""Tests for eras.py — era mapping and aggregation."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from eras import aggregate, era_for_year  # noqa: E402

DEFS = [
    {"name": "early", "from": 1950, "to": 1960},
    {"name": "modern", "from": 1961, "to": 2026},
]


def test_era_mapping_boundaries():
    assert era_for_year(1950, DEFS) == "early"
    assert era_for_year(1960, DEFS) == "early"
    assert era_for_year(1961, DEFS) == "modern"
    assert era_for_year(2026, DEFS) == "modern"
    assert era_for_year(1949, DEFS) is None
    assert era_for_year(2027, DEFS) is None


def _metrics_entry(inv, cpl=None, tier="tracinginsights"):
    m = {"metrics": {"top10": {"inversions": inv, "pairs_flipped": inv / 45}}}
    if cpl is not None:
        m["metrics"]["clean_per_lap"] = cpl
    m["coverage"] = {"tier": tier}
    return m


def test_aggregate_counts_and_best():
    metrics = {
        "1990": _metrics_entry(5, 1.0),
        "2000": _metrics_entry(9, None),
        "1955": _metrics_entry(3, None),
    }
    scores = {"races": {
        "1990": {"mode": "full-data", "score": 40.0},
        "2000": {"mode": "full-data", "score": 55.5},
        "1955": {"mode": "results-only", "score": 20.0},
    }}
    cfg = {"eras": {"min_full_races": 2,
                    "definitions": DEFS}}
    out = aggregate(metrics, scores, cfg)
    assert set(out) == {"early", "modern"}
    modern = out["modern"]
    assert modern["n_races"] == 2 and modern["n_full_data"] == 2
    assert modern["mean_score_full"] == 47.8  # (40.0 + 55.5) / 2
    assert modern["best_race"] == {"year": 2000, "score": 55.5}
    assert modern["mean_top10_inversions"] == 7.0  # (5 + 9) / 2
    early = out["early"]
    assert early["n_full_data"] == 0 and early["n_results_only"] == 1
    assert early["mean_score_full"] is None
    assert early["thin"] is True  # 0 < min_full_races


def test_unmapped_years_surfaced():
    metrics = {"1940": _metrics_entry(1)}
    scores = {"races": {"1940": {"mode": "results-only", "score": 1.0}}}
    cfg = {"eras": {"min_full_races": 1, "definitions": DEFS}}
    out = aggregate(metrics, scores, cfg)
    assert out["__unmapped_years__"] == [1940]


def test_real_config_covers_all_metric_years():
    """Every year in the shipped metrics.json must map to exactly one era."""
    import json
    repo = Path(__file__).resolve().parents[1]
    import yaml
    cfg = yaml.safe_load(open(repo / "config.yaml"))
    metrics = json.load(open(repo / "data" / "metrics.json"))
    defs = cfg["eras"]["definitions"]
    for ystr in metrics:
        matches = [d for d in defs if int(d["from"]) <= int(ystr) <= int(d["to"])]
        assert len(matches) == 1, f"year {ystr} maps to {len(matches)} eras"
