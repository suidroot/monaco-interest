#!/usr/bin/env python3
"""Regulation-era ranking for the Monaco "interesting race" project.

Aggregates per-race interest scores (data/scores.json) and order-change
metrics (data/metrics.json) into F1 technical-regulation eras defined in
config.yaml (`eras:` section), answering "which era had the most interesting
races".

Two rankings are printed:

  A. all-eras (comparable across every era): mean top-10 inversions per race.
     The grid-vs-finish order-change component is available for every race
     (results data back to 1950), so this ranks eras regardless of lap-data
     coverage.
  B. full-data eras: mean interest score, restricted to eras with at least
     `eras.min_full_races` full-data races. Interest scores are only
     comparable among full-data races; thinner eras are flagged "thin" and
     never silently ranked against them.

Usage:
  eras.py             print both rankings
  eras.py --json      also write data/eras.json
  --config/--metrics/--scores/--out  override input/output paths
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean, median
from typing import Dict, List, Optional

from rich import box
from rich.console import Console
from rich.table import Table

from score import load_config, load_metrics

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
METRICS_PATH = DATA / "metrics.json"
CONFIG_PATH = HERE / "config.yaml"
SCORES_PATH = DATA / "scores.json"
ERAS_PATH = DATA / "eras.json"


def load_scores(path: Path = SCORES_PATH) -> dict:
    with open(path) as f:
        return json.load(f)


def era_for_year(year: int, definitions: List[dict]) -> Optional[str]:
    """Return the era name covering `year`, or None if outside all eras."""
    for d in definitions:
        if int(d["from"]) <= year <= int(d["to"]):
            return d["name"]
    return None


def aggregate(metrics: dict, scores: dict, cfg: dict) -> Dict[str, dict]:
    """Per-era aggregates. Keys are era names from config.yaml."""
    defs = cfg["eras"]["definitions"]
    min_full = int(cfg["eras"].get("min_full_races", 3))
    races = scores.get("races", {})
    eras: Dict[str, dict] = {}
    unmapped: List[int] = []
    for ystr, m in metrics.items():
        year = int(ystr)
        name = era_for_year(year, defs)
        if name is None:
            unmapped.append(year)
            continue
        e = eras.setdefault(name, {
            "years": [], "scores": [], "inversions": [], "shuffle": [],
            "clean_per_lap": [], "full": 0, "results_only": 0,
        })
        s = races.get(ystr, {})
        mode = s.get("mode")
        e["years"].append(year)
        top10 = (m.get("metrics") or {}).get("top10") or {}
        if top10.get("inversions") is not None:
            e["inversions"].append(top10["inversions"])
        if top10.get("pairs_flipped") is not None:
            e["shuffle"].append(top10["pairs_flipped"])
        cpl = (m.get("metrics") or {}).get("clean_per_lap")
        if mode == "full-data":
            e["full"] += 1
            if cpl is not None:
                e["clean_per_lap"].append(cpl)
            if s.get("score") is not None:
                e["scores"].append((year, s["score"]))
        else:
            e["results_only"] += 1
    out: Dict[str, dict] = {}
    for name, e in eras.items():
        best = max(e["scores"], key=lambda t: t[1]) if e["scores"] else None
        out[name] = {
            "first_year": min(e["years"]),
            "last_year": max(e["years"]),
            "n_races": len(e["years"]),
            "n_full_data": e["full"],
            "n_results_only": e["results_only"],
            "mean_score_full": round(mean(s for _, s in e["scores"]), 1) if e["scores"] else None,
            "median_score_full": round(median(s for _, s in e["scores"]), 1) if e["scores"] else None,
            "mean_top10_inversions": round(mean(e["inversions"]), 1) if e["inversions"] else None,
            "mean_top10_shuffle": round(mean(e["shuffle"]), 3) if e["shuffle"] else None,
            "mean_clean_per_lap": round(mean(e["clean_per_lap"]), 2) if e["clean_per_lap"] else None,
            "best_race": {"year": best[0], "score": best[1]} if best else None,
            "thin": e["full"] < min_full,
        }
    if unmapped:
        out["__unmapped_years__"] = sorted(unmapped)
    return out


def _fmt(v, suffix="", dash="—"):
    return dash if v is None else f"{v}{suffix}"


def render_tables(eras: dict, console: Optional[Console] = None) -> None:
    console = console or Console()
    unmapped = eras.pop("__unmapped_years__", None)
    ranked = {k: v for k, v in eras.items() if not k.startswith("__")}

    # A: all eras by mean top-10 inversions (comparable across all 72 races)
    t = Table(title="Era ranking A — order change (all eras, mean top-10 inversions per race)",
              box=box.SIMPLE_HEAVY, header_style="bold")
    t.add_column("era"); t.add_column("years"); t.add_column("races")
    t.add_column("inv/race", justify="right"); t.add_column("shuffle", justify="right")
    t.add_column("clean/lap", justify="right"); t.add_column("score (full)", justify="right")
    t.add_column("best race"); t.add_column("flag")
    for name, e in sorted(ranked.items(),
                         key=lambda kv: (kv[1]["mean_top10_inversions"] or -1), reverse=True):
        t.add_row(
            name,
            f"{e['first_year']}–{e['last_year']}",
            f"{e['n_races']} ({e['n_full_data']}F/{e['n_results_only']}R)",
            _fmt(e["mean_top10_inversions"]),
            _fmt(e["mean_top10_shuffle"]),
            _fmt(e["mean_clean_per_lap"]),
            _fmt(e["mean_score_full"]),
            (f"{e['best_race']['year']} ({e['best_race']['score']})" if e["best_race"] else "—"),
            "THIN" if e["thin"] else "",
        )
    console.print(t)

    # B: full-data eras by mean interest score
    full = {k: v for k, v in ranked.items() if not v["thin"]}
    t2 = Table(title="Era ranking B — interest score (full-data eras only, mean score)",
               box=box.SIMPLE_HEAVY, header_style="bold")
    t2.add_column("#"); t2.add_column("era"); t2.add_column("full races")
    t2.add_column("mean score", justify="right"); t2.add_column("median", justify="right")
    t2.add_column("inv/race", justify="right"); t2.add_column("best race")
    for i, (name, e) in enumerate(sorted(full.items(),
                                         key=lambda kv: (kv[1]["mean_score_full"] or -1),
                                         reverse=True), 1):
        t2.add_row(
            str(i), name, str(e["n_full_data"]),
            _fmt(e["mean_score_full"]), _fmt(e["median_score_full"]),
            _fmt(e["mean_top10_inversions"]),
            (f"{e['best_race']['year']} ({e['best_race']['score']})" if e["best_race"] else "—"),
        )
    console.print(t2)
    if unmapped:
        console.print(f"[yellow]years outside all eras (excluded): {unmapped}[/yellow]")
    console.print("[dim]THIN = fewer full-data races than eras.min_full_races; "
                  "results-only races (1950–1981) contribute order-change stats only.[/dim]")


def write_json(payload: dict, path: Path = ERAS_PATH) -> None:
    with open(path, "w") as f:
        json.dump(payload, f, indent=1)


def main(argv: Optional[List[str]] = None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=CONFIG_PATH)
    ap.add_argument("--metrics", type=Path, default=METRICS_PATH)
    ap.add_argument("--scores", type=Path, default=SCORES_PATH)
    ap.add_argument("--out", type=Path, default=ERAS_PATH)
    ap.add_argument("--json", action="store_true", help="write data/eras.json")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    metrics = load_metrics(args.metrics)
    scores = load_scores(args.scores)
    eras = aggregate(metrics, scores, cfg)
    render_tables(eras)
    if args.json:
        payload = {
            "meta": {
                "generated_by": "eras.py",
                "sources": [str(args.metrics), str(args.scores)],
                "era_definitions": cfg["eras"]["definitions"],
                "min_full_races": cfg["eras"].get("min_full_races", 3),
            },
            "eras": eras,
        }
        write_json(payload, args.out)
    return eras


if __name__ == "__main__":
    main()
