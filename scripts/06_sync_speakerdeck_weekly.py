"""
06_sync_speakerdeck_weekly.py

Automated incremental SpeakerDeck monitor & ingestion script for Yale VMoC Measles
Special Reports (designed for scheduled GitHub Actions runs at 5:00 AM ET and local use):

  1. Checks the YSPH VMoC SpeakerDeck Briefs collection AND `ysph_vmoc` SpeakerDeck
     profile for any Measles presentations not yet recorded in `raw/manifest.json`.
  2. Downloads each newly detected native PDF into `raw/` using the canonical naming
     convention `<YYYY-MM-DD>_speakerdeck_<id12>_<scope_slug>.pdf`, verifies PDF
     integrity & slide count, and appends its SHA-256 record to `raw/manifest.json`
     and `raw/manifest.csv`.
  3. Extracts quantitative geography-by-time rows from the new PDF and APPENDS them
     idempotently to all 8 CSV tables in `data/tables/`.
  4. Extracts unstructured narrative sections from the new PDF into
     `data/json/reports/<report_id>.json` and APPENDS them to
     `data/json/vmoc_measles_text_corpus.json` and `data/json/vmoc_measles_slides.jsonl`.
"""

import argparse
import csv
import hashlib
import html
import importlib
import json
import os
import re
import sys
import time
from datetime import datetime
from typing import Optional
from zoneinfo import ZoneInfo

import fitz  # PyMuPDF
import requests

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
TABLES_DIR = os.path.join(REPO_ROOT, "data", "tables")
JSON_DIR = os.path.join(REPO_ROOT, "data", "json")
REPORTS_JSON_DIR = os.path.join(JSON_DIR, "reports")

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

ext_quant = importlib.import_module("02_extract_quantitative_tables")
ext_json = importlib.import_module("03_extract_unstructured_json")
ext_src = importlib.import_module("07_extract_data_point_sources")

COLLECTION_URL = "https://speakerdeck.com/ysph_vmoc/collections/yale-school-of-public-health-virtual-medical-operations-center-briefs"
PROFILE_URL = "https://speakerdeck.com/ysph_vmoc"
SPEAKERDECK_BASE = "https://speakerdeck.com"

RESERVED_SLUGS = {
    "/ysph_vmoc",
    "/ysph_vmoc/",
    "/ysph_vmoc/collections",
    "/ysph_vmoc/followers",
    "/ysph_vmoc/following",
    "/ysph_vmoc/stars",
}

MONTHS = {
    "january": 1, "jan": 1,
    "february": 2, "feb": 2,
    "march": 3, "mar": 3,
    "april": 4, "apr": 4,
    "may": 5,
    "june": 6, "jun": 6,
    "july": 7, "jul": 7,
    "august": 8, "aug": 8,
    "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10,
    "november": 11, "nov": 11,
    "december": 12, "dec": 12,
}

