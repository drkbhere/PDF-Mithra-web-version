/* PDF-Mithra — client app */

// ── State ─────────────────────────────────────────────────────────────────────
const state = {
  annotations: [],
  metadata:    {},
  wordCounts:  {},
  colors:      [],
  types:       [],
  filename:    "",
  thumbnail:   null,
  colorHex:    {},
  doi:         null,
};

let activeColor = null;
let activeType  = "";
let searchQuery = "";

const MAX_FILE_MB = 20;

// ── DOM refs ──────────────────────────────────────────────────────────────────
const $ = id => document.getElementById(id);

const dropZone       = $("drop-zone");
const fileInput      = $("file-input");
const pageDragOverlay = $("page-drag-overlay");
const loadingEl      = $("loading");
const loadingMsg     = $("loading-msg");
const mainEl         = $("main");
const resultsEl      = $("results");
const errorBanner    = $("error-banner");
const errorText      = $("error-text");
const errorClose     = $("error-close");

const pdfThumb       = $("pdf-thumb");
const pdfThumbPh     = $("pdf-thumb-placeholder");
const infoFilename   = $("info-filename");
const infoAuthor     = $("info-author");
const infoStats      = $("info-stats");
const copyFeedback   = $("copy-feedback");

const colorPillsEl   = $("color-pills");
const typeFilter     = $("type-filter");
const searchInput    = $("search-input");
const cardsEl        = $("cards");
const noResultsEl    = $("no-results");
const emptyStateEl   = $("empty-state");
const countLabel     = $("count-label");

const btnCopyWord     = $("btn-copy-word");
const btnCopyObsidian = $("btn-copy-obsidian");
const btnReupload     = $("btn-reupload");
const btnReset        = $("btn-reset");
const doiRow          = $("doi-row");
const doiValue        = $("doi-value");
const btnBibtex       = $("btn-bibtex");

// ── Drop zone — single click handler, no label conflict ───────────────────────
dropZone.addEventListener("click", () => fileInput.click());
dropZone.addEventListener("keydown", e => {
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); }
});

fileInput.addEventListener("change", () => {
  const f = fileInput.files[0];
  fileInput.value = ""; // reset so same file can be re-selected next time
  if (f) handleFile(f);
});

// ── Whole-page drag-and-drop ──────────────────────────────────────────────────
let dragCounter = 0;

document.addEventListener("dragenter", e => {
  if (!e.dataTransfer.types.includes("Files")) return;
  dragCounter++;
  if (dragCounter === 1) pageDragOverlay.classList.remove("hidden");
});

document.addEventListener("dragleave", () => {
  dragCounter--;
  if (dragCounter <= 0) { dragCounter = 0; pageDragOverlay.classList.add("hidden"); }
});

document.addEventListener("dragover", e => e.preventDefault());

document.addEventListener("drop", e => {
  e.preventDefault();
  dragCounter = 0;
  pageDragOverlay.classList.add("hidden");
  const f = e.dataTransfer.files[0];
  if (f) handleFile(f);
});

// ── File validation & upload ──────────────────────────────────────────────────
function handleFile(file) {
  if (!file.name.toLowerCase().endsWith(".pdf")) {
    showError("Please select a PDF file.");
    return;
  }
  if (file.size > MAX_FILE_MB * 1024 * 1024) {
    showError(`File is too large (${(file.size / 1024 / 1024).toFixed(1)} MB). Maximum is ${MAX_FILE_MB} MB.`);
    return;
  }
  uploadFile(file);
}

async function uploadFile(file) {
  hideError();
  showLoading("Uploading…");

  const form = new FormData();
  form.append("file", file);

  try {
    loadingMsg.textContent = "Extracting annotations…";
    const res  = await fetch("/api/extract", { method: "POST", body: form });
    const data = await res.json();

    if (!res.ok) throw new Error(data.detail || `Server error ${res.status}`);
    applyData(data);
  } catch (err) {
    hideLoading();
    showError("Extraction failed: " + err.message);
  }
}

// ── Apply extracted data ──────────────────────────────────────────────────────
function applyData(data) {
  state.annotations = data.annotations || [];
  state.metadata    = data.metadata    || {};
  state.wordCounts  = data.word_counts || {};
  state.colors      = data.colors      || [];
  state.types       = data.types       || [];
  state.filename    = data.filename    || "";
  state.thumbnail   = data.thumbnail   || null;
  state.doi         = data.doi         || null;

  // Update page title
  document.title = state.filename
    ? `${state.filename} — PDF-Mithra`
    : "PDF-Mithra — PDF Annotation Extractor";

  // Thumbnail
  if (state.thumbnail) {
    pdfThumb.src = state.thumbnail;
    pdfThumb.classList.remove("hidden");
    pdfThumbPh.classList.add("hidden");
  } else {
    pdfThumb.classList.add("hidden");
    pdfThumbPh.classList.remove("hidden");
  }

  // Info
  infoFilename.textContent = state.filename;
  if (state.metadata.author) {
    infoAuthor.textContent = "by " + state.metadata.author;
    infoAuthor.classList.remove("hidden");
  } else {
    infoAuthor.classList.add("hidden");
  }
  const pg  = state.metadata.pages || "?";
  const cnt = state.annotations.length;
  const pct = state.wordCounts.percentage || 0;
  infoStats.textContent =
    `${pg} pages · ${cnt} annotation${cnt !== 1 ? "s" : ""} · ${pct}% word coverage`;

  // DOI row
  if (state.doi) {
    doiValue.textContent = state.doi;
    doiRow.classList.remove("hidden");
  } else {
    doiRow.classList.add("hidden");
  }

  // Filters
  buildColorPills();
  buildTypeFilter();
  activeColor = null; activeType = ""; searchQuery = "";
  typeFilter.value = ""; searchInput.value = "";

  renderCards(filtered());
  hideFeedback();
  hideLoading();
  mainEl.classList.add("hidden");
  resultsEl.classList.remove("hidden");
}

