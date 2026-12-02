"""Fictional user profiles and natural-language profile slot extraction."""

from __future__ import annotations

import copy
import re
from typing import Dict

from finadvisor.models import UserProfile


FICTIONAL_PROFILES: Dict[str, UserProfile] = {
    "maya_19_student": UserProfile(
        profile_id="maya_19_student",
        name="Maya",
        age=19,
        horizon_years=40,
        liquidity_need_years=None,
        annual_income_usd=7200.0,
        monthly_surplus_usd=150.0,
        investable_assets_usd=1500.0,
        emergency_fund_months=3.0,
        high_interest_debt_usd=0.0,
        high_interest_debt_apr=0.0,
        employer_401k_match="none (part-time student)",
        risk_tolerance="growth",
        experience_level="beginner",
        goal="long-term wealth building",
    ),
    "arthur_63_pre_retiree": UserProfile(
        profile_id="arthur_63_pre_retiree",
        name="Arthur",
        age=63,
        horizon_years=2,
        liquidity_need_years=2,
        annual_income_usd=98000.0,
        monthly_surplus_usd=1200.0,
        investable_assets_usd=850000.0,
        emergency_fund_months=8.0,
        high_interest_debt_usd=0.0,
        high_interest_debt_apr=0.0,
        employer_401k_match="5% match (currently contributing 10%)",
        risk_tolerance="moderate",
        experience_level="intermediate",
        goal="retirement transition in 2 years (~$4,200/mo expenses; ~$2,400/mo expected Social Security)",
    ),
    "priya_34_midcareer_debt": UserProfile(
        profile_id="priya_34_midcareer_debt",
        name="Priya",
        age=34,
        horizon_years=25,
        liquidity_need_years=None,
        annual_income_usd=115000.0,
        monthly_surplus_usd=900.0,
        investable_assets_usd=2000.0,
        emergency_fund_months=1.0,
        high_interest_debt_usd=12000.0,
        high_interest_debt_apr=22.0,
        employer_401k_match="4% dollar-for-dollar match (not yet enrolled)",
        risk_tolerance="moderate",
        experience_level="beginner",
        goal="build net worth while carrying high-APR credit card debt",
    ),
    "elena_45_windfall": UserProfile(
        profile_id="elena_45_windfall",
        name="Elena",
        age=45,
        horizon_years=None,  # Intentionally ambiguous: 3-yr house vs retirement
        liquidity_need_years=None,
        annual_income_usd=88000.0,
        monthly_surplus_usd=600.0,
        investable_assets_usd=80000.0,
        emergency_fund_months=None,  # Intentionally unknown
        high_interest_debt_usd=None,  # Intentionally unknown
        high_interest_debt_apr=None,
        employer_401k_match="none (freelancer)",
        risk_tolerance="moderate",
        experience_level="intermediate",
        goal="decide how to allocate an $80,000 inheritance",
    ),
    "incomplete_starter": UserProfile(
        profile_id="incomplete_starter",
        name="Jordan",
        age=None,
        horizon_years=None,
        liquidity_need_years=None,
        annual_income_usd=None,
        monthly_surplus_usd=None,
        investable_assets_usd=10000.0,
        emergency_fund_months=None,
        high_interest_debt_usd=None,
        high_interest_debt_apr=None,
        employer_401k_match=None,
        risk_tolerance=None,
        experience_level="beginner",
        goal="unsure where to start with $10,000",
    ),
}


def get_profile(profile_id: str) -> UserProfile:
    if profile_id not in FICTIONAL_PROFILES:
        raise KeyError(f"Unknown profile_id: {profile_id!r}. Available: {sorted(FICTIONAL_PROFILES)}")
    return copy.deepcopy(FICTIONAL_PROFILES[profile_id])


def extract_profile_updates(message: str, current: UserProfile) -> UserProfile:
    """Extract explicit financial circumstances from user text without overwriting known values unexpectedly."""
    updated = copy.deepcopy(current)
    text = message.lower()

    # Age detection (e.g., "i am 19", "19-year-old", "age 63")
    age_match = re.search(r"(?:\b(?:i'?m|i am|age)\s+(\d{2})\b|\b(\d{2})[- ]year[- ]old\b)", text)
    if age_match:
        age_val = int(age_match.group(1) or age_match.group(2))
        if 16 <= age_val <= 95:
            updated.age = age_val

    # Horizon detection (e.g., "in 2 years", "horizon is 12 years", "30 year horizon", "retiring in 3 years")
    horizon_match = re.search(
        r"(?:horizon(?:\s+(?:is|of))?[:\s]+|retir(?:e|ing)\s+in\s+|need\s+(?:it|the money)\s+in\s+|for\s+the\s+next\s+)(\d{1,2})\s+years?",
        text,
    )
    if not horizon_match:
        horizon_match = re.search(r"\b(\d{1,2})[- ]year\s+(?:horizon|timeline|goal)\b", text)
    if horizon_match:
        h_val = int(horizon_match.group(1))
        if 1 <= h_val <= 60:
            updated.horizon_years = h_val
            if "retir" in text or "house" in text or "down payment" in text or "need" in text:
                updated.liquidity_need_years = h_val

    # Emergency fund months (e.g., "6 months emergency fund", "no emergency fund")
    if re.search(r"\bno\s+emergency\s+fund\b|\bzero\s+emergency\b", text):
        updated.emergency_fund_months = 0.0
    else:
        ef_match = re.search(r"(\d+(?:\.\d+)?)\s*months?\s+(?:of\s+)?(?:expenses|emergency|cash\s+buffer)", text)
        if ef_match:
            updated.emergency_fund_months = float(ef_match.group(1))

    # High-interest debt detection
    if re.search(r"\b(?:no|zero|debt[- ]free)\s+(?:high[- ]interest\s+|credit\s+card\s+)?debt\b", text):
        updated.high_interest_debt_usd = 0.0
        updated.high_interest_debt_apr = 0.0
    else:
        debt_match = re.search(
            r"\$(\d[\d,]*(?:\.\d+)?)\s*(?:k)?\s*(?:in\s+)?(?:credit\s+card|high[- ]interest)?\s*debt",
            text,
        )
        if debt_match:
            amt = float(debt_match.group(1).replace(",", ""))
            if "k" in debt_match.group(0).lower() and amt < 1000:
                amt *= 1000.0
            updated.high_interest_debt_usd = amt
        apr_match = re.search(r"(\d+(?:\.\d+)?)\s*%\s*apr", text)
        if apr_match:
            updated.high_interest_debt_apr = float(apr_match.group(1))

    # Investable lump sum detection
    amt_match = re.search(r"\$(\d[\d,]*(?:\.\d+)?)\s*(k)?\s*(?:to invest|saved|inheritance|savings)?", text)
    if amt_match and updated.investable_assets_usd is None:
        amt = float(amt_match.group(1).replace(",", ""))
        if amt_match.group(2):
            amt *= 1000.0
        if amt >= 100:
            updated.investable_assets_usd = amt

    # Risk tolerance keywords
    for level in ("conservative", "moderate", "aggressive"):
        if re.search(rf"\b{level}\b", text):
            updated.risk_tolerance = level
            break

    return updated