TABLE_SCHEMAS = {
    "americas_country_morbidity_by_report.csv": {
        "fields": [
            "report_date", "data_as_of", "report_id", "subregion", "country", "iso3",
            "cases_2025", "deaths_2025", "cases_2026", "deaths_2026",
            "cases_cumulative", "hospitalizations_cumulative", "deaths_cumulative",
            "new_cases_reported", "new_deaths_reported", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["subregion"], r["country"]),
    },
    "us_state_cases_by_report.csv": {
        "fields": [
            "report_date", "data_as_of", "report_id", "state", "state_abbr", "fips",
            "cases_2025_confirmed", "cases_2025_probable", "deaths_2025",
            "cases_2026_confirmed", "cases_2026_probable", "deaths_2026",
            "cases_cumulative", "hospitalizations", "deaths_cumulative",
            "new_cases_since_prior", "outbreak_associated_cases", "non_outbreak_cases",
            "mmr_kindergarten_coverage_pct", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["state"]),
    },
    "canada_province_cases_by_report.csv": {
        "fields": [
            "report_date", "data_as_of", "report_id", "province", "province_code",
            "cases_2025_confirmed", "cases_2025_probable", "cases_2025_total",
            "cases_2026_total", "cases_cumulative", "new_cases_reported", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["province"]),
    },
    "mexico_state_cases_by_report.csv": {
        "fields": [
            "report_date", "data_as_of", "report_id", "state",
            "cases_2025_confirmed", "cases_2025_probable",
            "cases_2026_confirmed", "cases_2026_probable",
            "cases_cumulative_confirmed", "new_cases_reported", "deaths_cumulative", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["state"]),
    },
    "subnational_county_department_cases_by_report.csv": {
        "fields": [
            "report_date", "data_as_of", "report_id", "country", "iso3",
            "admin1", "admin2", "admin2_type",
            "cases_2025", "cases_2026", "cases_cumulative", "cases_range_text",
            "new_cases_reported", "pct_of_admin1_cases", "deaths",
            "incidence_per_100k", "mmr_kindergarten_coverage_pct", "districts_below_95pct", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["country"], r["admin1"], r["admin2"]),
    },
    "utah_wastewater_surveillance_by_report.csv": {
        "fields": [
            "report_date", "report_id", "local_health_department",
            "most_recent_sample_date", "detection_status", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["local_health_department"]),
    },
    "demographics_and_vaccination_by_report.csv": {
        "fields": [
            "report_date", "report_id", "country", "admin1", "reference_period",
            "metric_category", "stratum", "count", "percentage", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["country"], r["admin1"], r["metric_category"], r["stratum"]),
    },
    "master_geography_time_panel.csv": {
        "fields": [
            "report_date", "data_as_of", "admin_level", "country", "iso3", "admin1", "admin2",
            "cases_2025", "cases_2026", "cases_cumulative", "new_cases",
            "hospitalizations", "deaths_2025", "deaths_2026", "deaths_cumulative",
            "incidence_per_100k", "mmr_coverage_pct", "report_id", "source_slide",
        ],
        "sort_key": lambda r: (r["report_date"], r["admin_level"], r["country"], r["admin1"], r["admin2"]),
    },
    "data_point_sources.csv": {
        "fields": ext_src.DATA_POINT_SOURCE_FIELDS,
        "sort_key": lambda r: (r["report_date"], r["domain_table"], r["country"], r["admin1"], r["admin2"], int(r["source_slide"])),
    },
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slugify_scope(title: str) -> str:
    tl = title.lower()
    if "west tx" in tl or "west texas" in tl:
        return "vmoc-measles-west-tx"
    if "southwest" in tl:
        return "vmoc-measles-southwest-us"
    return "vmoc-measles-americas"


def http_get_with_retry(session: requests.Session, url: str, retries: int = 4) -> requests.Response:
    last_err = None
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            return resp
        except Exception as e:
            last_err = e
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET failed for {url}: {last_err}")


def discover_speakerdeck_urls(session: requests.Session) -> list[str]:
    """Discovers all `/ysph_vmoc/<deck-slug>` presentation URLs across collection & profile pages."""
    found = []
    seen = set()

    for base_url in (COLLECTION_URL, PROFILE_URL):
        for page in range(1, 10):
            url = base_url if page == 1 else f"{base_url}?page={page}"
            resp = http_get_with_retry(session, url)
            paths = re.findall(r'href="(/ysph_vmoc/[^"?#]+)"', resp.text)
            new_on_page = 0
            for p in paths:
                if p in RESERVED_SLUGS or p.startswith("/ysph_vmoc/collections/"):
                    continue
                full_url = SPEAKERDECK_BASE + p
                if full_url not in seen:
                    seen.add(full_url)
                    found.append(full_url)
                    new_on_page += 1
            if new_on_page == 0 or f"page={page + 1}" not in resp.text:
                break

    return found


def parse_date_from_text(text: str) -> Optional[str]:
    """Parses a report date `YYYY-MM-DD` (supports years 2025-2035) from a title, filename, slug, or slide."""
    if not text:
        return None
    # 1. Explicit ISO YYYY-MM-DD
    m = re.search(r"(?<!\d)(20[23]\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(?!\d)", text)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    # 2. DD Month YYYY (e.g. "6 DEC 2026", "13_DEC_2026", "6-dec-2026", "13 December 2026")
    month_alt = "|".join(sorted(MONTHS.keys(), key=len, reverse=True))
    m = re.search(
        rf"(?<!\d)(\d{{1,2}})[\s_\-]+({month_alt})\.?[\s_\-,]+(20[23]\d)(?!\d)",
        text,
        re.I,
    )
    if m:
        day, mon, yr = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
        if 1 <= day <= 31:
            return f"{yr:04d}-{mon:02d}-{day:02d}"

    # 3. Month DD, YYYY (e.g. "December 13, 2026", "Dec 13 2026")
    m = re.search(
        rf"\b({month_alt})\.?[\s_\-]+(\d{{1,2}}),?[\s_\-]+(20[23]\d)(?!\d)",
        text,
        re.I,
    )
    if m:
        mon, day, yr = MONTHS[m.group(1).lower()], int(m.group(2)), int(m.group(3))
        if 1 <= day <= 31:
            return f"{yr:04d}-{mon:02d}-{day:02d}"

    # 4. MM-DD-YYYY or MM/DD/YYYY (avoid matching "2025-2026")
    m = re.search(r"(?<!\d)(0?[1-9]|1[0-2])[\s_/\-](0?[1-9]|[12]\d|3[01])[\s_/\-](20[23]\d)(?!\d)", text)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"

    return None


def resolve_report_date(title: str, pdf_url: str, deck_url: str, doc: fitz.Document, date_published: str) -> str:
    """Resolves canonical VMoC report_date from title, asset filename, URL slug, PDF slide text, or datePublished."""
    # Check title (strip "2025-2026" or "2025 - 2027" year-span labels first so they don't confuse regexes)
    clean_title = re.sub(r"\b202\d\s*[–\-]\s*20[23]\d\b", " ", title)
    for candidate in (clean_title, os.path.basename(pdf_url), deck_url.rsplit("/", 1)[-1]):
        dt = parse_date_from_text(candidate)
        if dt:
            return dt

    # Check PDF slides for "MEASLES CASES – AS OF <date>" or Slide 1 "AS OF <date>"
    for pidx in range(min(8, len(doc))):
        ptxt = doc[pidx].get_text("text")
        m_asof = re.search(r"MEASLES CASES\s*[–\-]\s*AS OF\s+([^\n]+)", ptxt, re.I)
        if m_asof:
            dt = parse_date_from_text(m_asof.group(1))
            if dt:
                return dt

    if date_published and re.match(r"^\d{4}-\d{2}-\d{2}$", date_published):
        return date_published

    raise ValueError(f"Could not determine report_date for SpeakerDeck presentation: {title} ({deck_url})")


def build_master_rows_for_report(am_rows, us_rows, ca_rows, mx_rows, sb_rows) -> list[dict]:
    master = []
    for r in am_rows:
        master.append({
            "report_date": r["report_date"],
            "data_as_of": r["data_as_of"],
            "admin_level": "country",
            "country": r["country"],
            "iso3": r["iso3"],
            "admin1": "",
            "admin2": "",
            "cases_2025": r["cases_2025"],
            "cases_2026": r["cases_2026"],
            "cases_cumulative": r["cases_cumulative"],
            "new_cases": r["new_cases_reported"],
            "hospitalizations": r["hospitalizations_cumulative"],
            "deaths_2025": r["deaths_2025"],
            "deaths_2026": r["deaths_2026"],
            "deaths_cumulative": r["deaths_cumulative"],
            "incidence_per_100k": None,
            "mmr_coverage_pct": None,
            "report_id": r["report_id"],
            "source_slide": r["source_slide"],
        })
    for r in us_rows:
        master.append({
            "report_date": r["report_date"],
            "data_as_of": r["data_as_of"],
            "admin_level": "admin1",
            "country": "United States",
            "iso3": "USA",
            "admin1": r["state"],
            "admin2": "",
            "cases_2025": r["cases_2025_confirmed"],
            "cases_2026": r["cases_2026_confirmed"],
            "cases_cumulative": r["cases_cumulative"],
            "new_cases": r["new_cases_since_prior"],
            "hospitalizations": r["hospitalizations"],
            "deaths_2025": r["deaths_2025"],
            "deaths_2026": r["deaths_2026"],
            "deaths_cumulative": r["deaths_cumulative"],
            "incidence_per_100k": None,
            "mmr_coverage_pct": r["mmr_kindergarten_coverage_pct"],
            "report_id": r["report_id"],
            "source_slide": r["source_slide"],
        })
    for r in ca_rows:
        master.append({
            "report_date": r["report_date"],
            "data_as_of": r["data_as_of"],
            "admin_level": "admin1",
            "country": "Canada",
            "iso3": "CAN",
            "admin1": r["province"],
            "admin2": "",
            "cases_2025": r["cases_2025_total"],
            "cases_2026": r["cases_2026_total"],
            "cases_cumulative": r["cases_cumulative"],
            "new_cases": r["new_cases_reported"],
            "hospitalizations": None,
            "deaths_2025": None,
            "deaths_2026": None,
            "deaths_cumulative": None,
            "incidence_per_100k": None,
            "mmr_coverage_pct": None,
            "report_id": r["report_id"],
            "source_slide": r["source_slide"],
        })
    for r in mx_rows:
        master.append({
            "report_date": r["report_date"],
            "data_as_of": r["data_as_of"],
            "admin_level": "admin1",
            "country": "Mexico",
            "iso3": "MEX",
            "admin1": r["state"],
            "admin2": "",
            "cases_2025": r["cases_2025_confirmed"],
            "cases_2026": r["cases_2026_confirmed"],
            "cases_cumulative": r["cases_cumulative_confirmed"],
            "new_cases": r["new_cases_reported"],
            "hospitalizations": None,
            "deaths_2025": None,
            "deaths_2026": None,
            "deaths_cumulative": r["deaths_cumulative"],
            "incidence_per_100k": None,
            "mmr_coverage_pct": None,
            "report_id": r["report_id"],
            "source_slide": r["source_slide"],
        })
    for r in sb_rows:
        lvl = "admin1" if r["country"] in ("Bolivia", "Peru", "Guatemala") else "admin2"
        master.append({
            "report_date": r["report_date"],
            "data_as_of": r["data_as_of"],
            "admin_level": lvl,
            "country": r["country"],
            "iso3": r["iso3"],
            "admin1": r["admin1"],
            "admin2": "" if lvl == "admin1" else r["admin2"],
            "cases_2025": r["cases_2025"],
            "cases_2026": r["cases_2026"],
            "cases_cumulative": r["cases_cumulative"],
            "new_cases": r["new_cases_reported"],
            "hospitalizations": None,
            "deaths_2025": None,
            "deaths_2026": None,
            "deaths_cumulative": r["deaths"],
            "incidence_per_100k": r["incidence_per_100k"],
            "mmr_coverage_pct": r["mmr_kindergarten_coverage_pct"],
            "report_id": r["report_id"],
            "source_slide": r["source_slide"],
        })
    return master


def append_rows_to_csv(filename: str, report_id: str, new_rows: list[dict]) -> int:
    """Idempotently appends `new_rows` for `report_id` into `data/tables/<filename>`."""
    if not new_rows:
        return 0
    schema = TABLE_SCHEMAS[filename]
    csv_path = os.path.join(TABLES_DIR, filename)
    existing = []
    if os.path.exists(csv_path):
        with open(csv_path, encoding="utf-8") as f:
            existing = [r for r in csv.DictReader(f) if r.get("report_id") != report_id]

    normalized_new = [{k: ("" if r.get(k) is None else str(r.get(k))) for k in schema["fields"]} for r in new_rows]
    combined = existing + normalized_new
    combined.sort(key=schema["sort_key"])

    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=schema["fields"])
        w.writeheader()
        w.writerows(combined)
    return len(new_rows)


