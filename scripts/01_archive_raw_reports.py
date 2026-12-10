"""
01_archive_raw_reports.py

Archives all 77 Yale School of Public Health Virtual Medical Operations Center (VMoC)
Measles Special Reports (March 4, 2025 – December 6, 2026) into `raw/`:
  - 1 native PDF downloaded from the SpeakerDeck VMoC Briefs collection (2026-12-06)
  - 76 archival PDFs compiled at full 2048px slide resolution from SlideShare
    (where native PDF download is login-gated, while 2048px slide images and
    full slide-by-slide transcripts are publicly served), alongside raw verbatim
    transcript + JSON-LD metadata files in `raw/slideshare_transcripts/`.
  - Master manifest files (`raw/manifest.csv` and `raw/manifest.json`) with SHA-256
    checksums, slide counts, source URLs, and publication dates.
  - Reference catalog (`raw/other_vmoc_presentations_catalog.csv`) of the 53
    historical non-measles VMoC presentations on the YSPH VMoC SlideShare profile.
"""

import csv
import hashlib
import io
import json
import os
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import fitz  # PyMuPDF
import requests
from PIL import Image

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(REPO_ROOT, "raw")
RAW_TRANSCRIPTS_DIR = os.path.join(RAW_DIR, "slideshare_transcripts")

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


def extract_report_date(r: dict) -> str:
    title = r["name"]
    m = re.search(r"(?<!\d)(\d{1,2})\s*-\s*(\d{1,2})\s*[-\s]\s*(202[56])(?!\d)", title)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = re.search(
        r"(?<!\d)(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(202[56])",
        title,
        re.I,
    )
    if m:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    s1 = r["transcript"][:2500]
    m = re.search(r"(?<!\d)(\d{1,2})/(\d{1,2})/(202[56])(?!\d)", s1)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    raise ValueError(f"Could not determine report_date for {title}")


def slugify_scope(title: str) -> str:
    tl = title.lower()
    if "west tx" in tl or "west texas" in tl:
        return "vmoc-measles-west-tx"
    if "southwest" in tl:
        return "vmoc-measles-southwest-us"
    return "vmoc-measles-americas"


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_and_encode_jpeg(session: requests.Session, url: str, retries: int = 4) -> tuple[tuple[int, int], bytes]:
    last_err = None
    for attempt in range(retries):
        try:
            resp = session.get(url, timeout=25)
            resp.raise_for_status()
            im = Image.open(io.BytesIO(resp.content)).convert("RGB")
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=72, optimize=True)
            return im.size, buf.getvalue()
        except Exception as e:
            last_err = e
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Failed downloading {url}: {last_err}")


def compile_slideshare_pdf(rep: dict, out_pdf_path: str, session: requests.Session) -> None:
    urls = rep["hiResUrls"]
    results = [None] * len(urls)

    with ThreadPoolExecutor(max_workers=12) as ex:
        fut_map = {ex.submit(fetch_and_encode_jpeg, session, u): idx for idx, u in enumerate(urls)}
        for fut in as_completed(fut_map):
            idx = fut_map[fut]
            results[idx] = fut.result()

    pdf = fitz.open()
    for (w, h), jpg_bytes in results:
        pw = 960.0
        ph = pw * (h / w)
        page = pdf.new_page(width=pw, height=ph)
        page.insert_image(fitz.Rect(0, 0, pw, ph), stream=jpg_bytes)

    tmp_path = out_pdf_path + ".tmp"
    pdf.save(tmp_path, garbage=4, deflate=True)
    pdf.close()
    os.replace(tmp_path, out_pdf_path)


def clean_slideshare_transcript(raw_text: str) -> str:
    t = re.split(r"\nAboutSupportTermsPrivacy", raw_text)[0]
    t = re.sub(r"(?:\n+× Close Ad)+\s*$", "", t)
    return t.strip()


