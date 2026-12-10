"""
07_extract_data_point_sources.py

Creates a comprehensive, data-point-level provenance and upstream citation table
(`data/tables/data_point_sources.csv`, plus a deduplicated jurisdiction directory
`data/tables/jurisdiction_source_registry.csv`) covering every extracted quantitative
data point across all archived Yale VMoC Measles Special Reports:

  - Every row in `master_geography_time_panel.csv` (countries, US states, Canadian
    provinces, Mexican states, US counties, and Latin American departments)
  - Every row in `utah_wastewater_surveillance_by_report.csv` (Utah LHDs)
  - Every row in `demographics_and_vaccination_by_report.csv` (age & vaccination strata)

For each data point, records:
  1. VMoC archive provenance (`report_id`, `report_date`, `data_as_of`,
     `vmoc_source_platform`, `vmoc_archived_file`, `vmoc_report_url`, `source_slide`)
  2. Verbatim `SOURCE:` / `SOURCES:` / `NOTE:` citation text printed on that slide
  3. Direct clickable hyperlink embedded on that specific table row (`embedded_row_source_url`)
     and all surveillance hyperlinks embedded on that slide (`embedded_slide_source_urls`)
     from native `.pptx` and `.pdf` presentations
  4. Standardized `upstream_source_agency`, `canonical_upstream_url`, and explicit
     `url_attribution_method` (`embedded_row_hyperlink`, `embedded_slide_hyperlink`,
     `vmoc_jurisdiction_registry`, or `slide_citation_text_only`).
"""

import csv
import importlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from typing import Optional

import fitz  # PyMuPDF

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
TABLES_DIR = os.path.join(REPO_ROOT, "data", "tables")
JSON_DIR = os.path.join(REPO_ROOT, "data", "json")

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

ext_quant = importlib.import_module("02_extract_quantitative_tables")

PPTX_NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"

DATA_POINT_SOURCE_FIELDS = [
    "report_date",
    "data_as_of",
    "domain_table",
    "admin_level",
    "country",
    "iso3",
    "admin1",
    "admin2",
    "data_point_summary",
    "report_id",
    "vmoc_source_platform",
    "vmoc_archived_file",
    "vmoc_report_url",
    "source_slide",
    "upstream_source_agency",
    "slide_citation_text",
    "embedded_row_source_url",
    "embedded_slide_source_urls",
    "canonical_upstream_url",
    "url_attribution_method",
]

