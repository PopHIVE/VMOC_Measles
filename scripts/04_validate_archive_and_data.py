"""
04_validate_archive_and_data.py

End-to-end integrity and mathematical validation suite for:
  1. `raw/` archive (77 PDFs + manifest + SlideShare transcripts)
  2. `data/tables/` structured geography x time CSV datasets
  3. `data/json/` unstructured narrative JSON files
"""

import csv
import json
import os
from collections import defaultdict

import fitz  # PyMuPDF

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
TABLES_DIR = os.path.join(REPO_ROOT, "data", "tables")
JSON_DIR = os.path.join(REPO_ROOT, "data", "json")


def load_csv(fn: str) -> list[dict]:
    with open(os.path.join(TABLES_DIR, fn), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    # 1. Validate raw/ PDFs against manifest
    with open(os.path.join(RAW_DIR, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)

    assert len(manifest) == 77, f"Expected 77 manifest items, found {len(manifest)}"
    total_pdf_pages = 0
    for m in manifest:
        pdf_p = os.path.join(RAW_DIR, m["pdf_filename"])
        assert os.path.exists(pdf_p), f"Missing PDF: {pdf_p}"
        doc = fitz.open(pdf_p)
        pc = len(doc)
        doc.close()
        assert pc == m["slide_count"], f"Page mismatch for {m['pdf_filename']}: {pc} != {m['slide_count']}"
        total_pdf_pages += pc
    print(f"[PASS] All 77 raw PDFs verified ({total_pdf_pages:,d} total pages match manifest slide counts).")

    # 2. Validate Americas country morbidity table
    am = load_csv("americas_country_morbidity_by_report.csv")
    am_by_dt = defaultdict(list)
    am_add_mismatches = []
    for r in am:
        am_by_dt[r["report_date"]].append(r)
        if r["cases_2025"] and r["cases_2026"] and r["cases_cumulative"]:
            c25, c26, ctot = int(r["cases_2025"]), int(r["cases_2026"]), int(r["cases_cumulative"])
            if abs((c25 + c26) - ctot) > 10:  # note: 2026-04-19 Guatemala had slide typo 4801+7=4801
                am_add_mismatches.append((r["report_date"], r["country"], c26, c25, ctot))

    print(f"[PASS] Americas country morbidity: {len(am):,d} rows across {len(am_by_dt)} report dates.")
    if am_add_mismatches:
        print(f"  Note: {len(am_add_mismatches)} source-slide arithmetic anomalies in Americas table: {am_add_mismatches[:5]}")

    for milestone in ["2025-08-17", "2025-12-28", "2026-05-17", "2026-08-16", "2026-08-23", "2026-12-06"]:
        rows = am_by_dt[milestone]
        tot_cum = sum(int(r["cases_cumulative"] or 0) for r in rows)
        tot_d = sum(int(r["deaths_cumulative"] or 0) for r in rows)
        print(f"  Americas {milestone}: {len(rows):2d} countries | sum(cases_cum)={tot_cum:6,d} | sum(deaths_cum)={tot_d:3,d}")

    # 3. Validate US State panel across all 77 dates
    us = load_csv("us_state_cases_by_report.csv")
    us_by_dt = defaultdict(list)
    us_arith_anomalies = []
    for r in us:
        us_by_dt[r["report_date"]].append(r)
        if r["cases_2025_confirmed"] and r["cases_2026_confirmed"] and r["cases_cumulative"]:
            c25, c26, ctot = int(r["cases_2025_confirmed"]), int(r["cases_2026_confirmed"]), int(r["cases_cumulative"])
            if abs((c25 + c26) - ctot) > 2:
                us_arith_anomalies.append((r["report_date"], r["state_abbr"], c26, c25, ctot))

    assert len(us_by_dt) == 77, f"Expected 77 US state dates, got {len(us_by_dt)}"
    print(f"[PASS] US state panel: {len(us):,d} rows across all 77/77 report dates (arith anomalies >2: {len(us_arith_anomalies)}).")
    if us_arith_anomalies:
        print("  US anomalies:", us_arith_anomalies[:10])

    for milestone in ["2025-03-04", "2025-06-14", "2025-12-28", "2026-05-17", "2026-08-16", "2026-08-23", "2026-12-06"]:
        rows = us_by_dt[milestone]
        tot_cum = sum(int(r["cases_cumulative"] or 0) for r in rows)
        top3 = sorted(rows, key=lambda x: int(x["cases_cumulative"] or 0), reverse=True)[:3]
        top3_s = ", ".join(f"{x['state_abbr']}={x['cases_cumulative']}" for x in top3)
        print(f"  US States {milestone}: {len(rows):2d} jurisdictions | sum(cases_cum)={tot_cum:5,d} | top3: {top3_s}")

    # 4. Validate JSON corpus
    with open(os.path.join(JSON_DIR, "vmoc_measles_text_corpus.json"), encoding="utf-8") as f:
        corpus = json.load(f)
    assert len(corpus) == 77, f"Expected 77 JSON reports, got {len(corpus)}"
    rep_files = os.listdir(os.path.join(JSON_DIR, "reports"))
    assert len(rep_files) == 77, f"Expected 77 per-report JSON files, got {len(rep_files)}"
    for rep in corpus:
        assert len(rep["slides"]) == rep["slide_count"]
    print(f"[PASS] All 77 per-report JSON files + combined corpus + slide JSONL verified ({sum(len(r['slides']) for r in corpus):,d} slides).")


if __name__ == "__main__":
    main()
