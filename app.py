"""
Excel Cleaner + SearXNG Data Fill — FastAPI Backend
"""

import io
import json
import asyncio
import tempfile
from pathlib import Path
from typing import Optional

import pandas as pd
import uvicorn
from fastapi import FastAPI, File, UploadFile, HTTPException, BackgroundTasks
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

from utils.ai_instructions import apply_custom_instructions
from utils.enrichment import enrich_row
from utils.crm_export import export as crm_export
from utils.cleaner import (
    clean_dataframe,
    find_missing_cells,
    extract_company_context,
    detect_col_type,
)
from utils.searxng import enrich_row

# ── App setup ─────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Excel Cleaner + SearXNG Data Fill",
    description="Upload messy CSV/Excel → clean it → enrich missing data via SearXNG",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

STATIC_DIR = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# In-memory session store {session_id: {"df": pd.DataFrame, "filename": str}}
_sessions: dict[str, dict] = {}


@app.get("/health")
def health():
    return {"status": "ok"}


# ── Helper ─────────────────────────────────────────────────────────────────────

def _read_upload(content: bytes, filename: str) -> pd.DataFrame:
    """Parse CSV or Excel into a DataFrame."""
    name = filename.lower()
    if name.endswith(".csv"):
        return pd.read_csv(io.BytesIO(content), dtype=str, keep_default_na=False)
    elif name.endswith((".xlsx", ".xls")):
        return pd.read_excel(io.BytesIO(content), dtype=str, keep_default_na=False)
    else:
        raise ValueError(f"Unsupported file type: {filename}")


def _df_preview(df: pd.DataFrame, rows: int = 10) -> dict:
    """Return column info + first N rows as JSON-serialisable dict."""
    preview_df = df.head(rows)
    
    # Identify empty cells for highlighting
    empty_cells = []
    for col in preview_df.columns:
        for idx in preview_df.index:
            val = preview_df.at[idx, col]
            if not val or val == "" or val == "nan":
                empty_cells.append({"row": int(idx), "col": col})

    return {
        "columns": list(df.columns),
        "rows": preview_df.fillna("").to_dict(orient="records"),
        "total_rows": len(df),
        "empty_cells": empty_cells,
        "col_types": {col: detect_col_type(col) for col in df.columns},
    }


def _df_to_bytes(df: pd.DataFrame, fmt: str) -> bytes:
    """Serialize DataFrame to CSV or Excel bytes."""
    buf = io.BytesIO()
    if fmt == "csv":
        df.to_csv(buf, index=False)
    else:
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            df.to_excel(writer, index=False)
    return buf.getvalue()


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    """Upload a CSV or Excel file. Returns session_id + preview."""
    try:
        content = await file.read()
        df = _read_upload(content, file.filename)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

    import uuid
    session_id = str(uuid.uuid4())
    _sessions[session_id] = {"df": df, "filename": file.filename, "cleaned": False}

    return {
        "session_id": session_id,
        "filename": file.filename,
        "preview": _df_preview(df),
    }


