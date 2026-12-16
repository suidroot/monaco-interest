#!/usr/bin/env python3
"""Human-readable reports for the Monaco "interesting race" project.

Report layer over data/metrics.json, data/scores.json and
data/overtakes/{year}.json (written by features.py / score.py).

Usage:
  report.py --rank           rich terminal table: every season with score,
                             component contributions and mode flag
  report.py <year>           per-race detail:
                               * headline: score + component breakdown + mode
                                 (full-data vs results-only)
                               * grid -> finish table for the top-10 grid
                                 starters (start pos, finish pos, delta, DNF
                                 status when they did not finish)
                               * overtake timeline chart -> reports/{year}.png:
                                 track position (y, inverted) vs lap (x), one
                                 line per driver, pit-lap markers, SC/VSC
                                 windows shaded (TracingInsights safety_cars /
                                 virtual_safety_cars, the same windows
                                 features.py uses for SC exclusion), and the
                                 top-N clean position changes as markers
                               * "biggest moments": top-N overtake events from
                                 the event log with context (who passed whom,
                                 lap, pit/SC/retirement flags)
                               * coverage note when data is sparse (pre-2003
                                 and any low-coverage lap feed)
  report.py --all [--html]   every season: charts for all lap-data years,
                             compact per-year lines, final summary (all PNGs
                             + degenerate-chart handling); --html additionally
                             writes one static HTML page per season
                             (reports/{year}.html + reports/index.html)

Options:
  --reports-dir DIR   PNG/HTML output directory (default: reports/)
  --no-chart          skip PNG generation (terminal output only)
  --moments N         number of biggest moments / notable-overtake markers

Chart input comes from features.load_laps (tracinginsights lap_times
1982-2017, Fast-F1 laps 2018-2026 timing years); results-only years (1950-1981)
have no chart and say so.
"""
from __future__ import annotations

import argparse
import html as html_mod
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd
from rich import box, markup
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

import features
import score as score_mod

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
REPORTS_DIR = HERE / "reports"
OVERTAKES_DIR = DATA / "overtakes"
SCORES_PATH = DATA / "scores.json"

FULL_DATA_TIERS = ("fastf1", "tracinginsights")
RESULTS_ONLY = "results-only"

# chart sparsity thresholds — below any of these the chart is "degenerate"
DEGEN_MIN_ROWS = 100            # total (driver, lap, position) rows
DEGEN_MIN_DRIVERS = 3           # distinct drivers present
DEGEN_MIN_CARS_PER_LAP = 3      # minimum cars present in any single lap

BUCKET_LABEL = {
    "clean": "clean overtake",
    "sc": "SC/VSC-driven",
    "pit": "pit-stop driven",
    "retirement": "retirement-driven",
    "crash": "crash-driven",
}

SC_RE = re.compile(r"^(\d{4})\s+Monaco Grand Prix$")


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

def load_metrics(path: Optional[Path] = None) -> dict:
    with open(path or DATA / "metrics.json") as f:
        return json.load(f)


def load_score_entries() -> Dict[str, dict]:
    """Per-year score entries; reads data/scores.json, falls back to
    recomputing via score.py when the file is missing."""
    if SCORES_PATH.exists():
        with open(SCORES_PATH) as f:
            return json.load(f)["races"]
    return score_mod.score_races(
        score_mod.load_metrics(), score_mod.load_config())["races"]


def load_events(year: int) -> Optional[List[dict]]:
    p = OVERTAKES_DIR / f"{year}.json"
    if not p.exists():
        return None
    with open(p) as f:
        return json.load(f)


def sc_intervals(year: int, max_lap: int) -> List[Tuple[int, int, str]]:
    """(deployed_lap, retreated_lap, kind) windows for the Monaco GP of `year`.

    Same source/features as features._ti_sc_windows (TracingInsights
    safety_cars + virtual_safety_cars, Deployed..Retreated inclusive).
    """
    out: List[Tuple[int, int, str]] = []
    for fname, kind in (("safety_cars", "SC"), ("virtual_safety_cars", "VSC")):
        df = features._ti(fname).copy()
        df["Deployed"] = pd.to_numeric(df["Deployed"], errors="coerce")
        df["Retreated"] = pd.to_numeric(df["Retreated"], errors="coerce")
        for x in df.itertuples():
            m = SC_RE.match(str(x.Race))
            if not m or int(m.group(1)) != year:
                continue
            dep = int(x.Deployed) if pd.notna(x.Deployed) else None
            ret = int(x.Retreated) if pd.notna(x.Retreated) else max_lap
            if dep is None:
                continue
            out.append((dep, ret, kind))
    out.sort()
    return out


