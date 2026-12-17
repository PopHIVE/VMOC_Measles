"""
02_extract_quantitative_tables.py

Scrapes quantitative epidemiological data across all 77 archived Yale VMoC Measles
Special Reports (March 4, 2025 – December 6, 2026) into structured, analysis-ready
CSV tables organized by geography and time under `data/tables/`:

  1. `americas_country_morbidity_by_report.csv` (Country-level cases, hospitalizations, deaths over time)
  2. `us_state_cases_by_report.csv` (All US states + DC + NYC panel across all 77 reports)
  3. `canada_province_cases_by_report.csv` (Canadian provinces & territories over time)
  4. `mexico_state_cases_by_report.csv` (Mexican states confirmed & probable cases & deaths over time)
  5. `subnational_county_department_cases_by_report.csv` (US counties & Latin American departments over time)
  6. `utah_wastewater_surveillance_by_report.csv` (Utah LHD wastewater detections over time)
  7. `demographics_and_vaccination_by_report.csv` (Age, MMR vaccination status, and kindergarten MMR coverage)
  8. `master_geography_time_panel.csv` (Harmonized multi-level geography x time panel across region/country/admin1/admin2)
"""

import csv
import glob
import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from typing import Optional

import fitz  # PyMuPDF

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
TR_DIR = os.path.join(RAW_DIR, "slideshare_transcripts")
TABLES_DIR = os.path.join(REPO_ROOT, "data", "tables")

# Canonical US jurisdictions (50 states + DC + NYC)
US_JURISDICTIONS = {
    "ALABAMA": ("Alabama", "AL", "01"),
    "ALASKA": ("Alaska", "AK", "02"),
    "ARIZONA": ("Arizona", "AZ", "04"),
    "ARKANSAS": ("Arkansas", "AR", "05"),
    "CALIFORNIA": ("California", "CA", "06"),
    "COLORADO": ("Colorado", "CO", "08"),
    "CONNECTICUT": ("Connecticut", "CT", "09"),
    "DELAWARE": ("Delaware", "DE", "10"),
    "DISTRICT OF COLUMBIA": ("District of Columbia", "DC", "11"),
    "FLORIDA": ("Florida", "FL", "12"),
    "GEORGIA": ("Georgia", "GA", "13"),
    "HAWAII": ("Hawaii", "HI", "15"),
    "IDAHO": ("Idaho", "ID", "16"),
    "ILLINOIS": ("Illinois", "IL", "17"),
    "INDIANA": ("Indiana", "IN", "18"),
    "IOWA": ("Iowa", "IA", "19"),
    "KANSAS": ("Kansas", "KS", "20"),
    "KENTUCKY": ("Kentucky", "KY", "21"),
    "LOUISIANA": ("Louisiana", "LA", "22"),
    "MAINE": ("Maine", "ME", "23"),
    "MARYLAND": ("Maryland", "MD", "24"),
    "MASSACHUSETTS": ("Massachusetts", "MA", "25"),
    "MICHIGAN": ("Michigan", "MI", "26"),
    "MINNESOTA": ("Minnesota", "MN", "27"),
    "MISSISSIPPI": ("Mississippi", "MS", "28"),
    "MISSOURI": ("Missouri", "MO", "29"),
    "MONTANA": ("Montana", "MT", "30"),
    "NEBRASKA": ("Nebraska", "NE", "31"),
    "NEVADA": ("Nevada", "NV", "32"),
    "NEW HAMPSHIRE": ("New Hampshire", "NH", "33"),
    "NEW JERSEY": ("New Jersey", "NJ", "34"),
    "NEW MEXICO": ("New Mexico", "NM", "35"),
    "NEW YORK": ("New York", "NY", "36"),
    "NEW YORK STATE": ("New York", "NY", "36"),
    "NEW YORK CITY": ("New York City", "NYC", "3651000"),
    "NORTH CAROLINA": ("North Carolina", "NC", "37"),
    "NORTH DAKOTA": ("North Dakota", "ND", "38"),
    "OHIO": ("Ohio", "OH", "39"),
    "OKLAHOMA": ("Oklahoma", "OK", "40"),
    "OREGON": ("Oregon", "OR", "41"),
    "PENNSYLVANIA": ("Pennsylvania", "PA", "42"),
    "RHODE ISLAND": ("Rhode Island", "RI", "44"),
    "SOUTH CAROLINA": ("South Carolina", "SC", "45"),
    "SOUTH DAKOTA": ("South Dakota", "SD", "46"),
    "SOUTH SAKOTA": ("South Dakota", "SD", "46"),  # slide typo normalized
    "TENNESSEE": ("Tennessee", "TN", "47"),
    "TEXAS": ("Texas", "TX", "48"),
    "UTAH": ("Utah", "UT", "49"),
    "VERMONT": ("Vermont", "VT", "50"),
    "VIRGINIA": ("Virginia", "VA", "51"),
    "WASHINGTON": ("Washington", "WA", "53"),
    "WEST VIRGINIA": ("West Virginia", "WV", "54"),
    "WISCONSIN": ("Wisconsin", "WI", "55"),
    "WYOMING": ("Wyoming", "WY", "56"),
}

US_ABBR_MAP = {
    "TX": ("Texas", "TX", "48"),
    "NM": ("New Mexico", "NM", "35"),
    "OK": ("Oklahoma", "OK", "40"),
    "KS": ("Kansas", "KS", "20"),
}

AMERICAS_COUNTRIES = {
    "US": ("United States", "USA", "North America"),
    "UNITED STATES": ("United States", "USA", "North America"),
    "USA": ("United States", "USA", "North America"),
    "CANADA": ("Canada", "CAN", "North America"),
    "MEXICO": ("Mexico", "MEX", "North America"),
    "BELIZE": ("Belize", "BLZ", "Central America"),
    "COSTA RICA": ("Costa Rica", "CRI", "Central America"),
    "EL SALVADOR": ("El Salvador", "SLV", "Central America"),
    "GUATEMALA": ("Guatemala", "GTM", "Central America"),
    "HONDURAS": ("Honduras", "HND", "Central America"),
    "NICARAGUA": ("Nicaragua", "NIC", "Central America"),
    "PANAMA": ("Panama", "PAN", "Central America"),
    "ARGENTINA": ("Argentina", "ARG", "South America"),
    "BOLIVIA": ("Bolivia", "BOL", "South America"),
    "BRAZIL": ("Brazil", "BRA", "South America"),
    "CHILE": ("Chile", "CHL", "South America"),
    "COLOMBIA": ("Colombia", "COL", "South America"),
    "ECUADOR": ("Ecuador", "ECU", "South America"),
    "PARAGUAY": ("Paraguay", "PRY", "South America"),
    "PERU": ("Peru", "PER", "South America"),
    "URUGUAY": ("Uruguay", "URY", "South America"),
    "VENEZUELA": ("Venezuela", "VEN", "South America"),
    "BONAIRE": ("Bonaire", "BES", "Caribbean"),
    "CARIBBEAN": ("Caribbean (unspecified PAHO)", "CARIB", "Caribbean"),
    "THE CARIBBEAN": ("Caribbean (unspecified PAHO)", "CARIB", "Caribbean"),
    "THE CARRIBEAN": ("Caribbean (unspecified PAHO)", "CARIB", "Caribbean"),
    "CARRIBEAN": ("Caribbean (unspecified PAHO)", "CARIB", "Caribbean"),
}

CANADA_PROVINCES = {
    "ALBERTA": ("Alberta", "AB"),
    "BRITISH COLUMBIA": ("British Columbia", "BC"),
    "BRITISH COLOMBIA": ("British Columbia", "BC"),
    "MANITOBA": ("Manitoba", "MB"),
    "NEW BRUNSWICK": ("New Brunswick", "NB"),
    "NEWFOUNDLAND AND LABRADOR": ("Newfoundland and Labrador", "NL"),
    "NORTHWEST TERRITORIES": ("Northwest Territories", "NT"),
    "NOVA SCOTIA": ("Nova Scotia", "NS"),
    "NUNAVUT": ("Nunavut", "NU"),
    "ONTARIO": ("Ontario", "ON"),
    "PRINCE EDWARD ISLAND": ("Prince Edward Island", "PE"),
    "PRINCE EDWARDS ISLAND": ("Prince Edward Island", "PE"),
    "QUEBEC": ("Quebec", "QC"),
    "QUÉBEC": ("Quebec", "QC"),
    "SASKATCHEWAN": ("Saskatchewan", "SK"),
    "SKATCHEWAN": ("Saskatchewan", "SK"),
    "SKATCHEWANAS": ("Saskatchewan", "SK"),
    "YUKON": ("Yukon", "YT"),
}

MEXICO_STATES = {
    "AGUASCALIENTES": "Aguascalientes",
    "BAJA": "Baja California",
    "BAJA CALIFORNIA": "Baja California",
    "BAJA SUR": "Baja California Sur",
    "BAJA CALIFORNIA SUR": "Baja California Sur",
    "CAMPECHE": "Campeche",
    "CHIAPAS": "Chiapas",
    "CHIHUAHUA": "Chihuahua",
    "CIUDAD DE MEXICO": "Ciudad de México",
    "CIUDAD DE MÉXICO": "Ciudad de México",
    "MEXICO CITY": "Ciudad de México",
    "MÉXICO CITY": "Ciudad de México",
    "COAHUILA": "Coahuila",
    "COLIMA": "Colima",
    "DURANGO": "Durango",
    "GUANAJUATO": "Guanajuato",
    "GUERRERO": "Guerrero",
    "HIDALGO": "Hidalgo",
    "JALISCO": "Jalisco",
    "MEXICO": "Estado de México",
    "MÉXICO": "Estado de México",
    "MEXICO STATE": "Estado de México",
    "MÉXICO STATE": "Estado de México",
    "STATE OF MEXICO": "Estado de México",
    "STATE OF MÉXICO": "Estado de México",
    "ESTADO DE MEXICO": "Estado de México",
    "ESTADO DE MÉXICO": "Estado de México",
    "MICHOACAN": "Michoacán",
    "MICHOACÁN": "Michoacán",
    "MORELOS": "Morelos",
    "NAYARIT": "Nayarit",
    "NUEVO LEON": "Nuevo León",
    "NUEVO LEÓN": "Nuevo León",
    "OAXACA": "Oaxaca",
    "PUEBLA": "Puebla",
    "QUERETARO": "Querétaro",
    "QUERÉTARO": "Querétaro",
    "QUINTANA ROO": "Quintana Roo",
    "SAN LUIS POTOSI": "San Luis Potosí",
    "SAN LUIS POTOSÍ": "San Luis Potosí",
    "SINALOA": "Sinaloa",
    "SONORA": "Sonora",
    "TABASCO": "Tabasco",
    "TAMAULIPAS": "Tamaulipas",
    "TLAXCALA": "Tlaxcala",
    "VERACRUZ": "Veracruz",
    "YUCATAN": "Yucatán",
    "YUCATÁN": "Yucatán",
    "ZACATECAS": "Zacatecas",
}

BOLIVIA_DEPTS = {
    "SANTA CRUZ": "Santa Cruz",
    "LA PAZ": "La Paz",
    "COCHABAMBA": "Cochabamba",
    "POTOSI": "Potosí",
    "POTOSÍ": "Potosí",
    "BENI": "Beni",
    "ORURO": "Oruro",
    "CHUQUISACA": "Chuquisaca",
    "TARIJA": "Tarija",
    "PANDO": "Pando",
}

PERU_DEPTS = {
    "PUNO": "Puno",
    "AREQUIPA": "Arequipa",
    "LORETO": "Loreto",
    "MADRE DE DIOS": "Madre de Dios",
    "CUSCO": "Cusco",
    "AMAZONAS": "Amazonas",
    "CALLAO": "Callao",
    "UCAYALI": "Ucayali",
    "JUNIN": "Junín",
    "JUNÍN": "Junín",
    "LIMA": "Lima",
    "LAMBAYEQUE": "Lambayeque",
    "TACNA": "Tacna",
    "AYACUCHO": "Ayacucho",
    "AYACUCHOC": "Ayacucho",
    "HUANUCO": "Huánuco",
    "HUÁNUCO": "Huánuco",
    "CAJAMARCA": "Cajamarca",
    "MOQUEGUA": "Moquegua",
    "APURIMAC": "Apurímac",
    "APURÍMAC": "Apurímac",
    "HUANCAVELICA": "Huancavelica",
}

GUATEMALA_DEPTS = {
    "GUATEMALA": "Guatemala",
    "SOLOLA": "Sololá",
    "SOLOLÁ": "Sololá",
    "SOLOLAS": "Sololá",
    "QUICHE": "Quiché",
    "QUICHÉ": "Quiché",
    "TOTONICAPAN": "Totonicapán",
    "TOTONICAPÁN": "Totonicapán",
    "QUETZALTENANGO": "Quetzaltenango",
    "CHIMALTENANGO": "Chimaltenango",
    "HUEHUETENANGO": "Huehuetenango",
    "IZABAL": "Izabal",
    "RETALHULEU": "Retalhuleu",
    "ESCUINTLA": "Escuintla",
    "SACATEPEQUEZ": "Sacatepéquez",
    "SACATEPÉQUEZ": "Sacatepéquez",
    "ALTA VERAPAZ": "Alta Verapaz",
    "BAJA VERAPAZ": "Baja Verapaz",
    "JALAPA": "Jalapa",
    "EL PROGRESO": "El Progreso",
    "SAN MARCOS": "San Marcos",
    "SUCHITEPEQUEZ": "Suchitepéquez",
    "SUCHITEPÉQUEZ": "Suchitepéquez",
    "PETEN": "Petén",
    "PETÉN": "Petén",
    "JUTIAPA": "Jutiapa",
    "SANTA ROSA": "Santa Rosa",
    "CHIQUIMULA": "Chiquimula",
    "ZACAPA": "Zacapa",
}


def split_slides(text: str, n_slides: int) -> list[tuple[int, str]]:
    m1 = re.search(r"(?:^|\n)1\.\n", text)
    if not m1:
        return [(1, text)]
    pos1_body = m1.end()
    markers = [(1, m1.start(), pos1_body)]
    last_k = 1
    for m in re.finditer(r"\n\n(\d{1,2})\.\n", text[pos1_body:]):
        k = int(m.group(1))
        if last_k < k <= n_slides:
            markers.append((k, pos1_body + m.start(), pos1_body + m.end()))
            last_k = k
    by_k = {}
    for idx, (k, s_start, s_body) in enumerate(markers):
        next_start = markers[idx + 1][1] if idx + 1 < len(markers) else len(text)
        by_k[k] = text[s_body:next_start].strip()
    return [(k, by_k.get(k, "")) for k in range(1, n_slides + 1)]


def parse_int_token(s: str) -> Optional[int]:
    s = s.strip().replace(",", "").replace("*", "").replace("+", "")
    if s in ("-", "—", "N/A", ""):
        return None
    # Handle typos like "12.846" when 3 digits follow dot
    if re.match(r"^\d{1,3}\.\d{3}$", s):
        s = s.replace(".", "")
    if re.match(r"^\d+$", s):
        return int(s)
    return None


def extract_nums_and_deltas(rest: str) -> tuple[list[Optional[int]], list[Optional[int]]]:
    """
    Parse a sequence of numeric tokens with optional parenthesized deltas, e.g.:
      "1,933 (+48) 0 2,288 3 4221" -> nums=[1933, 0, 2288, 3, 4221], deltas=[48, None, None, None, None]
      "32, 575" -> normalize comma-space inside thousand separators first!
      "2.027" -> normalize dot thousand separator!
    """
    s = re.sub(r"(\d),\s+(\d{3}\b)", r"\1,\2", rest)
    s = re.sub(r"\b(\d{1,3})\.(\d{3})\b", r"\1,\2", s)
    # Normalize "595(+36)" -> "595 (+36)"
    s = re.sub(r"(\d)\(", r"\1 (", s)
    # Normalize padded deltas "(+206 )" / "( +5)" -> "(+206)" so they are not read as a value column
    s = re.sub(r"\(\s*([+\-]?\d[\d,]*)\s*\)", r"(\1)", s)
    # Close an unclosed delta like "677 (+3 358 1035" -> "677 (+3) 358 1035"
    s = re.sub(r"\(([+\-]\d[\d,]*)(?=\s|$)", r"(\1)", s)
    # Remove trailing asterisks/pluses attached to numbers like "5,148*+"
    s = re.sub(r"(\d)[*+]+", r"\1", s)

    tokens = re.findall(r"\([+\-]?\d[\d,]*\)|-|\b\d[\d,]*\b", s)
    nums = []
    deltas = []
    for tok in tokens:
        if tok.startswith("(") and tok.endswith(")"):
            dval = int(tok[1:-1].replace(",", "").replace("+", ""))
            if deltas:
                deltas[-1] = dval
        elif tok == "-":
            nums.append(None)
            deltas.append(None)
        else:
            nums.append(parse_int_token(tok))
            deltas.append(None)
    return nums, deltas