// ── Filtering ─────────────────────────────────────────────────────────────────
function filtered() {
  const q = searchQuery.toLowerCase();
  return state.annotations.filter(a => {
    if (activeColor && a.color !== activeColor) return false;
    if (activeType  && a.type  !== activeType)  return false;
    if (q && !a.text.toLowerCase().includes(q)) return false;
    return true;
  });
}

function buildColorPills() {
  colorPillsEl.innerHTML = "";
  state.colors.forEach(color => {
    const hex   = state.colorHex[color] || "#8E8E93";
    const count = state.annotations.filter(a => a.color === color).length;
    const pill  = document.createElement("button");
    pill.className = "pill";
    pill.dataset.color = color;
    pill.style.setProperty("--pill-color", hex);
    pill.innerHTML =
      `<span class="color-dot" style="background:${hex}"></span>`
      + `${esc(color)}`
      + `<span class="pill-count">${count}</span>`;
    pill.addEventListener("click", () => {
      activeColor = (activeColor === color) ? null : color;
      document.querySelectorAll(".pill[data-color]").forEach(p =>
        p.classList.toggle("active", p.dataset.color === activeColor)
      );
      renderCards(filtered());
    });
    colorPillsEl.appendChild(pill);
  });
}

function buildTypeFilter() {
  typeFilter.innerHTML = '<option value="">All Types</option>';
  state.types.forEach(t => {
    const o = document.createElement("option");
    o.value = o.textContent = t;
    typeFilter.appendChild(o);
  });
}

typeFilter.addEventListener("change", () => {
  activeType = typeFilter.value;
  renderCards(filtered());
});

searchInput.addEventListener("input", () => {
  searchQuery = searchInput.value;
  renderCards(filtered());
});

// Keyboard shortcut: "/" focuses search
document.addEventListener("keydown", e => {
  if (e.key === "/" && !resultsEl.classList.contains("hidden")
      && document.activeElement !== searchInput) {
    e.preventDefault();
    searchInput.focus();
  }
});

btnReset.addEventListener("click", () => {
  activeColor = null; activeType = ""; searchQuery = "";
  typeFilter.value = ""; searchInput.value = "";
  document.querySelectorAll(".pill[data-color]").forEach(p => p.classList.remove("active"));
  renderCards(filtered());
});

// ── Card rendering ─────────────────────────────────────────────────────────────
function renderCards(annotations) {
  cardsEl.innerHTML = "";
  noResultsEl.classList.add("hidden");
  emptyStateEl.classList.add("hidden");

  const total = state.annotations.length;

  // PDF loaded but has no annotations at all
  if (total === 0) {
    emptyStateEl.classList.remove("hidden");
    countLabel.textContent = "";
    return;
  }

  // Filters applied but nothing matches
  if (!annotations.length) {
    noResultsEl.classList.remove("hidden");
    countLabel.textContent = "0 shown";
    return;
  }

  countLabel.textContent = annotations.length === total
    ? `${total} annotation${total !== 1 ? "s" : ""}`
    : `${annotations.length} of ${total} shown`;

  annotations.forEach(a => {
    const hex  = state.colorHex[a.color] || "#8E8E93";
    const card = document.createElement("div");
    card.className = "card";
    card.setAttribute("role", "listitem");
    card.innerHTML = `
      <div class="card-header" style="border-left-color:${hex}">
        <span class="color-dot-sm" style="background:${hex}"></span>
        <span class="card-type">${esc(a.type)}</span>
        <span class="card-page">Page ${a.page}</span>
        ${a.section ? `<span class="card-section">§ ${esc(a.section)}</span>` : ""}
      </div>
      <div class="card-body">${esc(a.text)}</div>
    `;
    cardsEl.appendChild(card);
  });
}

