#!/usr/bin/env python3
"""Pdf-Mithra — FastAPI backend.

Self-contained: all extraction, colour-mapping, section detection, and
format helpers live here so the web layer has zero dependency on the
desktop src/ folder.
"""

import base64
import csv
import hashlib
import io
import json
import math
import re
import statistics
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

# ─── Annotation type codes ────────────────────────────────────────────────────
HIGHLIGHT  = 8
UNDERLINE  = 9
SQUIGGLY   = 10
STRIKEOUT  = 11
STICKY_NOTE = 0
FREE_TEXT  = 2

ANNOT_LABELS = {
    HIGHLIGHT:   "Highlight",
    UNDERLINE:   "Underline",
    SQUIGGLY:    "Squiggly",
    STRIKEOUT:   "Strikeout",
    STICKY_NOTE: "Comment",
    FREE_TEXT:   "Comment",
}

# ─── Colour constants ─────────────────────────────────────────────────────────
COLOR_MAP: dict[str, tuple[float, float, float]] = {
    "Yellow": (1.0, 1.0, 0.0),
    "Green":  (0.0, 1.0, 0.0),
    "Blue":   (0.0, 0.0, 1.0),
    "Pink":   (1.0, 0.0, 1.0),
    "Orange": (1.0, 0.65, 0.0),
    "Purple": (0.5, 0.0, 0.5),
    "Red":    (1.0, 0.0, 0.0),
}

COLOR_HEX: dict[str, str] = {
    "Yellow":  "#FFD700",
    "Green":   "#34C759",
    "Blue":    "#007AFF",
    "Pink":    "#FF2D55",
    "Orange":  "#FF9500",
    "Purple":  "#AF52DE",
    "Red":     "#FF3B30",
    "Unknown": "#8E8E93",
}

MEANING_PRESETS: dict[str, dict[str, str]] = {
    "Academic Reading": {
        "Yellow": "Key Argument",
        "Green":  "Evidence",
        "Blue":   "Definition",
        "Pink":   "Interesting",
        "Orange": "Method",
        "Purple": "Theory",
        "Red":    "Disagree",
    },
    "Book Notes": {
        "Yellow": "Key Insight",
        "Green":  "Actionable",
        "Blue":   "Quote",
        "Pink":   "Inspiring",
        "Orange": "Story/Example",
        "Purple": "Concept",
        "Red":    "Warning",
    },
    "Code Review": {
        "Yellow": "TODO",
        "Green":  "Good Practice",
        "Blue":   "Documentation",
        "Pink":   "Refactor",
        "Orange": "Performance",
        "Purple": "Security",
        "Red":    "Bug",
    },
}

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB

DOI_RE = re.compile(r"\b(10\.\d{4,}/[^\s\"<>\]\[\)\(,]+)", re.IGNORECASE)

# ─── Unified stats (visits + unique visitors + PDFs processed) ────────────────
_STATS_FILE  = Path(__file__).parent / "stats.json"
_stats_lock  = threading.Lock()


def _load_stats() -> dict:
    try:
        if _STATS_FILE.exists():
            return json.loads(_STATS_FILE.read_text())
    except Exception:
        pass
    # Migrate legacy usage_count.txt if present
    legacy = Path(__file__).parent / "usage_count.txt"
    pdfs = 0
    if legacy.exists():
        try:
            pdfs = int(legacy.read_text().strip())
        except ValueError:
            pass
    return {"pdfs_processed": pdfs, "visits": 0, "unique_visitors": 0, "visitor_hashes": []}


def _save_stats(stats: dict) -> None:
    _STATS_FILE.write_text(json.dumps(stats))


def _increment_pdfs() -> None:
    with _stats_lock:
        s = _load_stats()
        s["pdfs_processed"] = s.get("pdfs_processed", 0) + 1
        _save_stats(s)


