"""Unit tests for features.py (exclusion logic) + acceptance checks on metrics.json.

Runs under pytest or directly:  .venv/bin/python tests/test_features.py
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd  # noqa: E402

import features  # noqa: E402


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _rows(*lap_orders: tuple) -> list:
    """Build (driver, lap, pos) rows from per-lap order tuples.

    lap_orders: one tuple per lap, e.g. (("A",1),("B",2),...) or ("A","B","C")
    meaning A is P1, B is P2, ...
    """
    rows = []
    for lap, order in enumerate(lap_orders, start=1):
        for pos, (drv, p) in enumerate(order, start=1):
            assert p == pos, f"order tuples must be in position order (lap {lap})"
            rows.append((drv, lap, pos))
    return rows


def _order(*drivers: str) -> tuple:
    return tuple((d, i + 1) for i, d in enumerate(drivers))


# ---------------------------------------------------------------------------
# unit: synthetic 4-car exclusion logic
# ---------------------------------------------------------------------------

def test_synthetic_4car_split():
    """One race, 4 cars: formation skip, clean swap, pit stop, crash retirement.

    Laps:
      1  A1 B2 C3 D4   (formation lap - transition out is excluded)
      2  B1 A2 C3 D4   (A/B swap on the formation transition -> excluded)
      3  B1 C2 A3 D4   (C passes A -> 2 clean position changes)
      4  B1 C2 A3 D4   (no change)
      5  C1 B2 D3 A4   (A pits on lap 5: A 3->4 = 3 pit-driven;
                        C 2->1, B 1->2, D 4->3 = 3 clean; total raw 6)
      6  B1 D2 A3      (C crashed, final lap 5: B/D/A all renumber forward
                        -> 3 retirement-driven, crash-related)
    """
    rows = _rows(
        _order("A", "B", "C", "D"),
        _order("B", "A", "C", "D"),
        _order("B", "C", "A", "D"),
        _order("B", "C", "A", "D"),
        _order("C", "B", "D", "A"),
        _order("B", "D", "A"),
    )
    split, events = features.split_position_changes(
        rows, {"A": {5}}, set(), {"C"}, {"A": "A", "B": "B", "C": "C", "D": "D"})

    assert split["raw"] == 9, split
    assert split["clean"] == 5, split      # lap3: 2, lap5: 3
    assert split["pit"] == 1, split        # A 3->4 on its pit lap
    assert split["sc"] == 0, split
    assert split["retirement"] == 3, split  # lap6 renumbering behind crashed C
    assert split["crash"] == 3, split       # C crashed -> all three crash-driven
    assert split["raw"] == split["clean"] + split["pit"] + split["sc"] + split["retirement"]

    # event-level context
    by = {(e["a_driver"], e["lap"]): e for e in events}
    assert len(events) == 9
    assert by[("A", 5)]["context"]["pit"] is True
    assert by[("A", 5)]["bucket"] == "pit"
    assert by[("C", 3)]["context"] == {"pit": False, "sc": False, "retirement": False}
    assert by[("B", 6)]["bucket"] == "retirement"
    assert by[("D", 6)]["context"]["retirement"] is True
    # formation-lap swap produced no events
    assert not any(e["lap"] == 2 for e in events)
    # no events for the absent driver C after lap 5
    assert not any(e["a_driver"] == "C" and e["lap"] > 5 for e in events)


def test_synthetic_sc_window():
    """Under SC the whole field reorders: every change on the SC lap is sc-driven."""
    rows = _rows(
        _order("E", "F", "G", "H"),
        _order("E", "F", "G", "H"),
        _order("E", "F", "G", "H"),
        _order("H", "E", "F", "G"),   # lap 4 = SC lap
        _order("H", "E", "F", "G"),
    )
    split, events = features.split_position_changes(rows, {}, {4}, set())
    assert split["raw"] == 6, split          # 1+1+1+3
    assert split["sc"] == 6, split
    assert split["clean"] == 0, split
    assert all(e["context"]["sc"] for e in events)


def test_pit_multislots():
    """A multi-slot pit-lap drop counts fully as pit-driven, not clean."""
    rows = _rows(
        _order("A", "B", "C", "D"),
        _order("A", "B", "C", "D"),
        _order("B", "C", "D", "A"),   # A pits on lap 3 and drops 1->4
    )
    split, _ = features.split_position_changes(rows, {"A": {3}}, set(), set())
    assert split["raw"] == 6, split
    assert split["pit"] == 3, split
    assert split["clean"] == 3, split


def test_formation_only_change_counts_zero():
    rows = _rows(_order("P", "Q"), _order("Q", "P"))
    split, events = features.split_position_changes(rows, {}, set(), set())
    assert split["raw"] == 0
    assert events == []


def test_data_gap_is_not_a_retirement():
    """A driver missing for one lap but reappearing must not trigger retirement."""
    # K absent on lap 4 (data gap), back on lap 5 in the same slot
    rows = [
        ("J", 1, 1), ("K", 1, 2),
        ("J", 2, 1), ("K", 2, 2),
        ("J", 3, 1), ("K", 3, 2),
        ("J", 4, 1),            # K missing here
        ("J", 5, 1), ("K", 5, 2),
    ]
    split, _ = features.split_position_changes(rows, {}, set(), set())
    assert split["raw"] == 0
    assert split["retirement"] == 0


def test_kendall_inversions():
    assert features.kendall_inversions([1, 2, 3, 4]) == 0
    assert features.kendall_inversions([4, 3, 2, 1]) == 6
    assert features.kendall_inversions([10, 9, 8, 7, 6, 5, 4, 3, 2, 1]) == 45
    assert features.kendall_inversions([2, 1, 3, 4, 5, 6, 7, 8, 9, 10]) == 1


def test_is_crash_status():
    assert features.is_crash_status("Crashed")
    assert features.is_crash_status("Collision with S. Vettel")
    assert features.is_crash_status("Accident")
    assert not features.is_crash_status("Engine")
    assert not features.is_crash_status("Gearbox")
    assert not features.is_crash_status(None)
    assert not features.is_crash_status("")


def test_map_crash_drivers_ti_tier():
    """2003-2020: results carry fastf1 Abbreviations, lap rows carry TI
    driverIds — the mapping must join on full names or crash attribution
    silently goes to zero (the 2011 bug: every crash DNF 'unmatched')."""
    results = [
        features.ResultRow(driver="MAS", name="Felipe Massa", grid=6,
                           finish=None, classified=False, status="Accident"),
        features.ResultRow(driver="PET", name="Vitaly Petrov", grid=10,
                           finish=None, classified=False, status="Collision"),
        features.ResultRow(driver="GRO", name="Timo Glock", grid=20,
                           finish=None, classified=False, status="Suspension"),
        features.ResultRow(driver="HAM", name="Lewis Hamilton", grid=9,
                           finish=6, classified=True, status="Finished"),
    ]
    lapdata = features.LapData(year=2011, tier="tracinginsights", rows=[],
                               pit_laps={}, sc_laps=set(),
                               names={"13": "Felipe Massa", "808": "Vitaly Petrov"},
                               max_lap=78)
    ids, unmapped = features.map_crash_drivers(results, lapdata)
    assert ids == {"13", "808"}, ids          # TI driverIds, not 'MAS'/'PET'
    assert unmapped == []
    # a crash DNF with no lap-data name must be surfaced, not dropped silently
    results.append(features.ResultRow(driver="XXX", name="Ghost Driver", grid=None,
                                      finish=None, classified=False, status="Crash"))
    ids, unmapped = features.map_crash_drivers(results, lapdata)
    assert ids == {"13", "808"} and unmapped == ["Ghost Driver"]


def test_map_crash_drivers_shared_id_space():
    """fastf1 tier (timing years) and pre-2003 TI tier share one id space: the
    result driver key passes through unchanged."""
    results = [
        features.ResultRow(driver="SCH", name="Mick Schumacher", grid=19,
                           finish=None, classified=False, status="Accident"),
        features.ResultRow(driver="VER", name="Max Verstappen", grid=1,
                           finish=1, classified=True, status="Finished"),
    ]
    lapdata = features.LapData(year=2022, tier="fastf1", rows=[],
                               pit_laps={}, sc_laps=set(),
                               names={"SCH": "Mick Schumacher"}, max_lap=64)
    ids, unmapped = features.map_crash_drivers(results, lapdata)
    assert ids == {"SCH"} and unmapped == []


# ---------------------------------------------------------------------------
# acceptance: data/metrics.json
# ---------------------------------------------------------------------------

def _metrics():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "metrics.json")
    if not os.path.exists(p):
        features.main()
    with open(p) as f:
        return json.load(f)


def _ti_raw(year: int) -> int:
    """Independent recompute: pivot-based, a different code path than features.py."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    races = pd.read_csv(os.path.join(here, "data/tracinginsights/races.csv"),
                        keep_default_na=False, na_values=["\\N"])
    lt = pd.read_csv(os.path.join(here, "data/tracinginsights/lap_times.csv"),
                     keep_default_na=False, na_values=["\\N"])
    rid = int(races[(races["year"] == year) & (races["name"] == "Monaco Grand Prix")]["raceId"].iloc[0])
    m = lt[lt["raceId"] == rid]
    piv = m.pivot(index="lap", columns="driverId", values="position").drop(index=1)
    return int(piv.diff().abs().sum(axis=1).sum())


