"""
03_extract_unstructured_json.py

Extracts all non-structured narrative text, situation updates, news items,
operational implications, risk assessments, timelines, clinical/public health
guidance, and contributor credits from all 77 archived Yale VMoC Measles Special
Reports (March 4, 2025 – December 6, 2026) into structured JSON files under `data/json/`:

  - `data/json/reports/<report_id>.json` (77 individual per-report JSON files)
  - `data/json/vmoc_measles_text_corpus.json` (combined 77-report JSON array)
  - `data/json/vmoc_measles_slides.jsonl` (line-delimited slide-level JSONL for NLP/search)
"""

import json
import os
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Optional

import fitz  # PyMuPDF

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
JSON_DIR = os.path.join(REPO_ROOT, "data", "json")
REPORTS_JSON_DIR = os.path.join(JSON_DIR, "reports")

GEO_KEYWORDS = [
    "United States", "Canada", "Mexico", "Guatemala", "Bolivia", "Peru", "Brazil",
    "Argentina", "Paraguay", "Belize", "Costa Rica", "El Salvador", "Honduras",
    "Panama", "Colombia", "Chile", "Uruguay", "Caribbean",
    "Texas", "New Mexico", "Kansas", "Oklahoma", "Arizona", "Utah", "South Carolina",
    "Pennsylvania", "Wisconsin", "Ohio", "New York", "Indiana", "Kentucky",
    "Minnesota", "Virginia", "Florida", "California", "Washington", "Oregon",
    "Michigan", "Montana", "North Dakota", "Colorado", "North Carolina", "Iowa",
    "Maryland", "Georgia", "Illinois", "Missouri", "Tennessee", "Idaho",
    "Ontario", "Alberta", "Manitoba", "British Columbia", "Quebec", "Saskatchewan",
    "Nova Scotia", "New Brunswick", "Chihuahua", "Jalisco", "Sonora", "Chiapas",
    "Michoacán", "Guerrero", "Durango", "Sinaloa", "Puno", "Arequipa", "Santa Cruz",
    "Sololá", "Quiché", "Quetzaltenango", "Izabal",
]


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


def is_pure_table_or_map_noise(ln: str) -> bool:
    """Filters out pure numeric callout lines, map state-code labels, and raw numeric table rows."""
    s = ln.strip()
    if not s:
        return True
    # Pure number / range / axis tick line
    if re.match(r"^[\d,.\s+%*\-()]+$", s):
        return True
    # 2-letter US state map label
    if re.match(r"^(?:[A-Z]{2})(?:\s+[A-Z]{2})*$", s):
        return True
    # Raw multi-column numeric table row (e.g. "SOUTH CAROLINA 0 1004 671 333" or "US 2818 0 2289 3 5107")
    if re.match(r"^[A-Z\u00C0-\u017F][A-Z\u00C0-\u017F .'\-*+]+(?:\s+[\d,]+(?:\s*\([+\-]?\d+\))?){2,}\s*$", s):
        return True
    return False


def extract_risk_assessment(slide1_text: str) -> Optional[dict]:
    m = re.search(
        r"RISK ASSESSMENT IN OUTBREAK AREAS.*?\b(LOW|MODERATE|HIGH)\s+(LOW|MODERATE|HIGH)\s+(LOW|MODERATE|HIGH|HGH)\s+(LOW|MODERATE|HIGH)\b",
        re.sub(r"\s+", " ", slide1_text),
        re.I,
    )
    if m:
        vals = [("HIGH" if v.upper() == "HGH" else v.upper()) for v in m.groups()]
        return {
            "localized_spread": vals[0],
            "unvaccinated_populations_in_outbreak_areas": vals[1],
            "children": vals[2],
            "sustained_transmission": vals[3],
        }
    return None


def extract_emergency_type(all_text: str) -> Optional[str]:
    m = re.search(r"TYPE OF\s*PUBLIC HEALTH EMERGENCY:\s*([^\n]+)", all_text, re.I)
    if m:
        return m.group(1).strip()
    return None


