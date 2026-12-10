# Yale School of Public Health - Virtual Medical Operations Center (VMoC) Measles Reports

The Virtual Medical Operations Center (VMOC) Briefs were created as a service-learning project by Yale School of Public Health faculty and graduate students. This initiative is led by Joanne McGovern.

## Repository Structure

- **`raw/`** — Complete archive of **90 Yale VMoC Measles Special Reports** (`2025-03-04` – `2026-12-06`, `1,653` slides total) from SpeakerDeck, SlideShare, and email-distributed presentations (`.pdf` and `.pptx`), indexed with SHA-256 checksums in `raw/manifest.csv` and `raw/manifest.json`, with raw SlideShare transcripts in `raw/slideshare_transcripts/`.
- **`data/tables/`** — Structured quantitative CSV tables organized by geography and report date (`master_geography_time_panel.csv`, `us_state_cases_by_report.csv`, `americas_country_morbidity_by_report.csv`, `canada_province_cases_by_report.csv`, `mexico_state_cases_by_report.csv`, `subnational_county_department_cases_by_report.csv`, `utah_wastewater_surveillance_by_report.csv`, `demographics_and_vaccination_by_report.csv`). See `data/README.md` for full data dictionary.
- **`data/json/`** — Non-structured narrative text, situation updates, timelines, news summaries, risk assessments, and contributor credits (`data/json/reports/<report_id>.json`, `vmoc_measles_text_corpus.json`, and `vmoc_measles_slides.jsonl`).
- **`data/comparison/`** — Quantitative comparison tables and report (`COMPARISON_REPORT.md`) benchmarking VMoC outputs against PopHIVE's CDC and JHU Measles Tracker series.
- **`scripts/`** — Reproducible Python pipeline (`01_archive_raw_reports.py` through `05_compare_with_pophive.py`).
