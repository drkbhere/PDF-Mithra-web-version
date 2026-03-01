# PDF-Mithra — PDF Annotation Extractor

**PDF-Mithra** extracts every highlight, underline, and comment from a PDF and organises them by colour, type, and section — so your reading notes are always one click away.

Available as a **web app** (no install needed) and a **macOS desktop app**.

---

## Try it — Web App

**Live at: [http://69.62.77.71](http://69.62.77.71)**

- Upload any PDF (up to 20 MB)
- Annotations appear as colour-coded cards, grouped by highlight colour
- Filter by colour, type, or keyword
- Copy everything to **Microsoft Word** (rich text) or **Obsidian / Markdown** in one click
- If a DOI is detected, copy a **BibTeX** citation automatically
- 100% free · no account · your file is never stored

---

## macOS Desktop App

### Installation

**Requirements:** Python 3.10+, [PyMuPDF](https://pymupdf.readthedocs.io/)

```bash
git clone https://github.com/YOUR_USERNAME/pdf-mithra.git
cd pdf-mithra
pip install PyMuPDF pyperclip tkinterdnd2
python src/app.py
```

### What it does

| Feature | Detail |
|---|---|
| Drag & drop | Drop a PDF onto the window or use File → Open |
| Colour filters | Filter highlights by colour with one click |
| Section detection | Automatically detects headings and groups annotations under them |
| Export formats | Standard Markdown, Markdown + Metadata, Obsidian Callouts, CSV, Markdown Table, HTML Report |
| Save As | Cmd+S — saves to `.md`, `.csv`, or `.html` |
| Copy for Word | Copies rich text that pastes with formatting intact |
| Copy for Obsidian | Copies Obsidian callout syntax |
| DOI detection | Finds DOIs in the PDF and fetches a BibTeX citation from CrossRef |
| Color Meanings | Label each highlight colour (e.g. Yellow = "Key Argument") with built-in presets for Academic Reading, Book Notes, Code Review |
| Recent files | File → Open Recent |
| Open in Preview | Click any annotation card to open the PDF at that exact page |

### Color Meanings presets

| Preset | Yellow | Green | Blue | Pink | Orange | Purple | Red |
|---|---|---|---|---|---|---|---|
| Academic Reading | Key Argument | Evidence | Definition | Interesting | Method | Theory | Disagree |
| Book Notes | Key Insight | Actionable | Quote | Inspiring | Story/Example | Concept | Warning |
| Code Review | TODO | Good Practice | Documentation | Refactor | Performance | Security | Bug |

---

## macOS Right-Click Finder Service

Extract annotations from any PDF directly from Finder — no app window needed.

### Install

```bash
bash extensions/install_macos_service.sh
```

### Use

1. Right-click any PDF in Finder
2. Choose **Quick Actions → Extract PDF Annotations with PDF-Mithra**
3. Annotations are copied to your clipboard as Markdown
4. Paste into Obsidian, Notion, Word, or any text editor

### Uninstall

```bash
bash extensions/install_macos_service.sh --uninstall
```

The service requires Python 3 with PyMuPDF installed (`pip install PyMuPDF`).

---

## Command-Line Usage

The standalone extractor works without the GUI:

```bash
# Copy annotations to clipboard
python extensions/pdf_mithra_extract.py paper.pdf | pbcopy

# Save as Markdown
python extensions/pdf_mithra_extract.py paper.pdf > notes.md

# Export as CSV
python extensions/pdf_mithra_extract.py paper.pdf --format csv > annotations.csv

# Export as Obsidian callouts
python extensions/pdf_mithra_extract.py paper.pdf --format obsidian > notes.md
```

---

## Self-Hosting the Web App

You can run the web app on your own server.

### Requirements

- Ubuntu 22.04+ (or any Linux with Python 3.10+)
- nginx
- Python 3 with pip

### Deploy

```bash
git clone https://github.com/YOUR_USERNAME/pdf-mithra.git
cd pdf-mithra/web
bash deploy.sh
```

The deploy script:
1. Creates a Python virtual environment
2. Installs dependencies (`fastapi`, `uvicorn`, `PyMuPDF`, `python-multipart`)
3. Installs the systemd service (`pdfmithra.service`)
4. Configures nginx as a reverse proxy

### HTTPS (recommended)

After pointing your domain DNS to the server:

```bash
sudo certbot --nginx -d yourdomain.com
```

### Manage the service

```bash
systemctl status pdfmithra     # check status
systemctl restart pdfmithra    # restart after updates
journalctl -u pdfmithra -f     # live logs
```

### API endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/extract` | Upload a PDF, returns annotations JSON |
| `POST` | `/api/export` | Convert annotations to a chosen format |
| `GET` | `/api/presets` | Colour hex values and meaning presets |
| `GET` | `/api/bibtex?doi=…` | Fetch BibTeX from CrossRef for a DOI |
| `GET` | `/api/stats` | Number of PDFs processed |

---

## Project Structure

```
pdf-mithra/
├── src/
│   ├── app.py               # macOS desktop GUI (tkinter)
│   └── extract.py           # Original CLI entry point
├── web/
│   ├── backend/
│   │   ├── main.py          # FastAPI server (self-contained)
│   │   └── requirements.txt
│   ├── frontend/
│   │   ├── index.html
│   │   ├── style.css
│   │   └── app.js
│   ├── nginx.conf           # Reverse proxy config
│   ├── pdfmithra.service    # systemd unit
│   └── deploy.sh            # One-command deploy script
└── extensions/
    ├── pdf_mithra_extract.py        # Standalone CLI extractor
    └── install_macos_service.sh     # macOS Quick Action installer
```

---

## Supported Annotation Types

| Type | Extracted content |
|---|---|
| Highlight | Selected text (all quads merged) + inline note if present |
| Underline | Selected text |
| Squiggly underline | Selected text |
| Strikethrough | Selected text |
| Sticky note / Comment | Note body text |
| Free text | Text box content |

---

## Roadmap

- [ ] **Unified core package** — consolidate extraction logic into a shared `pdfmithra_core` package used by both the desktop app and web API
- [ ] **Automated tests** — `pytest` suite with sample PDFs (highlights, underlines, scanned, metadata-rich)
- [ ] **Rate limiting** — `slowapi` on the web API to prevent abuse
- [ ] **PDF.js side panel** — click an annotation card to jump to that page in a live PDF preview
- [ ] **Zotero / Mendeley export** — `.ris` and `.bib` export formats
- [ ] **Dark mode** — automatic theme switching on macOS using `darkdetect`
- [ ] **GitHub Actions CI** — lint (`ruff`) and test on every push
- [ ] **Standalone binaries** — PyInstaller builds for macOS (`.app`) and Windows (`.exe`) via GitHub Actions release workflow

---

## Dependencies

| Package | Used for |
|---|---|
| [PyMuPDF](https://pymupdf.readthedocs.io/) | PDF parsing, annotation extraction, thumbnail rendering |
| [FastAPI](https://fastapi.tiangolo.com/) | Web API framework |
| [uvicorn](https://www.uvicorn.org/) | ASGI server |
| [tkinterdnd2](https://github.com/pmgagne/tkinterdnd2) | Drag-and-drop support in the desktop app |
| [pyperclip](https://pyperclip.readthedocs.io/) | Clipboard access in the desktop app |

---

## License

MIT
