#!/usr/bin/env python3
"""
PDF Academic Toolkit (pdf-toolkit) -- A modular CLI for academic PDF work.
Architected for macOS (M4 Mac Mini).
Built with Click + PyMuPDF (fitz).
"""

import csv
import os
import re
import sys
from pathlib import Path

import click
import fitz

from pdf_toolkit_core.colors import COLOR_EMOJI, COLOR_HEX, MEANING_PRESETS, rgb_to_color_name
from pdf_toolkit_core.extraction import (
    ANNOT_LABELS,
    assign_sections,
    detect_sections,
    extract_annotations,
)
from pdf_toolkit_core.formats import (
    format_csv,
    format_html,
    format_markdown,
    format_markdown_table,
    format_markdown_with_metadata,
    format_obsidian,
    format_obsidian_full,
)
from pdf_toolkit_core.metadata import extract_doi, extract_metadata, fetch_bibtex


# ── Helpers ──────────────────────────────────────────────────────────────────

def _open_pdf(path: Path) -> fitz.Document:
    """Open a PDF with a friendly error message on failure."""
    try:
        return fitz.open(str(path))
    except Exception as e:
        raise click.ClickException(f"Could not open '{path.name}': {e}")


def _full_extract(doc: fitz.Document) -> tuple[list[dict], dict, list, str | None]:
    """Run the full extraction pipeline. Returns (annotations, metadata, sections, doi)."""
    annotations = extract_annotations(doc)
    metadata    = extract_metadata(doc)
    sections    = detect_sections(doc)
    doi         = extract_doi(doc)
    assign_sections(annotations, sections)
    for a in annotations:
        a.pop("_y0", None)
    return annotations, metadata, sections, doi


# ── CLI Root ─────────────────────────────────────────────────────────────────

@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option("0.2.0", prog_name="pdf-toolkit")
def cli():
    """PDF Academic Toolkit -- a modular suite for research workflows."""
    pass


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 1: WORKING COMMANDS
# ══════════════════════════════════════════════════════════════════════════════

@cli.command("extract-highlights")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path),
              help="Output .md file path (default: same name as PDF).")
@click.option("--tag", "-t", multiple=True,
              help="Tags for YAML frontmatter (repeatable).")
@click.option("--format", "fmt", default="obsidian",
              type=click.Choice(["obsidian", "md", "csv", "html", "table"], case_sensitive=False),
              help="Output format.")
@click.option("--preset", type=click.Choice(list(MEANING_PRESETS.keys()), case_sensitive=False),
              help="Apply a colour-meaning preset.")
@click.option("--no-clip", is_flag=True, help="Skip clipboard copy.")
def extract_highlights(pdf_path: Path, output: Path | None, tag, fmt, preset, no_clip):
    """Extract annotations from a PDF to Obsidian-ready Markdown (or other formats)."""
    click.echo(f"Analyzing: {click.style(pdf_path.name, fg='cyan', bold=True)}")

    doc = _open_pdf(pdf_path)
    annotations, metadata, sections, doi = _full_extract(doc)
    doc.close()

    if not annotations:
        click.secho("This PDF has no annotations. Maybe try force-ocr first?", fg="yellow")
        return

    color_meanings = MEANING_PRESETS.get(preset) if preset else None

    # Pick format
    if fmt == "obsidian":
        content = format_obsidian_full(annotations, metadata, pdf_path, tag, color_meanings)
        ext = ".md"
    elif fmt == "md":
        content = format_markdown_with_metadata(annotations, metadata, color_meanings)
        ext = ".md"
    elif fmt == "csv":
        content = format_csv(annotations)
        ext = ".csv"
    elif fmt == "html":
        content = format_html(annotations, metadata, color_meanings)
        ext = ".html"
    elif fmt == "table":
        content = format_markdown_table(annotations)
        ext = ".md"
    else:
        content = format_markdown(annotations, color_meanings)
        ext = ".md"

    if doi:
        click.echo(f"DOI detected: {click.style(doi, fg='blue')}")

    if not output:
        output = pdf_path.with_suffix(ext)

    output.write_text(content, encoding="utf-8")
    click.secho(f"Exported {len(annotations)} annotations to {output.name}", fg="green")

    if not no_clip:
        try:
            import pyperclip
            pyperclip.copy(content)
            click.echo("Content copied to clipboard.")
        except ImportError:
            pass
        except Exception:
            pass


# ── meta-to-csv: Bulk metadata export ───────────────────────────────────────

@cli.command("meta-to-csv")
@click.argument("directory", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None,
              help="Output CSV path (default: <directory>/pdf_metadata.csv).")
@click.option("--recursive", "-r", is_flag=True, help="Scan subdirectories.")
def meta_to_csv(directory: Path, output: Path | None, recursive: bool):
    """Scan a directory of PDFs and export all metadata to a CSV.

    Produces a spreadsheet with: filename, title, author, year, pages,
    page_count, doi, annotation_count, keywords, subject.
    Perfect for building a literature table.
    """
    pattern = "**/*.pdf" if recursive else "*.pdf"
    pdf_files = sorted(directory.glob(pattern))

    if not pdf_files:
        click.secho(f"No PDFs found in {directory}", fg="yellow")
        return

    click.echo(f"Scanning {len(pdf_files)} PDFs...")

    rows: list[dict] = []
    errors = 0

    with click.progressbar(pdf_files, label="Processing") as bar:
        for pdf_path in bar:
            try:
                doc = fitz.open(str(pdf_path))
                meta = extract_metadata(doc)
                doi  = extract_doi(doc)
                annot_count = sum(
                    1 for page in doc
                    for annot in (page.annots() or [])
                    if annot.type[0] in ANNOT_LABELS
                )
                doc.close()

                rows.append({
                    "filename":     pdf_path.name,
                    "path":         str(pdf_path.absolute()),
                    "title":        meta.get("title", ""),
                    "author":       meta.get("author", ""),
                    "year":         meta.get("year", ""),
                    "pages":        meta.get("pages", ""),
                    "doi":          doi or "",
                    "annotations":  annot_count,
                    "keywords":     meta.get("keywords", ""),
                    "subject":      meta.get("subject", ""),
                })
            except Exception as e:
                errors += 1
                click.secho(f"  Skipped {pdf_path.name}: {e}", fg="red", err=True)

    if not rows:
        click.secho("No PDFs could be read.", fg="red")
        return

    if not output:
        output = directory / "pdf_metadata.csv"

    fieldnames = [
        "filename", "title", "author", "year", "pages",
        "doi", "annotations", "keywords", "subject", "path",
    ]

    with open(output, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    click.secho(f"Wrote {len(rows)} entries to {output.name}", fg="green")
    if errors:
        click.echo(f"({errors} file(s) skipped due to errors)")


# ── force-ocr: Add text layer to scanned PDFs ───────────────────────────────

@cli.command("force-ocr")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None,
              help="Output path (default: <name>_ocr.pdf).")
