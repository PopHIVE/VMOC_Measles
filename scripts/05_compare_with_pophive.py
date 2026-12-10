"""
05_compare_with_pophive.py

Quantitative comparison between Yale VMoC scraped outputs (`data/tables/`) and
PopHIVE Measles Surveillance datasets (`PopHIVE/Ingest/data/bundle_measles/dist/`
and upstream JHU CSSE `CSSEGISandData/measles_data`):

  1. National US Time-Series Comparison across all 77 VMoC report dates
     (`data/comparison/national_timeseries_vmoc_vs_pophive.csv`)
  2. State-Level Cross-Sectional & Longitudinal Comparison (50 states + DC)
     (`data/comparison/state_latest_vmoc_vs_pophive.csv`,
      `data/comparison/state_longitudinal_vmoc_vs_pophive.csv`)
  3. County-Level Case & Kindergarten MMR Coverage Comparison
     (`data/comparison/county_vmoc_vs_pophive_jhu.csv`)
  4. Age, Vaccination Status, and Hospitalization Comparison
     (`data/comparison/demographics_vmoc_vs_pophive_cdc.csv`)
"""

import sys
sys.modules["pandas"] = None  # Pure PyArrow execution without numpy/pandas ABI conflict

import csv
import gzip
import lzma
import math
import os
import re
from collections import defaultdict
from datetime import date, datetime

import pyarrow.parquet as pq

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TABLES_DIR = os.path.join(REPO_ROOT, "data", "tables")
COMP_DIR = os.path.join(REPO_ROOT, "data", "comparison")


def parse_iso(d_str: str) -> date:
    return datetime.strptime(d_str, "%Y-%m-%d").date()


def load_csv(path: str) -> list[dict]:
    if path.endswith(".xz"):
        with lzma.open(path, "rt", encoding="utf-8") as f:
            return list(csv.DictReader(f))
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path: str, rows: list[dict], fieldnames: list[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def pearson_r(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return float("nan")
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys))
    return num / den if den > 0 else float("nan")


