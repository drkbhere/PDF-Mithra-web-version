#!/usr/bin/env python3
"""Extract PDF annotations, highlights, and comments to Markdown on the clipboard."""

import argparse
import sys

import fitz  # PyMuPDF
import pyperclip

# Annotation type codes in PyMuPDF
HIGHLIGHT = 8
STICKY_NOTE = 0  # Text (sticky note)
FREE_TEXT = 2

ANNOT_LABELS = {
    HIGHLIGHT: "Highlight",
    STICKY_NOTE: "Comment",
    FREE_TEXT: "Comment",
}


def extract_annotations(pdf_path: str) -> list[dict]:
    """Parse a PDF and return a list of annotation dicts."""
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        print(f"Error: Could not open '{pdf_path}': {exc}", file=sys.stderr)
        sys.exit(1)

    annotations = []

    for page_num, page in enumerate(doc, start=1):
        for annot in page.annots() or []:
            annot_type = annot.type[0]

            if annot_type not in ANNOT_LABELS:
                continue

            label = ANNOT_LABELS[annot_type]
            text = ""

            if annot_type == HIGHLIGHT:
                # Extract the text under the highlight quads
                quads = annot.vertices
                if quads:
                    quad_count = len(quads) // 4
                    for i in range(quad_count):
                        quad = fitz.Quad(quads[i * 4 : i * 4 + 4])
                        text += page.get_text("text", clip=quad.rect).strip() + " "
                    text = text.strip()
                # Include the pop-up comment if one exists alongside the highlight
                comment = annot.info.get("content", "").strip()
                if comment:
                    text = f"{text}  \n  > *Note: {comment}*" if text else comment
            else:
                # Sticky note / free-text — the content IS the annotation
                text = annot.info.get("content", "").strip()

            if not text:
                continue

            annotations.append({"page": page_num, "type": label, "text": text})

    doc.close()
    return annotations


def format_markdown(annotations: list[dict]) -> str:
    """Turn annotation dicts into a Markdown bullet list."""
    lines = []
    for a in annotations:
        lines.append(f'- [Page {a["page"]} - {a["type"]}]: "{a["text"]}"')
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Extract PDF annotations and copy them to the clipboard as Markdown."
    )
    parser.add_argument("pdf", help="Path to the PDF file")
    args = parser.parse_args()

    annotations = extract_annotations(args.pdf)

    if not annotations:
        print("No annotations found in this PDF.")
        sys.exit(0)

    md = format_markdown(annotations)

    try:
        pyperclip.copy(md)
        clipboard_ok = True
    except pyperclip.PyperclipException:
        clipboard_ok = False

    # Always print the Markdown to stdout so the user can see it
    print(md)
    print()

    count = len(annotations)
    if clipboard_ok:
        print(f"Extracted {count} annotation(s) and copied to clipboard.")
    else:
        print(
            f"Extracted {count} annotation(s). "
            "Could not copy to clipboard (no clipboard mechanism found)."
        )


if __name__ == "__main__":
    main()
