# Yale VMoC Measles Archive & Extracted Datasets (2025–2026)

This directory contains structured quantitative datasets (`data/tables/`) and unstructured narrative JSON files (`data/json/`) scraped from the **90 Yale School of Public Health Virtual Medical Operations Center (VMoC) Measles Special Reports** (`2025-03-04` through `2026-12-06`, `1,653` slides total) archived in `../raw/`.

---

## 1. Raw Report Archive (`../raw/`)

- **`raw/*.pdf` & `raw/*.pptx`** — All 90 archived VMoC Measles Special Reports (`1,653` total slides):
  - `2026-12-06_speakerdeck_ac9ce4975475_vmoc-measles-americas.pdf`: Native PDF downloaded from the YSPH VMoC SpeakerDeck collection.
  - `2026-08-30_email_...pptx` through `2026-11-29_email_...pptx` (12 native `.pptx` files + 1 native `.pdf` `2026-10-11_email_...pdf`): Native email-distributed VMoC presentations covering August 30 – November 29, 2026.
  - `2025-03-04_slideshare_...pdf` through `2026-08-23_slideshare_...pdf` (76 files): High-resolution (`2048px`) compiled archival PDFs from the YSPH VMoC SlideShare series (`YALE-ESF8--VMOC`).
- **`raw/slideshare_transcripts/*.json`** — Verbatim SlideShare HTML transcripts, JSON-LD publication metadata, and 2048px slide asset URLs for all 76 SlideShare decks.
- **`raw/manifest.csv` & `raw/manifest.json`** — Master inventory with report dates, publication timestamps, source URLs, slide counts, file sizes, and SHA-256 checksums across all 90 reports.
- **`raw/other_vmoc_presentations_catalog.csv`** — Reference catalog of the 53 historical non-measles VMoC presentations (2012–2025) hosted on the same SlideShare profile.

---

## 2. Quantitative Structured Tables (`data/tables/`)

All tables are UTF-8 CSV files keyed by `report_date` (`YYYY-MM-DD`), `report_id`, `source_slide`, and standardized geographic identifiers:

| File | Rows | Report Dates | Geographic Level & Scope |
|---|---:|---:|---|
| `master_geography_time_panel.csv` | 9,499 | 90 | Harmonized long-format panel combining `country`, `admin1` (states/provinces/departments), and `admin2` (US counties/LHDs) across time |
| `americas_country_morbidity_by_report.csv` | 942 | 61 | PAHO / Americas country-level confirmed cases (2025, 2026, cumulative), hospitalizations, deaths, and weekly deltas (`2025-08-17` – `2026-12-06`) |
| `us_state_cases_by_report.csv` | 3,646 | 90 | Complete US State (+ DC + NYC) longitudinal panel across all 90 reports (`2025-03-04` – `2026-12-06`), including 2025/2026 confirmed & probable cases, new cases, hospitalizations, deaths, and kindergarten MMR coverage |
| `canada_province_cases_by_report.csv` | 760 | 81 | Canadian provinces and territories (2025 confirmed/probable/total, 2026 total, cumulative 2025–2026, and weekly deltas) |
| `mexico_state_cases_by_report.csv` | 1,713 | 66 | All 32 Mexican states (2025 & 2026 confirmed and probable cases, cumulative confirmed cases, new cases, and deaths) |
| `subnational_county_department_cases_by_report.csv` | 2,438 | 72 | US county-level tables (TX, NM, KS, OK, AZ, FL, OH, IN, MN) and Latin American department-level tables (Bolivia, Guatemala, Peru), including county MMR vaccination rates and departmental incidence/deaths |
| `utah_wastewater_surveillance_by_report.csv` | 185 | 26 | Utah Local Health Department wastewater measles sample dates and detection statuses (`2026`) |
| `demographics_and_vaccination_by_report.csv` | 550 | 74 | Age-group and MMR vaccination-status distributions by geography and report date |
| `data_point_sources.csv` | 10,234 | 90 | 1-to-1 provenance and upstream citation table for every extracted quantitative data point (`master_geography_time_panel` + `utah_wastewater` + `demographics`), recording VMoC report/slide provenance, verbatim slide `SOURCE:` text, embedded row/slide hyperlinks, upstream public health agency, and canonical dashboard URL |
| `jurisdiction_source_registry.csv` | 78 | — | Deduplicated directory of official national, state, provincial, and wastewater public health agencies and dashboard URLs harvested from embedded hyperlinks across the VMoC decks |

---

## 3. Non-Structured Text JSON Files (`data/json/`)

- **`data/json/reports/<report_id>.json`** (90 files) — One structured JSON document per report containing:
  - Report metadata (`report_id`, `report_date`, `published_utc`, `source_platform`, `title`, `description`, `source_url`, `archived_pdf`, `slide_count`)
  - Extracted qualitative attributes (`emergency_type`, `risk_assessment` across 4 dimensions, `geographies_mentioned`, `contributors`)
  - `slides`: Array of slide objects (`slide_number`, `slide_title`, `slide_category`, `geographies_mentioned`, `narrative_sections` with headed prose & bullet points stripped of raw numeric table noise, `narrative_text_clean`, and `full_slide_text`)
- **`data/json/vmoc_measles_text_corpus.json`** — Complete 90-report JSON array in chronological order.
- **`data/json/vmoc_measles_slides.jsonl`** — Flat slide-level JSON Lines (`1,653` records) for text search, NLP, or RAG pipelines.

---

## 4. Reproducible Pipeline (`../scripts/`)

1. `scripts/01_archive_raw_reports.py` — Builds `raw/` PDFs/PPTXs, raw transcripts, and SHA-256 manifests (`--ingest-staging` renames and archives staged presentations).
2. `scripts/02_extract_quantitative_tables.py` — Scrapes and harmonizes all quantitative CSV tables in `data/tables/`.
3. `scripts/03_extract_unstructured_json.py` — Parses non-structured narrative text into `data/json/`.
4. `scripts/04_validate_archive_and_data.py` — Runs slide-count checks, SHA-256 verification, arithmetic reconciliations, and JSON schema assertions.
5. `scripts/05_compare_with_pophive.py` — Benchmarks VMoC quantitative tables against PopHIVE CDC and JHU Measles Tracker series.
6. `scripts/06_sync_speakerdeck_weekly.py` — Incremental SpeakerDeck monitor (scheduled at 5:00 AM ET via `.github/workflows/sync_speakerdeck_reports.yml`) that downloads newly published reports and appends extracted rows/slides/sources to `raw/`, `data/tables/`, and `data/json/`.
7. `scripts/07_extract_data_point_sources.py` — Extracts embedded per-row/per-slide hyperlinks and `SOURCE:` citations to build `data/tables/data_point_sources.csv` and `data/tables/jurisdiction_source_registry.csv`.