def main():
    scratch_dir = sys.argv[1]
    speakerdeck_src_pdf = sys.argv[2]

    os.makedirs(RAW_DIR, exist_ok=True)
    os.makedirs(RAW_TRANSCRIPTS_DIR, exist_ok=True)

    with open(os.path.join(scratch_dir, "slideshare_76_measles.json"), encoding="utf-8") as f:
        ss_reports = json.load(f)
    with open(os.path.join(scratch_dir, "slideshare_53_non_measles_inventory.json"), encoding="utf-8") as f:
        other_inv = json.load(f)

    manifest = []

    # 1. Archive SpeakerDeck native PDF (2026-12-06)
    sd_filename = "2026-12-06_speakerdeck_ac9ce4975475_vmoc-measles-americas.pdf"
    sd_dest = os.path.join(RAW_DIR, sd_filename)
    if not os.path.exists(sd_dest):
        shutil.copy2(speakerdeck_src_pdf, sd_dest)

    sd_doc = fitz.open(sd_dest)
    sd_slides = len(sd_doc)
    sd_doc.close()

    manifest.append({
        "report_id": "2026-12-06_speakerdeck_ac9ce4975475",
        "report_date": "2026-12-06",
        "published_utc": "2026-12-07 00:00:00 UTC",
        "source_platform": "speakerdeck",
        "source_id": "ac9ce4975475402b8287b0dccc6ecac0",
        "title": "YSPH VMOC Special Repot - Measles in the Americas 2025-2026  - 6  DEC 2026",
        "source_url": "https://speakerdeck.com/ysph_vmoc/ysph-vmoc-special-report-measles-in-the-americas-6-dec-2026-final",
        "collection_url": "https://speakerdeck.com/ysph_vmoc/collections/yale-school-of-public-health-virtual-medical-operations-center-briefs",
        "direct_asset_url": "https://files.speakerdeck.com/presentations/ac9ce4975475402b8287b0dccc6ecac0/YSPH_VMOC_Special_Report__-_Measles_in_the_Americas__-_6_DEC_2026_FINAL.pdf",
        "slide_count": sd_slides,
        "pdf_filename": sd_filename,
        "transcript_filename": "",
        "file_size_bytes": os.path.getsize(sd_dest),
        "sha256": sha256_file(sd_dest),
        "archive_method": "native_pdf_download",
    })
    print(f"[1/77] Archived SpeakerDeck PDF: {sd_filename} ({sd_slides} slides)")

    # 2. Archive all 76 SlideShare Measles Special Reports
    session = requests.Session()
    adapter = requests.adapters.HTTPAdapter(pool_connections=20, pool_maxsize=20)
    session.mount("https://", adapter)

    t_start = time.time()
    for idx, rep in enumerate(ss_reports, 2):
        rdate = extract_report_date(rep)
        sid = rep["id"]
        slug = slugify_scope(rep["name"])
        report_id = f"{rdate}_slideshare_{sid}"
        pdf_filename = f"{report_id}_{slug}.pdf"
        pdf_dest = os.path.join(RAW_DIR, pdf_filename)
        tr_filename = f"slideshare_transcripts/{report_id}.json"
        tr_dest = os.path.join(RAW_TRANSCRIPTS_DIR, f"{report_id}.json")

        # Save raw SlideShare transcript + metadata JSON
        tr_payload = {
            "report_id": report_id,
            "report_date": rdate,
            "source_platform": "slideshare",
            "slideshare_id": sid,
            "title": rep["name"],
            "description": rep.get("description"),
            "date_published_utc": rep.get("datePublished"),
            "date_modified_utc": rep.get("dateModified"),
            "source_url": rep["url"],
            "slide_count": rep["slideCount"],
            "views_at_archive": rep.get("views"),
            "slide_image_urls_2048": rep["hiResUrls"],
            "raw_transcript": clean_slideshare_transcript(rep["transcript"]),
        }
        with open(tr_dest, "w", encoding="utf-8") as f:
            json.dump(tr_payload, f, indent=2, ensure_ascii=False)

        if not os.path.exists(pdf_dest) or os.path.getsize(pdf_dest) < 50_000:
            compile_slideshare_pdf(rep, pdf_dest, session)

        fsize = os.path.getsize(pdf_dest)
        manifest.append({
            "report_id": report_id,
            "report_date": rdate,
            "published_utc": rep.get("datePublished") or "",
            "source_platform": "slideshare",
            "source_id": sid,
            "title": rep["name"],
            "source_url": rep["url"],
            "collection_url": "https://www.slideshare.net/YALE-ESF8--VMOC/presentations",
            "direct_asset_url": rep["hiResUrls"][0] if rep["hiResUrls"] else "",
            "slide_count": rep["slideCount"],
            "pdf_filename": pdf_filename,
            "transcript_filename": tr_filename,
            "file_size_bytes": fsize,
            "sha256": sha256_file(pdf_dest),
            "archive_method": "compiled_2048px_slides_pdf_plus_raw_transcript",
        })
        if idx % 5 == 0 or idx == 77:
            elapsed = time.time() - t_start
            print(f"[{idx}/77] Archived {pdf_filename} ({rep['slideCount']} slides, {fsize/1e6:.2f} MB) [{elapsed:.1f}s]")

    # Sort manifest chronologically by report_date ascending
    manifest.sort(key=lambda x: x["report_date"])

    # Write raw/manifest.json and raw/manifest.csv
    with open(os.path.join(RAW_DIR, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    fieldnames = list(manifest[0].keys())
    with open(os.path.join(RAW_DIR, "manifest.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(manifest)

    # Write catalog of 53 historical non-measles VMoC SlideShare presentations
    with open(os.path.join(RAW_DIR, "other_vmoc_presentations_catalog.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["id", "title", "url", "expected_slides", "views"])
        w.writeheader()
        w.writerows(other_inv)

    total_bytes = sum(m["file_size_bytes"] for m in manifest)
    total_slides = sum(m["slide_count"] for m in manifest)
    print(f"\nDONE! Archived {len(manifest)} Measles reports ({total_slides} total slides, {total_bytes/1e6:.2f} MB) into {RAW_DIR}")


import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone


def parse_staging_date(filename: str) -> str:
    base = os.path.splitext(filename)[0]
    m = re.search(r"(?<!\d)(\d{1,2})\s*[-_]\s*(\d{1,2})\s*[-_]\s*(202[56])(?!\d)", base)
    if m:
        return f"{int(m.group(3)):04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    m = re.search(
        r"(?<!\d)(\d{1,2})[\s_]+(JAN|JANUARY|FEB|FEBRUARY|MAR|MARCH|APR|APRIL|MAY|JUN|JUNE|JUL|JULY|AUG|AUGUST|SEP|SEPT|SEPTEMBER|OCT|OCTOBER|NOV|NOVEMBER|DEC|DECEMBER)[\s_]+(202[56])(?!\d)",
        base,
        re.I,
    )
    if m:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    raise ValueError(f"Cannot parse report date from staging filename: {filename}")


def inspect_presentation_file(path: str) -> tuple[int, str]:
    """Returns (slide_count, published_utc_str) for a .pptx or .pdf file."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pptx":
        ns = {"dcterms": "http://purl.org/dc/terms/"}
        with zipfile.ZipFile(path) as z:
            slides = [n for n in z.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)]
            pub = ""
            if "docProps/core.xml" in z.namelist():
                root = ET.fromstring(z.read("docProps/core.xml"))
                mod = root.find("dcterms:modified", ns)
                if mod is not None and mod.text:
                    pub = mod.text.replace("T", " ").replace("Z", " UTC")
            return len(slides), pub
    elif ext == ".pdf":
        doc = fitz.open(path)
        n_slides = len(doc)
        cdate = doc.metadata.get("creationDate", "") or ""
        doc.close()
        pub = ""
        m = re.match(r"^D:(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", cdate)
        if m:
            pub = f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}:{m.group(6)} UTC"
        return n_slides, pub
    raise ValueError(f"Unsupported presentation extension: {ext}")


def ingest_email_staging() -> None:
    """
    Renames staged email presentations in `raw/email_staging/` to match the
    canonical archive scheme `<YYYY-MM-DD>_email_<sha256[:12]>_vmoc-measles-americas.<ext>`,
    moves them into `raw/`, removes empty `raw/email_staging/`, and updates
    `raw/manifest.json` and `raw/manifest.csv`.
    """
    staging_dir = os.path.join(RAW_DIR, "email_staging")
    manifest_json_path = os.path.join(RAW_DIR, "manifest.json")
    with open(manifest_json_path, encoding="utf-8") as f:
        manifest = json.load(f)

    by_id = {m["report_id"]: m for m in manifest}
    moved_count = 0

    if os.path.isdir(staging_dir):
        for fn in sorted(os.listdir(staging_dir)):
            src_path = os.path.join(staging_dir, fn)
            if not os.path.isfile(src_path):
                continue
            ext = os.path.splitext(fn)[1].lower()
            if ext not in (".pptx", ".pdf"):
                continue

            rdate = parse_staging_date(fn)
            sha = sha256_file(src_path)
            sha12 = sha[:12]
            report_id = f"{rdate}_email_{sha12}"
            dest_fn = f"{report_id}_vmoc-measles-americas{ext}"
            dest_path = os.path.join(RAW_DIR, dest_fn)

            n_slides, pub_utc = inspect_presentation_file(src_path)
            fsize = os.path.getsize(src_path)
            dt_obj = datetime.strptime(rdate, "%Y-%m-%d")
            nice_dt = f"{dt_obj.day} {dt_obj.strftime('%b').upper()} {dt_obj.year}"
            title = f"YSPH VMOC Special Report - Measles in the Americas (2025-2026) - {nice_dt}"

            shutil.move(src_path, dest_path)
            moved_count += 1
            print(f"Moved '{fn}' -> 'raw/{dest_fn}' ({n_slides} slides, {fsize/1e6:.2f} MB)")

            by_id[report_id] = {
                "report_id": report_id,
                "report_date": rdate,
                "published_utc": pub_utc,
                "source_platform": "email",
                "source_id": sha12,
                "title": title,
                "source_url": "",
                "collection_url": "",
                "direct_asset_url": fn,
                "slide_count": n_slides,
                "pdf_filename": dest_fn,
                "transcript_filename": "",
                "file_size_bytes": fsize,
                "sha256": sha,
                "archive_method": "native_pptx_email_archive" if ext == ".pptx" else "native_pdf_email_archive",
            }

    # Also ensure any `*_email_*_vmoc-measles-americas.*` already moved into `raw/` are registered in manifest
    for fn in sorted(os.listdir(RAW_DIR)):
        m_em = re.match(r"^((\d{4}-\d{2}-\d{2})_email_([0-9a-f]{12}))_vmoc-measles-americas\.(pptx|pdf)$", fn)
        if not m_em:
            continue
        report_id, rdate, sha12, ext_no_dot = m_em.groups()
        if report_id in by_id:
            continue
        full_p = os.path.join(RAW_DIR, fn)
        n_slides, pub_utc = inspect_presentation_file(full_p)
        fsize = os.path.getsize(full_p)
        sha = sha256_file(full_p)
        dt_obj = datetime.strptime(rdate, "%Y-%m-%d")
        nice_dt = f"{dt_obj.day} {dt_obj.strftime('%b').upper()} {dt_obj.year}"
        by_id[report_id] = {
            "report_id": report_id,
            "report_date": rdate,
            "published_utc": pub_utc,
            "source_platform": "email",
            "source_id": sha12,
            "title": f"YSPH VMOC Special Report - Measles in the Americas (2025-2026) - {nice_dt}",
            "source_url": "",
            "collection_url": "",
            "direct_asset_url": fn,
            "slide_count": n_slides,
            "pdf_filename": fn,
            "transcript_filename": "",
            "file_size_bytes": fsize,
            "sha256": sha,
            "archive_method": "native_pptx_email_archive" if ext_no_dot == "pptx" else "native_pdf_email_archive",
        }

    updated_manifest = sorted(by_id.values(), key=lambda x: (x["report_date"], x["report_id"]))
    with open(manifest_json_path, "w", encoding="utf-8") as f:
        json.dump(updated_manifest, f, indent=2, ensure_ascii=False)

    fieldnames = list(updated_manifest[0].keys())
    with open(os.path.join(RAW_DIR, "manifest.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(updated_manifest)

    if os.path.isdir(staging_dir) and not os.listdir(staging_dir):
        try:
            os.chmod(staging_dir, 0o777)
            os.rmdir(staging_dir)
            print("Removed empty raw/email_staging/ directory.")
        except OSError as e:
            print(f"Note: could not rmdir {staging_dir} ({e}); empty directory.")

    total_slides = sum(m["slide_count"] for m in updated_manifest)
    total_bytes = sum(m["file_size_bytes"] for m in updated_manifest)
    print(f"Manifest updated: {len(updated_manifest)} total reports ({moved_count} newly moved from email_staging), {total_slides:,d} total slides, {total_bytes/1e6:.2f} MB.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--ingest-staging":
        ingest_email_staging()
    else:
        main()
