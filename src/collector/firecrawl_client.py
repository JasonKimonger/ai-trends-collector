"""Thin wrapper around the Firecrawl SDK: search for discovery, JSON (LLM) extraction per page."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from firecrawl import Firecrawl
from pydantic import ValidationError

from .schema import EXTRACTION_PROMPT, PageExtraction, extraction_schema, source_of

log = logging.getLogger(__name__)

# Pages that aren't articles (social posts, video, search redirects): never worth extraction credits.
BLOCKED_DOMAINS = {
    "google.com", "youtube.com", "instagram.com", "facebook.com", "tiktok.com",
    "x.com", "twitter.com", "reddit.com", "linkedin.com", "pinterest.com",
}


@dataclass
class SearchHit:
    query: str
    url: str
    title: str


def is_blocked(url: str, extra: list[str] | None = None) -> bool:
    host = source_of(url)
    blocked = BLOCKED_DOMAINS | set(extra or [])
    return any(host == d or host.endswith("." + d) for d in blocked)


class FirecrawlClient:
    def __init__(self, api_key: str, app: Firecrawl | None = None):
        self.app = app or Firecrawl(api_key=api_key)

    def search(
        self,
        query: str,
        limit: int,
        time_filter: str,
        exclude_domains: list[str],
        sources: list[str] | None = None,
    ) -> list[SearchHit]:
        data = self.app.search(query, limit=limit, tbs=time_filter or None, sources=sources or ["news"])
        hits = []
        for r in [*(getattr(data, "news", None) or []), *(getattr(data, "web", None) or [])]:
            url = getattr(r, "url", None)
            if url and not is_blocked(url, exclude_domains):
                hits.append(SearchHit(query=query, url=url, title=getattr(r, "title", "") or ""))
        return hits

    def extract(self, url: str) -> PageExtraction | None:
        # Format passed as a dict: the SDK's JsonFormat model serializes checkPromptInjection=null,
        # which the API rejects (firecrawl-py 4.62).
        doc = self.app.scrape(
            url,
            formats=[{"type": "json", "schema": extraction_schema(), "prompt": EXTRACTION_PROMPT}],
            only_main_content=True,
            timeout=60_000,
        )
        if not doc.json:
            log.warning("No JSON returned for %s", url)
            return None
        try:
            return PageExtraction.model_validate(doc.json)
        except ValidationError as e:
            log.warning("Extraction for %s did not match schema: %s", url, e.errors()[:2])
            return None