def append_report_json(manifest_item: dict) -> int:
    """Writes per-report JSON and appends to `vmoc_measles_text_corpus.json` and `vmoc_measles_slides.jsonl`."""
    os.makedirs(REPORTS_JSON_DIR, exist_ok=True)
    report_id = manifest_item["report_id"]
    rep_obj = ext_json.build_report_json(manifest_item)

    # 1. Per-report JSON
    rep_path = os.path.join(REPORTS_JSON_DIR, f"{report_id}.json")
    with open(rep_path, "w", encoding="utf-8") as f:
        json.dump(rep_obj, f, indent=2, ensure_ascii=False)

    # 2. Combined corpus JSON
    corpus_path = os.path.join(JSON_DIR, "vmoc_measles_text_corpus.json")
    corpus = []
    if os.path.exists(corpus_path):
        with open(corpus_path, encoding="utf-8") as f:
            corpus = [r for r in json.load(f) if r.get("report_id") != report_id]
    corpus.append(rep_obj)
    corpus.sort(key=lambda r: (r["report_date"], r["report_id"]))
    with open(corpus_path, "w", encoding="utf-8") as f:
        json.dump(corpus, f, indent=2, ensure_ascii=False)

    # 3. Slide-level JSONL
    jsonl_path = os.path.join(JSON_DIR, "vmoc_measles_slides.jsonl")
    existing_lines = []
    if os.path.exists(jsonl_path):
        with open(jsonl_path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    if rec.get("report_id") != report_id:
                        existing_lines.append(rec)
    for sl in rep_obj["slides"]:
        existing_lines.append({
            "report_id": rep_obj["report_id"],
            "report_date": rep_obj["report_date"],
            "source_platform": rep_obj["source_platform"],
            "report_title": rep_obj["title"],
            "slide_number": sl["slide_number"],
            "slide_title": sl["slide_title"],
            "slide_category": sl["slide_category"],
            "geographies_mentioned": sl["geographies_mentioned"],
            "narrative_text_clean": sl["narrative_text_clean"],
            "narrative_sections": sl["narrative_sections"],
        })
    existing_lines.sort(key=lambda r: (r["report_date"], r["report_id"], int(r["slide_number"])))
    with open(jsonl_path, "w", encoding="utf-8") as f:
        for rec in existing_lines:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return len(rep_obj["slides"])


def set_github_output(key: str, value: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")


def main():
    parser = argparse.ArgumentParser(description="Check SpeakerDeck for new Yale VMoC Measles reports and append extracted data.")
    parser.add_argument("--dry-run", action="store_true", help="Discover and report new decks without modifying files.")
    parser.add_argument("--check-et-hour", type=int, default=None, help="Only run if current America/New_York hour equals this value (for DST-safe GitHub cron).")
    args = parser.parse_args()

    if args.check_et_hour is not None:
        now_et = datetime.now(ZoneInfo("America/New_York"))
        if now_et.hour != args.check_et_hour:
            print(f"[SKIP] Current ET time is {now_et.strftime('%Y-%m-%d %H:%M %Z')} (hour={now_et.hour} != {args.check_et_hour}); skipping duplicate UTC cron slot.")
            set_github_output("new_count", "0")
            return

    manifest_json_path = os.path.join(RAW_DIR, "manifest.json")
    manifest_csv_path = os.path.join(RAW_DIR, "manifest.csv")
    with open(manifest_json_path, encoding="utf-8") as f:
        manifest = json.load(f)

    known_urls = {m.get("source_url", "").rstrip("/") for m in manifest if m.get("source_url")}
    known_ids = {m.get("source_id", "") for m in manifest if m.get("source_id")}
    known_id12 = {m.get("source_id", "")[:12] for m in manifest if m.get("source_id")}
    known_shas = {m.get("sha256", "") for m in manifest if m.get("sha256")}

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    })

    deck_urls = discover_speakerdeck_urls(session)
    print(f"Checked SpeakerDeck: found {len(deck_urls)} presentation URL(s) on YSPH VMoC collection/profile.")

    newly_ingested = []

    for deck_url in deck_urls:
        norm_url = deck_url.rstrip("/")
        if norm_url in known_urls:
            continue

        resp = http_get_with_retry(session, norm_url)
        page_html = resp.text

        m_title = re.search(r'<meta\s+property="og:title"\s+content="([^"]+)"', page_html)
        title = html.unescape(m_title.group(1)).strip() if m_title else os.path.basename(norm_url)

        if "measles" not in title.lower() and "measles" not in norm_url.lower():
            print(f"  [SKIP] Non-measles presentation: '{title}' ({norm_url})")
            continue

        m_pdf = re.search(r"https://files\.speakerdeck\.com/presentations/([0-9a-f]+)/[^\"'\s>]+\.pdf", page_html)
        if not m_pdf:
            print(f"  [WARN] No downloadable native PDF asset URL found on {norm_url}; skipping.")
            continue

        pdf_asset_url = m_pdf.group(0)
        source_id = m_pdf.group(1)
        short_id = source_id[:12]

        if source_id in known_ids or short_id in known_id12:
            print(f"  [SKIP] Presentation ID {source_id} already archived in manifest.")
            continue

        m_pub = re.search(r'"datePublished"\s*:\s*"(\d{4}-\d{2}-\d{2})"', page_html)
        date_pub = m_pub.group(1) if m_pub else ""
        published_utc = f"{date_pub} 00:00:00 UTC" if date_pub else ""

        print(f"  [NEW] Detected new SpeakerDeck Measles report: '{title}' ({norm_url})")
        if args.dry_run:
            newly_ingested.append(f"dryrun_{short_id}")
            continue

        pdf_resp = http_get_with_retry(session, pdf_asset_url)
        pdf_bytes = pdf_resp.content
        if not pdf_bytes.startswith(b"%PDF"):
            raise RuntimeError(f"Downloaded asset from {pdf_asset_url} is not a valid PDF.")

        sha = sha256_bytes(pdf_bytes)
        if sha in known_shas:
            print(f"  [SKIP] Identical PDF SHA-256 ({sha[:12]}) already in archive.")
            continue

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        n_slides = len(doc)
        rdate = resolve_report_date(title, pdf_asset_url, norm_url, doc, date_pub)
        doc.close()

        report_id = f"{rdate}_speakerdeck_{short_id}"
        scope_slug = slugify_scope(title)
        pdf_filename = f"{report_id}_{scope_slug}.pdf"
        pdf_dest = os.path.join(RAW_DIR, pdf_filename)

        with open(pdf_dest, "wb") as f:
            f.write(pdf_bytes)

        manifest_item = {
            "report_id": report_id,
            "report_date": rdate,
            "published_utc": published_utc,
            "source_platform": "speakerdeck",
            "source_id": source_id,
            "title": title,
            "source_url": norm_url,
            "collection_url": COLLECTION_URL,
            "direct_asset_url": pdf_asset_url,
            "slide_count": n_slides,
            "pdf_filename": pdf_filename,
            "transcript_filename": "",
            "file_size_bytes": len(pdf_bytes),
            "sha256": sha,
            "archive_method": "native_pdf_download",
        }

        # Extract quantitative data from the new PDF and append to all 8 tables + data_point_sources.csv
        am, us, ca, mx, sb, ww, dm = ext_quant.extract_structured_email_deck(pdf_dest, report_id, rdate)
        ext_quant.derive_mexico_cumulative(mx)
        master_rows = build_master_rows_for_report(am, us, ca, mx, sb)

        # Load canonical jurisdiction URL registry for fallback attribution & extract per-row/per-slide links
        registry = {}
        reg_csv_path = os.path.join(TABLES_DIR, "jurisdiction_source_registry.csv")
        if os.path.exists(reg_csv_path):
            with open(reg_csv_path, encoding="utf-8") as rf:
                for rr in csv.DictReader(rf):
                    adm1_key = "Utah_Wastewater" if rr["admin1"] == "Utah (Wastewater Surveillance)" else rr["admin1"]
                    registry[(rr["iso3"], adm1_key)] = {
                        "url": rr["official_dashboard_url"],
                        "reports_count": int(rr.get("native_decks_with_embedded_link") or 1),
                    }
        smeta = ext_src.parse_deck_slide_metadata(manifest_item)
        source_rows = ext_src.build_source_rows_for_report(manifest_item, smeta, registry, master_rows, ww, dm)

        counts = {
            "americas": append_rows_to_csv("americas_country_morbidity_by_report.csv", report_id, am),
            "us_states": append_rows_to_csv("us_state_cases_by_report.csv", report_id, us),
            "canada": append_rows_to_csv("canada_province_cases_by_report.csv", report_id, ca),
            "mexico": append_rows_to_csv("mexico_state_cases_by_report.csv", report_id, mx),
            "subnational": append_rows_to_csv("subnational_county_department_cases_by_report.csv", report_id, sb),
            "wastewater": append_rows_to_csv("utah_wastewater_surveillance_by_report.csv", report_id, ww),
            "demographics": append_rows_to_csv("demographics_and_vaccination_by_report.csv", report_id, dm),
            "master": append_rows_to_csv("master_geography_time_panel.csv", report_id, master_rows),
            "sources": append_rows_to_csv("data_point_sources.csv", report_id, source_rows),
        }

        # Extract unstructured narrative JSON and append to corpus + JSONL
        n_json_slides = append_report_json(manifest_item)

        # Append to manifest.json and manifest.csv
        manifest = [m for m in manifest if m["report_id"] != report_id]
        manifest.append(manifest_item)
        manifest.sort(key=lambda x: (x["report_date"], x["report_id"]))

        with open(manifest_json_path, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
        with open(manifest_csv_path, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(manifest[0].keys()))
            w.writeheader()
            w.writerows(manifest)

        known_urls.add(norm_url)
        known_ids.add(source_id)
        known_id12.add(short_id)
        known_shas.add(sha)
        newly_ingested.append(report_id)

        print(f"  [INGESTED] {pdf_filename} ({n_slides} slides, {len(pdf_bytes)/1e6:.2f} MB)")
        print(f"    Appended table rows: {counts}")
        print(f"    Appended narrative JSON slides: {n_json_slides}")

    set_github_output("new_count", str(len(newly_ingested)))
    set_github_output("new_reports", ",".join(newly_ingested))

    if not newly_ingested:
        print("No new SpeakerDeck Measles reports detected; archive is up to date.")
    else:
        print(f"Successfully ingested {len(newly_ingested)} new report(s): {', '.join(newly_ingested)}")


if __name__ == "__main__":
    main()
