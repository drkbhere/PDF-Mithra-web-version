"""Output formatters: Markdown, Obsidian, CSV, HTML, Markdown Table."""

import csv
import io
from pathlib import Path

from pdf_toolkit_core.colors import COLOR_HEX


def _he(s: str) -> str:
    """HTML-escape."""
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ── Markdown ─────────────────────────────────────────────────────────────────

def format_markdown(
    annotations: list[dict],
    color_meanings: dict[str, str] | None = None,
) -> str:
    if not annotations:
        return ""

    cm = color_meanings or {}
    buckets: dict[str, dict] = {}
    order: list[str] = []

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


# ── Markdown + Metadata header ───────────────────────────────────────────────

def format_markdown_with_metadata(
    annotations: list[dict],
    metadata: dict,
    color_meanings: dict[str, str] | None = None,
) -> str:
    lines: list[str] = []
    if metadata.get("title"):
        lines.append(f"# {metadata['title']}")
    if metadata.get("author"):
        lines.append(f"*by {metadata['author']}*")
    lines += [
        "",
        f"**Pages:** {metadata.get('pages', '?')}  "
        f"**Annotations:** {len(annotations)}",
        "",
        "---",
        "",
    ]
    lines.append(format_markdown(annotations, color_meanings))
    return "\n".join(lines)


# ── Obsidian callouts ────────────────────────────────────────────────────────

def format_obsidian(
    annotations: list[dict],
    color_meanings: dict[str, str] | None = None,
) -> str:
    if not annotations:
        return ""
    cm = color_meanings or {}
    lines: list[str] = []
    for a in sorted(annotations, key=lambda x: x["page"]):
        color   = a.get("color", "Unknown")
        meaning = cm.get(color, "")
        callout = meaning.lower().replace(" ", "-") if meaning else color.lower()
        sec     = f"\n> **Section:** {a['section']}" if a.get("section") else ""
        lines.append(f"> [!{callout}]+ {a['type']} -- Page {a['page']}{sec}")
        lines.append(f'> "{a["text"]}"')
        lines.append("")
    return "\n".join(lines)


# ── Obsidian with YAML frontmatter + page links ─────────────────────────────

def format_obsidian_full(
    annotations: list[dict],
    metadata: dict,
    pdf_path: Path,
    tags: list[str] | tuple[str, ...] = (),
    color_meanings: dict[str, str] | None = None,
) -> str:
    """Full Obsidian export: YAML frontmatter + blockquotes with file:// page links."""
    abs_path = pdf_path.absolute()
    file_uri = abs_path.as_uri()

    tag_list = ", ".join(tags) if tags else ""
    frontmatter = (
        f"---\n"
        f'title: "{metadata.get("title", "Untitled")}"\n'
        f'author: "{metadata.get("author", "Unknown")}"\n'
        f"year: {metadata.get('year', '')}\n"
        f"tags: [{tag_list}]\n"
        f'source: "{abs_path}"\n'
        f"pages: {metadata.get('pages', '?')}\n"
        f"annotations: {len(annotations)}\n"
        f"---\n"
    )

    lines = [frontmatter, f"# {metadata.get('title', 'Untitled')}\n"]

    if not annotations:
        lines.append("> No annotations found in this document.\n")
        return "\n".join(lines)

    cm = color_meanings or {}
    current_section = None
    for a in sorted(annotations, key=lambda x: x["page"]):
        sec = a.get("section")
        if sec and sec != current_section:
            lines.append(f"## {sec}\n")
            current_section = sec

        color   = a.get("color", "Unknown")
        meaning = cm.get(color, "")
        prefix  = f"**{meaning}:** " if meaning else ""
        text    = a["text"].replace("\n", " ")
        page    = a["page"]
        link    = f"[Page {page}]({file_uri}#page={page})"

        lines.append(f"> {prefix}{text}")
        lines.append(f"> -- {link}")
        lines.append("")

    return "\n".join(lines)


# ── CSV ──────────────────────────────────────────────────────────────────────

def format_csv(annotations: list[dict]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(
        out, fieldnames=["page", "type", "color", "section", "text"],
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


# ── Markdown Table ───────────────────────────────────────────────────────────

def format_markdown_table(annotations: list[dict]) -> str:
    lines = ["| Page | Type | Color | Section | Text |", "|---|---|---|---|---|"]
    for a in sorted(annotations, key=lambda x: x["page"]):
        text = a["text"].replace("|", "\\|").replace("\n", " ")
        sec  = (a.get("section") or "").replace("|", "\\|")
        lines.append(
            f'| {a["page"]} | {a["type"]} | {a.get("color", "")} | {sec} | {text} |'
        )
    return "\n".join(lines)


# ── HTML Report ──────────────────────────────────────────────────────────────

def format_html(
    annotations: list[dict],
    metadata: dict | None = None,
    color_meanings: dict[str, str] | None = None,
) -> str:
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
            + (f'<span class="sec">{_he(section)}</span>' if section else "")
            + f'</div><div class="cb">{_he(a["text"])}</div></div>'
        )

    colors_in = sorted(set(a.get("color", "Unknown") for a in annotations))
    types_in  = sorted(set(a["type"] for a in annotations))
    pills = "".join(
        f'<button class="pill" data-color="{c}" '
        f'style="--pc:{COLOR_HEX.get(c, "#8E8E93")}">'
        f'<span style="display:inline-block;width:8px;height:8px;border-radius:50%;'
        f'background:{COLOR_HEX.get(c, "#8E8E93")};margin-right:5px"></span>{c}</button>'
        for c in colors_in
    ) + "".join(
        f'<button class="pill" data-type="{t}">{t}</button>' for t in types_in
    )

    author_line = f"by {author} &middot; " if author else ""
    cards = "\n".join(cards_html)

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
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
<div class="meta">{author_line}{pages} pages &middot; {total} annotations</div></header>
<div class="bar">
<input type="search" id="s" placeholder="Search...">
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
