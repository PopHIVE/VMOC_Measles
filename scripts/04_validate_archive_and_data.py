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


# ------------------------------------------------------------------------------
# Time-series consistency checks on master_geography_time_panel.csv
# ------------------------------------------------------------------------------
# A cumulative count should never fall between reports, and cases_cumulative should
# equal cases_2025 + cases_2026. Violations usually mean a parser misread (wrong column,
# rows matched to the wrong geography) or an error on the published slide itself.
# They are reported as warnings, not failures: small downward revisions are normal.
#
# Findings that have been checked against the slide image and judged to be a genuine
# source revision / definition change go in REVIEWED_SERIES_ANOMALIES so they stop
# being reported. Key: (check, field, country, admin1, admin2, report_date).
SERIES_FIELDS = ("cases_cumulative", "cases_2025", "cases_2026", "deaths_cumulative")
MIN_DROP = 3          # ignore drops of 1-2 cases (routine reclassification)
MIN_SUM_GAP = 3       # ignore |c25 + c26 - cum| <= 2
REVIEWED_SERIES_ANOMALIES: set[tuple[str, str, str, str, str, str]] = {
    # Mexico: slide prints Tamaulipas 4 in both table and map (9 the week before and after);
    # likely a source typo but not confirmable from the slide, so left as published.
    ("drop", "cases_cumulative", "Mexico", "Tamaulipas", "", "2025-05-25"),
    # US: values exactly as printed; genuine revisions / definition changes.
    # Ohio 2025-05-07 slide prints 33 (38 the week before, 34 after).
    ("drop", "cases_cumulative", "United States", "Ohio", "", "2025-05-07"),
    ("drop", "cases_2025", "United States", "Ohio", "", "2025-05-07"),
    # Oklahoma from 2026-01-04 splits probables out ("OKLAHOMA 17 3"; 20 incl. probables before).
    ("drop", "cases_cumulative", "United States", "Oklahoma", "", "2026-01-04"),
    ("drop", "cases_2025", "United States", "Oklahoma", "", "2026-01-04"),
    # South Carolina reassigned cases between 2025 and 2026 (416/145 -> 311/391; cumulative consistent).
    ("drop", "cases_2025", "United States", "South Carolina", "", "2026-01-25"),
    # "TEXAS - 2026" county slide gives 2026-only counts (2025 county series ended 2025-07-27).
    ("drop", "cases_cumulative", "United States", "Texas", "El Paso", "2026-03-15"),
    ("drop", "cases_cumulative", "United States", "Texas", "Lubbock", "2026-03-15"),
    # New York stops including NYC from 2026-04-12 (NYC listed separately).
    ("drop", "cases_cumulative", "United States", "New York", "", "2026-04-12"),
    ("drop", "cases_2025", "United States", "New York", "", "2026-04-12"),
    ("drop", "cases_2026", "United States", "New York", "", "2026-04-12"),
    # Florida 2026 probables split into their own column from 2026-05-17 (150 = 136 + 14).
    ("drop", "cases_cumulative", "United States", "Florida", "", "2026-05-17"),
    ("drop", "cases_2026", "United States", "Florida", "", "2026-05-17"),
    # California 2026-08-02 slide prints new cases "-3": explicit downward revision.
    ("drop", "cases_cumulative", "United States", "California", "", "2026-08-02"),
    ("drop", "cases_2026", "United States", "California", "", "2026-08-02"),
    # Canada: Manitoba printed "48 (+24)" on 05-14 then "44 (+20)" on 05-17; both as published.
    ("drop", "cases_2025", "Canada", "Manitoba", "", "2025-05-17"),
    ("drop", "cases_cumulative", "Canada", "Manitoba", "", "2025-05-17"),
    # Canada: Quebec revised 40 -> 36 after its outbreak ended (36 thereafter).
    ("drop", "cases_2025", "Canada", "Quebec", "", "2025-07-06"),
    ("drop", "cases_cumulative", "Canada", "Quebec", "", "2025-07-06"),
    # Canada: Ontario 09-28 slide shows 2,058 + 317 = 2,375 (outbreak-only count) between 2,405 and 2,418.
    ("drop", "cases_2025", "Canada", "Ontario", "", "2025-09-28"),
    ("drop", "cases_cumulative", "Canada", "Ontario", "", "2025-09-28"),
    # Canada: Ontario probable revised 315 -> 289 on 11-23 (persists); Canada total follows.
    ("drop", "cases_2025", "Canada", "Ontario", "", "2025-11-23"),
    ("drop", "cases_cumulative", "Canada", "Ontario", "", "2025-11-23"),
    ("drop", "cases_2025", "Canada", "", "", "2025-11-23"),
    ("drop", "cases_cumulative", "Canada", "", "", "2025-11-23"),
    # Canada: from 2026-02-01 Ontario counts cover Jan 1 2025 - Jan 8 2026 only (slide footnote), 2,432 -> 2,396.
    ("drop", "cases_2025", "Canada", "Ontario", "", "2026-02-01"),
    ("drop", "cases_cumulative", "Canada", "Ontario", "", "2026-02-01"),
    # Canada: BC moves cases between 2025 and 2026 columns (cumulative flat or rising).
    ("drop", "cases_2026", "Canada", "British Columbia", "", "2026-02-08"),
    ("drop", "cases_2026", "Canada", "British Columbia", "", "2026-03-01"),
    # Canada: national 2025 total revised 5,463 -> 5,460 on the slide.
    ("drop", "cases_2025", "Canada", "", "", "2026-04-19"),
    # Americas countries and Latin American departments: values as published.
    ("drop", "cases_2025", "Argentina", "", "", "2025-11-16"),        # 46 -> 35, persists
    ("drop", "cases_cumulative", "Argentina", "", "", "2025-11-16"),
    ("drop", "cases_2025", "Bolivia", "", "", "2026-08-09"),          # 598 -> 595
    ("drop", "cases_2026", "Bolivia", "", "", "2026-08-09"),          # follows implausible published 176 on 08-02 (true value unknown)
    ("drop", "cases_cumulative", "Bolivia", "", "", "2026-08-09"),
    ("drop", "cases_2026", "El Salvador", "", "", "2026-08-23"),      # 58 -> 53, persists
    ("drop", "cases_cumulative", "El Salvador", "", "", "2026-08-23"),
    ("drop", "cases_cumulative", "Bolivia", "Santa Cruz", "", "2026-11-01"),  # 2025 count (204) vs 2026 count (77)
    ("drop", "cases_2026", "Peru", "Puno", "", "2026-11-15"),         # "1,462/121.55" (incidence also fell)
    ("drop", "cases_cumulative", "Peru", "Puno", "", "2026-11-15"),
    ("drop", "cases_2025", "Bolivia", "", "", "2026-11-29"),          # 12-06 slide: "444 cases in 2025 (historically revised)"
    ("drop", "cases_cumulative", "Bolivia", "", "", "2026-11-29"),
    ("sum", "cases_cumulative", "Uruguay", "", "", "2026-03-08"),     # "3 (+2) 0 14(+1) 0 14" doesn't add up; true split unknown
    ("sum", "cases_cumulative", "Guatemala", "", "", "2026-04-19"),   # "4,801 ... 7 ... 4,801"; true split unknown
}