AS_OF_RE = re.compile(
    r"(?:AS OF|Data as of|DATA CURRENT:?|through)\s*(?:\d{3,4}\s*(?:hours|hrs\.?)\s*(?:EDT|EST)?\s*(?:on|,)?\s*)?([A-Za-z]+\s+\d{1,2},?\s+202\d|\d{1,2}\s+[A-Za-z]+\.?\s+202\d|\d{1,2}/\d{1,2}/202\d)",
    re.I,
)


def _parse_as_of(s: str):
    s = re.sub(r"\s+", " ", s.replace(",", " ").replace(".", " ")).strip()
    s = re.sub(r"\bSept\b", "Sep", s, flags=re.I)
    for fmt in ("%m/%d/%Y", "%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def extract_as_of_date(txt: str, default_date: str) -> str:
    """Pick the slide's data-currency date.

    Slides often carry several "as of" dates, e.g. the Canada outlook prints the 2025-total
    sentence ("... as of 25 April 2026") before the current one ("As of 19 July 2026").
    Take the latest date that is plausible for the report (not after it, not > 120 days
    before it), correcting a stale year typo ("As of 2/1/2025" in a 2026-02-01 deck).
    Falls back to the first match's text if no date parses, then to default_date.
    """
    matches = [m.group(1).strip() for m in AS_OF_RE.finditer(txt)]
    if not matches:
        return default_date
    try:
        rdate = datetime.strptime(default_date, "%Y-%m-%d").date()
    except ValueError:
        return matches[0]
    best = None
    for raw in matches:
        d = _parse_as_of(raw)
        if d is None:
            continue
        if (rdate - d).days > 300:
            try:
                d1 = d.replace(year=d.year + 1)
            except ValueError:
                d1 = None
            if d1 and 0 <= (rdate - d1).days <= 120:
                d, raw = d1, raw.replace(str(d.year), str(d1.year))
        if -7 <= (rdate - d).days <= 120 and (best is None or d > best[0]):
            best = (d, raw)
    if best:
        return best[1]
    return matches[0] if all(_parse_as_of(x) is None for x in matches) else default_date


# ==============================================================================
# 1. AMERICAS COUNTRY MORBIDITY & MORTALITY PARSER
# ==============================================================================
def parse_americas_morbidity_slide(report_id: str, rdate: str, slide_num: int, txt: str) -> list[dict]:
    if "MORBIDITY AND MORTALITY" not in txt.upper() or "COUNTRY" not in txt.upper():
        return []
    # Skip global epidemiology slide (Kyrgyzstan / Romania)
    if "KYRGYZSTAN" in txt.upper() and "NORTH AMERICA" not in txt.upper():
        return []

    idx = txt.upper().find("MORBIDITY AND MORTALITY")
    sub = txt[idx:]
    lines = [ln.strip() for ln in sub.splitlines() if ln.strip()]

    # Detect schema from header block (first 14 lines)
    hdr_block = " ".join(lines[:14]).upper()
    has_2026_2025 = ("2026" in hdr_block and "2025" in hdr_block)
    has_hosp = ("HOSPITALIZATION" in hdr_block)

    rows = []
    seen_countries = set()
    as_of = extract_as_of_date(txt, rdate)

    # Pre-join multiline country entries where parenthetical note wraps onto next line,
    # e.g., "BELIZE (JULY 2025- OUTBREAK\nOVER)\n34 0"
    merged_lines = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if "(" in ln and ")" not in ln and i + 1 < len(lines):
            ln = ln + " " + lines[i + 1]
            i += 1
            if not re.search(r"\d", ln.split(")")[-1]) and i + 1 < len(lines) and re.match(r"^[\d,\s(+\-)]+$", lines[i + 1]):
                ln = ln + " " + lines[i + 1]
                i += 1
        merged_lines.append(ln)
        i += 1

    for ln in merged_lines[1:]:
        uln = ln.upper()
        if uln.startswith("PORTALS, BLOGS") or uln.startswith("YALE SCHOOL") or uln.startswith("OUTLOOK:") or uln.startswith("LINKS"):
            break
        if re.match(r"^TOTALS?\s+[\d,]", uln):
            break
        if "ACTIVE OUTBREAK" in uln or uln in ("NORTH AMERICA", "CENTRAL AMERICA", "SOUTH AMERICA", "THE CARIBBEAN"):
            continue

        # Strip parenthetical text notes attached to country name like "BELIZE (NO UPDATE) 34 0"
        ln_clean = re.sub(r"\([A-Za-z][^)]*\)", " ", ln)
        # Strip footnote markers (* or + attached to letters/words, NOT inside (+123) deltas!)
        ln_clean = re.sub(r"(?<!\()\*+|\+(?!\d)", " ", ln_clean)
        ln_clean = re.sub(r"\s+", " ", ln_clean).strip()

        matched_country = None
        rest = ""
        for cname in sorted(AMERICAS_COUNTRIES.keys(), key=len, reverse=True):
            if ln_clean.upper().startswith(cname + " "):
                matched_country = AMERICAS_COUNTRIES[cname]
                rest = ln_clean[len(cname):].strip()
                break
        if not matched_country or not re.search(r"\d", rest):
            continue
        # Reject prose footnote sentences (e.g. "Canada lost its measles elimination status on 10 November 2025...")
        if re.search(r"[A-Za-z]{3,}", rest):
            continue
        if matched_country[1] in seen_countries:
            continue
        seen_countries.add(matched_country[1])

        nums, deltas = extract_nums_and_deltas(rest)
        if not nums:
            continue

        std_country, iso3, subregion = matched_country
        rec = {
            "report_date": rdate,
            "data_as_of": as_of,
            "report_id": report_id,
            "subregion": subregion,
            "country": std_country,
            "iso3": iso3,
            "cases_2025": None,
            "deaths_2025": None,
            "cases_2026": None,
            "deaths_2026": None,
            "cases_cumulative": None,
            "hospitalizations_cumulative": None,
            "deaths_cumulative": None,
            "new_cases_reported": None,
            "new_deaths_reported": None,
            "source_slide": slide_num,
        }

        if has_2026_2025 and len(nums) >= 5:
            rec["cases_2026"] = nums[0]
            rec["deaths_2026"] = nums[1]
            rec["cases_2025"] = nums[2]
            rec["deaths_2025"] = nums[3]
            rec["cases_cumulative"] = nums[4]
            if rec["deaths_2026"] is not None and rec["deaths_2025"] is not None:
                rec["deaths_cumulative"] = rec["deaths_2026"] + rec["deaths_2025"]
            rec["new_cases_reported"] = deltas[0]
            rec["new_deaths_reported"] = deltas[1]
        elif has_2026_2025 and len(nums) in (3, 4):
            # Blank cell(s) in the 2025 columns, e.g. "BOLIVIA 10 (+10) 0 597 (+2) 607" (DEATHS 2025 blank)
            # or "CHILE 1 (NEW) 0 0 1" (CASES 2025 blank) or "EL SALVADOR 1 (NEW) 0 1" (both 2025 blank).
            c26, d26, cum = nums[0], nums[1], nums[-1]
            rec["cases_2026"] = c26
            rec["deaths_2026"] = d26
            rec["cases_cumulative"] = cum
            mid = nums[2] if len(nums) == 4 else None
            if mid is not None and c26 is not None and cum is not None and c26 + mid == cum:
                rec["cases_2025"] = mid
            else:
                if mid is not None:
                    rec["deaths_2025"] = mid
                if c26 is not None and cum is not None and cum >= c26:
                    rec["cases_2025"] = cum - c26
            if rec["deaths_2026"] is not None:
                rec["deaths_cumulative"] = rec["deaths_2026"] + (rec["deaths_2025"] or 0)
            rec["new_cases_reported"] = deltas[0]
            rec["new_deaths_reported"] = deltas[1]
        elif has_hosp and len(nums) >= 3:
            rec["cases_2025"] = nums[0]
            rec["cases_cumulative"] = nums[0]
            rec["hospitalizations_cumulative"] = nums[1]
            rec["deaths_2025"] = nums[2]
            rec["deaths_cumulative"] = nums[2]
            rec["new_cases_reported"] = deltas[0]
        else:
            # COUNTRY | CONFIRMED CASES | DEATHS (2025 or early Jan 2026 cumulative)
            cval = nums[0]
            dval = nums[1] if len(nums) >= 2 else 0
            if rdate < "2026-01-01":
                rec["cases_2025"] = cval
                rec["deaths_2025"] = dval
            rec["cases_cumulative"] = cval
            rec["deaths_cumulative"] = dval
            rec["new_cases_reported"] = deltas[0]
            if len(deltas) >= 2 and deltas[1] is not None:
                rec["new_deaths_reported"] = deltas[1]

        rows.append(rec)
    return rows


# ==============================================================================
# 2. US ALL-STATE CASES & DEATHS PARSER (ALL 77 REPORTS)
# ==============================================================================
# Errata in the *published* US state tables (checked against the slide images): the printed
# 2025-2026 total disagrees with the same row's 2026 + 2025 columns and with the adjacent weeks.
US_STATE_SOURCE_ERRATA = [
    # (report_id, state_abbr, field, published, corrected)
    # UTAH 3 709 502 197: 502 + 197 = 699; series 687, 699, 703.
    ("2026-06-28_slideshare_289149992", "UT", "cases_cumulative", 709, 699),
    # OHIO 42 154 99 45: 99 + 45 = 144; 2026 went 67 -> 99 (+32); next week 107 / 152.
    ("2026-08-23_slideshare_289460530", "OH", "cases_cumulative", 154, 144),
    ("2026-08-23_slideshare_289460530", "OH", "new_cases_since_prior", 42, 32),
    # KENTUCKY 66 181 170 14: 170 + 14 = 184 = 118 + 66; next week 184 + 27 = 211.
    ("2026-10-18_email_0e3a7580328b", "KY", "cases_cumulative", 181, 184),
    # NEW YORK 24 134 126 28: 126 + 28 = 154 = 130 + 24; next week 154 + 36 = 190.
    ("2026-10-18_email_0e3a7580328b", "NY", "cases_cumulative", 134, 154),
]


def apply_us_state_source_errata(rows: list[dict]) -> None:
    for rid, abbr, fld, published, corrected in US_STATE_SOURCE_ERRATA:
        m = [r for r in rows if r["report_id"] == rid and r["state_abbr"] == abbr]
        if len(m) != 1:
            raise RuntimeError(f"US state erratum {rid} {abbr}: expected 1 row, got {len(m)}")
        if m[0][fld] != published:
            raise RuntimeError(f"US state erratum {rid} {abbr} {fld}: expected published {published}, got {m[0][fld]}")
        m[0][fld] = corrected


def assign_2026_us_state_cols(nums: list[int], has_prob_2026: bool, has_deaths_2026: bool, state_abbr: str) -> dict:
    """
    Assigns numeric columns on the 2026 US State table where blank PowerPoint cells are omitted.
    Full column order on slide:
      [NEW, CONF_25_26, CONF_2026, (PROB_2026), CONF_2025, (PROB_2025), (DEATHS_2026), (DEATHS_2025)]
    Mathematical identity: CONF_25_26 == CONF_2026 + CONF_2025 (within +-1 slide typo).
    """
    out = {
        "new_cases": None,
        "cases_2025_2026_confirmed": None,
        "cases_2026_confirmed": None,
        "cases_2026_probable": None,
        "cases_2025_confirmed": None,
        "cases_2025_probable": None,
        "deaths_2026": None,
        "deaths_2025": None,
    }
    if len(nums) == 2:
        # e.g. 2026-01-11 where NEW=0 and CONF_2026=0 were blank: "TEXAS 803 803"
        out["new_cases"] = 0
        out["cases_2025_2026_confirmed"] = nums[0]
        out["cases_2026_confirmed"] = 0
        out["cases_2025_confirmed"] = nums[1]
        return out
    if len(nums) == 3:
        # [CONF_25_26, CONF_2025, PROB_2025] with NEW and CONF_2026 blank,
        # e.g. 2026-01-11 "COLORADO 35 35 1" / "OKLAHOMA 17 17 3"
        if nums[0] == nums[1] and 0 < nums[2] < nums[1]:
            out["new_cases"] = 0
            out["cases_2025_2026_confirmed"] = nums[0]
            out["cases_2026_confirmed"] = 0
            out["cases_2025_confirmed"] = nums[1]
            out["cases_2025_probable"] = nums[2]
            return out
        # Either [NEW, CONF_25_26, CONF_2026] or [CONF_25_26, CONF_2026, CONF_2025]
        if abs(nums[1] + nums[2] - nums[0]) <= 1:
            out["new_cases"] = 0
            out["cases_2025_2026_confirmed"] = nums[0]
            out["cases_2026_confirmed"] = nums[1]
            out["cases_2025_confirmed"] = nums[2]
        else:
            out["new_cases"] = nums[0]
            out["cases_2025_2026_confirmed"] = nums[1]
            out["cases_2025_confirmed"] = nums[2]
            out["cases_2026_confirmed"] = max(0, nums[1] - nums[2])
        return out

    # Check if NEW column was left blank (e.g. "COLORADO 35 0 35 1" or "NEW MEXICO 100 0 100 1")
    if (
        len(nums) >= 4
        and nums[0] > 0
        and nums[0] == nums[1] + nums[2]
        and abs(nums[2] + nums[3] - nums[1]) > 1
        and (len(nums) < 5 or abs(nums[2] + nums[4] - nums[1]) > 1)
    ):
        nums = [0] + nums

    # Standard >= 4 numbers: nums[0]=NEW, nums[1]=CONF_25_26, nums[2]=CONF_2026
    out["new_cases"] = nums[0]
    c_tot = nums[1]
    c_26 = nums[2]
    out["cases_2025_2026_confirmed"] = c_tot
    out["cases_2026_confirmed"] = c_26

    rem = nums[3:]
    # Identify CONF_2025 in rem: either rem[0] (if PROB_2026 is blank) or rem[1] (if PROB_2026 is present)
    if len(rem) >= 2 and abs(c_26 + rem[1] - c_tot) <= 1 and abs(c_26 + rem[0] - c_tot) > 1:
        out["cases_2026_probable"] = rem[0]
        out["cases_2025_confirmed"] = rem[1]
        tail = rem[2:]
    else:
        out["cases_2025_confirmed"] = rem[0]
        tail = rem[1:]

    # Remaining tail values (at most 1-3 items) belong to [PROB_2025, DEATHS_2026, DEATHS_2025]
    # Known 2025 US deaths: TX=2, NM=1 (only 3 deaths in US in 2025 across entire series).
    # Known 2025 US probable cases: OK=3, KY=1 or CO=1 (total 4).
    if tail:
        if len(tail) == 1:
            v = tail[0]
            if state_abbr in ("TX", "NM") and ((state_abbr == "TX" and v == 2) or (state_abbr == "NM" and v == 1)):
                out["deaths_2025"] = v
            elif state_abbr in ("OK", "CO") or (not has_deaths_2026):
                out["cases_2025_probable"] = v
            else:
                # Late 2026 states with 2026 deaths (PA=9, WI=4, NY=2, IN=1, KY=1, VA=1)
                if state_abbr in ("PA", "WI", "NY", "IN", "VA") or (state_abbr == "KY" and has_deaths_2026):
                    out["deaths_2026"] = v
                else:
                    out["cases_2025_probable"] = v
        elif len(tail) == 2:
            if state_abbr in ("TX", "NM") and tail[1] in (1, 2):
                if has_deaths_2026:
                    out["deaths_2026"] = tail[0]
                else:
                    out["cases_2025_probable"] = tail[0]
                out["deaths_2025"] = tail[1]
            else:
                out["cases_2025_probable"] = tail[0]
                out["deaths_2026"] = tail[1]
        elif len(tail) >= 3:
            out["cases_2025_probable"] = tail[0]
            out["deaths_2026"] = tail[1]
            out["deaths_2025"] = tail[2]

    return out


def parse_us_states_from_report(report_id: str, rdate: str, slides: list[tuple[int, str]]) -> list[dict]:
    # Also check if Southwest US summary table (TX, NM, OK, KS cases, hospitalizations, deaths) is on Slide 1 or 6
    sw_hosp_deaths = {}
    mmr_cov = {}

    for k, txt in slides:
        if not txt:
            continue
        ut = txt.upper()
        # Extract Kindergarten MMR coverage table if present on any slide
        if "KINDERGARTEN" in ut and "ALABAMA" in ut and "%" in txt:
            for ln in txt.splitlines():
                m = re.match(r"^\s*([A-Za-z][A-Za-z .]+?)\s+(\d{2,3}(?:\.\d+)?)\s*%\s*$", ln.strip())
                if m:
                    ku = m.group(1).strip().upper()
                    if ku in US_JURISDICTIONS:
                        mmr_cov[US_JURISDICTIONS[ku][1]] = float(m.group(2))

        # Extract Southwest US state hospitalizations & deaths summary (TX, NM, OK, KS)
        # Guard against vaccination-status tables (e.g., 1-dose / 2-dose / unvaccinated / total)
        # where len(nums) >= 4 or nums are not monotonically non-increasing (cases >= hosp >= deaths).
        if "HOSPITALIZATIONS" in ut and "DEATHS" in ut:
            for ln in txt.splitlines():
                m = re.match(r"^\s*(TX|NM|OK|KS)\s+(.+)$", ln.strip())
                if m:
                    abbr = m.group(1)
                    nums, _ = extract_nums_and_deltas(m.group(2))
                    nums_c = [n for n in nums if n is not None]
                    if len(nums_c) == 3 and nums_c[0] >= nums_c[1] >= nums_c[2] and nums_c[2] <= 10:
                        sw_hosp_deaths[abbr] = (nums_c[0], nums_c[1], nums_c[2])

    # Find the main US All-State table slide
    best_slide = None
    best_matches = []
    for k, txt in slides:
        if not txt:
            continue
        if "%" in txt and "KINDERGARTEN" in txt.upper():
            continue
        matched_lines = []
        for ln in txt.splitlines():
            ln_s = ln.strip()
            if not ln_s:
                continue
            # Match state prefix (keep (+N) intact while stripping footnote * or trailing + on state names)
            ln_norm = re.sub(r"(?<!\()\*+|\+(?!\d)", " ", ln_s)
            ln_norm = re.sub(r"\s+", " ", ln_norm).strip()
            for sname in sorted(US_JURISDICTIONS.keys(), key=len, reverse=True):
                if ln_norm.upper().startswith(sname + " "):
                    rest = ln_norm[len(sname):].strip()
                    if re.match(r"^[\d,(\s+\-*)]+$", rest) and re.search(r"\d", rest):
                        matched_lines.append((US_JURISDICTIONS[sname], rest, ln_s))
                    break
        if len(matched_lines) >= 8 and (best_slide is None or len(matched_lines) > len(best_matches)):
            best_slide = (k, txt)
            best_matches = matched_lines

    if not best_slide:
        return []

    slide_num, txt = best_slide
    ut = txt.upper()
    as_of = extract_as_of_date(txt, rdate)

    # Also check Texas outbreak vs non-outbreak split if noted on slide
    tx_outbreak = None
    tx_non_outbreak = None
    m_ob = re.search(r"TEXAS CASES ASSOCIATED WITH THE OUTBREAK:\s*([\d,]+)", txt, re.I)
    if m_ob:
        tx_outbreak = int(m_ob.group(1).replace(",", ""))
    m_nob = re.search(r"TEXAS CASES NOT ASSOCIATED WITH OUTBREAK:\s*([\d,]+)", txt, re.I)
    if m_nob:
        tx_non_outbreak = int(m_nob.group(1).replace(",", ""))

    has_2026_multi = (rdate >= "2026-01-11")
    has_prob_2026 = ("PROBABLE" in ut and "2026" in ut and rdate >= "2026-02-01")
    has_deaths_2026 = (rdate >= "2026-09-01")  # SpeakerDeck Dec 2026 has 2026 state deaths column

    # Special check for 2026-01-04: PROBABLE CASES (sum=4: CO=1, OK=3) vs NEW CASES (sum=57)
    rows = []
    seen_juris = set()
    for (std_name, abbr, fips), rest, raw_ln in best_matches:
        if abbr in seen_juris:
            continue
        seen_juris.add(abbr)
        nums, deltas = extract_nums_and_deltas(rest)
        nums_clean = [n for n in nums if n is not None]
        if not nums_clean:
            continue

        rec = {
            "report_date": rdate,
            "data_as_of": as_of,
            "report_id": report_id,
            "state": std_name,
            "state_abbr": abbr,
            "fips": fips,
            "cases_2025_confirmed": None,
            "cases_2025_probable": None,
            "deaths_2025": None,
            "cases_2026_confirmed": None,
            "cases_2026_probable": None,
            "deaths_2026": None,
            "cases_cumulative": None,
            "hospitalizations": None,
            "deaths_cumulative": None,
            "new_cases_since_prior": None,
            "outbreak_associated_cases": tx_outbreak if abbr == "TX" else None,
            "non_outbreak_cases": tx_non_outbreak if abbr == "TX" else None,
            "mmr_kindergarten_coverage_pct": mmr_cov.get(abbr),
            "source_slide": slide_num,
        }

        if rdate <= "2025-12-21":
            # Single cases column (+ optional inline delta like "223 +4" or "155 (+3)")
            rec["cases_2025_confirmed"] = nums_clean[0]
            rec["cases_cumulative"] = nums_clean[0]
            if deltas[0] is not None:
                rec["new_cases_since_prior"] = deltas[0]
            elif len(nums_clean) >= 2 and "+" in raw_ln:
                rec["new_cases_since_prior"] = nums_clean[1]
        elif rdate == "2025-12-28":
            # STATE | CASES | NEW CASES
            rec["cases_2025_confirmed"] = nums_clean[0]
            rec["cases_cumulative"] = nums_clean[0]
            rec["new_cases_since_prior"] = nums_clean[1] if len(nums_clean) >= 2 else 0
        elif rdate == "2026-01-04":
            # STATE | CONFIRMED CASES | PROBABLE CASES | NEW CASES (CO=1, OK=3 are probable; others are new)
            rec["cases_2025_confirmed"] = nums_clean[0]
            rec["cases_cumulative"] = nums_clean[0]
            if len(nums_clean) == 2:
                if abbr in ("CO", "OK"):
                    rec["cases_2025_probable"] = nums_clean[1]
                    rec["new_cases_since_prior"] = 0
                else:
                    rec["new_cases_since_prior"] = nums_clean[1]
            elif len(nums_clean) >= 3:
                rec["cases_2025_probable"] = nums_clean[1]
                rec["new_cases_since_prior"] = nums_clean[2]
            else:
                rec["new_cases_since_prior"] = 0
        elif has_2026_multi:
            assigned = assign_2026_us_state_cols(nums_clean, has_prob_2026, has_deaths_2026, abbr)
            rec["new_cases_since_prior"] = assigned["new_cases"]
            rec["cases_cumulative"] = assigned["cases_2025_2026_confirmed"]
            rec["cases_2026_confirmed"] = assigned["cases_2026_confirmed"]
            rec["cases_2026_probable"] = assigned["cases_2026_probable"]
            rec["cases_2025_confirmed"] = assigned["cases_2025_confirmed"]
            rec["cases_2025_probable"] = assigned["cases_2025_probable"]
            rec["deaths_2026"] = assigned["deaths_2026"]
            rec["deaths_2025"] = assigned["deaths_2025"]
            if rec["deaths_2026"] is not None or rec["deaths_2025"] is not None:
                rec["deaths_cumulative"] = (rec["deaths_2026"] or 0) + (rec["deaths_2025"] or 0)

        if abbr in sw_hosp_deaths:
            _, h_val, d_val = sw_hosp_deaths[abbr]
            rec["hospitalizations"] = h_val
            if rec["deaths_cumulative"] is None:
                rec["deaths_cumulative"] = d_val
                if rdate < "2026-01-01":
                    rec["deaths_2025"] = d_val

        rows.append(rec)

    return rows


# ==============================================================================
# 3. CANADA PROVINCES & TERRITORIES PARSER
# ==============================================================================
def parse_canada_provinces_from_report(report_id: str, rdate: str, slides: list[tuple[int, str]]) -> list[dict]:
    best_rows = []
    for k, txt in slides:
        if not txt:
            continue
        ut = txt.upper()
        if "ONTARIO" not in ut or "ALBERTA" not in ut:
            continue
        if "MORBIDITY AND MORTALITY" in ut and "COUNTRY" in ut and "NORTH AMERICA" in ut:
            continue  # Slide 1 links list

        as_of = extract_as_of_date(txt, rdate)
        has_2026_2025 = ("2026" in ut and "2025" in ut and "PROVINCE" in ut and ("2026 +2025" in ut or "2026 + 2025" in ut or "2025-2026" in ut or rdate >= "2026-02-01"))
        has_conf_prob = ("CONFIRMED" in ut and "PROBABLE" in ut and "PROVINCE" in ut and not has_2026_2025)
        # Jan 2026 decks: one "MEASLES 2025-2026" CONFIRMED | PROBABLE | TOTALS table (years combined)
        combined_2025_2026 = rdate >= "2026-01-15" and bool(re.search(r"MEASLES\s+2025\s*-\s*2026", ut)) and "CONFIRMED" in ut and "PROBABLE" in ut \
            and "2026 +2025" not in ut and "2026 + 2025" not in ut

        cand = []
        seen_p = set()
        for ln in txt.splitlines():
            ln_clean = re.sub(r"(?<!\()\*+|\+(?!\d)", " ", ln.strip())
            ln_clean = re.sub(r"\s+", " ", ln_clean).strip()
            for pname in sorted(CANADA_PROVINCES.keys(), key=len, reverse=True):
                if ln_clean.upper().startswith(pname + " "):
                    rest = ln_clean[len(pname):].strip()
                    if not re.match(r"^[\d,(\s+\-)]+$", rest) or not re.search(r"\d", rest):
                        break
                    nums, deltas = extract_nums_and_deltas(rest)
                    nums_c = [n for n in nums if n is not None]
                    if not nums_c:
                        break
                    std_p, pcode = CANADA_PROVINCES[pname]
                    if pcode in seen_p:
                        break
                    seen_p.add(pcode)

                    rec = {
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "province": std_p,
                        "province_code": pcode,
                        "cases_2025_confirmed": None,
                        "cases_2025_probable": None,
                        "cases_2025_total": None,
                        "cases_2026_total": None,
                        "cases_cumulative": None,
                        "new_cases_reported": deltas[0],
                        "source_slide": k,
                    }
                    if len(nums_c) == 7:
                        # Feb 2026 decks: two CONFIRMED|PROBABLE|TOTAL year blocks + grand total.
                        # Block order varies by deck; resolved after all rows are read.
                        rec["_blocks"] = (nums_c[0:3], nums_c[3:6])
                        rec["cases_cumulative"] = nums_c[6]
                    elif combined_2025_2026 and len(nums_c) == 3:
                        rec["cases_cumulative"] = nums_c[2]
                    elif has_2026_2025 and len(nums_c) >= 3:
                        rec["cases_2026_total"] = nums_c[0]
                        rec["cases_2025_total"] = nums_c[1]
                        rec["cases_cumulative"] = nums_c[2]
                    elif has_conf_prob and len(nums_c) >= 3:
                        rec["cases_2025_confirmed"] = nums_c[0]
                        rec["cases_2025_probable"] = nums_c[1]
                        rec["cases_2025_total"] = nums_c[2]
                        rec["cases_cumulative"] = nums_c[2]
                    else:
                        rec["cases_2025_total"] = nums_c[0] if rdate < "2026-01-15" else None
                        # Single CASES column in 2025 decks: a stray second number is a slide typo (e.g. "QUEBEC 40 3203")
                        rec["cases_cumulative"] = nums_c[0] if rdate < "2026-01-15" else nums_c[-1]
                    cand.append(rec)
                    break

        blocked = [r for r in cand if "_blocks" in r]
        if blocked:
            # The 2025 block is the one with the larger column sum (2025 had ~5,450 cases; 2026 far fewer).
            sum_a = sum(r["_blocks"][0][2] for r in blocked)
            sum_b = sum(r["_blocks"][1][2] for r in blocked)
            for r in blocked:
                b25, b26 = r.pop("_blocks") if sum_a >= sum_b else tuple(reversed(r.pop("_blocks")))
                r["cases_2025_confirmed"], r["cases_2025_probable"], r["cases_2025_total"] = b25
                r["cases_2026_total"] = b26[2]

        if len(cand) >= 4 and len(cand) > len(best_rows):
            best_rows = cand
    return best_rows


# ==============================================================================
# 4. MEXICO STATES PARSER
# ==============================================================================
def parse_mexico_states_from_report(report_id: str, rdate: str, slides: list[tuple[int, str]]) -> list[dict]:
    best_rows = []
    for k, txt in slides:
        if not txt:
            continue
        ut = txt.upper()
        if "CHIHUAHUA" not in ut or "SONORA" not in ut:
            continue

        as_of = extract_as_of_date(txt, rdate)
        cand = []
        seen_st = set()
        for ln in txt.splitlines():
            ln_clean = re.sub(r"(?<!\()\*+|\+(?!\d)", " ", ln.strip())
            ln_clean = re.sub(r"\s+", " ", ln_clean).strip()
            for mname in sorted(MEXICO_STATES.keys(), key=len, reverse=True):
                if ln_clean.upper().startswith(mname + " "):
                    rest = ln_clean[len(mname):].strip()
                    if not re.match(r"^[\d,(\s+\-)]+$", rest) or not re.search(r"\d", rest):
                        break
                    nums, deltas = extract_nums_and_deltas(rest)
                    nums_c = [n for n in nums if n is not None]
                    if not nums_c:
                        break
                    std_m = MEXICO_STATES[mname]
                    if std_m in seen_st:
                        break
                    seen_st.add(std_m)

                    rec = {
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "state": std_m,
                        "cases_2025_confirmed": None,
                        "cases_2025_probable": None,
                        "cases_2026_confirmed": None,
                        "cases_2026_probable": None,
                        "cases_cumulative_confirmed": None,
                        "new_cases_reported": deltas[0],
                        "deaths_cumulative": None,
                        "source_slide": k,
                    }
                    if len(nums_c) >= 5:
                        # 2026 CONF | 2026 PROB | 2025 CONF | 2025 PROB | TOTAL CONF 2025-2026
                        rec["cases_2026_confirmed"] = nums_c[0]
                        rec["cases_2026_probable"] = nums_c[1]
                        rec["cases_2025_confirmed"] = nums_c[2]
                        rec["cases_2025_probable"] = nums_c[3]
                        rec["cases_cumulative_confirmed"] = nums_c[4]
                    elif len(nums_c) == 3 and "DEATH" in ut:
                        # CONFIRMED | PROBABLE | DEATHS
                        if rdate < "2026-01-15":
                            rec["cases_2025_confirmed"] = nums_c[0]
                            rec["cases_2025_probable"] = nums_c[1]
                        rec["cases_cumulative_confirmed"] = nums_c[0]
                        rec["deaths_cumulative"] = nums_c[2]
                    elif len(nums_c) == 2:
                        # CONFIRMED | PROBABLE
                        if rdate < "2026-01-15":
                            rec["cases_2025_confirmed"] = nums_c[0]
                            rec["cases_2025_probable"] = nums_c[1]
                        else:
                            rec["cases_2026_confirmed"] = nums_c[0]
                            rec["cases_2026_probable"] = nums_c[1]
                        rec["cases_cumulative_confirmed"] = nums_c[0]
                    elif len(nums_c) == 1:
                        rec["cases_cumulative_confirmed"] = nums_c[0]
                    cand.append(rec)
                    break
        if len(cand) >= 8 and len(cand) > len(best_rows):
            best_rows = cand
    return best_rows


# Errata in the *published* Mexico state tables (checked against the slide images).
# 2026-05-24: Quintana Roo 2026 confirmed printed 286; its own TOTAL cell is 227 (= 225 + 2
#   from 2025) and the 2026 column sums to 61 more than the slide's TOTAL row (11,033).
MEXICO_SOURCE_ERRATA = [
    # (report_id, state, field, published, corrected)
    ("2026-05-24_slideshare_287855404", "Quintana Roo", "cases_2026_confirmed", 286, 225),
    # Campeche 2026 probable printed 701 and 711 (typed values, not footnotes) between 70 (09-13)
    # and 73 (10-11): a stray trailing "1". On 09-20, 71 makes the probable column sum equal the
    # slide's TOTAL row (30,415 - 630 = 29,785). On 09-27 the TOTAL row is itself inconsistent
    # (confirmed off by 2), so 71 follows the same typo pattern rather than an exact reconciliation.
    ("2026-09-20_email_596ebbde0b54", "Campeche", "cases_2026_probable", 701, 71),
    ("2026-09-27_email_efb420d19e5f", "Campeche", "cases_2026_probable", 711, 71),
]
# 2026-11-01: the Morelos and Oaxaca rows carry each other's values (2025 counts are frozen
#   at Morelos 26 / Oaxaca 6 in every 2026 deck; this deck prints Morelos 6 / Oaxaca 26).
MEXICO_ROW_SWAPS = [
    ("2026-11-01_email_6f54408635df", "Morelos", "Oaxaca"),
]
MEXICO_SWAP_FIELDS = (
    "cases_2025_confirmed", "cases_2025_probable", "cases_2026_confirmed", "cases_2026_probable",
    "cases_cumulative_confirmed", "new_cases_reported", "deaths_cumulative",
)


def fix_mexico_state_rows(rows: list[dict]) -> None:
    def one(rid, st):
        m = [r for r in rows if r["report_id"] == rid and r["state"] == st]
        if len(m) != 1:
            raise RuntimeError(f"Mexico erratum {rid} {st}: expected 1 row, got {len(m)}")
        return m[0]

    for rid, st, fld, published, corrected in MEXICO_SOURCE_ERRATA:
        r = one(rid, st)
        if r[fld] != published:
            raise RuntimeError(f"Mexico erratum {rid} {st} {fld}: expected published {published}, got {r[fld]}")
        r[fld] = corrected
    for rid, a, b in MEXICO_ROW_SWAPS:
        ra, rb = one(rid, a), one(rid, b)
        for fld in MEXICO_SWAP_FIELDS:
            ra[fld], rb[fld] = rb[fld], ra[fld]
    derive_mexico_cumulative(rows)


def derive_mexico_cumulative(rows: list[dict]) -> None:
    """Also called by 06_sync_speakerdeck_weekly.py for newly ingested reports."""
    # The per-state "TOTAL CONFIRMED 2025-2026" column on the published slides is unreliable:
    # some weeks it is stale (equal to the prior week's value) or attached to the wrong row
    # (e.g. 2026-02-22, 2026-07-05), while the 2026 and 2025 confirmed columns reconcile with
    # the slide's TOTAL row. Derive the cumulative from those two columns whenever both exist.
    for r in rows:
        c25, c26 = r["cases_2025_confirmed"], r["cases_2026_confirmed"]
        if c25 is not None and c26 is not None:
            r["cases_cumulative_confirmed"] = c25 + c26


# ==============================================================================
# 5. SUBNATIONAL COUNTY & DEPARTMENT + UTAH WASTEWATER PARSER
# ==============================================================================
COUNTY_NAME_FIXES = {
    "HARDERMAN": "Hardeman",
    "ROCKWELL": "Rockwall",
    "COLLINS": "Collin",
    "HASKEL": "Haskell",
    "OTAWA": "Ottawa",
    "MEIGIS": "Meigs",
    "HUNTINGTO": "Huntingdon",
    "TOOLE COUNTY": "Tooele County",
}


# Errata in the *published* VMoC slides (the scraper reads them faithfully).
# Each entry swaps the case-count fields between two admin2 rows of one report.
# Kindergarten MMR % is NOT swapped: it stays attached to the correct county name.
#
# NM slide 9 of the 2025-03-30 and 2025-04-06 Southwest US briefs prints
# "Eddy 42 (+1) / Lea 2" and "Eddy 52 (+6) 96% / Lea 2 4%". Lea was the outbreak
# county (40 on 03-22, 41 on 03-26, 53 (+1) on 04-08) and Eddy had 2 thereafter,
# so the case cells were transposed between the two rows in those two decks.
SUBNATIONAL_CASE_SWAP_FIELDS = ("cases_2025", "cases_cumulative", "new_cases_reported", "pct_of_admin1_cases")
SUBNATIONAL_SOURCE_ERRATA = [
    # (report_id, admin1, admin2_a, admin2_b)
    ("2025-03-30_slideshare_277365991", "New Mexico", "Eddy", "Lea"),
    ("2025-04-06_slideshare_277624117", "New Mexico", "Eddy", "Lea"),
]


# Arithmetic / typo errors on the published Americas "MORBIDITY AND MORTALITY" table.
# (report_id, country, field, published_value, corrected_value) -- the published value is asserted.
AMERICAS_SOURCE_ERRATA = [
    # "PERU 126 (+71) 0 5 0 69": total should be 126 + 5 (04-26 total 60, 05-10 total 204)
    ("2026-05-03_slideshare_287336251", "Peru", "cases_cumulative", 69, 131),
    # "HONDURAS 5 (+4) 0 0 0 1": total should be 5 (06-21 slide repeats the row with total 5)
    ("2026-06-14_slideshare_289149928", "Honduras", "cases_cumulative", 1, 5),
    # "BRAZIL 15 0 38 0 44": total not updated from the prior week (6 + 38); 08-16 shows 15 + 38 = 53
    ("2026-08-09_slideshare_289197295", "Brazil", "cases_cumulative", 44, 53),
    # "BRAZIL 52 0 38 0 87": total not updated from the prior week (49 + 38); 52 + 38 = 90
    ("2026-10-25_email_e43b44304fdb", "Brazil", "cases_cumulative", 87, 90),
    # "GUATEMALA 43,906 53 9 0 34,915": digit transposition of 34,906 (34,906 + 9 = 34,915; 11-15 34,860, 11-29 34,949)
    ("2026-11-22_email_353f545772de", "Guatemala", "cases_2026", 43906, 34906),
]


def apply_americas_source_errata(rows: list[dict]) -> None:
    for report_id, country, fld, published, corrected in AMERICAS_SOURCE_ERRATA:
        hit = [r for r in rows if r["report_id"] == report_id and r["country"] == country]
        if len(hit) != 1 or hit[0][fld] != published:
            raise RuntimeError(f"Americas erratum {report_id} {country} {fld}: expected 1 row with {published}, got {[r[fld] for r in hit]}")
        hit[0][fld] = corrected


def apply_subnational_source_errata(rows: list[dict]) -> None:
    for report_id, admin1, a, b in SUBNATIONAL_SOURCE_ERRATA:
        ra = [r for r in rows if r["report_id"] == report_id and r["admin1"] == admin1 and r["admin2"] == a]
        rb = [r for r in rows if r["report_id"] == report_id and r["admin1"] == admin1 and r["admin2"] == b]
        if len(ra) != 1 or len(rb) != 1:
            raise RuntimeError(f"Source erratum {report_id} {admin1} {a}/{b}: expected 1 row each, got {len(ra)}/{len(rb)}")
        for fld in SUBNATIONAL_CASE_SWAP_FIELDS:
            ra[0][fld], rb[0][fld] = rb[0][fld], ra[0][fld]


def is_header_label(name: str) -> bool:
    """Slide titles / totals that look like 'Name <number>' rows, e.g. 'TEXAS - 2026',
    'UNITED STATES -FLORIDA 2026', 'MEASLES OUTBREAK - SOUTHWEST U.S. - 2025', 'TOTAL CASES 402'."""
    u = name.strip().upper()
    return u.endswith("-") or u.startswith("TOTAL") or "UNITED STATES" in u or "OUTBREAK" in u


def clean_county_name(raw_name: str) -> str:
    n = re.sub(r"\s+County$", "", raw_name.strip(), flags=re.I)
    n = re.sub(r"[*+]+$", "", n).strip()
    if n.upper() in COUNTY_NAME_FIXES:
        return COUNTY_NAME_FIXES[n.upper()]
    return n


def parse_subnational_and_wastewater(report_id: str, rdate: str, slides: list[tuple[int, str]]) -> tuple[list[dict], list[dict]]:
    sub_rows = []
    ww_rows = []

    for k, txt in slides:
        if not txt:
            continue
        ut = txt.upper()
        as_of = extract_as_of_date(txt, rdate)

        # A) Utah Wastewater Surveillance Table
        if "UTAH WASTEWATER SURVEILLANCE" in ut or "MEASLES DETECTION TABLE" in ut:
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            # Join wrapped LHD / detection lines
            buf = []
            for ln in lines:
                if any(h in ln.upper() for h in ["UNITED STATES", "MEASLES DETECTION TABLE", "SOURCE:", "LOCAL HEALTH DEPARTMENT", "MOST RECENT", "SAMPLE DATE"]):
                    continue
                if ln.lower() == "x":
                    continue
                if re.search(r"Health|Dept\.", ln, re.I) and not ln.lower().startswith("recent"):
                    buf.append(ln)
                elif buf:
                    buf[-1] = buf[-1] + " " + ln
            for entry in buf:
                m = re.match(r"^(.+?(?:Dept\.?|Department))\s+(No sampling sites in this LHD|(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+202[56])\s+.+)$", entry, re.I)
                if m:
                    lhd = m.group(1).strip()
                    tail = m.group(2).strip()
                    if tail.lower().startswith("no sampling"):
                        sdate = ""
                        status = tail
                    else:
                        md = re.match(r"^(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]+\s+202[56])\s+(.+)$", tail)
                        sdate = md.group(1) if md else ""
                        status = md.group(2) if md else tail
                    ww_rows.append({
                        "report_date": rdate,
                        "report_id": report_id,
                        "local_health_department": lhd,
                        "most_recent_sample_date": sdate,
                        "detection_status": status,
                        "source_slide": k,
                    })
            continue

        # B) Texas 2025 EPI SUMMARY table (County | Cases (+new) | % total | % kindergarteners | # districts <95%)
        if ("EPI SUMMARY" in ut or "BY THE NUMBERS" in ut) and "GAINES" in ut and ("KINDERGARTEN" in ut or "TERRY" in ut):
            seen_c = set()
            for ln in txt.splitlines():
                m = re.match(
                    r"^([A-Za-z][A-Za-z .'\-]+?)\*?\s+(\d[\d,]*)\*?(?:\s*\(([+\-]?\d+|NEW)\))?\s+(\d+(?:\.\d+)?)%\s+(\d+(?:\.\d+)?)(%?)(?:\s+(\d+))?\s*$",
                    ln.strip(),
                    re.I,
                )
                if m:
                    cname = clean_county_name(m.group(1))
                    if cname.upper() in seen_c or cname.upper() in ("TOTAL", "STATE"):
                        continue
                    seen_c.add(cname.upper())
                    cval = int(m.group(2).replace(",", ""))
                    delta_raw = m.group(3)
                    new_c = cval if (delta_raw and delta_raw.upper() == "NEW") else (int(delta_raw.replace("+", "")) if delta_raw else None)
                    pct_total = float(m.group(4))
                    pct_mmr = float(m.group(5))
                    districts = int(m.group(7)) if m.group(7) else None
                    if not m.group(6) and m.group(7) is None:
                        # Early decks (2025-03-04 .. 2025-03-30) have no "% of total" column:
                        # County | Cases | % kindergarteners vaccinated | # districts <95%,
                        # e.g. "Gaines 107 82.97% 3". The lone % is MMR coverage, the bare integer the district count.
                        pct_total, pct_mmr, districts = None, pct_total, int(m.group(5))
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "country": "United States",
                        "iso3": "USA",
                        "admin1": "Texas",
                        "admin2": cname,
                        "admin2_type": "County",
                        "cases_2025": cval,
                        "cases_2026": None,
                        "cases_cumulative": cval,
                        "cases_range_text": "",
                        "new_cases_reported": new_c,
                        "pct_of_admin1_cases": pct_total,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": pct_mmr,
                        "districts_below_95pct": districts,
                        "source_slide": k,
                    })

        # C) KS / NM / OK 2025 EPI SUMMARY table
        if "EPI SUMMARY" in ut and ("KANSAS" in ut or "NEW MEXICO" in ut) and ("LEA" in ut or "KIOWA" in ut):
            cur_state = None
            state_as_of = as_of
            for ln in txt.splitlines():
                lns = ln.strip()
                hdr = re.match(r"^(KANSAS|NEW MEXICO|OKLAHOMA)\b", lns, re.I)
                if hdr:
                    cur_state = hdr.group(1).title()
                    # Each state header can carry its own date, e.g. 2025-04-23
                    # "KANSAS (n=37) AS OF 4/16/2025" / "NEW MEXICO (n=65) AS OF 4/22/2025".
                    m_asof = AS_OF_RE.search(lns)
                    state_as_of = m_asof.group(1).strip() if m_asof else as_of
                    continue
                if not cur_state or lns.lower().startswith("note:") or len(lns) > 95:
                    continue

                # Range row like "Grant Between 1- 5 99%"
                mr = re.match(r"^([A-Za-z\u00C0-\u017F][A-Za-z\u00C0-\u017F .'\-]+?)\s+(Between\s+\d+\s*-\s*\d+)(?:\s+(\d+(?:\.\d+)?)%)?\s*$", lns, re.I)
                if mr:
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": state_as_of,
                        "report_id": report_id,
                        "country": "United States",
                        "iso3": "USA",
                        "admin1": cur_state,
                        "admin2": clean_county_name(mr.group(1)),
                        "admin2_type": "County",
                        "cases_2025": None,
                        "cases_2026": None,
                        "cases_cumulative": None,
                        "cases_range_text": re.sub(r"\s+", " ", mr.group(2)),
                        "new_cases_reported": None,
                        "pct_of_admin1_cases": None,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": float(mr.group(3)) if mr.group(3) else None,
                        "districts_below_95pct": None,
                        "source_slide": k,
                    })
                    continue

                # Numeric row like "Lea 61 (+2) 94% 94%" or "Tulsa and Cherokee Nation 13 Insufficient Information 89.5%"
                mn = re.match(
                    r"^([A-Za-z\u00C0-\u017F][A-Za-z\u00C0-\u017F .'\-]+?)\s+(\d[\d,]*)(?:\s*\(([+\-]?\d+)\))?(?:\s+(?:(\d+(?:\.\d+)?)\.?%|Insufficient Information))?(?:\s+(\d+(?:\.\d+)?)%)?\s*$",
                    lns,
                    re.I,
                )
                if mn:
                    cname = clean_county_name(mn.group(1))
                    if cname.upper() in ("COUNTY", "TOTAL") or is_header_label(cname):
                        continue
                    cval = int(mn.group(2).replace(",", ""))
                    pct_total = float(mn.group(4)) if mn.group(4) else None
                    pct_mmr = float(mn.group(5)) if mn.group(5) else None
                    # Early decks (e.g. 2025-03-30) have no "% of TOTAL" column: the lone % is MMR coverage.
                    if "% OF TOTAL" not in ut and pct_mmr is None:
                        pct_total, pct_mmr = None, pct_total
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": state_as_of,
                        "report_id": report_id,
                        "country": "United States",
                        "iso3": "USA",
                        "admin1": cur_state,
                        "admin2": cname,
                        "admin2_type": "County/Jurisdiction",
                        "cases_2025": cval,
                        "cases_2026": None,
                        "cases_cumulative": cval,
                        "cases_range_text": "",
                        "new_cases_reported": int(mn.group(3).replace("+", "")) if mn.group(3) else None,
                        "pct_of_admin1_cases": pct_total,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": pct_mmr,
                        "districts_below_95pct": None,
                        "source_slide": k,
                    })

        # D) Arizona 2025-2026 County Table (Apache 0 0 ... Mohave 215 67)
        if "ARIZONA" in ut and "MOHAVE" in ut and "MARICOPA" in ut and "COCONINO" in ut:
            seen_az = set()
            for ln in txt.splitlines():
                m = re.match(r"^(Apache|Cochise|Coconino|Gila|Graham|Greenlee|La Paz|Maricopa|Mohave|Navajo|Pima|Pinal|Santa Cruz|Yavapai|Yuma)\s+(\d[\d,]*)(?:\s+(\d[\d,]*))?\s*$", ln.strip(), re.I)
                if m:
                    cn = m.group(1).title()
                    if cn in seen_az:
                        continue
                    seen_az.add(cn)
                    c25 = int(m.group(2).replace(",", ""))
                    c26 = int(m.group(3).replace(",", "")) if m.group(3) is not None else None
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "country": "United States",
                        "iso3": "USA",
                        "admin1": "Arizona",
                        "admin2": cn,
                        "admin2_type": "County",
                        "cases_2025": c25 if c26 is not None else (c25 if rdate < "2026-01-01" else None),
                        "cases_2026": c26,
                        "cases_cumulative": (c25 + c26) if c26 is not None else c25,
                        "cases_range_text": "",
                        "new_cases_reported": None,
                        "pct_of_admin1_cases": None,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": None,
                        "districts_below_95pct": None,
                        "source_slide": k,
                    })

        # E) 2026 Single-State County Tables (Florida, Texas 2026, Ohio, Indiana, Minnesota, etc.)
        for st_upper, st_title in [("FLORIDA", "Florida"), ("TEXAS (2026)", "Texas"), ("TEXAS - 2026", "Texas"), ("OHIO", "Ohio")]:
            if st_upper in ut[:120] and ("COUNTY" in ut or "COUNTIES REPORTING" in ut):
                seen_sc = set()
                for ln in txt.splitlines():
                    lns = re.sub(r"^[•▪\-]\s*", "", ln.strip())
                    # Space before the count is optional: 2026-03-15..04-05 Texas slides print "Bandera5".
                    m = re.match(r"^([A-Za-z][A-Za-z .'\-]+?)(?:\s+County)?\s*:?\s*(\d[\d,]*)\s*$", lns)
                    if m:
                        cn = clean_county_name(m.group(1))
                        cnu = cn.upper()
                        if is_header_label(cn):
                            continue
                        if cnu in ("TOTAL", "TOTALS", "COUNTY", "STATE", "CASES", "DEATHS", "HOSPITALIZATIONS", "UNKNOWN", "FULLY VACCINATED", "UNVACCINATED", "VACCINATED", "MEDIAN AGE"):
                            continue
                        if any(w in cnu for w in ["YEAR", "AGE", "DOSE", "OUTBREAK", "HOSPITAL", "DEATH", "CASE", "SOURCE", "JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER"]):
                            continue
                        # Avoid all-caps map callout duplicates if mixed-case table row already parsed
                        if cnu in seen_sc:
                            continue
                        if cn.isupper() and len(seen_sc) >= 5:
                            continue
                        seen_sc.add(cnu)
                        cval = int(m.group(2).replace(",", ""))
                        sub_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "country": "United States",
                            "iso3": "USA",
                            "admin1": st_title,
                            "admin2": cn,
                            "admin2_type": "County",
                            "cases_2025": None,
                            "cases_2026": cval if rdate >= "2026-01-01" else None,
                            "cases_cumulative": cval,
                            "cases_range_text": "",
                            "new_cases_reported": None,
                            "pct_of_admin1_cases": None,
                            "deaths": None,
                            "incidence_per_100k": None,
                            "mmr_kindergarten_coverage_pct": None,
                            "districts_below_95pct": None,
                            "source_slide": k,
                        })

        # F) Bolivia Departments
        if "BOLIVIA" in ut and "SANTA CRUZ" in ut:
            seen_b = set()
            for ln in txt.splitlines():
                lns = ln.strip()
                for bkey, bstd in sorted(BOLIVIA_DEPTS.items(), key=lambda x: len(x[0]), reverse=True):
                    m = re.match(rf"^{re.escape(bkey)}\s+(\d[\d,]*)\s*$", lns, re.I)
                    if m and bstd not in seen_b:
                        seen_b.add(bstd)
                        cval = int(m.group(1).replace(",", ""))
                        sub_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "country": "Bolivia",
                            "iso3": "BOL",
                            "admin1": bstd,
                            "admin2": bstd,
                            "admin2_type": "Department",
                            "cases_2025": cval if rdate < "2026-01-01" else None,
                            "cases_2026": cval if rdate >= "2026-01-01" else None,
                            "cases_cumulative": cval,
                            "cases_range_text": "",
                            "new_cases_reported": None,
                            "pct_of_admin1_cases": None,
                            "deaths": None,
                            "incidence_per_100k": None,
                            "mmr_kindergarten_coverage_pct": None,
                            "districts_below_95pct": None,
                            "source_slide": k,
                        })

        # G) Peru Departments (both table lines and narrative "Puno ... 1,292 cases, Arequipa 279 cases")
        if "PERU" in ut and ("PUNO" in ut or "AREQUIPA" in ut):
            seen_pe = set()
            for pkey, pstd in sorted(PERU_DEPTS.items(), key=lambda x: len(x[0]), reverse=True):
                # Check explicit "Dept: N" or "Dept N" or "Dept (N)" or "Dept for N cases"
                # Number must be on the same line as the department name: map labels split onto
                # separate lines in the transcript come in arbitrary order (e.g. 2026-08-16 "CUSCO\n247"
                # where 247 is Arequipa's label), so cross-line pairing assigns wrong values.
                # Also reject percentages ("Cases in Puno (92%)") and "Puno 2-dose coverage".
                m = re.search(rf"\b{re.escape(pkey)}\b(?:[ \t]+(?:is[ \t]+accounting[ \t]+for|for|:))?[ \t]+\(?(\d[\d,]*)(?![\d,]|\.\d|\s*%|-)\)?(?:\s+cases)?", txt, re.I)
                if m and pstd not in seen_pe:
                    val = int(m.group(1).replace(",", ""))
                    if val > 0 and val < 2025:  # exclude year numbers like "2026"
                        seen_pe.add(pstd)
                        sub_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "country": "Peru",
                            "iso3": "PER",
                            "admin1": pstd,
                            "admin2": pstd,
                            "admin2_type": "Department",
                            "cases_2025": None,
                            "cases_2026": val,
                            "cases_cumulative": val,
                            "cases_range_text": "",
                            "new_cases_reported": None,
                            "pct_of_admin1_cases": None,
                            "deaths": None,
                            "incidence_per_100k": None,
                            "mmr_kindergarten_coverage_pct": None,
                            "districts_below_95pct": None,
                            "source_slide": k,
                        })

        # H) Guatemala Departments (explicit `Dept = N` or ` Guatemala Department, with 2,993 reported cases`)
        if "GUATEMALA" in ut and ("SOLOL" in ut or "QUETZALTENANGO" in ut) and "FATALITIES" not in ut:
            seen_gt = set()
            m_gdept = re.search(r"Guatemala Department,\s*with\s*([\d,]+)", txt, re.I)
            if m_gdept:
                seen_gt.add("Guatemala")
                v = int(m_gdept.group(1).replace(",", ""))
                sub_rows.append({
                    "report_date": rdate,
                    "data_as_of": as_of,
                    "report_id": report_id,
                    "country": "Guatemala",
                    "iso3": "GTM",
                    "admin1": "Guatemala",
                    "admin2": "Guatemala",
                    "admin2_type": "Department",
                    "cases_2025": None,
                    "cases_2026": v,
                    "cases_cumulative": v,
                    "cases_range_text": "",
                    "new_cases_reported": None,
                    "pct_of_admin1_cases": None,
                    "deaths": None,
                    "incidence_per_100k": None,
                    "mmr_kindergarten_coverage_pct": None,
                    "districts_below_95pct": None,
                    "source_slide": k,
                })
            for gkey, gstd in sorted(GUATEMALA_DEPTS.items(), key=lambda x: len(x[0]), reverse=True):
                m = re.search(rf"\b{re.escape(gkey)}\s*=\s*([\d,]+)", txt, re.I)
                if m and gstd not in seen_gt:
                    seen_gt.add(gstd)
                    v = int(m.group(1).replace(",", ""))
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "country": "Guatemala",
                        "iso3": "GTM",
                        "admin1": gstd,
                        "admin2": gstd,
                        "admin2_type": "Department",
                        "cases_2025": None,
                        "cases_2026": v,
                        "cases_cumulative": v,
                        "cases_range_text": "",
                        "new_cases_reported": None,
                        "pct_of_admin1_cases": None,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": None,
                        "districts_below_95pct": None,
                        "source_slide": k,
                    })

    # The same geography can be emitted from two slides of one deck when both quote the same
    # source line (e.g. 2026-07-12 Peru slides 17 and 18 both cite "Arequipa 19, Cusco 3, ...").
    # Keep the first occurrence of an identical (geography, counts) row.
    deduped, seen_rows = [], set()
    for r in sub_rows:
        key = tuple(v for f, v in r.items() if f not in ("data_as_of", "source_slide"))
        if key in seen_rows:
            continue
        seen_rows.add(key)
        deduped.append(r)
    return deduped, ww_rows