US_STATE_AGENCIES = {
    "Alabama": "Alabama Department of Public Health (ADPH)",
    "Alaska": "Alaska Department of Health",
    "Arizona": "Arizona Department of Health Services (AZDHS)",
    "Arkansas": "Arkansas Department of Health (ADH)",
    "California": "California Department of Public Health (CDPH)",
    "Colorado": "Colorado Department of Public Health and Environment (CDPHE)",
    "Connecticut": "Connecticut Department of Public Health (CT DPH)",
    "Delaware": "Delaware Division of Public Health",
    "District of Columbia": "DC Health (District of Columbia Department of Health)",
    "Florida": "Florida Department of Health (FLHealthCHARTS / Merlin)",
    "Georgia": "Georgia Department of Public Health (GDPH)",
    "Hawaii": "Hawaii State Department of Health",
    "Idaho": "Idaho Department of Health and Welfare",
    "Illinois": "Illinois Department of Public Health (IDPH)",
    "Indiana": "Indiana Department of Health (IDOH)",
    "Iowa": "Iowa Department of Health and Human Services (Iowa HHS)",
    "Kansas": "Kansas Department of Health and Environment (KDHE)",
    "Kentucky": "Kentucky Department for Public Health (KDPH)",
    "Louisiana": "Louisiana Department of Health (LDH)",
    "Maine": "Maine Center for Disease Control and Prevention",
    "Maryland": "Maryland Department of Health (MDH)",
    "Massachusetts": "Massachusetts Department of Public Health (MDPH)",
    "Michigan": "Michigan Department of Health and Human Services (MDHHS)",
    "Minnesota": "Minnesota Department of Health (MDH)",
    "Mississippi": "Mississippi State Department of Health (MSDH)",
    "Missouri": "Missouri Department of Health and Senior Services (DHSS)",
    "Montana": "Montana Department of Public Health and Human Services (DPHHS)",
    "Nebraska": "Nebraska Department of Health and Human Services (DHHS)",
    "Nevada": "Nevada Department of Health and Human Services",
    "New Hampshire": "New Hampshire Department of Health and Human Services",
    "New Jersey": "New Jersey Department of Health (NJDOH)",
    "New Mexico": "New Mexico Department of Health (NMDOH)",
    "New York": "New York State Department of Health (NYSDOH)",
    "New York City": "New York City Department of Health and Mental Hygiene (NYC DOHMH)",
    "North Carolina": "North Carolina Department of Health and Human Services (NCDHHS)",
    "North Dakota": "North Dakota Health and Human Services (NDHHS)",
    "Ohio": "Ohio Department of Health (ODH)",
    "Oklahoma": "Oklahoma State Department of Health (OSDH)",
    "Oregon": "Oregon Health Authority (OHA)",
    "Pennsylvania": "Pennsylvania Department of Health (PA DOH)",
    "Rhode Island": "Rhode Island Department of Health (RIDOH)",
    "South Carolina": "South Carolina Department of Public Health (SCDPH)",
    "South Dakota": "South Dakota Department of Health (SD DOH)",
    "Tennessee": "Tennessee Department of Health (TDH)",
    "Texas": "Texas Department of State Health Services (TX DSHS)",
    "Utah": "Utah Department of Health and Human Services (Utah DHHS)",
    "Vermont": "Vermont Department of Health",
    "Virginia": "Virginia Department of Health (VDH)",
    "Washington": "Washington State Department of Health (WA DOH)",
    "West Virginia": "West Virginia Department of Health",
    "Wisconsin": "Wisconsin Department of Health Services (WI DHS)",
    "Wyoming": "Wyoming Department of Health (WDH)",
}

CANADA_PROVINCE_AGENCIES = {
    "Alberta": "Alberta Health / Government of Alberta Measles Dashboard",
    "British Columbia": "BC Centre for Disease Control (BCCDC)",
    "Manitoba": "Manitoba Health, Seniors and Long-Term Care",
    "New Brunswick": "Government of New Brunswick Public Health",
    "Newfoundland and Labrador": "Newfoundland and Labrador Health and Community Services",
    "Northwest Territories": "Northwest Territories Health and Social Services",
    "Nova Scotia": "Nova Scotia Health Public Health",
    "Nunavut": "Nunavut Department of Health",
    "Ontario": "Public Health Ontario (PHO)",
    "Prince Edward Island": " Government of Prince Edward Island Health and Wellness",
    "Quebec": "Ministère de la Santé et des Services sociaux du Québec (MSSS)",
    "Saskatchewan": "Government of Saskatchewan Ministry of Health",
    "Yukon": "Government of Yukon Health and Social Services",
}

COUNTRY_AGENCIES = {
    "USA": "US Centers for Disease Control and Prevention (CDC) / State Health Departments / JHU IVAC US Measles Tracker",
    "CAN": "Public Health Agency of Canada (PHAC) — Measles and Rubella Weekly Monitoring Report",
    "MEX": "Secretaría de Salud / Dirección General de Epidemiología (SSA/DGE México — Informe Diario del Brote de Sarampión)",
    "GTM": "Ministerio de Salud Pública y Asistencia Social de Guatemala (MSPAS) / PAHO",
    "PER": "Ministerio de Salud del Perú / Centro Nacional de Epidemiología, Prevención y Control de Enfermedades (MINSA / CDC Perú)",
    "BOL": "Ministerio de Salud y Deportes de Bolivia / PAHO Measles Dashboard",
    "ARG": "Ministerio de Salud de la Nación Argentina / PAHO",
    "BRA": "Ministério da Saúde do Brasil / PAHO",
    "BLZ": "Ministry of Health and Wellness of Belize / PAHO",
    "CRI": "Ministerio de Salud de Costa Rica / PAHO",
    "SLV": "Ministerio de Salud de El Salvador / PAHO",
    "HND": "Secretaría de Salud de Honduras / PAHO",
    "NIC": "Ministerio de Salud de Nicaragua / PAHO",
    "PAN": "Ministerio de Salud de Panamá / PAHO",
    "CHL": "Ministerio de Salud de Chile (MINSAL) / PAHO",
    "COL": "Instituto Nacional de Salud de Colombia (INS) / PAHO",
    "ECU": "Ministerio de Salud Pública del Ecuador / PAHO",
    "PRY": "Ministerio de Salud Pública y Bienestar Social del Paraguay / PAHO",
    "URY": "Ministerio de Salud Pública del Uruguay / PAHO",
    "VEN": "Ministerio del Poder Popular para la Salud / PAHO",
    "BES": "RIVM / Caribbean Netherlands Public Health / PAHO",
    "CARIB": "Pan American Health Organization (PAHO) / CARPHA Measles Surveillance",
}

