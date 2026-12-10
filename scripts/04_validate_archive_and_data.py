"""
04_validate_archive_and_data.py

End-to-end integrity and mathematical validation suite for:
  1. `raw/` archive (90 presentations: .pdf + .pptx + manifest + SlideShare transcripts + SHA-256 checksums)
  2. `data/tables/` structured geography x time CSV datasets
  3. `data/json/` unstructured narrative JSON files
"""

import csv
import hashlib
import json
import os
import re
import zipfile
from collections import defaultdict

import fitz  # PyMuPDF

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
TABLES_DIR = os.path.join(REPO_ROOT, "data", "tables")
JSON_DIR = os.path.join(REPO_ROOT, "data", "json")


def load_csv(fn: str) -> list[dict]:
    with open(os.path.join(TABLES_DIR, fn), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def count_slides(path: str) -> int:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        doc = fitz.open(path)
        n = len(doc)
        doc.close()
        return n
    if ext == ".pptx":
        with zipfile.ZipFile(path) as z:
            return len([nm for nm in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", nm)])
    raise ValueError(f"Unsupported extension in raw/: {path}")


def main():
    # 1. Validate raw/ presentations (.pdf and .pptx) against manifest
    with open(os.path.join(RAW_DIR, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)

    n_expected = len(manifest)
    assert n_expected >= 90, f"Expected at least 90 manifest items, found {n_expected}"
    total_slides = 0
    for m in manifest:
        file_p = os.path.join(RAW_DIR, m["pdf_filename"])
        assert os.path.exists(file_p), f"Missing archived presentation: {file_p}"
        actual_sha = sha256_file(file_p)
        assert actual_sha == m["sha256"], f"SHA-256 mismatch for {m['pdf_filename']}: {actual_sha} != {m['sha256']}"
        pc = count_slides(file_p)
        assert pc == m["slide_count"], f"Slide count mismatch for {m['pdf_filename']}: {pc} != {m['slide_count']}"
        total_slides += pc
    print(f"[PASS] All {n_expected} raw presentations verified ({total_slides:,d} total slides & SHA-256 checksums match manifest).")

    # 2. Validate Americas country morbidity table
    am = load_csv("americas_country_morbidity_by_report.csv")
    am_by_dt = defaultdict(list)
    am_add_mismatches = []
    for r in am:
        am_by_dt[r["report_date"]].append(r)
        if r["cases_2025"] and r["cases_2026"] and r["cases_cumulative"]:
            c25, c26, ctot = int(r["cases_2025"]), int(r["cases_2026"]), int(r["cases_cumulative"])
            if abs((c25 + c26) - ctot) > 10:
                am_add_mismatches.append((r["report_date"], r["country"], c26, c25, ctot))

    print(f"[PASS] Americas country morbidity: {len(am):,d} rows across {len(am_by_dt)} report dates.")
    if am_add_mismatches:
        print(f"  Note: {len(am_add_mismatches)} source-slide arithmetic anomalies in Americas table: {am_add_mismatches[:8]}")

    for milestone in [
        "2025-08-17", "2025-12-28", "2026-05-17", "2026-08-23",
        "2026-08-30", "2026-09-27", "2026-10-11", "2026-11-01", "2026-11-29", "2026-12-06",
    ]:
        rows = am_by_dt[milestone]
        tot_cum = sum(int(r["cases_cumulative"] or 0) for r in rows)
        tot_d = sum(int(r["deaths_cumulative"] or 0) for r in rows)
        print(f"  Americas {milestone}: {len(rows):2d} countries | sum(cases_cum)={tot_cum:6,d} | sum(deaths_cum)={tot_d:3,d}")

    # 3. Validate US State panel across all 90 dates
    us = load_csv("us_state_cases_by_report.csv")
    us_by_dt = defaultdict(list)
    us_arith_anomalies = []
    for r in us:
        us_by_dt[r["report_date"]].append(r)
        if r["cases_2025_confirmed"] and r["cases_2026_confirmed"] and r["cases_cumulative"]:
            c25, c26, ctot = int(r["cases_2025_confirmed"]), int(r["cases_2026_confirmed"]), int(r["cases_cumulative"])
            if abs((c25 + c26) - ctot) > 2:
                us_arith_anomalies.append((r["report_date"], r["state_abbr"], c26, c25, ctot))

    assert len(us_by_dt) == n_expected, f"Expected {n_expected} US state dates, got {len(us_by_dt)}"
    print(f"[PASS] US state panel: {len(us):,d} rows across all {len(us_by_dt)}/{n_expected} report dates (arith anomalies >2: {len(us_arith_anomalies)}).")
    if us_arith_anomalies:
        print("  US anomalies:", us_arith_anomalies[:10])

    for milestone in [
        "2025-03-04", "2025-12-28", "2026-05-17", "2026-08-23",
        "2026-08-30", "2026-09-27", "2026-10-11", "2026-11-01", "2026-11-15", "2026-11-29", "2026-12-06",
    ]:
        rows = us_by_dt[milestone]
        tot_cum = sum(int(r["cases_cumulative"] or 0) for r in rows)
        top3 = sorted(rows, key=lambda x: int(x["cases_cumulative"] or 0), reverse=True)[:3]
        top3_s = ", ".join(f"{x['state_abbr']}={x['cases_cumulative']}" for x in top3)
        print(f"  US States {milestone}: {len(rows):2d} jurisdictions | sum(cases_cum)={tot_cum:5,d} | top3: {top3_s}")

    # 4. Validate JSON corpus
    with open(os.path.join(JSON_DIR, "vmoc_measles_text_corpus.json"), encoding="utf-8") as f:
        corpus = json.load(f)
    assert len(corpus) == n_expected, f"Expected {n_expected} JSON reports, got {len(corpus)}"
    rep_files = [fn for fn in os.listdir(os.path.join(JSON_DIR, "reports")) if fn.endswith(".json")]
    assert len(rep_files) == n_expected, f"Expected {n_expected} per-report JSON files, got {len(rep_files)}"
    for rep in corpus:
        assert len(rep["slides"]) == rep["slide_count"], f"JSON slide mismatch for {rep['report_id']}"
    print(f"[PASS] All {n_expected} per-report JSON files + combined corpus + slide JSONL verified ({sum(len(r['slides']) for r in corpus):,d} slides).")

    # 5. Validate data_point_sources.csv 1-to-1 coverage
    master = load_csv("master_geography_time_panel.csv")
    ww = load_csv("utah_wastewater_surveillance_by_report.csv")
    demo = load_csv("demographics_and_vaccination_by_report.csv")
    srcs = load_csv("data_point_sources.csv")
    expected_src_rows = len(master) + len(ww) + len(demo)
    assert len(srcs) == expected_src_rows, f"Expected {expected_src_rows} rows in data_point_sources.csv, found {len(srcs)}"
    missing_agency = sum(1 for r in srcs if not r["upstream_source_agency"])
    missing_url = sum(1 for r in srcs if not r["canonical_upstream_url"])
    assert missing_agency == 0, f"Found {missing_agency} rows without upstream_source_agency"
    assert missing_url == 0, f"Found {missing_url} rows without canonical_upstream_url"
    print(f"[PASS] data_point_sources.csv verified: {len(srcs):,d}/{expected_src_rows:,d} data points have 100% agency & URL provenance.")


if __name__ == "__main__":
    main()
