"""
AI Custom Instructions Engine
Parses plain-English instructions from the user and applies them to a DataFrame.
Uses Anthropic Claude (or falls back to rule-based parsing) to interpret and execute.
"""

import re
import pandas as pd
import anthropic
import os
import json


def apply_custom_instructions(df: pd.DataFrame, instructions: str) -> tuple[pd.DataFrame, list[str]]:
    """
    Parse plain-English instructions and apply them to the DataFrame.
    Returns (modified_df, list_of_changes_made)
    """
    changes = []
    df = df.copy()

    # First try rule-based for common operations (fast, no API cost)
    df, rule_changes = _apply_rule_based(df, instructions.lower())
    changes.extend(rule_changes)

    # Then use Claude for anything complex
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if api_key and _needs_ai(instructions):
        df, ai_changes = _apply_ai_instructions(df, instructions, api_key)
        changes.extend(ai_changes)

    return df, changes


def _apply_rule_based(df: pd.DataFrame, instructions: str) -> tuple[pd.DataFrame, list[str]]:
    """Handle common instructions without API calls."""
    changes = []

    # Deduplicate
    if any(w in instructions for w in ["duplicate", "dedup", "unique"]):
        # Find the column to dedup on
        col_match = re.search(r"by (\w+)", instructions)
        if col_match:
            col_hint = col_match.group(1).lower()
            target_col = next((c for c in df.columns if col_hint in c.lower()), None)
        else:
            target_col = None

        before = len(df)
        if target_col:
            df = df.drop_duplicates(subset=[target_col], keep='first')
            removed = before - len(df)
            changes.append(f"Removed {removed} duplicate rows (by {target_col})")
        else:
            df = df.drop_duplicates(keep='first')
            removed = before - len(df)
            changes.append(f"Removed {removed} fully duplicate rows")

    # Capitalize names
    if any(w in instructions for w in ["capitalize", "title case", "proper case"]):
        name_cols = [c for c in df.columns if any(w in c.lower() for w in ['name','first','last','company','business'])]
        for col in name_cols:
            df[col] = df[col].fillna('').apply(lambda x: x.title() if x else x)
        if name_cols:
            changes.append(f"Title-cased columns: {', '.join(name_cols)}")

    # Remove blank rows
    if any(w in instructions for w in ["blank row", "empty row", "remove empty"]):
        before = len(df)
        df = df.dropna(how='all')
        df = df[~(df.astype(str).apply(lambda r: r.str.strip().eq('')).all(axis=1))]
        removed = before - len(df)
        if removed:
            changes.append(f"Removed {removed} blank rows")

    # Delete rows where column is blank
    delete_match = re.search(r"delete.*?where.*?(\w+).*?(is blank|is empty|missing)", instructions)
    if delete_match:
        col_hint = delete_match.group(1).lower()
        target_col = next((c for c in df.columns if col_hint in c.lower()), None)
        if target_col:
            before = len(df)
            df = df[df[target_col].notna() & (df[target_col].astype(str).str.strip() != '')]
            removed = before - len(df)
            changes.append(f"Removed {removed} rows where {target_col} was blank")

    # Lowercase emails
    if "lowercase" in instructions or "lower case" in instructions:
        email_cols = [c for c in df.columns if 'email' in c.lower()]
        for col in email_cols:
            df[col] = df[col].fillna('').str.lower()
        if email_cols:
            changes.append(f"Lowercased email columns: {', '.join(email_cols)}")

    # Split name column
    if "split" in instructions and "name" in instructions:
        name_col = next((c for c in df.columns if c.lower() in ['name', 'full name', 'fullname', 'contact']), None)
        if name_col and 'First Name' not in df.columns:
            split = df[name_col].fillna('').str.split(' ', n=1, expand=True)
            df['First Name'] = split[0]
            df['Last Name'] = split[1] if 1 in split.columns else ''
            changes.append(f"Split '{name_col}' into First Name and Last Name columns")

    # Standardize phone format
    if any(w in instructions for w in ["format phone", "standardize phone", "phone format"]):
        phone_cols = [c for c in df.columns if 'phone' in c.lower()]
        def fmt_phone(val):
            if not val or pd.isna(val):
                return val
            digits = re.sub(r'\D', '', str(val))
            if len(digits) == 10:
                return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
            elif len(digits) == 11 and digits[0] == '1':
                return f"({digits[1:4]}) {digits[4:7]}-{digits[7:]}"
            return val
        for col in phone_cols:
            df[col] = df[col].apply(fmt_phone)
        if phone_cols:
            changes.append(f"Standardized phone format in: {', '.join(phone_cols)}")

    # Validate emails — flag invalid
    if any(w in instructions for w in ["validate email", "check email", "flag invalid"]):
        email_cols = [c for c in df.columns if 'email' in c.lower()]
        email_re = re.compile(r'^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$')
        for col in email_cols:
            flag_col = f"{col}_valid"
            df[flag_col] = df[col].fillna('').apply(lambda x: '✓' if email_re.match(x.strip()) else ('✗' if x.strip() else ''))
        if email_cols:
            changes.append(f"Added email validation flags for: {', '.join(email_cols)}")

    return df, changes


def _needs_ai(instructions: str) -> bool:
    """Check if instructions are complex enough to need AI."""
    simple_ops = ['duplicate', 'capitalize', 'blank', 'lowercase', 'split name', 'format phone', 'validate email']
    instructions_lower = instructions.lower()
    has_simple = any(op in instructions_lower for op in simple_ops)
    is_complex = len(instructions.split()) > 15 or any(w in instructions_lower for w in ['if', 'when', 'based on', 'combine', 'calculate', 'enrich'])
    return is_complex or not has_simple


def _apply_ai_instructions(df: pd.DataFrame, instructions: str, api_key: str) -> tuple[pd.DataFrame, list[str]]:
    """Use Claude to interpret and execute complex instructions."""
    try:
        client = anthropic.Anthropic(api_key=api_key)
        col_info = {col: {'type': str(df[col].dtype), 'sample': df[col].dropna().head(3).tolist()} for col in df.columns}

        prompt = f"""You are a data cleaning assistant. Given a pandas DataFrame and instructions, return a Python code snippet that modifies the DataFrame (variable name: `df`) to follow the instructions.

COLUMNS AND SAMPLES:
{json.dumps(col_info, indent=2, default=str)}

TOTAL ROWS: {len(df)}

USER INSTRUCTIONS: {instructions}

Return ONLY a valid Python code block (no markdown, no explanation) that:
1. Uses only pandas/re/standard library operations
2. Modifies `df` in-place or reassigns it
3. Appends to a list called `ai_changes` describing what was done (e.g. ai_changes.append("Merged columns X and Y"))
4. Does NOT import anything (assume pandas as pd, re already imported)

Start your response with: ai_changes = []"""

        response = client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=1024,
            messages=[{"role": "user", "content": prompt}]
        )

        code = response.content[0].text.strip()
        if code.startswith("```"):
            code = re.sub(r'^```\w*\n?', '', code).rstrip('`').strip()

        # Execute safely
        local_vars = {'df': df, 'pd': pd, 're': re, 'ai_changes': []}
        exec(code, {"__builtins__": {}}, local_vars)

        df = local_vars.get('df', df)
        ai_changes = local_vars.get('ai_changes', [])
        return df, ai_changes

    except Exception as e:
        return df, [f"AI instruction processing note: {str(e)[:100]}"]
