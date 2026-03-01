#!/usr/bin/env python3
"""Pdf-Mithra — macOS GUI App.

New in this version:
  • Threaded extraction with "Processing…" indicator
  • Section detection (font-size + bold analysis)
  • Full export: Standard MD, MD+Metadata, Obsidian, MD Table, CSV, HTML Report
  • Save As… dialog (Cmd+S) dispatches to correct format
  • macOS menu bar: File (Open, Recent, Save As, ──, Close) · Edit (Copy)
  • DOI detection + BibTeX fetch from CrossRef
  • Color Meanings presets (Academic Reading, Book Notes, Code Review)
  • Dynamic filter dropdowns (only colours/types present in PDF)
  • Search bar with real-time filtering
  • Fixed Pink emoji 🩷 (U+1FA77)
"""

import csv
import io
import json
import math
import re
import statistics
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.error import URLError
from urllib.request import urlopen

import fitz  # PyMuPDF

# ── Annotation type codes ─────────────────────────────────────────────────────
HIGHLIGHT   = 8
UNDERLINE   = 9
SQUIGGLY    = 10
STRIKEOUT   = 11
STICKY_NOTE = 0
FREE_TEXT   = 2

ANNOT_LABELS = {
    HIGHLIGHT:   "Highlight",
    UNDERLINE:   "Underline",
    SQUIGGLY:    "Squiggly",
    STRIKEOUT:   "Strikeout",
    STICKY_NOTE: "Comment",
    FREE_TEXT:   "Comment",
}

