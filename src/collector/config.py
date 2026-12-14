"""Settings come from config.yaml (what to collect) and environment variables (secrets)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class Settings:
    queries: list[str]
    results_per_query: int = 5
    max_pages: int = 15
    time_filter: str = "qdr:w"  # Google-style: past week
    exclude_domains: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=lambda: ["news"])
    min_interval_seconds: float = 7.0
    sheet_tab: str = "Trends"
    sheet_webhook_url: str = ""
    sheet_webhook_token: str = ""
    firecrawl_api_key: str = ""


def load_settings(config_path: Path | None = None, require_sheet: bool = True) -> Settings:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:
        pass

    path = config_path or ROOT / "config.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    s = Settings(
        queries=raw["queries"],
        results_per_query=int(raw.get("results_per_query", 5)),
        max_pages=int(raw.get("max_pages", 15)),
        time_filter=raw.get("time_filter", "qdr:w"),
        exclude_domains=list(raw.get("exclude_domains", [])),
        sources=list(raw.get("sources", ["news"])),
        min_interval_seconds=float(raw.get("min_interval_seconds", 7.0)),
        sheet_tab=raw.get("sheet_tab", "Trends"),
        sheet_webhook_url=os.environ.get("SHEET_WEBHOOK_URL", ""),
        sheet_webhook_token=os.environ.get("SHEET_WEBHOOK_TOKEN", ""),
        firecrawl_api_key=os.environ.get("FIRECRAWL_API_KEY", ""),
    )
    if not s.firecrawl_api_key:
        raise SystemExit("FIRECRAWL_API_KEY is not set.")
    if require_sheet and not (s.sheet_webhook_url and s.sheet_webhook_token):
        raise SystemExit("SHEET_WEBHOOK_URL and SHEET_WEBHOOK_TOKEN must be set (see README).")
    return s