NEWS_AGGREGATOR_DOMAINS = (
    "msn.com", "yahoo.com", "bing.com", "nytimes.com", "usatoday.com", "cbsnews.com",
    "cnn.com", "reuters.com", "apnews.com", "axios.com", "dispatch.com", "audacy.com",
    "oregonlive.com", "facebook.com", "scientificamerican.com", "wfmj.com", "wkow.com",
    "wktv.com", "wkyt.com", "channel3000.com", "penncapital-star.com",
)


def is_official_surveillance_url(url: str) -> bool:
    ul = url.lower()
    if ul.startswith("mailto:"):
        return False
    return not any(d in ul for d in NEWS_AGGREGATOR_DOMAINS)


def clean_label_key(s: str) -> str:
    s = s.replace("\u200b", " ")
    s = re.sub(r"\([A-Za-z][^)]*\)", " ", s)
    s = re.sub(r"^[\d,.*+\s•▪\-]+|[\d,.*+\s]+$", "", s)
    return re.sub(r"\s+", " ", s).strip().upper()


def extract_slide_citation_lines(slide_text: str) -> str:
    """Extracts verbatim SOURCE / SOURCES / NOTE / DATA CURRENT citation lines from slide text."""
    if not slide_text:
        return ""
    raw_lines = [re.sub(r"\s+", " ", ln.replace("\u200b", "")).strip() for ln in slide_text.splitlines()]
    raw_lines = [ln for ln in raw_lines if ln]

    picked = []
    i = 0
    while i < len(raw_lines):
        ln = raw_lines[i]
        if re.search(
            r"^(?:\*\s*)?(?:SOURCES?\b|NOTE:|DATA CURRENT\b|Data as of\b|Information has been compiled|The\s*information on this page has been gathered)",
            ln,
            re.I,
        ):
            combined = ln
            # Join wrapped continuation lines of a NOTE / SOURCE sentence
            while (
                i + 1 < len(raw_lines)
                and len(combined) < 280
                and not combined.endswith(".")
                and not re.match(r"^[A-Z0-9\s*+\-().,]+$", raw_lines[i + 1])
                and not re.match(r"^(?:SMALL|MEDIUM|LARGE)\s+OUTBREAK", raw_lines[i + 1], re.I)
            ):
                combined += " " + raw_lines[i + 1]
                i += 1
            if combined not in picked:
                picked.append(combined)
        i += 1
    return " | ".join(picked)[:500]