# ── Colour constants ──────────────────────────────────────────────────────────
COLOR_MAP: dict[str, tuple] = {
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

COLOR_EMOJI: dict[str, str] = {
    "Yellow":  "\U0001f7e1",   # 🟡
    "Green":   "\U0001f7e2",   # 🟢
    "Blue":    "\U0001f535",   # 🔵
    "Pink":    "\U0001fa77",   # 🩷  (fixed — was 🟣)
    "Orange":  "\U0001f7e0",   # 🟠
    "Purple":  "\U0001f7e3",   # 🟣
    "Red":     "\U0001f534",   # 🔴
    "Unknown": "\u26aa",       # ⚪
}

TYPE_EMOJI: dict[str, str] = {
    "Highlight": "\U0001f4dd",  # 📝
    "Comment":   "\U0001f4ac",  # 💬
    "Underline": "\u2015",
    "Strikeout": "\u2716",
    "Squiggly":  "\u3030",
}

MEANING_PRESETS: dict[str, dict[str, str]] = {
    "Academic Reading": {
        "Yellow": "Key Argument", "Green": "Evidence",
        "Blue": "Definition",    "Pink": "Interesting",
        "Orange": "Method",      "Purple": "Theory",   "Red": "Disagree",
    },
    "Book Notes": {
        "Yellow": "Key Insight", "Green": "Actionable",
        "Blue": "Quote",         "Pink": "Inspiring",
        "Orange": "Story",       "Purple": "Concept",  "Red": "Warning",
    },
    "Code Review": {
        "Yellow": "TODO",        "Green": "Good Practice",
        "Blue": "Documentation", "Pink": "Refactor",
        "Orange": "Performance", "Purple": "Security", "Red": "Bug",
    },
}

OUTPUT_FORMATS = [
    "Standard Markdown",
    "Markdown + Metadata",
    "Obsidian Callouts",
    "Markdown Table",
    "CSV",
    "HTML Report",
]

APP_SUPPORT  = Path.home() / "Library" / "Application Support" / "PdfMithra"
MEANINGS_PATH = APP_SUPPORT / "color_meanings.json"
RECENT_PATH   = APP_SUPPORT / "recent.json"

DOI_RE = re.compile(r'\b(10\.\d{4,}/[^\s"<>]+)')

MAX_RECENT = 10


# ── Colour helpers ────────────────────────────────────────────────────────────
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


# ── Extraction ────────────────────────────────────────────────────────────────
def extract_annotations_from_doc(doc) -> list[dict]:
    annotations: list[dict] = []
    for page_num, page in enumerate(doc, start=1):
        for annot in page.annots() or []:
            annot_type = annot.type[0]
            if annot_type not in ANNOT_LABELS:
                continue

            label   = ANNOT_LABELS[annot_type]
            text    = ""
            colors  = annot.colors or {}
            raw_rgb = colors.get("stroke") or colors.get("fill")
            color   = rgb_to_color_name(tuple(raw_rgb) if raw_rgb else None)
            rect    = annot.rect
            y0      = rect.y0 if rect else 0

            if annot_type == HIGHLIGHT:
                quads = annot.vertices
                if quads:
                    for i in range(len(quads) // 4):
                        quad = fitz.Quad(quads[i * 4: i * 4 + 4])
                        text += page.get_text("text", clip=quad.rect).strip() + " "
                    text = text.strip()
                comment = annot.info.get("content", "").strip()
                if comment:
                    text = f"{text}\n> Note: {comment}" if text else comment

            elif annot_type in (UNDERLINE, SQUIGGLY, STRIKEOUT):
                quads = annot.vertices
                if quads:
                    for i in range(len(quads) // 4):
                        quad = fitz.Quad(quads[i * 4: i * 4 + 4])
                        text += page.get_text("text", clip=quad.rect).strip() + " "
                    text = text.strip()
            else:
                text = annot.info.get("content", "").strip()

            if not text:
                continue

            annotations.append({
                "page":    page_num,
                "type":    label,
                "text":    text,
                "color":   color,
                "section": None,
                "_y0":     y0,
            })
    return annotations


def extract_metadata(doc) -> dict:
    meta = doc.metadata or {}
    return {
        "title":  meta.get("title")  or meta.get("Title")  or "",
        "author": meta.get("author") or meta.get("Author") or "",
        "pages":  doc.page_count,
    }


# ── Section detection ─────────────────────────────────────────────────────────
def _detect_sections(doc) -> list[tuple[int, float, str]]:
    all_sizes: list[float] = []
    spans:     list[dict]  = []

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
                        spans.append({
                            "page": page_num,
                            "y0":   span.get("origin", (0, 0))[1],
                            "size": size, "flags": flags, "text": text,
                        })

    if not all_sizes:
        return []

    threshold = statistics.median(all_sizes) * 1.15
    sections:  list[tuple[int, float, str]] = []
    for s in spans:
        if (s["size"] >= threshold or bool(s["flags"] & 16)) and len(s["text"]) > 2:
            sections.append((s["page"], s["y0"], s["text"][:80]))

    # Deduplicate consecutive identical headings
    unique: list[tuple[int, float, str]] = []
    prev = None
    for sec in sections:
        if sec[2] != prev:
            unique.append(sec)
            prev = sec[2]
    return unique


def _assign_sections(annotations: list[dict], sections: list[tuple]) -> None:
    if not sections:
        return
    for a in annotations:
        page, y0, current = a["page"], a.get("_y0", 0), None
        for s_page, s_y0, s_text in sections:
            if s_page < page or (s_page == page and s_y0 <= y0):
                current = s_text
            elif s_page > page:
                break
        a["section"] = current


# ── DOI extraction & BibTeX ───────────────────────────────────────────────────
def extract_doi(doc) -> str | None:
    meta_str = " ".join(str(v) for v in (doc.metadata or {}).values())
    m = DOI_RE.search(meta_str)
    if m:
        return m.group(1).rstrip(".")
    pages_to_check = list(range(min(3, doc.page_count))) + [doc.page_count - 1]
    for i in set(pages_to_check):
        m = DOI_RE.search(doc[i].get_text())
        if m:
            return m.group(1).rstrip(".")
    return None


def fetch_bibtex(doi: str) -> str:
    url = f"https://api.crossref.org/works/{doi}"
    try:
        with urlopen(url, timeout=8) as r:
            data = json.loads(r.read().decode())["message"]
    except Exception as exc:
        raise RuntimeError(f"Could not fetch citation: {exc}")

    def _j(x): return "; ".join(x) if isinstance(x, list) else str(x)
    key     = (data.get("author", [{}])[0].get("family", "Unknown")
               + str((data.get("published", {}).get("date-parts", [[""]])[0] or [""])[0]))
    authors = " and ".join(
        f"{a.get('family','')}, {a.get('given','')}".strip(", ")
        for a in data.get("author", [])
    )
    lines = [f"@article{{{key},"]
    for field, key2 in [("title", "title"), ("container-title", "journal"),
                        ("volume", "volume"), ("issue", "number"), ("page", "pages")]:
        val = _j(data[field]) if field in data else ""
        if val:
            lines.append(f"  {key2:<8}= {{{val}}},")
    year = str((data.get("published", {}).get("date-parts", [[""]])[0] or [""])[0])
    if year:
        lines.append(f"  {'year':<8}= {{{year}}},")
    if authors:
        lines.append(f"  {'author':<8}= {{{authors}}},")
    lines.append(f"  {'doi':<8}= {{{doi}}},")
    lines.append("}")
    return "\n".join(lines)


# ── Format functions ──────────────────────────────────────────────────────────
def _he(s: str) -> str:
    """HTML-escape."""
    return str(s).replace("&","&amp;").replace("<","&lt;").replace(">","&gt;")


def format_markdown(annotations: list[dict],
                    color_meanings: dict | None = None) -> str:
    if not annotations:
        return ""
    cm = color_meanings or {}
    buckets: dict[str, dict] = {}
    order:   list[str]       = []

    for a in sorted(annotations, key=lambda x: x["page"]):
        if a["type"] == "Highlight":
            key     = a["color"]
            meaning = cm.get(a["color"], "")
            display = f"{a['color']} Highlights" + (f" ({meaning})" if meaning else "")
        else:
            key = display = f"{a['type']}s"

        if key not in buckets:
            buckets[key] = {"display": display, "items": []}
            order.append(key)
        buckets[key]["items"].append(a)

    lines: list[str] = []
    for key in order:
        b = buckets[key]
        lines.append(f"## {b['display']} ({len(b['items'])})")
        lines.append("")
        for a in b["items"]:
            sec = f" *[{a['section']}]*" if a.get("section") else ""
            lines.append(f'- **[Page {a["page"]}]**{sec}: "{a["text"]}"')
        lines.append("")
    return "\n".join(lines)


def format_markdown_with_metadata(annotations: list[dict],
                                   metadata: dict,
                                   color_meanings: dict | None = None) -> str:
    lines: list[str] = []
    if metadata.get("title"):
        lines.append(f"# {metadata['title']}")
    if metadata.get("author"):
        lines.append(f"*by {metadata['author']}*")
    lines += ["", f"**Pages:** {metadata.get('pages','?')}  "
              f"**Annotations:** {len(annotations)}", "", "---", ""]
    lines.append(format_markdown(annotations, color_meanings))
    return "\n".join(lines)


def format_obsidian(annotations: list[dict],
                    color_meanings: dict | None = None) -> str:
    if not annotations:
        return ""
    cm    = color_meanings or {}
    lines: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        color   = a.get("color", "Unknown")
        meaning = cm.get(color, "")
        callout = meaning.lower().replace(" ", "-") if meaning else color.lower()
        sec     = f"\n> **Section:** {a['section']}" if a.get("section") else ""
        lines.append(f"> [!{callout}]+ {a['type']} — Page {a['page']}{sec}")
        lines.append(f'> "{a["text"]}"')
        lines.append("")
    return "\n".join(lines)


def format_csv(annotations: list[dict]) -> str:
    out    = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=["page","type","color","section","text"])
    writer.writeheader()
    for a in sorted(annotations, key=lambda x: x["page"]):
        writer.writerow({
            "page": a["page"], "type": a["type"],
            "color": a.get("color",""), "section": a.get("section") or "",
            "text": a["text"],
        })
    return out.getvalue()


def format_markdown_table(annotations: list[dict]) -> str:
    lines = ["| Page | Type | Color | Section | Text |", "|---|---|---|---|---|"]
    for a in sorted(annotations, key=lambda x: x["page"]):
        text = a["text"].replace("|","\\|").replace("\n"," ")
        sec  = (a.get("section") or "").replace("|","\\|")
        lines.append(f'| {a["page"]} | {a["type"]} | {a.get("color","")} | {sec} | {text} |')
    return "\n".join(lines)


def format_html(annotations: list[dict],
                metadata: dict | None = None,
                color_meanings: dict | None = None) -> str:
    metadata = metadata or {}
    cm       = color_meanings or {}
    title    = _he(metadata.get("title") or "PDF Annotations")
    author   = _he(metadata.get("author") or "")
    pages    = metadata.get("pages", "?")
    total    = len(annotations)

    color_css = "\n".join(f"  --c-{k.lower()}: {v};" for k, v in COLOR_HEX.items())

    cards_html: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        color   = a.get("color", "Unknown")
        meaning = cm.get(color, "")
        section = a.get("section") or ""
        hex_col = COLOR_HEX.get(color, "#8E8E93")
        cards_html.append(
            f'<div class="card" data-color="{_he(color)}" data-type="{_he(a["type"])}">'
            f'<div class="ch" style="border-left-color:{hex_col}">'
            f'<span class="dot" style="background:{hex_col}"></span>'
            f'<span class="ct">{_he(a["type"])}</span>'
            + (f'<span class="cm">{_he(meaning)}</span>' if meaning else "")
            + f'<span class="pg">Page {a["page"]}</span>'
            + (f'<span class="sec">§ {_he(section)}</span>' if section else "")
            + f'</div><div class="cb">{_he(a["text"])}</div></div>'
        )

    colors_in = sorted(set(a.get("color","Unknown") for a in annotations))
    types_in  = sorted(set(a["type"] for a in annotations))
    pills = "".join(
        f'<button class="pill" data-color="{c}" '
        f'style="--pc:{COLOR_HEX.get(c,"#8E8E93")}">'
        f'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;'
        f'background:{COLOR_HEX.get(c,"#8E8E93")};margin-right:5px"></span>{c}</button>'
        for c in colors_in
    ) + "".join(
        f'<button class="pill" data-type="{t}">{t}</button>'
        for t in types_in
    )

    author_line = f"by {author} · " if author else ""
    cards       = "\n".join(cards_html)

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} — Pdf-Mithra</title>
<style>:root{{{color_css}
--bg:#f5f5f7;--sf:#fff;--tx:#1c1c1e;--mu:#636366;--bd:#e5e5ea;--ac:#007AFF}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;
background:var(--bg);color:var(--tx)}}
header{{background:var(--sf);border-bottom:1px solid var(--bd);padding:14px 24px}}
header h1{{font-size:1.3rem}}
.meta{{color:var(--mu);font-size:.85rem;margin-top:4px}}
.bar{{padding:10px 24px;background:var(--sf);border-bottom:1px solid var(--bd);
display:flex;flex-wrap:wrap;gap:8px;position:sticky;top:0;z-index:9}}
.bar input{{flex:1;min-width:160px;padding:6px 10px;border:1px solid var(--bd);
border-radius:8px;font-size:.9rem}}
.pill{{padding:4px 10px;border-radius:20px;border:1px solid var(--bd);cursor:pointer;
font-size:.8rem;background:var(--sf);display:inline-flex;align-items:center;
transition:all .15s}}
.pill.on{{background:var(--pc,var(--ac));color:#fff;border-color:transparent}}
.cards{{padding:20px 24px;display:grid;
grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}}
.card{{background:var(--sf);border-radius:10px;overflow:hidden;
box-shadow:0 1px 3px rgba(0,0,0,.08)}}
.ch{{padding:9px 14px;border-left:4px solid #ccc;display:flex;align-items:center;
gap:8px;flex-wrap:wrap;background:var(--bg)}}
.dot{{width:10px;height:10px;border-radius:50%;flex-shrink:0}}
.ct{{font-weight:700;font-size:.8rem;text-transform:uppercase;letter-spacing:.4px}}
.cm{{font-size:.75rem;color:var(--mu);font-style:italic}}
.pg{{margin-left:auto;font-size:.75rem;color:var(--mu)}}
.sec{{font-size:.7rem;color:var(--mu);width:100%;margin-top:2px}}
.cb{{padding:10px 14px 14px;font-size:.9rem;line-height:1.6;white-space:pre-wrap}}
.hidden{{display:none!important}}
@media print{{.bar{{display:none}}}}</style></head>
<body>
<header><h1>{title}</h1>
<div class="meta">{author_line}{pages} pages · {total} annotations</div></header>
<div class="bar">
<input type="search" id="s" placeholder="Search…">
{pills}
<button class="pill" id="rst">Reset</button>
</div>
<div class="cards" id="cards">{cards}</div>
<script>
const cards=document.querySelectorAll('.card');
const si=document.getElementById('s');
const rst=document.getElementById('rst');
const pills=document.querySelectorAll('.pill[data-color],.pill[data-type]');
let aC=null,aT=null;
function run(){{
  const q=si.value.toLowerCase();
  cards.forEach(c=>{{
    const mc=!aC||c.dataset.color===aC;
    const mt=!aT||c.dataset.type===aT;
    const ms=!q||c.textContent.toLowerCase().includes(q);
    c.classList.toggle('hidden',!(mc&&mt&&ms));
  }});
}}
pills.forEach(p=>p.addEventListener('click',()=>{{
  if(p.dataset.color){{aC=aC===p.dataset.color?null:p.dataset.color;
    document.querySelectorAll('.pill[data-color]').forEach(x=>x.classList.toggle('on',x.dataset.color===aC));}}
  else{{aT=aT===p.dataset.type?null:p.dataset.type;
    document.querySelectorAll('.pill[data-type]').forEach(x=>x.classList.toggle('on',x.dataset.type===aT));}}
  run();
}}));
si.addEventListener('input',run);
rst.addEventListener('click',()=>{{aC=null;aT=null;si.value='';pills.forEach(p=>p.classList.remove('on'));run();}});
</script></body></html>"""


def _get_export_content(annotations: list[dict], fmt: str,
                         metadata: dict | None = None,
                         color_meanings: dict | None = None) -> str:
    m = metadata or {}
    if fmt == "Standard Markdown":       return format_markdown(annotations, color_meanings)
    if fmt == "Markdown + Metadata":     return format_markdown_with_metadata(annotations, m, color_meanings)
    if fmt == "Obsidian Callouts":       return format_obsidian(annotations, color_meanings)
    if fmt == "CSV":                     return format_csv(annotations)
    if fmt == "Markdown Table":          return format_markdown_table(annotations)
    if fmt == "HTML Report":             return format_html(annotations, m, color_meanings)
    return format_markdown(annotations, color_meanings)


# ── Recent files helpers ──────────────────────────────────────────────────────
def _load_recent() -> list[str]:
    try:
        return json.loads(RECENT_PATH.read_text())
    except Exception:
        return []


def _save_recent(path: str) -> None:
    APP_SUPPORT.mkdir(parents=True, exist_ok=True)
    recent = [path] + [p for p in _load_recent() if p != path]
    RECENT_PATH.write_text(json.dumps(recent[:MAX_RECENT]))


# ── Color meanings persistence ────────────────────────────────────────────────
def _load_meanings() -> dict:
    try:
        return json.loads(MEANINGS_PATH.read_text())
    except Exception:
        return {}


def _save_meanings(meanings: dict) -> None:
    APP_SUPPORT.mkdir(parents=True, exist_ok=True)
    MEANINGS_PATH.write_text(json.dumps(meanings, indent=2))


# ── GUI Application ───────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Pdf-Mithra")
        self.geometry("820x700")
        self.minsize(600, 460)
        self.configure(bg="#F5F5F7")

        self.annotations:    list[dict] = []
        self.metadata:       dict       = {}
        self.color_meanings: dict       = _load_meanings()
        self.pdf_path:       str | None = None
        self.doi:            str | None = None
        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._refresh_display())

        self._build_menu()
        self._build_ui()
        self._try_enable_dnd()
        self.createcommand("::tk::mac::OpenDocument", self._mac_open_doc)

        if len(sys.argv) > 1 and sys.argv[1].lower().endswith(".pdf"):
            self.after(100, lambda: self._load_pdf(sys.argv[1]))

    # ── Menu bar ──────────────────────────────────────────────────────────────
    def _build_menu(self):
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Open…",       accelerator="⌘O",
                              command=self._open_file)
        # Recent files sub-menu (rebuilt on open)
        self._recent_menu = tk.Menu(file_menu, tearoff=0)
        file_menu.add_cascade(label="Open Recent", menu=self._recent_menu)
        file_menu.add_separator()
        file_menu.add_command(label="Save As…",    accelerator="⌘S",
                              command=self._save_as)
        file_menu.add_separator()
        file_menu.add_command(label="Color Meanings…", command=self._show_meanings_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Close PDF",   command=self._close_pdf)
        menubar.add_cascade(label="File", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Copy",        accelerator="⌘C",
                              command=self._copy_to_clipboard)
        menubar.add_cascade(label="Edit", menu=edit_menu)

        self.configure(menu=menubar)
        self.bind_all("<Command-o>", lambda e: self._open_file())
        self.bind_all("<Command-s>", lambda e: self._save_as())
        self.bind_all("<Command-c>", lambda e: self._copy_to_clipboard())

    def _rebuild_recent_menu(self):
        self._recent_menu.delete(0, "end")
        for path in _load_recent():
            name = Path(path).name
            self._recent_menu.add_command(
                label=name,
                command=lambda p=path: self._load_pdf(p),
            )
        if not _load_recent():
            self._recent_menu.add_command(label="(empty)", state="disabled")

    # ── UI ────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        style = ttk.Style(self)
        style.theme_use("aqua" if "aqua" in style.theme_names() else "clam")

        # Top bar
        top = ttk.Frame(self)
        top.pack(fill="x", padx=12, pady=(12, 4))
        ttk.Label(top, text="Pdf-Mithra",
                  font=("SF Pro Display", 18, "bold")).pack(side="left")
        ttk.Button(top, text="Open PDF", command=self._open_file).pack(side="right")
        self._cite_btn = ttk.Button(top, text="Copy BibTeX",
                                    command=self._copy_bibtex, state="disabled")
        self._cite_btn.pack(side="right", padx=(0, 8))

        # Drop zone
        self.drop_frame = tk.Frame(
            self, bg="#E8E8ED",
            highlightbackground="#C7C7CC", highlightthickness=2, height=80,
        )
        self.drop_frame.pack(fill="x", padx=12, pady=6)
        self.drop_frame.pack_propagate(False)
        self.drop_label = tk.Label(
            self.drop_frame,
            text="Drag & drop a PDF here, or click Open PDF",
            bg="#E8E8ED", fg="#636366", font=("SF Pro Text", 13),
        )
        self.drop_label.pack(expand=True)
        self.drop_frame.bind("<Button-1>", lambda e: self._open_file())
        self.drop_label.bind("<Button-1>", lambda e: self._open_file())

        # Filter bar
        filter_bar = ttk.Frame(self)
        filter_bar.pack(fill="x", padx=12, pady=(2, 0))

        ttk.Label(filter_bar, text="Filter:").pack(side="left", padx=(0, 6))

        self.color_var = tk.StringVar(value="All Colors")
        self.color_menu = ttk.Combobox(
            filter_bar, textvariable=self.color_var,
            state="readonly", width=13,
        )
        self.color_menu.pack(side="left", padx=(0, 6))
        self.color_menu.bind("<<ComboboxSelected>>", lambda e: self._refresh_display())

        self.type_var = tk.StringVar(value="All Types")
        self.type_menu = ttk.Combobox(
            filter_bar, textvariable=self.type_var,
            state="readonly", width=13,
        )
        self.type_menu.pack(side="left", padx=(0, 6))
        self.type_menu.bind("<<ComboboxSelected>>", lambda e: self._refresh_display())

        self.section_var = tk.StringVar(value="All Sections")
        self.section_menu = ttk.Combobox(
            filter_bar, textvariable=self.section_var,
            state="readonly", width=18,
        )
        self.section_menu.pack(side="left", padx=(0, 6))
        self.section_menu.bind("<<ComboboxSelected>>", lambda e: self._refresh_display())

        ttk.Label(filter_bar, text="Search:").pack(side="left", padx=(6, 4))
        ttk.Entry(filter_bar, textvariable=self._search_var, width=18).pack(side="left")
        ttk.Button(filter_bar, text="Reset", command=self._reset_filters).pack(
            side="left", padx=(6, 0)
        )

        # Results text widget
        results_frame = ttk.Frame(self)
        results_frame.pack(fill="both", expand=True, padx=12, pady=6)

        self.results = tk.Text(
            results_frame, wrap="word", font=("SF Pro Text", 13),
            state="normal", bg="white", relief="flat",
            padx=10, pady=10, spacing1=2, spacing3=2,
        )
        sb = ttk.Scrollbar(results_frame, orient="vertical",
                           command=self.results.yview)
        self.results.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.results.pack(side="left", fill="both", expand=True)
        self.results.bind("<Key>", lambda e: "break")  # read-only but selectable

        for color_name, hex_val in COLOR_HEX.items():
            self.results.tag_configure(
                f"hdr_{color_name}", foreground=hex_val,
                font=("SF Pro Text", 13, "bold"),
            )
        self.results.tag_configure("hdr_default",
                                   font=("SF Pro Text", 13, "bold"),
                                   foreground="#1C1C1E")
        self.results.tag_configure("page_lbl", foreground="#636366",
                                   font=("SF Pro Text", 12, "bold"))
        self.results.tag_configure("sec_lbl",  foreground="#8E8E93",
                                   font=("SF Pro Text", 11, "italic"))
        self.results.tag_configure("body",     foreground="#1C1C1E",
                                   font=("SF Pro Text", 13))
        self.results.tag_configure("empty",    foreground="#8E8E93",
                                   font=("SF Pro Text", 14), justify="center")

        # Bottom bar
        bottom = ttk.Frame(self)
        bottom.pack(fill="x", padx=12, pady=(2, 12))

        self.count_label = ttk.Label(bottom, text="No PDF loaded")
        self.count_label.pack(side="left")
        self.feedback_label = ttk.Label(bottom, text="", foreground="#34C759")
        self.feedback_label.pack(side="left", padx=10)

        # Format selector + action buttons
        self.fmt_var = tk.StringVar(value=OUTPUT_FORMATS[0])
        ttk.Combobox(bottom, textvariable=self.fmt_var,
                     values=OUTPUT_FORMATS, state="readonly",
                     width=22).pack(side="right", padx=(6, 0))
        ttk.Label(bottom, text="Format:").pack(side="right")

        ttk.Button(bottom, text="Save As…",
                   command=self._save_as).pack(side="right", padx=(0, 6))
        ttk.Button(bottom, text="Copy",
                   command=self._copy_to_clipboard).pack(side="right")

    # ── DnD & macOS integration ───────────────────────────────────────────────
    def _mac_open_doc(self, *args):
        for path in args:
            if path.lower().endswith(".pdf"):
                self._load_pdf(path)
                break

    def _try_enable_dnd(self):
        try:
            self.drop_frame.drop_target_register("DND_Files")   # type: ignore
            self.drop_frame.dnd_bind("<<Drop>>", self._on_drop) # type: ignore
        except Exception:
            pass

    def _on_drop(self, event):
        path = event.data.strip().strip("{}")
        if path.lower().endswith(".pdf"):
            self._load_pdf(path)

    # ── File operations ───────────────────────────────────────────────────────
    def _open_file(self):
        path = filedialog.askopenfilename(
            title="Select a PDF",
            filetypes=[("PDF Files", "*.pdf"), ("All Files", "*.*")],
        )
        if path:
            self._load_pdf(path)

    def _load_pdf(self, path: str):
        self.pdf_path = path
        name = Path(path).name
        self.drop_label.configure(text=f"⏳  Processing {name}…", fg="#636366")
        self.count_label.configure(text="Processing…")
        self.title(f"{name} — Pdf-Mithra")
        _save_recent(path)
        self._rebuild_recent_menu()
        threading.Thread(target=self._do_load, args=(path,), daemon=True).start()

    def _do_load(self, path: str):
        try:
            doc         = fitz.open(path)
            annotations = extract_annotations_from_doc(doc)
            metadata    = extract_metadata(doc)
            sections    = _detect_sections(doc)
            doi         = extract_doi(doc)
            doc.close()
            _assign_sections(annotations, sections)
            for a in annotations:
                a.pop("_y0", None)
            self.after(0, self._on_load_done, annotations, metadata, sections, doi)
        except Exception as exc:
            self.after(0, self._show_error, str(exc))

    def _on_load_done(self, annotations, metadata, sections, doi):
        self.annotations = annotations
        self.metadata    = metadata
        self.doi         = doi

        # Build dynamic filter options
        colors   = sorted(set(a["color"] for a in annotations))
        types    = sorted(set(a["type"]  for a in annotations))
        sec_names = list(dict.fromkeys(s[2] for s in sections))

        self.color_var.set("All Colors")
        self.color_menu["values"] = ["All Colors"] + colors

        self.type_var.set("All Types")
        self.type_menu["values"] = ["All Types"] + types

        self.section_var.set("All Sections")
        self.section_menu["values"] = ["All Sections"] + sec_names

        # DOI / Cite button
        self._cite_btn.configure(
            state="normal" if doi else "disabled",
            text=f"Copy BibTeX ({doi[:20]}…)" if doi and len(doi) > 20
                 else (f"Copy BibTeX ({doi})" if doi else "Copy BibTeX"),
        )

        name = Path(self.pdf_path).name if self.pdf_path else "PDF"
        self.drop_label.configure(
            text=f"\U0001f4c4  {name}", fg="#1C1C1E",
        )
        self._refresh_display()

    def _close_pdf(self):
        self.annotations = []
        self.metadata    = {}
        self.doi         = None
        self.pdf_path    = None
        self.title("Pdf-Mithra")
        self.drop_label.configure(
            text="Drag & drop a PDF here, or click Open PDF", fg="#636366",
        )
        self._cite_btn.configure(state="disabled", text="Copy BibTeX")
        self._reset_filters()
        self._refresh_display()

    # ── Save As ───────────────────────────────────────────────────────────────
    def _save_as(self):
        if not self.annotations:
            return
        fmt = self.fmt_var.get()
        ext_map = {"CSV": ".csv", "HTML Report": ".html"}
        ext = ext_map.get(fmt, ".md")

        stem = Path(self.pdf_path).stem if self.pdf_path else "annotations"
        path = filedialog.asksaveasfilename(
            defaultextension=ext,
            initialfile=f"{stem}{ext}",
            filetypes=[
                ("Markdown", "*.md"), ("CSV", "*.csv"),
                ("HTML", "*.html"), ("Text", "*.txt"),
            ],
        )
        if not path:
            return
        content = _get_export_content(
            self._filtered(), fmt, self.metadata, self.color_meanings
        )
        Path(path).write_text(content, encoding="utf-8")
        self._show_feedback(f"Saved to {Path(path).name}")

    # ── Copy ──────────────────────────────────────────────────────────────────
    def _copy_to_clipboard(self):
        if not self.annotations:
            return
        fmt     = self.fmt_var.get()
        content = _get_export_content(
            self._filtered(), fmt, self.metadata, self.color_meanings
        )
        self.clipboard_clear()
        self.clipboard_append(content)
        self._show_feedback("Copied!")

    def _copy_bibtex(self):
        if not self.doi:
            return
        self._show_feedback("Fetching citation…")
        threading.Thread(target=self._do_fetch_bibtex, daemon=True).start()

    def _do_fetch_bibtex(self):
        try:
            bib = fetch_bibtex(self.doi)
            self.after(0, lambda: (
                self.clipboard_clear(),
                self.clipboard_append(bib),
                self._show_feedback("BibTeX copied!"),
            ))
        except Exception as exc:
            self.after(0, self._show_feedback, f"Error: {exc}")

    # ── Color Meanings dialog ─────────────────────────────────────────────────
    def _show_meanings_dialog(self):
        dlg = tk.Toplevel(self)
        dlg.title("Color Meanings")
        dlg.resizable(False, False)
        dlg.grab_set()

        ttk.Label(dlg, text="Apply preset:").grid(row=0, column=0, padx=12, pady=(12,4), sticky="w")
        preset_var = tk.StringVar(value="— choose —")
        preset_cb  = ttk.Combobox(dlg, textvariable=preset_var,
                                   values=["— choose —"] + list(MEANING_PRESETS),
                                   state="readonly", width=22)
        preset_cb.grid(row=0, column=1, columnspan=2, padx=(0,12), pady=(12,4), sticky="w")

        entries: dict[str, tk.StringVar] = {}
        colors_to_show = [c for c in COLOR_HEX if c != "Unknown"]
        for i, color in enumerate(colors_to_show, start=1):
            hex_val = COLOR_HEX[color]
            dot = tk.Label(dlg, bg=hex_val, width=2)
            dot.grid(row=i, column=0, padx=(12,4), pady=3, sticky="e")
            ttk.Label(dlg, text=color, width=8).grid(row=i, column=1, sticky="w")
            var = tk.StringVar(value=self.color_meanings.get(color, ""))
            ttk.Entry(dlg, textvariable=var, width=24).grid(row=i, column=2, padx=(0,12), pady=3)
            entries[color] = var

        def apply_preset(*_):
            preset = preset_var.get()
            if preset in MEANING_PRESETS:
                for color, var in entries.items():
                    var.set(MEANING_PRESETS[preset].get(color, ""))

        preset_cb.bind("<<ComboboxSelected>>", apply_preset)

        def save():
            for color, var in entries.items():
                val = var.get().strip()
                if val:
                    self.color_meanings[color] = val
                else:
                    self.color_meanings.pop(color, None)
            _save_meanings(self.color_meanings)
            dlg.destroy()
            self._refresh_display()

        btn_row = len(colors_to_show) + 1
        ttk.Button(dlg, text="Save", command=save).grid(
            row=btn_row, column=2, padx=12, pady=12, sticky="e")
        ttk.Button(dlg, text="Cancel", command=dlg.destroy).grid(
            row=btn_row, column=1, pady=12, sticky="e")

    # ── Filters ───────────────────────────────────────────────────────────────
    def _filtered(self) -> list[dict]:
        result = self.annotations
        c = self.color_var.get()
        if c != "All Colors":
            result = [a for a in result if a["color"] == c]
        t = self.type_var.get()
        if t != "All Types":
            result = [a for a in result if a["type"] == t]
        s = self.section_var.get()
        if s != "All Sections":
            result = [a for a in result if a.get("section") == s]
        q = self._search_var.get().strip().lower()
        if q:
            result = [a for a in result if q in a["text"].lower()]
        return result

    def _reset_filters(self):
        self.color_var.set("All Colors")
        self.type_var.set("All Types")
        self.section_var.set("All Sections")
        self._search_var.set("")
        self._refresh_display()

    # ── Display ───────────────────────────────────────────────────────────────
    def _refresh_display(self):
        filtered = self._filtered()
        self.results.configure(state="normal")
        self.results.delete("1.0", "end")

        if not self.annotations:
            self.results.insert("end", "\n\n\nNo PDF loaded.", "empty")
            self.count_label.configure(text="No PDF loaded")
            self.results.configure(state="disabled")
            return

        if not filtered:
            self.results.insert("end", "\n\n\nNo annotations match the current filters.", "empty")
            self.count_label.configure(
                text=f"0 / {len(self.annotations)} annotations shown"
            )
            self.results.configure(state="disabled")
            return

        # Build buckets
        buckets: dict[str, dict] = {}
        order:   list[tuple[str, str]] = []

        for a in filtered:
            if a["type"] == "Highlight":
                key     = a["color"]
                meaning = self.color_meanings.get(a["color"], "")
                display = (
                    f"{COLOR_EMOJI.get(a['color'],'')} {a['color']} Highlights"
                    + (f" ({meaning})" if meaning else "")
                )
            else:
                key     = a["type"]
                display = f"{TYPE_EMOJI.get(a['type'],'')} {a['type']}s"

            if key not in buckets:
                buckets[key] = {"display": display, "color": a.get("color"), "items": []}
                order.append((key, display))
            buckets[key]["items"].append(a)

        for key, display in order:
            bucket = buckets[key]
            items  = bucket["items"]
            color  = bucket["color"]
            tag    = f"hdr_{color}" if color in COLOR_HEX else "hdr_default"

            self.results.insert("end",
                f"{'─' * 3} {display} ({len(items)}) {'─' * 3}\n", tag)

            for a in sorted(items, key=lambda x: x["page"]):
                self.results.insert("end", f"  [Page {a['page']}] ", "page_lbl")
                if a.get("section"):
                    self.results.insert("end", f"§ {a['section']}  ", "sec_lbl")
                self.results.insert("end", f'"{a["text"]}"\n', "body")

            self.results.insert("end", "\n")

        total  = len(self.annotations)
        shown  = len(filtered)
        self.count_label.configure(
            text=f"Total: {total} annotations" if shown == total
            else f"{shown} / {total} annotations shown"
        )
        self.results.configure(state="disabled")

    def _show_error(self, msg: str):
        self.results.configure(state="normal")
        self.results.delete("1.0", "end")
        self.results.insert("end", f"\n\n\nError: {msg}", "empty")
        self.results.configure(state="disabled")
        self.count_label.configure(text="Error loading PDF")
        self.drop_label.configure(
            text="Drag & drop a PDF here, or click Open PDF", fg="#636366",
        )

    def _show_feedback(self, msg: str):
        self.feedback_label.configure(text=msg)
        self.after(3000, lambda: self.feedback_label.configure(text=""))


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = App()
    app.mainloop()
