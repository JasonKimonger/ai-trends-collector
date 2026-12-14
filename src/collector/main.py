"""Entry point: search -> dedupe -> extract -> append.

    python -m collector.main            # write to the sheet
    python -m collector.main --dry-run  # print rows, no sheet needed
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass
from pathlib import Path

from .config import Settings, load_settings
from .firecrawl_client import FirecrawlClient, SearchHit
from .schema import HEADER, TrendRow, normalize_url

log = logging.getLogger("collector")


@dataclass
class RunStats:
    found: int = 0
    new: int = 0
    extracted: int = 0
    failed: int = 0
    off_topic: int = 0
    written: int = 0


def select_new(hits: list[SearchHit], seen: set[str], limit: int) -> list[SearchHit]:
    """Drop URLs already in the sheet or repeated across queries; keep at most `limit`."""
    out, seen = [], set(seen)
    for h in hits:
        key = normalize_url(h.url)
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
        if len(out) >= limit:
            break
    return out


def collect(settings: Settings, fc: FirecrawlClient, seen: set[str]) -> tuple[list[TrendRow], RunStats]:
    stats = RunStats()
    hits: list[SearchHit] = []
    for q in settings.queries:
        try:
            got = fc.search(
                q, settings.results_per_query, settings.time_filter, settings.exclude_domains, settings.sources
            )
        except Exception as e:  # one bad query shouldn't kill the run
            log.error("Search failed for %r: %s", q, e)
            continue
        log.info("%-55s %d results", q[:55], len(got))
        hits.extend(got)
    stats.found = len(hits)

    todo = select_new(hits, seen, settings.max_pages)
    stats.new = len(todo)

    rows: list[TrendRow] = []
    for h in todo:
        try:
            ext = fc.extract(h.url)
        except Exception as e:
            log.warning("Scrape failed for %s: %s", h.url, e)
            ext = None
        if ext is None:
            stats.failed += 1
            continue
        if not ext.is_relevant:
            log.info("Off-topic, skipped: %s", h.url)
            stats.off_topic += 1
            continue
        if not ext.title.strip() or ext.title == "PageExtraction":
            ext.title = h.title
        rows.append(TrendRow.build(h.query, h.url, ext))
        stats.extracted += 1
    return rows, stats


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print rows instead of writing to the sheet")
    ap.add_argument("--config", type=Path, help="alternate config.yaml")
    ap.add_argument("--max-pages", type=int, help="override max_pages for this run")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    settings = load_settings(args.config, require_sheet=not args.dry_run)
    if args.max_pages is not None:
        settings.max_pages = args.max_pages
    fc = FirecrawlClient(settings.firecrawl_api_key, min_interval=settings.min_interval_seconds)

    sheet = None
    seen: set[str] = set()
    if not args.dry_run:
        from .sheets import SheetWriter

        sheet = SheetWriter(settings.sheet_webhook_url, settings.sheet_webhook_token)
        sheet.ensure_header()
        seen = sheet.existing_urls()
        log.info("%d URLs already in sheet", len(seen))

    rows, stats = collect(settings, fc, seen)

    if sheet:
        stats.written = sheet.append(rows)
    else:
        for r in rows:
            print(json.dumps(dict(zip(HEADER, r.to_cells())), indent=2))

    log.info(
        "Done: found=%d new=%d extracted=%d off_topic=%d failed=%d written=%d",
        stats.found, stats.new, stats.extracted, stats.off_topic, stats.failed, stats.written,
    )
    # Fail the CI job only if there was work to do and nothing succeeded.
    return 1 if stats.new and not (stats.extracted or stats.off_topic) else 0


if __name__ == "__main__":
    raise SystemExit(main())