def parse_deck_slide_metadata(manifest_item: dict) -> dict[int, dict]:
    """
    Returns `{slide_num: {'text': str, 'citation': str, 'row_links': dict[UPPER_LABEL, url], 'slide_urls': list[url]}}`
    for any archived report (.pptx, native .pdf, or SlideShare transcript).
    """
    fn = manifest_item["pdf_filename"]
    ext = os.path.splitext(fn)[1].lower()
    platform = manifest_item["source_platform"]
    file_p = os.path.join(RAW_DIR, fn)
    out = {}

    if ext == ".pptx" and os.path.exists(file_p):
        with zipfile.ZipFile(file_p) as z:
            sfiles = sorted(
                [n for n in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),
            )
            for idx, sf in enumerate(sfiles, 1):
                rels_p = f"ppt/slides/_rels/slide{idx}.xml.rels"
                rels = {}
                if rels_p in z.namelist():
                    rels = {
                        el.attrib["Id"]: el.attrib.get("Target", "")
                        for el in ET.fromstring(z.read(rels_p))
                        if el.attrib.get("TargetMode") == "External"
                        and not el.attrib.get("Target", "").lower().startswith("mailto:")
                    }
                root = ET.fromstring(z.read(sf))
                row_links = {}
                slide_urls = []

                for u in rels.values():
                    if u and u not in slide_urls:
                        slide_urls.append(u)

                # Table row hyperlinks (col 0 jurisdiction -> first external URL on that row)
                for tr in root.findall(".//a:tbl/a:tr", PPTX_NS):
                    tcs = tr.findall("a:tc", PPTX_NS)
                    if not tcs:
                        continue
                    c0 = clean_label_key("".join(t.text for t in tcs[0].findall(".//a:t", PPTX_NS) if t.text))
                    urls = [
                        rels[h.attrib[REL_ID]]
                        for h in tr.findall(".//a:hlinkClick", PPTX_NS)
                        if h.attrib.get(REL_ID) in rels
                    ]
                    if c0 and urls:
                        row_links[c0] = urls[0]

                # Text-run hyperlinks
                for r in root.findall(".//a:r", PPTX_NS):
                    h = r.find("a:rPr/a:hlinkClick", PPTX_NS)
                    t = r.find("a:t", PPTX_NS)
                    if h is not None and t is not None and t.text and h.attrib.get(REL_ID) in rels:
                        lbl = clean_label_key(t.text)
                        if lbl and lbl not in row_links:
                            row_links[lbl] = rels[h.attrib[REL_ID]]

                lines = [
                    "".join(t.text for t in p.findall(".//a:t", PPTX_NS) if t.text).replace("\u200b", "").strip()
                    for p in root.findall(".//a:p", PPTX_NS)
                ]
                stxt = "\n".join(x for x in lines if x)
                out[idx] = {
                    "text": stxt,
                    "citation": extract_slide_citation_lines(stxt),
                    "row_links": row_links,
                    "slide_urls": slide_urls,
                }

    elif platform in ("speakerdeck", "email") and ext == ".pdf" and os.path.exists(file_p):
        doc = fitz.open(file_p)
        for idx in range(len(doc)):
            page = doc[idx]
            stxt = page.get_text("text").replace("\u200b", "").strip()
            row_links = {}
            slide_urls = []
            for lk in page.get_links():
                u = (lk.get("uri") or "").strip()
                if not u or u.lower().startswith("mailto:"):
                    continue
                if u not in slide_urls:
                    slide_urls.append(u)
                lbl = clean_label_key(page.get_textbox(fitz.Rect(lk["from"])))
                if lbl and lbl not in row_links:
                    row_links[lbl] = u
            out[idx + 1] = {
                "text": stxt,
                "citation": extract_slide_citation_lines(stxt),
                "row_links": row_links,
                "slide_urls": slide_urls,
            }
        doc.close()

    else:
        tr_rel = manifest_item.get("transcript_filename") or ""
        tr_p = os.path.join(RAW_DIR, tr_rel) if tr_rel else ""
        if tr_p and os.path.exists(tr_p):
            with open(tr_p, encoding="utf-8") as f:
                tr_data = json.load(f)
            slides = ext_quant.split_slides(tr_data["raw_transcript"], tr_data["slide_count"])
            for idx, stxt in slides:
                urls_in_txt = re.findall(r"https?://[^\s)\]>\"']+", stxt)
                out[idx] = {
                    "text": stxt,
                    "citation": extract_slide_citation_lines(stxt),
                    "row_links": {},
                    "slide_urls": urls_in_txt,
                }

    return out