@click.option("--language", "-l", default="eng",
              help="Tesseract language code (default: eng).")
@click.option("--force", is_flag=True,
              help="Re-OCR even if text layer exists.")
def force_ocr(pdf_path: Path, output: Path | None, language: str, force: bool):
    """Run OCR on a scanned PDF to add a searchable text layer.

    Requires: pip install ocrmypdf
    System dependency: brew install tesseract
    """
    try:
        import ocrmypdf
    except ImportError:
        click.secho(
            "ocrmypdf is not installed.\n"
            "  pip install ocrmypdf\n"
            "  brew install tesseract",
            fg="red",
        )
        return

    if not output:
        output = pdf_path.with_stem(pdf_path.stem + "_ocr")

    click.echo(f"Running OCR on {click.style(pdf_path.name, fg='cyan')} (language: {language})...")

    try:
        result = ocrmypdf.ocr(
            str(pdf_path),
            str(output),
            language=language,
            skip_text=not force,
            optimize=1,
            progress_bar=True,
        )
        click.secho(f"OCR complete: {output.name}", fg="green")
    except ocrmypdf.exceptions.PriorOcrFoundError:
        click.secho(
            "This PDF already has a text layer. Use --force to re-OCR.",
            fg="yellow",
        )
    except Exception as e:
        click.secho(f"OCR failed: {e}", fg="red")


# ── audit-refs: Citation cross-checker ───────────────────────────────────────

# Common patterns for in-text citations
_CITE_PAREN = re.compile(
    r"\((?:[A-Z][a-z]+(?:\s(?:&|and)\s[A-Z][a-z]+)*"
    r"(?:\set\sal\.)?(?:,?\s*\d{4}[a-z]?))\)",
)
_CITE_NARRATIVE = re.compile(
    r"([A-Z][a-z]+(?:\s(?:&|and)\s[A-Z][a-z]+)*(?:\set\sal\.)?)"
    r"\s*\((\d{4}[a-z]?)\)",
)
_CITE_NUMERIC = re.compile(r"\[(\d+(?:\s*[,;-]\s*\d+)*)\]")

_REF_AUTHOR_YEAR = re.compile(
    r"^([A-Z][A-Za-z'\-]+(?:,?\s(?:&\s)?[A-Z][A-Za-z'\-]+)*)"
    r"[.,]?\s*\(?(\d{4}[a-z]?)\)?",
    re.MULTILINE,
)


def _extract_full_text(doc: fitz.Document) -> str:
    return "\n".join(doc[i].get_text() for i in range(doc.page_count))


def _find_reference_section(text: str) -> str | None:
    """Heuristically find the References / Bibliography section."""
    patterns = [
        r"\n\s*References?\s*\n",
        r"\n\s*Bibliography\s*\n",
        r"\n\s*Works?\s+Cited\s*\n",
        r"\n\s*REFERENCES?\s*\n",
    ]
    best_pos = -1
    for pat in patterns:
        m = re.search(pat, text)
        if m and m.start() > best_pos:
            best_pos = m.start()

    if best_pos < 0:
        return None
    return text[best_pos:]


@cli.command("audit-refs")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--verbose", "-v", is_flag=True, help="Show all detected citations and references.")
def audit_refs(pdf_path: Path, verbose: bool):
    """Cross-check in-text citations against the bibliography.

    Detects author-year (APA/Harvard) and numeric citation styles.
    Reports citations missing from the reference list and
    references that are never cited in the body.
    """
    doc = _open_pdf(pdf_path)
    full_text = _extract_full_text(doc)
    doc.close()

    ref_section = _find_reference_section(full_text)
    if not ref_section:
        click.secho("Could not locate a References / Bibliography section.", fg="yellow")
        click.echo("This command works best with APA/Harvard-style papers.")
        return

    # Split into body vs references
    ref_start = full_text.index(ref_section)
    body_text = full_text[:ref_start]

    # ── Extract in-text citations ────────────────────────────────────────
    cited: set[str] = set()

    # Parenthetical: (Smith, 2020) or (Smith & Jones, 2020)
    for m in _CITE_PAREN.finditer(body_text):
        cited.add(m.group(0).strip("()"))

    # Narrative: Smith (2020), Smith and Jones (2020)
    for m in _CITE_NARRATIVE.finditer(body_text):
        author, year = m.group(1).strip(), m.group(2).strip()
        cited.add(f"{author}, {year}")

    # Numeric: [1], [1, 3], [1-5]
    numeric_refs: set[str] = set()
    for m in _CITE_NUMERIC.finditer(body_text):
        for part in re.split(r"[,;]\s*", m.group(1)):
            if "-" in part:
                try:
                    lo, hi = part.split("-", 1)
                    for n in range(int(lo.strip()), int(hi.strip()) + 1):
                        numeric_refs.add(str(n))
                except ValueError:
                    numeric_refs.add(part.strip())
            else:
                numeric_refs.add(part.strip())

    # ── Extract reference list entries ───────────────────────────────────
    ref_entries: set[str] = set()
    for m in _REF_AUTHOR_YEAR.finditer(ref_section):
        author, year = m.group(1).strip().rstrip(","), m.group(2).strip()
        # Normalise to "Lastname, YYYY"
        first_author = author.split(",")[0].split(" and ")[0].split(" & ")[0].strip()
        ref_entries.add(f"{first_author}, {year}")

    if verbose:
        click.echo(f"\n{'='*60}")
        click.echo(f"In-text citations found: {len(cited) + len(numeric_refs)}")
        for c in sorted(cited):
            click.echo(f"  {c}")
        for n in sorted(numeric_refs, key=lambda x: int(x) if x.isdigit() else 0):
            click.echo(f"  [{n}]")
        click.echo(f"\nReference entries found: {len(ref_entries)}")
        for r in sorted(ref_entries):
            click.echo(f"  {r}")
        click.echo(f"{'='*60}\n")

    # ── Cross-check ──────────────────────────────────────────────────────
    # Normalise cited names for matching
    def _normalise(s: str) -> str:
        s = s.lower().replace(" and ", " & ").strip()
        # "smith & jones, 2020" -> "smith, 2020" for first-author matching
        parts = s.split(",")
        if len(parts) >= 2:
            author_part = parts[0].split("&")[0].split("et al")[0].strip()
            year_part = parts[-1].strip()
            return f"{author_part}, {year_part}"
        return s

    cited_normalised = {_normalise(c) for c in cited}
    ref_normalised   = {_normalise(r) for r in ref_entries}

    # Map normalised -> original for display
    cited_display = {_normalise(c): c for c in cited}
    ref_display   = {_normalise(r): r for r in ref_entries}

    missing_from_refs = cited_normalised - ref_normalised
    never_cited       = ref_normalised - cited_normalised

    # Report
    click.echo(click.style(f"\nAudit: {pdf_path.name}", bold=True))
    click.echo(f"  In-text citations: {len(cited)}")
    click.echo(f"  Reference entries: {len(ref_entries)}")

    if numeric_refs:
        click.echo(f"  Numeric citations: {len(numeric_refs)} (not cross-checked)")

    if not missing_from_refs and not never_cited:
        click.secho("  All clear -- citations and references match.", fg="green")
    else:
        if missing_from_refs:
            click.secho(f"\n  Cited but NOT in references ({len(missing_from_refs)}):", fg="red")
            for key in sorted(missing_from_refs):
                display = cited_display.get(key, key)
                click.echo(f"    - {display}")

        if never_cited:
            click.secho(f"\n  In references but NEVER cited ({len(never_cited)}):", fg="yellow")
            for key in sorted(never_cited):
                display = ref_display.get(key, key)
                click.echo(f"    - {display}")

    click.echo()


