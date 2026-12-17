# Which Monaco GP regulation era produced the most interesting races?

**Short answer: the Turbo era (1977–1987).** On the 0–100 interest score it leads
every era with full lap data (mean **35.6**, median 34.3, best race 1983 at 48.95),
and it had the highest rate of clean, on-track overtakes per lap (**1.61**) of any
era — the 2.4L V8 era (2006–2013) is a close second (mean 32.0, 1.56 clean overtakes/lap)
and contains the single most interesting Monaco in the dataset: **2008 (57.98)**.

This document summarises the era ranking produced by `eras.py` from
`data/scores.json` + `data/metrics.json` (72 Monaco Grands Prix, 1950–2026).
All numbers below are generated output — regenerate with `.venv/bin/python eras.py --json`.

## How eras are ranked

Monaco races are grouped into nine technical-regulation eras (definitions are
editorial judgments about engine/chassis regulations, kept in `config.yaml` so they
can be changed and the ranking re-run). Because lap-level data only exists from 1982
onwards, two rankings are reported:

- **Ranking A — order change (all 72 races, all 9 eras).** Mean top-10
  grid→finish inversions per race. Comparable across every era back to 1950, but
  blind to *how* positions changed (overtakes vs. pits/attrition).
- **Ranking B — interest score (full-data eras only).** Mean 0–100 score, which
  combines clean on-track overtakes per lap (40%), top-10 inversion ratio (35%),
  top-10 shuffle (15%) and late-race top-5 changes (10%). Position changes caused
  by crashes, retirements, pits and safety cars are excluded from the "clean
  overtakes" component and attributed separately. Eras with fewer than
  `min_full_races: 3` full-data races are flagged **THIN** and never ranked
  against scored eras.

Score components normalise across full-data races; weights and exclusion toggles
live in `config.yaml`. Full methodology: [README.md](README.md).

## Era definitions

| Era | Years | Races | Full-data races |
|---|---|---:|---:|
| Early F1 (2.5L NA / 1.5L SC) | 1950–1960 | 7 | 0 |
| 1.5-litre formula | 1961–1965 | 5 | 0 |
| 3-litre NA era | 1966–1976 | 11 | 0 |
| Turbo era (ground effect + turbo) | 1977–1987 | 11 | 6 |
| Semi-auto & TC/ABS era | 1988–1993 | 6 | 6 |
| Modern aero era (V8/V10, no TC) | 1994–2005 | 12 | 12 |
| 2.4L V8 era | 2006–2013 | 8 | 8 |
| V6 turbo-hybrid era | 2014–2025 | 11 | 11 |
| New regulations | 2026 | 1 | 1 |

## Ranking B — interest score (full-data eras)

| # | Era | Mean score | Median | Clean overtakes/lap | Best race |
|---:|---|---:|---:|---:|---|
| 1 | Turbo era (1977–1987) | **35.6** | 34.3 | 1.61 | 1983 — 48.95 |
| 2 | 2.4L V8 era (2006–2013) | **32.0** | 31.9 | 1.56 | 2008 — 57.98 |
| 3 | Semi-auto & TC/ABS era (1988–1993) | **24.2** | 20.1 | 1.32 | 1993 — 45.32 |
| 4 | Modern aero era (1994–2005) | **21.4** | 19.9 | 0.87 | 2005 — 33.25 |
| 5 | V6 turbo-hybrid era (2014–2025) | **17.1** | 16.2 | 0.88 | 2016 — 35.70 |
| — | New regulations (2026) **THIN** | 17.1 | 17.1 | 0.51 | 2026 — 17.07 |

The 2026 "New regulations" era is a single race (THIN) — shown for completeness,
not ranked.

## Ranking A — top-10 order change (all eras)

Mean top-10 inversions per race, grid → finish. Available for every race, so the
pre-1982 eras join in — but THIN eras (no full-data races) are flagged, and order
change alone doesn't distinguish racing from strategy/attrition.

