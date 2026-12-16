"""Fetch all Monaco Grand Prix 2003->current via Fast-F1: retry, assert, export.

CLI:  fetch.py [year ...]     (no args = all years 2003..current)

Output: data/fastf1/{year}_monaco_laps.parquet (timing years only),
        {year}_monaco_results.parquet (jolpica, all years),
        fetch_log.csv (year, ok, attempts, laps_rows, results_rows, error)

Background (verified 2026-11-08): since ~15 Oct 2026 the F1 livetiming
archive (livetiming.formula1.com/static/...) requires an F1 TV subscription
auth token; the community mirror (livetiming-mirror.fastf1.dev) only serves
2021 and 2022. Without F1TV auth, laps are only obtainable for 2021/2022.
Results (grid/finish/status) come from jolpica-f1 and remain free.
Results are fetched via an explicit ergast backend: fastf1 3.10's default
F1+Ergast join can silently drop grid/status/classified when the ergast
fetch fails transiently (observed 2026-12-16; see _fetch_results).
"""
import csv
import os
import sys
import time
import warnings
from datetime import datetime

warnings.filterwarnings("ignore")
import fastf1
from fastf1.exceptions import DataNotLoadedError

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(ROOT, "data", "fastf1")
LOG_PATH = os.path.join(OUT_DIR, "fetch_log.csv")
MAX_TRIES = 4
BACKOFF = 5  # seconds * attempt
NO_MONACO_YEARS = {2020: "no Monaco race held in 2020 (GP cancelled); skipped per plan"}
AUTH_WALL_NOTE = ("timing unavailable: F1 archive requires F1 TV subscription auth "
                  "since 2026-10-15 (401 from livetiming.formula1.com; mirror 404)")


def _laps_loaded(race) -> bool:
    try:
        return len(race.laps) > 0
    except DataNotLoadedError:
        return False


def _fetch_results(year: int):
    """Race results from the jolpica-f1 (ergast) API, with a completeness guard.

    fastf1 3.10 joins F1-API and Ergast driver info for F1ApiSupport years;
    when the Ergast fetch fails transiently, the F1-only results silently
    lack grid/status/classified (observed 2026-12-16: the 2018/2019/2021/2022
    results parquets came back degraded that way). An explicit ergast-backend
    event guarantees the jolpica source for every year; the guard retries and
    then fails loudly instead of writing partial data.
    Returns (results_frame, None) or (None, error_text).
    """
    last_err = None
    for attempt in range(1, MAX_TRIES + 1):
        try:
            ev = fastf1.get_event(year, "monaco", backend="ergast")
            race = ev.get_race()
            race.load(laps=False, telemetry=False, weather=False, messages=False)
            res = race.results
            if len(res) == 0:
                raise ValueError("results empty")
            if res["GridPosition"].isna().all():
                raise ValueError("results incomplete: no grid positions "
                                 "(ergast join failed)")
            return res, None
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            time.sleep(BACKOFF * attempt)
    return None, last_err


def write_log(rows):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(LOG_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["year", "ok", "attempts", "laps_rows", "results_rows", "error"])
        for r in rows:
            w.writerow(r)


def fetch_year(year: int):
    """Return a log row [year, ok, attempts, laps_rows, results_rows, error]."""
    try:
        ev = fastf1.get_event(year, "monaco")
    except Exception as e:
        return [year, False, 0, 0, 0, f"get_event failed: {type(e).__name__}: {e}"]

    race = ev.get_race()
    f1api = bool(ev.F1ApiSupport)
    print(f"{year}: {ev.name} | {ev.Country} | {ev.EventDate} | F1ApiSupport={f1api}",
          flush=True)

    error = ""
    laps_rows = 0
    results_rows = 0
    attempts = 0
    ok = False

    if f1api:
        for attempt in range(1, MAX_TRIES + 1):
            attempts = attempt
            try:
                race.load(laps=True, telemetry=False, weather=False, messages=True)
            except Exception as e:
                print(f"{year}: attempt {attempt}: load raised {type(e).__name__}: {e}",
                      flush=True)
                time.sleep(BACKOFF * attempt)
                continue
            if _laps_loaded(race):
                ok = True
                laps_rows = len(race.laps)
                race.laps.to_parquet(os.path.join(OUT_DIR, f"{year}_monaco_laps.parquet"))
                break
            print(f"{year}: attempt {attempt}: laps empty — backing off", flush=True)
            time.sleep(BACKOFF * attempt)
        if not ok:
            error = f"{AUTH_WALL_NOTE}; no timing data after {MAX_TRIES} attempts"
    else:
        error = "F1ApiSupport=False (timing gap, no lap data in archive)"

    # results: explicit ergast (jolpica-f1) source for all years — see
    # _fetch_results for why the default fastf1 join is not trustworthy here
    res, res_err = _fetch_results(year)
    if res is not None:
        results_rows = len(res)
        res.to_parquet(os.path.join(OUT_DIR, f"{year}_monaco_results.parquet"))
    else:
        error += f" | results: {res_err}"

    return [year, ok, attempts, laps_rows, results_rows, error]


def main():
    years = [int(y) for y in sys.argv[1:]] or list(range(2003, datetime.now().year + 1))
    os.makedirs(OUT_DIR, exist_ok=True)
    rows = []
    for year in years:
        if year in NO_MONACO_YEARS:
            rows.append([year, False, 0, 0, 0, NO_MONACO_YEARS[year]])
            print(f"{year}: {NO_MONACO_YEARS[year]}", flush=True)
            continue
        try:
            rows.append(fetch_year(year))
        except Exception as e:
            rows.append([year, False, MAX_TRIES, 0, 0, f"unhandled {type(e).__name__}: {e}"])
        write_log(rows)  # incremental: progress survives interruptions
    write_log(rows)

    ok = [r for r in rows if r[1]]
    fail = [r for r in rows if not r[1]]
    total_laps = sum(r[3] for r in rows)
    print(f"\nDONE: {len(ok)} races fetched ok, {len(fail)} failed/skipped, "
          f"total laps={total_laps}")
    for r in fail:
        print(f"  {r[0]}: {r[5]}")


if __name__ == "__main__":
    main()