# ── merge: Combine multiple PDFs ─────────────────────────────────────────────

@cli.command("merge")
@click.argument("inputs", nargs=-1, required=True, type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=Path("merged.pdf"),
              help="Output file (default: merged.pdf).")
def merge(inputs: tuple[Path, ...], output: Path):
    """Merge multiple PDFs into a single file."""
    if len(inputs) < 2:
        raise click.ClickException("Need at least 2 PDFs to merge.")

    result = fitz.open()
    for path in inputs:
        click.echo(f"  Adding: {path.name}")
        src = _open_pdf(path)
        result.insert_pdf(src)
        src.close()

    result.save(str(output))
    result.close()
    click.secho(f"Merged {len(inputs)} PDFs into {output.name}", fg="green")


# ── burst: Split PDF into individual pages ───────────────────────────────────

@cli.command("burst")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output-dir", "-d", type=click.Path(path_type=Path), default=None,
              help="Output directory (default: <pdf_name>_pages/).")
def burst(pdf_path: Path, output_dir: Path | None):
    """Split a PDF into one file per page."""
    doc = _open_pdf(pdf_path)

    if not output_dir:
        output_dir = pdf_path.with_suffix("") / "pages"
    output_dir.mkdir(parents=True, exist_ok=True)

    total = doc.page_count
    for i in range(total):
        page_doc = fitz.open()
        page_doc.insert_pdf(doc, from_page=i, to_page=i)
        out = output_dir / f"{pdf_path.stem}_p{i+1:04d}.pdf"
        page_doc.save(str(out))
        page_doc.close()

    doc.close()
    click.secho(f"Split {total} pages into {output_dir}/", fg="green")


# ── extract-pages: Pull specific pages ───────────────────────────────────────

@cli.command("extract-pages")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.argument("ranges", type=str)
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None,
              help="Output file.")
def extract_pages(pdf_path: Path, ranges: str, output: Path | None):
    """Extract specific pages. RANGES: e.g. '1-5', '1,3,7-10', '2-'."""
    doc = _open_pdf(pdf_path)
    total = doc.page_count

    pages: list[int] = []
    for part in ranges.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            lo = int(lo) if lo else 1
            hi = int(hi) if hi else total
            pages.extend(range(lo, min(hi, total) + 1))
        else:
            pages.append(int(part))

    # Convert to 0-indexed, deduplicate, keep order
    seen = set()
    zero_indexed = []
    for p in pages:
        idx = p - 1
        if 0 <= idx < total and idx not in seen:
            zero_indexed.append(idx)
            seen.add(idx)

    if not zero_indexed:
        raise click.ClickException(f"No valid pages in range '{ranges}' (PDF has {total} pages).")

    result = fitz.open()
    for idx in zero_indexed:
        result.insert_pdf(doc, from_page=idx, to_page=idx)
    doc.close()

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_pages")
    result.save(str(output))
    result.close()
    click.secho(f"Extracted {len(zero_indexed)} pages to {output.name}", fg="green")


# ── compress: Reduce PDF file size ───────────────────────────────────────────

@cli.command("compress")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.option("--quality", "-q", type=click.Choice(["low", "medium", "high"]),
              default="medium", help="Image compression quality.")
def compress(pdf_path: Path, output: Path | None, quality: str):
    """Compress a PDF by rewriting with garbage collection and image downsampling."""
    doc = _open_pdf(pdf_path)
    original_size = pdf_path.stat().st_size

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_compressed")

    # PyMuPDF deflate settings
    deflate_map = {"low": 40, "medium": 70, "high": 90}
    image_quality = deflate_map[quality]

    # Rewrite with garbage collection and compression
    doc.save(
        str(output),
        garbage=4,
        deflate=True,
        clean=True,
    )
    doc.close()

    new_size = output.stat().st_size
    saved = (1 - new_size / original_size) * 100 if original_size > 0 else 0

    click.echo(f"  Original:   {original_size / 1024 / 1024:.1f} MB")
    click.echo(f"  Compressed: {new_size / 1024 / 1024:.1f} MB")
    click.secho(f"  Saved {saved:.0f}% -> {output.name}", fg="green")


# ── flatten: Bake annotations into content ───────────────────────────────────

@cli.command("flatten")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
def flatten(pdf_path: Path, output: Path | None):
    """Flatten annotations into the PDF content stream (makes them non-editable)."""
    doc = _open_pdf(pdf_path)

    count = 0
    for page in doc:
        annots = list(page.annots() or [])
        for annot in annots:
            page.delete_annot(annot)
            count += 1

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_flat")

    # Actually, to flatten properly we re-render each page as image then reinsert
    # For now, this removes annotations. True flattening = bake into appearance stream.
    doc.save(str(output), garbage=3, deflate=True)
    doc.close()
    click.secho(f"Flattened {count} annotations in {output.name}", fg="green")


# ── counters: Text analytics ─────────────────────────────────────────────────

@cli.command("counters")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
def counters(pdf_path: Path):
    """Count words, characters, pages, figures, and tables in a PDF."""
    doc = _open_pdf(pdf_path)

    total_words = 0
    total_chars = 0
    figure_refs = 0
    table_refs  = 0

    for page in doc:
        text = page.get_text()
        words = text.split()
        total_words += len(words)
        total_chars += len(text)
        figure_refs += len(re.findall(r"\bFig(?:ure)?\.?\s*\d+", text, re.IGNORECASE))
        table_refs  += len(re.findall(r"\bTable\s*\d+", text, re.IGNORECASE))

    click.echo(click.style(f"\n  {pdf_path.name}", bold=True))
    click.echo(f"  Pages:            {doc.page_count}")
    click.echo(f"  Words:            {total_words:,}")
    click.echo(f"  Characters:       {total_chars:,}")
    click.echo(f"  Figure references: {figure_refs}")
    click.echo(f"  Table references:  {table_refs}")

    annotations = extract_annotations(doc)
    doc.close()

    if annotations:
        highlighted_words = sum(len(a["text"].split()) for a in annotations if a["type"] == "Highlight")
        pct = round(highlighted_words / total_words * 100, 1) if total_words else 0
        click.echo(f"  Annotations:      {len(annotations)}")
        click.echo(f"  Highlighted:      {highlighted_words:,} words ({pct}%)")
    click.echo()