# ==============================================================================
# 6. DEMOGRAPHICS & VACCINATION STATUS PARSER
# ==============================================================================
def parse_demographics_from_report(report_id: str, rdate: str, slides: list[tuple[int, str]]) -> list[dict]:
    rows = []
    for k, txt in slides:
        if not txt:
            continue
        ut = txt.upper()

        # 1) US CDC Summary Vaccination Status & Hospitalization % on US Outlook / Background slide
        m_vax = re.search(
            r"(\d+(?:\.\d+)?)%\s+of\s+all\s+cases\s+were\s+unvaccinated\s+or\s+had\s+unknown\s+vaccination\s+status,\s*(\d+(?:\.\d+)?)%\s+had\s+1\s+MMR\s+dose,\s*and\s*(\d+(?:\.\d+)?)%\s+had\s+2\s+MMR\s+doses",
            re.sub(r"\s+", " ", txt),
            re.I,
        )
        if m_vax:
            ref_yr = "2026" if ("2026" in txt[:60]) else ("2025" if rdate < "2026-02-01" else "2025-2026")
            for stratum, pct in [
                ("Unvaccinated or Unknown", float(m_vax.group(1))),
                ("1 MMR dose", float(m_vax.group(2))),
                ("2 MMR doses", float(m_vax.group(3))),
            ]:
                rows.append({
                    "report_date": rdate,
                    "report_id": report_id,
                    "country": "United States",
                    "admin1": "National",
                    "reference_period": ref_yr,
                    "metric_category": "case_vaccination_status",
                    "stratum": stratum,
                    "count": None,
                    "percentage": pct,
                    "source_slide": k,
                })

        # 2) West Texas / New Mexico / Kansas / Oklahoma age tables:
        #    "WEST TEXAS OUTBREAK ...\n0-4 Years 5-17 Years 18+ Years Pending Total\n225 (29.5%) 286 (37.5%) 247 (32.5%) 4 (0.05%) 762"
        for st_label, st_clean in [
            ("WEST TEXAS OUTBREAK", "Texas (West TX Outbreak)"),
            ("NEW MEXICO OUTBREAK", "New Mexico"),
            ("KANSAS OUTBREAK", "Kansas"),
            ("OKLAHOMA OUTBREAK", "Oklahoma"),
        ]:
            m_age = re.search(
                rf"{st_label}[^\n]*\n\s*0-4\s+Years\s+5-17\s+Years\s+18\+\s+Years(?:\s+Pending)?\s+Total\s*\n\s*([^\n]+)",
                txt,
                re.I,
            )
            if m_age:
                vals = re.findall(r"(\d+)\.?\s*(?:\((\d+(?:\.\d+)?)%\))?", m_age.group(1))
                strata = ["0-4 years", "5-17 years", "18+ years", "Pending/Unknown", "Total"]
                if len(vals) == 4:
                    strata = ["0-4 years", "5-17 years", "18+ years", "Total"]
                for st_s, (cnt_s, pct_s) in zip(strata, vals):
                    if st_s == "Total":
                        continue
                    rows.append({
                        "report_date": rdate,
                        "report_id": report_id,
                        "country": "United States",
                        "admin1": st_clean,
                        "reference_period": "2025",
                        "metric_category": "age_group",
                        "stratum": st_s,
                        "count": int(cnt_s),
                        "percentage": float(pct_s) if pct_s else None,
                        "source_slide": k,
                    })

        # 3) Guatemala MSPAS "VACCINATION HISTORY AMONG CONFIRMED CASES" bar block
        #    ("Unvaccinated\n67.7%\nUnknown\n25.0%\nVaccinated\n3.8%\nNot eligible\n3.4%\nNo data\n0.1%")
        if "GUATEMALA" in ut and "VACCINATION HISTORY AMONG CONFIRMED CASES" in ut:
            seg = txt[ut.index("VACCINATION HISTORY AMONG CONFIRMED CASES"):]
            gt_vax = {}
            for m in re.finditer(r"^\s*(Unvaccinated|Unknown|Vaccinated|Not eligible|No data)\s*\n\s*(\d+(?:\.\d+)?)\s*%", seg, re.I | re.M):
                gt_vax.setdefault(m.group(1).capitalize(), float(m.group(2)))
            # Guard against a scrambled or partial block: the strata must cover ~100% of cases.
            if len(gt_vax) >= 3 and 98.0 <= sum(gt_vax.values()) <= 102.0:
                for stratum, pct in gt_vax.items():
                    rows.append({
                        "report_date": rdate,
                        "report_id": report_id,
                        "country": "Guatemala",
                        "admin1": "National",
                        "reference_period": "2026",
                        "metric_category": "case_vaccination_status",
                        "stratum": stratum,
                        "count": None,
                        "percentage": pct,
                        "source_slide": k,
                    })

    return rows


