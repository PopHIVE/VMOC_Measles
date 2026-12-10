# Quantitative Comparison: Yale VMoC Measles Outputs vs. PopHIVE (CDC & JHU Measles Tracker)

Comparison of the **90 scraped Yale VMoC Measles Special Reports** (`2025-03-04` – `2026-12-06`, `1,653` slides) against **PopHIVE's measles bundle** (`PopHIVE/Ingest/data/bundle_measles/dist/`, updated through `2026-12-05`) and upstream **JHU CSSE Measles Tracking Team** data (`CSSEGISandData/measles_data`).

## Comparison Output Files (`data/comparison/`)
- `national_timeseries_vmoc_vs_pophive.csv` — All 90 VMoC report dates aligned against PopHIVE CDC Published, PopHIVE CDC Onset-Week, PopHIVE CDC NNDSS, PopHIVE JHU, and Raw Upstream JHU CSSE.
- `state_latest_vmoc_vs_pophive.csv` — Cross-sectional comparison across all 50 US states + DC as of `2026-12-06` (`2025`, `2026`, `2025–2026` cumulative, and MMR coverage).
- `state_longitudinal_vmoc_vs_pophive.csv` — Full state-by-report-date longitudinal comparison across all 90 reports.
- `county_vmoc_vs_pophive_jhu.csv` — `1,977` matched county-report observations (`155` unique county-period pairs) comparing VMoC county counts and kindergarten MMR rates against PopHIVE JHU county cases and WaPo/HealthMap MMR coverage.
- `demographics_vmoc_vs_pophive_cdc.csv` — National age-group, MMR vaccination-status, and hospitalization percentage comparisons against PopHIVE `measles_cases_by_age.parquet`.

## Key Quantitative Takeaways
1. **National Trajectory (`N = 90` report dates)**:
   - `VMoC vs. Raw JHU CSSE`: `r = 0.99876`, `MAE = 36.9` cases (`9,824` VMoC confirmed + `48` probable = `9,872` vs. `9,882` Raw JHU lab-confirmed on `2026-12-06`).
   - `VMoC vs. Patched PopHIVE JHU`: `r = 0.99872`, `MAE = 47.3` cases (`9,824` vs. `9,844`).
   - `VMoC vs. PopHIVE CDC Weekly Published`: `r = 0.99807`, `MAE = 81.3` cases; exact `2,289` match for finalized 2025, while VMoC leads CDC in real time on **95.6% of report dates** (reaching a **`+592` case lead** during the Dec 2026 surge: `7,535` vs. `6,943`).
   - `VMoC vs. PopHIVE CDC NNDSS`: `r = 0.99669`, `MAE = 361.8` cases; NNDSS lags VMoC by **`-1,529` cumulative cases** by Dec 2026 (`8,295` vs. `9,824`).
2. **State Agreement (`2026-12-06`, 50 states + DC)**:
   - `r = 0.99994` vs. patched PopHIVE JHU (**45/51 states within ±1 case**) and `r = 0.99987` vs. Raw JHU CSSE (**45/51 states within ±1 case**).
   - Benchmarking uncovered and resolved a sub-state health district & `"Unknown County, <State>"` FIPS drop bug in `PopHIVE/Ingest/data/measles_jhu/ingest.R` (which had omitted **136 cases**, including all 90 of Iowa's 2026 cases, while retaining 36 superseded Sept–Nov 2026 Maryland placeholder rows).
   - Year-boundary shifts in SC (`333` vs. `159` in 2025; `672` vs. `846` in 2026 -> both `1,005`), UT (`197` vs. `142`; `528` vs. `583` -> both `725`), and AZ (`222` vs. `195`; `123` vs. `150` -> both `345`) stem from VMoC/CDC using MMWR onset year vs. PopHIVE JHU using public report date.
3. **County Agreement (`N = 1,977` observations across `155` county-period pairs)**:
   - `r = 0.99881`, **`MAE = 0.54` cases**, `95.5%` within ±2 cases, and `0`-case difference on top outbreak counties (e.g., Gaines TX `414`, Mohave AZ `285`, Todd MN `211`, Hudspeth TX `136`, LaGrange IN `71`, Lea NM `67`).
   - Source erratum: the VMoC Southwest US briefs of `2025-03-30` and `2025-04-06` (slide 9) print the Eddy and Lea NM case counts in each other's rows (`Eddy 42 (+1)` / `Lea 2`; `Eddy 52 (+6)` / `Lea 2`). `02_extract_quantitative_tables.py` swaps them back (`SUBNATIONAL_SOURCE_ERRATA`), so Lea reads `40 → 41 → 42 → 52 → 53` and Eddy reads `2` throughout.
4. **Age, Vaccination & Hospitalizations**:
   - Within `0.0–1.0` percentage points of PopHIVE's `measles_cases_by_age.parquet` on `2026-12-06` (`<5y`: `18.0%` vs `18.00%`; `5-19y`: `40.0%` vs `39.77%`; `20+y`: `41.0%` vs `41.74%`; `1 dose`: `2.0%` vs `2.00%`; `2 doses`: `2.0%` vs `2.00%`; `Hospitalized`: `11.0%` vs `11.16%`).