def candidate_labels_for_record(country: str, iso3: str, admin1: str, admin2: str) -> list[str]:
    """Returns candidate uppercase hyperlink labels matching a geographic record on its slide."""
    cands = []
    if admin2 and admin1 and iso3 == "USA":
        cands.extend([admin2.upper(), f"{admin2.upper()} COUNTY", admin1.upper()])
    elif admin1:
        cands.append(admin1.upper())
        if iso3 == "CAN":
            cands.extend([f"{admin1.upper()} DASHBOARD", f"PUBLIC HEALTH {admin1.upper()}", f"{admin1.upper()} HEALTH"])
            for k, (std_p, pcode) in ext_quant.CANADA_PROVINCES.items():
                if std_p == admin1:
                    cands.extend([k, pcode])
        elif iso3 == "USA":
            for k, (std_s, abbr, _) in ext_quant.US_JURISDICTIONS.items():
                if std_s == admin1:
                    cands.extend([k, abbr])
    if country:
        cands.append(country.upper())
    if iso3 == "USA":
        cands.extend(["US", "UNITED STATES", "USA", "CDC"])
    elif iso3 == "CAN":
        cands.extend(["CANADA", "CA MEASLES AND RUBELLA WEEKLY MONITORING REPORT"])
    elif iso3 == "MEX":
        cands.extend(["MEXICO", "MÉXICO"])
    elif iso3 == "PER":
        cands.extend(["PERU", "PERÚ", ": MINSA/CDC PERU"])
    elif iso3 == "GTM":
        cands.append("GUATEMALA")
    elif iso3 == "BOL":
        cands.append("BOLIVIA")
    seen = set()
    out = []
    for c in cands:
        cu = clean_label_key(c)
        if cu and cu not in seen:
            seen.add(cu)
            out.append(cu)
    return out


def resolve_agency_name(domain_table: str, country: str, iso3: str, admin1: str, admin2: str) -> str:
    if domain_table == "utah_wastewater_surveillance":
        return f"Utah Wastewater Surveillance System (UWSS / Utah DHHS) — {admin2}"
    if domain_table == "demographics_and_vaccination":
        if iso3 == "USA" and admin1 == "National":
            return "US Centers for Disease Control and Prevention (CDC) Measles Surveillance"
        if iso3 == "USA" and admin1:
            base = admin1.split("(")[0].strip()
            return US_STATE_AGENCIES.get(base, f"{admin1} State Department of Health")
        return COUNTRY_AGENCIES.get(iso3, f"{country} Ministry of Health")
    if iso3 == "USA":
        if admin1 and admin1 in US_STATE_AGENCIES:
            return US_STATE_AGENCIES[admin1]
        return COUNTRY_AGENCIES["USA"]
    if iso3 == "CAN":
        if admin1 and admin1 in CANADA_PROVINCE_AGENCIES:
            return CANADA_PROVINCE_AGENCIES[admin1].strip()
        return COUNTRY_AGENCIES["CAN"]
    if iso3 in COUNTRY_AGENCIES:
        return COUNTRY_AGENCIES[iso3]
    return f"{country or iso3} Ministry of Health / PAHO"


