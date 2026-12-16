#!/usr/bin/env python3
"""Feature extraction for the Monaco "interesting race" project.

Computes, for every Monaco GP in data/availability.csv (1950-2026):

  * raw position changes  - per-lap sum of |delta-position| across cars,
                            skipping the formation lap (transition out of lap 1)
  * clean overtake split  - raw decomposed into clean / pit-driven / SC-driven /
                            retirement-driven (crash-driven = retirement subset
                            where the overtaken car's final status is
                            crash/collision-related)
  * top-10 order change   - Kendall inversions between grid and final order
                            over the top-10 classified finishers (max 45),
                            fraction of pairs flipped, pole->winner preserved
  * late-race activity    - |delta| of top-5-zone changes in the final 10 laps
  * coverage              - laps present vs scheduled, cars per lap, accuracy

Data tiers (see kanban t_8a5f71bf strategy comment):
  fastf1         2018-2019, 2021-2026  lap parquet + results parquet
                 (official timing archive via F1 TV auth; 2020 cancelled;
                 years derived from data/fastf1/*_monaco_laps.parquet on disk)
  tracinginsights 1982-2017          lap_times.csv (+pit_stops/safety_cars)
                 results from fastf1 parquet (2003+) or tracinginsights (1982-2002)
  results-only   1950-1981          F1DB results (grid, finish, status, laps)

Outputs:
  data/metrics.json           {year: {year, tier, metrics, coverage}}
  data/overtakes/{year}.json  event log (tiers with lap data)

Metric rules (per "F1 Data Analysis" note + task spec):
  * A transition is (prev_row -> cur_row) between consecutive recorded laps of a
    driver. The transition out of lap 1 (formation lap) is skipped.
  * sc:        destination lap is inside an SC/VSC window. For BOTH lap tiers the
    windows come from TracingInsights safety_cars/virtual_safety_cars
    (Deployed..Retreated, inclusive). Rationale: the TrackStatus field in
    the lap parquets is unreliable — verified 2026-11-09 on mirror data
    (real 2022 SC laps 31-33 carry no flag) and 2026-12-16 on the official
    archive data (2021 parquets all-green despite the real SC) — so the
    documented deployment windows are the consistent source.
  * pit:       the changed car itself pited in the window (prev_lap < pit_lap
    <= cur_lap) — per spec rule (a), only the pitting car's own position
    changes are excluded; a car gaining slots behind a pitting car keeps
    those changes in "clean".
  * retirement: a car moved up across a driver whose final recorded lap is
    prev_lap (the driver disappeared from the position feed; every car that
    was behind the absent driver is renumbered forward). The rule fires only
    when the absent driver never reappears (final lap == prev_lap), which
    makes plain data gaps safe. A transition is crash-driven when at least
    one such overtaken/absent driver finished with a crash/collision-related
    status.
  * Bucket priority (exclusive split summing to raw): sc > pit > retirement > clean.
  * Crash-DNF attribution maps result rows into the lap tier's driver-id space
    via exact full-name match (for 2003-2020 results carry fastf1
    Abbreviations while laps carry TracingInsights driverIds; the two id
    spaces never overlap, so a direct set-intersection silently yields zero).
  * A driver "present" on a lap = a row with a position. Absence = retired or
    data gap; the retirement rule fires only when the absent driver never
    reappears (final lap == prev_lap), which makes plain data gaps safe.

Run:  python features.py          (writes outputs, prints summary)
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
TI = DATA / "tracinginsights"
FF = DATA / "fastf1"
F1DB = DATA / "f1db"
OVERTAKES_DIR = DATA / "overtakes"

SC_SPEC_STATUSES = {"4", "32", "33"}  # per spec; superseded by TI windows in practice
CRASH_RE = re.compile(r"crash|collision|accident|spun|injur|fire|fatal", re.I)

# Fast-F1 lap years = the lap parquets on disk (fetch.py output). Since the
# 2026-12-16 authenticated re-fetch the official timing archive covers
# 2018-2019 and 2021-2026 (2020 cancelled); availability.csv already maps
# those years to fastf1.
_FASTF1_LAP_YEARS = tuple(sorted(int(p.name.split("_")[0])
                                 for p in FF.glob("*_monaco_laps.parquet")))

# Position-completeness guard for fastf1 lap parquets. The official timing
# archive can serve rows whose Position is missing for cars that RAN the race
# (broken timing feed), which would silently zero order-change metrics. Cars
# that never started (DNS: Laps == 0 in the results parquet, e.g. 2024 Monaco's
# HUL/MAG/OCO/PER) legitimately have no positions and must NOT count against
# coverage — so the denominator is starters, not everyone in the parquets.
# Degraded years fall back to the TracingInsights tier.
POSITION_COVERAGE_MIN = 0.85


def fastf1_laps_healthy(laps: "pd.DataFrame", res: "pd.DataFrame",
                        min_cov: float = POSITION_COVERAGE_MIN):
    """(healthy: bool, detail: str) — Position completeness among starters.

    `res` is the race's results parquet (carries `Laps` completed per driver);
    only drivers with Laps > 0 are expected to have lap positions.
    """
    per_lap = laps.groupby("LapNumber")["Position"].count()
    n_started = int((res["Laps"] > 0).sum()) if "Laps" in res.columns else int(laps["Driver"].nunique())
    if n_started == 0:
        return False, "no starters in results"
    cov = float(per_lap.median()) / n_started
    return cov >= min_cov, f"median {per_lap.median():.0f}/{n_started} starters with Position per lap ({cov:.0%})"


# --------------------------------------------------------------------------
# generic helpers
# --------------------------------------------------------------------------

def is_crash_status(status_text: Optional[str]) -> bool:
    """True when a DNF status text denotes a crash/collision-type retirement."""
    return bool(status_text) and bool(CRASH_RE.search(str(status_text)))


def kendall_inversions(grid_seq: List[int]) -> int:
    """Inversions of grid positions listed in finishing order (max C(n,2)=45 for n=10)."""
    inv = 0
    for i in range(len(grid_seq)):
        gi = grid_seq[i]
        for j in range(i + 1, len(grid_seq)):
            if gi > grid_seq[j]:
                inv += 1
    return inv


# --------------------------------------------------------------------------
# cached static tables
# --------------------------------------------------------------------------

_TI: Dict[str, pd.DataFrame] = {}
_F1DB: Dict[str, pd.DataFrame] = {}


def _ti(name: str) -> pd.DataFrame:
    if name not in _TI:
        _TI[name] = pd.read_csv(TI / f"{name}.csv", keep_default_na=False, na_values=["\\N"])
    return _TI[name]


def _f1db(name: str) -> pd.DataFrame:
    if name not in _F1DB:
        _F1DB[name] = pd.read_csv(F1DB / name, low_memory=False)
    return _F1DB[name]


def monaco_ti_race_id(year: int) -> int:
    races = _ti("races")
    row = races[(races["year"] == year) & (races["name"] == "Monaco Grand Prix")]
    if row.empty:
        raise ValueError(f"no TI Monaco race for {year}")
    return int(row["raceId"].iloc[0])


def f1db_monaco_row(year: int) -> pd.Series:
    races = _f1db("f1db-races.csv")
    row = races[(races["year"] == year) & (races["grandPrixId"] == "monaco")]
    if row.empty:
        raise ValueError(f"no F1DB Monaco race for {year}")
    return row.iloc[0]


def f1db_laps_run(year: int) -> Optional[int]:
    """Actual laps the race ran (authoritative for 'laps_scheduled')."""
    try:
        v = f1db_monaco_row(year)["laps"]
    except ValueError:
        return None
    return int(v) if pd.notna(v) else None


# --------------------------------------------------------------------------
# results (grid / finish / status) per tier
# --------------------------------------------------------------------------

@dataclass
class ResultRow:
    driver: str          # tier-specific id (FF abbreviation / TI driverId / F1DB slug)
    name: str
    grid: Optional[int]
    finish: Optional[int]     # final position, penalties applied (None if unclassified)
    classified: bool
    status: Optional[str]     # status text


def load_results(year: int) -> Tuple[List[ResultRow], Optional[int]]:
    """Returns (result rows, laps the race actually ran)."""
    scheduled = f1db_laps_run(year)
    if year >= 2003:
        p = FF / f"{year}_monaco_results.parquet"
        if not p.exists():
            raise FileNotFoundError(p)
        r = pd.read_parquet(p)
        rows = []
        for x in r.itertuples():
            rows.append(ResultRow(
                driver=str(x.Abbreviation),
                name=str(x.FullName),
                grid=int(x.GridPosition) if pd.notna(x.GridPosition) else None,
                finish=int(x.Position) if pd.notna(x.Position) else None,
                classified=str(x.ClassifiedPosition).isdigit(),
                status=str(x.Status) if pd.notna(x.Status) else None,
            ))
        return rows, scheduled
    if year >= 1982:
        rid = monaco_ti_race_id(year)
        r = _ti("results")
        r = r[r["raceId"] == rid].merge(_ti("status"), on="statusId", how="left")
        drv = _ti("drivers").set_index("driverId")
        rows = []
        for x in r.itertuples():
            name = (str(drv.loc[x.driverId, "forename"]) + " "
                    + str(drv.loc[x.driverId, "surname"])) if x.driverId in drv.index else str(x.driverId)
            rows.append(ResultRow(
                driver=str(x.driverId),
                name=name,
                grid=int(x.grid) if pd.notna(x.grid) else None,
                finish=int(x.position) if pd.notna(x.position) else None,
                classified=str(x.positionText).isdigit(),
                status=str(x.status) if pd.notna(x.status) else None,
            ))
        return rows, scheduled
    # 1950-1981: F1DB
    frow = f1db_monaco_row(year)
    rid = int(frow["id"])
    r = _f1db("f1db-races-race-results.csv")
    r = r[r["raceId"] == rid]
    drv = _f1db("f1db-drivers.csv").set_index("id")
    rows = []
    for x in r.itertuples():
        name = str(drv.loc[x.driverId, "fullName"]) if x.driverId in drv.index else str(x.driverId)
        rows.append(ResultRow(
            driver=str(x.driverId),
            name=name,
            grid=int(x.gridPositionNumber) if pd.notna(x.gridPositionNumber) else None,
            finish=int(x.positionNumber) if pd.notna(x.positionNumber) else None,
            classified=str(x.positionText).isdigit(),
            status=str(x.reasonRetired) if pd.notna(x.reasonRetired) else None,
        ))
    return rows, scheduled


def top10_metrics(results: List[ResultRow]) -> dict:
    """Kendall inversions grid->finish over top-10 classified finishers."""
    fin = sorted((r for r in results if r.classified and r.finish is not None),
                 key=lambda r: r.finish)
    top = fin[:10]
    grids = [r.grid for r in top]
    usable = [(f, g) for f, g in zip((r.finish for r in top), grids) if g is not None]
    grid_seq = [g for _, g in usable]
    inv = kendall_inversions(grid_seq)
    pairs = math.comb(len(grid_seq), 2)
    pole_won = bool(top) and top[0].grid == 1
    return {
        "inversions": inv,
        "max_pairs": pairs,
        "pairs_flipped": round(inv / pairs, 4) if pairs else None,
        "n_classified": len(grid_seq),
        "pole_won": pole_won,
        "winner": top[0].name if top else None,
        "pole_driver": (next((r.name for r in results if r.grid == 1), None)),
    }


# --------------------------------------------------------------------------
# lap data per tier
# --------------------------------------------------------------------------

@dataclass
class LapData:
    year: int
    tier: str
    rows: List[Tuple[str, int, int]]            # (driver, lap, pos), present rows only
    pit_laps: Dict[str, Set[int]]               # driver -> laps with a pit stop
    sc_laps: Set[int]                           # whole laps under SC/VSC
    names: Dict[str, str]
    max_lap: int
    pct_accurate: Optional[float] = None
    notes: List[str] = field(default_factory=list)


def _ti_sc_windows(year: int, max_lap: int) -> Set[int]:
    """Laps inside any SC/VSC window (Deployed..Retreated inclusive)."""
    laps: Set[int] = set()
    for fname in ("safety_cars", "virtual_safety_cars"):
        df = _ti(fname).copy()
        df["Deployed"] = pd.to_numeric(df["Deployed"], errors="coerce")
        df["Retreated"] = pd.to_numeric(df["Retreated"], errors="coerce")
        for x in df.itertuples():
            m = re.match(r"^(\d{4})\s+Monaco Grand Prix$", str(x.Race))
            if not m or int(m.group(1)) != year:
                continue
            dep = int(x.Deployed) if pd.notna(x.Deployed) else None
            ret = int(x.Retreated) if pd.notna(x.Retreated) else max_lap
            if dep is None:
                continue
            laps.update(range(dep, ret + 1))
    return laps


def load_laps(year: int) -> Optional[LapData]:
    """Lap data for the tier that owns this year; None for results-only years."""
    ff_fallback_note: Optional[str] = None
    if year in _FASTF1_LAP_YEARS:
        p = FF / f"{year}_monaco_laps.parquet"
        r = FF / f"{year}_monaco_results.parquet"
        if not (p.exists() and r.exists()):
            raise FileNotFoundError(f"{p} and {r} required for {year}")
        laps = pd.read_parquet(p)
        res = pd.read_parquet(r)
        healthy, detail = fastf1_laps_healthy(laps, res)
        if healthy:
            names = {str(a): str(f) for a, f in zip(res["Abbreviation"], res["FullName"])}
            rows, pit = [], {}
            sc_track = set()
            for x in laps.itertuples():
                if pd.isna(x.Position):
                    continue  # FastF1Generated stub / missing -> absent
                d, lap, pos = str(x.Driver), int(x.LapNumber), int(x.Position)
                rows.append((d, lap, pos))
                if not pd.isna(x.PitInTime) or not pd.isna(x.PitOutTime):
                    pit.setdefault(d, set()).add(lap)
                if str(x.TrackStatus) in SC_SPEC_STATUSES:
                    sc_track.add(lap)
            max_lap = max(lap for _, lap, _ in rows)
            sc = _ti_sc_windows(year, max_lap)
            ld = LapData(
                year=year, tier="fastf1", rows=rows, pit_laps=pit, sc_laps=sc,
                names=names, max_lap=max_lap,
                pct_accurate=round(float(laps["IsAccurate"].mean()), 4),
            )
            if not sc_track:
                ld.notes.append("TrackStatus carries no SC flags in the parquet; SC "
                                "exclusion relies on TracingInsights SC/VSC windows "
                                f"({sorted(sc) if sc else 'none recorded'}).")
            else:
                extra = sc - sc_track
                if extra:
                    ld.notes.append(f"TrackStatus flags {sorted(sc_track & sc)}; "
                                    f"SC windows additionally cover laps {sorted(extra)}.")
            return ld
        ff_fallback_note = (
            f"fastf1 {year} laps degraded ({detail} < {POSITION_COVERAGE_MIN:.0%} "
            "threshold); positions unreliable for order-change metrics -> "
            "fell back to tracinginsights tier."
        )
    if year == 2020 or year < 1982:
        return None
    rid = monaco_ti_race_id(year)
    lt = _ti("lap_times")
    m = lt[(lt["raceId"] == rid) & lt["position"].notna()]
    if m.empty:
        return None
    drv = _ti("drivers").set_index("driverId")
    names = {str(i): f"{str(row.forename)} {str(row.surname)}" for i, row in drv.iterrows()}
    rows = [(str(x.driverId), int(x.lap), int(x.position)) for x in m.itertuples()]
    ps = _ti("pit_stops")
    pit: Dict[str, Set[int]] = {}
    for x in ps[ps["raceId"] == rid].itertuples():
        if pd.notna(x.lap):
            pit.setdefault(str(x.driverId), set()).add(int(x.lap))
    max_lap = max(lap for _, lap, _ in rows)
    sc = _ti_sc_windows(year, max_lap)
    ld = LapData(year=year, tier="tracinginsights", rows=rows, pit_laps=pit,
                 sc_laps=sc, names=names, max_lap=max_lap)
    if ff_fallback_note:
        ld.notes.append(ff_fallback_note)
    return ld


# --------------------------------------------------------------------------
# core overtake computation (pure, unit-testable)
# --------------------------------------------------------------------------

def map_crash_drivers(results: List[ResultRow], lapdata: Optional["LapData"]):
    """Map crash-DNF result rows onto the lap tier's driver-id space.

    For 2003-2020 the results come from the fastf1/jolpica parquet where the
    driver key is the Abbreviation, while the TracingInsights lap rows carry
    TI driverIds — the two id spaces never overlap, so the mapping must go
    through an exact full-name match (lapdata.names). For tiers whose results
    and laps already share one id space the driver key passes through.
    Returns (crash_driver_ids, unmapped_names).
    """
    crash_rows = [r for r in results
                  if is_crash_status(r.status) and (r.finish is None or not r.classified)]
    if lapdata is not None and lapdata.tier == "tracinginsights":
        name_to_id = {v: k for k, v in lapdata.names.items()}
        ids = {name_to_id[r.name] for r in crash_rows if r.name in name_to_id}
        unmapped = sorted({r.name for r in crash_rows} - set(name_to_id))
        return ids, unmapped
    return {r.driver for r in crash_rows}, []


def split_position_changes(
    rows: List[Tuple[str, int, int]],
    pit_laps: Dict[str, Set[int]],
    sc_laps: Set[int],
    crash_drivers: Set[str],
    names: Optional[Dict[str, str]] = None,
) -> Tuple[dict, List[dict]]:
    """Split per-lap |delta-position| into clean/pit/SC/retirement (+crash subset).

    rows: (driver, lap, pos) for laps where the driver is present, sorted by
    (driver, lap) or arbitrary (sorted internally). Returns (split, events).
    """
    names = names or {}
    by_driver: Dict[str, List[Tuple[int, int]]] = {}
    for d, lap, pos in rows:
        by_driver.setdefault(d, []).append((lap, pos))
    for d in by_driver:
        by_driver[d].sort()

    last_lap = {d: seq[-1][0] for d, seq in by_driver.items()}
    pos_at: Dict[int, Dict[int, str]] = {}      # lap -> {pos: driver}
    for d, seq in by_driver.items():
        for lap, pos in seq:
            pos_at.setdefault(lap, {})[pos] = d
    retiring_at: Dict[int, Dict[str, int]] = {}  # lap -> {driver: pos} (final lap)
    for d, seq in by_driver.items():
        lap, pos = seq[-1]
        retiring_at.setdefault(lap, {})[d] = pos

    split = {"raw": 0, "clean": 0, "pit": 0, "sc": 0, "retirement": 0, "crash": 0}
    events: List[dict] = []
    max_lap = max(seq[-1][0] for seq in by_driver.values())
    late = 0

    for d, seq in by_driver.items():
        dlaps = pit_laps.get(d, set())
        for (l1, p1), (l2, p2) in zip(seq, seq[1:]):
            if l1 == 1:
                continue  # formation-lap transition excluded
            delta = abs(p2 - p1)
            if delta == 0:
                continue
            sc = l2 in sc_laps
            pit = any(l1 < p <= l2 for p in dlaps)
            causes: List[str] = []
            if p2 < p1:  # moved up: was an absent (finally-retiring) driver
                # ahead of us at l1? if so our renumbering is churn, not an
                # on-track overtake
                for y, sy in retiring_at.get(l1, {}).items():
                    if y != d and sy < p1:
                        causes.append(y)
            crash = any(y in crash_drivers for y in causes)

            if sc:
                bucket = "sc"
            elif pit:
                bucket = "pit"
            elif causes:
                bucket = "retirement"
            else:
                bucket = "clean"

            split["raw"] += delta
            split[bucket] += delta
            if bucket == "retirement" and crash:
                split["crash"] += delta

            if l2 >= max_lap - 9 and (p1 <= 5 or p2 <= 5):
                late += delta

            if p2 < p1:
                b = pos_at.get(l1, {}).get(p2)
            else:
                b = pos_at.get(l2, {}).get(p1)
            events.append({
                "lap": l2,
                "a_driver": names.get(d, d),
                "b_driver": names.get(b, b) if b is not None else None,
                "a_from": p1,
                "a_to": p2,
                "context": {"pit": pit, "sc": sc, "retirement": bool(causes)},
                "bucket": bucket,
            })

    split["late_top5"] = late
    assert split["raw"] == split["clean"] + split["pit"] + split["sc"] + split["retirement"], \
        f"split does not sum to raw: {split}"
    return split, events


# --------------------------------------------------------------------------
# per-race assembly
# --------------------------------------------------------------------------

def build_race(year: int) -> Tuple[dict, Optional[List[dict]]]:
    """Returns (metrics dict, overtake events or None for results-only)."""
    results, scheduled = load_results(year)
    lapdata = load_laps(year)

    if lapdata is None:
        m = top10_metrics(results)
        return {
            "year": year,
            "tier": "results-only",
            "metrics": {
                "raw_position_changes": None,
                "overtake_split": None,
                "clean_overtakes": None,
                "clean_per_lap": None,
                "top10": m,
                "late_race_top5_changes": None,
            },
            "coverage": {
                "tier": "results-only",
                "laps_present": None,
                "laps_scheduled": scheduled,
                "cars_min": None, "cars_max": None, "cars_mean": None,
                "pct_accurate": None,
                "sparse": None,
                "notes": ["no lap-level positions: top-10 order-change metrics only"],
            },
        }, None

    # crash-related DNFs (crash_driven = retirement subset caused by these
    # drivers). Results and lap rows can carry different driver-id spaces
    # (fastf1 Abbreviation vs TracingInsights driverId for 2003-2020), so
    # map into the lap tier's id space via name before the split.
    crash_drivers, unmapped = map_crash_drivers(results, lapdata)
    if unmapped:
        lapdata.notes.append(
            f"crash DNF(s) absent from lap data (unmapped): {unmapped}")

    split, events = split_position_changes(
        lapdata.rows, lapdata.pit_laps, lapdata.sc_laps, crash_drivers, lapdata.names)
    events.sort(key=lambda e: (e["lap"], e["a_driver"]))

    laps_present = len({lap for _, lap, _ in lapdata.rows})
    per_lap = {}
    for _, lap, _ in lapdata.rows:
        per_lap[lap] = per_lap.get(lap, 0) + 1
    cars_vals = list(per_lap.values())
    cars_min, cars_max = min(cars_vals), max(cars_vals)
    cars_mean = round(sum(cars_vals) / len(cars_vals), 1)
    sparse = bool(laps_present < (scheduled or laps_present) or cars_min < 10)

    notes = list(lapdata.notes)
    if laps_present < (scheduled or laps_present):
        notes.append(f"lap data covers {laps_present} of {scheduled} laps run")
    if cars_min < 10:
        low = sum(1 for v in cars_vals if v < 10)
        notes.append(f"{low} of {laps_present} laps record fewer than 10 cars "
                     f"(min {cars_min}, max {cars_max})")
    if scheduled and split["raw"] == 0:
        notes.append("no position changes detected - check lap data")

    n_laps = laps_present
    return {
        "year": year,
        "tier": lapdata.tier,
        "metrics": {
            "raw_position_changes": split["raw"],
            "overtake_split": {
                "raw": split["raw"],
                "clean": split["clean"],
                "pit_driven": split["pit"],
                "sc_driven": split["sc"],
                "retirement_driven": split["retirement"],
                "crash_driven": split["crash"],
            },
            "clean_overtakes": split["clean"],
            "clean_per_lap": round(split["clean"] / n_laps, 4) if n_laps else None,
            "top10": top10_metrics(results),
            "late_race_top5_changes": split["late_top5"],
        },
        "coverage": {
            "tier": lapdata.tier,
            "laps_present": laps_present,
            "laps_scheduled": scheduled,
            "cars_min": cars_min,
            "cars_max": cars_max,
            "cars_mean": cars_mean,
            "pct_accurate": lapdata.pct_accurate,
            "sparse": sparse,
            "notes": notes,
        },
    }, events


def all_years() -> List[int]:
    av = pd.read_csv(DATA / "availability.csv")
    return [int(y) for y in av["year"]]


def main() -> dict:
    years = all_years()
    out: Dict[str, dict] = {}
    OVERTAKES_DIR.mkdir(parents=True, exist_ok=True)
    for old in OVERTAKES_DIR.glob("*.json"):
        old.unlink()
    for year in years:
        race, events = build_race(year)
        out[str(year)] = race
        if events is not None:
            (OVERTAKES_DIR / f"{year}.json").write_text(
                json.dumps(events, indent=1, ensure_ascii=False))
    (DATA / "metrics.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))

    # summary
    with_laps = {y: out[str(y)] for y in years if out[str(y)]["tier"] != "results-only"}
    only = [y for y in years if out[str(y)]["tier"] == "results-only"]
    total_clean = sum(r["metrics"]["clean_overtakes"] for r in with_laps.values())
    ranked = sorted(with_laps.items(), key=lambda kv: kv[1]["metrics"]["clean_overtakes"])
    print(f"races: {len(years)} total | {len(with_laps)} with lap data | {len(only)} results-only")
    print(f"sum clean overtakes (lap-data races): {total_clean}")
    print("highest clean overtakes:",
          [(y, r['metrics']['clean_overtakes']) for y, r in reversed(ranked[-3:])])
    print("lowest  clean overtakes:",
          [(y, r['metrics']['clean_overtakes']) for y, r in ranked[:3]])
    return out


if __name__ == "__main__":
    main()
