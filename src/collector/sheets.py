"""Google Sheets I/O via a service account."""

from __future__ import annotations

import json
import os

import gspread
from google.oauth2.service_account import Credentials

from .schema import HEADER, TrendRow, normalize_url

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def _credentials() -> Credentials:
    """GOOGLE_SERVICE_ACCOUNT_JSON (raw JSON, used in CI) or GOOGLE_APPLICATION_CREDENTIALS (file path, local)."""
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if raw:
        return Credentials.from_service_account_info(json.loads(raw), scopes=SCOPES)
    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if path:
        return Credentials.from_service_account_file(path, scopes=SCOPES)
    raise SystemExit("Set GOOGLE_SERVICE_ACCOUNT_JSON or GOOGLE_APPLICATION_CREDENTIALS.")


class SheetWriter:
    def __init__(self, sheet_id: str, tab: str, worksheet: gspread.Worksheet | None = None):
        if worksheet is None:
            book = gspread.authorize(_credentials()).open_by_key(sheet_id)
            try:
                worksheet = book.worksheet(tab)
            except gspread.WorksheetNotFound:
                worksheet = book.add_worksheet(tab, rows=1000, cols=len(HEADER))
        self.ws = worksheet

    def ensure_header(self) -> None:
        if self.ws.row_values(1) != HEADER:
            if any(self.ws.row_values(1)):
                raise SystemExit(f"Row 1 of the sheet is not the expected header: {HEADER}")
            self.ws.update(range_name="A1", values=[HEADER])

    def existing_urls(self) -> set[str]:
        col = HEADER.index("url") + 1
        return {normalize_url(u) for u in self.ws.col_values(col)[1:] if u}

    def append(self, rows: list[TrendRow]) -> int:
        if rows:
            self.ws.append_rows([r.to_cells() for r in rows], value_input_option="RAW")
        return len(rows)