def build_jurisdiction_registry(manifest: list[dict], slide_meta_by_report: dict[str, dict[int, dict]]) -> dict[tuple[str, str], dict]:
    """
    Harvests canonical jurisdiction dashboard URLs (`(iso3, admin1) -> {'url': ..., 'count': ...}`)
    from embedded row/slide links across all native .pptx and .pdf VMoC reports.
    """
    url_counts = defaultdict(lambda: defaultdict(int))

    # Map known country & admin1 labels to (iso3, admin1)
    label_to_juris = {}
    for k, (std_c, iso3, _) in ext_quant.AMERICAS_COUNTRIES.items():
        label_to_juris[clean_label_key(k)] = (iso3, "")
    for k, (std_s, abbr, _) in ext_quant.US_JURISDICTIONS.items():
        label_to_juris[clean_label_key(k)] = ("USA", std_s)
    for k, (std_p, pcode) in ext_quant.CANADA_PROVINCES.items():
        label_to_juris[clean_label_key(k)] = ("CAN", std_p)
        label_to_juris[pcode] = ("CAN", std_p)
    label_to_juris["PUBLIC HEALTH ONTARIO"] = ("CAN", "Ontario")
    label_to_juris["ALBERTA DASHBOARD"] = ("CAN", "Alberta")
    label_to_juris["MANITOBA HEALTH"] = ("CAN", "Manitoba")
    label_to_juris["CA MEASLES AND RUBELLA WEEKLY MONITORING REPORT"] = ("CAN", "")
    label_to_juris["MINSA/CDC PERU"] = ("PER", "")

    for m in manifest:
        rid = m["report_id"]
        smeta = slide_meta_by_report.get(rid, {})
        for snum, info in smeta.items():
            for lbl, u in info["row_links"].items():
                if not is_official_surveillance_url(u):
                    continue
                if lbl in label_to_juris:
                    url_counts[label_to_juris[lbl]][u] += 1
            # Also check dedicated spotlight slides (e.g. Mexico, Guatemala, Peru, Bolivia, Utah WW, IN, MN)
            ut = info["text"].upper()
            official_urls = [u for u in info["slide_urls"] if is_official_surveillance_url(u)]
            if official_urls:
                if "UTAH WASTEWATER" in ut or "MEASLES DETECTION TABLE" in ut:
                    for u in official_urls:
                        if "utah.gov" in u:
                            url_counts[("USA", "Utah_Wastewater")][u] += 1
                if "MEXICO" in ut[:80] and "SARAMPION" in official_urls[0].upper().replace("-", ""):
                    url_counts[("MEX", "")][official_urls[0]] += 1
                if "PERU" in ut[:120] and any("gob.pe" in u for u in official_urls):
                    u_pe = next(u for u in official_urls if "gob.pe" in u)
                    url_counts[("PER", "")][u_pe] += 1
                if "BOLIVIA" in ut[:120] and any("powerbi.com" in u or "gob.bo" in u for u in official_urls):
                    u_bo = next(u for u in official_urls if "powerbi.com" in u or "gob.bo" in u)
                    url_counts[("BOL", "")][u_bo] += 1
                if "GUATEMALA" in ut[:120] and any("saludjuntos.gt" in u for u in official_urls):
                    u_gt = next(u for u in official_urls if "saludjuntos.gt" in u)
                    url_counts[("GTM", "")][u_gt] += 1

    registry = {}
    for jkey, udict in url_counts.items():
        # Filter out accidental neighboring-row hyperlink copy errors in source slides (e.g., ks.gov link on Louisiana)
        filtered = {
            u: c for u, c in udict.items()
            if not (jkey == ("USA", "Louisiana") and "ks.gov" in u.lower())
        }
        if not filtered:
            continue
        best_url, best_cnt = sorted(filtered.items(), key=lambda kv: (kv[1], len(kv[0])), reverse=True)[0]
        registry[jkey] = {"url": best_url, "reports_count": best_cnt}

    # Add PAHO regional dashboard fallback (embedded on Slide 1 of VMoC decks) for PAHO countries without a national link
    paho_url = "https://www.paho.org/en/topics/measles"
    for _, (_, iso3, _) in ext_quant.AMERICAS_COUNTRIES.items():
        if (iso3, "") not in registry:
            registry[(iso3, "")] = {"url": paho_url, "reports_count": 14}
    if ("USA", "Louisiana") not in registry:
        registry[("USA", "Louisiana")] = {"url": "https://ldh.la.gov/page/measles", "reports_count": 0}
    return registry


def format_kv_summary(pairs: list[tuple[str, Optional[str]]]) -> str:
    bits = [f"{k}={v}" for k, v in pairs if v not in (None, "")]
    return "; ".join(bits)


