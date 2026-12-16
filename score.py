#!/usr/bin/env python3
"""Interest scoring for the Monaco "interesting race" project.

Reads data/metrics.json (written by features.py) and config.yaml (weights +
toggles), and computes a 0-100 interest score per Monaco GP.

Scoring (per "F1 Data Analysis" note, "Metrics per race" item 4):

  Full-data races (tiers with lap data: tracinginsights 1982-2017,
  fastf1 2018-2026 timing years) get the full blend:

      score = 100 * ( w_clean * minmax(clean_overtakes_per_lap)
                    + w_inv   * (top10 inversions / 45)
                    + w_shuf  * pairs_flipped
                    + w_late  * minmax(late_top5_changes) )

  Results-only races (1950-1981, tier flag from metrics.json) are scored from
  the two order-change components ONLY, with their weights rescaled to sum to
  1, and are flagged mode="results-only". They are NOT comparable to
  full-data scores and are never ranked as equivalents of them:

      score = 100 * ( (w_inv  / (w_inv + w_shuf)) * (inversions / 45)
                    + (w_shuf / (w_inv + w_shuf)) * pairs_flipped )

Normalization:
  * clean_overtakes_per_lap and late_top5_changes are min-max normalized
    across the whole full-data race set (race lengths differ 70-78 laps, so
    the per-lap rate, not the raw count, is the input). A degenerate set
    (min == max) normalizes to 0.0.
  * top10_inversion_ratio is inversions / 45 per spec (max inversions for
    10 cars), even when fewer than 10 drivers classified.
  * top10_shuffle is pairs_flipped (inversions / max possible pairs among the
    classified top-10), already in [0, 1].

Config toggles (read from config.yaml, echoed into the output meta):
  * final_order.penalties_in_final_order — metrics.json top-10 values were
    computed by features.py from the official final Position (penalties
    applied). score.py cannot recompute inversions from aggregates, so a
    config value of false is surfaced as a warning, not silently applied.
  * final_order.sc_changes_in_top10_delta — SC/VSC-created order changes
    count in the grid-vs-finish top-10 delta (always true by construction of
    that metric); a config value of false is likewise surfaced as a warning.

Usage:
  score.py --rank        print the rich ranked table (all 72 races, desc,
                         results-only rows visually flagged)
  score.py --json        write data/scores.json (meta + per-race components)
  score.py               no flags = both
  --config PATH --metrics PATH --out PATH  override input/output paths
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import yaml
from rich import box
from rich.console import Console
from rich.table import Table

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
METRICS_PATH = DATA / "metrics.json"
CONFIG_PATH = HERE / "config.yaml"
SCORES_PATH = DATA / "scores.json"

MAX_TOP10_INV = 45          # max Kendall inversions for 10 cars (C(10, 2))
FULL_DATA_TIERS = ("fastf1", "tracinginsights")
RESULTS_ONLY = "results-only"


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

def load_config(path: Path = CONFIG_PATH) -> dict:
    with open(path) as f:
        return yaml.safe_load(f)


def load_metrics(path: Path = METRICS_PATH) -> dict:
    with open(path) as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------

def _minmax(values: Dict[str, Optional[float]]) -> Tuple[float, float, Dict[str, float]]:
    """Return (lo, hi, {year: normalized}) for a year-keyed dict of raw values."""
    vals = [v for v in values.values() if v is not None]
    if not vals:
        return 0.0, 0.0, {}
    lo, hi = min(vals), max(vals)
    span = hi - lo
    out = {y: ((v - lo) / span if span > 0 else 0.0) for y, v in values.items() if v is not None}
    return lo, hi, out


def score_races(metrics: dict, cfg: dict) -> dict:
    """Score every race in metrics.json. Returns {meta, races}."""
    weights = cfg["score"]["weights"]
    w_clean = float(weights["clean_overtakes_per_lap"])
    w_inv = float(weights["top10_inversion_ratio"])
    w_shuf = float(weights["top10_shuffle"])
    w_late = float(weights["late_race_top5_changes"])

    warnings: List[str] = []
    wsum = w_clean + w_inv + w_shuf + w_late
    if abs(wsum - 1.0) > 1e-6:
        warnings.append(
            f"config weights sum to {wsum:.4f}, not 1.0 — score is computed "
            "as-is; rescale to keep the 0-100 interpretation")

    full = {y: r for y, r in metrics.items() if r["tier"] in FULL_DATA_TIERS}
    ro = {y: r for y, r in metrics.items() if r["tier"] == RESULTS_ONLY}
    if not full:
        raise ValueError("no full-data races in metrics.json — nothing to normalize against")

    # min-max normalization over the whole full-data set (per component)
    clean_vals = {y: r["metrics"].get("clean_per_lap") for y, r in full.items()}
    late_vals = {y: r["metrics"].get("late_race_top5_changes") for y, r in full.items()}
    cl_lo, cl_hi, cl_norm = _minmax(clean_vals)
    lt_lo, lt_hi, lt_norm = _minmax(late_vals)

    # rescaled weights for results-only races (two order-change components)
    ro_wsum = w_inv + w_shuf
    if ro_wsum <= 0:
        raise ValueError("top10_inversion_ratio + top10_shuffle must be > 0 "
                         "(results-only races are scored from these only)")
    w_inv_ro = w_inv / ro_wsum
    w_shuf_ro = w_shuf / ro_wsum

    races: Dict[str, dict] = {}
    for y, r in full.items():
        m = r["metrics"]
        t10 = m["top10"]
        inv = int(t10["inversions"])
        shuf = float(t10.get("pairs_flipped") or 0.0)
        cpl = m.get("clean_per_lap")
        late = m.get("late_race_top5_changes")
        n_c = cl_norm.get(y, 0.0) if cpl is not None else 0.0
        n_l = lt_norm.get(y, 0.0) if late is not None else 0.0
        inv_ratio = inv / MAX_TOP10_INV
        score = 100.0 * (w_clean * n_c + w_inv * inv_ratio + w_shuf * shuf + w_late * n_l)
        races[y] = {
            "year": int(y),
            "tier": r["tier"],
            "mode": "full-data",
            "score": round(score, 2),
            "components": {
                "clean_overtakes_per_lap": {
                    "value": cpl,
                    "normalized": round(n_c, 4) if cpl is not None else None,
                    "weight": w_clean,
                    "contribution": round(100.0 * w_clean * n_c, 2),
                },
                "top10_inversion_ratio": {
                    "inversions": inv,
                    "max_inversions": MAX_TOP10_INV,
                    "normalized": round(inv_ratio, 4),
                    "weight": w_inv,
                    "contribution": round(100.0 * w_inv * inv_ratio, 2),
                },
                "top10_shuffle": {
                    "pairs_flipped": shuf,
                    "normalized": round(shuf, 4),
                    "weight": w_shuf,
                    "contribution": round(100.0 * w_shuf * shuf, 2),
                },
                "late_race_top5_changes": {
                    "value": late,
                    "normalized": round(n_l, 4) if late is not None else None,
                    "weight": w_late,
                    "contribution": round(100.0 * w_late * n_l, 2),
                },
            },
            "top10": {
                "winner": t10.get("winner"),
                "pole_driver": t10.get("pole_driver"),
                "pole_won": t10.get("pole_won"),
                "n_classified": t10.get("n_classified"),
            },
        }

    for y, r in ro.items():
        t10 = r["metrics"]["top10"]
        inv = int(t10["inversions"])
        shuf = float(t10.get("pairs_flipped") or 0.0)
        inv_ratio = inv / MAX_TOP10_INV
        score = 100.0 * (w_inv_ro * inv_ratio + w_shuf_ro * shuf)
        races[y] = {
            "year": int(y),
            "tier": r["tier"],
            "mode": RESULTS_ONLY,
            "score": round(score, 2),
            "components": {
                "clean_overtakes_per_lap": {
                    "value": None, "normalized": None, "weight": 0.0, "contribution": 0.0,
                },
                "top10_inversion_ratio": {
                    "inversions": inv,
                    "max_inversions": MAX_TOP10_INV,
                    "normalized": round(inv_ratio, 4),
                    "weight": w_inv_ro,
                    "contribution": round(100.0 * w_inv_ro * inv_ratio, 2),
                },
                "top10_shuffle": {
                    "pairs_flipped": shuf,
                    "normalized": round(shuf, 4),
                    "weight": w_shuf_ro,
                    "contribution": round(100.0 * w_shuf_ro * shuf, 2),
                },
                "late_race_top5_changes": {
                    "value": None, "normalized": None, "weight": 0.0, "contribution": 0.0,
                },
            },
            "top10": {
                "winner": t10.get("winner"),
                "pole_driver": t10.get("pole_driver"),
                "pole_won": t10.get("pole_won"),
                "n_classified": t10.get("n_classified"),
            },
        }

    # config toggles: echoed, with warnings when they disagree with what
    # features.py baked into metrics.json (score.py cannot recompute from
    # aggregates)
    fo = cfg.get("final_order", {}) or {}
    pen = bool(fo.get("penalties_in_final_order", True))
    sc = bool(fo.get("sc_changes_in_top10_delta", True))
    if not pen:
        warnings.append(
            "config: penalties_in_final_order=false, but metrics.json top-10 "
            "values were computed with the official final position (penalties "
            "applied) — re-run features.py with that toggle to reflect it here")
    if not sc:
        warnings.append(
            "config: sc_changes_in_top10_delta=false, but the grid-vs-finish "
            "top-10 delta inherently includes SC/VSC-created changes — "
            "features.py must recompute to exclude them")

    meta = {
        "generated_by": "score.py",
        "source": "data/metrics.json",
        "weights": {
            "clean_overtakes_per_lap": w_clean,
            "top10_inversion_ratio": w_inv,
            "top10_shuffle": w_shuf,
            "late_race_top5_changes": w_late,
        },
        "results_only_rescaled_weights": {
            "top10_inversion_ratio": round(w_inv_ro, 6),
            "top10_shuffle": round(w_shuf_ro, 6),
        },
        "normalization": {
            "clean_overtakes_per_lap": (
                f"min-max over {len(cl_norm)} full-data races (range {cl_lo:.4f} - {cl_hi:.4f})"),
            "late_race_top5_changes": (
                f"min-max over {len(lt_norm)} full-data races (range {lt_lo} - {lt_hi})"),
            "top10_inversion_ratio": f"top-10 inversions / {MAX_TOP10_INV} (spec)",
            "top10_shuffle": "pairs_flipped = inversions / max pairs among classified top-10",
        },
        "toggles": {
            "penalties_in_final_order": pen,
            "sc_changes_in_top10_delta": sc,
            "note": ("top-10 values in metrics.json were computed by features.py "
                     "with the official final position (penalties applied) and "
                     "SC/VSC-created changes included in the grid-vs-finish "
                     "delta; score.py reads these toggles for reporting only"),
        },
        "counts": {"total": len(metrics), "full_data": len(full), "results_only": len(ro)},
        "warnings": warnings,
    }
    return {"meta": meta, "races": races}


# ---------------------------------------------------------------------------
# output
# ---------------------------------------------------------------------------

def render_rank(payload: dict, console: Optional[Console] = None) -> None:
    """Print the ranked table (all races, desc; results-only flagged)."""
    console = console or Console()
    meta = payload["meta"]
    w = meta["weights"]
    t = meta["toggles"]
    console.print(
        f"[bold]Monaco GPs ranked by interest score[/] — {meta['counts']['total']} races "
        f"({meta['counts']['full_data']} full-data, {meta['counts']['results_only']} results-only)")
    console.print(
        f"weights (config.yaml): clean/lap {w['clean_overtakes_per_lap']:.2f} · "
        f"top-10 inv {w['top10_inversion_ratio']:.2f} · shuffle {w['top10_shuffle']:.2f} · "
        f"late top-5 {w['late_race_top5_changes']:.2f}")
    pen_state = "on" if t["penalties_in_final_order"] else "off"
    sc_state = "on" if t["sc_changes_in_top10_delta"] else "off"
    console.print(
        f"toggles: penalties in final order ({pen_state}) · "
        f"SC changes in top-10 delta ({sc_state})")
    console.print(
        f"normalization: {meta['normalization']['clean_overtakes_per_lap']}; "
        f"{meta['normalization']['late_race_top5_changes']}; "
        f"{meta['normalization']['top10_inversion_ratio']}")
    console.print(
        "[yellow]results-only rows (⚑) are scored from order-change components only "
        "and are not comparable to full-data scores[/]")
    for warning in meta["warnings"]:
        console.print(f"[red]warning: {warning}[/]")

    table = Table(box=box.SIMPLE_HEAVY, pad_edge=False)
    table.add_column("#", justify="right", no_wrap=True)
    table.add_column("year", no_wrap=True)
    table.add_column("score", justify="right")
    table.add_column("mode")
    table.add_column("clean/lap", justify="right")
    table.add_column("top-10 inv", justify="right")
    table.add_column("shuffle", justify="right")
    table.add_column("late top-5", justify="right")

    ranked = sorted(payload["races"].values(), key=lambda r: (-r["score"], r["year"]))
    for i, r in enumerate(ranked, 1):
        c = r["components"]
        cpl = c["clean_overtakes_per_lap"]["value"]
        late = c["late_race_top5_changes"]["value"]
        inv = c["top10_inversion_ratio"]
        if r["mode"] == RESULTS_ONLY:
            style = "yellow"
            mode = "[bold yellow]results-only ⚑[/bold yellow]"
        else:
            style = ""
            mode = "full-data"
        table.add_row(
            str(i),
            str(r["year"]),
            f"{r['score']:.1f}",
            mode,
            f"{cpl:.2f}" if cpl is not None else "—",
            f"{inv['inversions']}/{inv['max_inversions']}",
            f"{c['top10_shuffle']['pairs_flipped']:.2f}",
            str(late) if late is not None else "—",
            style=style,
        )
    console.print(table)


def write_json(payload: dict, path: Path = SCORES_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> dict:
    ap = argparse.ArgumentParser(
        description="Score Monaco GPs (0-100) from data/metrics.json; "
                    "weights and toggles from config.yaml.")
    ap.add_argument("--rank", action="store_true",
                    help="print the rich ranked table (default with no flags)")
    ap.add_argument("--json", dest="json_out", action="store_true",
                    help="write data/scores.json (default with no flags)")
    ap.add_argument("--config", default=str(CONFIG_PATH), help="config.yaml path")
    ap.add_argument("--metrics", default=str(METRICS_PATH), help="metrics.json path")
    ap.add_argument("--out", default=str(SCORES_PATH), help="scores.json output path")
    a = ap.parse_args(argv)

    if not a.rank and not a.json_out:
        a.rank = a.json_out = True

    cfg = load_config(Path(a.config))
    metrics = load_metrics(Path(a.metrics))
    payload = score_races(metrics, cfg)

    if a.json_out:
        write_json(payload, Path(a.out))
        print(f"wrote {a.out}")
    if a.rank:
        render_rank(payload)
    return payload


if __name__ == "__main__":
    main()
