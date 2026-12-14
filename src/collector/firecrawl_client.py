"""Thin wrapper around the Firecrawl SDK: search for discovery, JSON (LLM) extraction per page."""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass
from typing import Callable

from firecrawl import Firecrawl, RateLimitError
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


def retry_delay(err: Exception, default: float = 30.0) -> float:
    """Seconds to wait, from Firecrawl's 'retry after Ns' message, plus a small buffer."""
    m = re.search(r"retry after (\d+)\s*s", str(err))
    return (int(m.group(1)) + 2) if m else default


class FirecrawlClient:
    """Paces calls to stay under the per-minute rate limit and retries when it is hit anyway."""

    def __init__(
        self,
        api_key: str,
        app: Firecrawl | None = None,
        min_interval: float = 0.0,
        max_retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.app = app or Firecrawl(api_key=api_key)
        self.min_interval = min_interval
        self.max_retries = max_retries
        self.sleep = sleep
        self.clock = clock
        self._last_call = float("-inf")

    def _call(self, fn, *args, **kwargs):
        for attempt in range(self.max_retries + 1):
            wait = self._last_call + self.min_interval - self.clock()
            if wait > 0:
                self.sleep(wait)
            self._last_call = self.clock()
            try:
                return fn(*args, **kwargs)
            except RateLimitError as e:
                if attempt == self.max_retries:
                    raise
                delay = retry_delay(e)
                log.info("Rate limited; waiting %.0fs (retry %d/%d)", delay, attempt + 1, self.max_retries)
                self.sleep(delay)

    def search(
        self,
        query: str,
        limit: int,
        time_filter: str,
        exclude_domains: list[str],
        sources: list[str] | None = None,
    ) -> list[SearchHit]:
        data = self._call(self.app.search, query, limit=limit, tbs=time_filter or None, sources=sources or ["news"])
        hits = []
        for r in [*(getattr(data, "news", None) or []), *(getattr(data, "web", None) or [])]:
            url = getattr(r, "url", None)
            if url and not is_blocked(url, exclude_domains):
                hits.append(SearchHit(query=query, url=url, title=getattr(r, "title", "") or ""))
        return hits

    def extract(self, url: str) -> PageExtraction | None:
        # Format passed as a dict: the SDK's JsonFormat model serializes checkPromptInjection=null,
        # which the API rejects (firecrawl-py 4.62).
        doc = self._call(
            self.app.scrape,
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
