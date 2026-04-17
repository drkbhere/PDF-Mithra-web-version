"""Annotation extraction and section detection from PDF documents."""

import statistics

import fitz

from pdf_toolkit_core.colors import rgb_to_color_name

# ── Annotation type codes in PyMuPDF ─────────────────────────────────────────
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


def extract_annotations(doc: fitz.Document) -> list[dict]:
    """Parse all supported annotations from a PDF document.

    Returns a list of dicts with keys:
        page, type, text, color, section (None until assign_sections is called), _y0
    """
    annotations: list[dict] = []

    for page_num, page in enumerate(doc, start=1):
        for annot in page.annots() or []:
            annot_type = annot.type[0]
            if annot_type not in ANNOT_LABELS:
                continue

            label = ANNOT_LABELS[annot_type]
            text  = ""

            colors  = annot.colors or {}
            raw_rgb = colors.get("stroke") or colors.get("fill")
            color   = rgb_to_color_name(tuple(raw_rgb) if raw_rgb else None)

            rect = annot.rect
            y0   = rect.y0 if rect else 0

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

            else:  # Sticky note / free-text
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


def detect_sections(doc: fitz.Document) -> list[tuple[int, float, str]]:
    """Detect section headings by font-size and bold heuristic.

    Returns [(page_num, y0, heading_text), ...] sorted by document order.
    """
    all_sizes: list[float] = []
    spans: list[dict] = []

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
                            "size": size,
                            "flags": flags,
                            "text": text,
                        })

    if not all_sizes:
        return []

    threshold = statistics.median(all_sizes) * 1.15
    sections: list[tuple[int, float, str]] = []
    for s in spans:
        is_heading = s["size"] >= threshold or bool(s["flags"] & 16)
        if is_heading and len(s["text"]) > 2:
            sections.append((s["page"], s["y0"], s["text"][:80]))

    # Deduplicate consecutive identical headings
    unique: list[tuple[int, float, str]] = []
    prev = None
    for sec in sections:
        if sec[2] != prev:
            unique.append(sec)
            prev = sec[2]
    return unique


def assign_sections(
    annotations: list[dict],
    sections: list[tuple[int, float, str]],
) -> None:
    """Mutate each annotation in-place, setting its 'section' key."""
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
