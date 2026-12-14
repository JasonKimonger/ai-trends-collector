"""Google Sheets I/O through an Apps Script web app (apps_script/Code.gs) bound to the sheet.

No Google Cloud project or service-account key needed: the script runs as the sheet's owner
and only accepts requests carrying the shared token.
"""

from __future__ import annotations

import json

import requests

from .schema import HEADER, TrendRow, normalize_url


class SheetError(RuntimeError):
    pass


class SheetWriter:
    def __init__(self, webhook_url: str, token: str, session: requests.Session | None = None, timeout: int = 60):
        self.url = webhook_url
        self.token = token
        self.http = session or requests.Session()
        self.timeout = timeout

    def _check(self, resp) -> dict:
        resp.raise_for_status()
        try:
            data = resp.json()
        except ValueError as e:
            raise SheetError(f"Sheet script returned non-JSON (is the web app deployed for 'Anyone'?): {resp.text[:200]}") from e
        if not data.get("ok"):
            raise SheetError(f"Sheet script error: {data.get('error', data)}")
        return data

    def ensure_header(self) -> None:
        """The script writes the header on first append and rejects a mismatched one."""

    def existing_urls(self) -> set[str]:
        data = self._check(self.http.get(self.url, params={"token": self.token}, timeout=self.timeout))
        return {normalize_url(u) for u in data.get("urls", []) if u}

    def append(self, rows: list[TrendRow]) -> int:
        if not rows:
            return 0
        payload = {"token": self.token, "header": HEADER, "rows": [r.to_cells() for r in rows]}
        # Apps Script replies with a 302 to the result; requests follows it with a GET, which is what it expects.
        resp = self.http.post(
            self.url, data=json.dumps(payload), headers={"Content-Type": "application/json"}, timeout=self.timeout
        )
        return int(self._check(resp).get("written", 0))
