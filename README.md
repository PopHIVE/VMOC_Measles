# Yale School of Public Health - Virtual Medical Operations Center (VMoC) Measles Reports

The Virtual Medical Operations Center (VMOC) Briefs were created as a service-learning project by Yale School of Public Health faculty and graduate students. This initiative is led by Joanne McGovern.

## Key components

This repository pulls together several key measles resources
(1) Every week, Yale VMOC creates a report on measles activity. A github action (sync_speakerdeck_reports.yaml) will download the latest version, extract structured text in a json file, and extract tabular data into a structured csv

(2) Scrapers directly pulls data from the state websites, and this is run daily. This uses the dcf framework. Each state has its own dcf project, and then a bundle project combines the states. The first scrapers started in Dec 2026. 

(3) An additional script combines the recent scraper data with the historical VMOC data
 
(4) Vetted table of dose-0 guidance information is drawn from a Google doc and scraped daily. This now lives in the PopHIVE/measles_resources repository (scripts/fetch_dose0_guidance.py, workflow fetch_dose0_guidance.yml; the doc ID is a GitHub secret there).

## Repository Structure

- **`raw/`** — Complete archive of **90 Yale VMoC Measles Special Reports** (`2025-03-04` – `2026-12-06`, `1,653` slides total) from SpeakerDeck, SlideShare, and email-distributed presentations (`.pdf` and `.pptx`), indexed with SHA-256 checksums in `raw/manifest.csv` and `raw/manifest.json`, with raw SlideShare transcripts in `raw/slideshare_transcripts/`.
- **`data/tables/`** — Structured quantitative CSV tables organized by geography and report date (`master_geography_time_panel.csv`, `us_state_cases_by_report.csv`, `americas_country_morbidity_by_report.csv`, `canada_province_cases_by_report.csv`, `mexico_state_cases_by_report.csv`, `subnational_county_department_cases_by_report.csv`, `utah_wastewater_surveillance_by_report.csv`, `demographics_and_vaccination_by_report.csv`), plus data-point-level provenance tables (`data_point_sources.csv` and `jurisdiction_source_registry.csv`). See `data/README.md` for full data dictionary.
- **`data/json/`** — Non-structured narrative text, situation updates, timelines, news summaries, risk assessments, and contributor credits (`data/json/reports/<report_id>.json`, `vmoc_measles_text_corpus.json`, and `vmoc_measles_slides.jsonl`).
- **`data/comparison/`** — Quantitative comparison tables and report (`COMPARISON_REPORT.md`) benchmarking VMoC outputs against PopHIVE's CDC and JHU Measles Tracker series.
- **`scripts/`** — Reproducible Python pipeline (`01_archive_raw_reports.py` through `07_extract_data_point_sources.py`).
- **`.github/workflows/sync_speakerdeck_reports.yml`** — Automated GitHub Actions workflow scheduled daily at **5:00 AM ET** (`America/New_York`, DST-aware) to check SpeakerDeck for new VMoC Measles briefs, download new native PDFs into `raw/`, extract and append quantitative rows (`data/tables/*.csv`) and narrative JSONs (`data/json/*`), validate integrity, and commit to `main`.

