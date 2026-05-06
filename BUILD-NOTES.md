# BUILD-NOTES.md — Excel Cleaner MVP

**Built:** 2026-05-05  
**Builder:** Ned (subagent) / Tech Guys AI  
**Stack:** Python + FastAPI + pandas + SearXNG

---

## What Was Built

### Backend (`app.py` + `utils/`)
- **FastAPI** server with 6 endpoints:
  - `POST /api/upload` — parse CSV/Excel, create session, return preview
  - `POST /api/clean/{id}` — run cleaning rules, return diff count
  - `POST /api/fill/{id}` — **streaming NDJSON** progress + SearXNG enrichment
  - `GET  /api/download/{id}?fmt=csv|xlsx` — export cleaned file
  - `GET  /api/preview/{id}` — re-fetch current preview
  - `DELETE /api/session/{id}` — cleanup
- Sessions stored in-memory (dict). For production: replace with Redis or DB.
- **`utils/cleaner.py`** — pure Python cleaning:
  - `clean_whitespace()` — collapse runs, strip edges
  - `fix_capitalization()` — ALL-CAPS → Title Case, emails → lowercase
  - `standardize_phone()` — normalize to `(XXX) XXX-XXXX`
  - `detect_col_type()` — heuristic regex on column names → email/phone/name/address/generic
  - `find_missing_cells()` — returns list of row+col gaps for filling
  - `extract_company_context()` — builds a search query from a row's name/company/city fields
- **`utils/searxng.py`** — async SearXNG client:
  - Tries 3 public instances with fallback chain
  - Extracts email, phone, address via regex from search result text
  - 1-second `asyncio.sleep()` between searches (respectful of public instances)

### Frontend (`static/`)
- Pure HTML/CSS/JS — no React, no bundler
- Dark theme matching techguysai.com aesthetic (CSS variables)
- Drag & drop upload or click-to-browse
- Live table preview with red highlighting on empty cells, blue on AI-filled cells
- Streaming progress bar during fill (reads NDJSON line by line)
- Download as CSV or Excel

---

## How to Run Locally

```bash
cd /Users/ched/.openclaw/workspace/artifacts/excel-cleaner
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python app.py
# Open http://localhost:8000
```

---

## How to Deploy (Fastest Path to Customers)

**Railway.app (5 min):**
1. Push to GitHub
2. Connect Railway to the repo
3. Set start: `uvicorn app:app --host 0.0.0.0 --port $PORT`
4. Add custom domain → share URL

**Cost to run:**
- Railway: ~$5/mo for the app
- SearXNG: $0 on public instances; ~$5/mo on DigitalOcean if self-hosted
- Total: **$5–$10/mo** vs Clay.com's $149+/mo

---

## Pricing Model (Planned v1.1)

| Tier | Price | Implementation |
|---|---|---|
| Free | $0 | Row count check before fill; cap at 50 |
| Pro | $49/mo | Stripe subscription; remove row cap |
| Agency | $149/mo | API key system; white-label config; custom SearXNG endpoint |

**Stripe integration plan:**
- Add `stripe` to requirements
- Webhook endpoint to set user plan in DB
- Middleware checks session row count vs plan limit

---

## Limitations (MVP)

1. **In-memory sessions** — server restart clears all sessions; fine for MVP
2. **SearXNG data quality** — public search results are hit-or-miss; self-hosted + curated queries would improve accuracy
3. **No auth** — anyone with the URL can use it; add auth before public launch
4. **Row limit not enforced** — pricing cap not implemented; add before monetizing
5. **Phone extraction** — regex-based, will miss international formats
6. **Single-column fill** — if a row has both email AND phone missing, we search once and try to extract both; could do separate targeted searches for better results

---

## Next Steps to First Paying Customer

### Week 1 — Polish
- [ ] Deploy to Railway/Render with custom domain
- [ ] Add row limit enforcement (50 free, 50+ requires payment)
- [ ] Integrate Stripe Checkout for Pro ($49/mo)
- [ ] Add self-hosted SearXNG instance (DigitalOcean $5/mo droplet)
- [ ] Better search queries: build richer context from row data

### Week 2 — Growth
- [ ] Post demo video to Twitter/LinkedIn: "I built a free Clay.com alternative"
- [ ] Post on Reddit: r/entrepreneur, r/SaaS, r/learnprogramming
- [ ] ProductHunt launch
- [ ] Reach out to 10 agencies that use Clay — offer Pro free for 30 days
- [ ] Add testimonial from first user to landing page

### Week 3+ — Revenue
- [ ] API access for Agency tier (API key + `/api/v1/enrich` endpoint)
- [ ] White-label: custom logo + color upload
- [ ] Column mapping UI (let users tell us which column is company name, city, etc.)
- [ ] Bulk job queue for large files (Celery/Redis)
- [ ] Webhook callback when fill is complete

---

## Competitive Positioning

| Feature | Excel Cleaner | Clay.com |
|---|---|---|
| Price | $49/mo Pro | $149+/mo |
| Per-search cost | $0 (SearXNG) | $0.10–$0.50/credit |
| Data privacy | Self-hosted option | Their servers |
| Setup | Upload & go | Learning curve |
| Customization | Open source | Closed |

**Positioning headline:** *"Clay for people who hate paying $149/month"*

---

## Tech Debt Notes

- Replace in-memory session store with Redis for multi-worker support
- Add request rate limiting per IP for public deployment
- File upload size limit (currently unbounded — could OOM on huge files)
- Async pandas operations block the event loop; use `run_in_executor` for large files
- Add proper logging (structlog or stdlib logging with JSON formatter)