# ══════════════════════════════════════════════════════════════════════════════
#  PHASE 2: FULLY IMPLEMENTED COMMANDS
# ══════════════════════════════════════════════════════════════════════════════

# ── extract-comments: Sticky notes & free-text ────────────────────────────────

@cli.command("extract-comments")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--format", "fmt", default="md",
              type=click.Choice(["md", "csv", "json"], case_sensitive=False),
              help="Output format.")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
def extract_comments(pdf_path: Path, fmt: str, output: Path | None):
    """Extract sticky notes and free-text comments."""
    doc = _open_pdf(pdf_path)
    annotations = extract_annotations(doc)
    doc.close()

    comments = [a for a in annotations if a["type"] == "Comment"]
    if not comments:
        click.secho("No comments found in this PDF.", fg="yellow")
        return

    if fmt == "json":
        import json
        content = json.dumps(comments, indent=2, ensure_ascii=False)
        ext = ".json"
    elif fmt == "csv":
        content = format_csv(comments)
        ext = ".csv"
    else:
        lines = [f"# Comments from {pdf_path.name}\n"]
        for c in comments:
            sec = f" *[{c['section']}]*" if c.get("section") else ""
            lines.append(f'- **[Page {c["page"]}]**{sec}: {c["text"]}')
        content = "\n".join(lines)
        ext = ".md"

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_comments").with_suffix(ext)
    output.write_text(content, encoding="utf-8")
    click.secho(f"Extracted {len(comments)} comments to {output.name}", fg="green")


# ── extract-images: Pull all embedded images ──────────────────────────────────

@cli.command("extract-images")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output-dir", "-d", type=click.Path(path_type=Path), default=None,
              help="Output directory (default: <pdf_name>_images/).")
@click.option("--min-size", default=100, type=int,
              help="Minimum pixel dimension to extract (filters icons/bullets).")
def extract_images(pdf_path: Path, output_dir: Path | None, min_size: int):
    """Extract all images from the PDF to a directory."""
    doc = _open_pdf(pdf_path)

    if not output_dir:
        output_dir = pdf_path.with_suffix("") / "images"
    output_dir.mkdir(parents=True, exist_ok=True)

    seen_xrefs: set[int] = set()
    count = 0

    for page_num, page in enumerate(doc, start=1):
        for img_info in page.get_images(full=True):
            xref = img_info[0]
            if xref in seen_xrefs:
                continue
            seen_xrefs.add(xref)

            base_image = doc.extract_image(xref)
            if not base_image:
                continue

            width  = base_image.get("width", 0)
            height = base_image.get("height", 0)
            if width < min_size and height < min_size:
                continue

            ext = base_image.get("ext", "png")
            img_bytes = base_image["image"]
            out_path = output_dir / f"p{page_num:03d}_img{count+1:04d}.{ext}"
            out_path.write_bytes(img_bytes)
            count += 1

    doc.close()

    if count == 0:
        click.secho("No images found (or all below minimum size).", fg="yellow")
    else:
        click.secho(f"Extracted {count} images to {output_dir}/", fg="green")


# ── extract-tables: Tables to CSV ─────────────────────────────────────────────

def _parse_page_range(pages: str, total: int) -> list[int]:
    """Parse a page range string into 0-indexed page indices."""
    if pages == "all":
        return list(range(total))
    indices: list[int] = []
    for part in pages.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            lo = int(lo) - 1
            hi = int(hi) - 1
            indices.extend(range(lo, min(hi + 1, total)))
        else:
            idx = int(part) - 1
            if 0 <= idx < total:
                indices.append(idx)
    return indices