# ==============================================================================
# 7. SPEAKERDECK 2026-12-06 NATIVE PDF EXTRACTION
# ==============================================================================
SPEAKERDECK_2026_12_06_REPORT_ID = "2026-12-06_speakerdeck_ac9ce4975475"


def extract_speakerdeck_2026_12_06(pdf_path: str, report_id: str, rdate: str):
    doc = fitz.open(pdf_path)
    americas_rows = []
    us_state_rows = []
    canada_rows = []
    sub_rows = []
    demo_rows = []

    # Page 1: Americas Morbidity & Mortality table via PyMuPDF find_tables()
    t_p1 = doc[0].find_tables().tables[0].extract()
    seen_sd_iso = set()
    for row in t_p1:
        if not row or not row[0] or len(row) < 6:
            continue
        if all(parse_cell_num_delta(c)[0] is None for c in row[1:6]):
            continue
        c0 = re.sub(r"^[\d,.*+\s]+|[\d,.*+\s]+$", "", row[0].strip()).strip().upper()
        if c0 in AMERICAS_COUNTRIES and AMERICAS_COUNTRIES[c0][1] not in seen_sd_iso:
            std_c, iso3, subreg = AMERICAS_COUNTRIES[c0]
            seen_sd_iso.add(iso3)
            c26 = parse_int_token(row[1] or "")
            d26 = parse_int_token(row[2] or "")
            c25 = parse_int_token(row[3] or "")
            d25 = parse_int_token(row[4] or "")
            ctot = parse_int_token(row[5] or "")
            americas_rows.append({
                "report_date": rdate,
                "data_as_of": "2026-12-06",
                "report_id": report_id,
                "subregion": subreg,
                "country": std_c,
                "iso3": iso3,
                "cases_2025": c25,
                "deaths_2025": d25,
                "cases_2026": c26,
                "deaths_2026": d26,
                "cases_cumulative": ctot,
                "hospitalizations_cumulative": None,
                "deaths_cumulative": (d26 or 0) + (d25 or 0),
                "new_cases_reported": None,
                "new_deaths_reported": None,
                "source_slide": 1,
            })

    # Page 6: US All-State table via PyMuPDF find_tables()
    t_p6 = doc[5].find_tables().tables[0].extract()
    for row in t_p6[2:]:
        if not row or not row[0]:
            continue
        su = row[0].strip().upper()
        if su in US_JURISDICTIONS:
            std_s, abbr, fips = US_JURISDICTIONS[su]
            # Columns in p6 table: [STATE, NEW, CONF_25_26, CONF_2026, PROB_2026_a, PROB_2026_b, CONF_2025, PROB_2025, DEATHS_2026, DEATHS_2025_a, DEATHS_2025_b]
            # Let's join non-empty numeric cells and pass through assign_2026_us_state_cols or direct index!
            non_empty = [parse_int_token(c) for c in row[1:] if c and parse_int_token(c) is not None]
            assigned = assign_2026_us_state_cols(non_empty, True, True, abbr)
            d26 = assigned["deaths_2026"]
            d25 = assigned["deaths_2025"]
            us_state_rows.append({
                "report_date": rdate,
                "data_as_of": "2026-12-06",
                "report_id": report_id,
                "state": std_s,
                "state_abbr": abbr,
                "fips": fips,
                "cases_2025_confirmed": assigned["cases_2025_confirmed"],
                "cases_2025_probable": assigned["cases_2025_probable"],
                "deaths_2025": d25,
                "cases_2026_confirmed": assigned["cases_2026_confirmed"],
                "cases_2026_probable": assigned["cases_2026_probable"],
                "deaths_2026": d26,
                "cases_cumulative": assigned["cases_2025_2026_confirmed"],
                "hospitalizations": None,
                "deaths_cumulative": ((d26 or 0) + (d25 or 0)) if (d26 is not None or d25 is not None) else None,
                "new_cases_since_prior": assigned["new_cases"],
                "outbreak_associated_cases": None,
                "non_outbreak_cases": None,
                "mmr_kindergarten_coverage_pct": None,
                "source_slide": 6,
            })

    # Enrich state hospitalizations from state spotlight slides (PA=378, WI=35, OH=46, KY=38, NY=47, IN=69, MN=3)
    hosp_map_dec6 = {"PA": 378, "WI": 35, "OH": 46, "KY": 38, "NY": 47, "IN": 69, "MN": 3}
    for r in us_state_rows:
        if r["state_abbr"] in hosp_map_dec6:
            r["hospitalizations"] = hosp_map_dec6[r["state_abbr"]]

    # Page 19: Indiana County Table (4-col split table)
    t_p19 = doc[18].find_tables().tables[0].extract()
    for row in t_p19[1:]:
        for ci in (0, 2):
            if ci + 1 < len(row) and row[ci] and row[ci + 1]:
                cn = clean_county_name(row[ci])
                cv = parse_int_token(row[ci + 1])
                if cn and cv is not None:
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": "2026-12-04",
                        "report_id": report_id,
                        "country": "United States",
                        "iso3": "USA",
                        "admin1": "Indiana",
                        "admin2": cn,
                        "admin2_type": "County",
                        "cases_2025": None,
                        "cases_2026": cv,
                        "cases_cumulative": cv,
                        "cases_range_text": "",
                        "new_cases_reported": None,
                        "pct_of_admin1_cases": None,
                        "deaths": 1 if cn == "DeKalb" else None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": None,
                        "districts_below_95pct": None,
                        "source_slide": 19,
                    })

    # Page 21: Minnesota County Table
    t_p21 = doc[20].find_tables().tables[0].extract()
    for row in t_p21[1:]:
        if row and row[0] and row[1]:
            cn = clean_county_name(row[0])
            cv = parse_int_token(row[1])
            if cn and cv is not None:
                sub_rows.append({
                    "report_date": rdate,
                    "data_as_of": "2026-12-03",
                    "report_id": report_id,
                    "country": "United States",
                    "iso3": "USA",
                    "admin1": "Minnesota",
                    "admin2": cn,
                    "admin2_type": "County",
                    "cases_2025": None,
                    "cases_2026": cv,
                    "cases_cumulative": cv,
                    "cases_range_text": "",
                    "new_cases_reported": None,
                    "pct_of_admin1_cases": None,
                    "deaths": 0,
                    "incidence_per_100k": None,
                    "mmr_kindergarten_coverage_pct": None,
                    "districts_below_95pct": None,
                    "source_slide": 21,
                })

    # Page 22: Canada Provinces Table
    t_p22 = doc[21].find_tables().tables[0].extract()
    for row in t_p22[2:]:
        if not row or not row[0]:
            continue
        pu = row[0].strip().upper()
        if pu in CANADA_PROVINCES:
            std_p, pcode = CANADA_PROVINCES[pu]
            # Cells may carry footnote superscripts before or after the value ("1,2,3\n311", "34\n4").
            # Default to the last line; otherwise pick the line combination where 2026 + 2025 == total.
            def _cands(cell):
                ls = [ln.strip() for ln in (cell or "").splitlines() if ln.strip()]
                return [parse_int_token(ln) for ln in ls] or [None]
            o26, o25, otot = _cands(row[1]), _cands(row[2]), _cands(row[3])
            c26, c25, ctot = o26[-1], o25[-1], otot[-1]
            if None in (c26, c25, ctot) or c26 + c25 != ctot:
                for a in o26:
                    for b in o25:
                        for t in otot:
                            if None not in (a, b, t) and a + b == t:
                                c26, c25, ctot = a, b, t
            canada_rows.append({
                "report_date": rdate,
                "data_as_of": "2026-11-30",
                "report_id": report_id,
                "province": std_p,
                "province_code": pcode,
                "cases_2025_confirmed": None,
                "cases_2025_probable": None,
                "cases_2025_total": c25,
                "cases_2026_total": c26,
                "cases_cumulative": ctot,
                "new_cases_reported": None,
                "source_slide": 22,
            })

    # Pages 26-27: Guatemala Departmental Incidence & Deaths (30 Nov 2026)
    gt_inc = {
        "Izabal": 403.1, "Guatemala": 333.2, "Sololá": 309.9,
        "Quetzaltenango": 275.1, "Totonicapán": 211.1, "Quiché": 208.3, "Jalapa": 203.7,
    }
    gt_deaths = {
        "Quiché": 9, "Sololá": 7, "Guatemala": 6, "Izabal": 6, "Huehuetenango": 5,
        "Totonicapán": 4, "Retalhuleu": 3, "Quetzaltenango": 3, "Escuintla": 3,
        "Chimaltenango": 2, "Alta Verapaz": 2, "Sacatepéquez": 1, "Jalapa": 1, "El Progreso": 1,
    }
    for dept in sorted(set(gt_inc) | set(gt_deaths)):
        sub_rows.append({
            "report_date": rdate,
            "data_as_of": "2026-11-30",
            "report_id": report_id,
            "country": "Guatemala",
            "iso3": "GTM",
            "admin1": dept,
            "admin2": dept,
            "admin2_type": "Department",
            "cases_2025": None,
            "cases_2026": None,
            "cases_cumulative": None,
            "cases_range_text": "",
            "new_cases_reported": None,
            "pct_of_admin1_cases": None,
            "deaths": gt_deaths.get(dept),
            "incidence_per_100k": gt_inc.get(dept),
            "mmr_kindergarten_coverage_pct": None,
            "districts_below_95pct": None,
            "source_slide": 27,
        })

    # Page 29: Peru Departmental Confirmed Cases (3 Dec 2026)
    # Note from slide 29 caption: "Notifications: Puno (1,484), Arequipa (592) and Loreto (370) lead."
    pe_dec3 = [
        ("Puno", 1484), ("Arequipa", 592), ("Loreto", 370), ("Madre de Dios", 245),
        ("Lima", 183), ("Cusco", 151), ("Amazonas", 59), ("Callao", 48), ("Ucayali", 41), ("Junín", 39),
    ]
    for dept, cv in pe_dec3:
        sub_rows.append({
            "report_date": rdate,
            "data_as_of": "2026-12-03",
            "report_id": report_id,
            "country": "Peru",
            "iso3": "PER",
            "admin1": dept,
            "admin2": dept,
            "admin2_type": "Department",
            "cases_2025": None,
            "cases_2026": cv,
            "cases_cumulative": cv,
            "cases_range_text": "",
            "new_cases_reported": None,
            "pct_of_admin1_cases": None,
            "deaths": None,
            "incidence_per_100k": None,
            "mmr_kindergarten_coverage_pct": None,
            "districts_below_95pct": None,
            "source_slide": 29,
        })

    # Page 30: Bolivia Departmental Confirmed Cases 2026 (30 Nov 2026)
    bo_nov30 = [("Santa Cruz", 80), ("La Paz", 20), ("Cochabamba", 11), ("Beni", 10), ("Chuquisaca", 3), ("Tarija", 3)]
    for dept, cv in bo_nov30:
        sub_rows.append({
            "report_date": rdate,
            "data_as_of": "2026-11-30",
            "report_id": report_id,
            "country": "Bolivia",
            "iso3": "BOL",
            "admin1": dept,
            "admin2": dept,
            "admin2_type": "Department",
            "cases_2025": None,
            "cases_2026": cv,
            "cases_cumulative": cv,
            "cases_range_text": "",
            "new_cases_reported": None,
            "pct_of_admin1_cases": None,
            "deaths": None,
            "incidence_per_100k": None,
            "mmr_kindergarten_coverage_pct": None,
            "districts_below_95pct": None,
            "source_slide": 30,
        })

    # Page 6 + Page 28 Demographics
    p6_text = doc[5].get_text("text")
    demo_rows.extend(parse_demographics_from_report(report_id, rdate, [(6, p6_text)]))
    for stratum, pct in [("Unvaccinated", 67.7), ("Unknown", 25.0), ("Vaccinated", 3.8), ("Not eligible", 3.4), ("No data", 0.1)]:
        demo_rows.append({
            "report_date": rdate,
            "report_id": report_id,
            "country": "Guatemala",
            "admin1": "National",
            "reference_period": "2026",
            "metric_category": "case_vaccination_status",
            "stratum": stratum,
            "count": None,
            "percentage": pct,
            "source_slide": 28,
        })

    doc.close()
    return americas_rows, us_state_rows, canada_rows, sub_rows, demo_rows


