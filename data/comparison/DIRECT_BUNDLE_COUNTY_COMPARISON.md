# County-Level Comparison: `bundle_measles/dist/measles_direct.parquet` vs. VMoC Subnational & State Report Tables

Comparison of the county-level dataset (`dataset == "county"`, `1,423` total rows; `841` rows in `2025–2026` across `31` US jurisdictions) in [`direct_scrapers/data/bundle_measles/dist/measles_direct.parquet`](../../direct_scrapers/data/bundle_measles/dist/measles_direct.parquet) against:
1. [`data/tables/subnational_county_department_cases_by_report.csv`](../tables/subnational_county_department_cases_by_report.csv) (`2,110` US subnational observations across `9` states, `2025-03-04` – `2026-12-06`)
2. [`data/tables/us_state_cases_by_report.csv`](../tables/us_state_cases_by_report.csv) (`3,646` state-report observations through `2026-12-06`)

Reproducible comparison script: [`scripts/08_compare_direct_bundle_counties.py`](../../scripts/08_compare_direct_bundle_counties.py).

## Generated Comparison Tables (`data/comparison/`)
- [`county_direct_bundle_vs_vmoc_subnational.csv`](county_direct_bundle_vs_vmoc_subnational.csv) — `881` unioned `(county_fips, period)` rows across `measles_direct.parquet` and VMoC's US subnational report table.
- [`county_sums_direct_bundle_vs_vmoc_state.csv`](county_sums_direct_bundle_vs_vmoc_state.csv) — All `48` registry jurisdictions comparing period-aligned county sums from `measles_direct.parquet` against both the bundle's own state totals (`dataset == "state"`) and VMoC's `us_state_cases_by_report.csv` (`2026-12-06`).

---

## 1. Comparison vs. `subnational_county_department_cases_by_report.csv`

### Breadth of Subnational Coverage
- **`measles_direct.parquet` (`dataset == "county"`) covers `31` US jurisdictions**, including **`24` states/cities with zero county rows in `subnational_county_department_cases_by_report.csv`**: `pa` (`1,864` cases across `46` counties), `wi` (`1,668` across `35` positive / `72` reported counties), `sc` (`997` across `7` counties), `ut` (`725` across `13` LHDs), `ny` (`365` across `27` counties), `ky` (`302` across `17` counties), `wa` (`58` across `8` counties), `mi` (`54` across `14` positive / `83` counties), `mo` (`44` across `15` counties), `mt` (`47` across `10` counties in 2025–2026), `il` (`32` across `9` counties), `sd` (`28` across `7` counties in 2025–2026), `co` (`27` across `9` counties), `de` (`26` in `1` county), `nc` (`24` across `10` positive / `100` counties), `id` (`24` across `7` counties), `va` (`23` active-window cases across `5` positive / `133` localities), `vt` (`15` in Orleans County), `wy` (`13` across `3` counties), `tn` (`11` across `4` positive / `12` PH regions), `nyc` (`8` across `3` positive / `5` boroughs), `me` (`6` across `2` counties), `ak` (`2` across `2` boroughs), and `nv` (`2` in 2025 across `2` counties, plus `2011–2024` history).
- **`subnational_county_department_cases_by_report.csv` covers `9` US states** (featured on focal outbreak slides in weekly VMoC decks):
  - **7 states overlap** (`fl`, `in`, `ks`, `mn`, `nm`, `oh`, `tx`), with **6 states** overlapping on the same outbreak year (`fl`, `in`, `ks`, `mn`, `oh`, `tx`; for `nm`, VMoC's subnational slides cover the **2025** outbreak through `2025-07-27` [`7` counties, e.g. Lea `67`, Luna `14`], whereas NMDOH's current live Power BI dashboard reports **2026 YTD** [`18` cases across `4` positive / `33` counties]).
  - **2 states appear only in VMoC's subnational table**: `Arizona` (`15` counties through `2026-09-27`; AZDHS subsequently removed county-level entities from its public Power BI semantic model, leaving only statewide KPIs = `345`) and `Oklahoma` (not in the 48-source `admin1` registry).