def short_name(full: str) -> str:
    """'Juan Pablo Montoya' -> 'J. Montoya'; single tokens unchanged."""
    parts = str(full).split()
    if len(parts) >= 2:
        return parts[0][0] + ". " + parts[-1]
    return str(full)


# ---------------------------------------------------------------------------
# per-race context (pure, testable)
# ---------------------------------------------------------------------------

@dataclass
class RaceReport:
    year: int
    metrics: dict
    score: dict
    grid_rows: List[dict] = field(default_factory=list)     # top-10 grid starters
    outsiders: List[dict] = field(default_factory=list)     # top-10 finishers from outside top-10 grid
    chart: Optional[dict] = None                            # {"path","degenerate","n_drivers","note"}
    moments: List[dict] = field(default_factory=list)
    moments_note: Optional[str] = None
    coverage_lines: List[str] = field(default_factory=list)


def grid_finish_rows(year: int) -> Tuple[List[dict], List[dict]]:
    """(top-10 grid starters with outcome, top-10 finishers who started
    outside the top-10 grid)."""
    results, _scheduled = features.load_results(year)
    starters = sorted((r for r in results if r.grid), key=lambda r: r.grid)
    rows = []
    for r in starters[:10]:
        delta = None
        if r.classified and r.finish is not None:
            delta = r.finish - r.grid
        rows.append({
            "driver": r.name,
            "grid": r.grid,
            "finish": r.finish if r.classified else None,
            "classified": r.classified,
            "delta": delta,
            "status": r.status if not r.classified else None,
        })
    fin = sorted((r for r in results if r.classified and r.finish is not None),
                 key=lambda r: r.finish)
    outsiders = [
        {"driver": r.name, "grid": r.grid, "finish": r.finish}
        for r in fin[:10] if r.grid is None or r.grid > 10
    ]
    return rows, outsiders


def top_moments(events: List[dict], n: int = 10) -> List[dict]:
    """Top-N most notable events. Gains (actual passes) rank before drops:
    biggest gain first, then clean overtakes ahead of incident-driven ones
    at equal size, then earlier laps; drops (pit-window losses etc.) follow,
    biggest first, same secondary keys."""
    def key(e):
        p1, p2 = e.get("a_from"), e.get("a_to")
        if p1 is None or p2 is None:
            return (1, 0, 0, 9, e.get("lap", 0))
        delta = abs(p2 - p1)
        is_loss = 1 if p2 > p1 else 0
        order = {"clean": 0, "sc": 1, "pit": 2, "retirement": 3}
        return (is_loss, -delta, order.get(e.get("bucket"), 4), e.get("lap", 0))
    return sorted(events, key=key)[:n]


def moment_phrase(e: dict) -> str:
    """'gained 2' / 'lost 3' / 'held position' for an event."""
    p1, p2 = e.get("a_from"), e.get("a_to")
    if p1 is None or p2 is None:
        return ""
    if p2 < p1:
        return f"gained {p1 - p2}"
    if p2 > p1:
        return f"lost {p2 - p1}"
    return "held position"


def moment_context(e: dict) -> str:
    """Human-readable context tags for an overtake event."""
    tags = []
    c = e.get("context", {})
    if c.get("pit"):
        tags.append("PIT")
    if c.get("sc"):
        tags.append("SC")
    if c.get("retirement"):
        tags.append("RET")
    base = BUCKET_LABEL.get(e.get("bucket"), e.get("bucket", "unknown"))
    return f"{base}" + (f" ({', '.join(tags)})" if tags else "")


def coverage_lines(metrics: dict) -> List[str]:
    """Coverage notes; non-empty whenever data is sparse or absent."""
    cov = metrics.get("coverage", {}) or {}
    out: List[str] = []
    if metrics.get("tier") == RESULTS_ONLY:
        out.append(
            "results-only: no lap-level position data for this year — "
            "order-change metrics from grid vs finish only")
    else:
        lp, ls = cov.get("laps_present"), cov.get("laps_scheduled")
        if lp is not None and ls is not None and lp < ls:
            out.append(f"lap data covers {lp} of {ls} laps run")
        cmin, cmax, cmean = cov.get("cars_min"), cov.get("cars_max"), cov.get("cars_mean")
        if cmin is not None:
            out.append(f"cars per lap: {cmin}–{cmax} (mean {cmean})")
        if cov.get("sparse"):
            out.append("sparse feed — chart/figures carry a sparsity caveat")
        pa = cov.get("pct_accurate")
        if pa is not None:
            out.append(f"lap feed accuracy: {pa * 100:.0f}%")
        out.extend(n for n in (cov.get("notes") or []) if n not in out)
    return out