def detect_slide_title_and_category(slide_num: int, txt: str) -> tuple[str, str]:
    if not txt.strip():
        return ("Graphic / Visual Slide", "graphic_only")
    ut = txt.upper()
    lines = [ln.strip() for ln in txt.splitlines() if ln.strip() and not is_pure_table_or_map_noise(ln)]
    if not lines:
        return ("Quantitative / Map Graphic Slide", "quantitative_or_map")

    if slide_num == 1:
        for ln in lines:
            if "SPECIAL REPORT" in ln.upper() or "MEASLES" in ln.upper() and ("2025" in ln or "2026" in ln or "OUTBREAK" in ln.upper()):
                return (ln, "cover_and_summary")
        return ("Cover & Executive Morbidity Summary", "cover_and_summary")

    if "CONTRIBUTORS" in ut[:80] or "CONTACTS AND CONTRIBUTORS" in ut[:80]:
        return ("Contributors", "contributors")
    if "WASTEWATER" in ut[:160] or "MEASLES DETECTION TABLE" in ut[:160]:
        return ("Wastewater Surveillance", "wastewater_surveillance")
    if "TIMELINE" in ut[:120]:
        for ln in lines[:4]:
            if "TIMELINE" in ln.upper():
                return (ln, "timeline")
        return ("Outbreak Timeline", "timeline")
    if "MEASLES IN THE NEWS" in ut[:120] or "NEWS UPDATES" in ut[:120] or ut.startswith("UNITED STATES\n"):
        return (lines[0], "news_and_jurisdiction_updates")
    if "BACKGROUND" in ut[:160] or "OVERVIEW:" in ut[:160] or "SITUATION:" in ut[:160]:
        for ln in lines[:5]:
            if any(k in ln.upper() for k in ["BACKGROUND", "OVERVIEW", "SITUATION"]):
                return (ln[:120], "background_and_context")
    if "US MEASLES OUTLOOK" in ut[:160] or "MEASLES CASES – AS OF" in ut:
        return ("US Measles Outlook & State Summary", "us_national_outlook")
    if any(k in ut[:140] for k in ["SPOTLIGHT", "VITAMIN A", "KOPLIK", "SIGNS, SYMPTOMS", "MMR VACCINE", "WHAT COUNTS AS A MEASLES", "CDC MEASLES ALERT", "SUBACUTE SCLEROSING", "VACCINES FOR SCHOOL"]):
        return (lines[0][:140], "clinical_and_spotlight_topic")

    return (lines[0][:140], "jurisdiction_spotlight")


def extract_narrative_sections(txt: str) -> list[dict]:
    """
    Groups non-table lines of a slide into clean headed narrative blocks
    (preserving prose paragraphs and bullet points while removing raw table/map numeric noise).
    """
    if not txt.strip():
        return []

    raw_lines = [ln.strip() for ln in txt.splitlines()]
    clean_lines = []
    for ln in raw_lines:
        if not ln:
            continue
        if is_pure_table_or_map_noise(ln):
            continue
        # Fix SlideShare hyphen/line-wrap artifacts where an ALL-CAPS word broke mid-word, e.g. "TRACKING REP\nORT"
        if clean_lines and len(ln) <= 5 and ln.isalpha() and ln.isupper() and clean_lines[-1].isupper() and not clean_lines[-1].endswith(":"):
            clean_lines[-1] = clean_lines[-1] + ln
            continue
        clean_lines.append(ln)

    sections = []
    cur_heading = "General"
    cur_items = []

    heading_pat = re.compile(
        r"^(?:[•▪■●◷⌖▣▥⬡⌕✓!i◈▰⌁]+\s*)?([A-Z][A-Z0-9 /,&'\-()–—]{3,80}):?\s*$"
    )

    for ln in clean_lines:
        # Check inline "HEADING: content..."
        m_inline = re.match(r"^([A-Z][A-Z0-9 /,&'\-()–—]{2,55}):\s+(.+)$", ln)
        if m_inline and len(m_inline.group(1).split()) <= 7:
            if cur_items:
                sections.append({"heading": cur_heading, "content": cur_items})
                cur_items = []
            cur_heading = m_inline.group(1).strip()
            cur_items.append(m_inline.group(2).strip())
            continue

        m_hdr = heading_pat.match(ln)
        if m_hdr and not ln.startswith("•") and len(m_hdr.group(1).split()) <= 9:
            cand_h = m_hdr.group(1).strip().rstrip(":")
            # Avoid treating short country/state names in link lists as empty headings consecutively
            if cur_items:
                sections.append({"heading": cur_heading, "content": cur_items})
                cur_items = []
            cur_heading = cand_h
            continue

        # Normalize bullet prefix
        ln_norm = re.sub(r"^[•▪■●o‒\-]+\s*", "• ", ln)
        # Merge mid-sentence wrapped prose lines into the preceding line
        if (
            cur_items
            and not ln_norm.startswith("• ")
            and not cur_items[-1].endswith((".", "!", "?", ":"))
            and (ln_norm[0].islower() or cur_items[-1][-1].isalpha() or cur_items[-1].endswith((",", "—", "–", "-")))
            and len(cur_items[-1]) < 400
        ):
            if cur_items[-1].endswith("-"):
                cur_items[-1] = cur_items[-1] + ln_norm
            else:
                cur_items[-1] = cur_items[-1] + " " + ln_norm
        else:
            cur_items.append(ln_norm)

    if cur_items:
        sections.append({"heading": cur_heading, "content": cur_items})

    return sections