### County-by-County Quantitative Agreement (`N = 127` Matched Numeric County-Period Pairs)
- **All `127` matched numeric `(county, period)` pairs**: **`r = 0.9813`**, **`MAE = 2.63` cases**, **`85 / 127` (`66.9%`) exact matches**, **`109 / 127` (`85.8%`) within ±2 cases**.
- **Contemporaneous / finalized pairs (`N = 88`: 2025 TX & KS + Dec 2026 IN & MN)**: **`r = 0.9956`**, **`MAE = 1.38` cases**, **`61 / 88` (`69.3%`) exact**, **`79 / 88` (`89.8%`) within ±2 cases**.

| State | Period | Direct Update (`sum`) | Latest VMoC County Slide | Matched Numeric Counties | Pearson `r` | MAE (cases) | Exact / Within ±2 | Notes on Differences |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Kansas** | `2025` | `2026-04-02` (`71`) | `2025-07-27` (`71`) | `5` (+`4` suppressed in both) | `1.0000` | `0.00` | `5/5` / `5/5` | Identical counts on all 5 unsuppressed counties (`Gray 29, Haskell 19, Stevens 10, Pawnee 7, Kiowa 6`) and identical `"1-5"` suppression on small counties |
| **Texas** | `2026` | `2026-09-16` (`192`) | `2026-08-02` (`189`) | `11` | `1.0000` | `0.09` | `10/11` / `11/11` | `10/11` exact (including `Hudspeth 136`, `El Paso 24`, `Harris 7`); `Travis +1` (`2` vs `1`) + `3` small counties added Aug–Sep |
| **Texas** | `2025` | `2026-09-16` (`804`) | `2025-07-27` (`764`) | `37` | `0.9999` | `0.30` | `30/37` / `36/37` | Exact on major West Texas counties (`Gaines 414`, `Terry 60`, `Lubbock 53`, `Dawson 33`); `+40` late-summer 2025 cases across `14` non-focal counties in DSHS final PDF |
| **Florida** | `2026` | `2026-12-05` (`164`) | `2026-06-28` (`15`–`16` cos.) | `16` | `0.9999` | `0.56` | `12/16` / `15/16` | `Collier` grew `+6` (`107` -> `113`) after VMoC stopped FL county slides in June 2026; `12/16` counties exact |
| **Minnesota** | `2026` | `2026-12-10` (`309`) | `2026-12-06` (`245`) | `15` | `0.9996` | `4.20` | `9/15` / `11/15` | Active Dec 6 -> Dec 10 surge (`+64` total, led by `Todd County` `211` -> `259` [`+48`]) |
| **Indiana** | `2026` | `2026-12-08` (`399`) | `2026-12-06` (`349`) | `31` | `0.9945` | `1.52` | `17/31` / `27/31` | Active Dec 6 -> Dec 8 growth (`+50` vs county slide, led by `Parke +13`, `LaGrange +11`, `Allen +7`) + `3` newly affected counties |
| **Ohio** | `2026` | `2026-12-08` (`496`) | `2026-08-23` (`99`) | `12` | `0.7552` | `16.92` | `2/12` / `4/12` | VMoC published a single Aug 23 county table (`99` cases, `12` counties); ODH grew by `+397` cases across `34` counties by Dec 8 (`Wayne +62`, `Geauga +53`, `Ashtabula +42`) |

---

## 2. Comparison of County Sums vs. `us_state_cases_by_report.csv`

