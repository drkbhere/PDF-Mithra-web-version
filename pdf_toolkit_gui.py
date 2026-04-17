#!/usr/bin/env python3
"""
PDF Academic Toolkit - GUI Edition
Architected for macOS (M4 Mac Mini).
Engine: PyMuPDF (fitz) | UI: Tkinter/TTK
"""

import os
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import fitz  # PyMuPDF

from pdf_toolkit_core.colors import COLOR_HEX, MEANING_PRESETS
from pdf_toolkit_core.extraction import ANNOT_LABELS, assign_sections, detect_sections, extract_annotations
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


# ── GUI Application ──────────────────────────────────────────────────────────

class PDFToolkitGUI(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("PDF Academic Toolkit")
        self.geometry("1000x650")
        self.configure(bg="#f5f5f7")

        self.selected_file = None
        self._setup_styles()
        self._build_ui()

    def _setup_styles(self):
        self.style = ttk.Style()
        try:
            self.style.theme_use("aqua")
        except tk.TclError:
            self.style.theme_use("clam")

        self.style.configure("Sidebar.TFrame", background="#e1e1e3")
        self.style.configure("Main.TFrame", background="#f5f5f7")
        self.style.configure("Header.TLabel", font=("SF Pro Display", 16, "bold"),
                             background="#f5f5f7")
        self.style.configure("Status.TLabel", font=("SF Pro Text", 11),
                             foreground="#636366", background="#f5f5f7")

    def _build_ui(self):
        self.main_container = ttk.Frame(self)
        self.main_container.pack(fill="both", expand=True)

        # Sidebar
        self.sidebar = ttk.Frame(self.main_container, width=220, style="Sidebar.TFrame")
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        ttk.Label(self.sidebar, text="TOOLS", font=("SF Pro Text", 10, "bold"),
                  background="#e1e1e3", foreground="#8e8e93").pack(pady=(20, 10), padx=20, anchor="w")

        categories = [
            ("Extract Highlights",  self._show_extraction),
            ("Extract Comments",    self._show_extract_comments),
            ("Extract Images",      self._show_extract_images),
            ("Extract Tables",      self._show_extract_tables),
            ("Merge PDFs",          self._show_merge),
            ("Split / Burst",       self._show_burst),
            ("Compress",            self._show_compress),
            ("Watermark",           self._show_watermark),
            ("Wide Margins",        self._show_wide_margins),
            ("To Grayscale",        self._show_grayscale),
            ("To B&W",              self._show_bw),
            ("Double-Blind",        self._show_double_blind),
            ("PDF Diff",            self._show_diff),
            ("Counters",            self._show_counters),
            ("Audit References",    self._show_audit),
        ]

        self._sidebar_buttons: list[tk.Button] = []
        for text, cmd in categories:
            btn = tk.Button(self.sidebar, text=text, font=("SF Pro Text", 12),
                            bg="#e1e1e3", relief="flat", anchor="w", command=cmd,
                            highlightthickness=0, bd=0, padx=20, pady=6)
            btn.pack(fill="x")
            self._sidebar_buttons.append(btn)

        # Content area
        self.content_area = ttk.Frame(self.main_container, style="Main.TFrame")
        self.content_area.pack(side="right", fill="both", expand=True, padx=30, pady=20)

        self._show_extraction()

    # ── Shared helpers ────────────────────────────────────────────────────

    def _clear_content(self):
        for widget in self.content_area.winfo_children():
            widget.destroy()

    def _header(self, title: str, subtitle: str = ""):
        ttk.Label(self.content_area, text=title, style="Header.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(self.content_area, text=subtitle, style="Status.TLabel",
                      wraplength=550).pack(anchor="w", pady=(2, 15))

    def _file_picker(self, label: str = "Select PDF") -> ttk.Label:
        frame = ttk.Frame(self.content_area, style="Main.TFrame")
        frame.pack(fill="x", pady=8)
        lbl = ttk.Label(frame, text="No file selected", font=("SF Pro Text", 12))
        lbl.pack(side="left")
        ttk.Button(frame, text=label, command=lambda: self._pick_file(lbl)).pack(side="right")
        return lbl

    def _pick_file(self, label: ttk.Label):
        path = filedialog.askopenfilename(filetypes=[("PDF files", "*.pdf")])
        if path:
            self.selected_file = path
            label.config(text=Path(path).name, foreground="#007aff")

    def _pick_files_multi(self, label: ttk.Label, store_attr: str):
        paths = filedialog.askopenfilenames(filetypes=[("PDF files", "*.pdf")])
        if paths:
            setattr(self, store_attr, list(paths))
            label.config(text=f"{len(paths)} files selected", foreground="#007aff")

    def _action_button(self, text: str, command) -> tk.Button:
        btn = tk.Button(self.content_area, text=text, bg="#007aff", fg="white",
                        font=("SF Pro Text", 13, "bold"), relief="flat",
                        padx=20, pady=8, command=command)
        btn.pack(anchor="w", pady=15)
        return btn

    def _log_area(self) -> tk.Text:
        log = tk.Text(self.content_area, height=8, bg="#ffffff", relief="flat",
                      font=("Menlo", 11), padx=10, pady=10)
        log.pack(fill="both", expand=True)
        log.insert("1.0", "Ready.")
        log.config(state="disabled")
        return log

    def _log(self, log_widget: tk.Text, message: str):
        log_widget.config(state="normal")
        log_widget.insert("end", f"\n[{datetime.now().strftime('%H:%M:%S')}] {message}")
        log_widget.see("end")
        log_widget.config(state="disabled")

    def _run_threaded(self, btn: tk.Button, log: tk.Text, func):
        btn.config(state="disabled", text="Processing...")
        self._log(log, "Starting...")

        def wrapper():
            try:
                func()
            except Exception as e:
                self.after(0, lambda: self._log(log, f"Error: {e}"))
            finally:
                self.after(0, lambda: btn.config(state="normal", text=btn.cget("text")))

        threading.Thread(target=wrapper, daemon=True).start()

    # ── Extract Highlights ────────────────────────────────────────────────

    def _show_extraction(self):
        self._clear_content()
        self._header("Extract Highlights",
                     "Extract PDF annotations into formatted Markdown with page links.")
        file_lbl = self._file_picker()

        ttk.Label(self.content_area, text="Format:", font=("SF Pro Text", 11, "bold"),
                  background="#f5f5f7").pack(anchor="w", pady=(10, 3))
        fmt_var = tk.StringVar(value="obsidian")
        fmt_frame = ttk.Frame(self.content_area, style="Main.TFrame")
        fmt_frame.pack(anchor="w")
        for val, label in [("obsidian", "Obsidian"), ("md", "Markdown"),
                           ("csv", "CSV"), ("html", "HTML"), ("table", "Table")]:
            ttk.Radiobutton(fmt_frame, text=label, variable=fmt_var, value=val).pack(side="left", padx=5)

        ttk.Label(self.content_area, text="Preset:", font=("SF Pro Text", 11, "bold"),
                  background="#f5f5f7").pack(anchor="w", pady=(10, 3))
        preset_var = tk.StringVar(value="(none)")
        preset_combo = ttk.Combobox(self.content_area, textvariable=preset_var,
                                     values=["(none)"] + list(MEANING_PRESETS.keys()),
                                     state="readonly", width=25)
        preset_combo.pack(anchor="w")

        ttk.Label(self.content_area, text="Tags (comma-separated):",
                  font=("SF Pro Text", 11, "bold"), background="#f5f5f7").pack(anchor="w", pady=(10, 3))
        tag_entry = ttk.Entry(self.content_area, width=40)
        tag_entry.insert(0, "academic, research")
        tag_entry.pack(anchor="w")

        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            annotations = extract_annotations(doc)
            metadata = extract_metadata(doc)
            sections = detect_sections(doc)
            doi = extract_doi(doc)
            assign_sections(annotations, sections)
            for a in annotations:
                a.pop("_y0", None)
            doc.close()

            if not annotations:
                self.after(0, lambda: self._log(log, "No annotations found."))
                return

            preset = preset_var.get()
            cm = MEANING_PRESETS.get(preset) if preset != "(none)" else None
            fmt = fmt_var.get()
            tags = [t.strip() for t in tag_entry.get().split(",") if t.strip()]

            ext_map = {"obsidian": ".md", "md": ".md", "csv": ".csv", "html": ".html", "table": ".md"}
            if fmt == "obsidian":
                content = format_obsidian_full(annotations, metadata, pdf_path, tags, cm)
            elif fmt == "md":
                content = format_markdown_with_metadata(annotations, metadata, cm)
            elif fmt == "csv":
                content = format_csv(annotations)
            elif fmt == "html":
                content = format_html(annotations, metadata, cm)
            elif fmt == "table":
                content = format_markdown_table(annotations)
            else:
                content = format_markdown(annotations, cm)

            out = pdf_path.with_suffix(ext_map.get(fmt, ".md"))
            out.write_text(content, encoding="utf-8")

            msg = f"Extracted {len(annotations)} annotations to {out.name}"
            if doi:
                msg += f" | DOI: {doi}"
            self.after(0, lambda: self._log(log, msg))
            self.after(0, lambda: messagebox.showinfo("Done", msg))

        btn = self._action_button("Extract", lambda: self._run_threaded(btn, log, run))

    # ── Extract Comments ──────────────────────────────────────────────────

    def _show_extract_comments(self):
        self._clear_content()
        self._header("Extract Comments", "Pull sticky notes and free-text comments.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            annotations = extract_annotations(doc)
            doc.close()
            comments = [a for a in annotations if a["type"] == "Comment"]
            if not comments:
                self.after(0, lambda: self._log(log, "No comments found."))
                return
            lines = [f"# Comments: {pdf_path.name}\n"]
            for c in comments:
                lines.append(f'- **[Page {c["page"]}]**: {c["text"]}')
            content = "\n".join(lines)
            out = pdf_path.with_stem(f"{pdf_path.stem}_comments").with_suffix(".md")
            out.write_text(content, encoding="utf-8")
            self.after(0, lambda: self._log(log, f"Extracted {len(comments)} comments to {out.name}"))

        btn = self._action_button("Extract Comments", lambda: self._run_threaded(btn, log, run))

    # ── Extract Images ────────────────────────────────────────────────────

    def _show_extract_images(self):
        self._clear_content()
        self._header("Extract Images", "Extract all embedded images from a PDF.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            output_dir = pdf_path.with_suffix("") / "images"
            output_dir.mkdir(parents=True, exist_ok=True)
            seen, count = set(), 0
            for pn, page in enumerate(doc, 1):
                for img in page.get_images(full=True):
                    xref = img[0]
                    if xref in seen:
                        continue
                    seen.add(xref)
                    base = doc.extract_image(xref)
                    if not base or (base.get("width", 0) < 100 and base.get("height", 0) < 100):
                        continue
                    ext = base.get("ext", "png")
                    (output_dir / f"p{pn:03d}_img{count+1:04d}.{ext}").write_bytes(base["image"])
                    count += 1
            doc.close()
            self.after(0, lambda: self._log(log, f"Extracted {count} images to {output_dir}/"))

        btn = self._action_button("Extract Images", lambda: self._run_threaded(btn, log, run))

    # ── Extract Tables ────────────────────────────────────────────────────

    def _show_extract_tables(self):
        self._clear_content()
        self._header("Extract Tables", "Detect and export tables as CSV files.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            import csv as csv_mod
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            output_dir = pdf_path.with_suffix("") / "tables"
            output_dir.mkdir(parents=True, exist_ok=True)
            count = 0
            for idx in range(doc.page_count):
                tabs = doc[idx].find_tables()
                for ti, table in enumerate(tabs.tables):
                    df = table.extract()
                    if not df or len(df) < 2:
                        continue
                    count += 1
                    out = output_dir / f"p{idx+1:03d}_table{ti+1:02d}.csv"
                    with open(out, "w", newline="", encoding="utf-8") as f:
                        w = csv_mod.writer(f)
                        for row in df:
                            w.writerow([c if c else "" for c in row])
            doc.close()
            self.after(0, lambda: self._log(log, f"Extracted {count} tables to {output_dir}/"))

        btn = self._action_button("Extract Tables", lambda: self._run_threaded(btn, log, run))

    # ── Merge PDFs ────────────────────────────────────────────────────────

    def _show_merge(self):
        self._clear_content()
        self._header("Merge PDFs", "Combine multiple PDFs into one file.")
        self._merge_files: list[str] = []
        frame = ttk.Frame(self.content_area, style="Main.TFrame")
        frame.pack(fill="x", pady=8)
        lbl = ttk.Label(frame, text="No files selected", font=("SF Pro Text", 12))
        lbl.pack(side="left")
        ttk.Button(frame, text="Select PDFs",
                   command=lambda: self._pick_files_multi(lbl, "_merge_files")).pack(side="right")
        log = self._log_area()

        def run():
            if len(self._merge_files) < 2:
                messagebox.showwarning("Need Files", "Select at least 2 PDFs.")
                return
            result = fitz.open()
            for p in self._merge_files:
                src = fitz.open(p)
                result.insert_pdf(src)
                src.close()
            out = Path(self._merge_files[0]).parent / "merged.pdf"
            result.save(str(out))
            result.close()
            self.after(0, lambda: self._log(log, f"Merged {len(self._merge_files)} PDFs to {out.name}"))

        btn = self._action_button("Merge", lambda: self._run_threaded(btn, log, run))

    # ── Split / Burst ─────────────────────────────────────────────────────

    def _show_burst(self):
        self._clear_content()
        self._header("Split / Burst", "Split a PDF into one file per page.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            output_dir = pdf_path.with_suffix("") / "pages"
            output_dir.mkdir(parents=True, exist_ok=True)
            for i in range(doc.page_count):
                p = fitz.open()
                p.insert_pdf(doc, from_page=i, to_page=i)
                p.save(str(output_dir / f"{pdf_path.stem}_p{i+1:04d}.pdf"))
                p.close()
            doc.close()
            self.after(0, lambda: self._log(log, f"Split into {doc.page_count} pages in {output_dir}/"))

        btn = self._action_button("Burst", lambda: self._run_threaded(btn, log, run))

    # ── Compress ──────────────────────────────────────────────────────────

    def _show_compress(self):
        self._clear_content()
        self._header("Compress PDF", "Reduce file size with garbage collection and compression.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            original_size = pdf_path.stat().st_size
            doc = fitz.open(str(pdf_path))
            out = pdf_path.with_stem(f"{pdf_path.stem}_compressed")
            doc.save(str(out), garbage=4, deflate=True, clean=True)
            doc.close()
            new_size = out.stat().st_size
            saved = (1 - new_size / original_size) * 100 if original_size else 0
            self.after(0, lambda: self._log(
                log,
                f"Compressed: {original_size/1024/1024:.1f}MB -> {new_size/1024/1024:.1f}MB ({saved:.0f}% saved)"
            ))

        btn = self._action_button("Compress", lambda: self._run_threaded(btn, log, run))

    # ── Watermark ─────────────────────────────────────────────────────────

    def _show_watermark(self):
        self._clear_content()
        self._header("Watermark", "Add a diagonal text watermark to every page.")
        file_lbl = self._file_picker()

        ttk.Label(self.content_area, text="Watermark text:", font=("SF Pro Text", 11, "bold"),
                  background="#f5f5f7").pack(anchor="w", pady=(10, 3))
        text_entry = ttk.Entry(self.content_area, width=30)
        text_entry.insert(0, "DRAFT")
        text_entry.pack(anchor="w")

        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            wm_text = text_entry.get().strip()
            if not wm_text:
                messagebox.showwarning("No Text", "Enter watermark text.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            for page in doc:
                rect = page.rect
                cx, cy = rect.width / 2, rect.height / 2
                fontsize = max(20, min(rect.width / (len(wm_text) * 0.55), 120))
                tw = fitz.TextWriter(page.rect)
                tw.append((cx - fontsize * len(wm_text) * 0.25, cy), wm_text,
                          fontsize=fontsize, font=fitz.Font("helv"))
                tw.write_text(page, morph=(fitz.Point(cx, cy), fitz.Matrix(45)),
                              color=(0.5, 0.5, 0.5), opacity=0.15)
            out = pdf_path.with_stem(f"{pdf_path.stem}_watermarked")
            doc.save(str(out), garbage=3, deflate=True)
            doc.close()
            self.after(0, lambda: self._log(log, f"Watermarked -> {out.name}"))

        btn = self._action_button("Apply Watermark", lambda: self._run_threaded(btn, log, run))

    # ── Wide Margins ──────────────────────────────────────────────────────

    def _show_wide_margins(self):
        self._clear_content()
        self._header("Wide Margins", "Add extra margins for iPad/Pencil note-taking.")
        file_lbl = self._file_picker()

        ttk.Label(self.content_area, text="Extra margin (points):",
                  font=("SF Pro Text", 11, "bold"), background="#f5f5f7").pack(anchor="w", pady=(10, 3))
        margin_entry = ttk.Entry(self.content_area, width=10)
        margin_entry.insert(0, "150")
        margin_entry.pack(anchor="w")

        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            margin = float(margin_entry.get())
            doc = fitz.open(str(pdf_path))
            for page in doc:
                rect = page.rect
                page.set_mediabox(fitz.Rect(rect.x0, rect.y0, rect.x1 + margin, rect.y1))
            out = pdf_path.with_stem(f"{pdf_path.stem}_wide")
            doc.save(str(out), garbage=3, deflate=True)
            doc.close()
            self.after(0, lambda: self._log(log, f"Added {margin}pt right margin -> {out.name}"))

        btn = self._action_button("Add Margins", lambda: self._run_threaded(btn, log, run))

    # ── Grayscale ─────────────────────────────────────────────────────────

    def _show_grayscale(self):
        self._clear_content()
        self._header("To Grayscale", "Convert all pages to grayscale.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            result = fitz.open()
            mat = fitz.Matrix(200 / 72, 200 / 72)
            for i in range(doc.page_count):
                page = doc[i]
                pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
                np = result.new_page(width=page.rect.width, height=page.rect.height)
                np.insert_image(np.rect, pixmap=pix)
                self.after(0, lambda i=i: self._log(log, f"Page {i+1}/{doc.page_count}"))
            out = pdf_path.with_stem(f"{pdf_path.stem}_gray")
            result.save(str(out), garbage=4, deflate=True)
            result.close()
            doc.close()
            self.after(0, lambda: self._log(log, f"Grayscale PDF saved to {out.name}"))

        btn = self._action_button("Convert", lambda: self._run_threaded(btn, log, run))

    # ── Black & White ─────────────────────────────────────────────────────

    def _show_bw(self):
        self._clear_content()
        self._header("To Black & White", "Convert all pages to pure 1-bit B&W.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            result = fitz.open()
            mat = fitz.Matrix(200 / 72, 200 / 72)
            for i in range(doc.page_count):
                page = doc[i]
                pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
                mv = pix.samples_mv
                for j in range(len(mv)):
                    mv[j] = 255 if mv[j] >= 180 else 0
                np = result.new_page(width=page.rect.width, height=page.rect.height)
                np.insert_image(np.rect, pixmap=pix)
            out = pdf_path.with_stem(f"{pdf_path.stem}_bw")
            result.save(str(out), garbage=4, deflate=True)
            result.close()
            doc.close()
            self.after(0, lambda: self._log(log, f"B&W PDF saved to {out.name}"))

        btn = self._action_button("Convert", lambda: self._run_threaded(btn, log, run))

    # ── Double-Blind ──────────────────────────────────────────────────────

    def _show_double_blind(self):
        self._clear_content()
        self._header("Double-Blind", "Scrub author metadata for blind peer review.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            original_author = (doc.metadata or {}).get("author", "")
            doc.set_metadata({
                "author": "", "creator": "", "producer": "",
                "title": doc.metadata.get("title", ""),
                "subject": doc.metadata.get("subject", ""),
                "keywords": doc.metadata.get("keywords", ""),
            })
            if original_author:
                page = doc[0]
                for rect in page.search_for(original_author):
                    page.add_redact_annot(rect, fill=(1, 1, 1))
                page.apply_redactions()
            out = pdf_path.with_stem(f"{pdf_path.stem}_blind")
            doc.save(str(out), garbage=4, deflate=True)
            doc.close()
            msg = "Metadata scrubbed."
            if original_author:
                msg += f" Redacted '{original_author}' from page 1."
            self.after(0, lambda: self._log(log, msg))

        btn = self._action_button("Anonymise", lambda: self._run_threaded(btn, log, run))

    # ── PDF Diff ──────────────────────────────────────────────────────────

    def _show_diff(self):
        self._clear_content()
        self._header("PDF Diff", "Compare two PDF versions side by side.")
        self._diff_file_a = None
        self._diff_file_b = None

        frame_a = ttk.Frame(self.content_area, style="Main.TFrame")
        frame_a.pack(fill="x", pady=5)
        lbl_a = ttk.Label(frame_a, text="File A: (none)", font=("SF Pro Text", 12))
        lbl_a.pack(side="left")

        def pick_a():
            p = filedialog.askopenfilename(filetypes=[("PDF files", "*.pdf")])
            if p:
                self._diff_file_a = p
                lbl_a.config(text=f"A: {Path(p).name}", foreground="#007aff")

        ttk.Button(frame_a, text="Select A", command=pick_a).pack(side="right")

        frame_b = ttk.Frame(self.content_area, style="Main.TFrame")
        frame_b.pack(fill="x", pady=5)
        lbl_b = ttk.Label(frame_b, text="File B: (none)", font=("SF Pro Text", 12))
        lbl_b.pack(side="left")

        def pick_b():
            p = filedialog.askopenfilename(filetypes=[("PDF files", "*.pdf")])
            if p:
                self._diff_file_b = p
                lbl_b.config(text=f"B: {Path(p).name}", foreground="#007aff")

        ttk.Button(frame_b, text="Select B", command=pick_b).pack(side="right")
        log = self._log_area()

        def run():
            import difflib
            if not self._diff_file_a or not self._diff_file_b:
                messagebox.showwarning("Need Files", "Select both PDF A and PDF B.")
                return
            doc_a = fitz.open(self._diff_file_a)
            doc_b = fitz.open(self._diff_file_b)
            text_a = "\n".join(doc_a[i].get_text() for i in range(doc_a.page_count)).splitlines(True)
            text_b = "\n".join(doc_b[i].get_text() for i in range(doc_b.page_count)).splitlines(True)
            doc_a.close()
            doc_b.close()
            html_diff = difflib.HtmlDiff(wrapcolumn=80)
            html = html_diff.make_file(text_a, text_b,
                                        fromdesc=Path(self._diff_file_a).name,
                                        todesc=Path(self._diff_file_b).name)
            out = Path(self._diff_file_a).with_stem("pdf_diff").with_suffix(".html")
            out.write_text(html, encoding="utf-8")
            self.after(0, lambda: self._log(log, f"Diff saved to {out.name}"))
            self.after(0, lambda: subprocess.run(["open", str(out)]))

        btn = self._action_button("Compare", lambda: self._run_threaded(btn, log, run))

    # ── Counters ──────────────────────────────────────────────────────────

    def _show_counters(self):
        import re
        self._clear_content()
        self._header("Counters", "Word count, page count, figure/table references.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            pdf_path = Path(self.selected_file)
            doc = fitz.open(str(pdf_path))
            words, chars, figs, tables = 0, 0, 0, 0
            for page in doc:
                text = page.get_text()
                words += len(text.split())
                chars += len(text)
                figs += len(re.findall(r"\bFig(?:ure)?\.?\s*\d+", text, re.IGNORECASE))
                tables += len(re.findall(r"\bTable\s*\d+", text, re.IGNORECASE))
            annotations = extract_annotations(doc)
            page_count = doc.page_count
            doc.close()
            msg = (f"Pages: {page_count} | Words: {words:,} | Chars: {chars:,}\n"
                   f"Figure refs: {figs} | Table refs: {tables} | Annotations: {len(annotations)}")
            self.after(0, lambda: self._log(log, msg))

        btn = self._action_button("Count", lambda: self._run_threaded(btn, log, run))

    # ── Audit References ──────────────────────────────────────────────────

    def _show_audit(self):
        self._clear_content()
        self._header("Audit References", "Cross-check in-text citations vs bibliography.")
        file_lbl = self._file_picker()
        log = self._log_area()

        def run():
            if not self.selected_file:
                messagebox.showwarning("No File", "Select a PDF first.")
                return
            # Delegate to CLI to avoid duplicating the complex logic
            result = subprocess.run(
                [sys.executable, "-m", "pdf_toolkit", "audit-refs", self.selected_file, "-v"],
                capture_output=True, text=True,
            )
            output = result.stdout + result.stderr
            self.after(0, lambda: self._log(log, output if output.strip() else "No output."))

        btn = self._action_button("Audit", lambda: self._run_threaded(btn, log, run))


def main():
    app = PDFToolkitGUI()
    app.mainloop()


if __name__ == "__main__":
    main()
