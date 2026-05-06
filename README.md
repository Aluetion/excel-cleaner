# Excel Cleaner + SearXNG Data Fill
**by Tech Guys AI**

A web app that takes your messy CSV/Excel file, cleans it, then uses **SearXNG** (self-hosted, zero API cost) to fill in missing emails, phone numbers, addresses, and company info.

Competes with [Clay.com](https://clay.com) ($149+/mo) — this version costs you $0 per search.

---

## 🚀 Run Locally

```bash
# 1. Clone / navigate to this folder
cd excel-cleaner

# 2. Create a virtual environment (recommended)
python3 -m venv .venv && source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Start the server
python app.py

# 5. Open in browser
open http://localhost:8000
```

The server starts at **http://localhost:8000**.

---

## 📁 File Structure

```
excel-cleaner/
  app.py              ← FastAPI backend (upload, clean, fill, download)
  requirements.txt    ← Python dependencies
  static/
    index.html        ← Single-page UI (dark theme)
    style.css         ← Dark CSS matching techguysai.com aesthetic
    app.js            ← Frontend logic (fetch, streaming progress, table)
  utils/
    cleaner.py        ← Data cleaning: whitespace, caps, phone/email fmt
    searxng.py        ← SearXNG search + email/phone/address extraction
  README.md           ← This file
  BUILD-NOTES.md      ← Dev notes, decisions, roadmap
```

---

## ✨ Features

| Feature | Description |
|---|---|
| **Upload** | Drag & drop or click to upload CSV or Excel (.xlsx/.xls) |
| **Preview** | First 10 rows shown; empty cells highlighted in red |
| **Clean** | Trim whitespace, fix capitalization, standardize phones/emails |
| **Fill** | SearXNG searches "[company] email phone" — fills gaps, marks as AI-filled |
| **Download** | Export as CSV or Excel with a `_source` column showing AI-filled cells |

---

## 🔍 SearXNG Integration

The MVP uses **public SearXNG instances** — no setup needed:

1. `https://searx.be` (primary)
2. `https://search.mdosch.de` (fallback)
3. `https://searx.tiekoetter.com` (fallback)

**For production**, host your own instance:
```bash
docker run -d -p 8080:8080 searxng/searxng
```
Then update `SEARXNG_INSTANCES` in `utils/searxng.py` to `["http://localhost:8080"]`.

---

## 🚢 Deploy

### Option A: VPS (Recommended)
```bash
# On your server
pip install -r requirements.txt
# Run with gunicorn for production
pip install gunicorn
gunicorn app:app -w 4 -k uvicorn.workers.UvicornWorker -b 0.0.0.0:8000
```
Add Nginx reverse proxy + SSL (Certbot).

### Option B: Railway / Render
- Push repo to GitHub
- Connect to Railway or Render
- Set start command: `uvicorn app:app --host 0.0.0.0 --port $PORT`
- Deploy in ~2 minutes

### Option C: Docker
```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
```

---

## 💰 Pricing Model

| Tier | Price | Limits |
|---|---|---|
| **Free** | $0 | Up to 50 rows per upload |
| **Pro** | $49/mo | Unlimited rows, priority processing |
| **Agency** | $149/mo | API access, white label, custom SearXNG instance |

*Paywall not yet implemented — pricing is planned for v1.1.*

---

## 🔧 Configuration

Edit `utils/searxng.py` to change:
- `SEARXNG_INSTANCES` — list of SearXNG endpoints to try
- `REQUEST_DELAY` — seconds between searches (default: 1s)
- `SEARCH_TIMEOUT` — per-request timeout (default: 10s)

---

## 📋 Requirements

- Python 3.10+
- pip
- Internet access (for SearXNG public instances) or self-hosted SearXNG
