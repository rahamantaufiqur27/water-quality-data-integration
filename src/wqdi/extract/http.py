"""Shared HTTP helper with retry and backoff for public data services."""

from __future__ import annotations

import time

import requests

USER_AGENT = "wqdi/0.1 (water quality data integration research)"


def get(url: str, params: dict | None = None, *, timeout: int = 180,
        retries: int = 5, backoff: float = 4.0,
        session: requests.Session | None = None) -> requests.Response:
    """GET with retries on connection errors and 429/5xx responses."""
    http = session or requests
    last: Exception | None = None
    for attempt in range(retries):
        try:
            resp = http.get(url, params=params, timeout=timeout,
                            headers={"User-Agent": USER_AGENT})
            if resp.status_code == 429 or resp.status_code >= 500:
                raise requests.HTTPError(f"{resp.status_code} from {url}")
            resp.raise_for_status()
            return resp
        except requests.RequestException as exc:  # includes truncated responses
            last = exc
            if attempt < retries - 1:
                time.sleep(backoff * (attempt + 1))
    raise RuntimeError(f"request failed after {retries} attempts: {url}") from last
