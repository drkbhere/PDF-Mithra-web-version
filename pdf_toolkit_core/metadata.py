"""PDF metadata extraction, DOI detection, and BibTeX fetching."""

import json
import re
from datetime import datetime
from urllib.error import URLError
from urllib.request import Request, urlopen

import fitz

DOI_RE = re.compile(r"\b(10\.\d{4,}/[^\s\"<>\]\[\)\(,]+)", re.IGNORECASE)


def extract_metadata(doc: fitz.Document) -> dict:
    """Return a normalised metadata dict from the PDF."""
    meta = doc.metadata or {}
    creation = meta.get("creationDate") or ""
    year = creation[2:6] if len(creation) >= 6 and creation[2:6].isdigit() else ""
    return {
        "title":    meta.get("title")    or meta.get("Title")    or "",
        "author":   meta.get("author")   or meta.get("Author")   or "",
        "subject":  meta.get("subject")  or meta.get("Subject")  or "",
        "keywords": meta.get("keywords") or meta.get("Keywords") or "",
        "year":     year or str(datetime.now().year),
        "pages":    doc.page_count,
    }


def extract_doi(doc: fitz.Document) -> str | None:
    """Find the first DOI in PDF metadata, then first 3 + last page."""
    meta = doc.metadata or {}
    for val in meta.values():
        if val:
            m = DOI_RE.search(str(val))
            if m:
                return m.group(1).rstrip(".,)")

    pages_to_scan = list(range(min(3, doc.page_count)))
    if doc.page_count > 3:
        pages_to_scan.append(doc.page_count - 1)

    for idx in set(pages_to_scan):
        m = DOI_RE.search(doc[idx].get_text())
        if m:
            return m.group(1).rstrip(".,)")
    return None


def fetch_bibtex(doi: str) -> str:
    """Fetch a BibTeX entry from CrossRef for the given DOI."""
    url = f"https://api.crossref.org/works/{doi}/transform/application/x-bibtex"
    req = Request(url, headers={"User-Agent": "Pdf-Mithra/1.0"})
    try:
        with urlopen(req, timeout=10) as resp:
            return resp.read().decode("utf-8")
    except URLError as exc:
        raise RuntimeError(f"Could not fetch BibTeX for {doi}: {exc}") from exc