def _record_visit(ip: str, ua: str = "") -> None:
    h = hashlib.sha256(f"{ip}:{ua[:120]}".encode()).hexdigest()[:14]
    with _stats_lock:
        s = _load_stats()
        s["visits"] = s.get("visits", 0) + 1
        hashes: set[str] = set(s.get("visitor_hashes", []))
        hashes.add(h)
        s["visitor_hashes"] = list(hashes)
        s["unique_visitors"] = len(hashes)
        _save_stats(s)


def _read_stats() -> dict:
    s = _load_stats()
    return {
        "pdfs_processed":  s.get("pdfs_processed", 0),
        "visits":          s.get("visits", 0),
        "unique_visitors": s.get("unique_visitors", 0),
    }

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"

# ─── Colour helpers ───────────────────────────────────────────────────────────

def _color_distance(c1: tuple, c2: tuple) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(c1, c2)))


def rgb_to_color_name(rgb: tuple | None) -> str:
    if rgb is None:
        return "Unknown"
    best_name, best_dist = "Unknown", float("inf")
    for name, ref in COLOR_MAP.items():
        d = _color_distance(rgb, ref)
        if d < best_dist:
            best_name, best_dist = name, d
    return best_name if best_dist < 0.6 else "Unknown"


# ─── Section detection ────────────────────────────────────────────────────────

def _detect_sections(doc) -> list[tuple[int, float, str]]:
    """Return [(page_num, y0, heading_text), …] sorted by page+position."""
    all_sizes: list[float] = []
    spans_data: list[dict] = []

    for page_num, page in enumerate(doc, start=1):
        blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
        for block in blocks:
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    size  = span.get("size", 0)
                    flags = span.get("flags", 0)
                    text  = span.get("text", "").strip()
                    if text and size > 0:
                        all_sizes.append(size)
                        spans_data.append({
                            "page":  page_num,
                            "y0":    span.get("origin", (0, 0))[1],
                            "size":  size,
                            "flags": flags,
                            "text":  text,
                        })

    if not all_sizes:
        return []

    median_size = statistics.median(all_sizes)
    threshold   = median_size * 1.15  # 15 % larger than body text

    sections: list[tuple[int, float, str]] = []
    for b in spans_data:
        is_large = b["size"] >= threshold
        is_bold  = bool(b["flags"] & 16)
        if (is_large or is_bold) and len(b["text"]) > 2:
            sections.append((b["page"], b["y0"], b["text"][:80]))

    # Deduplicate consecutive identical headings
    unique: list[tuple[int, float, str]] = []
    prev_text = None
    for s in sections:
        if s[2] != prev_text:
            unique.append(s)
            prev_text = s[2]

    return unique


def _assign_sections(
    annotations: list[dict],
    sections: list[tuple[int, float, str]],
) -> list[dict]:
    """Mutates each annotation dict in-place, adding a 'section' key."""
    if not sections:
        for a in annotations:
            a["section"] = None
        return annotations

    for a in annotations:
        page = a["page"]
        y0   = a.get("_y0", 0)
        current_section = None
        for s_page, s_y0, s_text in sections:
            if s_page < page or (s_page == page and s_y0 <= y0):
                current_section = s_text
            elif s_page > page:
                break
        a["section"] = current_section

    return annotations


# ─── Core extraction ──────────────────────────────────────────────────────────

