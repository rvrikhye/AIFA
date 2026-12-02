"""Macroeconomic & U.S. Treasury interest rates tool (U.S. Treasury Fiscal Data API + fallback)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from finadvisor.models import Provenance, ToolResult, compute_age_hours, utc_now_iso
from finadvisor.tools.http_client import TTLCache, fetch_json_with_cache


SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "data" / "macro_snapshot.json"
TREASURY_RATES_URL = (
    "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/"
    "v2/accounting/od/avg_interest_rates?sort=-record_date&page%5Bsize%5D=20"
)


def _load_snapshot() -> Dict[str, Any]:
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def _filter_records(records: List[Dict[str, Any]], category: str) -> List[Dict[str, Any]]:
    if not records:
        return []
    latest_date = records[0].get("record_date")
    latest = [r for r in records if r.get("record_date") == latest_date]
    cat = category.strip().lower()
    if cat in ("", "all"):
        return latest
    filtered = [
        r for r in latest if cat in (r.get("security_desc") or "").lower()
    ]
    return filtered or latest


def get_macro_rates(
    category: str = "all",
    *,
    allow_network: bool = True,
    url: str = TREASURY_RATES_URL,
    cache: Optional[TTLCache] = None,
    ttl_s: int = 3600,
    timeout_s: float = 4.0,
) -> ToolResult:
    """Retrieve official U.S. Treasury average interest rates across marketable securities."""
    t0 = time.perf_counter()
    retrieved_at = utc_now_iso()

    kwargs: Dict[str, Any] = {
        "ttl_s": ttl_s,
        "timeout_s": timeout_s,
        "allow_network": allow_network,
    }
    if cache is not None:
        kwargs["cache"] = cache

    outcome = fetch_json_with_cache(url, **kwargs)
    if outcome.ok and outcome.payload and outcome.payload.get("data"):
        records = outcome.payload["data"]
        filtered = _filter_records(records, category)
        record_date = filtered[0].get("record_date", retrieved_at[:10]) if filtered else retrieved_at[:10]
        as_of_utc = f"{record_date}T23:59:00Z"
        rates = [
            {
                "security": r.get("security_desc"),
                "type": r.get("security_type_desc"),
                "avg_interest_rate_pct": float(r["avg_interest_rate_amt"]),
                "record_date": r.get("record_date"),
            }
            for r in filtered
            if r.get("avg_interest_rate_amt") is not None
        ]
        return ToolResult(
            ok=True,
            tool="get_macro_rates",
            data={"category": category, "record_date": record_date, "rates": rates},
            provenance=Provenance(
                source_name="U.S. Treasury Fiscal Data API",
                source_url=url,
                as_of_utc=as_of_utc,
                retrieved_at_utc=retrieved_at,
                data_mode=outcome.source_mode,
                age_hours=compute_age_hours(as_of_utc),
                freshness_note=(
                    "Served from TTL cache."
                    if outcome.cache_hit
                    else "Fetched live from U.S. Treasury Fiscal Data."
                ),
            ),
            exec_ms=(time.perf_counter() - t0) * 1000.0,
            cache_hit=outcome.cache_hit,
        )

    # Snapshot fallback
    snapshot = _load_snapshot()
    meta = snapshot["snapshot_metadata"]
    filtered = _filter_records(snapshot.get("records", []), category)
    record_date = meta["as_of_date"]
    as_of_utc = meta["as_of_utc"]
    rates = [
        {
            "security": r.get("security_desc"),
            "type": r.get("security_type_desc"),
            "avg_interest_rate_pct": float(r["avg_interest_rate_amt"]),
            "record_date": r.get("record_date"),
        }
        for r in filtered
    ]
    err_reason = outcome.error or "Live fetch unavailable."
    return ToolResult(
        ok=True,
        tool="get_macro_rates",
        data={"category": category, "record_date": record_date, "rates": rates},
        provenance=Provenance(
            source_name=meta["source_name"],
            source_url=meta["source_url"],
            as_of_utc=as_of_utc,
            retrieved_at_utc=retrieved_at,
            data_mode="snapshot_fallback",
            age_hours=compute_age_hours(as_of_utc),
            freshness_note=(
                f"Live Treasury API unavailable ({err_reason}); served bundled snapshot dated {record_date}."
            ),
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
        cache_hit=False,
    )
