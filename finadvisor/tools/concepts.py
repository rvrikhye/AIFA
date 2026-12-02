"""Authoritative financial concept lookup tool with curated references and optional Wikipedia API."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from finadvisor.models import Provenance, ToolResult, compute_age_hours, utc_now_iso
from finadvisor.tools.http_client import TTLCache, fetch_json_with_cache


CONCEPT_KB: Dict[str, Dict[str, Any]] = {
    "expense_ratio": {
        "title": "Expense Ratio",
        "aliases": ["expense ratio", "etf fee", "fund fee", "management fee", "mer"],
        "beginner_explanation": (
            "Think of an expense ratio like a tiny annual membership fee a fund quietly subtracts from your balance. "
            "You never get a bill in the mail—it's skimmed automatically—so picking a 0.03% index fund instead of a 1.00% fund "
            "can save you tens of thousands of dollars over a lifetime."
        ),
        "definition": (
            "An annual percentage fee charged by a mutual fund or ETF to cover operating, "
            "administrative, and management costs, automatically deducted from the fund's net asset value."
        ),
        "formula": "Annual Fee ($) = Average Invested Balance × Expense Ratio",
        "example": (
            "On a $100,000 portfolio, a 0.03% index ETF costs $30/year, whereas a 1.00% active fund "
            "costs $1,000/year — and that fee gap compounds over decades."
        ),
        "key_takeaway": "Lower expense ratios let investors keep more of their gross market return.",
        "source_name": "SEC Investor.gov — Mutual Fund and ETF Fees and Expenses",
        "source_url": "https://www.investor.gov/introduction-investing/investing-basics/glossary/expense-ratio",
        "as_of_utc": "2026-01-15T00:00:00Z",
    },
    "compound_interest": {
        "title": "Compound Interest / Compounding",
        "aliases": ["compound interest", "compounding", "compound growth", "rule of 72"],
        "beginner_explanation": (
            "Compounding is the snowball effect for your money: your savings earn returns, and then those returns start earning "
            "their own returns. Starting young is a superpower because the snowball has 30–40 years to roll downhill—most of your "
            "ending wealth comes from growth on top of growth, not just what you put in."
        ),
        "definition": (
            "Earning returns not only on your original principal, but also on previously accumulated "
            "interest or investment gains over time."
        ),
        "formula": "FV = P(1 + r)^t + PMT × [((1 + r)^t - 1) / r]",
        "example": (
            "$1,500 invested once plus $200/month for 40 years at a hypothetical 7% annual return grows "
            "to roughly $502,000 on $97,500 total contributions (hypothetical, not guaranteed)."
        ),
        "key_takeaway": "Time in the market dominates small timing advantages for young investors.",
        "source_name": "SEC Investor.gov — Compound Interest Calculator & Basics",
        "source_url": "https://www.investor.gov/additional-resources/information/youth/teachers-classroom-resources/compound-interest",
        "as_of_utc": "2026-01-15T00:00:00Z",
    },
    "sequence_of_returns_risk": {
        "title": "Sequence-of-Returns Risk",
        "aliases": [
            "sequence of returns",
            "sequence risk",
            "retirement drawdown risk",
            "retiring into a bear market",
        ],
        "beginner_explanation": (
            "When you're retired and taking money out every year, the *order* of good and bad market years suddenly matters a lot. "
            "A big market drop right as you retire forces you to sell investments at low prices to pay bills, leaving far less money "
            "behind to bounce back when markets recover."
        ),
        "definition": (
            "The risk that poor market returns occur right before or during the early years of retirement "
            "withdrawals, permanently shrinking the portfolio's ability to recover."
        ),
        "formula": "Portfolio_t = (Portfolio_{t-1} - Withdrawal_t) × (1 + Return_t)",
        "example": (
            "Two retirees earning the same 6% average return over 20 years end up with sharply different "
            "balances if one experiences a -25% market drop in Year 1 while withdrawing 4%–5% annually."
        ),
        "key_takeaway": (
            "Holding 1–3 years of spending in cash/short-term Treasuries and an appropriate bond buffer "
            "reduces forced selling of equities during downturns."
        ),
        "source_name": "FINRA — Managing Sequence-of-Returns Risk in Retirement",
        "source_url": "https://www.finra.org/investors/insights/sequence-returns-risk",
        "as_of_utc": "2026-02-01T00:00:00Z",
    },
    "diversification": {
        "title": "Diversification & Concentration Risk",
        "aliases": [
            "diversification",
            "single stock risk",
            "concentration risk",
            "index fund vs single stock",
        ],
        "beginner_explanation": (
            "Putting all your money into one stock is like putting all your eggs in a single basket—even a great company can drop "
            "40%–50% after one bad quarter. A broad index fund spreads your money across hundreds or thousands of companies at once, "
            "so one company's bad news won't wipe out your savings."
        ),
        "definition": (
            "Spreading investments across many companies, sectors, and asset classes so that a sharp decline "
            "in any single security does not derail the entire portfolio."
        ),
        "formula": "Total Risk² = Systematic (Market) Risk² + Idiosyncratic (Company-Specific) Risk²",
        "example": (
            "Broad ETFs such as VTI or SPY hold hundreds to thousands of stocks, diversifying away "
            "single-company earnings or disruption shocks, whereas a single stock can drop 40%+ abruptly."
        ),
        "key_takeaway": "Broad index funds capture market growth without single-company blowup risk.",
        "source_name": "SEC Investor.gov — Asset Allocation & Diversification",
        "source_url": "https://www.investor.gov/introduction-investing/getting-started/asset-allocation",
        "as_of_utc": "2026-01-15T00:00:00Z",
    },
    "roth_ira": {
        "title": "Roth IRA",
        "aliases": ["roth ira", "roth", "tax free retirement", "ira"],
        "beginner_explanation": (
            "A Roth IRA is a special retirement account with a huge perk for young earners: you pay taxes on your paycheck *today* "
            "(when your tax rate is usually very low), and then every dollar your investments grow over the next 40 years can be "
            "withdrawn **100% tax-free** in retirement."
        ),
        "definition": (
            "An individual retirement account funded with after-tax dollars where qualified investment "
            "growth and retirement withdrawals are tax-free, subject to IRS income and contribution rules."
        ),
        "formula": "After-Tax Contribution → Tax-Free Compounding → Tax-Free Qualified Withdrawal",
        "example": (
            "For a young worker or student in a low current tax bracket, paying low taxes today inside a "
            "Roth IRA can shelter decades of compounding from future capital-gains and income taxes."
        ),
        "key_takeaway": "Verify current annual IRS contribution limits and earned-income requirements.",
        "source_name": "IRS — Roth IRAs Topic & Contribution Rules",
        "source_url": "https://www.irs.gov/retirement-plans/roth-iras",
        "as_of_utc": "2026-01-20T00:00:00Z",
    },
    "emergency_fund": {
        "title": "Emergency Fund",
        "aliases": ["emergency fund", "cash reserve", "rainy day fund", "liquidity buffer"],
        "beginner_explanation": (
            "An emergency fund is your financial shock absorber—3 to 6 months of essential bills parked in safe, easy-to-reach cash. "
            "It keeps a surprise car repair or layoff from forcing you to sell stocks at a loss or swipe a 22% APR credit card."
        ),
        "definition": (
            "Liquid, low-volatility cash savings (typically 3–6 months of essential living expenses) kept "
            "in an FDIC-insured high-yield savings account or short-term Treasury money market/ETF."
        ),
        "formula": "Target Reserve = Essential Monthly Expenses × (3 to 6 months)",
        "example": (
            "If monthly essentials are $3,000, a $9,000–$18,000 buffer prevents having to sell stocks "
            "at a loss or take on 20%+ credit card debt during a layoff or medical bill."
        ),
        "key_takeaway": "Establish a baseline emergency reserve before taking substantial equity risk.",
        "source_name": "Consumer Financial Protection Bureau (CFPB) — An Essential Guide to Building an Emergency Fund",
        "source_url": "https://www.consumerfinance.gov/an-essential-guide-to-building-an-emergency-fund/",
        "as_of_utc": "2026-01-10T00:00:00Z",
    },
    "bond_duration": {
        "title": "Bond Duration & Interest-Rate Risk",
        "aliases": ["bond duration", "duration", "interest rate risk", "bond price vs yield"],
        "beginner_explanation": (
            "Bond prices and interest rates sit on opposite ends of a seesaw: when rates go up, existing bond prices go down. "
            "'Duration' tells you how big that seesaw swing is—a 6-year duration bond drops roughly 6% if rates rise 1%, while "
            "short-term Treasury bills barely budge."
        ),
        "definition": (
            "A measure (in years) of how sensitive a bond or bond fund's price is to changes in prevailing "
            "interest rates. Bond prices move inversely to interest rate changes."
        ),
        "formula": "Approx. Price Change (%) ≈ -Duration × Change in Yield (%)",
        "example": (
            "If interest rates rise by 1.0%, a bond fund with a 6-year duration roughly declines ~6% in price, "
            "whereas an ultra-short Treasury ETF (duration ~0.1–0.2 years) moves ~0.1%–0.2%."
        ),
        "key_takeaway": "Match bond duration to your spending horizon to control rate sensitivity.",
        "source_name": "FINRA — Bonds and Interest Rate Risk",
        "source_url": "https://www.finra.org/investors/investing/investment-products/bonds",
        "as_of_utc": "2026-01-15T00:00:00Z",
    },
    "dollar_cost_averaging": {
        "title": "Dollar-Cost Averaging (DCA)",
        "aliases": ["dollar cost averaging", "dca", "periodic investing", "lump sum vs dca"],
        "beginner_explanation": (
            "Instead of stressing about picking the 'perfect day' to buy, you invest the same dollar amount on a regular schedule "
            "(like every paycheck). You automatically buy more shares when prices dip and fewer when prices are high."
        ),
        "definition": (
            "Investing a fixed dollar amount at regular intervals (e.g., every paycheck), which buys more "
            "shares when prices are low and fewer when prices are high."
        ),
        "formula": "Average Cost per Share = Total Dollars Invested / Total Shares Purchased",
        "example": (
            "For ongoing paycheck investing, DCA happens naturally; for a lump sum, historical studies show "
            "immediate investing beats DCA ~68% of the time, though phased DCA reduces regret risk."
        ),
        "key_takeaway": "Automating regular contributions helps stay disciplined through volatility.",
        "source_name": "FINRA — Dollar-Cost Averaging",
        "source_url": "https://www.finra.org/investors/insights/dollar-cost-averaging",
        "as_of_utc": "2026-01-15T00:00:00Z",
    },
}


def _match_curated_concept(topic: str) -> Optional[str]:
    q = topic.strip().lower()
    if q in CONCEPT_KB:
        return q
    best_key = None
    best_score = 0
    q_tokens = set(q.replace("-", " ").replace("_", " ").split())
    for key, card in CONCEPT_KB.items():
        for alias in card["aliases"]:
            if alias in q or q in alias:
                return key
            alias_tokens = set(alias.split())
            overlap = len(q_tokens & alias_tokens)
            if overlap > best_score:
                best_score = overlap
                best_key = key
    return best_key if best_score > 0 else None


def lookup_financial_concept(
    topic: str,
    *,
    allow_network: bool = False,
    cache: Optional[TTLCache] = None,
    timeout_s: float = 4.0,
) -> ToolResult:
    """Look up a financial concept's definition, formula, example, and authoritative citation."""
    t0 = time.perf_counter()
    retrieved_at = utc_now_iso()
    matched_key = _match_curated_concept(topic)

    if matched_key is not None:
        card = CONCEPT_KB[matched_key]
        as_of = card["as_of_utc"]
        return ToolResult(
            ok=True,
            tool="lookup_financial_concept",
            data={
                "concept_key": matched_key,
                "title": card["title"],
                "beginner_explanation": card.get("beginner_explanation", card["definition"]),
                "definition": card["definition"],
                "formula": card["formula"],
                "example": card["example"],
                "key_takeaway": card["key_takeaway"],
            },
            provenance=Provenance(
                source_name=card["source_name"],
                source_url=card["source_url"],
                as_of_utc=as_of,
                retrieved_at_utc=retrieved_at,
                data_mode="curated_kb",
                age_hours=compute_age_hours(as_of),
                freshness_note="Curated educational concept card with authoritative citation.",
            ),
            exec_ms=(time.perf_counter() - t0) * 1000.0,
        )

    # Optional external fallback via Wikipedia REST summary API
    slug = quote(topic.strip().replace(" ", "_"))
    wiki_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}"
    kwargs: Dict[str, Any] = {"ttl_s": 86400, "timeout_s": timeout_s, "allow_network": allow_network}
    if cache is not None:
        kwargs["cache"] = cache
    outcome = fetch_json_with_cache(wiki_url, **kwargs)
    if outcome.ok and outcome.payload and outcome.payload.get("extract"):
        p = outcome.payload
        ts = p.get("timestamp") or retrieved_at
        return ToolResult(
            ok=True,
            tool="lookup_financial_concept",
            data={
                "concept_key": slug.lower(),
                "title": p.get("title", topic),
                "definition": p["extract"],
                "formula": None,
                "example": None,
                "key_takeaway": "Cross-check specific tax or regulatory rules with IRS/SEC primary sources.",
            },
            provenance=Provenance(
                source_name="Wikipedia REST Summary API",
                source_url=p.get("content_urls", {}).get("desktop", {}).get("page", wiki_url),
                as_of_utc=ts,
                retrieved_at_utc=retrieved_at,
                data_mode=outcome.source_mode,
                age_hours=compute_age_hours(ts),
                freshness_note="Fetched external encyclopedia summary.",
            ),
            exec_ms=(time.perf_counter() - t0) * 1000.0,
            cache_hit=outcome.cache_hit,
        )

    available: List[str] = sorted(CONCEPT_KB.keys())
    return ToolResult(
        ok=False,
        tool="lookup_financial_concept",
        data={"query": topic, "available_concepts": available},
        provenance=Provenance(
            source_name="FinAdvisor Curated Concept KB",
            source_url="",
            as_of_utc=retrieved_at,
            retrieved_at_utc=retrieved_at,
            data_mode="error",
            age_hours=0.0,
            freshness_note="Concept not in curated KB and external lookup unavailable.",
        ),
        error=f"No concept entry found for {topic!r}.",
        exec_ms=(time.perf_counter() - t0) * 1000.0,
    )


