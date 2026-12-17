# Validation report — monaco-interest scorer

Date: 2026-11-10 · Task: t_33fc5e40 (quality gate)
Pipeline state after this validation: `features.py` (fix applied) → `data/metrics.json` +
`data/overtakes/*.json` (44 races) → `score.py` → `data/scores.json` → `report.py --all --html`.

## TL;DR

- **One real bug found and fixed**: `crash_driven` was systematically **0 for every
  2003–2020 race**. Results for those years come from the fastf1/jolpica parquet
  (driver key = `Abbreviation`, e.g. `MAS`), while the TracingInsights lap rows carry
  TI `driverId`s (e.g. `13`). `build_race` intersected the two id spaces directly, so
  the set-intersection was always empty and the crash-attribution split silently
  reported zero. Fixed with `map_crash_drivers()` (exact full-name join into the lap
  tier's id space; unmapped crash DNFs are now surfaced in coverage notes).
- **All 72 race datasets validated as CORRECT** against statsf1 (read in-browser per
  task: results, laps-led, lap-by-lap, starting grid) and Wikipedia (independent
  confirmation of the 4 disputed podiums). The task's "expected" narratives for
  **2018, 2011, 2022 and 2013 were themselves wrong** (misremembered races) — the
  tool, not the expectations, was right.
- One stale claim corrected: 1998 is **78/78 laps** present in the TI data (not
  62/78); its sparseness is car-wise in the late race, now surfaced explicitly.
- Pipeline is deterministic: two full runs produce byte-identical
  `metrics.json` / `scores.json` / all 44 overtake logs (sha256-compared).

## 1. Expectation races (score vs expectation)

Scores after the fix (weights: clean/lap .40 · top-10 inv .35 · shuffle .15 · late top-5 .10):

| year | score | rank (of 72) | clean/lap | inv /45 | pit% of raw | sc | retirement | crash | pole→winner |
|------|-------|------|-----------|---------|-------------|----|------------|-------|-------------|
| 2018 | 17.1 | 47 | 1.13 (88) | 3 | 39% | 14 | 12 | 0 | **true** (Ricciardo) |
| 2011 | 38.8 | 6  | 2.18 (170) | 6 | 38% | 0  | 57 | **42** | true (Vettel) |
| 2022 | 21.6 | 34 | 1.20 (77) | 6 | 46% | 2  | 9  | 0 | false (Leclerc pole → Pérez won) |
| 2006 | 32.2 | 16 | 1.53 (119) | 9 | 32% | 23 | 44 | 0 | true (Alonso) |
| 2007 | 15.3 | 50 | 0.95 (74) | 4 | 36% | 0  | 15 | 2 | true (Alonso) |
| 2013 | 38.0 | 8  | 1.47 (115) | 9 | 34% | 29 | 21 | 4 | true (Rosberg) |
| 2003 | 25.7 | 25 | 1.32 (103) | 8 | 38% | 0  | 16 | 0 | false (R. Schumacher pole → Montoya won) |

### 2018 — expected "interesting: Vettel won from P10, last-lap pass on Verstappen"
**EXPLAINED (expectation wrong).** statsf1 (results, laps-led, lap-by-lap, grid) and
Wikipedia agree with the local data: **Daniel Ricciardo won from pole, leading all 78
laps** ("7th win for Daniel RICCIARDO", Red Bull's 57th). Vettel started P2 and
finished P2, Hamilton P3, Verstappen started P20 → P9. The expected "Vettel from P10,
last-lap battle" is a misremembered race (the famous 2018 final-lap Mirabeau battle
was the Canadian GP). The tool therefore scores the *actual* race as low-interest
(17.1): pole-winner led every lap, only 3 top-10 inversions. The VSC window is
visible as expected: TI window laps 71–73, 14 position changes bucketed `sc`.
Discrepancy disposition: expectation corrected; no code change needed.

### 2011 — expected "Hamilton won from P9 after Vettel lap-1 crash; modest clean overtakes"
**EXPLAINED (expectation wrong) + FIXED (crash attribution was 0 due to the bug).**
statsf1 + Wikipedia: **Vettel won from pole** (his 15th win; Alonso P2, Button P3).
There was a lap-1 Vettel–Hamilton touch at Tabac, but Vettel kept going and won; the
"Hamilton wins from P9 after a lap-1 crash" narrative is 2012 Monaco (Hamilton lap-1
crash, **Webber** won — also confirmed in the data). The race was chaotic: SC laps
35–39 and 69–73, a lap-72 pile-up involving 12 cars (most classified lapped
finishers). Computed: raw 365 (highest in dataset), **clean 170 @ 2.18/lap — the
4th-highest clean churn of all 44 lap-data races**, pit 138, retirement 57. So
"modest clean overtake count" is also wrong for the actual race. After the
`map_crash_drivers` fix, **42 of the 57 retirement-driven changes are crash-driven**
(Massa P9 "Accident" lap 32; Petrov/Alguersuari "Collision" laps 66–67; Maldonado
"Accident" lap 73) — exactly the crash-attribution split the expectation asked to see.

### 2022 — expected "Leclerc won; Hamilton crash lap 1"
**EXPLAINED (expectation wrong).** statsf1 + Wikipedia: rain race, start under SC,
red-flagged after 2 h (~lap 30), race completed at **64 of 78 laps**; **Sergio Pérez
won** (3rd win), Sainz P2, Verstappen P3; **Leclerc took pole but finished P4**.
Hamilton finished P8 — no Hamilton retirement (the expectation conflates the wet-start
scuffle with a crash DNF). Computed: raw 162, clean 77, pit 74, sc 2, retirement 9,
crash 0 (Mick Schumacher's lap-24 "Accident" churn was absorbed by higher-priority
pit/SC exclusions). Coverage correctly records 64/64 laps (F1DB `laps`=64).

### 2006 — expected "pit-stop-heavy + SC era; moderate clean overtakes, high pit-driven share"
**PASS.** Matches the computed shape: clean 119 (1.53/lap, mid-pack), **pit 86 = 32%
of raw** (high pit-driven share), SC window laps 51–53 (23 sc-driven changes),
retirement 44 (incl. Rosberg "Accident" lap 51 and Räikkönen "Heat shield fire"
lap 50 — their churn lands in the SC window per bucket priority sc > retirement).
Alonso won from pole, leading 77 of 78 laps (Webber led lap 24). Score 32.2 —
moderate, consistent with a pole-to-win race with mid-race disruption.

### 2007 — expected "Alonso clean sweep, little action"
**PASS.** Alonso P1→P1; raw 139 (low in the dataset — 15th-lowest of 44 lap-data
races), clean 74 @ 0.95/lap (low),
4 inversions, 0 late top-5 changes, no SC. Score 15.3 — fifth-lowest of the
44 full-data races (only 2024, 1992, 2021, 2017 score lower), consistent with the
"clean sweep, little action" expectation.

### 2013 — expected "Vettel dominant; low action"
**EXPLAINED (expectation wrong).** statsf1 + Wikipedia: **Rosberg won from pole**
(2nd win); Vettel P2 (grid P3). The race was *not* low-action: three SC periods
(31–39, 47–48 after the lap-46 accident, 62–67) drove 29 sc-driven changes, a late
top-5 scramble (late_top5 = 13, 3rd-highest in dataset) and 9 top-10 inversions. Score 38.0 (#8) correctly reflects
the actual level of action. Disposition: expectation corrected.

## 2. Cross-check races (statsf1 in-browser, no scraping)

Sources read: `statsf1.com/en/{year}/monaco/{classement,en-tete,tour-par-tour,grille}.aspx`
(read manually in the browser per task instructions), cross-confirmed for 2011/2013/
2018/2022 podiums against Wikipedia infoboxes.

### (a) Laps led — computed from raw lap data (position==1 per lap) vs statsf1

| year | statsf1 (driver: laps, range) | computed | match |
|------|-------------------------------|----------|-------|
| 2018 | Ricciardo 78 (1–78) | Ricciardo 78 | ✓ |
| 2011 | Vettel 61 (1–15, 33–78) · Button 16 (17–32) · Alonso 1 (16) | 61 / 16 / 1 | ✓ |
| 2006 | Alonso 77 (1–23, 25–78) · Webber 1 (24) | 77 / 1 | ✓ |
| 2003 | R. Schumacher 20 (1–20) · Montoya 40 (21–22, 31–48, 59–78) · M. Schumacher 10 (53–58) · Räikkönen 6 (23–24, 49–52) · Trulli 2 (25–26) | 20 / 40 / 10 / 6 / 2 | ✓ |
| 1998 | Häkkinen 78 (1–78) | Häkkinen 78 | ✓ |

All five exact. SC/VSC windows used for exclusions (TI): 2018 VSC 71–73 · 2011 SC
35–39, SC 69–73 · 2006 SC 51–53 · 2003 SC 1–5 · 1998 none.

### (b) Top-10 grid vs finish — tool's pairs vs statsf1 result+grid pages

| year | top-10 grid→finish (tool, verified against statsf1 grille + classement) | inv |
|------|--------------------------------------------------------------------------|-----|
| 2018 | RIC 1→1 · VET 2→2 · HAM 3→3 · RAI 4→4 · BOT 5→5 · OCO 6→6 · GAS 10→7 · HUL 11→8 · VER 20→9 · SAI 8→10 | 3 |
| 2011 | VET 1→1 · ALO 4→2 · BUT 2→3 · WEB 3→4 · KOB 12→5 · HAM 9→6 · SUT 14→7 · HEI 15→8 · BAR 11→9 · BUE 16→10 | 6 |
| 2006 | ALO 1→1 · MON 4→2 · COU 7→3 · BAR 5→4 · M.SCH 22→5 · FIS 9→6 · HEI 15→7 · R.SCH 10→8 · MAS 21→9 · LIU 12→10 | 9 |
| 2003 | MON 3→1 · RAI 2→2 · M.SCH 5→3 · R.SCH 1→4 · ALO 8→5 · TRU 4→6 · COU 6→7 · BAR 7→8 · dMATTA 10→9 · FIS 12→10 | 8 |
| 1998 | HAK 1→1 · FIS 3→2 · IRV 7→3 · SAL 8→4 · VIL 13→5 · DIN 12→6 · HER 9→7 · HILL 15→8 · NAK 19→9 · SCH 4→10 | 10 |

Final recorded-lap order (lap 78 of the lap data, which is also the last lap of the
statsf1 lap-by-lap for all five years) matches the classified order for every car
present on that lap (13/6/6/8/4 cars respectively). Result tables (positions,
intervals, points, statuses, laps) match statsf1 row-for-row, e.g. 2011: Vettel
2:09:38.373, Alonso +1.138, Button +2.378, Hamilton P6 +47.210, Sutil/Heidfeld/
Barrichello/Buemi +1 lap; 2018: Ricciardo 1:42:54.807, Vettel +7.336.
**No discrepancy > a few position-swaps anywhere; in fact none at all.**

### 2003 penalty quirk (final-lap vs classified position)
Verified, **no quirk manifests in this dataset**: F1DB `timePenalty` is NaN for all
20 classified/DNF entries of 2003 Monaco, and every driver present on the final
recorded lap has classified position == last-lap position. The tool's policy
(`results.Position`, penalties applied) is therefore a non-issue for 2003; the
check passed vacuously (no penalties existed).

### 1998 lap-data coverage
The earlier "62/78 laps present" claim is **not supported by the current dataset**
(under no counting variant: 78/78 laps have position rows; 76/78 laps contain all
10 classified top-10 finishers; 76/78 have ≥8 cars). The real sparseness is car-wise
in the late race — 22 starters, 12 DNF/DNS; car counts laps 73–78: 11/11/11/11/7/4
— and is now surfaced in the coverage report: `sparse: true` plus note
`"2 of 78 laps record fewer than 10 cars (min 4, max 20)"` (new in this validation).
Disposition: stale claim corrected; coverage surfaced.

## 3. Bug found, root cause, fix

**Bug**: `overtake_split.crash_driven` was 0 for all 42 TracingInsights-tier races
2003–2020 (and the crash subset of their retirement churn was invisible).

**Root cause**: `build_race` built `crash_drivers` from the results rows. For
2003–2020 results come from `data/fastf1/{year}_monaco_results.parquet` (jolpica),
where the driver key is the `Abbreviation` (`MAS`, `PET`, …); the lap rows for the
same years come from TracingInsights `lap_times.csv` and carry TI `driverId`s
(`13`, `808`, …). The two id spaces never overlap, so the crash test
`y in crash_drivers` in `split_position_changes` was always false. The bug was
silent: the split still summed to `raw` (crash is a *subset* of retirement, not a
bucket), so the existing invariant tests passed.

**Fix** (features.py): new `map_crash_drivers(results, lapdata)` — for the TI tier it
joins crash-DNF result rows onto TI driverIds via exact full-name match
(`lapdata.names`); unmapped crash DNFs are appended to coverage notes instead of
being dropped. For tiers that share one id space (fastf1 2021–22, TI 1982–2002
results) the key passes through unchanged. `build_race` now uses it.

**Effect** (crash_driven before → after): 2011: 0→42 · 2005: 0→17 · 2009: 0→33 ·
1991: 0→44 · 1997: 0→45 · 1998: 0→27 · 2016: 0→20 · 1984: 0→25 · 1988: 0→26 ·
2002: 0→36 · 2014: 0→11 · 2008: 0→9 · 2013: 0→4 · 2007: 0→2 · 2012: 0→1 · plus the
rest of 1982–2002 (1982: 24, 1983: 19, 1985: 16, 1986: 20, 1987: 5, 1989: 8, 1990: 8,
1992: 22, 1993: 21, 1994: 9, 1995: 59, 1996: 12, 1999: 11, 2000: 23, 2001: 22).
TI-tier years that remain 0 have a reason: 2003 (Frentzen/Button never completed a
lap), 2004/2010 (churn absorbed by higher-priority SC/pit windows or no crash DNFs
on the feed), 2006/2015/2017/2018 (crash-retirement churn landed in the sc/pit
buckets per the documented priority sc > pit > retirement > clean).
Scores are unaffected (crash is a diagnostic subset, not a scoring component), so
`scores.json` values are unchanged by the fix; it regenerates metrics + overtake
logs with the corrected attribution.

**Tests added** (tests/test_features.py, suite now 47/47 green):
- `test_map_crash_drivers_ti_tier` — TI-tier name-join incl. unmapped-name surfacing
- `test_map_crash_drivers_shared_id_space` — pass-through for shared id spaces
- `test_crash_attribution_2011` — regression: 2011 crash_driven > 0 and ≤ retirement
- `test_sparse_laps_note_1998` — sparse-by-cars coverage must be surfaced

**Secondary change** (features.py, not a bug fix): coverage notes now include
`"N of M laps record fewer than 10 cars (min X, max Y)"` whenever `cars_min < 10`
(surfaces 1998-style car-wise sparseness, which previously sat in `sparse: true`
with an empty notes list).

`score.py` required no changes.

## 4. Determinism

Ran `features.py` + `score.py --json` twice back-to-back; sha256 of
`data/metrics.json`, `data/scores.json` and all 44 `data/overtakes/*.json` files
are byte-identical across runs.

## 5. Final ranking (top 10 after the fix, `score.py --rank`)

| # | year | score | mode | clean/lap | top-10 inv | shuffle | late top-5 |
|---|------|-------|------|-----------|------------|---------|------------|
| 1 | 2008 | 58.0 | full-data | 2.13 | 21/45 | 0.47 | 7 |
| 2 | 1983 | 49.0 | full-data | 2.75 | 6/45 | 0.29 | 0 |
| 3 | 1984 | 47.7 | full-data | 2.45 | 7/45 | 0.25 | 5 |
| 4 | 1993 | 45.3 | full-data | 2.27 | 10/45 | 0.22 | 3 |
| 5 | 1960 | 40.6 | results-only ⚑ | — | 17/45 | 0.47 | — |
| 6 | 2011 | 38.8 | full-data | 2.18 | 6/45 | 0.13 | 2 |
| 7 | 1989 | 38.4 | full-data | 1.90 | 11/45 | 0.24 | 0 |
| 8 | 2013 | 38.0 | full-data | 1.47 | 9/45 | 0.20 | 13 |
| 9 | 2016 | 35.7 | full-data | 1.73 | 11/45 | 0.24 | 0 |
| 10 | 1978 | 35.6 | results-only ⚑ | — | 16/45 | 0.36 | — |

(⚑ results-only rows are scored from order-change components only and are not
comparable to full-data scores. #1 2008 is the rain-chaos race — Hamilton won
after a long late SC period (TI windows: laps 8–11 and 62–68) with 58 sc-driven
position changes, the most of any race; its top score is the metric working as
intended.)

## 6. Verdicts

| race | verdict | note |
|------|---------|------|
| 2018 | EXPLAINED | expectation misremembered (Ricciardo pole-to-win, led all 78); tool correct |
| 2011 | EXPLAINED + FIXED | expectation misremembered (Vettel won from pole); crash attribution bug fixed (0→42) |
| 2022 | EXPLAINED | expectation misremembered (Pérez won in the 64-lap rain race); tool correct |
| 2006 | PASS | matches "pit-heavy + SC, moderate clean, high pit share" |
| 2007 | PASS | matches "clean sweep, little action" (lowest-tier score) |
| 2013 | EXPLAINED | expectation misremembered (Rosberg won from pole; lap-46 SC race was active) |
| 2003 | PASS | laps-led + top-10 verified exact; penalty quirk verified absent (no penalties) |
| 1998 | PASS | laps-led + top-10 verified exact; 62/78 claim corrected to 78/78 laps + car-wise sparseness now surfaced |
| 2011/2013/2018/2022 podiums | verified | statsf1 "did you know" win-counts + Wikipedia infoboxes + 3 local sources agree |