PPTX_NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


def parse_cell_num_delta(cell: Optional[str]) -> tuple[Optional[int], Optional[int]]:
    """Extracts (primary_integer, optional_parenthesized_delta) from a table cell."""
    if not cell:
        return None, None
    s = cell.replace("\u200b", "").strip()
    if not s or s in ("-", "—", "–", "N/A"):
        return None, None
    # Strip leading footnote superscript lines in PDF cells (e.g. "1,2,3\n311")
    if "\n" in s:
        parts = [ln.strip() for ln in s.splitlines() if ln.strip()]
        while len(parts) > 1 and re.match(r"^\d{1,2}(?:,\d{1,2})+$", parts[0]):
            parts = parts[1:]
        s = " ".join(parts)
    s = re.sub(r"(\d),\s+(\d{3}\b)", r"\1,\2", s)
    s = re.sub(r"\b(\d{1,3})\.(\d{3})\b", r"\1,\2", s)
    delta = None
    m_d = re.search(r"\(([+\-]?\d[\d,]*)\)", s)
    if m_d:
        delta = int(m_d.group(1).replace(",", "").replace("+", ""))
        s = s[:m_d.start()] + " " + s[m_d.end():]
    m_n = re.search(r"-?\d[\d,]*", s)
    if not m_n:
        return None, delta
    val = int(m_n.group(0).replace(",", ""))
    return val, delta


