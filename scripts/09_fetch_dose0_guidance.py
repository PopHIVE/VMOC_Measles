"""
09_fetch_dose0_guidance.py

Convert the "States with active outbreaks and Zero Dose recommendations" Word document's
summary table into JSON: one record per state with the table text and its hyperlinks.

Input : the live Google Doc, ID from env DOSE0_GDOC_ID (downloaded as .docx into raw/dose0_guidance), or --docx path.
        If the download fails, falls back to the newest .docx already in raw/dose0_guidance.
Output: data/json/dose0_guidance/dose0_summary_table.json

Each state has a primary link (on the state name -> guidance_url) and sometimes more links in the
"When to offer" cell. supporting_url is the first of those; supporting_links lists all of them, and
when_to_offer_dose_zero_md is the cell text with the links inline as markdown. The Google Doc must be shared "anyone with the link".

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

# The Google Doc ID is kept out of the repo: set DOSE0_GDOC_ID (a GitHub Actions secret in CI,
# an environment variable locally). Accepts the bare ID or the full doc URL.
_raw_id = os.environ.get("DOSE0_GDOC_ID", "").strip()
_m = re.search(r"/document/d/([\w-]+)", _raw_id)
GDOC_ID = _m.group(1) if _m else _raw_id
# The doc has several tabs; only the "PRODUCTION COPY" tab (the first tab, id t.0) is published.
# The other tab ("Working copy") is where edits are drafted and must not be used.
GDOC_TAB = os.environ.get("DOSE0_GDOC_TAB", "t.0").strip()
GDOC_EXPORT = f"https://docs.google.com/document/d/{GDOC_ID}/export?format=docx&tab={GDOC_TAB}"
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

    def links(cell):
        """All hyperlinks in a cell, in order: [{"text", "url"}]."""
        out = []
        for h in cell.iter(W + "hyperlink"):
            url = rels.get(h.get(R + "id"))
            if url:
                out.append({"text": text_of(h), "url": url})
        return out

    def text_md(cell):
        """Cell text with hyperlinks rendered inline as markdown [text](url)."""
        parts = []
        for p in cell.iter(W + "p"):
            buf = []
            for child in p:
                if child.tag == W + "hyperlink":
                    url = rels.get(child.get(R + "id"))
                    t = text_of(child)
                    buf.append(f"[{t}]({url})" if url and t else t)
                else:
                    buf.append(fix_chars("".join(t.text or "" for t in child.iter(W + "t"))))
            line = "".join(buf).strip()
            if line:
                parts.append(line)
        return "\n".join(parts)

    for tbl in body.iter(W + "tbl"):
        rows = list(tbl.iter(W + "tr"))
        if [text_of(tc) for tc in rows[0].findall(W + "tc")][:1] != ["State"]:
            continue
        out = []
        for tr in rows[1:]:
            tcs = tr.findall(W + "tc")
            g_links = links(tcs[0]) + links(tcs[1])
            s_links = links(tcs[2])
            g_url = g_links[0]["url"] if g_links else None
            g_txt = g_links[0]["text"] if g_links else None
            s_url = s_links[0]["url"] if s_links else None
            s_txt = s_links[0]["text"] if s_links else None
            if not text_of(tcs[1]) and not text_of(tcs[2]) and not g_links and not s_links:
                continue  # row is empty apart from the state name
            out.append({
                "state": text_of(tcs[0]),
                "guidance_level": text_of(tcs[1]),
                "when_to_offer_dose_zero": text_of(tcs[2]),
                "when_to_offer_dose_zero_md": text_md(tcs[2]),
                "guidance_url": g_url, "guidance_link_text": g_txt,
                "supporting_url": s_url, "supporting_link_text": s_txt,
                "guidance_links": g_links,
                "supporting_links": s_links,
            })
        return out
    sys.exit("Summary table (first column 'State') not found in the document")


def download_gdoc():
    """Download the live Google Doc as .docx. Returns the path, or None on failure."""
    if not GDOC_ID:
        print("WARNING: DOSE0_GDOC_ID not set; using local file", file=sys.stderr)
        return None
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
        print(f"WARNING: Google Doc download failed ({type(e).__name__}); using local file", file=sys.stderr)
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