def _extract_annotations_from_doc(doc) -> list[dict]:
    annotations: list[dict] = []

    for page_num, page in enumerate(doc, start=1):
        for annot in page.annots() or []:
            annot_type = annot.type[0]
            if annot_type not in ANNOT_LABELS:
                continue

            label = ANNOT_LABELS[annot_type]
            text  = ""

            colors   = annot.colors or {}
            raw_rgb  = colors.get("stroke") or colors.get("fill")
            color_name = rgb_to_color_name(tuple(raw_rgb) if raw_rgb else None)

            rect = annot.rect
            y0   = rect.y0 if rect else 0

            if annot_type == HIGHLIGHT:
                quads = annot.vertices
                if quads:
                    quad_count = len(quads) // 4
                    for i in range(quad_count):
                        quad = fitz.Quad(quads[i * 4 : i * 4 + 4])
                        text += page.get_text("text", clip=quad.rect).strip() + " "
                    text = text.strip()
                comment = annot.info.get("content", "").strip()
                if comment:
                    text = (f"{text}\n> Note: {comment}" if text else comment)

            elif annot_type in (UNDERLINE, SQUIGGLY, STRIKEOUT):
                quads = annot.vertices
                if quads:
                    quad_count = len(quads) // 4
                    for i in range(quad_count):
                        quad = fitz.Quad(quads[i * 4 : i * 4 + 4])
                        text += page.get_text("text", clip=quad.rect).strip() + " "
                    text = text.strip()

            else:  # Sticky note / free-text
                text = annot.info.get("content", "").strip()

            if not text:
                continue

            annotations.append({
                "page":    page_num,
                "type":    label,
                "text":    text,
                "color":   color_name,
                "section": None,
                "_y0":     y0,   # stripped before returning to client
            })

    return annotations


def _extract_metadata(doc) -> dict:
    meta = doc.metadata or {}
    return {
        "title":  meta.get("title")  or meta.get("Title")  or "",
        "author": meta.get("author") or meta.get("Author") or "",
        "pages":  doc.page_count,
    }


def _extract_word_counts(doc, annotations: list[dict]) -> dict:
    total_words = 0
    for page in doc:
        total_words += len(page.get_text("words"))

    highlighted = sum(
        len(a["text"].split())
        for a in annotations
        if a["type"] == "Highlight"
    )
    pct = round(highlighted / total_words * 100, 1) if total_words else 0
    return {"total": total_words, "highlighted": highlighted, "percentage": pct}


def _extract_doi(doc) -> str | None:
    """Find first DOI in PDF metadata or first 3 + last page."""
    meta = doc.metadata or {}
    for val in meta.values():
        if val:
            m = DOI_RE.search(str(val))
            if m:
                return m.group(1).rstrip(".,)")

    pages_to_scan = list(range(min(3, doc.page_count)))
    if doc.page_count > 3:
        pages_to_scan.append(doc.page_count - 1)

    for idx in pages_to_scan:
        text = doc[idx].get_text()
        m = DOI_RE.search(text)
        if m:
            return m.group(1).rstrip(".,)")

    return None


# ─── Format functions ─────────────────────────────────────────────────────────

def _h(s: str) -> str:
    """HTML-escape a string."""
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def format_markdown(
    annotations: list[dict],
    color_meanings: dict[str, str] | None = None,
) -> str:
    if not annotations:
        return ""

    cm = color_meanings or {}
    buckets: dict[str, dict] = {}
    bucket_order: list[str] = []

    for a in sorted(annotations, key=lambda x: x["page"]):
        if a["type"] == "Highlight":
            key     = a["color"]
            meaning = cm.get(a["color"], "")
            display = f"{a['color']} Highlights" + (f" ({meaning})" if meaning else "")
        else:
            key     = a["type"]
            display = f"{a['type']}s"

        if key not in buckets:
            buckets[key] = {"display": display, "items": []}
            bucket_order.append(key)
        buckets[key]["items"].append(a)

    lines: list[str] = []
    for key in bucket_order:
        bucket = buckets[key]
        items  = bucket["items"]
        lines.append(f"## {bucket['display']} ({len(items)})")
        lines.append("")
        for a in items:
            sec = f" *[{a['section']}]*" if a.get("section") else ""
            lines.append(f'- **[Page {a["page"]}]**{sec}: "{a["text"]}"')
        lines.append("")

    return "\n".join(lines)


def format_markdown_with_metadata(
    annotations: list[dict],
    metadata: dict,
    word_counts: dict,
    color_meanings: dict[str, str] | None = None,
) -> str:
    lines: list[str] = []
    if metadata.get("title"):
        lines.append(f"# {metadata['title']}")
    if metadata.get("author"):
        lines.append(f"*by {metadata['author']}*")
    lines.append("")
    lines.append(
        f"**Pages:** {metadata.get('pages', '?')}  "
        f"**Annotations:** {len(annotations)}  "
        f"**Word Coverage:** {word_counts.get('percentage', 0)}%"
    )
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(format_markdown(annotations, color_meanings))
    return "\n".join(lines)


