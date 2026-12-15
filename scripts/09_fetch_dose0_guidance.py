"""
09_fetch_dose0_guidance.py

Convert the "States with active outbreaks and Zero Dose recommendations" Word document's
summary table into JSON: one record per state with the table text and its hyperlinks.

Input : the live Google Doc (downloaded as .docx into raw/dose0_guidance), or --docx path.
        If the download fails, falls back to the newest .docx already in raw/dose0_guidance.
Output: data/json/dose0_guidance/dose0_summary_table.json

Each state has a primary link (on the state name -> guidance_url) and sometimes a second link
in the "When to offer" cell (supporting_url). The Google Doc must be shared "anyone with the link".

Usage
  python scripts/09_fetch_dose0_guidance.py
  python scripts/09_fetch_dose0_guidance.py --docx path/to/file.docx
  python scripts/09_fetch_dose0_guidance.py --offline     # skip download, use local file
"""

import argparse
import glob
import json
import os
import re
import sys
import urllib.request
import zipfile
import xml.etree.ElementTree as ET

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DIR = os.path.join(REPO_ROOT, "raw", "dose0_guidance")
OUT_JSON = os.path.join(REPO_ROOT, "data", "json", "dose0_guidance", "dose0_summary_table.json")

GDOC_ID = "1O25wpOE7T4QTIH2tlSBKQ-7YB9UmXoLd"
GDOC_EXPORT = f"https://docs.google.com/document/d/{GDOC_ID}/export?format=docx"
DOWNLOADED = os.path.join(SRC_DIR, "dose0_guidance_google_doc.docx")

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def fix_chars(s):
    """Restore curly apostrophes / en-dashes that were lost as U+FFFD."""
    s = re.sub(r"(?<=\d)\ufffd(?=\d)", "\u2013", s)
    return s.replace("\ufffd", "\u2019")


def text_of(el):
    return fix_chars("".join(t.text or "" for t in el.iter(W + "t"))).strip()


def parse_summary_table(path):
    z = zipfile.ZipFile(path)
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("word/_rels/document.xml.rels"))}
    body = ET.fromstring(z.read("word/document.xml")).find(W + "body")

    def first_link(cell):
        for h in cell.iter(W + "hyperlink"):
            url = rels.get(h.get(R + "id"))
            if url:
                return url, text_of(h)
        return None, None

    for tbl in body.iter(W + "tbl"):
        rows = list(tbl.iter(W + "tr"))
        if [text_of(tc) for tc in rows[0].findall(W + "tc")][:1] != ["State"]:
            continue
        out = []
        for tr in rows[1:]:
            tcs = tr.findall(W + "tc")
            g_url, g_txt = first_link(tcs[0])
            s_url, s_txt = first_link(tcs[2])
            if not text_of(tcs[1]) and not text_of(tcs[2]) and not g_url and not s_url:
                continue  # row is empty apart from the state name
            out.append({
                "state": text_of(tcs[0]),
                "guidance_level": text_of(tcs[1]),
                "when_to_offer_dose_zero": text_of(tcs[2]),
                "guidance_url": g_url, "guidance_link_text": g_txt,
                "supporting_url": s_url, "supporting_link_text": s_txt,
            })
        return out
    sys.exit("Summary table (first column 'State') not found in the document")


def download_gdoc():
    """Download the live Google Doc as .docx. Returns the path, or None on failure."""
    try:
        req = urllib.request.Request(GDOC_EXPORT, headers={"User-Agent": "vmoc-measles-sync"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
        if not data.startswith(b"PK"):  # a login/HTML page instead of a docx
            raise ValueError("response is not a .docx (is the doc still link-shared?)")
        os.makedirs(SRC_DIR, exist_ok=True)
        with open(DOWNLOADED, "wb") as fh:
            fh.write(data)
        return DOWNLOADED
    except Exception as e:
        print(f"WARNING: Google Doc download failed ({e}); using local file", file=sys.stderr)
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--docx", help="source Word file (default: newest .docx in raw/dose0_guidance)")
    ap.add_argument("--offline", action="store_true", help="do not download the Google Doc")
    args = ap.parse_args()

    src = args.docx or (None if args.offline else download_gdoc())
    if not src:
        files = [f for f in glob.glob(os.path.join(SRC_DIR, "*.docx")) if not os.path.basename(f).startswith("~$")]
        if not files:
            sys.exit(f"No .docx found in {SRC_DIR}")
        src = max(files, key=os.path.getmtime)

    states = parse_summary_table(src)
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as fh:
        json.dump({"source_file": os.path.basename(src), "n_states": len(states), "states": states},
                  fh, indent=2, ensure_ascii=False)
    print(f"{len(states)} states -> {os.path.relpath(OUT_JSON, REPO_ROOT)}")


if __name__ == "__main__":
    main()