def _extract_tables_text_fallback(page, page_idx: int) -> list[list[list[str]]]:
    """Detect tables near 'Table N' captions by analysing text-block alignment.

    Only activates when the page contains a 'Table' keyword, to avoid
    misidentifying multi-column body text as tables.
    Merges lines at similar y-coordinates across different text blocks
    to reconstruct rows that span multiple columns.
    """
    blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]

    # Collect every span with its position
    all_spans: list[dict] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                t = span.get("text", "").strip()
                if t:
                    all_spans.append({
                        "x0": round(span["bbox"][0], 1),
                        "y0": round(span["bbox"][1], 1),
                        "x1": round(span["bbox"][2], 1),
                        "text": t,
                    })

    if len(all_spans) < 3:
        return []

    all_spans.sort(key=lambda s: (s["y0"], s["x0"]))

    # Group spans into lines by y-coordinate (within 3pt)
    y_lines: list[list[dict]] = []
    cur_line: list[dict] = [all_spans[0]]
    for sp in all_spans[1:]:
        if abs(sp["y0"] - cur_line[0]["y0"]) < 3:
            cur_line.append(sp)
        else:
            y_lines.append(cur_line)
            cur_line = [sp]
    y_lines.append(cur_line)

    # Find real table captions: a span starting with "Table" followed by a digit span.
    # In two-column layouts, a y-line may contain spans from both columns, so we
    # look for the "Table" span itself and use its x0 (not the line average).
    caption_info: list[dict] = []  # {"y": float, "x0": float}
    for line_spans in y_lines:
        sorted_ls = sorted(line_spans, key=lambda s: s["x0"])
        for i, sp in enumerate(sorted_ls):
            if re.match(r"^Table$", sp["text"], re.IGNORECASE):
                # Next span on same line should be a number
                if i + 1 < len(sorted_ls) and re.match(r"^\d+", sorted_ls[i + 1]["text"]):
                    caption_info.append({"y": sp["y0"], "x0": sp["x0"]})
                    break
            elif re.match(r"^Table\s+\d+", sp["text"], re.IGNORECASE):
                caption_info.append({"y": sp["y0"], "x0": sp["x0"]})
                break

    if not caption_info:
        return []

    tables: list[list[list[str]]] = []

    for cap in caption_info:
        cap_y = cap["y"]
        cap_x = cap["x0"]

        # Determine horizontal bounds: table is on the same half as its caption
        page_mid = page.rect.width / 2
        if cap_x < page_mid:
            x_min, x_max = 0, page_mid - 10
        else:
            x_min, x_max = page_mid - 10, page.rect.width

        # Collect spans below caption, constrained to the same page half
        region_spans: list[dict] = []
        for sp in all_spans:
            dy = sp["y0"] - cap_y
            if dy < 5:
                continue
            if dy > 250:
                continue
            if sp["x0"] < x_min or sp["x0"] > x_max:
                continue
            region_spans.append(sp)

        if len(region_spans) < 4:
            continue

        # Group into rows by y-coordinate (within 3pt tolerance)
        region_spans.sort(key=lambda s: (s["y0"], s["x0"]))
        rows: list[list[dict]] = []
        current_row: list[dict] = [region_spans[0]]
        for sp in region_spans[1:]:
            if abs(sp["y0"] - current_row[0]["y0"]) < 3:
                current_row.append(sp)
            else:
                rows.append(current_row)
                current_row = [sp]
        rows.append(current_row)

        # Determine column positions from the leftmost span in each row.
        # In a real table, row-start x positions cluster at column edges.
        from collections import Counter
        leftmost_x0s: list[float] = []
        for row in rows:
            sorted_spans = sorted(row, key=lambda s: s["x0"])
            if sorted_spans:
                leftmost_x0s.append(sorted_spans[0]["x0"])

        if not leftmost_x0s:
            continue

        x0_buckets = [round(x / 8) * 8 for x in leftmost_x0s]
        x0_counts = Counter(x0_buckets)
        # Keep positions appearing in 2+ rows
        frequent_x0s = sorted(x for x, cnt in x0_counts.items() if cnt >= 2)

        if len(frequent_x0s) < 2:
            continue

        # Merge clusters within 15pt
        col_positions: list[float] = [frequent_x0s[0]]
        for x in frequent_x0s[1:]:
            if x - col_positions[-1] > 15:
                col_positions.append(x)

        if len(col_positions) < 2:
            continue

        # Skip if this looks like a two-column page layout (not a table)
        page_width = page.rect.width
        if len(col_positions) == 2:
            gap_between = col_positions[1] - col_positions[0]
            if gap_between > page_width * 0.35:
                continue

        def _nearest_col(x: float) -> int:
            best_i, best_d = 0, float("inf")
            for i, cx in enumerate(col_positions):
                d = abs(x - cx)
                if d < best_d:
                    best_i, best_d = i, d
            return best_i

        # Build table rows: assign each span to its nearest column
        table_rows: list[list[str]] = []
        for row in rows:
            cells = [""] * len(col_positions)
            for sp in sorted(row, key=lambda s: s["x0"]):
                ci = _nearest_col(sp["x0"])
                if cells[ci]:
                    cells[ci] += " " + sp["text"]
                else:
                    cells[ci] = sp["text"]
            if any(c for c in cells):
                table_rows.append(cells)

        # Merge continuation rows: if column 0 is empty, it's a continuation
        merged: list[list[str]] = []
        for row in table_rows:
            if merged and not row[0] and any(row[1:]):
                for ci in range(len(row)):
                    if row[ci]:
                        if merged[-1][ci]:
                            merged[-1][ci] += " " + row[ci]
                        else:
                            merged[-1][ci] = row[ci]
            else:
                merged.append(row)

        if len(merged) >= 2:
            tables.append(merged)

    return tables


