import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from collector.config import Settings
from collector.firecrawl_client import FirecrawlClient, SearchHit
from collector.main import collect, select_new
from collector.schema import HEADER, PageExtraction, TrendRow, normalize_url
from collector.sheets import SheetError, SheetWriter

SAMPLE = {
    "is_relevant": True,
    "title": "Brands double AI ad spend",
    "published_date": "2026-12-10",
    "category": "survey/data",
    "summary": "A survey finds brands doubled AI ad tooling budgets.",
    "key_stat": "61% of CMOs increased AI budgets",
    "tools_mentioned": ["Jasper", "HubSpot"],
    "use_case": "ad creative generation",
    "viability_signal": "positive",
    "viability_reason": "Budgets are rising with reported ROI.",
}


def test_normalize_url_dedupes_variants():
    a = normalize_url("https://www.Example.com/post/?utm_source=x#top")
    b = normalize_url("http://example.com/post")
    assert a == b == "example.com/post"


def test_select_new_skips_seen_and_repeats_and_caps():
    hits = [SearchHit("q", u, "") for u in ["https://a.com/1", "https://a.com/1/", "https://b.com/2", "https://c.com/3"]]
    out = select_new(hits, {"b.com/2"}, limit=5)
    assert [h.url for h in out] == ["https://a.com/1", "https://c.com/3"]
    assert len(select_new(hits, set(), limit=1)) == 1


def test_row_cells_match_header():
    row = TrendRow.build("q", "https://www.news.com/x", PageExtraction(**SAMPLE), now=datetime(2026, 12, 13, tzinfo=timezone.utc))
    cells = row.to_cells()
    assert len(cells) == len(HEADER)
    d = dict(zip(HEADER, cells))
    assert d["source"] == "news.com"
    assert d["tools_mentioned"] == "Jasper, HubSpot"
    assert d["collected_at"] == "2026-12-13 00:00 UTC"


def test_schema_rejects_bad_enum():
    with pytest.raises(ValidationError):
        PageExtraction(**{**SAMPLE, "viability_signal": "great"})


class FakeApp:
    def search(self, query, **kw):
        if query == "boom":
            raise RuntimeError("search down")
        return SimpleNamespace(news=[SimpleNamespace(url='https://www.instagram.com/p/1', title='ig')], web=[SimpleNamespace(url=f"https://site.com/{query}", title=query),
                                    SimpleNamespace(url="https://site.com/shared", title="s")])

    def scrape(self, url, **kw):
        if url.endswith("bad"):
            return SimpleNamespace(json={"title": "missing fields"})
        return SimpleNamespace(json=SAMPLE)


def test_collect_end_to_end_with_fakes():
    s = Settings(queries=["one", "bad", "boom"], max_pages=10)
    rows, stats = collect(s, FirecrawlClient("x", app=FakeApp()), seen={"site.com/one"})
    # one: /one (seen) + /shared ; bad: /bad + /shared (dup) ; boom: error
    assert stats.found == 4
    assert stats.new == 2            # /shared, /bad
    assert stats.extracted == 1      # /shared
    assert stats.failed == 1         # /bad fails validation
    assert rows[0].url == "https://site.com/shared"


class FakeResp:
    def __init__(self, data):
        self.data, self.text = data, str(data)

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeSession:
    """Mimics the Apps Script web app."""

    def __init__(self, token="t"):
        self.token, self.rows, self.header = token, [], None

    def get(self, url, params, timeout):
        if params["token"] != self.token:
            return FakeResp({"ok": False, "error": "unauthorized"})
        i = HEADER.index("url")
        return FakeResp({"ok": True, "urls": [r[i] for r in self.rows]})

    def post(self, url, data, headers, timeout):
        body = json.loads(data)
        if body["token"] != self.token:
            return FakeResp({"ok": False, "error": "unauthorized"})
        self.header = body["header"]
        self.rows.extend(body["rows"])
        return FakeResp({"ok": True, "written": len(body["rows"])})


def test_sheet_writer_append_and_dedupe():
    http = FakeSession()
    w = SheetWriter("https://x/exec", "t", session=http)
    row = TrendRow.build("q", "https://www.news.com/x/", PageExtraction(**SAMPLE))
    assert w.append([row]) == 1
    assert http.header == HEADER and len(http.rows[0]) == len(HEADER)
    assert w.existing_urls() == {"news.com/x"}
    assert w.append([]) == 0


def test_sheet_writer_rejects_bad_token():
    w = SheetWriter("https://x/exec", "wrong", session=FakeSession())
    with pytest.raises(SheetError, match="unauthorized"):
        w.existing_urls()


def test_is_blocked():
    from collector.firecrawl_client import is_blocked
    assert is_blocked("https://www.google.com/goto?url=x")
    assert is_blocked("https://m.facebook.com/post")
    assert is_blocked("https://medium.com/a", ["medium.com"])
    assert not is_blocked("https://www.forbes.com/advisor/x")


def test_off_topic_pages_are_dropped():
    class OffTopicApp(FakeApp):
        def scrape(self, url, **kw):
            return SimpleNamespace(json={**SAMPLE, "is_relevant": False})
    rows, stats = collect(Settings(queries=["one"]), FirecrawlClient("x", app=OffTopicApp()), seen=set())
    assert rows == [] and stats.off_topic == 2 and stats.extracted == 0


def test_extraction_schema_has_no_model_name():
    from collector.schema import extraction_schema
    s = extraction_schema()
    assert "title" not in s and "title" in s["properties"]


def test_rate_limit_retry_waits_and_recovers():
    from firecrawl import RateLimitError
    from collector.firecrawl_client import retry_delay

    class FlakyApp(FakeApp):
        calls = 0
        def scrape(self, url, **kw):
            FlakyApp.calls += 1
            if FlakyApp.calls < 3:
                raise RateLimitError("Rate limit exceeded ... please retry after 5s, resets at ...", None, None)
            return SimpleNamespace(json=SAMPLE)

    slept = []
    fc = FirecrawlClient("x", app=FlakyApp(), sleep=slept.append, clock=lambda: 0.0)
    assert fc.extract("https://a.com/x").title == SAMPLE["title"]
    assert slept == [7, 7]
    assert retry_delay(Exception("no hint")) == 30.0


def test_min_interval_paces_calls():
    t = [0.0]
    slept = []
    def sleep(s):
        slept.append(s); t[0] += s
    fc = FirecrawlClient("x", app=FakeApp(), min_interval=7, sleep=sleep, clock=lambda: t[0])
    fc.extract("https://a.com/1"); fc.extract("https://a.com/2")
    assert slept == [7]