| # | Era | Inversions/race | Top-10 shuffle | Note |
|---:|---|---:|---:|---|
| 1 | 1.5-litre formula (1961–1965) | **10.8** | 0.286 | THIN (5 races, results-only) |
| 2 | Modern aero era (1994–2005) | **9.4** | 0.245 | |
| 3 | Turbo era (1977–1987) | **8.9** | 0.241 | |
| 4 | 2.4L V8 era (2006–2013) | **8.2** | 0.183 | |
| 5 | 3-litre NA era (1966–1976) | **6.5** | 0.211 | THIN (11 races, results-only) |
| 6 | V6 turbo-hybrid era (2014–2025) | **6.1** | 0.135 | |
| 7 | Early F1 (1950–1960) | **6.0** | 0.244 | THIN (7 races, results-only) |
| 8 | Semi-auto & TC/ABS era (1988–1993) | **5.7** | 0.134 | |
| 9 | New regulations (2026) | **3.0** | 0.067 | THIN (1 race) |

## What the data shows

- **The turbo era is the passing peak.** 1.61 clean overtakes per lap — nearly
  double the modern-aero and hybrid eras — plus solid order churn (8.9/race).
  Ground-effect turbo cars made Monaco hard to pass, so the races that *did*
  produce overtakes were genuinely thrilling. Six of its eleven races have full
  lap data; the other five (1977–1981) are results-only.
- **The 2006–2013 V8 era is the closest rival** (32.0 mean, 1.56 clean/lap) and
  holds the dataset's best race, 2008 (57.98) — the highest-scoring Monaco of
  all 72.
- **Modern aero (1994–2005) churns order without racing it.** Second-highest
  inversions per race (9.4) but only 0.87 clean overtakes/lap: position changes
  came from strategy, pits and attrition rather than on-track passing. Its mean
  interest score (21.4) reflects exactly that.
- **The hybrid era (2014–2025) is processional.** Lowest order churn of the
  scored modern eras (6.1 inversions/race, 0.135 shuffle) and 0.88 clean
  overtakes/lap. Its best race, 2016 (35.70), is the only hybrid-era race in the
  overall top ten.
- **The 1.5-litre era tops Ranking A but can't be trusted.** 10.8 inversions/race
  over five results-only races (THIN) — early-Sixties Monaco order genuinely
  swung, but without lap data we can't say how much was racing vs. attrition.
- **2026 (new regulations) is one race and too early to call** — 17.07, low
  churn (3.0 inversions, 0.51 clean/lap).

## The most interesting Monacos overall (top 10)

| # | Year | Score | Data tier |
|---:|---:|---:|---|
| 1 | 2008 | 57.98 | TracingInsights lap data |
| 2 | 1983 | 48.95 | TracingInsights lap data |
| 3 | 1984 | 47.69 | TracingInsights lap data |
| 4 | 1993 | 45.32 | TracingInsights lap data |
| 5 | 1960 | 40.61 | results-only ⚑ |
| 6 | 2011 | 38.75 | TracingInsights lap data |
| 7 | 1989 | 38.38 | TracingInsights lap data |
| 8 | 2013 | 37.99 | TracingInsights lap data |
| 9 | 2016 | 35.70 | TracingInsights lap data |
| 10 | 1978 | 35.56 | results-only ⚑ |

⚑ results-only: scored on grid→finish order change alone (no lap data), so not
directly comparable with full-data scores. Per-race overtake timeline charts for
every scored race are in [`reports/`](reports/) (e.g.
[1983](reports/1983.png), [2008](reports/2008.png)); dataset validation against
independent sources is in [`reports/validation.md`](reports/validation.md).

The bottom of the table is just as instructive: **2024 scores 0.00** — verified
genuine, not a data artifact. Leclerc took pole and won, and the top ten finished
in exact grid order (four cars were DNS and never started). 1950 (the first
edition) and 1969 also score near zero.

## Coverage and caveats

- **72 races, 1950–2026.** No Monaco was held in 2020 (cancelled); 1951–1954 are
  absent from the source datasets used.
- **Data tiers** (see `data/availability.csv`): Fast-F1 official timing for
  8 races (2018–2019, 2021–2026, via F1 TV), TracingInsights lap positions for
  36 races (1982–2017), results-only for 28 races (1950, 1955–1981). Results-only
  races are flagged everywhere and excluded from Ranking B.
- **Era boundaries are editorial.** They reflect engine/chassis regulation
  changes, not F1's own categorisation; adjust `eras.definitions` in `config.yaml`
  and re-run `eras.py` to test alternatives.
- **"Interesting" is a proxy.** Clean overtakes + order change + late-race
  movement capture a lot of watchability, but not everything (weather drama,
  championship context, driver duels). Treat the ranking as a data-driven lens,
  not ground truth.
- Monaco-specific. These findings say nothing about other circuits.