def chart_diagnosis(rows: List[Tuple[str, int, int]]) -> List[str]:
    """Sparsity issues for a lap feed; empty list = healthy chart."""
    issues: List[str] = []
    if not rows:
        return ["no lap-position rows"]
    n_drivers = len({d for d, _, _ in rows})
    per_lap = Counter(lap for _, lap, _ in rows)
    min_cars = min(per_lap.values())
    if len(rows) < DEGEN_MIN_ROWS:
        issues.append(f"only {len(rows)} lap-position rows")
    if n_drivers < DEGEN_MIN_DRIVERS:
        issues.append(f"only {n_drivers} drivers present")
    if min_cars < DEGEN_MIN_CARS_PER_LAP:
        issues.append(f"min {min_cars} cars in a lap")
    return issues


def build_race_report(year: int, make_chart: bool = True,
                      reports_dir: Path = REPORTS_DIR,
                      moments_n: int = 10,
                      score_entries: Optional[Dict[str, dict]] = None,
                      ) -> RaceReport:
    """Assemble everything for one year (terminal + HTML share this)."""
    metrics = load_metrics()
    if str(year) not in metrics:
        raise ValueError(f"no Monaco GP data for {year} in metrics.json")
    m = metrics[str(year)]
    se = score_entries if score_entries is not None else load_score_entries()
    score_entry = se.get(str(year), {})

    rep = RaceReport(year=year, metrics=m, score=score_entry,
                     coverage_lines=coverage_lines(m))
    rep.grid_rows, rep.outsiders = grid_finish_rows(year)

    events = load_events(year)
    if events is None:
        if m["tier"] == RESULTS_ONLY:
            rep.moments_note = ("no overtake event log for this year "
                                "(results-only: no lap-level data)")
        else:
            rep.moments_note = "no overtake event log found"
    else:
        rep.moments = top_moments(events, moments_n)

    if m["tier"] == RESULTS_ONLY:
        rep.chart = {"path": None, "degenerate": [],
                     "note": "no lap data (results-only year) — chart not generated"}
    elif make_chart:
        rep.chart = render_chart(year, reports_dir, events or [], moments_n)
    # else: --no-chart, rep.chart stays None

    return rep


# ---------------------------------------------------------------------------
# chart
# ---------------------------------------------------------------------------

