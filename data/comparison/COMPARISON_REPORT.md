# Quantitative Comparison: Yale VMoC Measles Outputs vs. PopHIVE (CDC & JHU Measles Tracker)

Comparison of the **77 scraped Yale VMoC Measles Special Reports** (`2025-03-04` – `2026-12-06`) against **PopHIVE's production measles bundle** (`PopHIVE/Ingest/data/bundle_measles/dist/`, updated through `2026-12-05`) and upstream **JHU CSSE Measles Tracking Team** data (`CSSEGISandData/measles_data`).

## Comparison Output Files (`data/comparison/`)
- `national_timeseries_vmoc_vs_pophive.csv` — All 77 VMoC report dates aligned against PopHIVE CDC Published, PopHIVE CDC Onset-Week, PopHIVE CDC NNDSS, PopHIVE JHU, and Raw Upstream JHU CSSE.
- `state_latest_vmoc_vs_pophive.csv` — Cross-sectional comparison across all 50 US states + DC as of `2026-12-06` (`2025`, `2026`, `2025–2026` cumulative, and MMR coverage).
- `state_longitudinal_vmoc_vs_pophive.csv` — Full state-by-report-date longitudinal comparison (`2,786` non-zero state-date observations).
- `county_vmoc_vs_pophive_jhu.csv` — `1,771` matched county-report observations comparing VMoC county counts and kindergarten MMR rates against PopHIVE JHU county cases and WaPo/HealthMap MMR coverage.
- `demographics_vmoc_vs_pophive_cdc.csv` — National age-group, MMR vaccination-status, and hospitalization percentage comparisons against PopHIVE `measles_cases_by_age.parquet`.

## Key Quantitative Takeaways
1. **National Trajectory (`N = 77` report dates)**:
   - `VMoC vs. Raw JHU CSSE`: `r = 0.99751`, `MAE = 37.9` cases (`9,824` VMoC confirmed + `49` probable = `9,873` vs. `9,882` Raw JHU lab-confirmed on `2026-12-06`).
   - `VMoC vs. PopHIVE JHU`: `r = 0.99742`, `MAE = 51.8` cases (`9,824` vs. `9,733`).
   - `VMoC vs. PopHIVE CDC Weekly Published`: `r = 0.99673`, `MAE = 57.4` cases; exact `2,289` match for finalized 2025, while VMoC leads CDC in real time on **94.8% of report dates** (reaching a **`+592` case lead** during the Dec 2026 surge: `7,535` vs. `6,943`).
   - `VMoC vs. PopHIVE CDC NNDSS`: `r = 0.99353`, `MAE = 322.8` cases; NNDSS lags VMoC by **`-1,529` cumulative cases** by Dec 2026 (`8,295` vs. `9,824`).
2. **State Agreement (`2026-12-06`, 50 states + DC)**:
   - `r = 0.99938` vs. PopHIVE JHU (**42/51 states within ±1 case**) and `r = 0.99987` vs. Raw JHU CSSE (**45/51 states within ±1 case**).
   - Identified an ingestion truncation bug in `PopHIVE/Ingest/data/measles_jhu/ingest.R`: unlisted `"Unknown County, <State>"` 2-digit FIPS codes get padded to `"000XX"` and dropped by `filter(state_fips != "00")`, omitting **136 cases** from `measles_state.parquet` (including **all 90 of Iowa's 2026 cases**).
   - Year-boundary shifts in SC (`333` vs. `159` in 2025; `672` vs. `846` in 2026 -> both `1,005`), UT (`197` vs. `142`; `528` vs. `583` -> both `725`), and AZ (`222` vs. `195`; `123` vs. `150` -> both `345`) stem from VMoC/CDC using MMWR onset year vs. PopHIVE JHU using public report date.
3. **County Agreement (`N = 1,771` observations)**:
   - `r = 0.99821`, **`MAE = 0.62` cases**, `95.3%` within ±2 cases, and `0`-case difference on 20 of the top 22 counties (e.g., Gaines TX `414`, Mohave AZ `285`, Todd MN `211`, Hudspeth TX `136`, LaGrange IN `71`, Lea NM `67`).
4. **Age, Vaccination & Hospitalizations**:
   - Within `0.0–1.0` percentage points of PopHIVE's `measles_cases_by_age.parquet` on `2026-12-06` (`<5y`: `18.0%` vs `18.00%`; `5-19y`: `40.0%` vs `39.77%`; `20+y`: `41.0%` vs `41.74%`; `1 dose`: `2.0%` vs `2.00%`; `2 doses`: `2.0%` vs `2.00%`; `Hospitalized`: `11.0%` vs `11.16%`).
