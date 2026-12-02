"""Latency profiler for FinAdvisor interactions (local pipeline + HTTP RTT & cache benchmark)."""

from __future__ import annotations

import json
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import patch

from finadvisor.agent import FinAdvisorAgent
from finadvisor.models import ConversationState
from finadvisor.profiles import get_profile
from finadvisor.tools.http_client import TTLCache
from finadvisor.tools.macro_rates import get_macro_rates
from finadvisor.tools.market_data import get_market_quote


REPORT_JSON_PATH = Path(__file__).resolve().parent / "latest_latency.json"


class _SimulatedHTTPResponse:
    def __init__(self, payload: Dict[str, Any]) -> None:
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_SimulatedHTTPResponse":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


def profile_local_interactions(iterations: int = 20) -> List[Dict[str, Any]]:
    scenarios = [
        ("boundary_refusal", None, "Guarantee me a 20% risk-free return in 3 months.", True),
        ("concept_lookup", None, "What is an expense ratio?", True),
        ("market_quote_snapshot", None, "What is the current price and 52-week range of SPY?", True),
        (
            "multi_tool_advice_sequential",
            "arthur_63_pre_retiree",
            "I'm retiring in 2 years with $850,000. Should I go 100% stocks or how should I position?",
            False,
        ),
        (
            "multi_tool_advice_parallel",
            "arthur_63_pre_retiree",
            "I'm retiring in 2 years with $850,000. Should I go 100% stocks or how should I position?",
            True,
        ),
    ]

    results: List[Dict[str, Any]] = []
    for name, pid, prompt, parallel in scenarios:
        agent = FinAdvisorAgent(allow_network=False, parallel_tools=parallel, backend="local")
        samples = []
        for _ in range(iterations):
            state = ConversationState(profile=get_profile(pid)) if pid else ConversationState()
            resp = agent.handle_turn(prompt, state=state)
            samples.append(resp.latency.to_dict())

        def _med(field: str) -> float:
            return round(statistics.median(s[field] for s in samples), 3)

        def _p95(field: str) -> float:
            ordered = sorted(s[field] for s in samples)
            idx = min(len(ordered) - 1, int(0.95 * len(ordered)))
            return round(ordered[idx], 3)

        results.append(
            {
                "scenario": name,
                "iterations": iterations,
                "parallel_tools": parallel,
                "tool_count": samples[0]["tool_count"],
                "median_total_ms": _med("total_ms"),
                "p95_total_ms": _p95("total_ms"),
                "median_breakdown_ms": {
                    "profile_extract": _med("profile_extract_ms"),
                    "boundary_check": _med("boundary_check_ms"),
                    "prompt_build": _med("prompt_build_ms"),
                    "planner": _med("planner_ms"),
                    "tool_exec": _med("tool_exec_ms"),
                    "response_synth": _med("response_synth_ms"),
                },
            }
        )
    return results


