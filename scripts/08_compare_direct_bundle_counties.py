"""
08_compare_direct_bundle_counties.py

Compares the county-level data (`dataset == 'county'`) from
`direct_scrapers/data/bundle_measles/dist/measles_direct.parquet` against:
  1. `data/tables/subnational_county_department_cases_by_report.csv` (county-by-county)
  2. `data/tables/us_state_cases_by_report.csv` (state-aggregated county sums vs state totals)

Outputs:
  - `data/comparison/county_direct_bundle_vs_vmoc_subnational.csv`
  - `data/comparison/county_sums_direct_bundle_vs_vmoc_state.csv`
"""

import sys
sys.modules["pandas"] = None  # Pure PyArrow execution without numpy/pandas ABI conflict

import csv
import gzip
import math
import re
from collections import defaultdict
from pathlib import Path
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
PQ_PATH = ROOT / "direct_scrapers" / "data" / "bundle_measles" / "dist" / "measles_direct.parquet"
SUB_PATH = ROOT / "data" / "tables" / "subnational_county_department_cases_by_report.csv"
ST_PATH = ROOT / "data" / "tables" / "us_state_cases_by_report.csv"
FIPS_PATH = ROOT / "direct_scrapers" / "resources" / "all_fips.csv.gz"
COMP_DIR = ROOT / "data" / "comparison"