def build_source_rows_for_report(
    manifest_item: dict,
    smeta: dict[int, dict],
    registry: dict[tuple[str, str], dict],
    master_rows: list[dict],
    ww_rows: list[dict],
    demo_rows: list[dict],
) -> list[dict]:
    """Builds `data_point_sources.csv` rows for a single report across all domain tables."""
    rid = manifest_item["report_id"]
    platform = manifest_item["source_platform"]
    arch_file = f"raw/{manifest_item['pdf_filename']}"
    rep_url = manifest_item.get("source_url") or ""

    out = []

    def make_row(
        rdate: str,
        as_of: str,
        domain_table: str,
        admin_level: str,
        country: str,
        iso3: str,
        admin1: str,
        admin2: str,
        summary: str,
        slide_num: int,
    ) -> dict:
        sinfo = smeta.get(slide_num, {"citation": "", "row_links": {}, "slide_urls": []})
        row_links = sinfo["row_links"]
        slide_urls = [u for u in sinfo["slide_urls"] if is_official_surveillance_url(u)] or sinfo["slide_urls"]

        # 1. Check direct row hyperlink on this slide
        emb_row_url = ""
        for cand in candidate_labels_for_record(country, iso3, admin1, admin2):
            if cand in row_links:
                emb_row_url = row_links[cand]
                break

        # 2. Slide-level official URLs
        emb_slide_str = "; ".join(slide_urls[:5])

        # 3. Resolve canonical upstream URL + attribution method
        if emb_row_url:
            canon_url = emb_row_url
            method = "embedded_row_hyperlink"
        elif len(slide_urls) == 1 and is_official_surveillance_url(slide_urls[0]):
            canon_url = slide_urls[0]
            method = "embedded_slide_hyperlink"
        else:
            reg_entry = None
            if domain_table == "utah_wastewater_surveillance":
                reg_entry = registry.get(("USA", "Utah_Wastewater")) or registry.get(("USA", "Utah"))
            else:
                reg_entry = registry.get((iso3, admin1)) or registry.get((iso3, ""))
                if not reg_entry and iso3 == "USA" and admin1 == "New York City":
                    reg_entry = registry.get(("USA", "New York"))

            # Check if one of this slide's embedded URLs matches the jurisdiction domain
            if slide_urls and reg_entry:
                reg_host = re.sub(r"^https?://([^/]+).*$", r"\1", reg_entry["url"])
                matched_sl = next((u for u in slide_urls if reg_host in u), None)
                if matched_sl:
                    canon_url = matched_sl
                    method = "embedded_slide_hyperlink"
                else:
                    canon_url = reg_entry["url"]
                    method = "vmoc_jurisdiction_registry"
            elif reg_entry:
                canon_url = reg_entry["url"]
                method = "vmoc_jurisdiction_registry"
            elif slide_urls and is_official_surveillance_url(slide_urls[0]):
                canon_url = slide_urls[0]
                method = "embedded_slide_hyperlink"
            else:
                canon_url = ""
                method = "slide_citation_text_only"

        return {
            "report_date": rdate,
            "data_as_of": as_of,
            "domain_table": domain_table,
            "admin_level": admin_level,
            "country": country,
            "iso3": iso3,
            "admin1": admin1,
            "admin2": admin2,
            "data_point_summary": summary,
            "report_id": rid,
            "vmoc_source_platform": platform,
            "vmoc_archived_file": arch_file,
            "vmoc_report_url": rep_url,
            "source_slide": slide_num,
            "upstream_source_agency": resolve_agency_name(domain_table, country, iso3, admin1, admin2),
            "slide_citation_text": sinfo["citation"],
            "embedded_row_source_url": emb_row_url,
            "embedded_slide_source_urls": emb_slide_str,
            "canonical_upstream_url": canon_url,
            "url_attribution_method": method,
        }

    # A) All rows in master_geography_time_panel
    for r in master_rows:
        lvl = r["admin_level"]
        iso3 = r["iso3"]
        if lvl == "country":
            dtable = "americas_country_morbidity"
        elif lvl == "admin1" and iso3 == "USA":
            dtable = "us_state_cases"
        elif lvl == "admin1" and iso3 == "CAN":
            dtable = "canada_province_cases"
        elif lvl == "admin1" and iso3 == "MEX":
            dtable = "mexico_state_cases"
        else:
            dtable = "subnational_county_department_cases"

        summ = format_kv_summary([
            ("cases_cum", r.get("cases_cumulative")),
            ("cases_2026", r.get("cases_2026")),
            ("cases_2025", r.get("cases_2025")),
            ("new", r.get("new_cases")),
            ("hosp", r.get("hospitalizations")),
            ("deaths_cum", r.get("deaths_cumulative")),
            ("inc_100k", r.get("incidence_per_100k")),
            ("mmr_pct", r.get("mmr_coverage_pct")),
        ])
        out.append(make_row(
            r["report_date"],
            r.get("data_as_of") or r["report_date"],
            dtable,
            lvl,
            r["country"],
            iso3,
            r.get("admin1") or "",
            r.get("admin2") or "",
            summ,
            int(r["source_slide"]),
        ))

    # B) Utah Wastewater rows
    for r in ww_rows:
        summ = format_kv_summary([
            ("sample_date", r.get("most_recent_sample_date")),
            ("status", r.get("detection_status")),
        ])
        out.append(make_row(
            r["report_date"],
            r.get("most_recent_sample_date") or r["report_date"],
            "utah_wastewater_surveillance",
            "lhd",
            "United States",
            "USA",
            "Utah",
            r["local_health_department"],
            summ,
            int(r["source_slide"]),
        ))

    # C) Demographics & Vaccination rows
    iso_map = {"United States": "USA", "Guatemala": "GTM", "Canada": "CAN", "Mexico": "MEX", "Peru": "PER", "Bolivia": "BOL"}
    for r in demo_rows:
        cntry = r["country"]
        iso3 = iso_map.get(cntry, "")
        summ = format_kv_summary([
            ("period", r.get("reference_period")),
            ("category", r.get("metric_category")),
            ("count", r.get("count")),
            ("pct", r.get("percentage")),
        ])
        out.append(make_row(
            r["report_date"],
            r["report_date"],
            "demographics_and_vaccination",
            "demographic_stratum",
            cntry,
            iso3,
            r.get("admin1") or "",
            r["stratum"],
            summ,
            int(r["source_slide"]),
        ))

    return out