@app.post("/api/clean/{session_id}")
async def clean_data(session_id: str):
    """Run cleaning rules on the uploaded data."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    df = session["df"]
    cleaned = clean_dataframe(df)
    session["df"] = cleaned
    session["cleaned"] = True

    return {
        "status": "cleaned",
        "preview": _df_preview(cleaned),
        "changes": int((df != cleaned).sum().sum()),
    }


@app.post("/api/fill/{session_id}")
async def fill_missing(session_id: str):
    """
    Fill missing data using SearXNG.
    Streams progress as newline-delimited JSON.
    """
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    df = session["df"].copy()

    async def generate():
        filled_count = 0
        gaps = find_missing_cells(df)

        # Group gaps by row for efficient processing
        rows_with_gaps: dict[int, list[str]] = {}
        for g in gaps:
            rows_with_gaps.setdefault(g["row"], []).append(g["col_type"])

        total = len(rows_with_gaps)
        yield json.dumps({"type": "start", "total_rows": total}) + "\n"

        for i, (row_idx, missing_types) in enumerate(rows_with_gaps.items()):
            row = df.loc[row_idx]
            context = extract_company_context(row)

            if not context:
                # Try first non-empty cell as fallback
                for val in row.values:
                    if val and str(val).strip():
                        context = str(val).strip()
                        break

            if context:
                enriched = await enrich_row(context, list(set(missing_types)))
                for col in df.columns:
                    ct = detect_col_type(col)
                    val = df.at[row_idx, col]
                    if (not val or val == "") and ct in enriched and enriched[ct]:
                        df.at[row_idx, col] = enriched[ct]
                        # Mark as AI-filled
                        ai_col = f"{col}_source"
                        if ai_col not in df.columns:
                            df[ai_col] = ""
                        df.at[row_idx, ai_col] = "AI-filled"
                        filled_count += 1

            progress = round((i + 1) / total * 100)
            yield json.dumps({
                "type": "progress",
                "row": row_idx,
                "progress": progress,
                "filled": filled_count,
            }) + "\n"

        # Save back
        session["df"] = df
        yield json.dumps({
            "type": "done",
            "filled_count": filled_count,
            "preview": _df_preview(df),
        }) + "\n"

    return StreamingResponse(generate(), media_type="application/x-ndjson")


@app.post("/api/instruct/{session_id}")
async def apply_instructions(session_id: str, payload: dict):
    """Apply plain-English custom instructions to the data."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    instructions = payload.get("instructions", "").strip()
    if not instructions:
        raise HTTPException(status_code=400, detail="No instructions provided")
    df = session["df"].copy()
    modified_df, changes = apply_custom_instructions(df, instructions)
    session["df"] = modified_df
    return {
        "status": "ok",
        "changes": changes,
        "preview": _df_preview(modified_df),
        "rows_before": len(df),
        "rows_after": len(modified_df)
    }


@app.post("/api/enrich/{session_id}")
async def enrich_data(session_id: str, payload: dict):
    """Enrich missing data: find emails, company info, LinkedIn URLs."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    df = session["df"].copy()
    mode = payload.get("mode", "auto")  # auto, email, company, website
    enriched_count = 0
    async def generate():
        nonlocal enriched_count
        for idx, row in df.iterrows():
            row_dict = {str(k): str(v) if v else "" for k, v in row.items()}
            try:
                result = await enrich_row(row_dict)
                for col, val in result.items():
                    if val and (not df.at[idx, col] if col in df.columns else True):
                        if col not in df.columns:
                            df[col] = ""
                        df.at[idx, col] = val
                        enriched_count += 1
            except Exception:
                pass
            yield json.dumps({"row": idx, "enriched": enriched_count}) + "\n"
        session["df"] = df
        yield json.dumps({"done": True, "total_enriched": enriched_count}) + "\n"
    return StreamingResponse(generate(), media_type="application/x-ndjson")


@app.post("/api/export/{session_id}")
async def export_data(session_id: str, payload: dict):
    """Export to HubSpot, Airtable, Google Sheets, or CSV."""
    session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    platform = payload.get("platform", "csv")
    result = crm_export(session["df"], platform, **{k: v for k, v in payload.items() if k != "platform"})
    return result


@app.get("/api/download/{session_id}")
async def download_file(session_id: str, fmt: str = "csv"):
    """Download the processed file as CSV or Excel."""
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")

    session = _sessions[session_id]
    df = session["df"]
    original_name = Path(session["filename"]).stem
    fmt = fmt.lower()
    if fmt not in ("csv", "xlsx"):
        fmt = "csv"

    data = _df_to_bytes(df, fmt)
    filename = f"{original_name}_cleaned.{fmt}"
    media = "text/csv" if fmt == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    return StreamingResponse(
        io.BytesIO(data),
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/preview/{session_id}")
async def preview(session_id: str):
    if session_id not in _sessions:
        raise HTTPException(status_code=404, detail="Session not found")
    df = _sessions[session_id]["df"]
    return _df_preview(df)


@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    _sessions.pop(session_id, None)
    return {"status": "deleted"}


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    uvicorn.run("app:app", host="0.0.0.0", port=8000, reload=True)