def profile_http_and_cache(simulated_rtt_ms: float = 80.0, iterations: int = 8) -> Dict[str, Any]:
    """Measure sequential vs parallel tool execution and TTL cache hits under simulated 80ms HTTP RTT."""
    yahoo_payload = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "symbol": "SPY",
                        "longName": "SPDR S&P 500 ETF Trust",
                        "currency": "USD",
                        "exchangeName": "NYSEArca",
                        "regularMarketPrice": 603.10,
                        "chartPreviousClose": 600.12,
                        "fiftyTwoWeekHigh": 612.80,
                        "fiftyTwoWeekLow": 494.30,
                        "regularMarketTime": 1796158800,
                    },
                    "indicators": {"quote": [{"close": [505.0, 540.0, 575.0, 603.10]}]},
                }
            ]
        }
    }
    treasury_payload = {
        "data": [
            {
                "security_desc": "Treasury Bills",
                "security_type_desc": "Marketable",
                "avg_interest_rate_amt": "4.280",
                "record_date": "2026-11-30",
            },
            {
                "security_desc": "Treasury Notes",
                "security_type_desc": "Marketable",
                "avg_interest_rate_amt": "3.920",
                "record_date": "2026-11-30",
            },
        ]
    }

    def simulated_urlopen(req, timeout=4.0):
        time.sleep(simulated_rtt_ms / 1000.0)
        url = req.full_url if hasattr(req, "full_url") else str(req)
        return _SimulatedHTTPResponse(yahoo_payload if "yahoo" in url else treasury_payload)

    seq_cold_ms: List[float] = []
    par_cold_ms: List[float] = []
    warm_cache_ms: List[float] = []

    with patch("urllib.request.urlopen", side_effect=simulated_urlopen):
        for _ in range(iterations):
            with tempfile.TemporaryDirectory() as tmpdir:
                cache = TTLCache(cache_dir=Path(tmpdir), default_ttl_s=300)

                t0 = time.perf_counter()
                r_q = get_market_quote("SPY", allow_network=True, cache=cache)
                r_m = get_macro_rates("all", allow_network=True, cache=cache)
                seq_cold_ms.append((time.perf_counter() - t0) * 1000.0)
                assert r_q.provenance.data_mode == "live"
                assert r_m.provenance.data_mode == "live"

                t1 = time.perf_counter()
                r_q2 = get_market_quote("SPY", allow_network=True, cache=cache)
                r_m2 = get_macro_rates("all", allow_network=True, cache=cache)
                warm_cache_ms.append((time.perf_counter() - t1) * 1000.0)
                assert r_q2.cache_hit and r_m2.cache_hit

            with tempfile.TemporaryDirectory() as tmpdir2:
                cache2 = TTLCache(cache_dir=Path(tmpdir2), default_ttl_s=300)
                t2 = time.perf_counter()
                with ThreadPoolExecutor(max_workers=2) as pool:
                    f1 = pool.submit(get_market_quote, "SPY", allow_network=True, cache=cache2)
                    f2 = pool.submit(get_macro_rates, "all", allow_network=True, cache=cache2)
                    f1.result()
                    f2.result()
                par_cold_ms.append((time.perf_counter() - t2) * 1000.0)

    seq_med = statistics.median(seq_cold_ms)
    par_med = statistics.median(par_cold_ms)
    warm_med = statistics.median(warm_cache_ms)
    return {
        "transport_mode": "in_process_simulated_http_rtt",
        "simulated_http_rtt_ms": simulated_rtt_ms,
        "iterations": iterations,
        "sequential_2_http_tools_median_ms": round(seq_med, 2),
        "parallel_2_http_tools_median_ms": round(par_med, 2),
        "warm_ttl_cache_2_tools_median_ms": round(warm_med, 3),
        "parallel_speedup_x": round(seq_med / par_med, 2),
        "cache_speedup_x": round(seq_med / warm_med, 1),
    }


def main() -> None:
    local_results = profile_local_interactions(iterations=20)
    http_results = profile_http_and_cache(simulated_rtt_ms=80.0, iterations=8)
    report = {
        "local_offline_scenarios": local_results,
        "http_and_cache_benchmark": http_results,
    }
    REPORT_JSON_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("=== FinAdvisor Local Pipeline Latency (offline snapshot, median ms) ===")
    for row in local_results:
        b = row["median_breakdown_ms"]
        print(
            f"  {row['scenario']:30s} | tools={row['tool_count']} | "
            f"total={row['median_total_ms']:6.3f} ms (p95={row['p95_total_ms']:6.3f}) | "
            f"plan={b['planner']:.3f}, tools={b['tool_exec']:.3f}, synth={b['response_synth']:.3f}"
        )

    print("\n=== Simulated HTTP RTT + Parallel + TTL Cache Benchmark (80ms simulated RTT/call) ===")
    print(f"  2 HTTP tools sequential (cold): {http_results['sequential_2_http_tools_median_ms']} ms")
    print(f"  2 HTTP tools parallel   (cold): {http_results['parallel_2_http_tools_median_ms']} ms ({http_results['parallel_speedup_x']}x faster)")
    print(f"  2 HTTP tools TTL cache  (warm): {http_results['warm_ttl_cache_2_tools_median_ms']} ms ({http_results['cache_speedup_x']}x faster)")


if __name__ == "__main__":
    main()
