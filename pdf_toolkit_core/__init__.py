"""Core library for PDF-Mithra — shared across CLI, GUI, and web."""

from pdf_toolkit_core.colors import (
    COLOR_EMOJI,
    COLOR_HEX,
    COLOR_MAP,
    MEANING_PRESETS,
    rgb_to_color_name,
)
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
from pdf_toolkit_core.metadata import (
    extract_doi,
    extract_metadata,
    fetch_bibtex,
)

__all__ = [
    # colors
    "COLOR_MAP", "COLOR_HEX", "COLOR_EMOJI", "MEANING_PRESETS",
    "rgb_to_color_name",
    # extraction
    "ANNOT_LABELS", "extract_annotations", "detect_sections", "assign_sections",
    # metadata
    "extract_metadata", "extract_doi", "fetch_bibtex",
    # formats
    "format_markdown", "format_markdown_with_metadata", "format_obsidian",
    "format_csv", "format_markdown_table", "format_html",
    "format_obsidian_full",
]