def format_obsidian(
    annotations: list[dict],
    color_meanings: dict[str, str] | None = None,
) -> str:
    if not annotations:
        return ""
    cm    = color_meanings or {}
    lines: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        color   = a.get("color", "Unknown")
        meaning = cm.get(color, "")
        callout = (meaning.lower().replace(" ", "-") if meaning else color.lower())
        sec     = f"\n> **Section:** {a['section']}" if a.get("section") else ""
        lines.append(f"> [!{callout}]+ {a['type']} — Page {a['page']}{sec}")
        lines.append(f'> "{a["text"]}"')
        lines.append("")
    return "\n".join(lines)


def format_csv(annotations: list[dict]) -> str:
    out    = io.StringIO()
    writer = csv.DictWriter(
        out,
        fieldnames=["page", "type", "color", "section", "text"],
    )
    writer.writeheader()
    for a in sorted(annotations, key=lambda x: x["page"]):
        writer.writerow({
            "page":    a["page"],
            "type":    a["type"],
            "color":   a.get("color", ""),
            "section": a.get("section") or "",
            "text":    a["text"],
        })
    return out.getvalue()


def format_markdown_table(annotations: list[dict]) -> str:
    lines = ["| Page | Type | Color | Section | Text |", "|---|---|---|---|---|"]
    for a in sorted(annotations, key=lambda x: x["page"]):
        text    = a["text"].replace("|", "\\|").replace("\n", " ")
        section = (a.get("section") or "").replace("|", "\\|")
        lines.append(
            f'| {a["page"]} | {a["type"]} | {a.get("color", "")} | {section} | {text} |'
        )
    return "\n".join(lines)


def format_html(
    annotations: list[dict],
    metadata: dict | None = None,
    word_counts: dict | None = None,
    color_meanings: dict[str, str] | None = None,
) -> str:
    metadata     = metadata    or {}
    word_counts  = word_counts or {}
    cm           = color_meanings or {}
    title        = _h(metadata.get("title") or "PDF Annotations")
    author       = _h(metadata.get("author") or "")
    pages        = metadata.get("pages", "?")
    total        = len(annotations)
    coverage     = word_counts.get("percentage", 0)

    color_css = "\n".join(
        f"  --color-{k.lower()}: {v};" for k, v in COLOR_HEX.items()
    )

    cards_html: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        color   = a.get("color", "Unknown")
        meaning = cm.get(color, "")
        section = a.get("section") or ""
        hex_col = COLOR_HEX.get(color, "#8E8E93")
        sec_html  = f'<span class="card-section">§ {_h(section)}</span>' if section else ""
        mean_html = f'<span class="card-meaning">{_h(meaning)}</span>'   if meaning else ""
        cards_html.append(
            f'<div class="card" data-color="{_h(color)}" '
            f'data-type="{_h(a["type"])}" data-section="{_h(section)}">'
            f'<div class="card-header" style="border-left-color:{hex_col}">'
            f'<span class="color-dot" style="background:{hex_col}" title="{_h(color)}"></span>'
            f'<span class="card-type">{_h(a["type"])}</span>'
            f'{mean_html}'
            f'<span class="card-page">Page {a["page"]}</span>'
            f'{sec_html}'
            f'</div>'
            f'<div class="card-body">{_h(a["text"])}</div>'
            f'</div>'
        )

    colors_in_use = sorted(set(a.get("color", "Unknown") for a in annotations))
    types_in_use  = sorted(set(a["type"] for a in annotations))

    color_pills = "".join(
        f'<button class="pill" data-filter="color" data-value="{c}" '
        f'style="--pill-color:{COLOR_HEX.get(c, "#8E8E93")}">'
        f'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;'
        f'background:{COLOR_HEX.get(c,"#8E8E93")};margin-right:5px"></span>{c}</button>'
        for c in colors_in_use
    )
    type_pills = "".join(
        f'<button class="pill" data-filter="type" data-value="{t}">{t}</button>'
        for t in types_in_use
    )

    cards = "\n".join(cards_html)
    author_line = f"by {author} · " if author else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — Pdf-Mithra Export</title>