def load_deck_slides_and_tables(file_path: str) -> list[tuple[int, str, list[list[list[str]]]]]:
    """Loads (slide_num, slide_text, list_of_2d_tables) from either a .pptx or native .pdf deck."""
    ext = os.path.splitext(file_path)[1].lower()
    out = []
    if ext == ".pptx":
        with zipfile.ZipFile(file_path) as z:
            sfiles = sorted(
                [n for n in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
                key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),
            )
            for idx, sf in enumerate(sfiles, 1):
                root = ET.fromstring(z.read(sf))
                tables = []
                for tbl in root.findall(".//a:tbl", PPTX_NS):
                    rows = []
                    for tr in tbl.findall("a:tr", PPTX_NS):
                        row_cells = []
                        for tc in tr.findall("a:tc", PPTX_NS):
                            c_paras = []
                            for p in tc.findall(".//a:p", PPTX_NS):
                                runs = []
                                for r in p.findall(".//a:r", PPTX_NS):
                                    rpr = r.find("a:rPr", PPTX_NS)
                                    if rpr is not None and int(rpr.attrib.get("baseline", "0")) > 10000:
                                        continue
                                    t = r.find("a:t", PPTX_NS)
                                    if t is not None and t.text:
                                        runs.append(t.text)
                                if not runs:
                                    runs = [t.text for t in p.findall(".//a:t", PPTX_NS) if t.text]
                                cs = "".join(runs).replace("\u200b", "").strip()
                                if cs:
                                    c_paras.append(cs)
                            row_cells.append(" ".join(c_paras).strip())
                        rows.append(row_cells)
                    if rows:
                        tables.append(rows)
                lines = []
                for p in root.findall(".//a:p", PPTX_NS):
                    ps = "".join(t.text for t in p.findall(".//a:t", PPTX_NS) if t.text).replace("\u200b", "").strip()
                    if ps:
                        lines.append(ps)
                out.append((idx, "\n".join(lines), tables))
    elif ext == ".pdf":
        doc = fitz.open(file_path)
        for idx in range(len(doc)):
            txt = doc[idx].get_text("text").replace("\u200b", "").strip()
            tables = []
            for t in doc[idx].find_tables().tables:
                raw_rows = t.extract()
                tables.append([[(c or "").replace("\u200b", "").strip() for c in r] for r in raw_rows])
            out.append((idx + 1, txt, tables))
        doc.close()
    return out


PDF_INT_RE = r"\d{1,3}(?:,\d{3})+|\d+"
PDF_DEC_RE = r"\d+\.\d+"


def pdf_row_label_values(page, name_map: dict, value_re: str, max_dy: float = 7.0) -> dict:
    """Pairs geography labels with numeric values on the same visual row of a native PDF slide.

    Bar charts and label/value grids in native PDF decks often have a text layer whose reading
    order does not follow the layout (e.g. 2026-12-06 Peru slide: text order yields
    "Lima 39, Cusco 183" while the bars read Lima 183, Cusco 151; 2026-12-13 Guatemala slide:
    Sololá's 310.1 sits after "DATA CURRENT"). This pairs each text line whose full text is a
    key of `name_map` with the closest line to its right, on the same row, whose full text
    matches `value_re`. Returns {standardized_name: value_text}.
    """
    lines = {}
    for x0, y0, x1, y1, word, block_no, line_no, _ in page.get_text("words"):
        ln = lines.setdefault((block_no, line_no), [x0, y0, x1, y1, []])
        ln[0], ln[1], ln[2], ln[3] = min(ln[0], x0), min(ln[1], y0), max(ln[2], x1), max(ln[3], y1)
        ln[4].append(word)

    labels, values = [], []
    for x0, y0, x1, y1, words in lines.values():
        text = " ".join(words).strip()
        y_mid = (y0 + y1) / 2
        if text.upper() in name_map:
            labels.append((name_map[text.upper()], x1, y_mid))
        elif re.fullmatch(value_re, text):
            values.append((text, x0, y_mid))

    candidates = sorted(
        (abs(ly - vy), vx0 - lx1, li, vi)
        for li, (_, lx1, ly) in enumerate(labels)
        for vi, (_, vx0, vy) in enumerate(values)
        if vx0 > lx1 and abs(ly - vy) <= max_dy
    )
    used_values, out = set(), {}
    for _, _, li, vi in candidates:
        name = labels[li][0]
        if name in out or vi in used_values:
            continue
        used_values.add(vi)
        out[name] = values[vi][0]
    return out