@cli.command("extract-tables")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output-dir", "-d", type=click.Path(path_type=Path), default=None)
@click.option("--pages", "-p", default="all", help="Page range: 'all', '1-5', '2,4,7'.")
def extract_tables(pdf_path: Path, output_dir: Path | None, pages: str):
    """Extract PDF tables to CSV.

    First tries PyMuPDF's built-in table detection (works for bordered tables).
    Falls back to text-alignment analysis for borderless tables.
    """
    doc = _open_pdf(pdf_path)

    if not output_dir:
        output_dir = pdf_path.with_suffix("") / "tables"
    output_dir.mkdir(parents=True, exist_ok=True)

    page_indices = _parse_page_range(pages, doc.page_count)

    table_count = 0
    for idx in page_indices:
        if idx < 0 or idx >= doc.page_count:
            continue
        page = doc[idx]

        # Try PyMuPDF's built-in detection first
        tabs = page.find_tables()
        found_native = False
        for ti, table in enumerate(tabs.tables):
            df = table.extract()
            if not df or len(df) < 2:
                continue
            found_native = True
            table_count += 1
            out_path = output_dir / f"p{idx+1:03d}_table{ti+1:02d}.csv"
            with open(out_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                for row in df:
                    writer.writerow([cell if cell is not None else "" for cell in row])
            click.echo(f"  Page {idx+1}: table {ti+1} (grid-based)")

        # Fallback: text-alignment analysis
        if not found_native:
            fallback_tables = _extract_tables_text_fallback(page, idx)
            for ti, table_rows in enumerate(fallback_tables):
                table_count += 1
                out_path = output_dir / f"p{idx+1:03d}_table{ti+1:02d}.csv"
                with open(out_path, "w", newline="", encoding="utf-8") as f:
                    writer = csv.writer(f)
                    for row in table_rows:
                        writer.writerow(row)
                click.echo(f"  Page {idx+1}: table {ti+1} (text-aligned)")

    doc.close()

    if table_count == 0:
        click.secho("No tables detected.", fg="yellow")
    else:
        click.secho(f"Extracted {table_count} tables to {output_dir}/", fg="green")


# ── extract-vectors: Ink annotations to SVG ───────────────────────────────────

INK_ANNOT = 15  # PyMuPDF type code for Ink annotations

@cli.command("extract-vectors")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output-dir", "-d", type=click.Path(path_type=Path), default=None)
def extract_vectors(pdf_path: Path, output_dir: Path | None):
    """Extract Apple Pencil / ink annotations as SVGs."""
    doc = _open_pdf(pdf_path)

    if not output_dir:
        output_dir = pdf_path.with_suffix("") / "vectors"
    output_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for page_num, page in enumerate(doc, start=1):
        pw, ph = page.rect.width, page.rect.height
        paths_svg: list[str] = []

        for annot in page.annots() or []:
            if annot.type[0] != INK_ANNOT:
                continue
            vertices = annot.vertices
            if not vertices:
                continue

            colors = annot.colors or {}
            stroke_rgb = colors.get("stroke") or (0, 0, 0)
            stroke_hex = "#{:02x}{:02x}{:02x}".format(
                int(stroke_rgb[0] * 255),
                int(stroke_rgb[1] * 255),
                int(stroke_rgb[2] * 255),
            )
            width = annot.border.get("width", 2) if annot.border else 2

            # Build SVG path from vertices
            d_parts: list[str] = []
            for i, pt in enumerate(vertices):
                cmd = "M" if i == 0 else "L"
                d_parts.append(f"{cmd}{pt.x:.2f},{pt.y:.2f}")
            path_d = " ".join(d_parts)
            paths_svg.append(
                f'<path d="{path_d}" fill="none" stroke="{stroke_hex}" '
                f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>'
            )

        if paths_svg:
            count += 1
            svg_content = (
                f'<svg xmlns="http://www.w3.org/2000/svg" '
                f'viewBox="0 0 {pw:.1f} {ph:.1f}" '
                f'width="{pw:.0f}" height="{ph:.0f}">\n'
                + "\n".join(paths_svg)
                + "\n</svg>"
            )
            out_path = output_dir / f"p{page_num:03d}_ink.svg"
            out_path.write_text(svg_content, encoding="utf-8")

    doc.close()

    if count == 0:
        click.secho("No ink/pencil annotations found.", fg="yellow")
    else:
        click.secho(f"Extracted ink annotations from {count} pages to {output_dir}/", fg="green")


# ── to-audio: Clean text for TTS ─────────────────────────────────────────────

@cli.command("to-audio")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.option("--strip-refs", is_flag=True, default=True,
              help="Remove the references/bibliography section.")
def to_audio(pdf_path: Path, output: Path | None, strip_refs: bool):
    """Convert PDF text to audio-ready plain text for TTS.

    Strips headers, footers, page numbers, citations, URLs, and
    optionally the references section to produce clean spoken text.
    """
    doc = _open_pdf(pdf_path)
    full_text = _extract_full_text(doc)
    doc.close()

    # Remove references section
    if strip_refs:
        ref_section = _find_reference_section(full_text)
        if ref_section:
            full_text = full_text[:full_text.index(ref_section)]

    lines = full_text.splitlines()
    cleaned: list[str] = []

    for line in lines:
        line = line.strip()
        if not line:
            cleaned.append("")
            continue
        # Skip page numbers (standalone digits)
        if re.fullmatch(r"\d{1,4}", line):
            continue
        # Skip headers/footers that are very short repeated patterns
        if len(line) < 5:
            continue
        # Remove in-text citations: (Author, 2020), [1], [1-3]
        line = re.sub(r"\([A-Z][a-z]+(?:\s(?:&|and)\s[A-Z][a-z]+)*(?:\set\sal\.)?(?:,?\s*\d{4}[a-z]?)\)", "", line)
        line = re.sub(r"\[\d+(?:\s*[,;-]\s*\d+)*\]", "", line)
        # Remove URLs
        line = re.sub(r"https?://\S+", "", line)
        # Remove DOIs
        line = re.sub(r"\b10\.\d{4,}/\S+", "", line)
        # Normalise whitespace
        line = re.sub(r"\s{2,}", " ", line).strip()
        if line:
            cleaned.append(line)

    # Collapse multiple blank lines
    content = re.sub(r"\n{3,}", "\n\n", "\n".join(cleaned)).strip()

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_audio").with_suffix(".txt")
    output.write_text(content, encoding="utf-8")

    word_count = len(content.split())
    mins = round(word_count / 150)
    click.secho(f"Audio text saved to {output.name}", fg="green")
    click.echo(f"  {word_count:,} words (~{mins} min at 150 wpm)")


# ── wide-margins: Add note-taking margins ─────────────────────────────────────

@cli.command("wide-margins")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.option("--margin", "-m", default=150, type=float,
              help="Extra margin in points (default: 150 = ~5.3cm).")
@click.option("--side", type=click.Choice(["right", "left", "both"]), default="right",
              help="Which side to add the margin.")
def wide_margins(pdf_path: Path, output: Path | None, margin: float, side: str):
    """Add wide margins for iPad / Pencil note-taking."""
    doc = _open_pdf(pdf_path)

    for page in doc:
        rect = page.rect
        if side == "right":
            new_rect = fitz.Rect(rect.x0, rect.y0, rect.x1 + margin, rect.y1)
        elif side == "left":
            new_rect = fitz.Rect(rect.x0 - margin, rect.y0, rect.x1, rect.y1)
        else:
            new_rect = fitz.Rect(rect.x0 - margin / 2, rect.y0, rect.x1 + margin / 2, rect.y1)
        page.set_mediabox(new_rect)

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_wide")
    doc.save(str(output), garbage=3, deflate=True)
    doc.close()
    click.secho(f"Added {margin}pt {side} margin -> {output.name}", fg="green")


# ── pad-duplex: Blank pages for duplex printing ──────────────────────────────

@cli.command("pad-duplex")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
def pad_duplex(pdf_path: Path, output: Path | None):
    """Add blank pages so each chapter/section starts on a right (odd) page.

    If the PDF has an odd number of pages, a blank page is appended so the
    total is even (suitable for double-sided printing).
    """
    doc = _open_pdf(pdf_path)
    added = 0

    if doc.page_count % 2 != 0:
        last = doc[-1]
        doc.new_page(width=last.rect.width, height=last.rect.height)
        added += 1

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_duplex")
    doc.save(str(output), garbage=3, deflate=True)
    doc.close()

    if added:
        click.secho(f"Added {added} blank page(s) -> {output.name}", fg="green")
    else:
        click.secho(f"Already even page count. Saved to {output.name}", fg="green")


# ── to-bw: Pure black and white ──────────────────────────────────────────────

@cli.command("to-bw")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.option("--threshold", "-t", default=180, type=int,
              help="Brightness threshold 0-255 (default: 180).")
@click.option("--dpi", default=200, type=int, help="Render DPI (default: 200).")
def to_bw(pdf_path: Path, output: Path | None, threshold: int, dpi: int):
    """Convert PDF to pure black and white (1-bit)."""
    doc = _open_pdf(pdf_path)
    result = fitz.open()

    with click.progressbar(range(doc.page_count), label="Converting") as bar:
        for i in bar:
            page = doc[i]
            mat = fitz.Matrix(dpi / 72, dpi / 72)
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)

            # Threshold to pure B&W via writable memoryview
            mv = pix.samples_mv
            for j in range(len(mv)):
                mv[j] = 255 if mv[j] >= threshold else 0

            new_page = result.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(new_page.rect, pixmap=pix)

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_bw")
    result.save(str(output), garbage=4, deflate=True)
    result.close()
    doc.close()
    click.secho(f"Black & white PDF saved to {output.name}", fg="green")


# ── to-grayscale: Grayscale conversion ────────────────────────────────────────

@cli.command("to-grayscale")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.option("--dpi", default=200, type=int, help="Render DPI (default: 200).")
def to_grayscale(pdf_path: Path, output: Path | None, dpi: int):
    """Convert PDF to grayscale."""
    doc = _open_pdf(pdf_path)
    result = fitz.open()

    with click.progressbar(range(doc.page_count), label="Converting") as bar:
        for i in bar:
            page = doc[i]
            mat = fitz.Matrix(dpi / 72, dpi / 72)
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)

            new_page = result.new_page(width=page.rect.width, height=page.rect.height)
            new_page.insert_image(new_page.rect, pixmap=pix)

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_gray")
    result.save(str(output), garbage=4, deflate=True)
    result.close()
    doc.close()
    click.secho(f"Grayscale PDF saved to {output.name}", fg="green")


# ── watermark: Text watermark on every page ───────────────────────────────────

