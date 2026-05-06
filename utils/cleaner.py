"""
Data cleaning utilities for Excel Cleaner MVP.
Handles whitespace, capitalization, phone/email standardization.
"""

import re
import pandas as pd
from typing import Optional


# ── Regex patterns ──────────────────────────────────────────────────────────
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(
    r"(?:\+?1[\s\-.]?)?"
    r"(?:\(?\d{3}\)?[\s\-.]?)"
    r"\d{3}[\s\-.]?\d{4}"
)


# ── Individual cell helpers ──────────────────────────────────────────────────

def clean_whitespace(val) -> str:
    """Strip leading/trailing whitespace and collapse internal runs."""
    if pd.isna(val):
        return ""
    return " ".join(str(val).split())


def fix_capitalization(val: str) -> str:
    """Title-case if it looks like a name/company; lowercase email."""
    if not val:
        return val
    if EMAIL_RE.fullmatch(val.strip()):
        return val.strip().lower()
    # All-caps → title case; mixed → leave alone
    if val.isupper():
        return val.title()
    return val


def standardize_phone(val: str) -> str:
    """Normalize to (XXX) XXX-XXXX format when possible."""
    if not val:
        return val
    digits = re.sub(r"\D", "", val)
    if digits.startswith("1") and len(digits) == 11:
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return val  # can't normalize — return as-is


def validate_email(val: str) -> bool:
    return bool(EMAIL_RE.fullmatch(val.strip())) if val else False


# ── Column-type detection ────────────────────────────────────────────────────

_EMAIL_COL_RE    = re.compile(r"email|e[\s_\-]?mail", re.I)
_PHONE_COL_RE    = re.compile(r"phone|mobile|cell|tel", re.I)
_NAME_COL_RE     = re.compile(r"name|first|last|company|org|business", re.I)
_ADDRESS_COL_RE  = re.compile(r"address|addr|street|city|state|zip|postal", re.I)


def detect_col_type(col_name: str) -> str:
    if _EMAIL_COL_RE.search(col_name):
        return "email"
    if _PHONE_COL_RE.search(col_name):
        return "phone"
    if _NAME_COL_RE.search(col_name):
        return "name"
    if _ADDRESS_COL_RE.search(col_name):
        return "address"
    return "generic"


# ── DataFrame-level cleaning ─────────────────────────────────────────────────

def clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply cleaning rules across the whole dataframe.
    Returns a new dataframe — does not mutate the original.
    """
    df = df.copy()

    for col in df.columns:
        col_type = detect_col_type(col)

        for idx in df.index:
            raw = df.at[idx, col]

            # Step 1: whitespace
            val = clean_whitespace(raw)

            # Step 2: type-specific transforms
            if col_type == "email":
                val = val.lower()
            elif col_type == "phone":
                val = standardize_phone(val)
            elif col_type in ("name", "address"):
                val = fix_capitalization(val)
            else:
                val = fix_capitalization(val)

            df.at[idx, col] = val

    return df


def find_missing_cells(df: pd.DataFrame) -> list[dict]:
    """
    Return a list of {row, col, col_type} for cells that are empty/null.
    Only includes 'interesting' column types (email, phone, name, address).
    """
    gaps = []
    for col in df.columns:
        col_type = detect_col_type(col)
        if col_type == "generic":
            continue
        for idx in df.index:
            val = df.at[idx, col]
            if not val or (isinstance(val, float) and pd.isna(val)):
                gaps.append({"row": int(idx), "col": col, "col_type": col_type})
    return gaps


def extract_company_context(row: pd.Series) -> Optional[str]:
    """
    Build a search query string from whatever context exists in a row.
    Looks for company name, person name, city in a best-effort way.
    """
    parts = []
    for col, val in row.items():
        if not val or (isinstance(val, float) and pd.isna(val)):
            continue
        ct = detect_col_type(str(col))
        if ct in ("name",):
            parts.append(str(val).strip())
        elif ct == "address" and re.search(r"city|location", str(col), re.I):
            parts.append(str(val).strip())
    return " ".join(parts) if parts else None
