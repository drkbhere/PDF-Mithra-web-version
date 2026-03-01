#!/usr/bin/env python3
"""Pdf-Mithra — standalone CLI annotation extractor.

Usage:
  python pdf_mithra_extract.py <file.pdf> [--format md|obsidian|csv]

Output goes to stdout. Pipe to pbcopy or redirect to a file.

Examples:
  python pdf_mithra_extract.py paper.pdf | pbcopy
  python pdf_mithra_extract.py paper.pdf --format csv > annotations.csv
"""

import csv as csv_module
import io
import math
import re
import statistics
import sys
from pathlib import Path

try:
    import fitz
except ImportError:
    sys.exit("PyMuPDF is required: pip install PyMuPDF")

# ── Annotation type codes ──────────────────────────────────────────────────────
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

# ── Colour constants ───────────────────────────────────────────────────────────
COLOR_MAP: dict[str, tuple[float, float, float]] = {
    "Yellow": (1.0, 1.0, 0.0),
    "Green":  (0.0, 1.0, 0.0),
    "Blue":   (0.0, 0.0, 1.0),
    "Pink":   (1.0, 0.0, 1.0),
    "Orange": (1.0, 0.65, 0.0),
    "Purple": (0.5, 0.0, 0.5),
    "Red":    (1.0, 0.0, 0.0),
}

DOI_RE = re.compile(r"\b(10\.\d{4,}/[^\s\"<>\]\[\)\(,]+)", re.IGNORECASE)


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


def _detect_sections(doc) -> list[tuple[int, float, str]]:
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
    threshold   = median_size * 1.15
    sections: list[tuple[int, float, str]] = []
    for b in spans_data:
        if (b["size"] >= threshold or bool(b["flags"] & 16)) and len(b["text"]) > 2:
            sections.append((b["page"], b["y0"], b["text"][:80]))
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
) -> None:
    if not sections:
        for a in annotations:
            a["section"] = None
        return
    for a in annotations:
        page = a["page"]
        y0   = a.get("_y0", 0)
        current = None
        for s_page, s_y0, s_text in sections:
            if s_page < page or (s_page == page and s_y0 <= y0):
                current = s_text
            elif s_page > page:
                break
        a["section"] = current


def extract_annotations(doc) -> list[dict]:
    annotations: list[dict] = []
    for page_num, page in enumerate(doc, start=1):
        for annot in page.annots() or []:
            annot_type = annot.type[0]
            if annot_type not in ANNOT_LABELS:
                continue
            label  = ANNOT_LABELS[annot_type]
            text   = ""
            colors = annot.colors or {}
            raw_rgb = colors.get("stroke") or colors.get("fill")
            color_name = rgb_to_color_name(tuple(raw_rgb) if raw_rgb else None)
            rect = annot.rect
            y0   = rect.y0 if rect else 0
            if annot_type == HIGHLIGHT:
                quads = annot.vertices
                if quads:
                    for i in range(len(quads) // 4):
                        quad = fitz.Quad(quads[i * 4 : i * 4 + 4])
                        text += page.get_text("text", clip=quad.rect).strip() + " "
                    text = text.strip()
                comment = annot.info.get("content", "").strip()
                if comment:
                    text = (f"{text}\n> Note: {comment}" if text else comment)
            elif annot_type in (UNDERLINE, SQUIGGLY, STRIKEOUT):
                quads = annot.vertices
                if quads:
                    for i in range(len(quads) // 4):
                        quad = fitz.Quad(quads[i * 4 : i * 4 + 4])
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
                "color":   color_name,
                "section": None,
                "_y0":     y0,
            })
    return annotations


def extract_doi(doc) -> str | None:
    meta = doc.metadata or {}
    for val in meta.values():
        if val:
            m = DOI_RE.search(str(val))
            if m:
                return m.group(1).rstrip(".,)")
    for idx in list(range(min(3, doc.page_count))) + ([doc.page_count - 1] if doc.page_count > 3 else []):
        m = DOI_RE.search(doc[idx].get_text())
        if m:
            return m.group(1).rstrip(".,)")
    return None


def format_markdown(annotations: list[dict]) -> str:
    if not annotations:
        return "No annotations found."
    buckets: dict[str, list] = {}
    bucket_order: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        key = a["color"] if a["type"] == "Highlight" else a["type"]
        if key not in buckets:
            bucket_order.append(key)
            buckets[key] = []
        buckets[key].append(a)
    lines: list[str] = []
    for key in bucket_order:
        items = buckets[key]
        display = (f"{key} Highlights" if items[0]["type"] == "Highlight" else f"{key}s")
        lines.append(f"## {display} ({len(items)})")
        lines.append("")
        for a in items:
            sec = f" *[{a['section']}]*" if a.get("section") else ""
            lines.append(f'- **[Page {a["page"]}]**{sec}: "{a["text"]}"')
        lines.append("")
    return "\n".join(lines)


def format_obsidian(annotations: list[dict]) -> str:
    if not annotations:
        return "No annotations found."
    lines: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        color   = a.get("color", "Unknown")
        callout = color.lower()
        sec     = f"\n> **Section:** {a['section']}" if a.get("section") else ""
        lines.append(f"> [!{callout}]+ {a['type']} — Page {a['page']}{sec}")
        lines.append(f'> "{a["text"]}"')
        lines.append("")
    return "\n".join(lines)


def format_csv(annotations: list[dict]) -> str:
    out    = io.StringIO()
    writer = csv_module.DictWriter(out, fieldnames=["page", "type", "color", "section", "text"])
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


def main() -> None:
    args   = sys.argv[1:]
    fmt    = "md"
    paths  = []
    i      = 0
    while i < len(args):
        if args[i] == "--format" and i + 1 < len(args):
            fmt = args[i + 1]
            i += 2
        else:
            paths.append(args[i])
            i += 1

    if not paths:
        print(__doc__, file=sys.stderr)
        sys.exit(1)

    pdf_path = Path(paths[0])
    if not pdf_path.exists():
        sys.exit(f"File not found: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        sys.exit(f"Not a PDF file: {pdf_path}")

    try:
        doc = fitz.open(str(pdf_path))
    except Exception as e:
        sys.exit(f"Could not open PDF: {e}")

    annotations = extract_annotations(doc)
    sections    = _detect_sections(doc)
    doi         = extract_doi(doc)
    _assign_sections(annotations, sections)

    for a in annotations:
        a.pop("_y0", None)

    if fmt == "csv":
        print(format_csv(annotations), end="")
    elif fmt == "obsidian":
        print(format_obsidian(annotations))
    else:
        output = format_markdown(annotations)
        if doi:
            output = f"<!-- DOI: {doi} -->\n\n" + output
        print(output)

    doc.close()


if __name__ == "__main__":
    main()