def clean_cty(s: str) -> str:
    s = s.strip().lower()
    s = s.replace("doña ana", "dona ana").replace("doña ana", "dona ana")
    s = s.replace("miani-dade", "miami-dade").replace("miani dade", "miami dade")
    s = re.sub(r"\s+(county|parish|borough|census area|municipality|city and borough)$", "", s)
    s = re.sub(r"^st\.?\s+", "saint ", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    s = " ".join(s.split())
    if s == "andrew":
        s = "andrews"
    return s


def pearson_r(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return float("nan")
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return num / den if den > 0 else float("nan")


def main() -> None:
    COMP_DIR.mkdir(parents=True, exist_ok=True)

    state_name_to_fips = {}
    state_fips_to_abbr = {}
    county_lookup = {}
    with gzip.open(FIPS_PATH, "rt", encoding="utf-8-sig") as f:
        first_line = f.readline()
        delim = "\t" if "\t" in first_line and "," not in first_line else ","
        f.seek(0)
        for r in csv.DictReader(f, delimiter=delim):
            g = r["geography"].strip()
            gn = r["geography_name"].strip()
            st = r["state"].strip()
            if len(g) == 2 and g != "00" and g.isdigit() and int(g) <= 56 and gn != "NA":
                state_name_to_fips[gn] = g
                state_fips_to_abbr[g] = st
            elif len(g) == 5:
                sf = g[:2]
                if sf not in state_fips_to_abbr and st:
                    state_fips_to_abbr[sf] = st
                county_lookup[(sf, clean_cty(gn))] = (g, gn)

    state_name_to_fips["New York City"] = "3651000"
    state_fips_to_abbr["3651000"] = "NYC"
    state_fips_to_name = {v: k for k, v in state_name_to_fips.items()}

    bundle = pq.ParquetFile(str(PQ_PATH)).read().to_pylist()
    b_cnty = [r for r in bundle if r["dataset"] == "county" and r["time"] >= "2025-01-01"]
    b_state = [r for r in bundle if r["dataset"] == "state" and r["time"] >= "2025-01-01"]

    # Classify county table reference period per direct source
    CUM_OUTBREAK_CNTY_SOURCES = {"sc", "ut", "id"}
    Y2025_CNTY_SOURCES = {"ak", "ks"}

    bundle_cnty_by_fips_period = {}
    bundle_cnty_by_src = defaultdict(list)
    for r in b_cnty:
        src = r["source"]
        yr = r["time"][:4]
        if src in CUM_OUTBREAK_CNTY_SOURCES:
            period = "2025-2026"
        elif src in Y2025_CNTY_SOURCES or yr == "2025":
            period = "2025"
        else:
            period = "2026"
        bundle_cnty_by_fips_period[(r["geography"], period)] = r
        bundle_cnty_by_src[(src, period)].append(r)

    # --------------------------------------------------------------------------
    # 1. County-by-County Comparison vs subnational_county_department_cases_by_report.csv
    # --------------------------------------------------------------------------
    sub_usa = [r for r in csv.DictReader(SUB_PATH.open(encoding="utf-8")) if r["iso3"] == "USA"]

    vmoc_sub_parsed = []
    for r in sub_usa:
        adm1 = r["admin1"].strip()
        adm2 = r["admin2"].strip()
        sfips = state_name_to_fips.get(adm1)
        if not sfips:
            continue
        hit = county_lookup.get((sfips, clean_cty(adm2)))
        if not hit:
            continue
        cfips, cname = hit
        c25 = int(r["cases_2025"]) if r["cases_2025"] else None
        c26 = int(r["cases_2026"]) if r["cases_2026"] else None
        ccum = int(r["cases_cumulative"]) if r["cases_cumulative"] else None
        rng = r["cases_range_text"].strip()

        if c25 is not None and c26 is not None:
            vmoc_sub_parsed.append((adm1, sfips, cfips, cname, "2025", r["report_date"], c25, rng))
            vmoc_sub_parsed.append((adm1, sfips, cfips, cname, "2026", r["report_date"], c26, rng))
        elif c26 is not None:
            vmoc_sub_parsed.append((adm1, sfips, cfips, cname, "2026", r["report_date"], c26, rng))
        elif c25 is not None:
            vmoc_sub_parsed.append((adm1, sfips, cfips, cname, "2025", r["report_date"], c25, rng))
        elif ccum is not None:
            p = "2025" if r["report_date"][:4] == "2025" else "2026"
            vmoc_sub_parsed.append((adm1, sfips, cfips, cname, p, r["report_date"], ccum, rng))
        elif rng:
            p = "2025" if r["report_date"][:4] == "2025" else "2026"
            vmoc_sub_parsed.append((adm1, sfips, cfips, cname, p, r["report_date"], None, rng))

    max_dt_by_state_period = defaultdict(str)
    for adm1, sfips, cfips, cname, per, rdt, val, rng in vmoc_sub_parsed:
        if rdt > max_dt_by_state_period[(adm1, per)]:
            max_dt_by_state_period[(adm1, per)] = rdt

    vmoc_on_latest_slide = {}
    vmoc_latest_ever_county = {}
    for adm1, sfips, cfips, cname, per, rdt, val, rng in sorted(vmoc_sub_parsed, key=lambda x: x[5]):
        vmoc_latest_ever_county[(cfips, per)] = (adm1, sfips, cname, rdt, val, rng)
        if rdt == max_dt_by_state_period[(adm1, per)]:
            vmoc_on_latest_slide[(cfips, per)] = (adm1, sfips, cname, rdt, val, rng)

    all_keys = sorted(set(bundle_cnty_by_fips_period.keys()) | set(vmoc_latest_ever_county.keys()))
    cnty_comp_rows = []
    for cfips, per in all_keys:
        b_row = bundle_cnty_by_fips_period.get((cfips, per))
        v_lat = vmoc_on_latest_slide.get((cfips, per))
        v_ever = vmoc_latest_ever_county.get((cfips, per))
        v_use = v_lat if v_lat is not None else v_ever

        sfips = cfips[:2]
        st_abbr = state_fips_to_abbr.get(sfips, "")
        st_name = state_fips_to_name.get(sfips, "")
        cname = b_row["geography_name"] if b_row else (v_use[2] if v_use else cfips)

        b_val = b_row["value"] if b_row else None
        b_time = b_row["time"] if b_row else ""
        b_upd = b_row["source_update_date"] if b_row else ""
        b_src = b_row["source"] if b_row else ""

        v_val = v_use[4] if v_use else None
        v_dt = v_use[3] if v_use else ""
        v_rng = v_use[5] if v_use else ""
        on_final_slide = (v_lat is not None)
        diff = (b_val - v_val) if (b_val is not None and v_val is not None) else None

        if b_row and v_use:
            status = "in_both"
        elif b_row:
            status = "direct_bundle_only"
        else:
            status = "vmoc_subnational_only"

        cnty_comp_rows.append({
            "state": st_name,
            "state_abbr": st_abbr,
            "county_fips": cfips,
            "county_name": cname,
            "period": per,
            "coverage_status": status,
            "direct_source": b_src,
            "direct_time": b_time,
            "direct_source_update_date": b_upd,
            "direct_cases": b_val,
            "vmoc_report_date": v_dt,
            "vmoc_on_latest_state_slide": on_final_slide,
            "vmoc_cases": v_val,
            "vmoc_range_text": v_rng,
            "diff_direct_minus_vmoc": diff,
        })

    out_cnty_csv = COMP_DIR / "county_direct_bundle_vs_vmoc_subnational.csv"
    with out_cnty_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(cnty_comp_rows[0].keys()))
        w.writeheader()
        w.writerows(cnty_comp_rows)

    # --------------------------------------------------------------------------
    # 2. State-Aggregated County Sums vs us_state_cases_by_report.csv
    # --------------------------------------------------------------------------
    st_all = list(csv.DictReader(ST_PATH.open(encoding="utf-8")))
    latest_vmoc_report_dt = max(r["report_date"] for r in st_all)
    vmoc_st_latest = {r["fips"].strip(): r for r in st_all if r["report_date"] == latest_vmoc_report_dt}

    b_state_by_src = defaultdict(list)
    for r in b_state:
        b_state_by_src[r["source"]].append(r)

    src_to_geo = {r["source"]: r["geography"] for r in bundle if r["dataset"] == "state"}
    all_48_sources = sorted(src_to_geo.keys())
    state_sum_comp_rows = []

    for src in all_48_sources:
        gfips = src_to_geo[src]
        jname = "New York City" if gfips == "3651000" else state_fips_to_name.get(gfips, src.upper())
        v_st = vmoc_st_latest.get(gfips, {})

        v_c25 = int(v_st.get("cases_2025_confirmed") or 0)
        v_p25 = int(v_st.get("cases_2025_probable") or 0)
        v_c26 = int(v_st.get("cases_2026_confirmed") or 0)
        v_p26 = int(v_st.get("cases_2026_probable") or 0)
        v_cum = int(v_st.get("cases_cumulative") or 0)
        v_tot_incl_prob = v_cum + v_p25 + v_p26

        c_25_rows = bundle_cnty_by_src.get((src, "2025"), [])
        c_26_rows = bundle_cnty_by_src.get((src, "2026"), [])
        c_cum_rows = bundle_cnty_by_src.get((src, "2025-2026"), [])

        has_cnty = bool(c_25_rows or c_26_rows or c_cum_rows)
        sum_c25 = sum(r["value"] for r in c_25_rows if r["value"] is not None) if c_25_rows else None
        sum_c26 = sum(r["value"] for r in c_26_rows if r["value"] is not None) if c_26_rows else None
        sum_ccum = sum(r["value"] for r in c_cum_rows if r["value"] is not None) if c_cum_rows else None

        bst_rs = sorted(b_state_by_src.get(src, []), key=lambda x: x["time"])
        b_st_latest = bst_rs[-1]["value"] if bst_rs else None
        b_upd = bst_rs[-1]["source_update_date"] if bst_rs else ""

        if not has_cnty:
            basis = "no_county_data_upstream"
            cnty_sum_aligned = None
            vmoc_aligned = v_c26 if v_c26 > 0 else v_cum
            n_pos_cnty = 0
            n_na_cnty = 0
        elif c_cum_rows:
            basis = "2025-2026_cumulative"
            cnty_sum_aligned = sum_ccum
            vmoc_aligned = v_cum
            n_pos_cnty = sum(1 for r in c_cum_rows if (r["value"] or 0) > 0)
            n_na_cnty = sum(1 for r in c_cum_rows if r["value"] is None)
        elif c_25_rows and c_26_rows:
            basis = "2025+2026_both_years"
            cnty_sum_aligned = (sum_c25 or 0) + (sum_c26 or 0)
            vmoc_aligned = v_cum
            n_pos_cnty = len({r["geography"] for r in (c_25_rows + c_26_rows) if (r["value"] or 0) > 0})
            n_na_cnty = sum(1 for r in (c_25_rows + c_26_rows) if r["value"] is None)
        elif c_25_rows:
            basis = "2025_only"
            cnty_sum_aligned = sum_c25
            vmoc_aligned = v_c25
            n_pos_cnty = sum(1 for r in c_25_rows if (r["value"] or 0) > 0)
            n_na_cnty = sum(1 for r in c_25_rows if r["value"] is None)
        else:
            if src in ("oh", "mo"):
                basis = "rolling_12mo_or_cumulative"
                cnty_sum_aligned = sum_c26
                vmoc_aligned = v_cum
            else:
                basis = "2026_ytd"
                cnty_sum_aligned = sum_c26
                vmoc_aligned = v_c26
            n_pos_cnty = sum(1 for r in c_26_rows if (r["value"] or 0) > 0)
            n_na_cnty = sum(1 for r in c_26_rows if r["value"] is None)

        diff_vs_vmoc = (cnty_sum_aligned - vmoc_aligned) if cnty_sum_aligned is not None else None

        if src == "ut" and len(bst_rs) >= 2:
            direct_state_aligned = sum(x["value"] or 0 for x in bst_rs if x["time"][:4] in ("2025", "2026"))
        elif basis == "2025+2026_both_years":
            direct_state_aligned = sum(x["value"] or 0 for x in bst_rs if x["time"][:4] in ("2025", "2026"))
        else:
            direct_state_aligned = b_st_latest
        diff_vs_direct_state = (cnty_sum_aligned - direct_state_aligned) if (cnty_sum_aligned is not None and direct_state_aligned is not None) else None

        state_sum_comp_rows.append({
            "source": src,
            "geography": gfips,
            "jurisdiction": jname,
            "has_county_data": has_cnty,
            "comparison_basis": basis,
            "direct_update_date": b_upd,
            "n_positive_counties": n_pos_cnty,
            "n_suppressed_counties": n_na_cnty,
            "direct_county_sum_2025": round(sum_c25, 1) if sum_c25 is not None else None,
            "direct_county_sum_2026": round(sum_c26, 1) if sum_c26 is not None else None,
            "direct_county_sum_aligned": round(cnty_sum_aligned, 1) if cnty_sum_aligned is not None else None,
            "direct_state_aligned": round(direct_state_aligned, 1) if direct_state_aligned is not None else None,
            "diff_county_sum_minus_direct_state": round(diff_vs_direct_state, 1) if diff_vs_direct_state is not None else None,
            "vmoc_report_date": latest_vmoc_report_dt,
            "vmoc_state_2025_confirmed": v_c25,
            "vmoc_state_2026_confirmed": v_c26,
            "vmoc_state_2026_probable": v_p26,
            "vmoc_state_cumulative_confirmed": v_cum,
            "vmoc_state_cumulative_incl_probable": v_tot_incl_prob,
            "vmoc_state_aligned": vmoc_aligned,
            "diff_county_sum_minus_vmoc_state": round(diff_vs_vmoc, 1) if diff_vs_vmoc is not None else None,
        })

    out_st_csv = COMP_DIR / "county_sums_direct_bundle_vs_vmoc_state.csv"
    with out_st_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(state_sum_comp_rows[0].keys()))
        w.writeheader()
        w.writerows(state_sum_comp_rows)

    with_cnty = [r for r in state_sum_comp_rows if r["has_county_data"]]
    internal_exact = sum(1 for r in with_cnty if r["diff_county_sum_minus_direct_state"] == 0)
    internal_w1 = sum(1 for r in with_cnty if r["diff_county_sum_minus_direct_state"] is not None and abs(r["diff_county_sum_minus_direct_state"]) <= 1)
    print(f"Wrote {out_cnty_csv} ({len(cnty_comp_rows)} rows)")
    print(f"Wrote {out_st_csv} ({len(state_sum_comp_rows)} rows)")
    print(f"Internal county-to-state consistency: exact={internal_exact}/{len(with_cnty)}, within +-1={internal_w1}/{len(with_cnty)}")


if __name__ == "__main__":
    main()
