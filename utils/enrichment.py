"""
enrichment.py — Multi-source data enrichment engine for TechGuysAI Excel Cleaner.
All I/O functions are async. Handles missing data gracefully.
"""

import asyncio
import re
import json
from typing import Optional

try:
    import httpx
except ImportError:
    httpx = None  # type: ignore

try:
    import dns.resolver
    _DNS_AVAILABLE = True
except ImportError:
    _DNS_AVAILABLE = False

_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_DEFAULT_HEADERS = {
    "User-Agent": _USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _make_client(timeout: int = 10) -> "httpx.AsyncClient":
    """Return a configured httpx.AsyncClient."""
    return httpx.AsyncClient(
        timeout=timeout,
        headers=_DEFAULT_HEADERS,
        follow_redirects=True,
    )


async def _verify_mx(domain: str) -> bool:
    """Return True if domain has at least one MX record."""
    if not _DNS_AVAILABLE:
        return False
    try:
        loop = asyncio.get_event_loop()
        answers = await loop.run_in_executor(
            None, lambda: dns.resolver.resolve(domain, "MX")
        )
        return len(answers) > 0
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def find_email(first_name: str, last_name: str, domain: str) -> dict:
    """
    Try common email formats for a person at *domain* and verify MX records.

    Returns:
        {
            "email": str,           # best guess
            "confidence": str,      # "high" | "medium" | "low"
            "verified_domain": bool,
        }
    """
    try:
        first = first_name.strip().lower()
        last = last_name.strip().lower()
        f = first[0] if first else ""

        # Ordered by commonality (most → least common format)
        candidates = [
            f"{first}.{last}@{domain}",    # firstname.lastname
            f"{f}{last}@{domain}",          # flast
            f"{first}@{domain}",            # first
            f"{f}.{last}@{domain}",         # f.last
            f"{first}{last}@{domain}",      # firstlast
        ]

        verified = await _verify_mx(domain)

        confidence_map = {0: "high", 1: "high", 2: "medium", 3: "medium", 4: "low"}

        return {
            "email": candidates[0],
            "all_candidates": candidates,
            "confidence": confidence_map.get(0, "low"),
            "verified_domain": verified,
        }
    except Exception:
        return {"email": "", "confidence": "low", "verified_domain": False}


async def enrich_company(company_name: str, city: str = None) -> dict:
    """
    Search DuckDuckGo HTML for public company info.

    Returns dict with keys: website, phone, linkedin_url, industry, source.
    """
    if not httpx:
        return {}
    try:
        query = company_name
        if city:
            query += f" {city}"
        query += " official site"

        url = "https://html.duckduckgo.com/html/"
        params = {"q": query}

        async with _make_client() as client:
            await asyncio.sleep(1)
            resp = await client.post(url, data=params)
            html = resp.text

        result: dict = {"source": "web"}

        # Extract first result URL
        website_match = re.search(
            r'class="result__url"[^>]*>\s*(https?://[^\s<"]+)', html
        )
        if not website_match:
            # Try alternate pattern
            website_match = re.search(r'href="//duckduckgo\.com/l/[^"]*uddg=(https?[^&"]+)', html)
        if website_match:
            from urllib.parse import unquote
            raw = website_match.group(1)
            result["website"] = unquote(raw).split("&")[0]

        # Phone
        phone_match = re.search(
            r"(\+?1?[\s\-.]?\(?\d{3}\)?[\s\-.]?\d{3}[\s\-.]?\d{4})", html
        )
        if phone_match:
            result["phone"] = phone_match.group(1).strip()

        # LinkedIn company
        li_match = re.search(r"(linkedin\.com/company/[a-zA-Z0-9\-_/]+)", html)
        if li_match:
            result["linkedin_url"] = "https://www." + li_match.group(1).rstrip("/")

        # Rough industry from keywords
        industry_keywords = {
            "software": "Technology",
            "tech": "Technology",
            "finance": "Finance",
            "bank": "Finance",
            "health": "Healthcare",
            "medical": "Healthcare",
            "retail": "Retail",
            "realty": "Real Estate",
            "consulting": "Consulting",
            "marketing": "Marketing",
        }
        html_lower = html.lower()
        for kw, industry in industry_keywords.items():
            if kw in html_lower[:5000]:
                result["industry"] = industry
                break

        return result
    except Exception:
        return {}


async def find_linkedin(full_name: str, company: str = None) -> str:
    """
    Return a likely LinkedIn profile URL for *full_name*.
    Also attempts to derive a company page URL if *company* is provided.
    Returns a single profile URL string (best guess).
    """
    try:
        parts = full_name.strip().lower().split()
        if len(parts) >= 2:
            profile_slug = "-".join(parts)
        elif parts:
            profile_slug = parts[0]
        else:
            return ""

        profile_url = f"https://www.linkedin.com/in/{profile_slug}"

        # If company provided, also derive company page
        if company:
            company_slug = re.sub(r"[^a-z0-9]+", "-", company.strip().lower()).strip("-")
            # Return primary profile; caller can derive company from slug
            _ = f"https://www.linkedin.com/company/{company_slug}"

        return profile_url
    except Exception:
        return ""


async def enrich_from_website(url: str) -> dict:
    """
    Fetch *url* and extract contact info via regex.

    Returns dict with: emails, phones, twitter, linkedin, facebook.
    """
    if not httpx:
        return {}
    try:
        if not url.startswith("http"):
            url = "https://" + url

        async with _make_client() as client:
            await asyncio.sleep(1)
            resp = await client.get(url)
            html = resp.text

        result: dict = {}

        # Emails
        emails = list(set(re.findall(
            r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}", html
        )))
        # Filter out image/asset false positives
        emails = [e for e in emails if not re.search(r"\.(png|jpg|gif|svg|css|js)$", e, re.I)]
        if emails:
            result["emails"] = emails

        # Phone numbers
        phones = list(set(re.findall(
            r"(\+?1?[\s\-.]?\(?\d{3}\)?[\s\-.]?\d{3}[\s\-.]?\d{4})", html
        )))
        if phones:
            result["phones"] = [p.strip() for p in phones]

        # Social links
        twitter_match = re.search(r"(twitter\.com/[a-zA-Z0-9_]+)", html)
        if twitter_match:
            result["twitter"] = "https://" + twitter_match.group(1)

        linkedin_match = re.search(r"(linkedin\.com/(?:in|company)/[a-zA-Z0-9\-_/]+)", html)
        if linkedin_match:
            result["linkedin"] = "https://www." + linkedin_match.group(1).rstrip("/")

        facebook_match = re.search(r"(facebook\.com/[a-zA-Z0-9.\-_/]+)", html)
        if facebook_match:
            result["facebook"] = "https://www." + facebook_match.group(1).rstrip("/")

        return result
    except Exception:
        return {}


