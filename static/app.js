/* Excel Cleaner — Frontend Logic */

const API = "";  // same origin

// ── State ────────────────────────────────────────────────────────────────────
let sessionId   = null;
let previewData = null;   // {columns, rows, total_rows, empty_cells, col_types}
let filling     = false;

// ── DOM refs ─────────────────────────────────────────────────────────────────
const dropZone      = document.getElementById("drop-zone");
const fileInput     = document.getElementById("file-input");
const uploadSection = document.getElementById("upload-section");
const previewSection= document.getElementById("preview-section");
const actionSection = document.getElementById("action-section");
const downloadSection=document.getElementById("download-section");
const instructSection=document.getElementById("instruct-section");

const fileNameEl    = document.getElementById("file-name");
const totalRowsEl   = document.getElementById("total-rows");
const emptyCellsEl  = document.getElementById("empty-cells");
const tableWrap     = document.getElementById("table-wrap");

const btnClean      = document.getElementById("btn-clean");
const btnFill       = document.getElementById("btn-fill");
const btnNewFile    = document.getElementById("btn-new-file");
const btnDlCsv      = document.getElementById("btn-dl-csv");
const btnDlXlsx     = document.getElementById("btn-dl-xlsx");

const progressWrap  = document.getElementById("progress-wrap");
const progressBar   = document.getElementById("progress-bar");
const progressLabel = document.getElementById("progress-label");
const alertBox      = document.getElementById("alert-box");

// ── Drag & drop ──────────────────────────────────────────────────────────────
dropZone.addEventListener("dragover", e => { e.preventDefault(); dropZone.classList.add("drag-over"); });
dropZone.addEventListener("dragleave", ()=> dropZone.classList.remove("drag-over"));
dropZone.addEventListener("drop", e => {
  e.preventDefault();
  dropZone.classList.remove("drag-over");
  const f = e.dataTransfer.files[0];
  if (f) uploadFile(f);
});
dropZone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  if (fileInput.files[0]) uploadFile(fileInput.files[0]);
});