def test_all_72_years_present():
    out = _metrics()
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    avail = pd.read_csv(os.path.join(here, "data", "availability.csv"))
    expected = set(int(y) for y in avail["year"])
    assert 2020 not in expected and 2020 not in out   # cancelled race
    assert len(expected) == 72, len(expected)
    assert set(int(y) for y in out) == expected, \
        set(int(y) for y in out) ^ expected


def test_tier_split():
    out = _metrics()
    ff = {int(y) for y, r in out.items() if r["tier"] == "fastf1"}
    ro = {int(y) for y, r in out.items() if r["tier"] == "results-only"}
    ti = {int(y) for y, r in out.items() if r["tier"] == "tracinginsights"}
    assert ff == {2018, 2019, 2021, 2022, 2023, 2024, 2025, 2026}
    assert len(ro) == 28 and 1950 in ro and 1981 in ro and 1982 not in ro
    assert len(ti) == 36


def test_split_sums_to_raw_every_lap_year():
    out = _metrics()
    for y, r in out.items():
        if r["tier"] == "results-only":
            continue
        s = r["metrics"]["overtake_split"]
        assert s["raw"] == s["clean"] + s["pit_driven"] + s["sc_driven"] + s["retirement_driven"], y
        assert s["crash_driven"] <= s["retirement_driven"], y