def main():
    with open(os.path.join(RAW_DIR, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)

    def load_by_rid(fn: str) -> dict[str, list[dict]]:
        by_r = defaultdict(list)
        with open(os.path.join(TABLES_DIR, fn), encoding="utf-8") as f:
            for row in csv.DictReader(f):
                by_r[row["report_id"]].append(row)
        return by_r

    master_by_r = load_by_rid("master_geography_time_panel.csv")
    ww_by_r = load_by_rid("utah_wastewater_surveillance_by_report.csv")
    demo_by_r = load_by_rid("demographics_and_vaccination_by_report.csv")

    slide_meta_by_report = {}
    for m in manifest:
        slide_meta_by_report[m["report_id"]] = parse_deck_slide_metadata(m)

    registry = build_jurisdiction_registry(manifest, slide_meta_by_report)

    # 1. Write deduplicated jurisdiction_source_registry.csv
    reg_rows = []
    iso_to_country = {v[1]: v[0] for v in ext_quant.AMERICAS_COUNTRIES.values()}
    for (iso3, admin1), info in sorted(registry.items()):
        cntry = iso_to_country.get(iso3, iso3)
        lvl = "special_surveillance" if admin1 == "Utah_Wastewater" else ("admin1" if admin1 else "country")
        disp_admin1 = "Utah (Wastewater Surveillance)" if admin1 == "Utah_Wastewater" else admin1
        dtable = "utah_wastewater_surveillance" if admin1 == "Utah_Wastewater" else "master"
        reg_rows.append({
            "iso3": iso3,
            "country": cntry,
            "admin_level": lvl,
            "admin1": disp_admin1,
            "upstream_source_agency": resolve_agency_name(dtable, cntry, iso3, "Utah" if admin1 == "Utah_Wastewater" else admin1, "All LHDs"),
            "official_dashboard_url": info["url"],
            "native_decks_with_embedded_link": info["reports_count"],
        })

    reg_path = os.path.join(TABLES_DIR, "jurisdiction_source_registry.csv")
    with open(reg_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(reg_rows[0].keys()))
        w.writeheader()
        w.writerows(reg_rows)

    # 2. Build full data_point_sources.csv across all archived reports
    all_source_rows = []
    for m in manifest:
        rid = m["report_id"]
        all_source_rows.extend(
            build_source_rows_for_report(
                m,
                slide_meta_by_report[rid],
                registry,
                master_by_r.get(rid, []),
                ww_by_r.get(rid, []),
                demo_by_r.get(rid, []),
            )
        )

    all_source_rows.sort(
        key=lambda r: (r["report_date"], r["domain_table"], r["country"], r["admin1"], r["admin2"], int(r["source_slide"]))
    )

    out_path = os.path.join(TABLES_DIR, "data_point_sources.csv")
    with open(out_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=DATA_POINT_SOURCE_FIELDS)
        w.writeheader()
        w.writerows(all_source_rows)

    by_method = defaultdict(int)
    for r in all_source_rows:
        by_method[r["url_attribution_method"]] += 1

    print(f"Wrote {len(reg_rows):,d} canonical jurisdiction sources -> data/tables/jurisdiction_source_registry.csv")
    print(f"Wrote {len(all_source_rows):,d} data-point provenance rows -> data/tables/data_point_sources.csv")
    print("URL attribution breakdown:", dict(by_method))


if __name__ == "__main__":
    main()