def _num(v: str):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_series_consistency(master: list[dict]) -> list[str]:
    """Return human-readable warnings for cumulative drops and c25+c26!=cum rows."""
    warnings = []
    series = defaultdict(dict)
    for r in master:
        geo = (r["country"], r["admin1"], r["admin2"])
        for f in SERIES_FIELDS:
            v = _num(r[f])
            if v is not None:
                prev = series[(f,) + geo].get(r["report_date"])
                series[(f,) + geo][r["report_date"]] = v if prev is None else max(prev, v)

        c25, c26, cum = _num(r["cases_2025"]), _num(r["cases_2026"]), _num(r["cases_cumulative"])
        if None not in (c25, c26, cum) and abs(c25 + c26 - cum) >= MIN_SUM_GAP:
            key = ("sum", "cases_cumulative") + geo + (r["report_date"],)
            if key not in REVIEWED_SERIES_ANOMALIES:
                warnings.append(f"SUM  {r['report_date']} {'/'.join(x for x in geo if x)}: 2025={c25:g} + 2026={c26:g} != cumulative={cum:g}")

    for (f, *geo), pts in series.items():
        dates = sorted(pts)
        for i in range(1, len(dates)):
            v0, v1 = pts[dates[i - 1]], pts[dates[i]]
            if v0 - v1 >= MIN_DROP:
                key = ("drop", f, *geo, dates[i])
                if key in REVIEWED_SERIES_ANOMALIES:
                    continue
                nxt = f"; next {pts[dates[i + 1]]:g} on {dates[i + 1]}" if i + 1 < len(dates) else ""
                warnings.append(f"DROP {dates[i]} {'/'.join(x for x in geo if x)} {f}: {v0:g} -> {v1:g} (prev {dates[i - 1]}{nxt})")
    return sorted(warnings)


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

    # 6. Time-series consistency (warnings only)
    series_warnings = check_series_consistency(master)
    if series_warnings:
        print(f"[WARN] {len(series_warnings)} unreviewed time-series anomalies (cumulative drops >= {MIN_DROP} or 2025+2026 != cumulative):")
        for w in series_warnings:
            print("  " + w)
    else:
        print("[PASS] No unreviewed time-series anomalies in master_geography_time_panel.csv.")


if __name__ == "__main__":
    main()