EXTRA_GLOSSARY_TERMS: List[Dict[str, Any]] = [
    {
        "key": "volatility",
        "title": "Volatility (Annualized)",
        "category": "Risk & Simulation",
        "plain": "Measures how bumpy an investment's price swings are over a year. Higher volatility means wider ups and downs (e.g., ~15% for a broad index ETF vs. ~45%+ for a single tech stock).",
        "source_name": "SEC Investor.gov — Volatility",
        "source_url": "https://www.investor.gov/introduction-investing/investing-basics/glossary/volatility",
    },
    {
        "key": "max_drawdown",
        "title": "Max Drawdown",
        "category": "Risk & Simulation",
        "plain": "The biggest peak-to-trough percentage drop an investment suffered during a period—useful for gauging how painful a downturn would feel in real life.",
        "source_name": "FINRA — Understanding Investment Risk",
        "source_url": "https://www.finra.org/investors/investing/investing-basics/risk",
    },
    {
        "key": "correlation",
        "title": "Correlation (ρ)",
        "category": "Risk & Simulation",
        "plain": "A number from -1 to +1 showing whether two assets move together. Negative correlation means bonds tend to rise when stocks drop (cushioning losses); positive correlation means both fall together.",
        "source_name": "SEC Investor.gov — Asset Allocation",
        "source_url": "https://www.investor.gov/introduction-investing/getting-started/asset-allocation",
    },
    {
        "key": "monte_carlo",
        "title": "Monte Carlo Simulation (P10 / P50 / P90)",
        "category": "Risk & Simulation",
        "plain": "Runs hundreds of randomized market timelines instead of one straight line. P50 is the middle (median) outcome, P10 shows a tough downside scenario, and P90 shows a strong upside scenario.",
        "source_name": "FINRA — Planning for Retirement Uncertainty",
        "source_url": "https://www.finra.org/investors/personal-finance/retirement",
    },
    {
        "key": "sma",
        "title": "Simple Moving Average (20-Day SMA)",
        "category": "Risk & Simulation",
        "plain": "The average closing price over the last 20 trading days. It smooths out daily noise to show recent price trend—descriptive only, not a buy or sell signal.",
        "source_name": "FINRA — Stock Market Basics",
        "source_url": "https://www.finra.org/investors/investing/investment-products/stocks",
    },
    {
        "key": "stagflation",
        "title": "Stagflation",
        "category": "Bonds & Macro",
        "plain": "An economic period combining slow growth with high inflation—historically challenging because rising rates can push both stock and bond prices down at the same time.",
        "source_name": "Federal Reserve — Inflation & Monetary Policy",
        "source_url": "https://www.federalreserve.gov/monetarypolicy.htm",
    },
    {
        "key": "treasuries",
        "title": "U.S. Treasury Bills, Notes & TIPS",
        "category": "Bonds & Macro",
        "plain": "Debt backed by the U.S. government. T-Bills mature in ≤1 year (cash-like), T-Notes in 2–10 years, and TIPS adjust principal for inflation.",
        "source_name": "TreasuryDirect — Marketable Securities",
        "source_url": "https://www.treasurydirect.gov/marketable-securities/",
    },
    {
        "key": "capital_gains_tax",
        "title": "Short-Term vs. Long-Term Capital Gains",
        "category": "Retirement & Tax",
        "plain": "Profits from selling an investment held 1 year or less are typically taxed at your ordinary income rate (short-term), while assets held over 1 year qualify for lower long-term capital-gains rates.",
        "source_name": "IRS — Topic No. 409 Capital Gains and Losses",
        "source_url": "https://www.irs.gov/taxtopics/tc409",
    },
]

CONCEPT_CATEGORIES: Dict[str, str] = {
    "expense_ratio": "Core Investing",
    "compound_interest": "Core Investing",
    "diversification": "Core Investing",
    "dollar_cost_averaging": "Core Investing",
    "roth_ira": "Retirement & Tax",
    "sequence_of_returns_risk": "Retirement & Tax",
    "emergency_fund": "Core Investing",
    "bond_duration": "Bonds & Macro",
}


def get_glossary_entries() -> List[Dict[str, Any]]:
    """Return all curated concept cards plus chart/simulator jargon with authoritative hyperlinks."""
    entries: List[Dict[str, Any]] = []
    for key, card in CONCEPT_KB.items():
        entries.append(
            {
                "key": key,
                "title": card["title"],
                "category": CONCEPT_CATEGORIES.get(key, "Core Investing"),
                "plain": card.get("beginner_explanation", card["definition"]),
                "formula": card.get("formula"),
                "source_name": card["source_name"],
                "source_url": card["source_url"],
                "has_graphic": True,
            }
        )
    for item in EXTRA_GLOSSARY_TERMS:
        entries.append({**item, "formula": None, "has_graphic": False})
    return entries
