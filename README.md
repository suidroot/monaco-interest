# monaco-interest

A scorer for "interesting" Monaco Grands Prix. For each Monaco race 1950–2026 it computes a composite 0–100 score from how much the race deviated from a boring grid-reflecting run: clean on-track overtakes per lap (40%), top-10 grid-vs-finish inversion ratio (35%), top-10 shuffle (15%), and late-race top-5 position changes in the final 10 laps (10%). Weights and exclusion toggles (SC/VSC laps, pit laps, formation lap, penalties in final order, pre-2003 results-only flagging) live in `config.yaml`. `eras.py` rolls the 72 races up into nine technical-regulation eras (definitions in `config.yaml`) and ranks them two ways: order change per race (comparable across all eras, back to 1950) and mean interest score (full-data eras only; thin eras flagged, never ranked against scored ones). See [ERA_ANALYSIS.md](ERA_ANALYSIS.md) for the full results write-up.

The scorer runs in three data tiers: 2018–2019 and 2021–2026 use Fast-F1 lap parquets (per-lap positions from the official timing archive — F1 TV auth required since Oct 2026; 2020 was cancelled), 1982–2017 use TracingInsights RaceData `lap_times` (per-lap `position` column, sparse in places pre-2003 — a per-race coverage report is surfaced), and 1950–1981 are results-only (grid vs finish + DNF status, flagged as such). `data/availability.csv` maps every race to its tier.

## Build & test

    .venv/bin/python features.py                 # writes data/metrics.json + data/overtakes/{year}.json
    .venv/bin/python score.py --rank             # rich ranked table (all 72, results-only flagged)
    .venv/bin/python score.py --json             # writes data/scores.json (meta + per-race components)
    .venv/bin/python eras.py --json              # regulation-era ranking -> data/eras.json
    .venv/bin/python -m pytest tests/ -q         # full suite: 56 tests (features, scoring, reports, eras, guards)

## Reports

`report.py` is the human-readable layer over `metrics.json` / `scores.json` / `overtakes/{year}.json`:

    .venv/bin/python report.py --rank            # rich table: all 72 seasons (score, components, mode flag)
    .venv/bin/python report.py 2003              # per-race detail + overtake timeline PNG -> reports/2003.png
    .venv/bin/python report.py --all --html      # every season: 44 charts + one static HTML page per season
                                                 #   (reports/{year}.html + reports/index.html)
    .venv/bin/python tests/test_report.py        # helper units + chart/HTML acceptance checks

Per-race detail: headline (score + component breakdown + full-data/results-only mode), grid→finish table for the top-10 grid starters (Δ, DNF status), an overtake-timeline chart (track position per lap, one line per driver, pit-lap markers, SC/VSC windows shaded from TracingInsights `safety_cars`/`virtual_safety_cars` — the same windows features.py uses for SC exclusion — and the top-N clean position changes as labeled markers), a "biggest moments" list from the overtake event log, and a coverage note whenever the data is sparse or absent. Results-only years (1950–1981) render everything except the chart and say so. Charts for feeds below the sparsity floor (min 3 cars/lap, min 3 drivers, min 100 rows) are still rendered but flagged degenerate in the title and in the `--all` summary. Requires matplotlib (already in the venv).

## Reproducing the data

The downloaded datasets are **not** in this repo (size + licensing — see Data sources below); `data/availability.csv`, the 72-race index, is the one committed data file. Generated reports (overtake-timeline charts, per-season HTML, validation write-up) **are** committed under `reports/`. To rebuild everything else:

1. **TracingInsights RaceData** (1982–2026 lap positions, SC/VSC windows): download the HuggingFace dataset `tracinginsights/RaceData` (19 CSV tables) into `data/tracinginsights/`.
2. **F1DB** (1950–1981 results, laps-run authority): CSV dump from a [f1db/f1db](https://github.com/f1db/f1db) release (CC-BY 4.0) into `data/f1db/`.
3. **Fast-F1** (official timing): run `python do_auth.py` once — interactive F1 TV sign-in, token stored per-machine (mode 0600), never in the repo or env — then `python fetch.py` for results 2003–2026 (jolpica, free) and laps for the timing years 2018–2019 + 2021–2026.
4. `python features.py && python score.py --json && python eras.py --json && python report.py --all --html` regenerates every derived artifact.

## Data sources

- `data/fastf1/` — Fast-F1 parquets: `{year}_monaco_results.parquet` for all 23 race years 2003–2026 (jolpica, free), plus `{year}_monaco_laps.parquet` for the 8 timing years 2018–2019 and 2021–2026 (official timing archive via F1 TV auth; 2020 cancelled). See `fetch.py` / `fetch_log.csv`.
- `data/tracinginsights/` — TracingInsights RaceData (HuggingFace `tracinginsights/RaceData`), 19 CSV tables, Ergast schema plus `safety_cars`, `virtual_safety_cars`, `red_flags`. **No license is declared on this dataset** — fine for personal analysis; check terms before publishing anything.
- `data/f1db/` — F1DB release v2026.19.0 CSV dump (CC-BY 4.0), used for 1950–1981 results-only mode, as the authoritative source for laps actually run (e.g. 1996=75, 1997=62, 2022=64 — shortened rain races), and for cross-checks.

Coverage of the scored history: 72 races (1950, 1955–2019, 2021–2026). The 1951–1954 editions were non-championship events (Monaco left the F1 calendar in those years) and 2020 was cancelled, so they are not in the datasets or in `availability.csv`.

Results data for 2003–2026 was cross-verified against Wikipedia race reports for 2006, 2011, 2018, 2024, 2025, 2026 (winner, pole, top-10 all agree) — the jolpica/Ergast-lineage data is correct; in particular 2018 Monaco was won by Ricciardo from pole (the famous last-lap Vettel win was Singapore 2018).

## Layout

- `ERA_ANALYSIS.md` — regulation-era ranking results write-up (which era had the most interesting races)
- `reports/` — generated output, committed: per-race overtake-timeline PNGs, per-season HTML, `validation.md`
- `config.yaml` — weights, exclusion toggles, and the `eras:` regulation-era definitions
- `data/availability.csv` — per-race data availability (year, round, has_results, has_lap_positions, source, notes); the only data file committed to the repo
- `features.py` — feature extraction (per-race interest metrics, importable; rule docstring at top). Position-coverage guard: fastf1 lap years fall back to the TracingInsights tier when starters' positions are <85% complete per lap (DNS cars — `Laps == 0` — are excluded from the denominator, so non-starts never trigger a false "degraded" verdict)
- `eras.py` — regulation-era aggregation + dual ranking (order change across all eras; interest score for full-data eras; THIN flags below `eras.min_full_races`)
- `score.py` — interest scoring: 0–100 per race from `metrics.json` + `config.yaml` weights (40% clean overtakes/lap min-maxed over the 44 full-data races, 35% top-10 inversions/45, 15% top-10 shuffle, 10% late-race top-5 changes min-maxed). Results-only races (1950–1981) are scored from the two order-change components only, with their weights rescaled to sum to 1, and flagged `mode: results-only`. Toggles (`final_order.*`) are read and echoed; a config value that contradicts what `features.py` baked into `metrics.json` is surfaced as a warning, since score.py cannot recompute inversions from aggregates
- `data/scores.json` — generated: `{meta, races}` with per-component values, normalized values, weights and contributions per race
- `fetch.py` — Fast-F1 sweep (retry + incremental log; results 2003–2026, laps 2018–2026 timing years)
- `data/metrics.json` — generated: `{year: {year, tier, metrics, coverage}}`
- `data/overtakes/{year}.json` — generated: per-change event log (lap, drivers, from/to, pit/SC/retirement context, bucket)
- `tests/test_features.py` — synthetic 4-car unit tests for the exclusion logic + acceptance checks on `metrics.json`
- `tests/test_score.py` — scoring math, weight sensitivity, 72-race coverage
- `tests/test_eras.py` — era mapping boundaries + aggregation + real-config coverage check
- `tests/test_position_guard.py` — DNS-vs-degraded-timing guard regression tests
- `report.py` — report layer: `--rank` table, per-year detail view (headline, grid→finish, biggest moments, coverage), matplotlib overtake-timeline charts with pit markers and SC/VSC bands; `--all --html` writes per-season HTML pages + index
- `reports/` — generated: `{year}.png` charts (44 lap-data years), `{year}.html` + `index.html`
- `tests/test_report.py` — helper unit tests + chart/HTML acceptance checks (2003/1998 PNGs >50 KB, 1970 results-only rendering)