<style>
:root {{
{color_css}
  --bg: #f5f5f7; --surface: #fff; --text: #1c1c1e;
  --muted: #636366; --border: #e5e5ea; --accent: #007AFF;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
       background: var(--bg); color: var(--text); }}
header {{ background: var(--surface); border-bottom: 1px solid var(--border);
          padding: 16px 24px; }}
header h1 {{ font-size: 1.4rem; }}
header .meta {{ color: var(--muted); font-size: 0.85rem; margin-top: 4px; }}
.toolbar {{ padding: 12px 24px; background: var(--surface);
            border-bottom: 1px solid var(--border);
            display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
            position: sticky; top: 0; z-index: 10; }}
.toolbar input {{ flex: 1; min-width: 160px; padding: 6px 10px;
                  border: 1px solid var(--border); border-radius: 8px;
                  font-size: 0.9rem; }}
.pill {{ padding: 4px 10px; border-radius: 20px; border: 1px solid var(--border);
         cursor: pointer; font-size: 0.8rem; background: var(--surface);
         transition: all 0.15s; display: inline-flex; align-items: center; }}
.pill.active {{ background: var(--pill-color, var(--accent)); color: white;
                border-color: transparent; }}
.cards {{ padding: 20px 24px;
          display: grid; grid-template-columns: repeat(auto-fill, minmax(340px,1fr));
          gap: 14px; }}