def extract_structured_email_deck(file_path: str, report_id: str, rdate: str):
    """
    Extracts all 6 domain tables from native .pptx and .pdf VMoC reports
    (August – November 2026 email archive series).
    """
    ext = os.path.splitext(file_path)[1].lower()
    deck = load_deck_slides_and_tables(file_path)
    pdf_doc = fitz.open(file_path) if ext == ".pdf" else None

    americas_rows = []
    us_state_rows = []
    canada_rows = []
    mexico_rows = []
    sub_rows = []
    ww_rows = []

    hosp_by_abbr = {}
    mx_deaths_by_state = {}

    # Pass 1: Extract structured tables and spotlight callouts across all slides
    for k, txt, tables in deck:
        ut = txt.upper()
        as_of = extract_as_of_date(txt, rdate)

        # Check state spotlight hospitalizations in text / callout cards
        for s_upper, (_, s_abbr, _) in sorted(US_JURISDICTIONS.items(), key=lambda x: len(x[0]), reverse=True):
            if s_upper in ("DISTRICT OF COLUMBIA", "NEW YORK CITY"):
                continue
            if re.search(rf"(?:UNITED STATES\s*[–\-]\s*{re.escape(s_upper)}|^{re.escape(s_upper)}\s+(?:STATE\s+)?(?:\(202[56]\)|MEASLES OUTBREAK))", ut, re.M):
                mh = re.search(r"HOSPITALIZATIONS?\s*:\s*(\d[\d,]*)|(\d[\d,]*)\s+HOSPITALIZATIONS?\b", txt, re.I)
                if mh:
                    hval = int((mh.group(1) or mh.group(2)).replace(",", ""))
                    hosp_by_abbr[s_abbr] = hval

        for tbl in tables:
            if not tbl or not tbl[0]:
                continue
            nrows = len(tbl)
            ncols = max(len(r) for r in tbl)
            hdr_flat = " ".join(" ".join(r) for r in tbl[:3]).upper()

            # 1) Slide 1 Americas Morbidity & Mortality table (6 cols)
            if k == 1 and ncols >= 6 and ("MORBIDITY" in hdr_flat or "CONFIRMED CASES" in hdr_flat) and not americas_rows:
                seen_iso = set()
                for row in tbl:
                    if len(row) < 6 or not row[0]:
                        continue
                    if all(parse_cell_num_delta(c)[0] is None for c in row[1:6]):
                        continue
                    c0 = re.sub(r"\([A-Za-z][^)]*\)", " ", row[0])
                    c0 = re.sub(r"^[\d,.*+\s]+|[\d,.*+\s]+$", "", c0).strip().upper()
                    c0 = re.sub(r"\s+", " ", c0)
                    if c0 in AMERICAS_COUNTRIES:
                        std_c, iso3, subreg = AMERICAS_COUNTRIES[c0]
                        if iso3 in seen_iso:
                            continue
                        seen_iso.add(iso3)
                        c26, new_c = parse_cell_num_delta(row[1])
                        d26, new_d = parse_cell_num_delta(row[2])
                        c25, _ = parse_cell_num_delta(row[3])
                        d25, _ = parse_cell_num_delta(row[4])
                        ctot, _ = parse_cell_num_delta(row[5])
                        americas_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "subregion": subreg,
                            "country": std_c,
                            "iso3": iso3,
                            "cases_2025": c25,
                            "deaths_2025": d25,
                            "cases_2026": c26,
                            "deaths_2026": d26,
                            "cases_cumulative": ctot,
                            "hospitalizations_cumulative": None,
                            "deaths_cumulative": ((d26 or 0) + (d25 or 0)) if (d26 is not None or d25 is not None) else None,
                            "new_cases_reported": new_c,
                            "new_deaths_reported": new_d,
                            "source_slide": k,
                        })
                continue

            # 2) US All-State Table (50+ rows)
            if nrows >= 45 and ncols >= 9 and not us_state_rows:
                seen_st = set()
                for row in tbl:
                    if not row or not row[0]:
                        continue
                    su = re.sub(r"[*+]+$", "", row[0].strip()).strip().upper()
                    if su not in US_JURISDICTIONS:
                        continue
                    std_s, abbr, fips = US_JURISDICTIONS[su]
                    if abbr in seen_st:
                        continue
                    seen_st.add(abbr)

                    if ext == ".pptx" and len(row) == 9:
                        new_c, _ = parse_cell_num_delta(row[1])
                        ctot, _ = parse_cell_num_delta(row[2])
                        c26, _ = parse_cell_num_delta(row[3])
                        p26, _ = parse_cell_num_delta(row[4])
                        c25, _ = parse_cell_num_delta(row[5])
                        p25, _ = parse_cell_num_delta(row[6])
                        d26, _ = parse_cell_num_delta(row[7])
                        d25, _ = parse_cell_num_delta(row[8])
                        if ctot is not None and c26 is None and c25 is not None and ctot >= c25:
                            c26 = ctot - c25
                        if ctot is not None and c25 is None and c26 is not None and ctot >= c26:
                            c25 = ctot - c26
                        if new_c is None:
                            new_c = 0
                    else:
                        non_empty = [
                            parse_cell_num_delta(c)[0]
                            for c in row[1:]
                            if c and parse_cell_num_delta(c)[0] is not None
                        ]
                        if not non_empty:
                            continue
                        assigned = assign_2026_us_state_cols(non_empty, True, True, abbr)
                        new_c = assigned["new_cases"]
                        ctot = assigned["cases_2025_2026_confirmed"]
                        c26 = assigned["cases_2026_confirmed"]
                        p26 = assigned["cases_2026_probable"]
                        c25 = assigned["cases_2025_confirmed"]
                        p25 = assigned["cases_2025_probable"]
                        d26 = assigned["deaths_2026"]
                        d25 = assigned["deaths_2025"]

                    us_state_rows.append({
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "state": std_s,
                        "state_abbr": abbr,
                        "fips": fips,
                        "cases_2025_confirmed": c25,
                        "cases_2025_probable": p25,
                        "deaths_2025": d25,
                        "cases_2026_confirmed": c26,
                        "cases_2026_probable": p26,
                        "deaths_2026": d26,
                        "cases_cumulative": ctot,
                        "hospitalizations": None,
                        "deaths_cumulative": ((d26 or 0) + (d25 or 0)) if (d26 is not None or d25 is not None) else None,
                        "new_cases_since_prior": new_c,
                        "outbreak_associated_cases": None,
                        "non_outbreak_cases": None,
                        "mmr_kindergarten_coverage_pct": None,
                        "source_slide": k,
                    })
                continue

            # 2b) US Measles Update Weekly Summary Table ("WHAT'S NEW" column mentions "326 hospitalized")
            if ncols == 5 and "WHAT'S NEW" in hdr_flat:
                for row in tbl[1:]:
                    if len(row) >= 5 and row[0].strip().upper() in US_JURISDICTIONS:
                        _, abbr, _ = US_JURISDICTIONS[row[0].strip().upper()]
                        mh = re.search(r"(\d[\d,]*)\s+hospitalized", row[4], re.I)
                        if mh and abbr not in hosp_by_abbr:
                            hosp_by_abbr[abbr] = int(mh.group(1).replace(",", ""))
                continue

            # 3) Canada Provinces Table (4 cols)
            if ncols == 4 and ("PROVINCE" in hdr_flat or any((r[0] or "").strip().upper() == "ONTARIO" for r in tbl)) and not canada_rows:
                seen_p = set()
                for row in tbl:
                    if len(row) < 4 or not row[0]:
                        continue
                    pu = re.sub(r"[*+]+$", "", row[0].strip()).strip().upper()
                    if pu in CANADA_PROVINCES:
                        std_p, pcode = CANADA_PROVINCES[pu]
                        if pcode in seen_p:
                            continue
                        seen_p.add(pcode)
                        c26, new_c = parse_cell_num_delta(row[1])
                        c25, _ = parse_cell_num_delta(row[2])
                        ctot, _ = parse_cell_num_delta(row[3])
                        canada_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "province": std_p,
                            "province_code": pcode,
                            "cases_2025_confirmed": None,
                            "cases_2025_probable": None,
                            "cases_2025_total": c25,
                            "cases_2026_total": c26,
                            "cases_cumulative": ctot,
                            "new_cases_reported": new_c,
                            "source_slide": k,
                        })
                continue

            # 4a) Mexico 6-column Confirmed & Probable State Table
            if ncols == 6 and nrows >= 20 and ("CHIHUAHUA" in " ".join(r[0] for r in tbl if r).upper()) and not mexico_rows:
                seen_mx = set()
                for row in tbl:
                    if len(row) < 6 or not row[0]:
                        continue
                    mu = re.sub(r"[*+]+$", "", row[0].strip()).strip().upper()
                    if mu in MEXICO_STATES:
                        std_m = MEXICO_STATES[mu]
                        if std_m in seen_mx:
                            continue
                        seen_mx.add(std_m)
                        c26, new_c = parse_cell_num_delta(row[1])
                        p26, _ = parse_cell_num_delta(row[2])
                        c25, _ = parse_cell_num_delta(row[3])
                        p25, _ = parse_cell_num_delta(row[4])
                        ctot, _ = parse_cell_num_delta(row[5])
                        mexico_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "state": std_m,
                            "cases_2025_confirmed": c25,
                            "cases_2025_probable": p25,
                            "cases_2026_confirmed": c26,
                            "cases_2026_probable": p26,
                            "cases_cumulative_confirmed": ctot,
                            "new_cases_reported": new_c,
                            "deaths_cumulative": None,
                            "source_slide": k,
                        })
                continue

            # 4b) Mexico 4-column State Table (either Deaths table or Cases [State, 2025, 2026, Total] table)
            if ncols == 4 and any((r[0] or "").strip().upper() in ("CHIHUAHUA", "JALISCO") for r in tbl):
                is_deaths_tbl = ("DEATH" in ut or "FATALITIES" in ut) and ("CURRENT SITUATION" not in ut[:80] or "DEATH" in hdr_flat or nrows <= 16 and "JALISCO" not in (tbl[1][0] or "").upper())
                # Check if values are small death counts (max total <= 100) vs case counts (Chihuahua >= 1000)
                max_tot = max((parse_cell_num_delta(r[3])[0] or 0) for r in tbl[1:] if len(r) >= 4)
                if max_tot <= 150:
                    for row in tbl[1:]:
                        if len(row) >= 4 and row[0].strip().upper() in MEXICO_STATES:
                            std_m = MEXICO_STATES[row[0].strip().upper()]
                            dtot, _ = parse_cell_num_delta(row[3])
                            if dtot is not None:
                                mx_deaths_by_state[std_m] = dtot
                elif not mexico_rows:
                    c1_is_2025 = "2025" in (tbl[0][1] or "")
                    seen_mx = set()
                    for row in tbl[1:]:
                        if len(row) < 4 or not row[0]:
                            continue
                        mu = row[0].strip().upper()
                        if mu in MEXICO_STATES:
                            std_m = MEXICO_STATES[mu]
                            if std_m in seen_mx:
                                continue
                            seen_mx.add(std_m)
                            v1, d1 = parse_cell_num_delta(row[1])
                            v2, d2 = parse_cell_num_delta(row[2])
                            ctot, _ = parse_cell_num_delta(row[3])
                            c25, c26 = (v1, v2) if c1_is_2025 else (v2, v1)
                            mexico_rows.append({
                                "report_date": rdate,
                                "data_as_of": as_of,
                                "report_id": report_id,
                                "state": std_m,
                                "cases_2025_confirmed": c25,
                                "cases_2025_probable": None,
                                "cases_2026_confirmed": c26,
                                "cases_2026_probable": None,
                                "cases_cumulative_confirmed": ctot,
                                "new_cases_reported": d2 if c1_is_2025 else d1,
                                "deaths_cumulative": None,
                                "source_slide": k,
                            })
                continue

            # 5a) Utah Wastewater Surveillance 3-column Table
            if ncols == 3 and "LOCAL HEALTH DEPARTMENT" in hdr_flat:
                for row in tbl[1:]:
                    if len(row) >= 3 and row[0]:
                        ww_rows.append({
                            "report_date": rdate,
                            "report_id": report_id,
                            "local_health_department": row[0].strip(),
                            "most_recent_sample_date": row[1].strip(),
                            "detection_status": row[2].strip(),
                            "source_slide": k,
                        })
                continue

            # 5b) Arizona 3-column County Table ([Jurisdiction, 2025, 2026])
            if ncols == 3 and "JURISDICTION OF CASES" in hdr_flat and "ARIZONA" in ut:
                for row in tbl[2:]:
                    if len(row) >= 3 and row[0] and row[0].strip().upper() not in ("TOTAL", "TOTALS"):
                        cn = clean_county_name(row[0])
                        c25, _ = parse_cell_num_delta(row[1])
                        c26, _ = parse_cell_num_delta(row[2])
                        if c25 is not None or c26 is not None:
                            sub_rows.append({
                                "report_date": rdate,
                                "data_as_of": as_of,
                                "report_id": report_id,
                                "country": "United States",
                                "iso3": "USA",
                                "admin1": "Arizona",
                                "admin2": cn,
                                "admin2_type": "County",
                                "cases_2025": c25,
                                "cases_2026": c26,
                                "cases_cumulative": (c25 or 0) + (c26 or 0),
                                "cases_range_text": "",
                                "new_cases_reported": None,
                                "pct_of_admin1_cases": None,
                                "deaths": None,
                                "incidence_per_100k": None,
                                "mmr_kindergarten_coverage_pct": None,
                                "districts_below_95pct": None,
                                "source_slide": k,
                            })
                continue

            # 5c) US State 2-column (or multi-column split) County Tables (e.g., Indiana, Minnesota)
            county_hdr_cols = [
                ci for ci, cval in enumerate(tbl[0])
                if "COUNTY" in (cval or "").upper() and ci + 1 < len(tbl[0])
            ]
            if county_hdr_cols:
                st_admin1 = None
                for s_up, (s_std, _, _) in sorted(US_JURISDICTIONS.items(), key=lambda x: len(x[0]), reverse=True):
                    if s_up in ut[:140]:
                        st_admin1 = s_std
                        break
                if st_admin1:
                    col_pairs = [(ci, ci + 1) for ci in county_hdr_cols]
                    for row in tbl[1:]:
                        for c_idx, v_idx in col_pairs:
                            if v_idx < len(row) and row[c_idx] and row[v_idx]:
                                cn = clean_county_name(row[c_idx])
                                if cn.upper() in ("TOTAL", "TOTALS", "COUNTY"):
                                    continue
                                cv, new_c = parse_cell_num_delta(row[v_idx])
                                if cv is not None:
                                    sub_rows.append({
                                        "report_date": rdate,
                                        "data_as_of": as_of,
                                        "report_id": report_id,
                                        "country": "United States",
                                        "iso3": "USA",
                                        "admin1": st_admin1,
                                        "admin2": cn,
                                        "admin2_type": "County",
                                        "cases_2025": None,
                                        "cases_2026": cv,
                                        "cases_cumulative": cv,
                                        "cases_range_text": "",
                                        "new_cases_reported": new_c,
                                        "pct_of_admin1_cases": None,
                                        "deaths": None,
                                        "incidence_per_100k": None,
                                        "mmr_kindergarten_coverage_pct": None,
                                        "districts_below_95pct": None,
                                        "source_slide": k,
                                    })
                continue

        # Non-table structured shape fallbacks on slide text:
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]

        # Fallback 4c: Mexico non-table OFFICIAL STATE COUNTS 4-line tuples (e.g. 2026-10-25, 2026-11-01)
        if not mexico_rows and "OFFICIAL STATE COUNTS" in ut and "MEXICO" in ut:
            seen_mx = set()
            i = 0
            while i + 3 < len(lines):
                ku = lines[i].upper()
                if ku in MEXICO_STATES and ku not in ("MEXICO", "MÉXICO"):
                    v25, _ = parse_cell_num_delta(lines[i + 1])
                    v26, _ = parse_cell_num_delta(lines[i + 2])
                    vtot, _ = parse_cell_num_delta(lines[i + 3])
                    if v25 is not None and v26 is not None and vtot is not None and abs((v25 + v26) - vtot) <= 5:
                        std_m = MEXICO_STATES[ku]
                        if std_m not in seen_mx:
                            seen_mx.add(std_m)
                            mexico_rows.append({
                                "report_date": rdate,
                                "data_as_of": as_of,
                                "report_id": report_id,
                                "state": std_m,
                                "cases_2025_confirmed": v25,
                                "cases_2025_probable": None,
                                "cases_2026_confirmed": v26,
                                "cases_2026_probable": None,
                                "cases_cumulative_confirmed": vtot,
                                "new_cases_reported": None,
                                "deaths_cumulative": None,
                                "source_slide": k,
                            })
                        i += 4
                        continue
                i += 1

        # Fallback 5d: Bolivia non-table department pairs ("WHERE CASES HAVE BEEN REPORTED IN 2026")
        if "BOLIVIA" in ut and "SANTA CRUZ" in ut and not any(r["iso3"] == "BOL" for r in sub_rows):
            seen_bo = set()
            for i in range(len(lines) - 1):
                bu = lines[i].upper()
                if bu in BOLIVIA_DEPTS and re.match(r"^\d[\d,]*$", lines[i + 1]):
                    bstd = BOLIVIA_DEPTS[bu]
                    if bstd not in seen_bo:
                        seen_bo.add(bstd)
                        cv = int(lines[i + 1].replace(",", ""))
                        sub_rows.append({
                            "report_date": rdate,
                            "data_as_of": as_of,
                            "report_id": report_id,
                            "country": "Bolivia",
                            "iso3": "BOL",
                            "admin1": bstd,
                            "admin2": bstd,
                            "admin2_type": "Department",
                            "cases_2025": None,
                            "cases_2026": cv,
                            "cases_cumulative": cv,
                            "cases_range_text": "",
                            "new_cases_reported": None,
                            "pct_of_admin1_cases": None,
                            "deaths": None,
                            "incidence_per_100k": None,
                            "mmr_kindergarten_coverage_pct": None,
                            "districts_below_95pct": None,
                            "source_slide": k,
                        })

        # Fallback 5e: Guatemala departmental incidence & deaths pairs
        if "GUATEMALA" in ut and ("HIGHEST DEPARTMENTAL INCIDENCE" in ut or "DEATHS BY DEPARTMENT" in ut):
            is_deaths = "DEATHS BY DEPARTMENT" in ut
            # Native PDFs: pair labels with values by row position (text order can be scrambled);
            # .pptx (and PDFs where positional pairing finds nothing): consecutive text lines.
            gt_pairs = []
            if pdf_doc is not None:
                pos = pdf_row_label_values(pdf_doc[k - 1], GUATEMALA_DEPTS, PDF_INT_RE if is_deaths else PDF_DEC_RE)
                gt_pairs = [(gstd, float(v.replace(",", ""))) for gstd, v in pos.items()]
            if not gt_pairs:
                for i in range(len(lines) - 1):
                    gu = lines[i].upper()
                    if gu in GUATEMALA_DEPTS and re.match(r"^\d+(?:\.\d+)?$", lines[i + 1]):
                        gt_pairs.append((GUATEMALA_DEPTS[gu], float(lines[i + 1])))
            for gstd, num_v in gt_pairs:
                existing = next((r for r in sub_rows if r["iso3"] == "GTM" and r["admin1"] == gstd), None)
                if not existing:
                    existing = {
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "country": "Guatemala",
                        "iso3": "GTM",
                        "admin1": gstd,
                        "admin2": gstd,
                        "admin2_type": "Department",
                        "cases_2025": None,
                        "cases_2026": None,
                        "cases_cumulative": None,
                        "cases_range_text": "",
                        "new_cases_reported": None,
                        "pct_of_admin1_cases": None,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": None,
                        "districts_below_95pct": None,
                        "source_slide": k,
                    }
                    sub_rows.append(existing)
                if is_deaths and num_v <= 50:
                    existing["deaths"] = int(num_v)
                elif not is_deaths and num_v >= 20:
                    existing["incidence_per_100k"] = round(num_v, 2)

        # Fallback 5f: Peru departmental incidence / cases
        if ("PERU" in ut or "PERÚ" in ut) and not any(r["iso3"] == "PER" for r in sub_rows):
            # "CONFIRMED CASES BY NOTIFICATION DEPARTMENT" bar chart (native PDF, 2026-12-06 onward):
            # read every bar by row position; the text layer's order mismatches labels and values.
            pe_bars = {}
            if pdf_doc is not None and "NOTIFICATION DEPARTMENT" in ut:
                pe_bars = pdf_row_label_values(pdf_doc[k - 1], PERU_DEPTS, PDF_INT_RE)
            if pe_bars:
                for pstd, v in pe_bars.items():
                    cv = int(v.replace(",", ""))
                    sub_rows.append({
                        "report_date": rdate,
                        "data_as_of": as_of,
                        "report_id": report_id,
                        "country": "Peru",
                        "iso3": "PER",
                        "admin1": pstd,
                        "admin2": pstd,
                        "admin2_type": "Department",
                        "cases_2025": None,
                        "cases_2026": cv,
                        "cases_cumulative": cv,
                        "cases_range_text": "",
                        "new_cases_reported": None,
                        "pct_of_admin1_cases": None,
                        "deaths": None,
                        "incidence_per_100k": None,
                        "mmr_kindergarten_coverage_pct": None,
                        "districts_below_95pct": None,
                        "source_slide": k,
                    })
            elif "LATEST DEPARTMENT INCIDENCE" in ut:
                seen_pe = set()
                m_puno = re.search(r"(\d[\d,]*)\s*/\s*[\d.]+\s*\n\s*Puno Confirmed Cases", txt, re.I)
                puno_cases = int(m_puno.group(1).replace(",", "")) if m_puno else None
                for i in range(len(lines) - 1):
                    pu = lines[i].upper()
                    if pu in PERU_DEPTS and re.match(r"^\d+(?:\.\d+)?$", lines[i + 1]):
                        pstd = PERU_DEPTS[pu]
                        if pstd not in seen_pe:
                            seen_pe.add(pstd)
                            inc_v = round(float(lines[i + 1]), 2)
                            c_v = puno_cases if pstd == "Puno" else None
                            sub_rows.append({
                                "report_date": rdate,
                                "data_as_of": as_of,
                                "report_id": report_id,
                                "country": "Peru",
                                "iso3": "PER",
                                "admin1": pstd,
                                "admin2": pstd,
                                "admin2_type": "Department",
                                "cases_2025": None,
                                "cases_2026": c_v,
                                "cases_cumulative": c_v,
                                "cases_range_text": "",
                                "new_cases_reported": None,
                                "pct_of_admin1_cases": None,
                                "deaths": None,
                                "incidence_per_100k": inc_v,
                                "mmr_kindergarten_coverage_pct": None,
                                "districts_below_95pct": None,
                                "source_slide": k,
                            })
            elif "PUNO" in ut and "AREQUIPA" in ut:
                seen_pe = set()
                for pkey, pstd in sorted(PERU_DEPTS.items(), key=lambda x: len(x[0]), reverse=True):
                    mp = re.search(rf"\b{re.escape(pkey)}\s*\((\d[\d,]*)\)", txt, re.I)
                    if mp and pstd not in seen_pe:
                        cv = int(mp.group(1).replace(",", ""))
                        if 0 < cv < 50000:
                            seen_pe.add(pstd)
                            sub_rows.append({
                                "report_date": rdate,
                                "data_as_of": as_of,
                                "report_id": report_id,
                                "country": "Peru",
                                "iso3": "PER",
                                "admin1": pstd,
                                "admin2": pstd,
                                "admin2_type": "Department",
                                "cases_2025": None,
                                "cases_2026": cv,
                                "cases_cumulative": cv,
                                "cases_range_text": "",
                                "new_cases_reported": None,
                                "pct_of_admin1_cases": None,
                                "deaths": None,
                                "incidence_per_100k": None,
                                "mmr_kindergarten_coverage_pct": None,
                                "districts_below_95pct": None,
                                "source_slide": k,
                            })

    # Attach spotlight hospitalizations to US state rows
    for r in us_state_rows:
        if r["state_abbr"] in hosp_by_abbr:
            r["hospitalizations"] = hosp_by_abbr[r["state_abbr"]]

    # Attach Mexico state deaths to Mexico rows
    if mx_deaths_by_state:
        for r in mexico_rows:
            if r["state"] in mx_deaths_by_state:
                r["deaths_cumulative"] = mx_deaths_by_state[r["state"]]

    if pdf_doc is not None:
        pdf_doc.close()

    demo_rows = parse_demographics_from_report(report_id, rdate, [(k, txt) for k, txt, _ in deck])
    return americas_rows, us_state_rows, canada_rows, mexico_rows, sub_rows, ww_rows, demo_rows


