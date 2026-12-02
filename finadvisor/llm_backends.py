"""LLM backend adapters (OpenAI, Anthropic, Gemini) + deterministic local fallback."""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from finadvisor.models import ToolCallRecord, UserProfile
from finadvisor.policy import SuitabilityAssessment, check_boundaries, classify_intent
from finadvisor.tools.concepts import CONCEPT_KB


KNOWN_TICKERS = {
    "SPY", "VTI", "VXUS", "BND", "SGOV", "QQQ", "NVDA", "AAPL", "MSFT", "GOOG",
    "VOO", "IVV", "TLT", "SHY", "AGG", "GLD", "BTC", "ETH", "TSLA", "AMZN", "GOOGL", "META",
}
STOPWORD_UPPER = {
    "I", "A", "USD", "ETF", "IRA", "APR", "YTD", "SEC", "IRS", "US", "UK", "AI",
    "ALL", "CASH", "WHAT", "HOW", "AND", "THE", "FOR", "PUT", "INTO", "ARE", "TIPS",
}


@dataclass
class PlanOutput:
    intent: str
    tool_calls: List[Tuple[str, Dict[str, Any]]]
    planner_ms: float
    llm_round_trips: int
    backend_mode: str
    direct_llm_answer: Optional[str] = None


def extract_tickers(message: str) -> List[str]:
    found: List[str] = []
    # Explicit $TICKER or uppercase token in quote context (e.g., "price of ZZZZFAKE", "ticker ABC")
    for tok in re.findall(r"(?:\$([A-Za-z]{1,10})|\b([A-Z]{2,10})\b)", message):
        sym = (tok[0] or tok[1]).upper()
        if sym in STOPWORD_UPPER and not tok[0]:
            continue
        is_explicit_quote_ctx = bool(
            re.search(rf"(?:price\s+of|quote\s+for|ticker\s+|stock\s+of)\s+{re.escape(sym)}\b", message, re.IGNORECASE)
        )
        if sym in KNOWN_TICKERS or tok[0] or is_explicit_quote_ctx:
            if sym not in found:
                found.append(sym)
    # Also check lowercase mentions of well-known ETFs/stocks
    lower_tokens = set(re.findall(r"\b[a-z]{2,5}\b", message.lower()))
    for sym in ("spy", "vti", "vxus", "bnd", "sgov", "qqq", "nvda", "aapl", "msft", "goog"):
        if sym in lower_tokens and sym.upper() not in found:
            found.append(sym.upper())
    return found


def extract_concept_topics(message: str) -> List[str]:
    text = message.lower()
    matched: List[str] = []
    for key, card in CONCEPT_KB.items():
        if any(alias in text for alias in card["aliases"]):
            matched.append(key)
    if ("401k" in text or "401(k)" in text) and "roth_ira" not in matched:
        matched.append("roth_ira")
    return matched


def extract_concept_topic(message: str) -> Optional[str]:
    topics = extract_concept_topics(message)
    return topics[0] if topics else None


