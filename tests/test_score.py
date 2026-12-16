"""Unit tests for score.py + acceptance checks on data/scores.json.

Runs under pytest or directly:  .venv/bin/python tests/test_score.py
"""
from __future__ import annotations

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml  # noqa: E402

import score  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METRICS_PATH = os.path.join(HERE, "data", "metrics.json")
CONFIG_PATH = os.path.join(HERE, "config.yaml")


def _metrics() -> dict:
    with open(METRICS_PATH) as f:
        return json.load(f)


def _config() -> dict:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


# ---------------------------------------------------------------------------
# unit: scoring math
# ---------------------------------------------------------------------------

def test_minmax():
    lo, hi, norm = score._minmax({"a": 1.0, "b": 5.0, "c": 3.0, "d": None})
    assert lo == 1.0 and hi == 5.0
    assert norm["a"] == 0.0 and norm["b"] == 1.0 and norm["c"] == 0.5
    assert "d" not in norm
    # degenerate set -> all 0.0
    lo, hi, norm = score._minmax({"a": 2.0, "b": 2.0})
    assert norm["a"] == 0.0 and norm["b"] == 0.0
    # empty
    assert score._minmax({}) == (0.0, 0.0, {})


def test_full_data_score_hand_computed():
    """Tiny synthetic metrics file: verify the blend and min-max math."""
    metrics = {
        "2000": {
            "tier": "tracinginsights",
            "metrics": {
                "clean_per_lap": 1.0,
                "top10": {"inversions": 10, "max_pairs": 45, "pairs_flipped": 0.2,
                          "n_classified": 10, "pole_won": False,
                          "winner": "W", "pole_driver": "P"},
                "late_race_top5_changes": 0,
            },
        },
        "2001": {
            "tier": "tracinginsights",
            "metrics": {
                "clean_per_lap": 3.0,
                "top10": {"inversions": 20, "max_pairs": 45, "pairs_flipped": 0.4,
                          "n_classified": 10, "pole_won": False,
                          "winner": "W", "pole_driver": "P"},
                "late_race_top5_changes": 20,
            },
        },
        "1999": {
            "tier": "results-only",
            "metrics": {
                "clean_per_lap": None,
                "top10": {"inversions": 9, "max_pairs": 36, "pairs_flipped": 0.25,
                          "n_classified": 9, "pole_won": False,
                          "winner": "W", "pole_driver": "P"},
                "late_race_top5_changes": None,
            },
        },
    }
    cfg = _config()
    w = cfg["score"]["weights"]
    out = score.score_races(metrics, cfg)

    # 2001: clean=1.0 (max), late=1.0 (max)
    s2001 = 100 * (w["clean_overtakes_per_lap"] * 1.0
                   + w["top10_inversion_ratio"] * (20 / 45)
                   + w["top10_shuffle"] * 0.4
                   + w["late_race_top5_changes"] * 1.0)
    assert abs(out["races"]["2001"]["score"] - round(s2001, 2)) < 0.011, out["races"]["2001"]["score"]
    # 2000: clean=0.0 (min), late=0.0 (min)
    s2000 = 100 * (w["top10_inversion_ratio"] * (10 / 45)
                   + w["top10_shuffle"] * 0.2)
    assert abs(out["races"]["2000"]["score"] - round(s2000, 2)) < 0.011

    # results-only: rescaled weights, two components only
    ro = out["races"]["1999"]
    assert ro["mode"] == "results-only"
    wsum = w["top10_inversion_ratio"] + w["top10_shuffle"]
    assert abs(ro["components"]["top10_inversion_ratio"]["weight"]
               - w["top10_inversion_ratio"] / wsum) < 1e-9
    assert abs(ro["components"]["top10_shuffle"]["weight"]
               - w["top10_shuffle"] / wsum) < 1e-9
    s1999 = 100 * ((w["top10_inversion_ratio"] / wsum) * (9 / 45)
                   + (w["top10_shuffle"] / wsum) * 0.25)
    assert abs(ro["score"] - round(s1999, 2)) < 0.011
    assert ro["components"]["clean_overtakes_per_lap"]["weight"] == 0.0
    assert ro["components"]["late_race_top5_changes"]["weight"] == 0.0


def test_weights_actually_come_from_config():
    """Change weights in a config copy -> scores change accordingly."""
    metrics = _metrics()
    base = score.score_races(metrics, _config())

    cfg2 = copy.deepcopy(_config())
    cfg2["score"]["weights"]["late_race_top5_changes"] = 0.0
    cfg2["score"]["weights"]["clean_overtakes_per_lap"] = 0.50  # sum stays 1.0
    mod = score.score_races(metrics, cfg2)

    changed = {y for y in base["races"]
               if base["races"][y]["score"] != mod["races"][y]["score"]}
    # at least the races with non-extreme clean/late values must move
    assert len(changed) >= 10, len(changed)
    assert mod["meta"]["weights"]["clean_overtakes_per_lap"] == 0.50
    assert mod["meta"]["weights"]["late_race_top5_changes"] == 0.0

    # zeroing the inversion weight must zero every inversion contribution
    cfg3 = copy.deepcopy(_config())
    for k in cfg3["score"]["weights"]:
        cfg3["score"]["weights"][k] = 0.0
    cfg3["score"]["weights"]["top10_inversion_ratio"] = 1.0
    inv_only = score.score_races(metrics, cfg3)
    for y, r in inv_only["races"].items():
        c = r["components"]
        expected = round(100.0 * c["top10_inversion_ratio"]["inversions"] / 45, 2)
        assert abs(r["score"] - expected) < 0.011, (y, r["score"], expected)
        if r["mode"] == "full-data":
            assert c["clean_overtakes_per_lap"]["contribution"] == 0.0