.card {{ background: var(--surface); border-radius: 10px; overflow: hidden;
         box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
.card-header {{ padding: 10px 14px; border-left: 4px solid #ccc;
                display: flex; align-items: center; gap: 8px; flex-wrap: wrap;
                background: var(--bg); }}
.color-dot {{ width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }}
.card-type {{ font-weight: 600; font-size: .85rem; }}
.card-meaning {{ font-size: .8rem; color: var(--muted); }}
.card-page {{ margin-left: auto; font-size: .8rem; color: var(--muted); }}
.card-section {{ font-size: .75rem; color: var(--muted); width: 100%; margin-top: 2px; }}
.card-body {{ padding: 10px 14px 14px; font-size: .9rem; line-height: 1.6;
              white-space: pre-wrap; }}
.hidden {{ display: none !important; }}
@media print {{ .toolbar {{ display: none; }} }}
</style>
</head>
<body>
<header>
  <h1>{title}</h1>
  <div class="meta">{author_line}{pages} pages · {total} annotations · {coverage}% word coverage</div>
</header>
<div class="toolbar">
  <input type="search" id="search" placeholder="Search annotations…">
  {color_pills}
  {type_pills}
  <button class="pill" id="reset">Reset</button>
</div>
<div class="cards" id="cards">
{cards}
</div>
<script>
const cards=document.querySelectorAll(".card");
const searchEl=document.getElementById("search");
const resetBtn=document.getElementById("reset");
const pills=document.querySelectorAll(".pill[data-filter]");
let activeColor=null,activeType=null;
function applyFilters(){{
  const q=searchEl.value.toLowerCase();
  cards.forEach(c=>{{
    const mc=!activeColor||c.dataset.color===activeColor;
    const mt=!activeType||c.dataset.type===activeType;
    const ms=!q||c.textContent.toLowerCase().includes(q);
    c.classList.toggle("hidden",!(mc&&mt&&ms));
  }});
}}
pills.forEach(p=>p.addEventListener("click",()=>{{
  const f=p.dataset.filter,v=p.dataset.value;
  if(f==="color"){{
    activeColor=activeColor===v?null:v;
    document.querySelectorAll(".pill[data-filter=color]").forEach(x=>x.classList.toggle("active",x.dataset.value===activeColor));
  }}else{{
    activeType=activeType===v?null:v;
    document.querySelectorAll(".pill[data-filter=type]").forEach(x=>x.classList.toggle("active",x.dataset.value===activeType));
  }}
  applyFilters();
}}));
searchEl.addEventListener("input",applyFilters);
resetBtn.addEventListener("click",()=>{{
  activeColor=null;activeType=null;searchEl.value="";
  pills.forEach(p=>p.classList.remove("active"));
  applyFilters();
}});
</script>
</body>
</html>"""


def format_word_html(
    annotations: list[dict],
    color_meanings: dict[str, str] | None = None,
) -> str:
    """Inline-styled HTML that pastes cleanly into MS Word."""
    if not annotations:
        return "<p>No annotations found.</p>"

    cm = color_meanings or {}
    buckets: dict[str, dict] = {}
    bucket_order: list[str] = []

    for a in sorted(annotations, key=lambda x: x["page"]):
        if a["type"] == "Highlight":
            key     = a["color"]
            meaning = cm.get(a["color"], "")
            display = a["color"] + (" Highlights" if True else "") + (f" — {meaning}" if meaning else "")
            hex_col = COLOR_HEX.get(a["color"], "#8E8E93")
        else:
            key     = a["type"]
            display = f"{a['type']}s"
            hex_col = "#8E8E93"

        if key not in buckets:
            buckets[key] = {"display": display, "hex": hex_col, "items": []}
            bucket_order.append(key)
        buckets[key]["items"].append(a)

    parts = [
        '<div style="font-family: Calibri, sans-serif; font-size: 11pt; '
        'line-height: 1.6; color: #1a1a1a;">'
    ]

    for key in bucket_order:
        b       = buckets[key]
        hex_col = b["hex"]
        items   = b["items"]

        parts.append(
            f'<h2 style="font-size: 13pt; font-weight: bold; margin: 18pt 0 8pt; '
            f'color: {hex_col}; border-bottom: 2px solid {hex_col}; padding-bottom: 3pt;">'
            f'{_h(b["display"])} ({len(items)})</h2>'
        )

        for a in items:
            sec_str = (
                f'&nbsp;&middot;&nbsp;<span style="color:#888;">{_h(a["section"])}</span>'
                if a.get("section") else ""
            )
            parts.append(
                f'<p style="margin: 0 0 8pt; padding: 6pt 10pt; '
                f'border-left: 4px solid {hex_col}; background: #fafafa;">'
                f'<span style="font-size: 9pt; font-weight: bold; color: #666;">'
                f'Page {a["page"]}{sec_str}</span><br>'
                f'<span style="font-size: 11pt;">\u201c{_h(a["text"])}\u201d</span>'
                f'</p>'
            )

    parts.append("</div>")
    return "".join(parts)


# ─── FastAPI app ──────────────────────────────────────────────────────────────
limiter = Limiter(key_func=get_remote_address)

app = FastAPI(title="PDF-Mithra", version="1.0.0")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def track_visits(request: Request, call_next):
    response = await call_next(request)
    if (request.method == "GET"
            and request.url.path == "/"
            and response.status_code == 200):
        ip = request.client.host if request.client else "unknown"
        ua = request.headers.get("user-agent", "")
        _record_visit(ip, ua)
    return response


# ── /api/extract ─────────────────────────────────────────────────────────────
@app.post("/api/extract")
@limiter.limit("10/minute")
async def api_extract(request: Request, file: UploadFile = File(...)):
    filename = file.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(400, "Only PDF files are accepted.")

    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"File too large (max {MAX_UPLOAD_BYTES // 1024 // 1024} MB).")

    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise HTTPException(422, f"Could not open PDF: {exc}")

    try:
        annotations  = _extract_annotations_from_doc(doc)
        metadata     = _extract_metadata(doc)
        word_counts  = _extract_word_counts(doc, annotations)
        sections_raw = _detect_sections(doc)
        doi          = _extract_doi(doc)
    except Exception as exc:
        doc.close()
        raise HTTPException(422, f"Extraction failed: {exc}")

    doc.close()

    _assign_sections(annotations, sections_raw)

    # Strip internal _y0 field
    for a in annotations:
        a.pop("_y0", None)

    section_names = list(dict.fromkeys(s[2] for s in sections_raw))  # ordered, deduped
    colors = sorted(set(a.get("color", "Unknown") for a in annotations))
    types  = sorted(set(a["type"] for a in annotations))

    # Thumbnail: render first page at ~200 px wide
    thumbnail = None
    try:
        doc_thumb = fitz.open(stream=data, filetype="pdf")
        page0     = doc_thumb[0]
        scale     = 200 / max(page0.rect.width, 1)
        mat       = fitz.Matrix(scale, scale)
        pix       = page0.get_pixmap(matrix=mat, alpha=False)
        thumbnail = "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode()
        doc_thumb.close()
    except Exception:
        pass

    _increment_pdfs()

    return {
        "annotations": annotations,
        "metadata":    metadata,
        "word_counts": word_counts,
        "sections":    section_names,
        "colors":      colors,
        "types":       types,
        "filename":    filename,
        "thumbnail":   thumbnail,
        "doi":         doi,
    }


# ── /api/export ───────────────────────────────────────────────────────────────
class ExportRequest(BaseModel):
    annotations:    list[dict[str, Any]]
    format:         str
    metadata:       dict[str, Any] = {}
    word_counts:    dict[str, Any] = {}
    color_meanings: dict[str, str] = {}


@app.post("/api/export")
async def api_export(req: ExportRequest):
    fmt = req.format
    a   = req.annotations
    cm  = req.color_meanings

    dispatch = {
        "Standard Markdown":   lambda: format_markdown(a, cm),
        "Markdown + Metadata": lambda: format_markdown_with_metadata(a, req.metadata, req.word_counts, cm),
        "Obsidian Callouts":   lambda: format_obsidian(a, cm),
        "CSV":                 lambda: format_csv(a),
        "Markdown Table":      lambda: format_markdown_table(a),
        "HTML Report":         lambda: format_html(a, req.metadata, req.word_counts, cm),
        "Word HTML":           lambda: format_word_html(a, cm),
    }

    if fmt not in dispatch:
        raise HTTPException(400, f"Unknown format: {fmt!r}")

    try:
        content = dispatch[fmt]()
    except Exception as exc:
        raise HTTPException(422, f"Export failed: {exc}")

    return {"content": content}


# ── /api/presets ──────────────────────────────────────────────────────────────
@app.get("/api/presets")
async def api_presets():
    return {"presets": MEANING_PRESETS, "colors": COLOR_HEX}


# ── /api/stats ────────────────────────────────────────────────────────────────
@app.get("/api/stats")
async def api_stats():
    return _read_stats()


# ── /api/bibtex ───────────────────────────────────────────────────────────────
@app.get("/api/bibtex")
@limiter.limit("30/minute")
def api_bibtex(request: Request, doi: str):
    """Fetch BibTeX from CrossRef for a given DOI (sync — runs in thread pool)."""
    if not DOI_RE.match(doi):
        raise HTTPException(400, "Invalid DOI format.")
    url = f"https://api.crossref.org/works/{doi}/transform/application/x-bibtex"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Pdf-Mithra/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            bibtex = resp.read().decode("utf-8")
        return {"bibtex": bibtex}
    except urllib.error.HTTPError as exc:
        raise HTTPException(exc.code, f"CrossRef returned {exc.code}: {exc.reason}")
    except Exception as exc:
        raise HTTPException(502, f"Could not fetch BibTeX: {exc}")


# ── Root route (serves index.html) ───────────────────────────────────────────
@app.get("/")
async def serve_root():
    index = FRONTEND_DIR / "index.html"
    if index.exists():
        return FileResponse(str(index))
    return {"message": "Pdf-Mithra API running. Frontend not found."}


# ── Static files (css/js) — mounted last so API routes take priority ─────────
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="static")