def detect_geographies_mentioned(txt: str) -> list[str]:
    found = []
    for g in GEO_KEYWORDS:
        if re.search(rf"\b{re.escape(g)}\b", txt, re.I):
            found.append(g)
    return found


def extract_contributors(slides: list[tuple[int, str]]) -> dict:
    for k, txt in reversed(slides):
        if "CONTRIBUTOR" in txt.upper() or "MCGOVERN" in txt.upper():
            emails = re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", txt)
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            # Keep short person/role lines after boilerplate description
            names_and_roles = []
            for ln in lines:
                if len(ln) <= 75 and not ln.startswith("•") and not any(
                    w in ln.lower() for w in ["service-learning", "briefs bring", "students learn", "educational product", "attribution", "accessibility:", "collaboration:", "comprehensive overview"]
                ):
                    if ln.upper() not in ("CONTRIBUTORS", "CONTACTS AND CONTRIBUTORS"):
                        names_and_roles.append(ln)
            return {
                "slide_number": k,
                "emails": emails,
                "credits_lines": names_and_roles,
            }
    return {}


PPTX_NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
}


def read_pptx_slides(pptx_path: str) -> list[tuple[int, str]]:
    """Extracts per-slide text (including paragraphs and table rows) from a native .pptx archive."""
    slides_out = []
    with zipfile.ZipFile(pptx_path) as z:
        sfiles = sorted(
            [n for n in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)],
            key=lambda s: int(re.search(r"slide(\d+)\.xml$", s).group(1)),
        )
        for idx, sf in enumerate(sfiles, 1):
            root = ET.fromstring(z.read(sf))
            sp_tree = root.find(".//p:spTree", PPTX_NS)
            elements = list(sp_tree) if sp_tree is not None else [root]
            lines = []
            for elem in elements:
                tbls = elem.findall(".//a:tbl", PPTX_NS)
                if tbls:
                    for tbl in tbls:
                        for tr in tbl.findall("a:tr", PPTX_NS):
                            cells = []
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
                                    s = "".join(runs).replace("\u200b", "").strip()
                                    if s:
                                        c_paras.append(s)
                                if c_paras:
                                    cells.append(" ".join(c_paras))
                            if cells:
                                lines.append(" ".join(cells))
                else:
                    for p in elem.findall(".//a:p", PPTX_NS):
                        s = "".join(t.text for t in p.findall(".//a:t", PPTX_NS) if t.text).replace("\u200b", "").strip()
                        if s:
                            lines.append(s)
            slides_out.append((idx, "\n".join(lines).strip()))
    return slides_out