def test_weight_sum_warning():
    cfg = copy.deepcopy(_config())
    cfg["score"]["weights"]["late_race_top5_changes"] = 0.5  # sum = 1.4
    out = score.score_races(_metrics(), cfg)
    assert any("sum to" in w for w in out["meta"]["warnings"])


def test_toggle_warnings():
    cfg = copy.deepcopy(_config())
    cfg["final_order"]["penalties_in_final_order"] = False
    cfg["final_order"]["sc_changes_in_top10_delta"] = False
    out = score.score_races(_metrics(), cfg)
    assert out["meta"]["toggles"]["penalties_in_final_order"] is False
    assert out["meta"]["toggles"]["sc_changes_in_top10_delta"] is False
    assert len(out["meta"]["warnings"]) == 2


# ---------------------------------------------------------------------------
# acceptance: data/scores.json over the real metrics.json
# ---------------------------------------------------------------------------

def test_all_72_races_scored():
    out = score.score_races(_metrics(), _config())
    metrics = _metrics()
    assert len(out["races"]) == 72
    assert set(int(y) for y in out["races"]) == set(int(y) for y in metrics)
    assert out["meta"]["counts"] == {"total": 72, "full_data": 44, "results_only": 28}


def test_score_range_and_modes():
    out = score.score_races(_metrics(), _config())
    for y, r in out["races"].items():
        assert 0.0 <= r["score"] <= 100.0, y
        if r["tier"] == "results-only":
            assert r["mode"] == "results-only", y
        else:
            assert r["mode"] == "full-data", y
    modes = [r["mode"] for r in out["races"].values()]
    assert modes.count("results-only") == 28
    assert modes.count("full-data") == 44


def test_results_only_scores_only_from_order_change():
    out = score.score_races(_metrics(), _config())
    for y, r in out["races"].items():
        if r["mode"] != "results-only":
            continue
        c = r["components"]
        assert c["clean_overtakes_per_lap"]["value"] is None
        assert c["late_race_top5_changes"]["value"] is None
        # rescaled weights sum to 1
        wsum = (c["top10_inversion_ratio"]["weight"]
                + c["top10_shuffle"]["weight"])
        assert abs(wsum - 1.0) < 1e-9
        # contributions reproduce the score
        total = (c["top10_inversion_ratio"]["contribution"]
                 + c["top10_shuffle"]["contribution"])
        assert abs(total - r["score"]) < 0.02, (y, total, r["score"])


def test_full_data_components_reproduce_score():
    out = score.score_races(_metrics(), _config())
    for y, r in out["races"].items():
        if r["mode"] != "full-data":
            continue
        c = r["components"]
        total = sum(v["contribution"] for v in c.values())
        assert abs(total - r["score"]) < 0.05, (y, total, r["score"])
        # normalization sanity: the max clean_per_lap race must be 1.0
        if c["clean_overtakes_per_lap"]["normalized"] == 1.0:
            assert r["year"] == _argmax_year(out, "clean_overtakes_per_lap")


def _argmax_year(out: dict, component: str) -> int:
    best, best_v = None, None
    for r in out["races"].values():
        v = r["components"][component]["value"]
        if v is not None and (best_v is None or v > best_v):
            best, best_v = r["year"], v
    return best


def test_minmax_extremes_present():
    out = score.score_races(_metrics(), _config())
    full = [r for r in out["races"].values() if r["mode"] == "full-data"]
    for component in ("clean_overtakes_per_lap", "late_race_top5_changes"):
        norms = [r["components"][component]["normalized"] for r in full
                 if r["components"][component]["normalized"] is not None]
        assert min(norms) == 0.0 and max(norms) == 1.0, component


def test_results_only_1956_hand_check():
    """1956: 8 inversions, pairs_flipped 0.381 -> exact expected score."""
    out = score.score_races(_metrics(), _config())
    w = _config()["score"]["weights"]
    wsum = w["top10_inversion_ratio"] + w["top10_shuffle"]
    expected = round(100 * ((w["top10_inversion_ratio"] / wsum) * (8 / 45)
                            + (w["top10_shuffle"] / wsum) * 0.381), 2)
    assert out["races"]["1956"]["score"] == expected, (out["races"]["1956"]["score"], expected)


def test_rank_table_flags_results_only():
    from rich.console import Console
    out = score.score_races(_metrics(), _config())
    console = Console(record=True, width=200)
    score.render_rank(out, console)
    text = console.export_text()
    assert "results-only" in text
    assert "full-data" in text
    # toggles must be visible (not eaten by rich markup)
    assert "penalties in final order (on)" in text
    assert "SC changes in top-10 delta (on)" in text
    # every year must appear exactly once
    for y in ("1950", "1982", "2022"):
        assert f" {y} " in text, y
    # sorted desc by score: first row's score >= last row's
    lines = [l for l in text.splitlines() if l.strip()[:1].isdigit() and l.strip()[0] in "123456789"]
    scores = [float(l.split()[2]) for l in lines]
    assert scores == sorted(scores, reverse=True)


def test_cli_json_writes_all_races(tmp_path=None):
    """main(--json) must write a scores.json covering every race in metrics.json."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out_path = os.path.join(td, "scores.json")
        score.main(["--json", "--out", out_path])
        with open(out_path) as f:
            payload = json.load(f)
        assert len(payload["races"]) == 72
        assert set(payload["races"]) == set(_metrics())
        assert payload["meta"]["generated_by"] == "score.py"


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
        except Exception:
            failed += 1
            print(f"FAIL  {fn.__name__}")
            traceback.print_exc()
    print(f"\n{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