// ── Upload ───────────────────────────────────────────────────────────────────
async function uploadFile(file) {
  showAlert("info", `⏳ Uploading <strong>${file.name}</strong>…`);
  const fd = new FormData();
  fd.append("file", file);

  try {
    const res  = await fetch(`${API}/api/upload`, { method: "POST", body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Upload failed");

    sessionId   = data.session_id;
    previewData = data.preview;

    fileNameEl.textContent  = data.filename;
    totalRowsEl.textContent = data.preview.total_rows;
    emptyCellsEl.textContent= data.preview.empty_cells.length;

    renderTable(data.preview);
    uploadSection.classList.add("hidden");
    previewSection.classList.remove("hidden");
    actionSection.classList.remove("hidden");
    instructSection.classList.remove("hidden");
    downloadSection.classList.remove("hidden");

    showAlert("success", `✅ <strong>${data.filename}</strong> loaded — ${data.preview.total_rows} rows, ${data.preview.empty_cells.length} empty cells detected.`);
  } catch (err) {
    showAlert("danger", `❌ ${err.message}`);
  }
}

// ── Table renderer ────────────────────────────────────────────────────────────
function renderTable(preview) {
  const { columns, rows, empty_cells, col_types } = preview;

  // Build a Set of "row-col" strings for fast lookup
  const emptySet = new Set(empty_cells.map(c => `${c.row}::${c.col}`));

  let html = "<table><thead><tr>";
  columns.forEach(col => {
    const type = col_types[col] || "generic";
    html += `<th title="${type}">${escHtml(col)}</th>`;
  });
  html += "</tr></thead><tbody>";

  rows.forEach(row => {
    const rowIdx = row.__idx !== undefined ? row.__idx : rows.indexOf(row);
    html += "<tr>";
    columns.forEach(col => {
      const key = `${rowIdx}::${col}`;
      const val = row[col] ?? "";
      const isEmpty = emptySet.has(key) || val === "" || val === "nan";
      const isAI    = row[`${col}_source`] === "AI-filled";
      let cls = "";
      if (isAI)    cls = "cell-ai-filled";
      else if (isEmpty) cls = "cell-empty";
      html += `<td class="${cls}" title="${escHtml(String(val))}">${escHtml(String(val))}</td>`;
    });
    html += "</tr>";
  });

  html += "</tbody></table>";
  tableWrap.innerHTML = html;
}

function escHtml(s) {
  return s.replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
}

// ── Clean ─────────────────────────────────────────────────────────────────────
btnClean.addEventListener("click", async () => {
  if (!sessionId) return;
  btnClean.disabled = true;
  showAlert("info", "🧹 Cleaning data…");
  try {
    const res  = await fetch(`${API}/api/clean/${sessionId}`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Clean failed");

    previewData = data.preview;
    renderTable(data.preview);
    emptyCellsEl.textContent = data.preview.empty_cells.length;
    showAlert("success", `✅ Cleaned! <strong>${data.changes}</strong> cells updated. ${data.preview.empty_cells.length} empty cells remain.`);
  } catch (err) {
    showAlert("danger", `❌ ${err.message}`);
  }
  btnClean.disabled = false;
});

// ── Fill ──────────────────────────────────────────────────────────────────────
btnFill.addEventListener("click", async () => {
  if (!sessionId || filling) return;
  filling = true;
  btnFill.disabled  = true;
  btnClean.disabled = true;
  progressWrap.classList.remove("hidden");
  showAlert("info", "🔍 Searching SearXNG for missing data… This may take a minute.");

  try {
    const res = await fetch(`${API}/api/fill/${sessionId}`, { method: "POST" });
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();  // keep incomplete line

      for (const line of lines) {
        if (!line.trim()) continue;
        try {
          const msg = JSON.parse(line);
          handleFillMessage(msg);
        } catch {}
      }
    }
  } catch (err) {
    showAlert("danger", `❌ Fill error: ${err.message}`);
  }

  filling = false;
  btnFill.disabled  = false;
  btnClean.disabled = false;
  progressWrap.classList.add("hidden");
});

function handleFillMessage(msg) {
  if (msg.type === "start") {
    progressLabel.textContent = `Processing ${msg.total_rows} rows…`;
  } else if (msg.type === "progress") {
    progressBar.style.width = `${msg.progress}%`;
    progressLabel.textContent = `Row ${msg.row} — ${msg.filled} cells filled (${msg.progress}%)`;
  } else if (msg.type === "done") {
    progressBar.style.width = "100%";
    progressLabel.textContent = "Done!";
    previewData = msg.preview;
    renderTable(msg.preview);
    emptyCellsEl.textContent = msg.preview.empty_cells.length;
    showAlert("success", `✅ Data fill complete! <strong>${msg.filled_count}</strong> cells filled via SearXNG. AI-filled cells highlighted in blue.`);
    setTimeout(() => progressWrap.classList.add("hidden"), 2000);
  }
}

// ── Download ──────────────────────────────────────────────────────────────────
btnDlCsv.addEventListener("click",  () => triggerDownload("csv"));
btnDlXlsx.addEventListener("click", () => triggerDownload("xlsx"));

function triggerDownload(fmt) {
  if (!sessionId) return;
  const a = document.createElement("a");
  a.href = `${API}/api/download/${sessionId}?fmt=${fmt}`;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
}

// ── New file ──────────────────────────────────────────────────────────────────
btnNewFile.addEventListener("click", async () => {
  if (sessionId) {
    try { await fetch(`${API}/api/session/${sessionId}`, { method: "DELETE" }); } catch {}
    sessionId = null;
  }
  previewData = null;
  fileInput.value = "";
  tableWrap.innerHTML = "";
  uploadSection.classList.remove("hidden");
  previewSection.classList.add("hidden");
  actionSection.classList.add("hidden");
  instructSection.classList.add("hidden");
  downloadSection.classList.add("hidden");
  alertBox.innerHTML = "";
  progressWrap.classList.add("hidden");
  progressBar.style.width = "0%";
});

// ── Alert helper ──────────────────────────────────────────────────────────────
function showAlert(type, html) {
  alertBox.innerHTML = `<div class="alert alert-${type}">${html}</div>`;
}

// ── Custom Instructions ───────────────────────────────────────────────────────
document.getElementById("btn-instruct").addEventListener("click", async () => {
  if (!sessionId) return;
  const instructions = document.getElementById("instruct-input").value.trim();
  if (!instructions) return showAlert("error", "Please describe what you'd like done.");
  const btn = document.getElementById("btn-instruct");
  const result = document.getElementById("instruct-result");
  btn.textContent = "⏳ Working...";
  btn.disabled = true;
  result.innerHTML = "";
  try {
    const res = await fetch(`${API}/api/instruct/${sessionId}`, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ instructions })
    });
    const data = await res.json();
    if (data.status === "ok") {
      renderTable(data.preview);
      const list = data.changes.map(c => `<li>✓ ${c}</li>`).join("") || "<li>No changes needed</li>";
      result.innerHTML = `<div style="color:#4ade80;margin-top:8px"><strong>Done!</strong><ul style="margin:6px 0 0 16px">${list}</ul></div>`;
      showAlert("success", `Instructions applied — ${data.rows_after} rows remaining.`);
    } else {
      result.innerHTML = `<div style="color:#f87171">Error: ${data.detail || "Unknown error"}</div>`;
    }
  } catch (e) {
    result.innerHTML = `<div style="color:#f87171">Error: ${e.message}</div>`;
  } finally {
    btn.textContent = "✨ Apply Instructions";
    btn.disabled = false;
  }
});

// ── CRM Export ────────────────────────────────────────────────────────────────
['hubspot','airtable','sheets'].forEach(platform => {
  const btn = document.getElementById(`btn-export-${platform}`);
  if (!btn) return;
  btn.addEventListener('click', async () => {
    if (!sessionId) return;
    const labels = {hubspot:'HubSpot API key', airtable:'Airtable API key', sheets:'Google Sheets name'};
    const key = prompt(`Enter your ${labels[platform]}:`);
    if (!key) return;
    btn.textContent = '⏳ Exporting...';
    btn.disabled = true;
    try {
      const payload = { platform };
      if (platform === 'hubspot') payload.api_key = key;
      if (platform === 'airtable') {
        payload.api_key = key;
        payload.base_id = prompt('Airtable Base ID (starts with app):') || '';
        payload.table_name = prompt('Table name:') || 'Contacts';
      }
      if (platform === 'sheets') payload.sheet_name = key;
      const res = await fetch(`${API}/api/export/${sessionId}`, {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify(payload)
      });
      const data = await res.json();
      if (data.success) {
        showAlert('success', `Exported ${data.count} records to ${platform}. ${data.url ? '<a href="'+data.url+'" target="_blank">Open →</a>' : ''}`);
      } else {
        showAlert('error', data.message || 'Export failed');
      }
    } catch(e) {
      showAlert('error', e.message);
    } finally {
      btn.textContent = {hubspot:'📊 HubSpot', airtable:'📊 Airtable', sheets:'📊 Google Sheets'}[platform];
      btn.disabled = false;
    }
  });
});