def test_spotcheck_1998():
    out = _metrics()
    m = out["1998"]["metrics"]
    assert m["raw_position_changes"] == _ti_raw(1998)      # independent recompute
    assert m["clean_overtakes"] < m["raw_position_changes"]
    assert out["1998"]["coverage"]["sparse"] is True


def test_spotcheck_2003():
    out = _metrics()
    m = out["2003"]["metrics"]
    assert m["raw_position_changes"] == _ti_raw(2003)
    assert m["top10"]["winner"] == "Juan Pablo Montoya"
    assert m["top10"]["pole_won"] is False


def test_crash_attribution_2011():
    """Regression for the cross-tier id-mapping bug: 2011 had crash DNFs
    (Massa P9 'Accident'; Petrov/Alguersuari 'Collision'; Maldonado
    'Accident') so the retirement churn must carry a non-zero crash subset."""
    out = _metrics()
    s = out["2011"]["metrics"]["overtake_split"]
    assert s["crash_driven"] > 0
    assert s["crash_driven"] <= s["retirement_driven"]


def test_sparse_laps_note_1998():
    """1998 is complete lap-wise (78/78) but sparse car-wise (4 cars on the
    final lap) — the coverage report must surface that explicitly."""
    out = _metrics()
    c = out["1998"]["coverage"]
    assert c["sparse"] is True
    assert c["laps_present"] == c["laps_scheduled"] == 78
    assert c["cars_min"] < 10
    assert any("fewer than 10 cars" in n for n in c["notes"])


def test_shortened_races_1997_2022():
    """1997 and 2022 were shortened rain races (62 / 64 laps of 78 scheduled,
    per Wikipedia race reports) - coverage must match the actual distance."""
    out = _metrics()
    c97, c22 = out["1997"]["coverage"], out["2022"]["coverage"]
    assert c97["laps_present"] == c97["laps_scheduled"] == 62
    assert c97["sparse"] is True
    assert c22["laps_present"] == c22["laps_scheduled"] == 64
    assert out["2022"]["metrics"]["top10"]["winner"] == "Sergio Perez"


def test_overtake_logs_match_lap_years():
    out = _metrics()
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ovd = os.path.join(here, "data", "overtakes")
    logs = {int(f[:-5]) for f in os.listdir(ovd) if f.endswith(".json")}
    lap_years = {int(y) for y, r in out.items() if r["tier"] != "results-only"}
    assert logs == lap_years
    ev = json.load(open(os.path.join(ovd, "2003.json")))
    assert ev and set(ev[0].keys()) >= {"lap", "a_driver", "b_driver", "a_from", "a_to", "context"}
    assert set(ev[0]["context"].keys()) == {"pit", "sc", "retirement"}


def test_results_only_shape():
    out = _metrics()
    r = out["1973"]
    assert r["tier"] == "results-only"
    assert r["metrics"]["raw_position_changes"] is None
    assert r["metrics"]["top10"]["winner"] is not None
    assert r["coverage"]["tier"] == "results-only"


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