def render_chart(year: int, reports_dir: Path,
                 events: List[dict], top_n: int = 10) -> dict:
    """Draw the overtake-timeline PNG for one lap-data year.

    Returns {"path": Path|None, "degenerate": [str], "n_drivers": int, "note": str|None}.
    Degenerate feeds are still rendered (when any rows exist) and flagged;
    an empty feed skips the PNG.
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch

    ld = features.load_laps(year)
    if ld is None or not ld.rows:
        return {"path": None, "degenerate": ["no lap-position rows"],
                "n_drivers": 0, "note": "no lap data — chart skipped"}

    by_driver: Dict[str, List[Tuple[int, int]]] = {}
    for d, lap, pos in ld.rows:
        by_driver.setdefault(d, []).append((lap, pos))
    for d in by_driver:
        by_driver[d].sort()

    degenerate = chart_diagnosis(ld.rows)
    n_drivers = len(by_driver)
    max_pos = max(pos for _, _, pos in ld.rows)
    max_lap = ld.max_lap

    palette = plt.get_cmap("tab20") if n_drivers <= 20 else plt.get_cmap("hsv")
    colors = {d: palette(i / max(1, n_drivers - 1)) for i, d in enumerate(sorted(by_driver))}

    fig, ax = plt.subplots(figsize=(13, 8), dpi=150)

    # one line per driver
    driver_handles = []
    for d, seq in sorted(by_driver.items()):
        xs = [p[0] for p in seq]
        ys = [p[1] for p in seq]
        (line,) = ax.plot(xs, ys, lw=1.3, color=colors[d], alpha=0.9,
                          label=ld.names.get(d, d))
        driver_handles.append(line)

    # pit-lap markers (on the driver's recorded position that lap)
    for d, seq in by_driver.items():
        pits = ld.pit_laps.get(d, set())
        px = [lap for lap, _ in seq if lap in pits]
        py = [pos for lap, pos in seq if lap in pits]
        if px:
            ax.plot(px, py, marker="v", ms=6, ls="none", color="#222222",
                    zorder=4, alpha=0.85)

    # SC / VSC shaded windows (TracingInsights deployment windows)
    sc_ints = sc_intervals(year, max_lap)
    band_handles = []
    for dep, ret, kind in sc_ints:
        color = "#ff7043" if kind == "SC" else "#ffd54f"
        ax.axvspan(dep - 0.5, ret + 0.5, color=color, alpha=0.28, zorder=0)
        band_handles.append(Patch(facecolor=color, alpha=0.28,
                                  label=f"{kind} laps {dep}–{ret}"))

    # top-N clean position changes as markers
    notable = [e for e in events if e.get("bucket") == "clean"]
    notable = top_moments(notable, top_n)
    for i, e in enumerate(notable):
        ax.plot([e["lap"]], [e["a_to"]], marker="*", ms=15, color="#d32f2f",
                mec="black", ls="none", zorder=6)
        dy = 5 if i % 2 == 0 else -13  # alternate offsets to reduce collisions
        ax.annotate(short_name(e["a_driver"]), (e["lap"], e["a_to"]),
                    textcoords="offset points", xytext=(7, dy),
                    fontsize=7, color="#d32f2f")

    # axes
    ax.invert_yaxis()
    ax.set_ylim(max_pos + 1.5, 0.2)
    ax.set_yticks(range(1, max_pos + 1))
    ax.set_xlim(0.5, max_lap + 0.5)
    ax.set_xlabel("Lap")
    ax.set_ylabel("Track position (1 = leader)")
    ax.grid(True, alpha=0.3)

    title = f"Monaco Grand Prix {year} — overtake timeline"
    if degenerate:
        title += f"   [sparse: {'; '.join(degenerate)}]"
    ax.set_title(title, fontsize=13)

    legend2 = [Line2D([0], [0], marker="v", color="none", markerfacecolor="#222222",
                      markeredgecolor="#222222", ms=7, label="pit lap")]
    if notable:
        legend2.append(Line2D([0], [0], marker="*", color="none",
                              markerfacecolor="#d32f2f", markeredgecolor="black",
                              ms=12, label="notable overtake (clean)"))
    legend2.extend(band_handles)
    ax.legend(handles=legend2, loc="lower center", bbox_to_anchor=(0.5, -0.14),
              ncol=max(1, len(legend2)), fontsize=8, frameon=False)
    # second legend: the driver lines (first legend call wins the default
    # 'legend' slot, so add this one explicitly)
    ax.legend(handles=driver_handles, loc="center left",
              bbox_to_anchor=(1.005, 0.5), fontsize=7, frameon=False,
              borderaxespad=0)

    reports_dir.mkdir(parents=True, exist_ok=True)
    out_path = reports_dir / f"{year}.png"
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)

    note = f"sparse data: {'; '.join(degenerate)}" if degenerate else None
    return {"path": out_path, "degenerate": degenerate,
            "n_drivers": n_drivers, "note": note}


# ---------------------------------------------------------------------------
# terminal rendering
# ---------------------------------------------------------------------------

def render_rank(console: Console, metrics: dict, cfg: dict) -> None:
    payload = score_mod.score_races(metrics, cfg)
    meta = payload["meta"]
    w = meta["weights"]
    console.print(
        f"[bold]Monaco GPs — interest score by season[/] "
        f"({meta['counts']['total']} races: {meta['counts']['full_data']} full-data, "
        f"{meta['counts']['results_only']} results-only)")
    w_late = w["late_race_top5_changes"]
    console.print(
        f"weights (config.yaml): clean/lap {w['clean_overtakes_per_lap']:.2f} · "
        f"top-10 inv {w['top10_inversion_ratio']:.2f} · "
        f"shuffle {w['top10_shuffle']:.2f} · "
        f"late top-5 {w_late:.2f}")
    console.print("[yellow]results-only rows (⚑) are order-change-only scores and "
                  "are not comparable to full-data scores[/]")

    t = Table(box=box.SIMPLE_HEAVY, pad_edge=False)
    t.add_column("#", justify="right", no_wrap=True)
    t.add_column("year", no_wrap=True)
    t.add_column("score", justify="right")
    t.add_column("mode")
    t.add_column("clean/lap", justify="right")
    t.add_column("top-10 inv", justify="right")
    t.add_column("shuffle", justify="right")
    t.add_column("late top-5", justify="right")
    t.add_column("winner")

    ranked = sorted(payload["races"].values(), key=lambda r: (-r["score"], r["year"]))
    for i, r in enumerate(ranked, 1):
        c = r["components"]
        cpl = c["clean_overtakes_per_lap"]["value"]
        late = c["late_race_top5_changes"]["value"]
        inv = c["top10_inversion_ratio"]
        if r["mode"] == RESULTS_ONLY:
            style, mode = "yellow", "[bold yellow]results-only ⚑[/bold yellow]"
        else:
            style, mode = "", "full-data"
        t.add_row(
            str(i), str(r["year"]), f"{r['score']:.1f}", mode,
            f"{cpl:.2f}" if cpl is not None else "—",
            f"{inv['inversions']}/{inv['max_inversions']}",
            f"{c['top10_shuffle']['pairs_flipped']:.2f}",
            str(late) if late is not None else "—",
            markup.escape(str(r["top10"].get("winner") or "—")),
            style=style,
        )
    console.print(t)


def render_year_console(rep: RaceReport, console: Console) -> None:
    m, s = rep.metrics, rep.score
    tier = m["tier"]
    score_txt = f"[bold]{s.get('score', float('nan')):.1f}[/bold] / 100" if s.get("score") is not None else "—"
    mode = ("[bold]full-data[/] (tier: " + tier + ")" if tier in FULL_DATA_TIERS
            else "[bold yellow]results-only ⚑[/bold yellow] (no lap-level data)")

    lines = [f"score: {score_txt}    mode: {mode}"]
    t10 = m["metrics"]["top10"]
    lines.append(f"winner: {t10.get('winner')}   pole: {t10.get('pole_driver')} "
                 f"({'pole won' if t10.get('pole_won') else 'pole not won'})")
    console.print(Panel("\n".join(lines),
                        title=f"[bold]Monaco Grand Prix {rep.year}[/]", expand=False))

    comps = s.get("components")
    if comps:
        ct = Table(box=box.SIMPLE, pad_edge=False, title="score components")
        ct.add_column("component")
        ct.add_column("value", justify="right")
        ct.add_column("normalized", justify="right")
        ct.add_column("weight", justify="right")
        ct.add_column("points", justify="right")
        labels = {
            "clean_overtakes_per_lap": "clean overtakes / lap",
            "top10_inversion_ratio": "top-10 inversions",
            "top10_shuffle": "top-10 shuffle",
            "late_race_top5_changes": "late top-5 changes",
        }
        for key, label in labels.items():
            c = comps[key]
            val = c.get("value")
            if key == "top10_inversion_ratio":
                val = f"{c.get('inversions')}/{c.get('max_inversions')}"
            elif key == "top10_shuffle":
                val = c.get("pairs_flipped")
            if isinstance(val, float):
                val_txt = f"{val:.4f}"
            else:
                val_txt = str(val) if val is not None else "—"
            norm = c.get("normalized")
            norm_txt = f"{norm:.3f}" if norm is not None else "—"
            ct.add_row(label, val_txt, norm_txt,
                       f"{c.get('weight', 0):.2f}", f"{c.get('contribution', 0):.1f}")
        console.print(ct)

    # grid -> finish
    gt = Table(box=box.SIMPLE_HEAVY, title="Grid → finish (top-10 starters)",
               pad_edge=False)
    gt.add_column("grid", justify="right")
    gt.add_column("driver")
    gt.add_column("finish", justify="right")
    gt.add_column("Δ", justify="right")
    gt.add_column("status")
    for r in rep.grid_rows:
        if r["classified"]:
            status, style = "—", ""
        else:
            status, style = f"DNF: {r['status']}" if r["status"] else "DNF", "red"
        delta = r["delta"]
        d_txt = "—" if delta is None else (f"{delta:+d}" if delta else "0")
        gt.add_row(
            str(r["grid"]),
            markup.escape(r["driver"]),
            str(r["finish"]) if r["classified"] else "DNF",
            d_txt,
            markup.escape(status),
            style=style,
        )
    console.print(gt)
    for o in rep.outsiders:
        console.print(
            f"[dim]from outside the top-10 grid: {markup.escape(o['driver'])} "
            f"started P{o['grid']} → finished P{o['finish']}[/dim]")

    # chart status
    if rep.chart is None:
        console.print("[yellow]overtake timeline: not generated (--no-chart)[/]")
    else:
        ch = rep.chart
        if ch.get("path"):
            extra = f"  [yellow]({ch['note']})[/yellow]" if ch.get("note") else ""
            console.print(f"overtake timeline: [green]{ch['path']}[/] "
                          f"({ch['n_drivers']} drivers){extra}")
        else:
            console.print(f"[yellow]overtake timeline: {ch.get('note') or ch.get('degenerate') or 'not generated'}[/]")

    # biggest moments
    if rep.moments:
        console.print(f"\n[bold]Biggest moments[/] (top {len(rep.moments)} from "
                      f"{len_rep_moments(rep)} events):")
        for i, e in enumerate(rep.moments, 1):
            a, b = e["a_driver"], e.get("b_driver") or "—"
            gained = (e["a_to"] or 0) < (e["a_from"] or 0)
            passed = f"passed {markup.escape(b)}" if gained else f"was passed by {markup.escape(b)}"
            console.print(
                f" {i:>2}. lap {e['lap']:<3d} {markup.escape(a)} "
                f"P{e['a_from']}→P{e['a_to']} ({moment_phrase(e)}) "
                f"[dim]{passed}[/dim] — {moment_context(e)}")
    else:
        console.print(f"\n[bold]Biggest moments:[/] [yellow]{rep.moments_note}[/]")

    # coverage
    if rep.coverage_lines:
        console.print("\n[bold]Coverage:[/]")
        for line in rep.coverage_lines:
            console.print(f" • {line}")


def len_rep_moments(rep: RaceReport) -> int:
    events = load_events(rep.year)
    return len(events) if events else 0


# ---------------------------------------------------------------------------
# HTML rendering (stretch)
# ---------------------------------------------------------------------------

HTML_CSS = """
body { font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; margin: 2rem auto;
       max-width: 1000px; padding: 0 1rem; color: #1a1a2e; line-height: 1.45; }
h1 { border-bottom: 3px solid #e11d48; padding-bottom: .3rem; }
.score { font-size: 1.4rem; font-weight: 700; }
.mode-ro { color: #b45309; font-weight: 600; }
table { border-collapse: collapse; margin: 1rem 0; width: 100%; }
th, td { border: 1px solid #d5d5e0; padding: .35rem .6rem; text-align: left; }
th { background: #f1f1f7; }
td.num, th.num { text-align: right; }
.coverage { background: #fff8e6; border-left: 4px solid #eab308; padding: .5rem .8rem; }
.chart img { max-width: 100%; border: 1px solid #d5d5e0; }
a { color: #e11d48; text-decoration: none; }
ol li { margin: .25rem 0; }
"""


def render_html_page(rep: RaceReport, reports_dir: Path) -> Path:
    m, s = rep.metrics, rep.score
    tier = m["tier"]
    t10 = m["metrics"]["top10"]
    esc = html_mod.escape
    parts: List[str] = []
    parts.append("<!doctype html><html><head><meta charset='utf-8'>")
    parts.append(f"<title>Monaco Grand Prix {rep.year}</title>")
    parts.append(f"<style>{HTML_CSS}</style></head><body>")
    parts.append(f"<p><a href='index.html'>← all seasons</a></p>")
    parts.append(f"<h1>Monaco Grand Prix {rep.year}</h1>")
    score_txt = f"{s.get('score'):.1f} / 100" if s.get("score") is not None else "—"
    if tier in FULL_DATA_TIERS:
        mode = f"full-data (tier: {esc(tier)})"
    else:
        mode = "<span class='mode-ro'>results-only ⚑ (no lap-level data)</span>"
    parts.append(f"<p class='score'>{esc(score_txt)} interest</p>")
    parts.append(f"<p>{mode} — winner {esc(str(t10.get('winner')))}, "
                 f"pole {esc(str(t10.get('pole_driver')))} "
                 f"({'pole won' if t10.get('pole_won') else 'pole not won'})</p>")

    comps = s.get("components")
    if comps:
        parts.append("<h2>Score components</h2><table><tr><th>component</th>"
                     "<th class='num'>value</th><th class='num'>normalized</th>"
                     "<th class='num'>weight</th><th class='num'>points</th></tr>")
        for key, label in (("clean_overtakes_per_lap", "clean overtakes / lap"),
                           ("top10_inversion_ratio", "top-10 inversions"),
                           ("top10_shuffle", "top-10 shuffle"),
                           ("late_race_top5_changes", "late top-5 changes")):
            c = comps[key]
            val = c.get("value")
            if key == "top10_inversion_ratio":
                val = f"{c.get('inversions')}/{c.get('max_inversions')}"
            elif key == "top10_shuffle":
                val = c.get("pairs_flipped")
            if isinstance(val, float):
                val_txt = f"{val:.4f}"
            else:
                val_txt = esc(str(val)) if val is not None else "—"
            norm = c.get("normalized")
            norm_txt = f"{norm:.3f}" if norm is not None else "—"
            parts.append(
                f"<tr><td>{label}</td><td class='num'>{val_txt}</td>"
                f"<td class='num'>{norm_txt}</td>"
                f"<td class='num'>{c.get('weight', 0):.2f}</td>"
                f"<td class='num'>{c.get('contribution', 0):.1f}</td></tr>")
        parts.append("</table>")

    parts.append("<h2>Grid → finish (top-10 starters)</h2>"
                 "<table><tr><th>grid</th><th>driver</th><th class='num'>finish</th>"
                 "<th class='num'>Δ</th><th>status</th></tr>")
    for r in rep.grid_rows:
        if r["classified"]:
            status = "—"
        else:
            status = f"DNF: {esc(r['status'])}" if r["status"] else "DNF"
        finish = str(r["finish"]) if r["classified"] else "DNF"
        delta = "—" if r["delta"] is None else (f"{r['delta']:+d}" if r["delta"] else "0")
        parts.append(f"<tr><td>{r['grid']}</td><td>{esc(r['driver'])}</td>"
                     f"<td class='num'>{finish}</td><td class='num'>{delta}</td>"
                     f"<td>{status}</td></tr>")
    parts.append("</table>")
    for o in rep.outsiders:
        parts.append(f"<p>from outside the top-10 grid: {esc(o['driver'])} "
                     f"started P{o['grid']} → finished P{o['finish']}</p>")

    ch = rep.chart
    png = ch.get("path") if ch else None
    if png and Path(png).exists():
        parts.append(f"<h2>Overtake timeline</h2><div class='chart'>"
                     f"<img src='{rep.year}.png' alt='overtake timeline {rep.year}'>"
                     f"</div>")
        if ch.get("note"):
            parts.append(f"<p class='coverage'>{esc(ch['note'])}</p>")
    elif tier in FULL_DATA_TIERS and ch is None:
        parts.append("<p class='coverage'>chart not generated (--no-chart)</p>")
    else:
        note = (ch or {}).get("note") or "no lap data — chart not generated"
        parts.append(f"<p class='coverage'>{esc(note)}</p>")

    if rep.moments:
        parts.append("<h2>Biggest moments</h2><ol>")
        for e in rep.moments:
            b = esc(e.get("b_driver") or "—")
            gained = (e.get("a_to") or 0) < (e.get("a_from") or 0)
            passed = f"passed {b}" if gained else f"was passed by {b}"
            parts.append(
                f"<li>lap {e['lap']}: {esc(e['a_driver'])} "
                f"P{e['a_from']}→P{e['a_to']} ({esc(moment_phrase(e))}) "
                f"— {passed}; {esc(moment_context(e))}</li>")
        parts.append("</ol>")
    else:
        parts.append(f"<h2>Biggest moments</h2>"
                     f"<p class='coverage'>{esc(rep.moments_note or '—')}</p>")

    if rep.coverage_lines:
        parts.append("<h2>Coverage</h2><div class='coverage'><ul>")
        for line in rep.coverage_lines:
            parts.append(f"<li>{esc(line)}</li>")
        parts.append("</ul></div>")
    parts.append("</body></html>")

    reports_dir.mkdir(parents=True, exist_ok=True)
    out = reports_dir / f"{rep.year}.html"
    out.write_text("\n".join(parts))
    return out


def render_html_index(years: List[RaceReport], reports_dir: Path) -> Path:
    esc = html_mod.escape
    parts = [
        "<!doctype html><html><head><meta charset='utf-8'>",
        "<title>Monaco Grand Prix — all seasons</title>",
        f"<style>{HTML_CSS}</style></head><body>",
        "<h1>Monaco Grand Prix — interest by season</h1>",
        "<table><tr><th>year</th><th class='num'>score</th><th>mode</th>"
        "<th>winner</th><th>chart</th></tr>",
    ]
    ranked = sorted(years, key=lambda r: (-((r.score or {}).get("score") or 0), r.year))
    for rep in ranked:
        s = rep.score or {}
        score_txt = f"{s.get('score'):.1f}" if s.get("score") is not None else "—"
        mode = ("full-data" if rep.metrics["tier"] in FULL_DATA_TIERS
                else "<span class='mode-ro'>results-only ⚑</span>")
        winner = esc(str((rep.metrics["metrics"]["top10"].get("winner")) or "—"))
        png = (rep.chart or {}).get("path")
        chart_cell = (f'<a href="{rep.year}.html"><img src="{rep.year}.png" '
                      f'width="160" alt="chart"></a>'
                      if png and Path(png).exists() else "—")
        parts.append(
            f"<tr><td><a href='{rep.year}.html'>{rep.year}</a></td>"
            f"<td class='num'>{score_txt}</td><td>{mode}</td>"
            f"<td>{winner}</td><td>{chart_cell}</td></tr>")
    parts.append("</table></body></html>")
    out = reports_dir / "index.html"
    out.write_text("\n".join(parts))
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> dict:
    ap = argparse.ArgumentParser(
        description="Human-readable reports over metrics.json / scores.json / "
                    "overtakes/{year}.json for every Monaco GP.")
    ap.add_argument("year", nargs="?", type=int,
                    help="year for the per-race detail view")
    ap.add_argument("--rank", action="store_true",
                    help="rich terminal table of all seasons")
    ap.add_argument("--all", dest="all_years", action="store_true",
                    help="run the per-race view for every season")
    ap.add_argument("--html", action="store_true",
                    help="with --all: also write one static HTML page per season")
    ap.add_argument("--reports-dir", default=str(REPORTS_DIR),
                    help="PNG/HTML output directory (default: reports/)")
    ap.add_argument("--no-chart", action="store_true",
                    help="skip PNG generation")
    ap.add_argument("--moments", type=int, default=10,
                    help="number of biggest moments / notable overtake markers")
    a = ap.parse_args(argv)

    reports_dir = Path(a.reports_dir)
    console = Console()

    if a.rank:
        render_rank(console, load_metrics(), score_mod.load_config())
        return {"ranked": True}

    if a.year or a.all_years:
        score_entries = load_score_entries()
        years = [a.year] if a.year else features.all_years()
        reports: List[RaceReport] = []
        for year in years:
            rep = build_race_report(year, make_chart=not a.no_chart,
                                    reports_dir=reports_dir,
                                    moments_n=a.moments,
                                    score_entries=score_entries)
            if a.year:
                render_year_console(rep, console)
            else:
                s = (rep.score or {}).get("score")
                ch = rep.chart or {}
                if ch.get("path"):
                    extra = f" [yellow]({ch['note']})[/yellow]" if ch.get("note") else ""
                    chart_txt = f"chart {ch['path'].name}{extra}"
                elif ch.get("note"):
                    chart_txt = f"no chart: {ch['note']}"
                else:
                    chart_txt = "no chart"
                score_txt = f"{s:.1f}" if s is not None else "  —  "
                console.print(
                    f"{year}  score={score_txt}  {rep.metrics['tier']:<15}  {chart_txt}")
            reports.append(rep)

        if a.all_years:
            _summary_all(reports, reports_dir, console, html_out=a.html)
        return {"years": [r.year for r in reports]}

    # no flags: default to the rank table
    render_rank(console, load_metrics(), score_mod.load_config())
    return {"ranked": True}


def _summary_all(reports: List[RaceReport], reports_dir: Path,
                 console: Console, html_out: bool = False) -> None:
    pngs = [Path(r.chart["path"]) for r in reports
            if (r.chart or {}).get("path") and Path(r.chart["path"]).exists()]
    degenerate = [(r.year, r.chart["degenerate"]) for r in reports
                  if (r.chart or {}).get("degenerate")]
    no_chart = [(r.year, (r.chart or {}).get("note", "skipped")) for r in reports
                if not (r.chart or {}).get("path")]

    if html_out:
        for r in reports:
            render_html_page(r, reports_dir)
        index = render_html_index(reports, reports_dir)
        console.print(f"\n[bold]HTML:[/] {len(reports)} season pages under "
                      f"{reports_dir}/ + index at {index}")

    console.print(f"\n[bold]Summary — {len(reports)} seasons, "
                  f"{len(pngs)} PNGs generated[/]")
    t = Table(box=box.SIMPLE_HEAVY, pad_edge=False, title="PNGs")
    t.add_column("file", no_wrap=True)
    t.add_column("size", justify="right")
    for p in pngs:
        t.add_row(str(p), f"{p.stat().st_size / 1024:.0f} KB")
    console.print(t)

    if degenerate:
        console.print("\n[yellow][bold]Degenerate charts[/bold] (rendered with a sparsity "
                      "warning when any data exists):[/yellow]")
        for year, issues in degenerate:
            console.print(f" • {year}: {'; '.join(issues)}")
    if no_chart:
        ro = [y for y, n in no_chart if "results-only" in (n or "")]
        other = [(y, n) for y, n in no_chart if "results-only" not in (n or "")]
        parts = []
        if ro:
            parts.append(f"{ro[0]}–{ro[-1]} (results-only: no lap data)")
        parts.extend(f"{y} ({n})" for y, n in other)
        console.print(
            "\n[dim]No chart generated for: " + ", ".join(parts) + "[/dim]")


if __name__ == "__main__":
    main()