function esc(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ── Copy buttons ──────────────────────────────────────────────────────────────
btnCopyWord.addEventListener("click", async () => {
  await runCopy(btnCopyWord, async () => {
    const html = await fetchExport("Word HTML");
    await copyRichText(html, stripHtml(html));
  }, "Copied! Paste into Word with Ctrl+V / Cmd+V.");
});

btnCopyObsidian.addEventListener("click", async () => {
  await runCopy(btnCopyObsidian, async () => {
    const md = await fetchExport("Standard Markdown");
    await copyPlainText(md);
  }, "Copied! Paste into Obsidian or any markdown editor.");
});

async function runCopy(btn, action, successMsg) {
  const orig = btn.innerHTML;
  btn.disabled = true;
  try {
    await action();
    showFeedback(successMsg);
  } catch (err) {
    showError("Copy failed: " + err.message);
  } finally {
    btn.disabled = false;
    btn.innerHTML = orig;
  }
}

async function fetchExport(format) {
  const res = await fetch("/api/export", {
    method:  "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      annotations:    filtered(),
      format,
      metadata:       state.metadata,
      word_counts:    state.wordCounts,
      color_meanings: {},
    }),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || `Export error ${res.status}`);
  return data.content;
}

// ── Clipboard helpers ─────────────────────────────────────────────────────────
async function copyPlainText(text) {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text);
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.cssText = "position:fixed;top:-9999px;left:-9999px;opacity:0";
  document.body.appendChild(ta);
  ta.focus(); ta.select();
  const ok = document.execCommand("copy");
  document.body.removeChild(ta);
  if (!ok) throw new Error("Copy not supported in this browser. Try Chrome or Firefox.");
}

async function copyRichText(html, plain) {
  if (navigator.clipboard && window.ClipboardItem) {
    try {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html":  new Blob([html],  { type: "text/html"  }),
        "text/plain": new Blob([plain], { type: "text/plain" }),
      })]);
      return;
    } catch (_) { /* fall through to execCommand */ }
  }
  // HTTP fallback: paste the HTML into a contenteditable and execCommand
  const div = document.createElement("div");
  div.contentEditable = "true";
  div.innerHTML = html;
  div.style.cssText = "position:fixed;top:-9999px;left:-9999px;opacity:0;";
  document.body.appendChild(div);
  div.focus();
  document.execCommand("selectAll");
  const ok = document.execCommand("copy");
  document.body.removeChild(div);
  if (!ok) throw new Error("Could not copy. Try using Chrome, or enable HTTPS.");
}

function stripHtml(html) {
  const d = document.createElement("div");
  d.innerHTML = html;
  return d.textContent || d.innerText || "";
}

// ── Feedback / errors ─────────────────────────────────────────────────────────
let feedbackTimer = null;
function showFeedback(msg) {
  copyFeedback.textContent = msg;
  copyFeedback.classList.remove("hidden");
  clearTimeout(feedbackTimer);
  feedbackTimer = setTimeout(hideFeedback, 5000);
}
function hideFeedback() { copyFeedback.classList.add("hidden"); }

function showError(msg) {
  errorText.textContent = msg;
  errorBanner.classList.remove("hidden");
}
function hideError() { errorBanner.classList.add("hidden"); }
errorClose.addEventListener("click", hideError);

// ── Loading ───────────────────────────────────────────────────────────────────
function showLoading(msg) {
  loadingMsg.textContent = msg || "Extracting annotations…";
  loadingEl.classList.remove("hidden");
}
function hideLoading() { loadingEl.classList.add("hidden"); }

// ── Re-upload ─────────────────────────────────────────────────────────────────
btnReupload.addEventListener("click", () => {
  resultsEl.classList.add("hidden");
  mainEl.classList.remove("hidden");
  document.title = "PDF-Mithra — PDF Annotation Extractor";
  hideFeedback();
  hideError();
});

// ── BibTeX ────────────────────────────────────────────────────────────────────
btnBibtex.addEventListener("click", async () => {
  await runCopy(btnBibtex, async () => {
    const res  = await fetch("/api/bibtex?" + new URLSearchParams({ doi: state.doi }));
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `Server error ${res.status}`);
    await copyPlainText(data.bibtex);
  }, "BibTeX copied! Paste into your reference manager.");
});

// ── Boot: pre-fetch colour hex values + usage count ───────────────────────────
const usageCountEl = $("usage-count");

(async () => {
  try {
    const [presetsRes, statsRes] = await Promise.all([
      fetch("/api/presets"),
      fetch("/api/stats"),
    ]);
    const presetsData = await presetsRes.json();
    state.colorHex = presetsData.colors || {};

    const statsData = await statsRes.json();
    const pdfs     = statsData.pdfs_processed  || 0;
    const visitors = statsData.unique_visitors  || 0;
    const parts = [];
    if (visitors > 0) parts.push(`${visitors.toLocaleString()} researcher${visitors !== 1 ? "s" : ""}`);
    if (pdfs > 0)     parts.push(`${pdfs.toLocaleString()} PDF${pdfs !== 1 ? "s" : ""} analyzed`);
    if (parts.length) {
      usageCountEl.textContent = parts.join(" · ");
      usageCountEl.classList.remove("hidden");
    }
  } catch (_) { /* non-fatal */ }
})();
