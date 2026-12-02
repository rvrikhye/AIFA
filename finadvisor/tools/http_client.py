"""HTTP helper with in-memory + disk TTL caching and explicit latency measurement."""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"


@dataclass
class FetchOutcome:
    ok: bool
    payload: Optional[Dict[str, Any]]
    cache_hit: bool
    source_mode: str  # "live" | "cache" | "error"
    elapsed_ms: float
    error: Optional[str] = None


class TTLCache:
    """Two-tier (in-memory + JSON file) TTL cache."""

    def __init__(self, cache_dir: Optional[Path] = None, default_ttl_s: int = 300) -> None:
        self.cache_dir = cache_dir or DEFAULT_CACHE_DIR
        self.default_ttl_s = default_ttl_s
        self._mem: Dict[str, Tuple[float, Dict[str, Any]]] = {}

    def _key_path(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self.cache_dir / f"{digest}.json"

    def get(self, key: str, ttl_s: Optional[int] = None) -> Optional[Dict[str, Any]]:
        ttl = self.default_ttl_s if ttl_s is None else ttl_s
        now = time.time()

        entry = self._mem.get(key)
        if entry is not None:
            ts, payload = entry
            if now - ts <= ttl:
                return payload
            self._mem.pop(key, None)

        path = self._key_path(key)
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                ts = float(raw.get("cached_at", 0.0))
                if now - ts <= ttl:
                    payload = raw["payload"]
                    self._mem[key] = (ts, payload)
                    return payload
            except (OSError, ValueError, KeyError):
                return None
        return None

    def set(self, key: str, payload: Dict[str, Any]) -> None:
        now = time.time()
        self._mem[key] = (now, payload)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._key_path(key).write_text(
                json.dumps({"cached_at": now, "key": key, "payload": payload}),
                encoding="utf-8",
            )
        except OSError:
            pass

    def clear(self) -> None:
        self._mem.clear()
        if self.cache_dir.exists():
            for p in self.cache_dir.glob("*.json"):
                try:
                    p.unlink()
                except OSError:
                    pass


GLOBAL_HTTP_CACHE = TTLCache()


def fetch_json_with_cache(
    url: str,
    *,
    cache: Optional[TTLCache] = GLOBAL_HTTP_CACHE,
    ttl_s: int = 300,
    timeout_s: float = 4.0,
    headers: Optional[Dict[str, str]] = None,
    allow_network: bool = True,
) -> FetchOutcome:
    """Fetch JSON from an HTTP endpoint, checking TTL cache first."""
    t0 = time.perf_counter()

    if not allow_network or os.environ.get("FINADVISOR_OFFLINE") == "1":
        return FetchOutcome(
            ok=False,
            payload=None,
            cache_hit=False,
            source_mode="error",
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            error="Network disabled or FINADVISOR_OFFLINE=1",
        )

    if cache is not None and ttl_s > 0:
        cached = cache.get(url, ttl_s=ttl_s)
        if cached is not None:
            return FetchOutcome(
                ok=True,
                payload=cached,
                cache_hit=True,
                source_mode="cache",
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )

    req_headers = {
        "User-Agent": "FinAdvisor/0.1 (Educational Research Tool; contact@example.org)",
        "Accept": "application/json",
    }
    if headers:
        req_headers.update(headers)

    req = urllib.request.Request(url, headers=req_headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            raw = resp.read().decode("utf-8")
            data = json.loads(raw)
        if cache is not None and ttl_s > 0 and isinstance(data, dict):
            cache.set(url, data)
        return FetchOutcome(
            ok=True,
            payload=data,
            cache_hit=False,
            source_mode="live",
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        )
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, OSError) as exc:
        return FetchOutcome(
            ok=False,
            payload=None,
            cache_hit=False,
            source_mode="error",
            elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            error=str(exc),
        )
