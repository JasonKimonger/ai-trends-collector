"""Data models: what Firecrawl extracts from a page, and the row written to the sheet."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional
from urllib.parse import urlparse

from pydantic import BaseModel, Field

Category = Literal[
    "tool launch",
    "case study",
    "survey/data",
    "funding/M&A",
    "opinion/analysis",
    "other",
]
Viability = Literal["positive", "mixed", "negative", "unclear"]


class PageExtraction(BaseModel):
    """Schema sent to Firecrawl's JSON (LLM) extraction for each article."""

    is_relevant: bool = Field(
        description="True only if the article is substantially about AI or automation in marketing/advertising/sales."
    )
    title: str = Field(description="The article's headline.")
    published_date: Optional[str] = Field(
        default=None, description="Publication date as YYYY-MM-DD if stated on the page, else null."
    )
    category: Category = Field(description="What kind of piece this is.")
    summary: str = Field(description="1-2 sentence neutral summary of the article.")
    key_stat: Optional[str] = Field(
        default=None,
        description=(
            "One specific number or statistic quoted verbatim from the page "
            "(e.g. '42% of marketers use AI agents'). Null if the page has none. Never invent one."
        ),
    )
    tools_mentioned: list[str] = Field(
        default_factory=list, description="AI / automation products or companies named (max 8)."
    )
    use_case: Optional[str] = Field(
        default=None,
        description="The marketing use case discussed, e.g. 'email personalization', 'ad creative generation'.",
    )
    viability_signal: Viability = Field(
        description=(
            "Does the article show AI marketing automation delivering business value "
            "(revenue, ROI, adoption, funding)? positive / mixed / negative / unclear."
        )
    )
    viability_reason: str = Field(description="One sentence explaining the viability_signal, citing the page.")


EXTRACTION_PROMPT = (
    "Extract structured facts about AI automation in marketing from this article. "
    "Only use information stated on the page. If a field is not present, return null."
)

HEADER = [
    "collected_at",
    "query",
    "title",
    "url",
    "source",
    "published_date",
    "category",
    "summary",
    "key_stat",
    "tools_mentioned",
    "use_case",
    "viability_signal",
    "viability_reason",
]


def extraction_schema() -> dict:
    """JSON schema for Firecrawl, without the model's own name (the LLM sometimes echoes it as the title)."""
    schema = PageExtraction.model_json_schema()
    schema.pop("title", None)
    return schema


class TrendRow(BaseModel):
    """One row in the Google Sheet."""

    collected_at: str
    query: str
    url: str
    extraction: PageExtraction

    @classmethod
    def build(cls, query: str, url: str, extraction: PageExtraction, now: datetime | None = None) -> "TrendRow":
        now = now or datetime.now(timezone.utc)
        return cls(collected_at=now.strftime("%Y-%m-%d %H:%M UTC"), query=query, url=url, extraction=extraction)

    def to_cells(self) -> list[str]:
        e = self.extraction
        return [
            self.collected_at,
            self.query,
            e.title,
            self.url,
            source_of(self.url),
            e.published_date or "",
            e.category,
            e.summary,
            e.key_stat or "",
            ", ".join(e.tools_mentioned[:8]),
            e.use_case or "",
            e.viability_signal,
            e.viability_reason,
        ]


def source_of(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def normalize_url(url: str) -> str:
    """Canonical form used for de-duplication: no scheme, www, query string, fragment or trailing slash."""
    p = urlparse(url.strip())
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return f"{host}{p.path.rstrip('/')}"
