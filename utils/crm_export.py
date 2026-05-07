"""
crm_export.py — Export pandas DataFrame to external CRM/storage platforms.
Optional dependencies (gspread) are imported with try/except so this module
loads even when they are not installed.
"""

import os
import json
import math
from typing import Optional

import pandas as pd

try:
    import requests as _requests
    _REQUESTS_AVAILABLE = True
except ImportError:
    _REQUESTS_AVAILABLE = False

try:
    import httpx as _httpx
    _HTTPX_AVAILABLE = True
except ImportError:
    _HTTPX_AVAILABLE = False

try:
    import gspread
    from google.oauth2.service_account import Credentials as _GCredentials
    _GSPREAD_AVAILABLE = True
except ImportError:
    gspread = None  # type: ignore
    _GSPREAD_AVAILABLE = False


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _clean_df(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with NaN replaced by empty strings."""
    return df.fillna("").copy()


def _post_json(url: str, payload: dict, headers: dict) -> dict:
    """
    POST JSON payload. Prefers httpx, falls back to requests.
    Returns parsed JSON response dict (or {"error": <message>}).
    """
    try:
        if _HTTPX_AVAILABLE:
            resp = _httpx.post(url, json=payload, headers=headers, timeout=15)
            resp.raise_for_status()
            return resp.json()
        elif _REQUESTS_AVAILABLE:
            import requests
            resp = requests.post(url, json=payload, headers=headers, timeout=15)
            resp.raise_for_status()
            return resp.json()
        else:
            return {"error": "No HTTP library available (httpx or requests required)"}
    except Exception as exc:
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def to_csv(df: pd.DataFrame, filename: str = "export.csv") -> str:
    """
    Save *df* as a clean CSV file.

    Returns the absolute path of the saved file.
    """
    df_clean = _clean_df(df)
    # Ensure directory exists
    directory = os.path.dirname(os.path.abspath(filename))
    os.makedirs(directory, exist_ok=True)

    abs_path = os.path.abspath(filename)
    df_clean.to_csv(abs_path, index=False, encoding="utf-8-sig")
    return abs_path


def to_hubspot(df: pd.DataFrame, api_key: str) -> tuple:
    """
    POST contacts to HubSpot Contacts v3 API.

    Column mapping:
        email       → email
        name        → firstname + lastname (split on first space)
        first_name  → firstname  (takes precedence over name split)
        last_name   → lastname   (takes precedence over name split)
        phone       → phone
        company     → company

    Batches of 100 (HubSpot batch create limit).

    Returns (count_created, message).
    """
    if not api_key:
        return (0, "Error: api_key is required")

    df_clean = _clean_df(df)
    cols_lower = {c.lower(): c for c in df_clean.columns}

    def col(name: str):
        return cols_lower.get(name.lower())

    url = "https://api.hubapi.com/crm/v3/objects/contacts/batch/create"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    contacts = []
    for _, row in df_clean.iterrows():
        props: dict = {}

        email_col = col("email")
        if email_col and row[email_col]:
            props["email"] = str(row[email_col])

        # Name splitting
        fn_col = col("first_name") or col("firstname")
        ln_col = col("last_name") or col("lastname")
        name_col = col("name") or col("full_name")

        if fn_col and row[fn_col]:
            props["firstname"] = str(row[fn_col])
        elif name_col and row[name_col]:
            parts = str(row[name_col]).split(None, 1)
            props["firstname"] = parts[0] if parts else ""
            if len(parts) > 1:
                props["lastname"] = parts[1]

        if ln_col and row[ln_col]:
            props["lastname"] = str(row[ln_col])

        phone_col = col("phone") or col("phone_number")
        if phone_col and row[phone_col]:
            props["phone"] = str(row[phone_col])

        company_col = col("company") or col("company_name") or col("organization")
        if company_col and row[company_col]:
            props["company"] = str(row[company_col])

        if props:
            contacts.append({"properties": props})

    if not contacts:
        return (0, "No valid contacts to create")

    count_created = 0
    batch_size = 100
    errors = []

    for i in range(0, len(contacts), batch_size):
        batch = contacts[i: i + batch_size]
        payload = {"inputs": batch}
        resp = _post_json(url, payload, headers)
        if "error" in resp:
            errors.append(resp["error"])
        else:
            # HubSpot returns {"results": [...]}
            count_created += len(resp.get("results", batch))

    if errors:
        msg = f"Created {count_created} contacts with {len(errors)} batch error(s): {errors[0]}"
    else:
        msg = f"Successfully created {count_created} contacts in HubSpot"

    return (count_created, msg)


def to_airtable(
    df: pd.DataFrame,
    api_key: str,
    base_id: str,
    table_name: str,
) -> tuple:
    """
    POST records to an Airtable table.

    Airtable batch limit is 10 records per request.
    Column names from the DataFrame are used as Airtable field names directly.

    Returns (count_created, message).
    """
    if not api_key or not base_id or not table_name:
        return (0, "Error: api_key, base_id, and table_name are required")

    df_clean = _clean_df(df)

    url = f"https://api.airtable.com/v0/{base_id}/{table_name}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    records = []
    for _, row in df_clean.iterrows():
        fields = {col: str(val) for col, val in row.items() if str(val).strip()}
        if fields:
            records.append({"fields": fields})

    if not records:
        return (0, "No valid records to create")

    count_created = 0
    batch_size = 10
    errors = []

    for i in range(0, len(records), batch_size):
        batch = records[i: i + batch_size]
        payload = {"records": batch}
        resp = _post_json(url, payload, headers)
        if "error" in resp:
            errors.append(resp["error"])
        else:
            count_created += len(resp.get("records", batch))

    if errors:
        msg = f"Created {count_created} records with {len(errors)} batch error(s): {errors[0]}"
    else:
        msg = f"Successfully created {count_created} records in Airtable ({table_name})"

    return (count_created, msg)


def to_google_sheets(
    df: pd.DataFrame,
    sheet_name: str,
    credentials_path: str = None,
) -> str:
    """
    Write *df* to a Google Sheet named *sheet_name*.

    Requires gspread + google-auth. If not available, returns setup instructions.

    Returns the spreadsheet URL or an instruction string.
    """
    if not _GSPREAD_AVAILABLE:
        return (
            "gspread is not installed. To enable Google Sheets export:\n"
            "  pip install gspread google-auth\n"
            "Then provide a service account credentials JSON path via credentials_path, "
            "or set GOOGLE_APPLICATION_CREDENTIALS env var."
        )

    try:
        creds_path = credentials_path or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if not creds_path or not os.path.exists(creds_path):
            return (
                "Google Sheets export requires a service account credentials file.\n"
                "Set credentials_path= or GOOGLE_APPLICATION_CREDENTIALS env var."
            )

        scopes = [
            "https://spreadsheets.google.com/feeds",
            "https://www.googleapis.com/auth/drive",
        ]
        creds = _GCredentials.from_service_account_file(creds_path, scopes=scopes)
        gc = gspread.authorize(creds)

        try:
            sh = gc.open(sheet_name)
            worksheet = sh.sheet1
            worksheet.clear()
        except gspread.SpreadsheetNotFound:
            sh = gc.create(sheet_name)
            worksheet = sh.sheet1

        df_clean = _clean_df(df)
        data = [df_clean.columns.tolist()] + df_clean.values.tolist()
        worksheet.update(data)

        return sh.url

    except Exception as exc:
        return f"Error exporting to Google Sheets: {exc}"


def export(df: pd.DataFrame, platform: str, **kwargs) -> dict:
    """
    Router: dispatch export to the appropriate platform.

    Supported platforms: "csv", "hubspot", "airtable", "google_sheets"

    Keyword arguments forwarded to the underlying function:
        csv          → filename (str)
        hubspot      → api_key (str)
        airtable     → api_key (str), base_id (str), table_name (str)
        google_sheets→ sheet_name (str), credentials_path (str, optional)

    Returns:
        {
            "success": bool,
            "count":   int,
            "message": str,
            "url":     str,
        }
    """
    platform = platform.lower().strip().replace("-", "_").replace(" ", "_")
    result = {"success": False, "count": 0, "message": "", "url": ""}

    try:
        if platform == "csv":
            filename = kwargs.get("filename", "export.csv")
            path = to_csv(df, filename)
            result.update({"success": True, "count": len(df), "message": f"Saved to {path}", "url": path})

        elif platform == "hubspot":
            api_key = kwargs.get("api_key", "")
            count, msg = to_hubspot(df, api_key)
            result.update({"success": count > 0, "count": count, "message": msg, "url": ""})

        elif platform == "airtable":
            api_key   = kwargs.get("api_key", "")
            base_id   = kwargs.get("base_id", "")
            table_name = kwargs.get("table_name", "")
            count, msg = to_airtable(df, api_key, base_id, table_name)
            result.update({"success": count > 0, "count": count, "message": msg, "url": ""})

        elif platform in ("google_sheets", "gsheets", "sheets"):
            sheet_name      = kwargs.get("sheet_name", "Export")
            credentials_path = kwargs.get("credentials_path")
            url_or_msg = to_google_sheets(df, sheet_name, credentials_path)
            is_url = url_or_msg.startswith("https://")
            result.update({
                "success": is_url,
                "count": len(df) if is_url else 0,
                "message": "Exported successfully" if is_url else url_or_msg,
                "url": url_or_msg if is_url else "",
            })

        else:
            result["message"] = (
                f"Unknown platform '{platform}'. "
                "Supported: csv, hubspot, airtable, google_sheets"
            )

    except Exception as exc:
        result["message"] = f"Export error: {exc}"

    return result