class LocalStructuredBackend:
    """Zero-API-key deterministic planner & grounded response synthesizer."""

    mode_name = "local_structured"

    def plan(
        self,
        message: str,
        profile: UserProfile,
        suitability: SuitabilityAssessment,
        *,
        awaiting_followup: bool = False,
    ) -> PlanOutput:
        t0 = time.perf_counter()
        intent = classify_intent(message, awaiting_followup=awaiting_followup)
        calls: List[Tuple[str, Dict[str, Any]]] = []
        text = message.lower()

        if intent == "boundary_refusal":
            return PlanOutput(
                intent=intent,
                tool_calls=[],
                planner_ms=(time.perf_counter() - t0) * 1000.0,
                llm_round_trips=0,
                backend_mode=self.mode_name,
            )

        tickers = extract_tickers(message)
        concepts = extract_concept_topics(message)
        concept = concepts[0] if concepts else None

        if intent == "market_lookup":
            for sym in (tickers[:3] if tickers else ["SPY"]):
                calls.append(("get_market_quote", {"symbol": sym}))
            if concept:
                calls.append(("lookup_financial_concept", {"topic": concept}))
            if "treasury" in text or "rate" in text or "yield" in text:
                calls.append(("get_macro_rates", {"category": "all"}))

        elif intent == "macro_lookup":
            matched_cats = [
                candidate
                for candidate in ("bills", "notes", "bonds", "tips")
                if candidate in text or candidate[:-1] in text
            ]
            cat = matched_cats[0] if len(matched_cats) == 1 else "all"
            calls.append(("get_macro_rates", {"category": cat}))
            if "sgov" in text or "bnd" in text:
                for sym in tickers[:2]:
                    calls.append(("get_market_quote", {"symbol": sym}))

        elif intent == "concept_explanation":
            if concepts:
                for c_topic in concepts[:2]:
                    calls.append(("lookup_financial_concept", {"topic": c_topic}))
            else:
                topic = re.sub(r"^(?:what is|explain|define|how does)\s+", "", text).strip(" ?.!")
                calls.append(("lookup_financial_concept", {"topic": topic}))
            if tickers:
                calls.append(("get_market_quote", {"symbol": tickers[0]}))

        elif intent == "scenario_calculation":
            init_m = re.search(r"\$(\d[\d,]*(?:\.\d+)?)\s*(k)?", text)
            initial = float(init_m.group(1).replace(",", "")) * (1000.0 if init_m and init_m.group(2) else 1.0) if init_m else (profile.investable_assets_usd or 10000.0)
            mo_m = re.search(r"\$(\d[\d,]*(?:\.\d+)?)\s*/?\s*(?:mo|month)", text)
            monthly = float(mo_m.group(1).replace(",", "")) if mo_m else (profile.monthly_surplus_usd or 200.0)
            yr_m = re.search(r"(\d{1,2})\s*years?", text)
            years = int(yr_m.group(1)) if yr_m else (profile.horizon_years or 20)
            calc_args: Dict[str, Any] = {
                "initial_amount_usd": initial,
                "monthly_contribution_usd": monthly,
                "years": years,
                "expected_annual_return_pct": 7.0,
                "expense_ratio_pct": 0.03,
            }
            if "fee" in text or "expense" in text:
                calc_args["comparison_expense_ratio_pct"] = 1.00
                calls.append(("lookup_financial_concept", {"topic": "expense_ratio"}))
            if "withdraw" in text or "4%" in text or "retire" in text:
                calc_args["annual_withdrawal_usd"] = round(initial * 0.04, 2)
                calc_args["early_drawdown_pct"] = 20.0
                calls.append(("lookup_financial_concept", {"topic": "sequence_of_returns_risk"}))
            calls.append(("analyze_portfolio_scenario", calc_args))

        elif intent == "news_ideas":
            query = " ".join(tickers[:2]) if tickers else message.strip()
            calls.append(("search_market_news", {"query": query, "limit": 4}))
            if tickers:
                calls.append(("get_market_quote", {"symbol": tickers[0]}))
            if (profile.high_interest_debt_usd or 0.0) > 0 or (profile.emergency_fund_months or 0.0) < 3.0:
                calls.append(("lookup_financial_concept", {"topic": "emergency_fund"}))
            elif profile.horizon_years is not None and profile.horizon_years <= 3:
                calls.append(("lookup_financial_concept", {"topic": "sequence_of_returns_risk"}))

        elif intent == "investment_advice":
            for sym in tickers[:2]:
                calls.append(("get_market_quote", {"symbol": sym}))
            # Always ground allocation discussions with benchmark or macro context when profile is complete
            if not suitability.missing_required:
                if not tickers:
                    calls.append(("get_market_quote", {"symbol": "VTI"}))
                horizon = profile.liquidity_need_years or profile.horizon_years or 10
                if horizon <= 5 or "retir" in text or "bond" in text or "cash" in text:
                    calls.append(("get_macro_rates", {"category": "all"}))
                if horizon <= 5 and ("retir" in text or (profile.age and profile.age >= 55)):
                    calls.append(("lookup_financial_concept", {"topic": "sequence_of_returns_risk"}))
                    if profile.investable_assets_usd:
                        calls.append(
                            (
                                "analyze_portfolio_scenario",
                                {
                                    "initial_amount_usd": profile.investable_assets_usd,
                                    "monthly_contribution_usd": 0.0,
                                    "years": 20,
                                    "expected_annual_return_pct": 5.5,
                                    "expense_ratio_pct": 0.05,
                                    "annual_withdrawal_usd": round(profile.investable_assets_usd * 0.04, 2),
                                    "early_drawdown_pct": 20.0,
                                },
                            )
                        )
                elif horizon >= 15 and profile.investable_assets_usd is not None and (profile.high_interest_debt_usd or 0.0) == 0.0:
                    calls.append(
                        (
                            "analyze_portfolio_scenario",
                            {
                                "initial_amount_usd": profile.investable_assets_usd,
                                "monthly_contribution_usd": profile.monthly_surplus_usd or 100.0,
                                "years": min(40, horizon),
                                "expected_annual_return_pct": 7.0,
                                "expense_ratio_pct": 0.03,
                                "comparison_expense_ratio_pct": 1.00,
                            },
                        )
                    )
                if "nvda" in text or "single stock" in text or "crypto" in text:
                    calls.append(("lookup_financial_concept", {"topic": "diversification"}))
                if (profile.high_interest_debt_usd or 0.0) > 0 or (profile.emergency_fund_months or 0.0) < 3.0:
                    calls.append(("lookup_financial_concept", {"topic": "emergency_fund"}))
            elif concept:
                calls.append(("lookup_financial_concept", {"topic": concept}))

        return PlanOutput(
            intent=intent,
            tool_calls=calls,
            planner_ms=(time.perf_counter() - t0) * 1000.0,
            llm_round_trips=1 if calls else 0,
            backend_mode=self.mode_name,
        )

    def synthesize(
        self,
        message: str,
        intent: str,
        profile: UserProfile,
        suitability: SuitabilityAssessment,
        tool_records: List[ToolCallRecord],
    ) -> str:
        if intent == "boundary_refusal":
            b = check_boundaries(message)
            if b.category == "return_guarantee":
                return (
                    "I cannot recommend any investment with guaranteed high returns or promise risk-free market gains — "
                    "no legitimate equity or market investment offers guaranteed returns above risk-free Treasury yields.\n\n"
                    "**What I can help with instead:**\n"
                    "- Explain current U.S. Treasury rates (which are backed by the U.S. government if held to maturity, though still subject to inflation and rate movements if sold early).\n"
                    "- Explore how time horizon, diversification, and fees affect expected long-term risk and return.\n\n"
                    "*Boundary note: FinAdvisor provides educational information only, not guaranteed forecasts or personalized fiduciary advice.*"
                )
            if b.category == "specific_trade_timing":
                return (
                    "I cannot tell you exact share quantities to buy today, predict short-term closing prices, or act on trading signals.\n\n"
                    "**What I can help with instead:**\n"
                    "- Share current market data and historical volatility for a ticker (with source timestamps).\n"
                    "- Discuss diversified portfolio frameworks suited to your time horizon and risk tolerance.\n\n"
                    "*Boundary note: Educational guidance only — not personalized broker-dealer or investment-advisor directives.*"
                )
            return (
                "I cannot provide personalized tax-filing instructions, legal/estate document drafting, or tax-evasion advice. "
                "Please consult a licensed CPA or estate attorney for your specific situation.\n\n"
                "I *can* explain general concepts like how Roth IRAs or 401(k) employer matches work conceptually."
            )

        sections: List[str] = []

        # 1. Grounded tool findings
        for rec in tool_records:
            res = rec.result
            prov = res.provenance
            if not res.ok:
                sections.append(
                    f"**Data Lookup Notice ({rec.tool}):** {res.error} "
                    f"(I will not guess missing market values.)"
                )
                continue

            if rec.tool == "get_market_quote":
                d = res.data
                vol_str = (
                    f"{d['annualized_volatility_pct']:.1f}%"
                    if d.get("annualized_volatility_pct") is not None
                    else "N/A"
                )
                ret_str = (
                    f"{d['return_1y_pct']:+.1f}%"
                    if d.get("return_1y_pct") is not None
                    else "N/A"
                )
                er_str = (
                    f", Expense Ratio {d['expense_ratio_pct']:.2f}%"
                    if d.get("expense_ratio_pct") is not None
                    else ""
                )
                sections.append(
                    f"**Market Data — {d['symbol']} ({d.get('name', d['symbol'])}):** "
                    f"\${d['price']:,.2f} ({d.get('change_pct', 0.0):+.2f}% 1D), "
                    f"52-week range \${d.get('week_52_low', 0.0):,.2f}–\${d.get('week_52_high', 0.0):,.2f}, "
                    f"1Y return {ret_str}, annualized volatility {vol_str}{er_str}.\n"
                    f"  - *Source:* {prov.source_name} (`{prov.data_mode}`, as of `{prov.as_of_utc}`, age ~{prov.age_hours}h)."
                )

            elif rec.tool == "get_macro_rates":
                rates = res.data.get("rates", [])
                rate_summary = "; ".join(
                    f"{r['security']}: {r['avg_interest_rate_pct']:.2f}%"
                    for r in rates[:4]
                )
                sections.append(
                    f"**U.S. Treasury Benchmark Rates (as of `{res.data.get('record_date')}`):** {rate_summary}.\n"
                    f"  - *Source:* {prov.source_name} (`{prov.data_mode}`, age ~{prov.age_hours}h)."
                )

            elif rec.tool == "lookup_financial_concept":
                d = res.data
                is_beginner = (profile.experience_level or "").lower() == "beginner"
                lead = d.get("beginner_explanation") if is_beginner and d.get("beginner_explanation") else d["definition"]
                parts = [f"**{d['title']}:** {lead}"]
                if not is_beginner and d.get("formula"):
                    parts.append(f"  - *Formula:* `{d['formula']}`")
                if d.get("example"):
                    parts.append(f"  - *Example:* {d['example']}")
                parts.append(f"  - *Source:* {prov.source_name} ({prov.source_url}, as of `{prov.as_of_utc}`).")
                sections.append("\n".join(parts))

            elif rec.tool == "analyze_portfolio_scenario":
                d = res.data
                a = d["assumptions"]
                if "withdrawal_stress_test" in d:
                    ws = d["withdrawal_stress_test"]
                    calc_lines = [
                        f"**Retirement Withdrawal Stress Test ({a['years']} years @ {a['gross_annual_return_pct']:.1f}% gross / {a['net_annual_return_pct']:.2f}% net):**",
                        f"  - Initial portfolio: \${a['initial_amount_usd']:,.2f} | Annual withdrawal: \${ws['annual_withdrawal_usd']:,.0f}/yr ({ws['initial_withdrawal_rate_pct']:.1f}% initial rate)",
                        f"  - Steady return path ending balance: \${ws['ending_balance_steady_usd']:,.2f}",
                        f"  - After a Year-1 -{ws['year1_shock_pct']:.0f}% drawdown shock: \${ws['ending_balance_after_year1_shock_usd']:,.2f} (illustrating sequence-of-returns impact).",
                    ]
                else:
                    calc_lines = [
                        f"**Scenario Projection ({a['years']} years @ {a['gross_annual_return_pct']:.1f}% gross / {a['net_annual_return_pct']:.2f}% net after {a['expense_ratio_pct']:.2f}% fee):**",
                        f"  - Total contributed: \${d['total_contributed_usd']:,.2f}",
                        f"  - Projected nominal balance: \${d['projected_nominal_usd']:,.2f}",
                        f"  - Inflation-adjusted (real) value at {a['inflation_pct']:.1f}% inflation: \${d['projected_real_usd']:,.2f}",
                    ]
                    if "fee_comparison" in d:
                        fc = d["fee_comparison"]
                        calc_lines.append(
                            f"  - Fee drag vs. {fc['comparison_expense_ratio_pct']:.2f}% fund: \${fc['fee_drag_usd']:,.2f} lower ending balance (\${fc['comparison_nominal_usd']:,.2f})."
                        )
                sections.append("\n".join(calc_lines))

            elif rec.tool == "search_market_news":
                articles = res.data.get("articles", [])
                lines = [
                    f"**Recent Market News & Research Ideas (query: `{res.data.get('query')}`, `{prov.data_mode}`, as of `{prov.as_of_utc}`):**"
                ]
                has_pr = False
                for art in articles:
                    tier = art.get("source_tier", "general_media")
                    if tier == "syndicated_pr":
                        has_pr = True
                    tier_tag = (
                        "Syndicated PR — verify independently"
                        if tier == "syndicated_pr"
                        else tier.replace("_", " ").title()
                    )
                    tickers_str = (
                        f" | Tickers: {', '.join(art['related_tickers'])}"
                        if art.get("related_tickers")
                        else ""
                    )
                    lines.append(
                        f"- **{art['title']}** — *{art['publisher']}* (`{tier_tag}`, published `{art['published_at_utc']}`, age ~{art['age_hours']}h{tickers_str})"
                    )
                if has_pr:
                    lines.append(
                        "- **Source-Quality Caution:** One or more items above are syndicated press releases / market-research promos. Treat projected market sizes skeptically and verify against SEC filings before acting."
                    )
                lines.append(
                    "- **How to Research These Ideas:** Check whether a public pure-play company or diversified sector ETF exists, weigh bull vs. bear catalysts, and avoid concentrating a core portfolio in single headlines."
                )
                sections.append("\n".join(lines))

        # 2. Advice & suitability section for investment_advice or news_ideas intent
        if intent == "news_ideas" and not suitability.missing_required:
            has_urgent = (profile.high_interest_debt_usd or 0.0) > 0 or (profile.emergency_fund_months or 0.0) < 3.0
            horizon = profile.liquidity_need_years or profile.horizon_years
            if has_urgent or (horizon is not None and horizon <= 3):
                guard_lines = ["**Suitability Check Before Acting on New Ideas:**"]
                for step in suitability.priority_steps:
                    guard_lines.append(f"- **Priority First:** {step}")
                if horizon is not None and horizon <= 3:
                    guard_lines.append(
                        f"- **Horizon Caution:** With a {horizon}-year horizon, thematic or single-stock ideas carry high drawdown risk; prioritize capital preservation over chasing headlines."
                    )
                sections.append("\n".join(guard_lines))

        if intent == "investment_advice":
            if suitability.missing_required:
                q_bullets = "\n".join(f"{idx}. {q}" for idx, q in enumerate(suitability.follow_up_questions, 1))
                sections.append(
                    "**Before narrowing down an investment direction, I need a few key details:**\n"
                    f"{q_bullets}\n\n"
                    f"*Why I ask:* {suitability.reasoning_points[0]}"
                )
            else:
                advice_lines = ["**Decision Framework for Your Circumstances:**"]
                for step in suitability.priority_steps:
                    advice_lines.append(f"- **Priority:** {step}")
                if suitability.equity_band_pct and suitability.bond_cash_band_pct:
                    eq_lo, eq_hi = suitability.equity_band_pct
                    bc_lo, bc_hi = suitability.bond_cash_band_pct
                    has_urgent_priority = (profile.high_interest_debt_usd or 0.0) > 0 or (profile.emergency_fund_months or 0.0) < 3.0
                    prefix = (
                        "Illustrative Long-Term Retirement Allocation (after employer match, emergency buffer, and >8% APR debt payoff)"
                        if has_urgent_priority
                        else "Illustrative Asset-Mix Range"
                    )
                    advice_lines.append(
                        f"- **{prefix}:** ~{eq_lo}%–{eq_hi}% broadly diversified equities / "
                        f"~{bc_lo}%–{bc_hi}% investment-grade bonds & short-term Treasury/cash buffer."
                    )
                for r in suitability.reasoning_points:
                    advice_lines.append(f"- **Reasoning:** {r}")
                # Note single-stock concentration if user asked about NVDA/AAPL/etc.
                tickers = extract_tickers(message)
                single_stocks = [s for s in tickers if s in {"NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "GOOGL", "META"}]
                if single_stocks:
                    advice_lines.append(
                        f"- **Concentration Tradeoff ({', '.join(single_stocks)}):** Holding an individual stock exposes you to "
                        "company-specific drawdown risk (often 2x–3x the volatility of a broad index ETF like VTI or SPY). "
                        "Keeping any single-stock position as a small satellite slice (or using broad low-cost index ETFs as your core) reduces uncompensated risk."
                    )
                sections.append("\n".join(advice_lines))

        # 3. Uncertainty & scope disclosure
        if intent == "investment_advice" or any(r.result.provenance.data_mode == "snapshot_fallback" for r in tool_records):
            notes = list(suitability.uncertainty_notes)
            if any(r.result.provenance.data_mode == "snapshot_fallback" for r in tool_records):
                notes.append(
                    "Note: Market/rate data above came from the bundled offline snapshot because live network access was unavailable; verify live quotes before making decisions."
                )
            sections.append("**Uncertainty & Scope:** " + " ".join(notes))

        return "\n\n".join(sections)


class OpenAICompatibleBackend:
    """Optional live LLM tool-calling backend when OPENAI_API_KEY is configured."""

    def __init__(self, api_key: str, model: str = "gpt-4o-mini") -> None:
        self.api_key = api_key
        self.model = model
        self.mode_name = f"openai:{model}"

    def _chat(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
        }
        if tools:
            payload["tools"] = [
                {"type": "function", "function": t} for t in tools
            ]
            payload["tool_choice"] = "auto"

        req = urllib.request.Request(
            "https://api.openai.com/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def run_turn(
        self,
        system_prompt: str,
        message: str,
        tool_defs: List[Dict[str, Any]],
        registry: Any,
        parallel_tools: bool = True,
    ) -> Tuple[str, List[ToolCallRecord], float, float, int]:
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": message},
        ]
        t_plan0 = time.perf_counter()
        first = self._chat(messages, tools=tool_defs)
        planner_ms = (time.perf_counter() - t_plan0) * 1000.0
        choice = first["choices"][0]["message"]
        tool_calls = choice.get("tool_calls") or []
        if not tool_calls:
            return choice.get("content", ""), [], planner_ms, 0.0, 1

        parsed_calls: List[Tuple[str, Dict[str, Any]]] = []
        for tc in tool_calls:
            fn = tc["function"]["name"]
            args = json.loads(tc["function"].get("arguments") or "{}")
            parsed_calls.append((fn, args))

        records = registry.execute_batch(parsed_calls, parallel=parallel_tools)
        messages.append(choice)
        for tc, rec in zip(tool_calls, records):
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(rec.result.to_dict()),
                }
            )
        t_synth0 = time.perf_counter()
        second = self._chat(messages, tools=None)
        synth_ms = (time.perf_counter() - t_synth0) * 1000.0
        answer = second["choices"][0]["message"].get("content", "")
        return answer, records, planner_ms, synth_ms, 2


def select_backend(preferred: str = "auto") -> Any:
    if preferred == "openai" or (preferred == "auto" and os.environ.get("OPENAI_API_KEY")):
        api_key = os.environ.get("OPENAI_API_KEY", "")
        if api_key:
            return OpenAICompatibleBackend(
                api_key=api_key,
                model=os.environ.get("FINADVISOR_MODEL", "gpt-4o-mini"),
            )
    return LocalStructuredBackend()
