"""Tool schemas and sequential/parallel execution registry."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Tuple

from finadvisor.models import ToolCallRecord, ToolResult
from finadvisor.tools.calculator import analyze_portfolio_scenario
from finadvisor.tools.concepts import lookup_financial_concept
from finadvisor.tools.macro_rates import get_macro_rates
from finadvisor.tools.market_data import get_market_quote
from finadvisor.tools.market_news import search_market_news


TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "get_market_quote",
        "description": (
            "Fetch current price, 1-day change, 52-week high/low, 1-year return, and annualized "
            "volatility for a stock, ETF, or index ticker (e.g., SPY, VTI, BND, SGOV, NVDA)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Ticker symbol, e.g. SPY, VTI, NVDA."}
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "get_macro_rates",
        "description": (
            "Fetch official U.S. Treasury average interest rates (Bills, Notes, Bonds, TIPS) "
            "with record date and source metadata."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "description": "Filter such as 'all', 'bills', 'notes', 'bonds', or 'tips'.",
                    "default": "all",
                }
            },
            "required": [],
        },
    },
    {
        "name": "lookup_financial_concept",
        "description": (
            "Look up an authoritative definition, formula, worked example, and reference URL for "
            "a financial concept (e.g., expense_ratio, sequence_of_returns_risk, roth_ira, emergency_fund)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Financial concept or term to look up."}
            },
            "required": ["topic"],
        },
    },
    {
        "name": "analyze_portfolio_scenario",
        "description": (
            "Run deterministic financial calculations for compound growth, real inflation-adjusted "
            "value, expense-ratio fee drag comparison, and retirement withdrawal shock testing."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "initial_amount_usd": {"type": "number", "default": 0.0},
                "monthly_contribution_usd": {"type": "number", "default": 0.0},
                "years": {"type": "integer", "default": 10},
                "expected_annual_return_pct": {"type": "number", "default": 7.0},
                "inflation_pct": {"type": "number", "default": 2.5},
                "expense_ratio_pct": {"type": "number", "default": 0.05},
                "comparison_expense_ratio_pct": {"type": "number"},
                "annual_withdrawal_usd": {"type": "number"},
                "early_drawdown_pct": {"type": "number"},
            },
            "required": ["years"],
        },
    },
    {
        "name": "search_market_news",
        "description": (
            "Search recent financial market news and thematic headlines with publisher, publication timestamp, "
            "and source-quality tier (financial_press vs. syndicated_pr)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Topic, sector, or ticker to search."},
                "limit": {"type": "integer", "default": 4},
            },
            "required": ["query"],
        },
    },
]


class ToolRegistry:
    """Dispatches tool calls with configurable network policy and parallel execution."""

    def __init__(self, *, allow_network: bool = True) -> None:
        self.allow_network = allow_network
        self._handlers: Dict[str, Callable[..., ToolResult]] = {
            "get_market_quote": self._run_market_quote,
            "get_macro_rates": self._run_macro_rates,
            "lookup_financial_concept": self._run_concept,
            "analyze_portfolio_scenario": self._run_calc,
            "search_market_news": self._run_news,
        }

    def _run_news(self, **kwargs: Any) -> ToolResult:
        return search_market_news(
            query=str(kwargs.get("query", "stock market investing")),
            limit=int(kwargs.get("limit", 4)),
            allow_network=self.allow_network,
        )

    def _run_market_quote(self, **kwargs: Any) -> ToolResult:
        return get_market_quote(
            symbol=str(kwargs.get("symbol", "")),
            allow_network=self.allow_network,
        )

    def _run_macro_rates(self, **kwargs: Any) -> ToolResult:
        return get_macro_rates(
            category=str(kwargs.get("category", "all")),
            allow_network=self.allow_network,
        )

    def _run_concept(self, **kwargs: Any) -> ToolResult:
        return lookup_financial_concept(
            topic=str(kwargs.get("topic", "")),
            allow_network=self.allow_network,
        )

    def _run_calc(self, **kwargs: Any) -> ToolResult:
        return analyze_portfolio_scenario(
            initial_amount_usd=float(kwargs.get("initial_amount_usd", 0.0)),
            monthly_contribution_usd=float(kwargs.get("monthly_contribution_usd", 0.0)),
            years=int(kwargs.get("years", 10)),
            expected_annual_return_pct=float(kwargs.get("expected_annual_return_pct", 7.0)),
            inflation_pct=float(kwargs.get("inflation_pct", 2.5)),
            expense_ratio_pct=float(kwargs.get("expense_ratio_pct", 0.05)),
            comparison_expense_ratio_pct=(
                float(kwargs["comparison_expense_ratio_pct"])
                if kwargs.get("comparison_expense_ratio_pct") is not None
                else None
            ),
            annual_withdrawal_usd=(
                float(kwargs["annual_withdrawal_usd"])
                if kwargs.get("annual_withdrawal_usd") is not None
                else None
            ),
            early_drawdown_pct=(
                float(kwargs["early_drawdown_pct"])
                if kwargs.get("early_drawdown_pct") is not None
                else None
            ),
        )

    def execute_one(self, tool_name: str, arguments: Dict[str, Any]) -> ToolCallRecord:
        handler = self._handlers.get(tool_name)
        if handler is None:
            from finadvisor.models import Provenance, utc_now_iso

            now = utc_now_iso()
            res = ToolResult(
                ok=False,
                tool=tool_name,
                data={},
                provenance=Provenance(
                    source_name="ToolRegistry",
                    source_url="",
                    as_of_utc=now,
                    retrieved_at_utc=now,
                    data_mode="error",
                ),
                error=f"Unknown tool: {tool_name}",
            )
            return ToolCallRecord(tool=tool_name, arguments=arguments, result=res)
        return ToolCallRecord(tool=tool_name, arguments=arguments, result=handler(**arguments))

    def execute_batch(
        self,
        calls: List[Tuple[str, Dict[str, Any]]],
        *,
        parallel: bool = True,
    ) -> List[ToolCallRecord]:
        if not calls:
            return []
        network_calls = sum(
            1 for name, _ in calls if name in ("get_market_quote", "get_macro_rates", "search_market_news")
        )
        use_pool = parallel and self.allow_network and network_calls >= 2
        if not use_pool or len(calls) == 1:
            return [self.execute_one(name, args) for name, args in calls]
        with ThreadPoolExecutor(max_workers=min(4, len(calls))) as pool:
            futures = [pool.submit(self.execute_one, name, args) for name, args in calls]
            return [f.result() for f in futures]
