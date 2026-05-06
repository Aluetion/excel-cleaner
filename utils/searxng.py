"""
SearXNG integration for data enrichment.
Uses the public instance at searx.be (no API key needed).
Falls back to alternative instances if primary is down.
"""

import asyncio
import re
import httpx
from typing import Optional

# ── Public SearXNG instances (fallback chain) ────────────────────────────────
SEARXNG_INSTANCES = [
    "https://searx.be",
    "https://search.mdosch.de",
    "https://searx.tiekoetter.com",
]

SEARCH_TIMEOUT = 10  # seconds
REQUEST_DELAY  = 1.0  # seconds between searches (be respectful)

# ── Regex patterns ────────────────────────────────────────────────────────────
EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(
    r"(?:\+?1[\s\-.]?)?(?:\(?\d{3}\)?[\s\-.]?)\d{3}[\s\-.]?\d{4}"
)
ADDRESS_RE = re.compile(
    r"\d{1,5}\s+[A-Za-z\s]+(?:St(?:reet)?|Ave(?:nue)?|Blvd|Rd|Dr|Ln|Way|Ct|Pl)"
    r"(?:[\.,]\s*[A-Za-z\s]+,?\s*[A-Z]{2}\s*\d{5})?",
    re.I,
)


async def _search_one(client: httpx.AsyncClient, instance: str, query: str) -> Optional[dict]:
    """Hit a single SearXNG instance and return parsed JSON or None."""
    try:
        resp = await client.get(
            f"{instance}/search",
            params={"q": query, "format": "json", "categories": "general"},
            timeout=SEARCH_TIMEOUT,
            headers={"User-Agent": "ExcelCleaner/1.0 (data enrichment tool)"},
        )
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return None


async def search_for_data(query: str) -> Optional[dict]:
    """
    Try each SearXNG instance in order; return first successful result set.
    Returns the raw SearXNG JSON response or None.
    """
    async with httpx.AsyncClient() as client:
        for instance in SEARXNG_INSTANCES:
            result = await _search_one(client, instance, query)
            if result:
                return result
    return None


def extract_from_results(results: dict) -> dict:
    """
    Parse SearXNG JSON results and extract email, phone, address.
    Combines text from titles, content, and URLs.
    """
    found: dict = {"email": None, "phone": None, "address": None}

    # Gather all text fragments
    texts = []
    for r in results.get("results", []):
        texts.append(r.get("title", ""))
        texts.append(r.get("content", ""))
        texts.append(r.get("url", ""))
    # Also check infoboxes if present
    for ib in results.get("infoboxes", []):
        texts.append(ib.get("content", ""))
        for attr in ib.get("attributes", []):
            texts.append(attr.get("value", ""))

    combined = " ".join(texts)

    # Extract email
    emails = EMAIL_RE.findall(combined)
    # Filter out common non-personal domains
    skip_domains = {"example.com", "sentry.io", "w3.org", "schema.org"}
    for e in emails:
        if e.split("@")[-1] not in skip_domains:
            found["email"] = e.lower()
            break

    # Extract phone
    phones = PHONE_RE.findall(combined)
    if phones:
        found["phone"] = phones[0].strip()

    # Extract address
    addresses = ADDRESS_RE.findall(combined)
    if addresses:
        found["address"] = addresses[0].strip()

    return found


async def enrich_row(company_context: str, missing_fields: list[str]) -> dict:
    """
    Search SearXNG for a company/person and return whatever data we find.

    Args:
        company_context: search query (company name + city, etc.)
        missing_fields:  list of field types we want (email, phone, address)

    Returns:
        dict with keys matching missing_fields, values are strings or None
    """
    await asyncio.sleep(REQUEST_DELAY)

    query = f"{company_context} {' '.join(missing_fields)}"
    results = await search_for_data(query)
    if not results:
        return {f: None for f in missing_fields}

    extracted = extract_from_results(results)
    return {f: extracted.get(f) for f in missing_fields}
