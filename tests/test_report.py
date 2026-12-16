"""Unit tests for report.py + acceptance checks on the generated charts.

Runs under pytest or directly:  .venv/bin/python tests/test_report.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import report  # noqa: E402
import score  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
METRICS_PATH = os.path.join(HERE, "data", "metrics.json")
CONFIG_PATH = os.path.join(HERE, "config.yaml")


def _metrics() -> dict:
    with open(METRICS_PATH) as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# unit: pure helpers
# ---------------------------------------------------------------------------

def test_sc_intervals():
    # 2003: stranded car, deployed lap 1, retreated lap 5 (TracingInsights)
    assert report.sc_intervals(2003, 78) == [(1, 5, "SC")]
    # 2008: two SC deployments
    assert report.sc_intervals(2008, 78) == [(8, 11, "SC"), (62, 68, "SC")]
    # 2016: one SC window plus four VSC windows
    ints = report.sc_intervals(2016, 78)
    assert ints[0] == (1, 8, "SC")
    assert ints[1:] == [(30, 31, "VSC"), (34, 35, "VSC"),
                        (49, 50, "VSC"), (66, 68, "VSC")]
    # 2021: no Monaco SC/VSC recorded
    assert report.sc_intervals(2021, 78) == []


def test_top_moments_ranking():
    events = [
        {"lap": 50, "a_from": 8, "a_to": 12, "bucket": "pit"},       # drop of 4
        {"lap": 30, "a_from": 5, "a_to": 3, "bucket": "pit"},        # gain of 2
        {"lap": 20, "a_from": 9, "a_to": 6, "bucket": "clean"},      # gain of 3
        {"lap": 40, "a_from": 10, "a_to": 7, "bucket": "retirement"},  # gain of 3
        {"lap": 10, "a_from": 4, "a_to": 2, "bucket": "sc"},         # gain of 2
    ]
    got = [e["lap"] for e in report.top_moments(events, 10)]
    # gains first (3 before 2), clean before retirement at equal gain,
    # earlier lap before later at equal gain+bucket; drops last
    assert got == [20, 40, 10, 30, 50]
    # n truncation
    assert len(report.top_moments(events, 2)) == 2
    # events with missing positions sort to the end
    weird = events + [{"lap": 1, "a_from": None, "a_to": None, "bucket": "clean"}]
    assert report.top_moments(weird, 10)[-1]["a_from"] is None


def test_moment_phrase():
    assert report.moment_phrase({"a_from": 5, "a_to": 3}) == "gained 2"
    assert report.moment_phrase({"a_from": 3, "a_to": 8}) == "lost 5"
    assert report.moment_phrase({"a_from": 3, "a_to": 3}) == "held position"
    assert report.moment_phrase({"a_from": None, "a_to": 3}) == ""


def test_chart_diagnosis():
    assert report.chart_diagnosis([]) == ["no lap-position rows"]
    # healthy feed: 5 drivers x 30 laps
    healthy = [(f"d{i}", lap, i + 1) for i in range(5) for lap in range(1, 31)]
    assert report.chart_diagnosis(healthy) == []
    # too few rows
    sparse_rows = [("a", lap, 1) for lap in range(1, 11)]
    issues = report.chart_diagnosis(sparse_rows)
    assert "only 10 lap-position rows" in issues
    assert "only 1 drivers present" in issues
    assert "min 1 cars in a lap" in issues


def test_coverage_lines():
    m = _metrics()
    ro = report.coverage_lines(m["1970"])
    assert any("results-only" in line for line in ro)
    full = report.coverage_lines(m["2003"])
    assert any("cars per lap" in line for line in full)
    assert any("sparse" in line for line in full)  # 2003 is flagged sparse


def test_grid_finish_rows():
    rows, outsiders = report.grid_finish_rows(2003)
    assert [r["grid"] for r in rows] == list(range(1, 11))
    ralf = rows[0]
    assert ralf["driver"].startswith("Ralf")
    assert ralf["finish"] == 4 and ralf["delta"] == 3
    webber = rows[8]  # grid 9, DNF
    assert webber["classified"] is False and webber["delta"] is None
    # 2003: Fisichella P12 -> P10 is the only top-10 finisher from outside
    assert [o["finish"] for o in outsiders] == [10]
    # results-only year still works (F1DB-backed)
    rows70, _ = report.grid_finish_rows(1970)
    assert len(rows70) == 10 and rows70[0]["grid"] == 1


def test_short_name():
    assert report.short_name("Juan Pablo Montoya") == "J. Montoya"
    assert report.short_name("Fangio") == "Fangio"


def test_moment_context():
    e = {"bucket": "pit", "context": {"pit": True, "sc": False, "retirement": False}}
    assert report.moment_context(e) == "pit-stop driven (PIT)"
    e2 = {"bucket": "clean", "context": {"pit": False, "sc": False, "retirement": False}}
    assert report.moment_context(e2) == "clean overtake"


# ---------------------------------------------------------------------------
# acceptance: charts + per-year report
# ---------------------------------------------------------------------------

def test_chart_2003_png_over_50kb():
    with tempfile.TemporaryDirectory() as tmp:
        res = report.build_race_report(2003, make_chart=True,
                                       reports_dir=Path(tmp))
        png = res.chart["path"]
        assert png is not None and png.exists()
        assert png.stat().st_size > 50 * 1024, f"png too small: {png.stat().st_size}"
        assert res.chart["degenerate"] == []
        # 2003 had SC usage -> sc band data available
        assert report.sc_intervals(2003, 78)


def test_chart_1998_png_over_50kb():
    with tempfile.TemporaryDirectory() as tmp:
        res = report.build_race_report(1998, make_chart=True,
                                       reports_dir=Path(tmp))
        png = res.chart["path"]
        assert png is not None and png.exists()
        assert png.stat().st_size > 50 * 1024
        # 1998 feed is sparse (cars_min 4) but above the degenerate floor
        assert res.chart["degenerate"] == []


def test_results_only_1970_renders_without_lap_data():
    with tempfile.TemporaryDirectory() as tmp:
        res = report.build_race_report(1970, make_chart=True,
                                       reports_dir=Path(tmp))
        assert res.metrics["tier"] == report.RESULTS_ONLY
        assert res.chart is not None and res.chart["path"] is None
        assert "no lap data" in (res.chart["note"] or "")
        assert "results-only" in res.moments_note
        assert any("results-only" in line for line in res.coverage_lines)
        assert len(res.grid_rows) == 10  # grid->finish table still available
        # no chart file created
        assert not (Path(tmp) / "1970.png").exists()


def test_degenerate_chart_flagged():
    # 1982 TI feed: min 1 car in a lap -> degenerate but still rendered
    with tempfile.TemporaryDirectory() as tmp:
        res = report.build_race_report(1982, make_chart=True,
                                       reports_dir=Path(tmp))
        assert res.chart["path"] is not None and res.chart["path"].exists()
        assert any("min 1 cars in a lap" in s for s in res.chart["degenerate"])
        assert res.chart["note"]


def test_build_report_moments_present():
    res = report.build_race_report(2008, make_chart=False)
    assert len(res.moments) == 10
    # every moment carries lap + driver + context fields
    for e in res.moments:
        assert e["lap"] and e["a_driver"] and e.get("context") is not None


def test_html_pages(tmp_path=None):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        res = report.build_race_report(2003, make_chart=True, reports_dir=tmp)
        page = report.render_html_page(res, tmp)
        text = page.read_text()
        assert "<img src='2003.png'" in text
        assert "Biggest moments" in text
        assert "results-only" not in text or "mode-ro" not in text
        # results-only page: no image, flagged mode
        res70 = report.build_race_report(1970, make_chart=False, reports_dir=tmp)
        page70 = report.render_html_page(res70, tmp)
        t70 = page70.read_text()
        assert "mode-ro" in t70 and "<img" not in t70
        # index
        index = report.render_html_index([res, res70], tmp)
        it = index.read_text()
        assert "2003.html" in it and "1970.html" in it
        assert "2003.png" in it  # thumbnail for the lap-data year


def test_rank_table_renders():
    from rich.console import Console
    console = Console(record=True, width=120)
    report.render_rank(console, _metrics(), score.load_config())
    out = console.export_text()
    assert "2008" in out and "results-only" in out
    # top race (2008, 58.0) must appear before the bottom (2024, 0.0)
    assert out.index("58.0") < out.index("2024")


if __name__ == "__main__":
    import sys
    fns = [v for k, v in sorted(globals().items())
           if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc!r}")
    print(f"{len(fns) - failed}/{len(fns)} passed")
    sys.exit(1 if failed else 0)
