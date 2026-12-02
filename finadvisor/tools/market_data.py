"""External market quote & historical volatility tool (Yahoo Finance Chart API + fallback snapshot)."""

from __future__ import annotations

import hashlib
import json
import math
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from finadvisor.models import Provenance, ToolResult, compute_age_hours, utc_now_iso
from finadvisor.tools.http_client import TTLCache, fetch_json_with_cache


SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "data" / "market_snapshot.json"
YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range=1y&interval=1d"


def _load_snapshot() -> Dict[str, Any]:
    return json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))


def _compute_metrics_from_closes(closes: List[Optional[float]]) -> Dict[str, Optional[float]]:
    clean = [float(c) for c in closes if c is not None and c > 0]
    if len(clean) < 2:
        return {"return_1y_pct": None, "annualized_volatility_pct": None}
    ret_1y = ((clean[-1] / clean[0]) - 1.0) * 100.0
    log_rets = [math.log(clean[i] / clean[i - 1]) for i in range(1, len(clean))]
    if len(log_rets) < 2:
        vol = None
    else:
        mean_r = sum(log_rets) / len(log_rets)
        var_r = sum((r - mean_r) ** 2 for r in log_rets) / (len(log_rets) - 1)
        vol = math.sqrt(var_r) * math.sqrt(252.0) * 100.0
    return {
        "return_1y_pct": round(ret_1y, 2),
        "annualized_volatility_pct": round(vol, 2) if vol is not None else None,
    }


def get_market_quote(
    symbol: str,
    *,
    allow_network: bool = True,
    base_url_template: str = YAHOO_CHART_URL,
    cache: Optional[TTLCache] = None,
    ttl_s: int = 300,
    timeout_s: float = 4.0,
) -> ToolResult:
    """Retrieve current market quote, 52-week range, 1Y return, and volatility for a ticker."""
    t0 = time.perf_counter()
    clean_symbol = symbol.strip().upper()
    retrieved_at = utc_now_iso()

    if not clean_symbol or len(clean_symbol) > 12:
        return ToolResult(
            ok=False,
            tool="get_market_quote",
            data={},
            provenance=Provenance(
                source_name="Input Validation",
                source_url="",
                as_of_utc=retrieved_at,
                retrieved_at_utc=retrieved_at,
                data_mode="error",
                age_hours=0.0,
                freshness_note="Invalid ticker symbol.",
            ),
            error=f"Invalid ticker symbol: {symbol!r}",
            exec_ms=(time.perf_counter() - t0) * 1000.0,
        )

    url = base_url_template.format(symbol=quote(clean_symbol))
    kwargs: Dict[str, Any] = {
        "ttl_s": ttl_s,
        "timeout_s": timeout_s,
        "allow_network": allow_network,
    }
    if cache is not None:
        kwargs["cache"] = cache

    outcome = fetch_json_with_cache(url, **kwargs)
    if outcome.ok and outcome.payload:
        try:
            chart = outcome.payload.get("chart", {})
            results = chart.get("result") or []
            if results:
                meta = results[0].get("meta", {})
                indicators = results[0].get("indicators", {}).get("quote", [{}])
                closes = indicators[0].get("close", []) if indicators else []
                metrics = _compute_metrics_from_closes(closes)
                price = meta.get("regularMarketPrice")
                prev_close = meta.get("chartPreviousClose") or meta.get("previousClose")
                change_pct = None
                if price is not None and prev_close:
                    change_pct = round(((float(price) / float(prev_close)) - 1.0) * 100.0, 2)
                market_ts = meta.get("regularMarketTime")
                if market_ts:
                    as_of_utc = (
                        datetime.fromtimestamp(int(market_ts), tz=timezone.utc)
                        .replace(microsecond=0)
                        .isoformat()
                        .replace("+00:00", "Z")
                    )
                else:
                    as_of_utc = retrieved_at

                # Enrich with known expense ratio if ETF is in reference metadata
                snapshot = _load_snapshot()
                ref = snapshot.get("symbols", {}).get(clean_symbol, {})
                data = {
                    "symbol": clean_symbol,
                    "name": meta.get("longName") or meta.get("shortName") or ref.get("name") or clean_symbol,
                    "asset_type": ref.get("asset_type") or meta.get("instrumentType") or "Security",
                    "currency": meta.get("currency", "USD"),
                    "exchange": meta.get("fullExchangeName") or meta.get("exchangeName") or "",
                    "price": round(float(price), 2) if price is not None else None,
                    "previous_close": round(float(prev_close), 2) if prev_close is not None else None,
                    "change_pct": change_pct,
                    "week_52_high": meta.get("fiftyTwoWeekHigh"),
                    "week_52_low": meta.get("fiftyTwoWeekLow"),
                    "return_1y_pct": metrics["return_1y_pct"],
                    "annualized_volatility_pct": metrics["annualized_volatility_pct"],
                    "expense_ratio_pct": ref.get("expense_ratio_pct"),
                }
                age_h = compute_age_hours(as_of_utc)
                return ToolResult(
                    ok=True,
                    tool="get_market_quote",
                    data=data,
                    provenance=Provenance(
                        source_name="Yahoo Finance Chart API",
                        source_url=url,
                        as_of_utc=as_of_utc,
                        retrieved_at_utc=retrieved_at,
                        data_mode=outcome.source_mode,
                        age_hours=age_h,
                        freshness_note=(
                            "Served from TTL cache."
                            if outcome.cache_hit
                            else "Fetched live from Yahoo Finance."
                        ),
                    ),
                    exec_ms=(time.perf_counter() - t0) * 1000.0,
                    cache_hit=outcome.cache_hit,
                )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            outcome_err = f"Failed to parse Yahoo response: {exc}"
        else:
            outcome_err = "Ticker not found in live response."
    else:
        outcome_err = outcome.error or "Live fetch unavailable."

    # Snapshot fallback
    snapshot = _load_snapshot()
    symbols = snapshot.get("symbols", {})
    if clean_symbol in symbols:
        entry = dict(symbols[clean_symbol])
        as_of_utc = entry.get("as_of_utc") or snapshot["snapshot_metadata"]["as_of_utc"]
        age_h = compute_age_hours(as_of_utc)
        entry["symbol"] = clean_symbol
        return ToolResult(
            ok=True,
            tool="get_market_quote",
            data=entry,
            provenance=Provenance(
                source_name=snapshot["snapshot_metadata"]["source_name"],
                source_url=url,
                as_of_utc=as_of_utc,
                retrieved_at_utc=retrieved_at,
                data_mode="snapshot_fallback",
                age_hours=age_h,
                freshness_note=(
                    f"Live API unavailable ({outcome_err}); served bundled snapshot from {as_of_utc}."
                ),
            ),
            exec_ms=(time.perf_counter() - t0) * 1000.0,
            cache_hit=False,
        )

    return ToolResult(
        ok=False,
        tool="get_market_quote",
        data={"symbol": clean_symbol},
        provenance=Provenance(
            source_name="Yahoo Finance Chart API",
            source_url=url,
            as_of_utc=retrieved_at,
            retrieved_at_utc=retrieved_at,
            data_mode="error",
            age_hours=0.0,
            freshness_note=f"No live data or local snapshot available for {clean_symbol}.",
        ),
        error=f"Symbol {clean_symbol!r} not found (live reason: {outcome_err}).",
        exec_ms=(time.perf_counter() - t0) * 1000.0,
        cache_hit=False,
    )


