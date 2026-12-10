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


if __name__ == "__main__":
    main()
