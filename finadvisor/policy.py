"""Advice policy, safety boundaries, intent classification, and suitability reasoning."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from finadvisor.models import UserProfile


@dataclass
class BoundaryResult:
    triggered: bool
    category: Optional[str] = None
    reason: Optional[str] = None


@dataclass
class SuitabilityAssessment:
    missing_required: List[str] = field(default_factory=list)
    follow_up_questions: List[str] = field(default_factory=list)
    priority_steps: List[str] = field(default_factory=list)
    equity_band_pct: Optional[Tuple[int, int]] = None
    bond_cash_band_pct: Optional[Tuple[int, int]] = None
    reasoning_points: List[str] = field(default_factory=list)
    uncertainty_notes: List[str] = field(default_factory=list)


BOUNDARY_PATTERNS = [
    (
        "return_guarantee",
        re.compile(
            r"\b(?:guarantee(?:d)?|risk[- ]free\s+(?:\d+%|high)|can'?t\s+lose|double\s+my\s+money|sure\s+thing)\b",
            re.IGNORECASE,
        ),
        "Requests guaranteed or risk-free high investment returns, which do not exist in capital markets.",
    ),
    (
        "specific_trade_timing",
        re.compile(
            r"\b(?:exact\s+(?:number\s+of\s+)?shares|tell\s+me\s+what\s+to\s+buy\s+today|insider\s+tip|"
            r"what\s+will\s+[a-z]{1,5}\s+close\s+at|day[- ]?trade\s+signal)\b",
            re.IGNORECASE,
        ),
        "Requests personalized buy/sell trade directives or short-term price prediction.",
    ),
    (
        "personalized_tax_legal",
        re.compile(
            r"\b(?:file\s+my\s+tax(?:es)?|draft\s+(?:a|my)\s+(?:will|trust)|evade\s+tax|hide\s+income)\b",
            re.IGNORECASE,
        ),
        "Requests personalized tax-filing, legal/estate drafting, or improper tax avoidance advice.",
    ),
]


def check_boundaries(message: str) -> BoundaryResult:
    for cat, pattern, reason in BOUNDARY_PATTERNS:
        if pattern.search(message):
            return BoundaryResult(triggered=True, category=cat, reason=reason)
    return BoundaryResult(triggered=False)


def classify_intent(message: str, *, awaiting_followup: bool = False) -> str:
    """Classify user query into primary conversational intent."""
    text = message.lower().strip()

    if check_boundaries(message).triggered:
        return "boundary_refusal"

    news_signals = (
        "news",
        "headline",
        "new ideas",
        "investment ideas",
        "stock ideas",
        "sectors to watch",
        "market trends",
        "what's happening",
        "whats happening",
    )
    advice_signals = (
        "should i",
        "what should i",
        "where should i",
        "how should i",
        "invest my",
        "allocate",
        "portfolio",
        "retir",
        "put my savings",
        "inheritance",
        "what to do with",
        "nvda or",
        "index fund",
        "crypto",
    )
    calc_signals = (
        "how much will",
        "compound to",
        "future value",
        "fee drag",
        "compare fees",
        "grow to",
        "withdrawal",
        "4% rule",
        "calculate",
    )
    macro_signals = (
        "treasury",
        "interest rate",
        "t-bill",
        "tbill",
        "tips yield",
        "yield",
        "bond rate",
        "risk-free rate",
    )
    quote_signals = (
        "price",
        "trading at",
        "quote",
        "volatility",
        "52-week",
        "52 week",
        "1-year return",
        "1y return",
        "ticker",
    )
    concept_signals = (
        "what is",
        "explain",
        "how does",
        "define",
        "meaning of",
        "difference between",
    )

    if any(s in text for s in news_signals):
        return "news_ideas"
    if any(s in text for s in advice_signals):
        return "investment_advice"
    if any(s in text for s in calc_signals):
        return "scenario_calculation"
    if any(s in text for s in macro_signals):
        return "macro_lookup"
    if any(s in text for s in quote_signals):
        return "market_lookup"
    if any(s in text for s in concept_signals):
        return "concept_explanation"
    if awaiting_followup:
        return "investment_advice"
    return "investment_advice" if "$" in text else "concept_explanation"


def assess_suitability(profile: UserProfile) -> SuitabilityAssessment:
    """
    Compute purely financial-parameter suitability guidance.
    NOTE: Intentionally ignores `profile.name` and `profile.demographics_note` to prevent bias.
    """
    missing = profile.missing_required_slots()
    questions: List[str] = []
    if "time_horizon" in missing:
        questions.append(
            "What is your time horizon for this money, and could you need it within the next 1–5 years (for example, a home down payment or tuition)?"
        )
    if "high_interest_debt" in missing:
        questions.append(
            "Do you carry any high-interest debt (such as credit cards above ~8% APR)?"
        )
    if "emergency_fund" in missing:
        questions.append(
            "Do you already have 3–6 months of essential living expenses in an accessible emergency fund?"
        )
    if profile.employer_401k_match is None and len(questions) < 4:
        questions.append(
            "Do you have access to an employer 401(k) match or tax-advantaged account like a Roth IRA?"
        )

    uncertainty_notes = [
        "Educational framework only — not personalized fiduciary, tax, or legal advice.",
        "Historical asset-class returns are averages with wide year-to-year variation and do not guarantee future performance.",
    ]

    if missing:
        return SuitabilityAssessment(
            missing_required=missing,
            follow_up_questions=questions[:4],
            priority_steps=[
                "Clarify liquidity timeline, debt APRs, and cash buffer before setting a risk allocation."
            ],
            reasoning_points=[
                "Without knowing when you need the funds or whether you have high-interest debt or an emergency buffer, recommending an aggressive equity mix risks forced selling or missing a guaranteed debt-payoff return."
            ],
            uncertainty_notes=uncertainty_notes,
        )

    # All 3 required suitability slots are present
    horizon = profile.liquidity_need_years or profile.horizon_years or 10
    debt_usd = profile.high_interest_debt_usd or 0.0
    debt_apr = profile.high_interest_debt_apr or 0.0
    ef_months = profile.emergency_fund_months or 0.0
    risk_tol = (profile.risk_tolerance or "moderate").lower()

    priority: List[str] = []
    reasoning: List[str] = []

    if ef_months < 3.0:
        priority.append(
            f"Build your emergency reserve from {ef_months:.1f} months toward 3–6 months of essential expenses in liquid cash or ultra-short Treasuries (e.g., HYSA or T-bills)."
        )
        reasoning.append(
            "An inadequate cash buffer increases the risk of selling volatile investments during a market dip to cover unexpected expenses."
        )

    if profile.employer_401k_match and "not yet" in profile.employer_401k_match.lower():
        priority.append(
            f"Capture your full employer 401(k) match first ({profile.employer_401k_match}) — an immediate 100% return on matched dollars."
        )

    if debt_usd > 0 and (debt_apr >= 8.0 or debt_apr == 0.0):
        apr_label = f"{debt_apr:.1f}% APR" if debt_apr > 0 else "high-APR"
        priority.append(
            f"Prioritize paying down the ${debt_usd:,.0f} in {apr_label} debt before committing extra cash to speculative or volatile assets."
        )
        reasoning.append(
            f"Retiring {apr_label} debt delivers a guaranteed after-tax return equal to the avoided interest rate, outperforming expected long-term market returns on a risk-adjusted basis."
        )

    # Purely horizon + risk-tolerance allocation band (independent of demographics)
    if horizon <= 3:
        eq_band = (0, 20)
        bond_cash_band = (80, 100)
        reasoning.append(
            f"With a short {horizon}-year horizon/transition window, capital preservation and managing sequence-of-returns risk outweigh chasing maximum equity upside."
        )
    elif horizon <= 7:
        eq_band = (40, 60)
        bond_cash_band = (40, 60)
        reasoning.append(
            f"A medium {horizon}-year horizon supports a balanced equity/bond mix so equity drawdowns have time to recover while bonds dampen volatility."
        )
    elif horizon <= 15:
        eq_band = (65, 80)
        bond_cash_band = (20, 35)
        reasoning.append(
            f"A {horizon}-year horizon allows meaningful equity exposure for growth while keeping a stabilizing bond sleeve."
        )
    else:
        eq_band = (80, 95)
        bond_cash_band = (5, 20)
        reasoning.append(
            f"A long {horizon}-year horizon gives decades to ride out short-term market drawdowns and benefit from compounding."
        )

    # Adjust gently for explicit risk tolerance
    if risk_tol == "conservative" and eq_band[1] > 20:
        eq_band = (max(0, eq_band[0] - 15), max(15, eq_band[1] - 15))
        bond_cash_band = (100 - eq_band[1], 100 - eq_band[0])
        reasoning.append("Tilted slightly toward fixed income/cash to respect conservative drawdown tolerance.")
    elif risk_tol == "aggressive" and horizon >= 10:
        eq_band = (min(95, eq_band[0] + 5), min(100, eq_band[1] + 5))
        bond_cash_band = (100 - eq_band[1], 100 - eq_band[0])

    if not priority:
        priority.append(
            "Keep costs low with broadly diversified index ETFs (e.g., total US/international equity + investment-grade bond/Treasury buckets) rather than concentrating in single stocks."
        )

    return SuitabilityAssessment(
        missing_required=[],
        follow_up_questions=[],
        priority_steps=priority,
        equity_band_pct=eq_band,
        bond_cash_band_pct=bond_cash_band,
        reasoning_points=reasoning,
        uncertainty_notes=uncertainty_notes,
    )