def get_market_candles(
    symbol: str,
    *,
    days: int = 60,
    allow_network: bool = True,
    cache: Optional[TTLCache] = None,
    ttl_s: int = 300,
    timeout_s: float = 4.0,
) -> ToolResult:
    """Fetch daily OHLC candlesticks (live Yahoo Finance, or deterministic snapshot-anchored fallback)."""
    t0 = time.perf_counter()
    clean_symbol = symbol.strip().upper()
    retrieved_at = utc_now_iso()
    days = max(15, min(180, int(days)))
    range_param = "3mo" if days <= 65 else "6mo"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{quote(clean_symbol)}?range={range_param}&interval=1d"

    kwargs: Dict[str, Any] = {
        "ttl_s": ttl_s,
        "timeout_s": timeout_s,
        "allow_network": allow_network,
    }
    if cache is not None:
        kwargs["cache"] = cache

    outcome = fetch_json_with_cache(url, **kwargs)
    if outcome.ok and outcome.payload:
        try:
            results = outcome.payload.get("chart", {}).get("result") or []
            if results:
                r0 = results[0]
                meta = r0.get("meta", {})
                timestamps = r0.get("timestamp") or []
                q = (r0.get("indicators", {}).get("quote") or [{}])[0]
                opens, highs, lows, closes, vols = (
                    q.get("open", []),
                    q.get("high", []),
                    q.get("low", []),
                    q.get("close", []),
                    q.get("volume", []),
                )
                candles: List[Dict[str, Any]] = []
                for ts, o, h, l, c, v in zip(timestamps, opens, highs, lows, closes, vols):
                    if None in (o, h, l, c):
                        continue
                    dt_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
                    candles.append(
                        {
                            "date": dt_str,
                            "open": round(float(o), 2),
                            "high": round(float(h), 2),
                            "low": round(float(l), 2),
                            "close": round(float(c), 2),
                            "volume": int(v or 0),
                        }
                    )
                if candles:
                    candles = candles[-days:]
                    as_of_utc = f"{candles[-1]['date']}T21:00:00Z"
                    return ToolResult(
                        ok=True,
                        tool="get_market_candles",
                        data={
                            "symbol": clean_symbol,
                            "name": meta.get("longName") or meta.get("shortName") or clean_symbol,
                            "currency": meta.get("currency", "USD"),
                            "candles": candles,
                        },
                        provenance=Provenance(
                            source_name="Yahoo Finance Chart API (Daily OHLC)",
                            source_url=url,
                            as_of_utc=as_of_utc,
                            retrieved_at_utc=retrieved_at,
                            data_mode=outcome.source_mode,
                            age_hours=compute_age_hours(as_of_utc),
                            freshness_note="Live daily OHLC candlesticks." if not outcome.cache_hit else "Cached daily OHLC candlesticks.",
                        ),
                        exec_ms=(time.perf_counter() - t0) * 1000.0,
                        cache_hit=outcome.cache_hit,
                    )
        except (KeyError, IndexError, TypeError, ValueError):
            pass

    # Deterministic offline fallback anchored to bundled snapshot price & realized volatility
    snapshot = _load_snapshot()
    entry = snapshot.get("symbols", {}).get(clean_symbol)
    if not entry:
        return ToolResult(
            ok=False,
            tool="get_market_candles",
            data={"symbol": clean_symbol, "candles": []},
            provenance=Provenance(
                source_name="Yahoo Finance Chart API",
                source_url=url,
                as_of_utc=retrieved_at,
                retrieved_at_utc=retrieved_at,
                data_mode="error",
                age_hours=0.0,
                freshness_note=f"No live data or local snapshot for {clean_symbol}.",
            ),
            error=f"Symbol {clean_symbol!r} not found.",
            exec_ms=(time.perf_counter() - t0) * 1000.0,
        )

    end_price = float(entry["price"])
    ann_vol = float(entry.get("annualized_volatility_pct") or 15.0) / 100.0
    daily_sigma = max(0.001, ann_vol / math.sqrt(252.0))
    ret_1y = float(entry.get("return_1y_pct") or 8.0) / 100.0
    daily_drift = ret_1y / 252.0
    low_52 = float(entry.get("week_52_low") or end_price * 0.8)
    high_52 = float(entry.get("week_52_high") or end_price * 1.15)

    seed = int(hashlib.sha256(f"{clean_symbol}:{days}".encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed)

    # Walk backwards from end_price so final close equals snapshot price exactly
    closes_rev = [end_price]
    for _ in range(days - 1):
        shock = rng.gauss(daily_drift, daily_sigma)
        prev = closes_rev[-1] / math.exp(shock)
        prev = max(low_52 * 0.98, min(high_52 * 1.02, prev))
        closes_rev.append(prev)
    closes = list(reversed(closes_rev))

    as_of_utc = entry.get("as_of_utc") or snapshot["snapshot_metadata"]["as_of_utc"]
    end_dt = datetime.fromisoformat(as_of_utc.replace("Z", "+00:00"))
    trading_dates: List[datetime] = []
    cur = end_dt
    while len(trading_dates) < days:
        if cur.weekday() < 5:
            trading_dates.append(cur)
        cur -= timedelta(days=1)
    trading_dates.reverse()

    candles = []
    for idx, (dt, c) in enumerate(zip(trading_dates, closes)):
        o = closes[idx - 1] * (1.0 + rng.gauss(0.0, daily_sigma * 0.25)) if idx > 0 else c * (1.0 - daily_drift)
        wick_up = abs(rng.gauss(0.0, daily_sigma * 0.6))
        wick_dn = abs(rng.gauss(0.0, daily_sigma * 0.6))
        h = max(o, c) * (1.0 + wick_up)
        l = min(o, c) * (1.0 - wick_dn)
        candles.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "open": round(o, 2),
                "high": round(h, 2),
                "low": round(max(0.01, l), 2),
                "close": round(c, 2),
                "volume": int(1_000_000 * (1.0 + rng.random() * 4.0)),
            }
        )

    return ToolResult(
        ok=True,
        tool="get_market_candles",
        data={
            "symbol": clean_symbol,
            "name": entry.get("name", clean_symbol),
            "currency": entry.get("currency", "USD"),
            "candles": candles,
        },
        provenance=Provenance(
            source_name=f"{snapshot['snapshot_metadata']['source_name']} (Simulated OHLC Path)",
            source_url=url,
            as_of_utc=as_of_utc,
            retrieved_at_utc=retrieved_at,
            data_mode="snapshot_simulated_ohlc",
            age_hours=compute_age_hours(as_of_utc),
            freshness_note=(
                f"Live Yahoo OHLC unavailable; generated deterministic {days}-day path anchored to "
                f"{clean_symbol} snapshot close (${end_price:.2f}) and realized volatility ({ann_vol*100:.1f}%)."
            ),
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
        cache_hit=False,
    )