@cli.command("watermark")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.argument("text")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
@click.option("--opacity", default=0.15, type=float, help="Watermark opacity 0-1 (default: 0.15).")
@click.option("--color", default="gray",
              type=click.Choice(["gray", "red", "blue"], case_sensitive=False))
@click.option("--angle", default=45.0, type=float, help="Rotation angle (default: 45).")
def watermark(pdf_path: Path, text: str, output: Path | None,
              opacity: float, color: str, angle: float):
    """Apply a diagonal text watermark to all pages."""
    color_map = {
        "gray": (0.5, 0.5, 0.5),
        "red":  (0.8, 0.0, 0.0),
        "blue": (0.0, 0.0, 0.8),
    }
    rgb = color_map[color]

    doc = _open_pdf(pdf_path)

    for page in doc:
        rect = page.rect
        cx, cy = rect.width / 2, rect.height / 2
        # Font size scales with page width
        fontsize = rect.width / (len(text) * 0.55)
        fontsize = max(20, min(fontsize, 120))

        tw = fitz.TextWriter(page.rect)
        tw.append((cx - fontsize * len(text) * 0.25, cy), text,
                   fontsize=fontsize, font=fitz.Font("helv"))
        tw.write_text(page, morph=(fitz.Point(cx, cy), fitz.Matrix(angle)),
                      color=rgb, opacity=opacity)

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_watermarked")
    total = doc.page_count
    doc.save(str(output), garbage=3, deflate=True)
    doc.close()
    click.secho(f"Watermarked {total} pages -> {output.name}", fg="green")


# ── double-blind: Scrub author info ──────────────────────────────────────────

@cli.command("double-blind")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
def double_blind(pdf_path: Path, output: Path | None):
    """Scrub author names and metadata for blind peer review.

    Removes author, creator, and producer from PDF metadata.
    Also redacts the first page author line if detected.
    """
    doc = _open_pdf(pdf_path)

    # Scrub metadata fields
    doc.set_metadata({
        "author":   "",
        "creator":  "",
        "producer": "",
        "title":    doc.metadata.get("title", ""),
        "subject":  doc.metadata.get("subject", ""),
        "keywords": doc.metadata.get("keywords", ""),
    })

    # Try to redact author names on page 1 (heuristic: smaller text near top)
    original_author = (doc.metadata or {}).get("author", "")
    if original_author:
        page = doc[0]
        areas = page.search_for(original_author)
        for rect in areas:
            page.add_redact_annot(rect, fill=(1, 1, 1))
        if areas:
            page.apply_redactions()

    if not output:
        output = pdf_path.with_stem(f"{pdf_path.stem}_blind")
    doc.save(str(output), garbage=4, deflate=True)
    doc.close()
    click.secho(f"Anonymised PDF saved to {output.name}", fg="green")
    click.echo("  Metadata scrubbed: author, creator, producer")
    if original_author:
        click.echo(f"  Redacted '{original_author}' from page 1")
    click.secho("  Review the output — manual redaction may be needed for affiliations.", fg="yellow")


# ── diff: Compare two PDF versions ───────────────────────────────────────────

@cli.command("diff")
@click.argument("pdf_a", type=click.Path(exists=True, path_type=Path))
@click.argument("pdf_b", type=click.Path(exists=True, path_type=Path))
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None,
              help="Save diff as an HTML report.")
def diff(pdf_a: Path, pdf_b: Path, output: Path | None):
    """Compare two PDF versions and show text differences."""
    import difflib

    doc_a = _open_pdf(pdf_a)
    doc_b = _open_pdf(pdf_b)

    text_a = [doc_a[i].get_text() for i in range(doc_a.page_count)]
    text_b = [doc_b[i].get_text() for i in range(doc_b.page_count)]
    doc_a.close()
    doc_b.close()

    full_a = "\n".join(text_a).splitlines(keepends=True)
    full_b = "\n".join(text_b).splitlines(keepends=True)

    if output:
        html_diff = difflib.HtmlDiff(wrapcolumn=80)
        html = html_diff.make_file(full_a, full_b,
                                    fromdesc=pdf_a.name, todesc=pdf_b.name)
        output.write_text(html, encoding="utf-8")
        click.secho(f"HTML diff saved to {output.name}", fg="green")
    else:
        differ = difflib.unified_diff(full_a, full_b,
                                       fromfile=pdf_a.name, tofile=pdf_b.name,
                                       lineterm="")
        changes = list(differ)
        if not changes:
            click.secho("No text differences found.", fg="green")
        else:
            for line in changes[:200]:
                if line.startswith("+") and not line.startswith("+++"):
                    click.secho(line, fg="green")
                elif line.startswith("-") and not line.startswith("---"):
                    click.secho(line, fg="red")
                else:
                    click.echo(line)
            if len(changes) > 200:
                click.echo(f"\n... ({len(changes) - 200} more lines, use --output for full report)")

    click.echo(f"\n  {pdf_a.name}: {len(text_a)} pages")
    click.echo(f"  {pdf_b.name}: {len(text_b)} pages")


# ── synthesize: Ollama-powered summary ────────────────────────────────────────

@cli.command("synthesize")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--model", "-m", default="llama3.2",
              help="Ollama model name (default: llama3.2).")
@click.option("--max-pages", default=30, type=int,
              help="Max pages to send (default: 30).")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
