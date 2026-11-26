"""Small client for the Beatplan database, through Supabase's REST API (PostgREST).

Kept free of Odoo imports so it can be replaced by a fake in tests.
"""
import json
import logging

import requests

_logger = logging.getLogger(__name__)

PAGE_SIZE = 1000
TIMEOUT = 30


class BeatplanError(Exception):
    """Raised when the Beatplan (Supabase) API returns an error."""


class BeatplanClient:
    def __init__(self, url, service_key, session=None):
        if not url or not service_key:
            raise BeatplanError("Set the Beatplan Supabase URL and service key in Settings.")
        self.base = url.rstrip("/") + "/rest/v1"
        self.session = session or requests.Session()
        self.session.headers.update({
            "apikey": service_key,
            "Authorization": "Bearer %s" % service_key,
            "Content-Type": "application/json",
        })

    # ------------------------------------------------------------------ helpers
    def _request(self, method, table, params=None, body=None, prefer=None, extra_headers=None):
        headers = {}
        if prefer:
            headers["Prefer"] = prefer
        if extra_headers:
            headers.update(extra_headers)
        url = "%s/%s" % (self.base, table)
        try:
            resp = self.session.request(
                method, url, params=params,
                data=json.dumps(body) if body is not None else None,
                headers=headers, timeout=TIMEOUT,
            )
        except requests.RequestException as exc:
            raise BeatplanError("Cannot reach Beatplan at %s: %s" % (self.base, exc)) from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json()
                detail = detail.get("message") or detail
            except ValueError:
                detail = resp.text[:300]
            raise BeatplanError("Beatplan %s %s failed (%s): %s" % (method, table, resp.status_code, detail))
        if not resp.content:
            return []
        return resp.json()

    # ------------------------------------------------------------------ public
    def select(self, table, params=None):
        """Return all rows matching the PostgREST query params, paging through them."""
        params = dict(params or {})
        rows, offset = [], 0
        while True:
            page = self._request(
                "GET", table, params=params,
                extra_headers={"Range-Unit": "items", "Range": "%d-%d" % (offset, offset + PAGE_SIZE - 1)},
            )
            rows.extend(page)
            if len(page) < PAGE_SIZE:
                return rows
            offset += PAGE_SIZE

    def upsert(self, table, rows, on_conflict):
        if not rows:
            return []
        return self._request(
            "POST", table, params={"on_conflict": on_conflict}, body=rows,
            prefer="resolution=merge-duplicates,return=representation",
        )

    def update(self, table, filters, values):
        return self._request("PATCH", table, params=filters, body=values, prefer="return=representation")

    def ping(self):
        self._request("GET", "products", params={"select": "id", "limit": 1})
        return True