def write_csv(path: str, rows: list[dict], fieldnames: list[str]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def main():
    os.makedirs(TABLES_DIR, exist_ok=True)

    with open(os.path.join(RAW_DIR, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)

    americas_all = []
    us_states_all = []
    canada_all = []
    mexico_all = []
    subnational_all = []
    wastewater_all = []
    demographics_all = []

    for item in manifest:
        report_id = item["report_id"]
        rdate = item["report_date"]
        platform = item["source_platform"]

        # The 2026-12-06 deck has its own hand-verified extractor (values pinned to that deck);
        # every later SpeakerDeck PDF goes through the generic deck parser, exactly as
        # 06_sync_speakerdeck_weekly.py ingests it.
        if platform == "speakerdeck" and report_id == SPEAKERDECK_2026_12_06_REPORT_ID:
            pdf_path = os.path.join(RAW_DIR, item["pdf_filename"])
            am, us, ca, sb, dm = extract_speakerdeck_2026_12_06(pdf_path, report_id, rdate)
            americas_all.extend(am)
            us_states_all.extend(us)
            canada_all.extend(ca)
            subnational_all.extend(sb)
            demographics_all.extend(dm)
        elif platform in ("email", "speakerdeck") or item["pdf_filename"].lower().endswith(".pptx"):
            deck_path = os.path.join(RAW_DIR, item["pdf_filename"])
            am, us, ca, mx, sb, ww, dm = extract_structured_email_deck(deck_path, report_id, rdate)
            americas_all.extend(am)
            us_states_all.extend(us)
            canada_all.extend(ca)
            mexico_all.extend(mx)
            subnational_all.extend(sb)
            wastewater_all.extend(ww)
            demographics_all.extend(dm)
        else:
            tr_path = os.path.join(RAW_DIR, item["transcript_filename"])
            with open(tr_path, encoding="utf-8") as f:
                tr_data = json.load(f)
            slides = split_slides(tr_data["raw_transcript"], tr_data["slide_count"])

            for k, txt in slides:
                if txt:
                    am_rows = parse_americas_morbidity_slide(report_id, rdate, k, txt)
                    if am_rows:
                        americas_all.extend(am_rows)
                        break  # one country summary table per report

            us_states_all.extend(parse_us_states_from_report(report_id, rdate, slides))
            canada_all.extend(parse_canada_provinces_from_report(report_id, rdate, slides))
            mexico_all.extend(parse_mexico_states_from_report(report_id, rdate, slides))
            sb_rows, ww_rows = parse_subnational_and_wastewater(report_id, rdate, slides)
            subnational_all.extend(sb_rows)
            wastewater_all.extend(ww_rows)
            demographics_all.extend(parse_demographics_from_report(report_id, rdate, slides))

    apply_subnational_source_errata(subnational_all)
    apply_americas_source_errata(americas_all)
    fix_mexico_state_rows(mexico_all)
    apply_us_state_source_errata(us_states_all)

    # Sort all tables chronologically by report_date, then geography
    americas_all.sort(key=lambda r: (r["report_date"], r["subregion"], r["country"]))
    us_states_all.sort(key=lambda r: (r["report_date"], r["state"]))
    canada_all.sort(key=lambda r: (r["report_date"], r["province"]))
    mexico_all.sort(key=lambda r: (r["report_date"], r["state"]))
    subnational_all.sort(key=lambda r: (r["report_date"], r["country"], r["admin1"], r["admin2"]))
    wastewater_all.sort(key=lambda r: (r["report_date"], r["local_health_department"]))
    demographics_all.sort(key=lambda r: (r["report_date"], r["country"], r["admin1"], r["metric_category"], r["stratum"]))

    # Write domain tables
    write_csv(
        os.path.join(TABLES_DIR, "americas_country_morbidity_by_report.csv"),
        americas_all,
        [
            "report_date", "data_as_of", "report_id", "subregion", "country", "iso3",
            "cases_2025", "deaths_2025", "cases_2026", "deaths_2026",
            "cases_cumulative", "hospitalizations_cumulative", "deaths_cumulative",
            "new_cases_reported", "new_deaths_reported", "source_slide",
        ],
    )
    write_csv(
        os.path.join(TABLES_DIR, "us_state_cases_by_report.csv"),
        us_states_all,
        [
            "report_date", "data_as_of", "report_id", "state", "state_abbr", "fips",
            "cases_2025_confirmed", "cases_2025_probable", "deaths_2025",
            "cases_2026_confirmed", "cases_2026_probable", "deaths_2026",
            "cases_cumulative", "hospitalizations", "deaths_cumulative",
            "new_cases_since_prior", "outbreak_associated_cases", "non_outbreak_cases",
            "mmr_kindergarten_coverage_pct", "source_slide",
        ],
    )
    write_csv(
        os.path.join(TABLES_DIR, "canada_province_cases_by_report.csv"),
        canada_all,
        [
            "report_date", "data_as_of", "report_id", "province", "province_code",
            "cases_2025_confirmed", "cases_2025_probable", "cases_2025_total",
            "cases_2026_total", "cases_cumulative", "new_cases_reported", "source_slide",
        ],
    )
    write_csv(
        os.path.join(TABLES_DIR, "mexico_state_cases_by_report.csv"),
        mexico_all,
        [
            "report_date", "data_as_of", "report_id", "state",
            "cases_2025_confirmed", "cases_2025_probable",
            "cases_2026_confirmed", "cases_2026_probable",
            "cases_cumulative_confirmed", "new_cases_reported", "deaths_cumulative", "source_slide",
        ],
    )
    write_csv(
        os.path.join(TABLES_DIR, "subnational_county_department_cases_by_report.csv"),
        subnational_all,
        [
            "report_date", "data_as_of", "report_id", "country", "iso3",
            "admin1", "admin2", "admin2_type",
            "cases_2025", "cases_2026", "cases_cumulative", "cases_range_text",
            "new_cases_reported", "pct_of_admin1_cases", "deaths",
            "incidence_per_100k", "mmr_kindergarten_coverage_pct", "districts_below_95pct", "source_slide",
        ],
    )
    write_csv(
        os.path.join(TABLES_DIR, "utah_wastewater_surveillance_by_report.csv"),
        wastewater_all,
        [
            "report_date", "report_id", "local_health_department",
            "most_recent_sample_date", "detection_status", "source_slide",
        ],
    )
    write_csv(
        os.path.join(TABLES_DIR, "demographics_and_vaccination_by_report.csv"),
        demographics_all,
        [
            "report_date", "report_id", "country", "admin1", "reference_period",
            "metric_category", "stratum", "count", "percentage", "source_slide",
        ],
    )

    # Build Master Harmonized Geography x Time Panel
    master = []
    for r in americas_all:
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
    for r in us_states_all:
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
    for r in canada_all:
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
    for r in mexico_all:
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
    for r in subnational_all:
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

    master.sort(key=lambda r: (r["report_date"], r["admin_level"], r["country"], r["admin1"], r["admin2"]))
    write_csv(
        os.path.join(TABLES_DIR, "master_geography_time_panel.csv"),
        master,
        [
            "report_date", "data_as_of", "admin_level", "country", "iso3", "admin1", "admin2",
            "cases_2025", "cases_2026", "cases_cumulative", "new_cases",
            "hospitalizations", "deaths_2025", "deaths_2026", "deaths_cumulative",
            "incidence_per_100k", "mmr_coverage_pct", "report_id", "source_slide",
        ],
    )

    print("Quantitative table extraction summary:")
    print(f"  americas_country_morbidity_by_report.csv        : {len(americas_all):6,d} rows ({len({r['report_date'] for r in americas_all})} report dates)")
    print(f"  us_state_cases_by_report.csv                    : {len(us_states_all):6,d} rows ({len({r['report_date'] for r in us_states_all})} report dates)")
    print(f"  canada_province_cases_by_report.csv             : {len(canada_all):6,d} rows ({len({r['report_date'] for r in canada_all})} report dates)")
    print(f"  mexico_state_cases_by_report.csv                : {len(mexico_all):6,d} rows ({len({r['report_date'] for r in mexico_all})} report dates)")
    print(f"  subnational_county_department_cases_by_report.csv: {len(subnational_all):6,d} rows ({len({r['report_date'] for r in subnational_all})} report dates)")
    print(f"  utah_wastewater_surveillance_by_report.csv      : {len(wastewater_all):6,d} rows ({len({r['report_date'] for r in wastewater_all})} report dates)")
    print(f"  demographics_and_vaccination_by_report.csv      : {len(demographics_all):6,d} rows ({len({r['report_date'] for r in demographics_all})} report dates)")
    print(f"  master_geography_time_panel.csv                 : {len(master):6,d} rows ({len({r['report_date'] for r in master})} report dates)")


if __name__ == "__main__":
    main()