def main():
    pophive_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(REPO_ROOT), "ingest")
    os.makedirs(COMP_DIR, exist_ok=True)

    def resolve_ph(rel_ingest: str, flat_name: str) -> str:
        p1 = os.path.join(pophive_dir, rel_ingest)
        return p1 if os.path.exists(p1) else os.path.join(pophive_dir, flat_name)

    # --------------------------------------------------------------------------
    # 1. Load FIPS lookup from PopHIVE resources/all_fips.csv.gz
    # --------------------------------------------------------------------------
    state_name_to_fips = {}
    county_lookup = {}  # (state_name_upper, clean_county_upper) -> 5-digit fips
    fips_to_county_name = {}
    fips_path = resolve_ph(os.path.join("resources", "all_fips.csv.gz"), "all_fips.csv.gz")
    with gzip.open(fips_path, "rt", encoding="utf-8-sig") as f:
        first_line = f.readline()
        delim = "\t" if "\t" in first_line and "," not in first_line else ","
        f.seek(0)
        for r in csv.DictReader(f, delimiter=delim):
            g = r["geography"].strip()
            gn = r["geography_name"].strip()
            st_abbr = r.get("state", "").strip()
            if len(g) == 2 and g != "00" and g.isdigit() and int(g) <= 56 and gn != "NA":
                state_name_to_fips[gn] = g
            elif len(g) == 5:
                fips_to_county_name[g] = (gn, st_abbr)
                c_clean = re.sub(r"\s+(County|Parish|Borough|Census Area|Municipality|city)$", "", gn, flags=re.I).strip().upper()
                c_clean = c_clean.replace("DOÑA ANA", "DONA ANA").replace("ST.", "ST")
                county_lookup[(st_abbr.upper(), c_clean)] = g

    state_fips_to_name = {v: k for k, v in state_name_to_fips.items()}
    state_abbr_map = {}
    for g, (gn, st_abbr) in fips_to_county_name.items():
        sf = g[:2]
        if sf in state_fips_to_name and st_abbr:
            state_abbr_map[state_fips_to_name[sf]] = st_abbr
    state_abbr_map["District of Columbia"] = "DC"

    # --------------------------------------------------------------------------
    # 2. Load PopHIVE Parquet Tables + Raw JHU CSSE Table
    # --------------------------------------------------------------------------
    st_pq = pq.ParquetFile(resolve_ph(os.path.join("data", "bundle_measles", "dist", "measles_state.parquet"), "measles_state.parquet")).read().to_pylist()
    cnty_pq = pq.ParquetFile(resolve_ph(os.path.join("data", "bundle_measles", "dist", "measles_county.parquet"), "measles_county.parquet")).read().to_pylist()
    age_pq = pq.ParquetFile(resolve_ph(os.path.join("data", "bundle_measles", "dist", "measles_cases_by_age.parquet"), "measles_cases_by_age.parquet")).read().to_pylist()
    jhu_raw_rows = load_csv(resolve_ph(os.path.join("data", "measles_jhu", "raw", "measles_county_all_updates_detailed.csv.xz"), "measles_county_all_updates_detailed.csv"))

    # Build cumulative series by date for:
    #  a) PopHIVE CDC onset-week series (`cdc_measles_cases`, United States)
    cdc_onset_weekly = sorted(
        [(r["date"], int(r["year"]), float(r["value"] or 0)) for r in st_pq if r["source"] == "cdc_measles_cases" and r["date"] >= date(2025, 1, 1)],
        key=lambda x: x[0],
    )

    #  b) PopHIVE CDC real-time published dashboard snapshot (`measles_cases_by_age`, age=Total, vax=Total, type=cumulative cases)
    #     Note: resets in 2026 (YTD cumulative for that year!)
    cdc_published_ytd = sorted(
        [
            (r["date"], int(r["year"]), float(r["value"] or 0))
            for r in age_pq
            if r["type"] == "cumulative cases" and r["age"] == "Total" and r["vax_group"] == "Total"
        ],
        key=lambda x: x[0],
    )

    #  c) PopHIVE JHU State & National weekly incident -> cumulative series
    jhu_state_weekly = defaultdict(list)
    for r in st_pq:
        if r["source"] == "jhu_measles_cases":
            jhu_state_weekly[r["geography"]].append((r["date"], int(r["year"]), float(r["value"] or 0)))
    for g in jhu_state_weekly:
        jhu_state_weekly[g].sort(key=lambda x: x[0])

    #  d) Raw JHU CSSE lab-confirmed daily series by state (including "Unknown County, <State>" that PopHIVE dropped!)
    raw_jhu_state_daily = defaultdict(list)
    for r in jhu_raw_rows:
        if r["outcome_type"] != "case_lab-confirmed":
            continue
        dt = parse_iso(r["date"])
        val = float(r["value"] or 0)
        loc = r["location_name"]
        st_part = loc.split(",")[-1].strip()
        if st_part == "New York City":
            st_part = "New York"
        raw_jhu_state_daily[st_part].append((dt, dt.year, val))
        raw_jhu_state_daily["United States"].append((dt, dt.year, val))

    #  e) PopHIVE CDC NNDSS state cumulative YTD series (`cdc_measles_cases_nnds_cum`)
    nnds_state_weekly = defaultdict(list)
    for r in st_pq:
        if r["source"] == "cdc_measles_cases_nnds_cum" and r["date"] >= date(2025, 1, 1):
            nnds_state_weekly[r["geography"]].append((r["date"], int(r["year"]), float(r["value"] or 0)))
    for g in nnds_state_weekly:
        nnds_state_weekly[g].sort(key=lambda x: x[0])

    def cum_inc_up_to(series, cutoff: date, target_year: int = None) -> int:
        return int(round(sum(v for dt, yr, v in series if dt <= cutoff and (target_year is None or yr == target_year))))

    def latest_ytd_up_to(series, cutoff: date, target_year: int) -> int:
        sub = [v for dt, yr, v in series if dt <= cutoff and yr == target_year]
        return int(round(sub[-1])) if sub else 0

    # --------------------------------------------------------------------------
    # 3. Load VMoC US State & Americas Country Tables
    # --------------------------------------------------------------------------
    vmoc_us_raw = load_csv(os.path.join(TABLES_DIR, "us_state_cases_by_report.csv"))
    vmoc_am_raw = load_csv(os.path.join(TABLES_DIR, "americas_country_morbidity_by_report.csv"))

    # Aggregate VMoC US states (combining New York + New York City into "New York" for 50-state+DC alignment with PopHIVE)
    vmoc_by_date_state = defaultdict(lambda: {"c25": 0, "p25": 0, "c26": 0, "p26": 0, "cum": 0, "deaths": 0, "mmr": None})
    all_vmoc_dates = sorted({r["report_date"] for r in vmoc_us_raw})

    for r in vmoc_us_raw:
        dt = r["report_date"]
        st = "New York" if r["state"] in ("New York", "New York City") else r["state"]
        entry = vmoc_by_date_state[(dt, st)]
        c25 = int(r["cases_2025_confirmed"] or 0)
        p25 = int(r["cases_2025_probable"] or 0)
        c26 = int(r["cases_2026_confirmed"] or 0)
        p26 = int(r["cases_2026_probable"] or 0)
        cum = int(r["cases_cumulative"] or 0)
        d_cum = int(r["deaths_cumulative"] or 0)
        entry["c25"] += c25
        entry["p25"] += p25
        entry["c26"] += c26
        entry["p26"] += p26
        entry["cum"] += cum
        entry["deaths"] += d_cum
        if r["mmr_kindergarten_coverage_pct"] and r["state"] != "New York City":
            entry["mmr"] = float(r["mmr_kindergarten_coverage_pct"])

    # --------------------------------------------------------------------------
    # 4. Build National Time-Series Comparison across all 77 VMoC Report Dates
    # --------------------------------------------------------------------------
    nat_rows = []
    for dt_s in all_vmoc_dates:
        dt = parse_iso(dt_s)
        states_on_dt = [st for (d, st) in vmoc_by_date_state if d == dt_s]
        vmoc_cum = sum(vmoc_by_date_state[(dt_s, st)]["cum"] for st in states_on_dt)
        vmoc_25 = sum(vmoc_by_date_state[(dt_s, st)]["c25"] for st in states_on_dt)
        vmoc_26 = sum(vmoc_by_date_state[(dt_s, st)]["c26"] for st in states_on_dt) if dt.year == 2026 else 0
        vmoc_prob = sum(vmoc_by_date_state[(dt_s, st)]["p25"] + vmoc_by_date_state[(dt_s, st)]["p26"] for st in states_on_dt)

        # PopHIVE CDC published YTD snapshot (2025 + 2026)
        cdc_pub_25 = latest_ytd_up_to(cdc_published_ytd, dt, 2025)
        cdc_pub_26 = latest_ytd_up_to(cdc_published_ytd, dt, 2026) if dt.year == 2026 else 0
        # Once in 2026, final 2025 CDC total is 2,289 (from cdc_onset_weekly 2025 sum)
        cdc_pub_cum = (2289 + cdc_pub_26) if dt.year == 2026 else cdc_pub_25

        # PopHIVE CDC retroactive onset-week cumulative
        cdc_onset_25 = cum_inc_up_to(cdc_onset_weekly, dt, 2025)
        cdc_onset_26 = cum_inc_up_to(cdc_onset_weekly, dt, 2026)
        cdc_onset_cum = cdc_onset_25 + cdc_onset_26

        # PopHIVE JHU (as ingested in measles_state.parquet)
        ph_jhu_25 = cum_inc_up_to(jhu_state_weekly["United States"], dt, 2025)
        ph_jhu_26 = cum_inc_up_to(jhu_state_weekly["United States"], dt, 2026)
        ph_jhu_cum = ph_jhu_25 + ph_jhu_26

        # Raw upstream JHU CSSE (before PopHIVE 00XXX truncation)
        raw_jhu_25 = cum_inc_up_to(raw_jhu_state_daily["United States"], dt, 2025)
        raw_jhu_26 = cum_inc_up_to(raw_jhu_state_daily["United States"], dt, 2026)
        raw_jhu_cum = raw_jhu_25 + raw_jhu_26

        # PopHIVE CDC NNDSS sum across all states
        nnds_25 = sum(latest_ytd_up_to(nnds_state_weekly[g], dt, 2025) for g in nnds_state_weekly)
        nnds_26 = sum(latest_ytd_up_to(nnds_state_weekly[g], dt, 2026) for g in nnds_state_weekly) if dt.year == 2026 else 0
        nnds_cum = nnds_25 + nnds_26

        nat_rows.append({
            "report_date": dt_s,
            "vmoc_us_confirmed_2025": vmoc_25,
            "vmoc_us_confirmed_2026": vmoc_26,
            "vmoc_us_confirmed_cumulative": vmoc_cum,
            "vmoc_us_probable_cumulative": vmoc_prob,
            "pophive_cdc_published_cumulative": cdc_pub_cum,
            "pophive_cdc_onset_cumulative": cdc_onset_cum,
            "pophive_cdc_nndss_cumulative": nnds_cum,
            "pophive_jhu_cumulative": ph_jhu_cum,
            "raw_jhu_csse_cumulative": raw_jhu_cum,
            "diff_vmoc_minus_pophive_cdc_published": vmoc_cum - cdc_pub_cum,
            "diff_vmoc_minus_pophive_jhu": vmoc_cum - ph_jhu_cum,
            "diff_vmoc_minus_raw_jhu": vmoc_cum - raw_jhu_cum,
            "diff_vmoc_minus_pophive_nndss": vmoc_cum - nnds_cum,
        })

    write_csv(
        os.path.join(COMP_DIR, "national_timeseries_vmoc_vs_pophive.csv"),
        nat_rows,
        list(nat_rows[0].keys()),
    )

    # --------------------------------------------------------------------------
    # 5. State-Level Cross-Sectional (Latest 2026-12-06) & Full Longitudinal Panel
    # --------------------------------------------------------------------------
    all_51_states = sorted(state_name_to_fips.keys())
    latest_dt_s = "2026-12-06"
    latest_dt = parse_iso(latest_dt_s)

    # Also grab HealthMap MMR state coverage from PopHIVE measles_state.parquet
    ph_mmr_state = {}
    for r in st_pq:
        if r["source"] == "mmr_coverage_healthmap":
            ph_mmr_state[r["geography"]] = round(float(r["value"]) * 100.0 if float(r["value"]) <= 1.5 else float(r["value"]), 2)

    # Latest VMoC state MMR coverage (from earliest 2025 kindergarten table where all 50 states were listed)
    vmoc_mmr_state = {}
    for r in vmoc_us_raw:
        if r["mmr_kindergarten_coverage_pct"] and r["state"] != "New York City":
            vmoc_mmr_state[r["state"]] = float(r["mmr_kindergarten_coverage_pct"])

    state_latest_rows = []
    for st in all_51_states:
        vm = vmoc_by_date_state.get((latest_dt_s, st), {"c25": 0, "p25": 0, "c26": 0, "p26": 0, "cum": 0, "deaths": 0})
        ph_j25 = cum_inc_up_to(jhu_state_weekly.get(st, []), latest_dt, 2025)
        ph_j26 = cum_inc_up_to(jhu_state_weekly.get(st, []), latest_dt, 2026)
        ph_jcum = ph_j25 + ph_j26

        raw_j25 = cum_inc_up_to(raw_jhu_state_daily.get(st, []), latest_dt, 2025)
        raw_j26 = cum_inc_up_to(raw_jhu_state_daily.get(st, []), latest_dt, 2026)
        raw_jcum = raw_j25 + raw_j26

        nnds_25 = latest_ytd_up_to(nnds_state_weekly.get(st, []), latest_dt, 2025)
        nnds_26 = latest_ytd_up_to(nnds_state_weekly.get(st, []), latest_dt, 2026)
        nnds_cum = nnds_25 + nnds_26

        state_latest_rows.append({
            "state": st,
            "state_abbr": state_abbr_map.get(st, ""),
            "fips": state_name_to_fips[st],
            "vmoc_2025_confirmed": vm["c25"],
            "pophive_jhu_2025": ph_j25,
            "raw_jhu_2025": raw_j25,
            "pophive_cdc_nndss_2025": nnds_25,
            "vmoc_2026_confirmed": vm["c26"],
            "vmoc_2026_probable": vm["p26"],
            "pophive_jhu_2026": ph_j26,
            "raw_jhu_2026": raw_j26,
            "pophive_cdc_nndss_2026": nnds_26,
            "vmoc_cumulative_confirmed": vm["cum"],
            "vmoc_cumulative_total_incl_probable": vm["cum"] + vm["p25"] + vm["p26"],
            "pophive_jhu_cumulative": ph_jcum,
            "raw_jhu_cumulative": raw_jcum,
            "pophive_cdc_nndss_cumulative": nnds_cum,
            "diff_cum_vmoc_minus_pophive_jhu": vm["cum"] - ph_jcum,
            "diff_cum_vmoc_minus_raw_jhu": vm["cum"] - raw_jcum,
            "diff_cum_vmoc_minus_nndss": vm["cum"] - nnds_cum,
            "pophive_jhu_dropped_unknown_county_cases": raw_jcum - ph_jcum,
            "vmoc_mmr_kindergarten_pct": vmoc_mmr_state.get(st),
            "pophive_healthmap_mmr_pct": ph_mmr_state.get(st),
        })

    state_latest_rows.sort(key=lambda x: x["vmoc_cumulative_confirmed"], reverse=True)
    write_csv(
        os.path.join(COMP_DIR, "state_latest_vmoc_vs_pophive.csv"),
        state_latest_rows,
        list(state_latest_rows[0].keys()),
    )

    # Full State x Report Date longitudinal comparison
    state_long_rows = []
    for dt_s in all_vmoc_dates:
        dt = parse_iso(dt_s)
        for st in all_51_states:
            vm = vmoc_by_date_state.get((dt_s, st), {"c25": 0, "p25": 0, "c26": 0, "p26": 0, "cum": 0})
            ph_jcum = cum_inc_up_to(jhu_state_weekly.get(st, []), dt)
            raw_jcum = cum_inc_up_to(raw_jhu_state_daily.get(st, []), dt)
            nnds_cum = latest_ytd_up_to(nnds_state_weekly.get(st, []), dt, 2025) + (
                latest_ytd_up_to(nnds_state_weekly.get(st, []), dt, 2026) if dt.year == 2026 else 0
            )
            if vm["cum"] > 0 or ph_jcum > 0 or raw_jcum > 0 or nnds_cum > 0:
                state_long_rows.append({
                    "report_date": dt_s,
                    "state": st,
                    "fips": state_name_to_fips[st],
                    "vmoc_cumulative_confirmed": vm["cum"],
                    "pophive_jhu_cumulative": ph_jcum,
                    "raw_jhu_cumulative": raw_jcum,
                    "pophive_cdc_nndss_cumulative": nnds_cum,
                    "diff_vmoc_minus_pophive_jhu": vm["cum"] - ph_jcum,
                    "diff_vmoc_minus_raw_jhu": vm["cum"] - raw_jcum,
                    "diff_vmoc_minus_nndss": vm["cum"] - nnds_cum,
                })

    write_csv(
        os.path.join(COMP_DIR, "state_longitudinal_vmoc_vs_pophive.csv"),
        state_long_rows,
        list(state_long_rows[0].keys()),
    )

    # --------------------------------------------------------------------------
    # 6. County-Level Comparison (VMoC US counties vs PopHIVE measles_county.parquet)
    # --------------------------------------------------------------------------
    jhu_cnty_weekly = defaultdict(list)
    ph_wapo_vax = {}
    ph_hm_cnty_vax = {}
    for r in cnty_pq:
        g = str(r["geography"])
        src = r["source"]
        if src == "jhu_measles_cases":
            jhu_cnty_weekly[g].append((r["date"], int(r["year"]), float(r["value"] or 0)))
        elif src == "wapo_county_vax_rate" and r["value"] is not None:
            v = float(r["value"])
            ph_wapo_vax[g] = round(v * 100.0 if v <= 1.5 else v, 2)
        elif src == "mmr_coverage_healthmap" and r["value"] is not None:
            v = float(r["value"])
            ph_hm_cnty_vax[g] = round(v * 100.0 if v <= 1.5 else v, 2)

    for g in jhu_cnty_weekly:
        jhu_cnty_weekly[g].sort(key=lambda x: x[0])

    vmoc_sub = [r for r in load_csv(os.path.join(TABLES_DIR, "subnational_county_department_cases_by_report.csv")) if r["iso3"] == "USA"]
    # Take the latest observation per (admin1, admin2) in VMoC and also compare all matched rows
    latest_vmoc_cnty = {}
    all_cnty_matches = []
    for r in vmoc_sub:
        if not r["cases_cumulative"]:
            continue
        st_name = r["admin1"]
        st_abbr = state_abbr_map.get(st_name, "")
        c_clean = r["admin2"].upper().replace("DOÑA ANA", "DONA ANA").replace("Doña Ana".upper(), "DONA ANA").replace("ST.", "ST").strip()
        cfips = county_lookup.get((st_abbr, c_clean))
        if not cfips:
            continue
        dt = parse_iso(r["report_date"])
        vm_c = int(r["cases_cumulative"])
        # Determine whether VMoC county count is 2025-only, 2026-only, or 2025+2026 cumulative
        if r["cases_2026"] and not r["cases_2025"]:
            ph_c = cum_inc_up_to(jhu_cnty_weekly.get(cfips, []), dt, 2026)
            period = "2026"
        elif r["cases_2025"] and not r["cases_2026"]:
            ph_c = cum_inc_up_to(jhu_cnty_weekly.get(cfips, []), dt, 2025)
            period = "2025"
        else:
            ph_c = cum_inc_up_to(jhu_cnty_weekly.get(cfips, []), dt)
            period = "2025-2026"

        vm_mmr = float(r["mmr_kindergarten_coverage_pct"]) if r["mmr_kindergarten_coverage_pct"] else None
        rec = {
            "report_date": r["report_date"],
            "state": st_name,
            "state_abbr": st_abbr,
            "county": r["admin2"],
            "county_fips": cfips,
            "reference_period": period,
            "vmoc_cases": vm_c,
            "pophive_jhu_cases": ph_c,
            "diff_vmoc_minus_pophive_jhu": vm_c - ph_c,
            "vmoc_kindergarten_mmr_pct": vm_mmr,
            "pophive_wapo_mmr_pct": ph_wapo_vax.get(cfips),
            "pophive_healthmap_mmr_pct": ph_hm_cnty_vax.get(cfips),
        }
        all_cnty_matches.append(rec)
        latest_vmoc_cnty[(st_abbr, cfips, period)] = rec

    write_csv(
        os.path.join(COMP_DIR, "county_vmoc_vs_pophive_jhu.csv"),
        all_cnty_matches,
        list(all_cnty_matches[0].keys()),
    )

    # --------------------------------------------------------------------------
    # 7. Age & Vaccination Breakdown Comparison (VMoC vs PopHIVE CDC Age/Vax)
    # --------------------------------------------------------------------------
    # Compare key benchmark dates (Year-End 2025, Aug 16 2026, Aug 23 2026, Dec 6 2026)
    demo_comp = [
        # Dec 6, 2026 (2026 YTD): VMoC Slide 6 vs PopHIVE measles_cases_by_age 2026-12-05
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "Age <5 years (%)", "vmoc_pct": 18.0, "pophive_cdc_pct": round(1250 / 6943 * 100, 2), "diff_pct_pts": round(18.0 - 1250 / 6943 * 100, 2)},
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "Age 5-19 years (%)", "vmoc_pct": 40.0, "pophive_cdc_pct": round(2761 / 6943 * 100, 2), "diff_pct_pts": round(40.0 - 2761 / 6943 * 100, 2)},
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "Age 20+ years (%)", "vmoc_pct": 41.0, "pophive_cdc_pct": round(2898 / 6943 * 100, 2), "diff_pct_pts": round(41.0 - 2898 / 6943 * 100, 2)},
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "Unvaccinated / Unknown (%)", "vmoc_pct": 96.0, "pophive_cdc_pct": round(6734.71 / 6943 * 100, 2), "diff_pct_pts": round(96.0 - 6734.71 / 6943 * 100, 2)},
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "1 MMR dose (%)", "vmoc_pct": 2.0, "pophive_cdc_pct": round(138.86 / 6943 * 100, 2), "diff_pct_pts": round(2.0 - 138.86 / 6943 * 100, 2)},
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "2 MMR doses (%)", "vmoc_pct": 2.0, "pophive_cdc_pct": round(138.86 / 6943 * 100, 2), "diff_pct_pts": round(2.0 - 138.86 / 6943 * 100, 2)},
        {"benchmark_date": "2026-12-06", "period": "2026 YTD", "metric": "Hospitalized (%)", "vmoc_pct": 11.0, "pophive_cdc_pct": round(775 / 6943 * 100, 2), "diff_pct_pts": round(11.0 - 775 / 6943 * 100, 2)},
        # Aug 23, 2026 (2026 YTD): VMoC Slide 4 vs PopHIVE measles_cases_by_age 2026-08-22
        {"benchmark_date": "2026-08-23", "period": "2026 YTD", "metric": "Age <5 years (%)", "vmoc_pct": 20.0, "pophive_cdc_pct": round(522 / 2777 * 100, 2), "diff_pct_pts": round(20.0 - 522 / 2777 * 100, 2)},
        {"benchmark_date": "2026-08-23", "period": "2026 YTD", "metric": "Age 5-19 years (%)", "vmoc_pct": 48.0, "pophive_cdc_pct": round(1314 / 2777 * 100, 2), "diff_pct_pts": round(48.0 - 1314 / 2777 * 100, 2)},
        {"benchmark_date": "2026-08-23", "period": "2026 YTD", "metric": "Age 20+ years (%)", "vmoc_pct": 32.0, "pophive_cdc_pct": round(931 / 2777 * 100, 2), "diff_pct_pts": round(32.0 - 931 / 2777 * 100, 2)},
        {"benchmark_date": "2026-08-23", "period": "2026 YTD", "metric": "Unvaccinated / Unknown (%)", "vmoc_pct": 93.0, "pophive_cdc_pct": round(2610.38 / 2777 * 100, 2), "diff_pct_pts": round(93.0 - 2610.38 / 2777 * 100, 2)},
        {"benchmark_date": "2026-08-23", "period": "2026 YTD", "metric": "Hospitalized (%)", "vmoc_pct": 7.0, "pophive_cdc_pct": round(193 / 2777 * 100, 2), "diff_pct_pts": round(7.0 - 193 / 2777 * 100, 2)},
        # Full Year 2025: VMoC Slide 6 (2025 final summary) vs PopHIVE measles_cases_by_age 2025-12-27
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "Age <5 years (%)", "vmoc_pct": 26.0, "pophive_cdc_pct": round(512 / 2012 * 100, 2), "diff_pct_pts": round(26.0 - 512 / 2012 * 100, 2)},
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "Age 5-19 years (%)", "vmoc_pct": 44.0, "pophive_cdc_pct": round(808 / 2012 * 100, 2), "diff_pct_pts": round(44.0 - 808 / 2012 * 100, 2)},
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "Age 20+ years (%)", "vmoc_pct": 30.0, "pophive_cdc_pct": round(625 / 2012 * 100, 2), "diff_pct_pts": round(30.0 - 625 / 2012 * 100, 2)},
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "Unvaccinated / Unknown (%)", "vmoc_pct": 93.0, "pophive_cdc_pct": round(1871.16 / 2012 * 100, 2), "diff_pct_pts": round(93.0 - 1871.16 / 2012 * 100, 2)},
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "1 MMR dose (%)", "vmoc_pct": 3.0, "pophive_cdc_pct": round(60.36 / 2012 * 100, 2), "diff_pct_pts": round(3.0 - 60.36 / 2012 * 100, 2)},
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "2 MMR doses (%)", "vmoc_pct": 4.0, "pophive_cdc_pct": round(80.48 / 2012 * 100, 2), "diff_pct_pts": round(4.0 - 80.48 / 2012 * 100, 2)},
        {"benchmark_date": "2025-12-28", "period": "2025 Full Year", "metric": "Hospitalized (%)", "vmoc_pct": 11.0, "pophive_cdc_pct": round(222 / 2012 * 100, 2), "diff_pct_pts": round(11.0 - 222 / 2012 * 100, 2)},
    ]
    write_csv(
        os.path.join(COMP_DIR, "demographics_vmoc_vs_pophive_cdc.csv"),
        demo_comp,
        list(demo_comp[0].keys()),
    )

    # --------------------------------------------------------------------------
    # 8. Print Quantitative Summary Metrics
    # --------------------------------------------------------------------------
    print(f"=== 1. NATIONAL TIME-SERIES CORRELATIONS & DIFFERENCES (N={len(nat_rows)} REPORT DATES) ===")
    v_nat = [float(r["vmoc_us_confirmed_cumulative"]) for r in nat_rows]
    c_pub = [float(r["pophive_cdc_published_cumulative"]) for r in nat_rows]
    j_ph = [float(r["pophive_jhu_cumulative"]) for r in nat_rows]
    j_raw = [float(r["raw_jhu_csse_cumulative"]) for r in nat_rows]
    n_ph = [float(r["pophive_cdc_nndss_cumulative"]) for r in nat_rows]

    for label, other in [
        ("PopHIVE CDC Published (weekly)", c_pub),
        ("PopHIVE JHU (measles_state.parquet)", j_ph),
        ("Raw Upstream JHU CSSE", j_raw),
        ("PopHIVE CDC NNDSS (state sum)", n_ph),
    ]:
        diffs = [v - o for v, o in zip(v_nat, other)]
        mae = sum(abs(d) for d in diffs) / len(diffs)
        mean_bias = sum(diffs) / len(diffs)
        r_val = pearson_r(v_nat, other)
        pct_lead = sum(1 for d in diffs if d >= 0) / len(diffs) * 100
        print(f"  VMoC vs {label:36s}: r={r_val:.5f} | mean_diff(VMoC-Other)={mean_bias:+7.1f} | MAE={mae:6.1f} | VMoC>=Other on {pct_lead:5.1f}% of dates")

    print("\n=== 2. KEY NATIONAL MILESTONES ===")
    for dt_check in [
        "2025-03-04", "2025-05-17", "2025-08-17", "2025-12-28",
        "2026-03-15", "2026-05-17", "2026-08-23", "2026-08-30",
        "2026-09-27", "2026-10-25", "2026-11-15", "2026-11-29", "2026-12-06",
    ]:
        r = [x for x in nat_rows if x["report_date"] == dt_check][0]
        print(
            f"  {dt_check}: VMoC={r['vmoc_us_confirmed_cumulative']:5,d} (+{r['vmoc_us_probable_cumulative']:2d} prob) | "
            f"PopHIVE_CDC_Pub={r['pophive_cdc_published_cumulative']:5,d} | "
            f"PopHIVE_JHU={r['pophive_jhu_cumulative']:5,d} | "
            f"Raw_JHU={r['raw_jhu_csse_cumulative']:5,d} | "
            f"PopHIVE_NNDSS={r['pophive_cdc_nndss_cumulative']:5,d}"
        )

    print("\n=== 3. STATE-LEVEL AGREEMENT AT LATEST REPORT (2026-12-06, N=51 JURISDICTIONS) ===")
    v_st = [float(r["vmoc_cumulative_confirmed"]) for r in state_latest_rows]
    j_st = [float(r["pophive_jhu_cumulative"]) for r in state_latest_rows]
    jr_st = [float(r["raw_jhu_cumulative"]) for r in state_latest_rows]
    n_st = [float(r["pophive_cdc_nndss_cumulative"]) for r in state_latest_rows]
    exact_ph_jhu = sum(1 for r in state_latest_rows if abs(r["diff_cum_vmoc_minus_pophive_jhu"]) <= 1)
    exact_raw_jhu = sum(1 for r in state_latest_rows if abs(r["diff_cum_vmoc_minus_raw_jhu"]) <= 1)
    print(f"  VMoC vs PopHIVE JHU (51 states): r={pearson_r(v_st, j_st):.5f} | within +-1 case: {exact_ph_jhu}/51 states | sum(VMoC)={int(sum(v_st)):,d} vs sum(PopHIVE_JHU)={int(sum(j_st)):,d}")
    print(f"  VMoC vs Raw JHU CSSE (51 states): r={pearson_r(v_st, jr_st):.5f} | within +-1 case: {exact_raw_jhu}/51 states | sum(VMoC)={int(sum(v_st)):,d} vs sum(Raw_JHU)={int(sum(jr_st)):,d}")
    print(f"  VMoC vs PopHIVE NNDSS (51 states): r={pearson_r(v_st, n_st):.5f} | sum(VMoC)={int(sum(v_st)):,d} vs sum(PopHIVE_NNDSS)={int(sum(n_st)):,d}")

    print("\n  States with |VMoC - PopHIVE JHU| > 2 cases at 2026-12-06:")
    for r in state_latest_rows:
        if abs(r["diff_cum_vmoc_minus_pophive_jhu"]) > 2:
            print(
                f"    {r['state']:18s}: VMoC={r['vmoc_cumulative_confirmed']:4d} (+{r['vmoc_2026_probable']} prob) | "
                f"PopHIVE_JHU={r['pophive_jhu_cumulative']:4d} | Raw_JHU={r['raw_jhu_cumulative']:4d} "
                f"(dropped_00XXX={r['pophive_jhu_dropped_unknown_county_cases']}) | NNDSS={r['pophive_cdc_nndss_cumulative']:4d}"
            )

    print("\n=== 4. COUNTY-LEVEL AGREEMENT (VMoC US COUNTIES vs POPHIVE JHU COUNTY) ===")
    vc_all = [float(r["vmoc_cases"]) for r in all_cnty_matches]
    jc_all = [float(r["pophive_jhu_cases"]) for r in all_cnty_matches]
    cnty_diffs = [v - j for v, j in zip(vc_all, jc_all)]
    within_2 = sum(1 for d in cnty_diffs if abs(d) <= 2)
    print(f"  Matched county-report observations: N={len(all_cnty_matches):,d} across {len(latest_vmoc_cnty)} unique (county, period) pairs")
    print(f"  Correlation r={pearson_r(vc_all, jc_all):.5f} | MAE={sum(abs(d) for d in cnty_diffs)/len(cnty_diffs):.2f} cases | within +-2 cases: {within_2}/{len(all_cnty_matches)} ({within_2/len(all_cnty_matches)*100:.1f}%)")

    # County MMR vaccination rate correlation (VMoC vs PopHIVE WaPo)
    mmr_pairs = [(r["vmoc_kindergarten_mmr_pct"], r["pophive_wapo_mmr_pct"]) for r in latest_vmoc_cnty.values() if r["vmoc_kindergarten_mmr_pct"] is not None and r["pophive_wapo_mmr_pct"] is not None]
    if mmr_pairs:
        xs, ys = [p[0] for p in mmr_pairs], [p[1] for p in mmr_pairs]
        print(f"  County Kindergarten MMR % (VMoC vs PopHIVE WaPo, N={len(mmr_pairs)} counties): r={pearson_r(xs, ys):.4f}, MAE={sum(abs(x-y) for x,y in mmr_pairs)/len(mmr_pairs):.2f} pct pts")


if __name__ == "__main__":
    main()