def build_report_json(item: dict) -> dict:
    report_id = item["report_id"]
    rdate = item["report_date"]
    platform = item["source_platform"]
    fn = item["pdf_filename"]
    ext = os.path.splitext(fn)[1].lower()

    if ext == ".pptx":
        pptx_path = os.path.join(RAW_DIR, fn)
        slides = read_pptx_slides(pptx_path)
        description = f"Yale School of Public Health Virtual Medical Operations Center Special Report on Measles in the Americas (2025-2026), dated {rdate}."
    elif platform in ("speakerdeck", "email") or not item.get("transcript_filename"):
        pdf_path = os.path.join(RAW_DIR, fn)
        doc = fitz.open(pdf_path)
        slides = [(i + 1, doc[i].get_text("text").replace("\u200b", "").strip()) for i in range(len(doc))]
        doc.close()
        description = f"Yale School of Public Health Virtual Medical Operations Center Special Report on Measles in the Americas (2025-2026), dated {rdate}."
    else:
        tr_path = os.path.join(RAW_DIR, item["transcript_filename"])
        with open(tr_path, encoding="utf-8") as f:
            tr_data = json.load(f)
        slides = split_slides(tr_data["raw_transcript"], tr_data["slide_count"])
        description = tr_data.get("description") or ""

    all_text = "\n\n".join(t for _, t in slides if t)
    s1_text = slides[0][1] if slides else ""

    slide_objs = []
    for k, stxt in slides:
        stitle, scat = detect_slide_title_and_category(k, stxt)
        sections = extract_narrative_sections(stxt)
        narrative_text = "\n".join(
            (f"[{sec['heading']}]\n" if sec["heading"] != "General" else "") + "\n".join(sec["content"])
            for sec in sections
        ).strip()
        slide_objs.append({
            "slide_number": k,
            "slide_title": stitle,
            "slide_category": scat,
            "has_text": bool(stxt.strip()),
            "geographies_mentioned": detect_geographies_mentioned(stxt),
            "narrative_sections": sections,
            "narrative_text_clean": narrative_text,
            "full_slide_text": stxt,
        })

    return {
        "report_id": report_id,
        "report_date": rdate,
        "published_utc": item["published_utc"],
        "source_platform": platform,
        "source_id": item["source_id"],
        "title": item["title"],
        "description": description,
        "source_url": item["source_url"],
        "archived_pdf": f"raw/{item['pdf_filename']}",
        "slide_count": item["slide_count"],
        "emergency_type": extract_emergency_type(all_text),
        "risk_assessment": extract_risk_assessment(s1_text),
        "geographies_mentioned": detect_geographies_mentioned(all_text),
        "contributors": extract_contributors(slides),
        "slides": slide_objs,
    }


def main():
    os.makedirs(REPORTS_JSON_DIR, exist_ok=True)

    with open(os.path.join(RAW_DIR, "manifest.json"), encoding="utf-8") as f:
        manifest = json.load(f)

    corpus = []
    total_slides = 0
    total_sections = 0

    jsonl_path = os.path.join(JSON_DIR, "vmoc_measles_slides.jsonl")
    with open(jsonl_path, "w", encoding="utf-8") as jf:
        for item in manifest:
            rep_obj = build_report_json(item)
            corpus.append(rep_obj)

            out_fp = os.path.join(REPORTS_JSON_DIR, f"{item['report_id']}.json")
            with open(out_fp, "w", encoding="utf-8") as rf:
                json.dump(rep_obj, rf, indent=2, ensure_ascii=False)

            for sl in rep_obj["slides"]:
                total_slides += 1
                total_sections += len(sl["narrative_sections"])
                flat_slide = {
                    "report_id": rep_obj["report_id"],
                    "report_date": rep_obj["report_date"],
                    "source_platform": rep_obj["source_platform"],
                    "report_title": rep_obj["title"],
                    "source_url": rep_obj["source_url"],
                    **sl,
                }
                jf.write(json.dumps(flat_slide, ensure_ascii=False) + "\n")

    corpus_path = os.path.join(JSON_DIR, "vmoc_measles_text_corpus.json")
    with open(corpus_path, "w", encoding="utf-8") as cf:
        json.dump(corpus, cf, indent=2, ensure_ascii=False)

    print(f"Extracted unstructured narrative JSONs for {len(corpus)} reports ({total_slides} slides, {total_sections} narrative sections):")
    print(f"  Per-report JSONs : data/json/reports/<report_id>.json ({len(corpus)} files)")
    print(f"  Combined corpus  : data/json/vmoc_measles_text_corpus.json ({os.path.getsize(corpus_path)/1e6:.2f} MB)")
    print(f"  Slide-level JSONL: data/json/vmoc_measles_slides.jsonl ({os.path.getsize(jsonl_path)/1e6:.2f} MB)")


if __name__ == "__main__":
    main()