### Internal & Cross-Source Completeness (`31` Jurisdictions with County Data)
- **Internal consistency (`sum(county)` vs. direct scraper `data_state` total)**:
  - **`26 / 31` (`83.9%`) match to the exact integer (`diff == 0`)**, and **`29 / 31` (`93.5%`) match within ±1 case** (`mn`: `309` vs `310` [`-1` unassigned county]; `vt`: `15` Orleans County vs `16` statewide [`-1`]; `tx`: `804+192 = 996` county sum vs `803+192 = 995` state total [`+1`]).
  - Only **`2 / 31`** have `|county_sum - direct_state| > 1`, both due to intentional upstream dashboard design:
    1. **Kansas (`ks`)**: `71` unsuppressed county sum vs `91` statewide (`-20`), because KDHE suppresses `8` counties with `"1-5"` cases (`2.5` cases/county average).
    2. **Virginia (`va`)**: `23` county-map sum vs `241` statewide (`-218`), because VDH's `County Map (2)` defaults its interactive onset filter to the trailing 28-day active outbreak window (`11/14/2026 – 12/12/2026`), whereas `Case KPI` (`241`) is full 2026 YTD.
- **Agreement against `us_state_cases_by_report.csv` (`2026-12-06` latest VMoC report)**:
  - Across all **31** jurisdictions with county data, period-aligned county sums correlate with VMoC state totals at **`r = 0.9937`** (`8,825` direct county-summed cases vs `8,571` VMoC aligned state cases; net `+254`).
  - **`16 / 31` (`51.6%`) jurisdictions match VMoC's `2026-12-06` state count within ±1 case** (`co 27`, `de 26`, `id 24`, `il 32 vs 31`, `me 6`, `mt 47`, `nc 24 vs 23`, `nm 18 vs 19`, `nv 2`, `nyc 8`, `sd 28 vs 27`, `tn 11`, `tx 996 vs 997`, `ut 725`, `vt 15 vs 16`, `wa 58`).
  - Remaining differences vs. `us_state_cases_by_report.csv` decompose cleanly into four causes:
    1. **Post-`2026-12-06` outbreak growth (`2026-12-08` to `2026-12-11` live scrapes)**: `wi` (`1,668` vs `1,432` confirmed + `31` probable [`+236` vs confirmed, `+205` vs total]), `mn` (`309` vs `245` [`+64`]), `pa` (`1,864` vs `1,804` [`+60`]), `in` (`399` vs `350` [`+49`]), `ky` (`302` vs `262` [`+40`]), `ny` (`365` vs `344` [`+21`]), `wy` (`13` vs `6` [`+7`]), `mi` (`54` vs `49` [`+5`]), `mo` (`44` vs `41` [`+3`]).
    2. **Case definition (`CONFIRMED + PROBABLE` vs. `CONFIRMED` only)**: `fl` (`171` Merlin 2025+2026 county sum = `7` [2025] + `164` [2026], which **exactly equals** VMoC's `7` [2025] + `150` confirmed + `14` probable = **`171`**!).
    3. **Dashboard date/outbreak scope**: `va` (`-210`, trailing 28-day map filter), `sc` (`997` Upstate outbreak confirmed dashboard vs `1,005` VMoC 2025–2026 statewide total including `8` non-outbreak cases), `oh` (`496` ODH rolling 365-day onset window `Dec 8, 2025 – Dec 8, 2026` vs `501` full 2025–2026 cumulative / `456` 2026 YTD), `ak` (`2` May 2025 regional bulletin vs `4` full-year 2025).
    4. **Small-cell county suppression**: `ks` (`71` unsuppressed vs `91` 2025 state total; `-20` across `8` suppressed `"1-5"` counties).

### Coverage Gap in Upstream County Reporting (`17` Registry Jurisdictions Without `data_county`)
- The `17` registry jurisdictions whose public dashboards/pages do not publish county-level counts account for **`828` of VMoC's `9,806` registry-state cumulative confirmed cases (`8.4%`)** and **`488` of `7,534` 2026 confirmed cases (`6.5%`)** — meaning **`measles_direct.parquet`'s county data covers jurisdictions representing `91.6%` of cumulative (`93.5%` of 2026) US measles cases**.
- Largest jurisdictions lacking live upstream county tables: `az` (`345` cumulative / `123` in 2026), `ia` (`99` / `90`), `ca` (`86` / `60`), `md` (`77` / `74`), `nd` (`74` / `38`, retired 2025 Power BI key), `or` (`61` / `60`), and `ga` (`38` / `28`).