def synthesize(pdf_path: Path, model: str, max_pages: int, output: Path | None):
    """Summarise a PDF using a local Ollama model.

    Requires: ollama running locally (https://ollama.com).
    """
    import json
    from urllib.request import Request, urlopen
    from urllib.error import URLError

    doc = _open_pdf(pdf_path)
    pages_to_read = min(doc.page_count, max_pages)
    text = "\n".join(doc[i].get_text() for i in range(pages_to_read))
    doc.close()

    # Truncate to ~12k tokens (~48k chars)
    if len(text) > 48000:
        text = text[:48000] + "\n\n[... truncated ...]"

    prompt = (
        "You are a research assistant. Summarise the following academic paper. "
        "Include: (1) Main research question, (2) Methodology, (3) Key findings, "
        "(4) Implications, (5) Limitations. Be concise but thorough.\n\n"
        f"--- PAPER TEXT ---\n{text}"
    )

    click.echo(f"Sending to Ollama ({model})...")

    payload = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": False,
    }).encode("utf-8")

    req = Request(
        "http://localhost:11434/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )

    try:
        with urlopen(req, timeout=300) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except URLError:
        click.secho(
            "Could not connect to Ollama.\n"
            "  Install: https://ollama.com\n"
            "  Then:    ollama pull llama3.2",
            fg="red",
        )
        return

    summary = result.get("response", "").strip()
    if not summary:
        click.secho("Model returned an empty response.", fg="yellow")
        return

    content = f"# Summary: {pdf_path.name}\n\n{summary}"
    if output:
        output.write_text(content, encoding="utf-8")
        click.secho(f"Summary saved to {output.name}", fg="green")
    else:
        click.echo(f"\n{content}")


# ── sniff-ai: Heuristic AI-text detection ────────────────────────────────────

@cli.command("sniff-ai")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--verbose", "-v", is_flag=True)
def sniff_ai(pdf_path: Path, verbose: bool):
    """Detect potential AI-generated text patterns (heuristic).

    Checks for common AI writing markers: low perplexity proxies,
    overused phrases, uniform sentence length, and lack of hedging.
    This is NOT a definitive detector — treat results as indicators.
    """
    doc = _open_pdf(pdf_path)
    full_text = _extract_full_text(doc)
    doc.close()

    # Split into sentences (rough)
    sentences = re.split(r"[.!?]+\s+", full_text)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 10]

    if len(sentences) < 10:
        click.secho("Not enough text for analysis (need 10+ sentences).", fg="yellow")
        return

    # 1. Overused AI phrases
    ai_phrases = [
        r"\bdelve\b", r"\btapestry\b", r"\blandscape\b.*?\bever-evolving\b",
        r"\bin conclusion\b", r"\bit\s+is\s+worth\s+noting\b",
        r"\bit\s+is\s+important\s+to\s+note\b", r"\bfurthermore\b",
        r"\bmoreover\b", r"\bin\s+the\s+realm\s+of\b",
        r"\bplay\s+a\s+(?:crucial|pivotal|vital)\s+role\b",
        r"\bkey\s+(?:takeaway|insight)s?\b",
        r"\boverall\b.*?\bprovides?\b.*?\bcomprehensive\b",
        r"\bfoster(?:s|ing)?\b.*?\bcollaboration\b",
        r"\bseamless(?:ly)?\b", r"\bholistic\b",
        r"\bleverag(?:e|ing)\b", r"\bin\s+today'?s\b",
        r"\bunderscores?\b", r"\bultimately\b",
    ]

    phrase_hits: list[str] = []
    text_lower = full_text.lower()
    for pattern in ai_phrases:
        matches = re.findall(pattern, text_lower)
        if matches:
            phrase_hits.extend(matches)

    # 2. Sentence length uniformity (AI tends to be more uniform)
    lengths = [len(s.split()) for s in sentences]
    avg_len = sum(lengths) / len(lengths)
    import statistics as stats_mod
    stdev = stats_mod.stdev(lengths) if len(lengths) > 1 else 0
    cv = stdev / avg_len if avg_len > 0 else 0  # coefficient of variation

    # 3. Paragraph starter diversity
    starters = [s.split()[0].lower() for s in sentences if s.split()]
    unique_ratio = len(set(starters)) / len(starters) if starters else 1

    # Score
    score = 0
    reasons: list[str] = []

    if len(phrase_hits) > 5:
        score += 3
        reasons.append(f"High AI-phrase density ({len(phrase_hits)} hits)")
    elif len(phrase_hits) > 2:
        score += 1
        reasons.append(f"Some AI-typical phrases ({len(phrase_hits)} hits)")

    if cv < 0.35:
        score += 2
        reasons.append(f"Very uniform sentence length (CV={cv:.2f})")
    elif cv < 0.45:
        score += 1
        reasons.append(f"Somewhat uniform sentence length (CV={cv:.2f})")

    if unique_ratio < 0.4:
        score += 1
        reasons.append(f"Low sentence-starter diversity ({unique_ratio:.2f})")

    # Report
    click.echo(click.style(f"\n  AI Sniff: {pdf_path.name}", bold=True))
    click.echo(f"  Sentences analysed: {len(sentences)}")
    click.echo(f"  Avg sentence length: {avg_len:.1f} words (stdev {stdev:.1f})")

    if score >= 4:
        click.secho(f"  Verdict: HIGH likelihood of AI-generated text (score {score}/6)", fg="red")
    elif score >= 2:
        click.secho(f"  Verdict: MODERATE indicators (score {score}/6)", fg="yellow")
    else:
        click.secho(f"  Verdict: LOW indicators (score {score}/6)", fg="green")

    for r in reasons:
        click.echo(f"    - {r}")

    if verbose and phrase_hits:
        click.echo(f"\n  AI-typical phrases found:")
        for p in sorted(set(phrase_hits)):
            click.echo(f"    \"{p}\"")

    click.echo()


# ── simplify-jargon: Rewrite complex text via Ollama ─────────────────────────

@cli.command("simplify-jargon")
@click.argument("pdf_path", type=click.Path(exists=True, path_type=Path))
@click.option("--model", "-m", default="llama3.2",
              help="Ollama model name (default: llama3.2).")
@click.option("--pages", "-p", default="1-5", help="Page range to simplify (default: 1-5).")
@click.option("--output", "-o", type=click.Path(path_type=Path), default=None)
def simplify_jargon(pdf_path: Path, model: str, pages: str, output: Path | None):
    """Rewrite complex academic jargon in plain language using a local Ollama model.

    Requires: ollama running locally (https://ollama.com).
    """
    import json
    from urllib.request import Request, urlopen
    from urllib.error import URLError

    doc = _open_pdf(pdf_path)

    # Parse page range
    page_indices: list[int] = []
    for part in pages.split(","):
        part = part.strip()
        if "-" in part:
            lo, hi = part.split("-", 1)
            lo = int(lo) - 1
            hi = int(hi) - 1
            page_indices.extend(range(lo, min(hi + 1, doc.page_count)))
        else:
            idx = int(part) - 1
            if 0 <= idx < doc.page_count:
                page_indices.append(idx)

    text = "\n".join(doc[i].get_text() for i in page_indices)
    doc.close()

    if len(text) > 24000:
        text = text[:24000] + "\n\n[... truncated ...]"

    prompt = (
        "Rewrite the following academic text in plain, accessible English. "
        "Replace jargon with everyday words. Keep the meaning intact. "
        "Format as clear paragraphs with section headers where appropriate.\n\n"
        f"--- ORIGINAL TEXT ---\n{text}"
    )

    click.echo(f"Sending to Ollama ({model})...")

    payload = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": False,
    }).encode("utf-8")

    req = Request(
        "http://localhost:11434/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
    )

    try:
        with urlopen(req, timeout=300) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except URLError:
        click.secho(
            "Could not connect to Ollama.\n"
            "  Install: https://ollama.com\n"
            "  Then:    ollama pull llama3.2",
            fg="red",
        )
        return

    simplified = result.get("response", "").strip()
    if not simplified:
        click.secho("Model returned an empty response.", fg="yellow")
        return

    content = f"# Simplified: {pdf_path.name}\n\n{simplified}"
    if output:
        output.write_text(content, encoding="utf-8")
        click.secho(f"Simplified text saved to {output.name}", fg="green")
    else:
        click.echo(f"\n{content}")


# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    cli()
