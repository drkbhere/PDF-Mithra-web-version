"""Colour constants, mappings, and distance-based name resolution."""

import math

# ── RGB float tuples (as used by PyMuPDF) ────────────────────────────────────
COLOR_MAP: dict[str, tuple[float, float, float]] = {
    "Yellow": (1.0, 1.0, 0.0),
    "Green":  (0.0, 1.0, 0.0),
    "Blue":   (0.0, 0.0, 1.0),
    "Pink":   (1.0, 0.0, 1.0),
    "Orange": (1.0, 0.65, 0.0),
    "Purple": (0.5, 0.0, 0.5),
    "Red":    (1.0, 0.0, 0.0),
}

# ── Hex codes for UI rendering ───────────────────────────────────────────────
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

# ── Emoji for terminal / Markdown output ─────────────────────────────────────
COLOR_EMOJI: dict[str, str] = {
    "Yellow":  "\U0001f7e1",
    "Green":   "\U0001f7e2",
    "Blue":    "\U0001f535",
    "Pink":    "\U0001fa77",
    "Orange":  "\U0001f7e0",
    "Purple":  "\U0001f7e3",
    "Red":     "\U0001f534",
    "Unknown": "\u26aa",
}

TYPE_EMOJI: dict[str, str] = {
    "Highlight": "\U0001f4dd",
    "Comment":   "\U0001f4ac",
    "Underline": "\u2015",
    "Strikeout": "\u2716",
    "Squiggly":  "\u3030",
}

# ── Semantic presets for highlight colours ────────────────────────────────────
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


def _color_distance(c1: tuple, c2: tuple) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(c1, c2)))


def rgb_to_color_name(rgb: tuple | None, threshold: float = 0.6) -> str:
    """Map an (r, g, b) float tuple to the nearest named colour."""
    if rgb is None:
        return "Unknown"
    best_name, best_dist = "Unknown", float("inf")
    for name, ref in COLOR_MAP.items():
        d = _color_distance(rgb, ref)
        if d < best_dist:
            best_name, best_dist = name, d
    return best_name if best_dist < threshold else "Unknown"
