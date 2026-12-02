"""External market news & thematic idea discovery tool with source-tier classification."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from finadvisor.models import Provenance, ToolResult, compute_age_hours, utc_now_iso
from finadvisor.tools.http_client import TTLCache, fetch_json_with_cache


SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "data" / "news_snapshot.json"
YAHOO_NEWS_URL = "https://query1.finance.yahoo.com/v1/finance/search?q={query}&newsCount={limit}&quotesCount=0"

PRIMARY_PUBLISHERS = ("sec", "federal reserve", "u.s. treasury", "bls", "irs", "cfpb")
FINANCIAL_PRESS = (
    "reuters",
    "bloomberg",
    "wall street journal",
    "wsj",
    "financial times",
    "cnbc",
    "barron",
    "associated press",
    "marketwatch",
    "morningstar",
)
PR_WIRES = (
    "globenewswire",
    "pr newswire",
    "business wire",
    "accesswire",
    "ein presswire",
    "newswire",
)
PROMO_TITLE_SIGNALS = (
    "market worth usd",
    "market size",
    "projected to reach",
    "cagr of",
    "global market report",
)


def classify_source_tier(publisher: str, title: str) -> Tuple[str, str]:
    """Classify news provenance quality so syndicated PR is clearly distinguished from independent press."""
    pub_l = (publisher or "").lower()
    title_l = (title or "").lower()
    if any(p in pub_l for p in PRIMARY_PUBLISHERS):
        return "primary_official", "Primary regulatory or government source."
    if any(p in pub_l for p in PR_WIRES) or any(sig in title_l for sig in PROMO_TITLE_SIGNALS):
        return (
            "syndicated_pr",
            "Syndicated press release / market-research promo; verify claims against SEC filings before relying on growth projections.",
        )
    if any(p in pub_l for p in FINANCIAL_PRESS):
        return "financial_press", "Independent financial news outlet (verify thesis with primary filings)."
    return "general_media", "General or third-party financial commentary; treat as a research starting point only."


def _load_snapshot() -> Dict[str, Any]:
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def search_market_news(
    query: str = "stock market investing",
    *,
    limit: int = 5,
    allow_network: bool = True,
    cache: Optional[TTLCache] = None,
    ttl_s: int = 600,
    timeout_s: float = 4.0,
) -> ToolResult:
    """Fetch recent market news articles with publisher, timestamp, age, and source-tier tags."""
    t0 = time.perf_counter()
    clean_query = (query or "stock market investing").strip()
    limit = max(1, min(10, int(limit)))
    retrieved_at = utc_now_iso()
    url = YAHOO_NEWS_URL.format(query=quote(clean_query), limit=limit)

    kwargs: Dict[str, Any] = {
        "ttl_s": ttl_s,
        "timeout_s": timeout_s,
        "allow_network": allow_network,
    }
    if cache is not None:
        kwargs["cache"] = cache

    outcome = fetch_json_with_cache(url, **kwargs)
    if outcome.ok and outcome.payload and outcome.payload.get("news"):
        raw_items = outcome.payload["news"][:limit]
        articles: List[Dict[str, Any]] = []
        newest_iso = retrieved_at
        for idx, item in enumerate(raw_items):
            ts = item.get("providerPublishTime")
            if ts:
                pub_iso = (
                    datetime.fromtimestamp(int(ts), tz=timezone.utc)
                    .replace(microsecond=0)
                    .isoformat()
                    .replace("+00:00", "Z")
                )
            else:
                pub_iso = retrieved_at
            if idx == 0:
                newest_iso = pub_iso
            pub = item.get("publisher") or "Unknown Publisher"
            title = item.get("title") or ""
            tier, tier_note = classify_source_tier(pub, title)
            articles.append(
                {
                    "title": title,
                    "publisher": pub,
                    "link": item.get("link") or "",
                    "published_at_utc": pub_iso,
                    "age_hours": compute_age_hours(pub_iso),
                    "related_tickers": item.get("relatedTickers") or [],
                    "source_tier": tier,
                    "tier_note": tier_note,
                }
            )
        return ToolResult(
            ok=True,
            tool="search_market_news",
            data={"query": clean_query, "articles": articles},
            provenance=Provenance(
                source_name="Yahoo Finance News Search API",
                source_url=url,
                as_of_utc=newest_iso,
                retrieved_at_utc=retrieved_at,
                data_mode=outcome.source_mode,
                age_hours=compute_age_hours(newest_iso),
                freshness_note=(
                    "Served from TTL cache."
                    if outcome.cache_hit
                    else "Fetched live headlines from Yahoo Finance."
                ),
            ),
            exec_ms=(time.perf_counter() - t0) * 1000.0,
            cache_hit=outcome.cache_hit,
        )

    # Snapshot fallback
    snapshot = _load_snapshot()
    meta = snapshot["snapshot_metadata"]
    q_tokens = set(clean_query.lower().replace(",", " ").split())
    scored: List[Tuple[int, Dict[str, Any]]] = []
    for art in snapshot.get("articles", []):
        hay = (
            art.get("title", "").lower()
            + " "
            + " ".join(art.get("topics", []))
            + " "
            + " ".join(t.lower() for t in art.get("related_tickers", []))
        )
        score = sum(1 for tok in q_tokens if tok in hay)
        scored.append((score, art))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    selected = [a for s, a in scored if s > 0][:limit] or [a for _, a in scored[:limit]]

    articles = []
    for art in selected:
        tier, tier_note = classify_source_tier(art.get("publisher", ""), art.get("title", ""))
        pub_iso = art.get("published_at_utc", meta["as_of_utc"])
        articles.append(
            {
                "title": art["title"],
                "publisher": art["publisher"],
                "link": art["link"],
                "published_at_utc": pub_iso,
                "age_hours": compute_age_hours(pub_iso),
                "related_tickers": art.get("related_tickers", []),
                "source_tier": tier,
                "tier_note": tier_note,
            }
        )

    err_reason = outcome.error or "Live news unavailable."
    return ToolResult(
        ok=True,
        tool="search_market_news",
        data={"query": clean_query, "articles": articles},
        provenance=Provenance(
            source_name=meta["source_name"],
            source_url=url,
            as_of_utc=meta["as_of_utc"],
            retrieved_at_utc=retrieved_at,
            data_mode="snapshot_fallback",
            age_hours=compute_age_hours(meta["as_of_utc"]),
            freshness_note=f"Live news API unavailable ({err_reason}); served bundled snapshot.",
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
        cache_hit=False,
    )