async def enrich_row(row: dict) -> dict:
    """
    Master enricher: given a row dict, determine what's missing and fill it in.

    Uses all enrichment functions based on available columns.
    Adds *_source suffix columns to track data origin.
    Returns updated row dict.
    """
    try:
        result = dict(row)

        # Normalise column name lookup (case-insensitive)
        def get(key: str):
            for k, v in row.items():
                if k.lower().strip() == key.lower():
                    if v and str(v).strip() not in ("", "nan", "None"):
                        return str(v).strip()
            return None

        first_name = get("first_name") or get("firstname") or get("first")
        last_name  = get("last_name")  or get("lastname")  or get("last")
        full_name  = get("full_name")  or get("name")
        company    = get("company")    or get("company_name") or get("organization")
        email      = get("email")
        website    = get("website")    or get("url")
        city       = get("city")       or get("location")

        # Derive first/last from full_name if needed
        if full_name and (not first_name or not last_name):
            parts = full_name.split()
            if len(parts) >= 2:
                first_name = first_name or parts[0]
                last_name  = last_name  or parts[-1]

        tasks_launched = False

        # --- Email enrichment ---
        if not email and first_name and last_name and company:
            # Try to derive domain from website or company name
            domain = None
            if website:
                domain_match = re.search(r"(?:https?://)?(?:www\.)?([a-zA-Z0-9\-]+\.[a-zA-Z]{2,})", website)
                if domain_match:
                    domain = domain_match.group(1)
            if not domain and company:
                # Best-effort domain guess: strip common suffixes
                slug = re.sub(r"[^a-z0-9]", "", company.lower())
                domain = f"{slug}.com"

            if domain:
                if tasks_launched:
                    await asyncio.sleep(1)
                email_data = await find_email(first_name, last_name, domain)
                if email_data.get("email"):
                    result["email"] = email_data["email"]
                    result["email_confidence"] = email_data.get("confidence", "")
                    result["email_source"] = "enrichment"
                tasks_launched = True

        # --- Company enrichment ---
        if company and not website:
            if tasks_launched:
                await asyncio.sleep(1)
            company_data = await enrich_company(company, city)
            for field in ("website", "phone", "linkedin_url", "industry"):
                if field not in result or not result.get(field):
                    if company_data.get(field):
                        result[field] = company_data[field]
                        result[f"{field}_source"] = "web_search"
            tasks_launched = True

        # --- Website enrichment ---
        effective_website = result.get("website") or website
        if effective_website:
            if tasks_launched:
                await asyncio.sleep(1)
            site_data = await enrich_from_website(effective_website)
            if site_data.get("emails") and not result.get("email"):
                result["email"] = site_data["emails"][0]
                result["email_source"] = "website"
            if site_data.get("phones") and not result.get("phone"):
                result["phone"] = site_data["phones"][0]
                result["phone_source"] = "website"
            if site_data.get("linkedin") and not result.get("linkedin_url"):
                result["linkedin_url"] = site_data["linkedin"]
                result["linkedin_url_source"] = "website"
            tasks_launched = True

        # --- LinkedIn profile ---
        if full_name or (first_name and last_name):
            name_for_li = full_name or f"{first_name} {last_name}"
            if not result.get("linkedin_url"):
                if tasks_launched:
                    await asyncio.sleep(1)
                li_url = await find_linkedin(name_for_li, company)
                if li_url:
                    result["linkedin_url"] = li_url
                    result["linkedin_url_source"] = "generated"

        return result

    except Exception:
        return dict(row)
