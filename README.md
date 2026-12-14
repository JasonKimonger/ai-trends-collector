# AI Automation Trends Collector

A scheduled data pipeline that tracks **AI automation in marketing**: what is launching, who is adopting it, and whether it is paying off. Every day it finds fresh news with [Firecrawl](https://firecrawl.dev), uses LLM extraction to turn each article into a structured record, and appends the records to a Google Sheet that builds into a dataset over time.

```
 GitHub Actions (cron, daily)
          │
          ▼
 ┌─────────────────┐   news search    ┌──────────────┐
 │ 1. Discover     │ ───────────────► │  Firecrawl   │
 │   5 queries,    │ ◄─────────────── │  /search     │
 │   past week     │   ~25 URLs       └──────────────┘
 └────────┬────────┘
          ▼
 ┌─────────────────┐   existing URLs  ┌──────────────┐
 │ 2. Dedupe       │ ◄─────────────── │ Google Sheet │
 │                 │                  │ (Apps Script)│
 │  normalize URL, │                  └──────────────┘
 │  block social   │                         ▲
 └────────┬────────┘                         │
          ▼                                  │
 ┌─────────────────┐   JSON schema    ┌──────────────┐
 │ 3. Extract      │ ───────────────► │  Firecrawl   │
 │  Pydantic-      │ ◄─────────────── │  /scrape     │
 │  validated      │  structured JSON │  (LLM)       │
 └────────┬────────┘                  └──────────────┘
          ▼                                  │
 ┌─────────────────┐   append rows           │
 │ 4. Load         │ ────────────────────────┘
 └─────────────────┘
```

## What each row contains

| column | example |
|---|---|
| `collected_at` | 2026-12-14 03:50 UTC |
| `query` | AI marketing automation trends |
| `title` / `url` / `source` | "What the hottest marketing jobs for 2027 pay…" · adage.com |
| `published_date` | 2026-12-10 |
| `category` | tool launch · case study · survey/data · funding/M&A · opinion/analysis · other |
| `summary` | 1–2 sentence neutral summary |
| `key_stat` | "75% of marketing agencies are using at least one AI tool…" (quoted from the page; blank if none) |
| `tools_mentioned` | Jasper, HubSpot, Klaviyo |
| `use_case` | email personalization, ad creative generation |
| `viability_signal` | positive · mixed · negative · unclear |
| `viability_reason` | "Agencies report a 20% increase in marketing ROI after deploying AI tools." |

## Design decisions

- **Schema-first extraction.** One Pydantic model (`PageExtraction`) is both the JSON schema sent to Firecrawl and the validator for what comes back. Anything that doesn't validate is logged and skipped, so malformed rows never reach the sheet.
- **Relevance gate.** The model also returns `is_relevant`, and off-topic pages that news search pulls in (press releases from other industries, for example) are dropped.
- **Credit control.** Search is cheap and extraction is not. URLs are de-duplicated against the sheet *before* scraping, social, video and redirect domains are blocked, and `max_pages` caps each run.
- **Idempotent.** Re-running on the same day adds nothing new. URLs are normalized (scheme, `www`, query string and trailing slash removed) before comparison.
- **Fails loudly, but only when it should.** A single bad query or page doesn't stop the run. The CI job fails only when there was work to do and nothing succeeded.

## Run it locally

```bash
python -m venv .venv && .venv/Scripts/activate      # or source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                                 # fill in the values
pytest
PYTHONPATH=src python -m collector.main --dry-run --max-pages 3   # print rows, no sheet
PYTHONPATH=src python -m collector.main                           # append to the sheet
```

Queries, page limits, time window and blocked domains are set in [`config.yaml`](config.yaml).

## Google Sheets setup (one time, about 3 minutes, no Google Cloud)

The collector writes through a small [Apps Script](apps_script/Code.gs) web app attached to the sheet. The script runs as the sheet's owner, so no Cloud project or service-account key is needed. (Many accounts block service-account keys by default through an organization policy.) Every request has to carry a shared secret token.

1. Create a sheet at https://sheets.new.
2. Open **Extensions → Apps Script**, paste in [`apps_script/Code.gs`](apps_script/Code.gs), set `TOKEN` to a long random string, and save.
3. Choose **Deploy → New deployment → Web app**, with *Execute as: Me* and *Who has access: Anyone*, then **Deploy** and authorize.
4. Put the web app URL (it ends in `/exec`) and the token in `.env` as `SHEET_WEBHOOK_URL` and `SHEET_WEBHOOK_TOKEN`.

The script creates the `Trends` tab and header row on the first write. It stores every cell as plain text, so scraped text can never run as a formula.

## Scheduling

[`.github/workflows/collect.yml`](.github/workflows/collect.yml) runs the tests and then the collector every day at 14:00 UTC. It can also be started by hand from the Actions tab, with an optional dry run. It needs these repository secrets:

| secret | value |
|---|---|
| `FIRECRAWL_API_KEY` | your Firecrawl key |
| `SHEET_WEBHOOK_URL` | the Apps Script web app URL |
| `SHEET_WEBHOOK_TOKEN` | the shared token |

## Project layout

```
src/collector/
  config.py            settings from config.yaml + env
  schema.py            PageExtraction (LLM schema), TrendRow (sheet row), URL helpers
  firecrawl_client.py  search + structured scrape
  sheets.py            Apps Script web app client: existing URLs, append
apps_script/Code.gs    the sheet-side endpoint (token-checked doGet/doPost)
  main.py              orchestration + CLI
tests/                 pytest, Firecrawl and Sheets faked (no network)
```
