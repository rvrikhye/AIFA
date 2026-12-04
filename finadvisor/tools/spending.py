"""Sandbox bank-link spending analyzer and spending-to-investing Q&A tool."""

from __future__ import annotations

import re
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional

from finadvisor.models import Provenance, ToolResult, utc_now_iso
from finadvisor.profiles import FICTIONAL_PROFILES
from finadvisor.tools.calculator import analyze_portfolio_scenario


SANDBOX_BANK_DATA: Dict[str, Dict[str, Any]] = {
    "maya_19_student": {
        "institution": "Campus Credit Union (Sandbox)",
        "account_mask": "4821",
        "monthly_income_usd": 600.0,
        "transactions": [
            {"date": "2026-11-29", "merchant": "Campus Coffee Roasters", "category": "Food & Drink", "amount": 18.50, "fixed": False},
            {"date": "2026-11-27", "merchant": "Trader Joe's", "category": "Food & Drink", "amount": 64.20, "fixed": False},
            {"date": "2026-11-25", "merchant": "Spotify Student", "category": "Subscriptions", "amount": 5.99, "fixed": True},
            {"date": "2026-11-24", "merchant": "Chipotle", "category": "Food & Drink", "amount": 28.40, "fixed": False},
            {"date": "2026-11-21", "merchant": "Metro Transit Pass", "category": "Transport", "amount": 45.00, "fixed": True},
            {"date": "2026-11-18", "merchant": "Campus Bookstore", "category": "Shopping", "amount": 52.00, "fixed": False},
            {"date": "2026-11-15", "merchant": "T-Mobile Prepaid", "category": "Bills & Utilities", "amount": 35.00, "fixed": True},
            {"date": "2026-11-12", "merchant": "Boba Guys & Snacks", "category": "Food & Drink", "amount": 31.90, "fixed": False},
            {"date": "2026-11-08", "merchant": "Target", "category": "Shopping", "amount": 48.00, "fixed": False},
            {"date": "2026-11-05", "merchant": "Trader Joe's", "category": "Food & Drink", "amount": 58.10, "fixed": False},
            {"date": "2026-11-02", "merchant": "iCloud+ 200GB", "category": "Subscriptions", "amount": 2.99, "fixed": True},
            {"date": "2026-11-01", "merchant": "Shared Dorm Utilities", "category": "Bills & Utilities", "amount": 60.00, "fixed": True},
        ],
    },
    "arthur_63_pre_retiree": {
        "institution": "First Regional Bank (Sandbox)",
        "account_mask": "9034",
        "monthly_income_usd": 5600.0,
        "transactions": [
            {"date": "2026-11-28", "merchant": "Property Tax & HOA Escrow", "category": "Bills & Utilities", "amount": 1450.00, "fixed": True},
            {"date": "2026-11-26", "merchant": "Whole Foods Market", "category": "Food & Drink", "amount": 285.40, "fixed": False},
            {"date": "2026-11-23", "merchant": "Electric & Gas Utility", "category": "Bills & Utilities", "amount": 240.00, "fixed": True},
            {"date": "2026-11-20", "merchant": "Harbor Bistro", "category": "Food & Drink", "amount": 165.00, "fixed": False},
            {"date": "2026-11-18", "merchant": "Health & Dental Copays", "category": "Healthcare", "amount": 310.00, "fixed": True},
            {"date": "2026-11-15", "merchant": "Auto Insurance & Fuel", "category": "Transport", "amount": 295.00, "fixed": True},
            {"date": "2026-11-12", "merchant": "Costco Wholesale", "category": "Food & Drink", "amount": 320.00, "fixed": False},
            {"date": "2026-11-09", "merchant": "Streaming & NYT Bundle", "category": "Subscriptions", "amount": 68.00, "fixed": True},
            {"date": "2026-11-06", "merchant": "Home Depot", "category": "Shopping", "amount": 275.00, "fixed": False},
            {"date": "2026-11-03", "merchant": "Fiber Internet & Phone", "category": "Bills & Utilities", "amount": 155.00, "fixed": True},
            {"date": "2026-11-01", "merchant": "Weekend Travel & Dining", "category": "Food & Drink", "amount": 210.00, "fixed": False},
        ],
    },
    "priya_34_midcareer_debt": {
        "institution": "Metro Digital Bank (Sandbox)",
        "account_mask": "7712",
        "monthly_income_usd": 6400.0,
        "transactions": [
            {"date": "2026-11-29", "merchant": "Apartment Rent", "category": "Bills & Utilities", "amount": 2350.00, "fixed": True},
            {"date": "2026-11-27", "merchant": "Credit Card Min + Interest (22% APR)", "category": "Debt Payments", "amount": 420.00, "fixed": True},
            {"date": "2026-11-25", "merchant": "DoorDash / Uber Eats", "category": "Food & Drink", "amount": 248.50, "fixed": False},
            {"date": "2026-11-22", "merchant": "Whole Foods & Groceries", "category": "Food & Drink", "amount": 390.00, "fixed": False},
            {"date": "2026-11-19", "merchant": "Cocktail Lounge & Brunch", "category": "Food & Drink", "amount": 215.00, "fixed": False},
            {"date": "2026-11-16", "merchant": "Rideshare & Commute", "category": "Transport", "amount": 260.00, "fixed": False},
            {"date": "2026-11-14", "merchant": "Streaming, Gym & Cloud Apps", "category": "Subscriptions", "amount": 184.00, "fixed": True},
            {"date": "2026-11-10", "merchant": "Online Apparel & Gadgets", "category": "Shopping", "amount": 485.00, "fixed": False},
            {"date": "2026-11-06", "merchant": "Utilities, Internet & Mobile", "category": "Bills & Utilities", "amount": 265.00, "fixed": True},
            {"date": "2026-11-02", "merchant": "Coffee & Lunches", "category": "Food & Drink", "amount": 162.50, "fixed": False},
        ],
    },
    "elena_45_windfall": {
        "institution": "Freelance Checking (Sandbox)",
        "account_mask": "3319",
        "monthly_income_usd": 5200.0,
        "transactions": [
            {"date": "2026-11-28", "merchant": "Mortgage / Rent", "category": "Bills & Utilities", "amount": 2100.00, "fixed": True},
            {"date": "2026-11-25", "merchant": "Health Insurance Marketplace", "category": "Healthcare", "amount": 540.00, "fixed": True},
            {"date": "2026-11-22", "merchant": "Groceries & Farmers Market", "category": "Food & Drink", "amount": 495.00, "fixed": False},
            {"date": "2026-11-18", "merchant": "Restaurants & Cafes", "category": "Food & Drink", "amount": 260.00, "fixed": False},
            {"date": "2026-11-15", "merchant": "Software & Coworking Subscriptions", "category": "Subscriptions", "amount": 145.00, "fixed": True},
            {"date": "2026-11-11", "merchant": "Utilities & Internet", "category": "Bills & Utilities", "amount": 230.00, "fixed": True},
            {"date": "2026-11-07", "merchant": "Fuel & Car Maintenance", "category": "Transport", "amount": 215.00, "fixed": False},
            {"date": "2026-11-03", "merchant": "Home & Personal Shopping", "category": "Shopping", "amount": 340.00, "fixed": False},
        ],
    },
    "incomplete_starter": {
        "institution": "Everyday Checking (Sandbox)",
        "account_mask": "1105",
        "monthly_income_usd": 4200.0,
        "transactions": [
            {"date": "2026-11-27", "merchant": "Rent & Utilities", "category": "Bills & Utilities", "amount": 1750.00, "fixed": True},
            {"date": "2026-11-23", "merchant": "Supermarket", "category": "Food & Drink", "amount": 380.00, "fixed": False},
            {"date": "2026-11-19", "merchant": "Dining Out & Coffee", "category": "Food & Drink", "amount": 245.00, "fixed": False},
            {"date": "2026-11-15", "merchant": "Streaming & Subscriptions", "category": "Subscriptions", "amount": 85.00, "fixed": True},
            {"date": "2026-11-10", "merchant": "Transit & Gas", "category": "Transport", "amount": 190.00, "fixed": False},
            {"date": "2026-11-04", "merchant": "Retail Shopping", "category": "Shopping", "amount": 290.00, "fixed": False},
        ],
    },
}


def _get_bank_record(profile_id: Optional[str]) -> Dict[str, Any]:
    if profile_id and profile_id in SANDBOX_BANK_DATA:
        return SANDBOX_BANK_DATA[profile_id]
    return SANDBOX_BANK_DATA["incomplete_starter"]


def analyze_spending(
    profile_id: Optional[str] = "maya_19_student",
    *,
    custom_transactions: Optional[List[Dict[str, Any]]] = None,
    custom_income_usd: Optional[float] = None,
) -> ToolResult:
    """Compute monthly spending breakdown by category, net surplus, and investment tie-in."""
    t0 = time.perf_counter()
    now_iso = utc_now_iso()
    record = _get_bank_record(profile_id)

    txns = custom_transactions if custom_transactions is not None else record["transactions"]
    income = float(custom_income_usd) if custom_income_usd is not None else float(record["monthly_income_usd"])
    data_mode = "user_csv_upload" if custom_transactions is not None else "sandbox_bank_feed"

    cat_totals: Dict[str, float] = defaultdict(float)
    cat_counts: Dict[str, int] = defaultdict(int)
    fixed_total = 0.0
    discretionary_total = 0.0

    for tx in txns:
        amt = max(0.0, float(tx.get("amount", 0.0)))
        cat = str(tx.get("category") or "Other")
        cat_totals[cat] += amt
        cat_counts[cat] += 1
        if tx.get("fixed") or cat in ("Bills & Utilities", "Healthcare", "Debt Payments"):
            fixed_total += amt
        else:
            discretionary_total += amt

    total_spent = sum(cat_totals.values())
    net_surplus = round(income - total_spent, 2)
    savings_rate_pct = round((net_surplus / income) * 100.0, 1) if income > 0 else 0.0

    categories = [
        {
            "category": cat,
            "amount_usd": round(amt, 2),
            "pct": round((amt / total_spent) * 100.0, 1) if total_spent > 0 else 0.0,
            "count": cat_counts[cat],
        }
        for cat, amt in sorted(cat_totals.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # Compute investment tie-in: trimming discretionary spending by 20%
    trim_monthly = round(discretionary_total * 0.20, 2)
    prof = FICTIONAL_PROFILES.get(profile_id or "")
    horizon = (prof.horizon_years if prof and prof.horizon_years and prof.horizon_years >= 5 else 20)
    proj = analyze_portfolio_scenario(
        initial_amount_usd=0.0,
        monthly_contribution_usd=trim_monthly,
        years=horizon,
        expected_annual_return_pct=7.0,
        expense_ratio_pct=0.05,
    ).data

    return ToolResult(
        ok=True,
        tool="analyze_spending",
        data={
            "profile_id": profile_id or "anonymous",
            "institution": "Uploaded CSV Statement" if custom_transactions is not None else record["institution"],
            "account_mask": "CSV" if custom_transactions is not None else record["account_mask"],
            "period_label": "November 2026",
            "summary": {
                "monthly_income_usd": round(income, 2),
                "total_spent_usd": round(total_spent, 2),
                "fixed_bills_usd": round(fixed_total, 2),
                "discretionary_usd": round(discretionary_total, 2),
                "net_surplus_usd": net_surplus,
                "savings_rate_pct": savings_rate_pct,
            },
            "categories": categories,
            "transactions": txns,
            "investment_tie_in": {
                "trim_pct": 20,
                "extra_monthly_usd": trim_monthly,
                "horizon_years": horizon,
                "projected_nominal_usd": proj["projected_nominal_usd"],
                "projected_real_usd": proj["projected_real_usd"],
            },
        },
        provenance=Provenance(
            source_name="FinAdvisor Sandbox Bank Feed (Simulated Transactions)"
            if data_mode == "sandbox_bank_feed"
            else "User-Uploaded CSV Bank Statement",
            source_url="local://finadvisor/tools/spending",
            as_of_utc=now_iso,
            retrieved_at_utc=now_iso,
            data_mode=data_mode,
            age_hours=0.0,
            freshness_note=(
                "Simulated sandbox transactions matching the active fictional profile (no live bank credentials used)."
                if data_mode == "sandbox_bank_feed"
                else "Parsed locally from user-uploaded CSV."
            ),
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
    )


def answer_spending_followup(
    question: str,
    profile_id: Optional[str] = "maya_19_student",
    *,
    custom_transactions: Optional[List[Dict[str, Any]]] = None,
    custom_income_usd: Optional[float] = None,
) -> ToolResult:
    """Answer natural-language spending questions and tie potential savings to investment projections."""
    t0 = time.perf_counter()
    now_iso = utc_now_iso()
    sp = analyze_spending(
        profile_id=profile_id,
        custom_transactions=custom_transactions,
        custom_income_usd=custom_income_usd,
    ).data

    q = question.strip().lower()
    s = sp["summary"]
    txns = sp["transactions"]
    prof = FICTIONAL_PROFILES.get(profile_id or "")
    horizon = prof.horizon_years if prof and prof.horizon_years and prof.horizon_years >= 5 else 20
    has_high_debt = bool(prof and (prof.high_interest_debt_usd or 0.0) > 0)

    suggested_boost_usd = sp["investment_tie_in"]["extra_monthly_usd"]

    if any(k in q for k in ("food", "drink", "dining", "grocer", "coffee", "restaurant")):
        food_txns = [t for t in txns if "food" in (t.get("category") or "").lower()]
        food_total = sum(float(t["amount"]) for t in food_txns)
        food_pct = round((food_total / s["total_spent_usd"]) * 100.0, 1) if s["total_spent_usd"] else 0.0
        top_lines = "\n".join(
            f"- **{t['merchant']}** ({t['date']}): ${float(t['amount']):,.2f}"
            for t in sorted(food_txns, key=lambda x: float(x["amount"]), reverse=True)[:5]
        )
        cut25 = round(food_total * 0.25, 2)
        suggested_boost_usd = cut25
        proj = analyze_portfolio_scenario(
            initial_amount_usd=0.0,
            monthly_contribution_usd=cut25,
            years=horizon,
            expected_annual_return_pct=7.0,
            expense_ratio_pct=0.05,
        ).data
        tie_in = (
            f"Redirecting 25% of Food & Drink (**${cut25:,.0f}/mo**) toward paying down your 22% APR credit card debt first "
            f"(then investing) saves guaranteed interest immediately and compounds to **${proj['projected_nominal_usd']:,.0f}** over {horizon} years at 7%."
            if has_high_debt
            else f"Redirecting 25% of Food & Drink (**${cut25:,.0f}/mo**) into a low-cost index fund could grow to **${proj['projected_nominal_usd']:,.0f}** nominal (**${proj['projected_real_usd']:,.0f}** real) over {horizon} years at a hypothetical 7% return."
        )
        answer = (
            f"**Food & Drink Spending Breakdown (${food_total:,.2f} — {food_pct}% of monthly spending):**\n"
            f"{top_lines}\n\n"
            f"**Investment Tie-In:** {tie_in}"
        )

    elif any(k in q for k in ("subscription", "recurring", "streaming")):
        sub_txns = [t for t in txns if "subscription" in (t.get("category") or "").lower()]
        sub_total = sum(float(t["amount"]) for t in sub_txns)
        lines = "\n".join(f"- **{t['merchant']}**: ${float(t['amount']):,.2f}/mo" for t in sub_txns) or "- No recurring subscriptions detected."
        annual = sub_total * 12.0
        suggested_boost_usd = round(sub_total * 0.5, 2)
        proj = analyze_portfolio_scenario(
            initial_amount_usd=0.0,
            monthly_contribution_usd=suggested_boost_usd,
            years=horizon,
            expected_annual_return_pct=7.0,
            expense_ratio_pct=0.05,
        ).data
        answer = (
            f"**Recurring Subscriptions (${sub_total:,.2f}/mo · ${annual:,.0f}/yr):**\n"
            f"{lines}\n\n"
            f"**Investment Tie-In:** Trimming half of these subscriptions (**${suggested_boost_usd:,.2f}/mo**) and investing the difference "
            f"compounds to roughly **${proj['projected_nominal_usd']:,.0f}** over {horizon} years (hypothetical 7% return)."
        )

    elif any(k in q for k in ("left after", "bills", "surplus", "cash flow", "save")):
        after_fixed = round(s["monthly_income_usd"] - s["fixed_bills_usd"], 2)
        suggested_boost_usd = max(0.0, s["net_surplus_usd"])
        proj = analyze_portfolio_scenario(
            initial_amount_usd=0.0,
            monthly_contribution_usd=max(0.0, s["net_surplus_usd"]),
            years=horizon,
            expected_annual_return_pct=7.0,
            expense_ratio_pct=0.05,
        ).data
        debt_note = (
            " Because you carry 22% APR credit card debt, direct surplus cash to capturing your 401(k) match, building a 3-month reserve, and eliminating high-APR debt before taxable investing."
            if has_high_debt
            else f" Investing your **${s['net_surplus_usd']:,.0f}/mo** surplus consistently for {horizon} years at a hypothetical 7% return projects to **${proj['projected_nominal_usd']:,.0f}** nominal (**${proj['projected_real_usd']:,.0f}** real)."
        )
        answer = (
            f"**Monthly Cash Flow Summary ({sp['period_label']}):**\n"
            f"- **Monthly Income:** ${s['monthly_income_usd']:,.2f}\n"
            f"- **Fixed Bills & Essentials:** -${s['fixed_bills_usd']:,.2f} (**${after_fixed:,.2f}** left after fixed bills)\n"
            f"- **Discretionary Spending:** -${s['discretionary_usd']:,.2f}\n"
            f"- **Net Monthly Surplus:** **${s['net_surplus_usd']:,.2f}** ({s['savings_rate_pct']}% savings rate)\n\n"
            f"**Investment Tie-In:**{debt_note}"
        )

    else:
        pct_m = re.search(r"(\d{1,2})\s*%", q)
        trim_pct = int(pct_m.group(1)) if pct_m else 25
        trim_pct = max(5, min(60, trim_pct))
        extra_mo = round(s["discretionary_usd"] * (trim_pct / 100.0), 2)
        suggested_boost_usd = extra_mo
        proj = analyze_portfolio_scenario(
            initial_amount_usd=0.0,
            monthly_contribution_usd=extra_mo,
            years=horizon,
            expected_annual_return_pct=7.0,
            expense_ratio_pct=0.05,
        ).data
        answer = (
            f"**Trimming Discretionary Spending by {trim_pct}%:**\n"
            f"- Current discretionary spending: **${s['discretionary_usd']:,.2f}/mo**\n"
            f"- {trim_pct}% reduction frees up: **+${extra_mo:,.2f}/mo** (${extra_mo * 12:,.0f}/yr)\n"
            f"- Invested for **{horizon} years** at a hypothetical 7% return (0.05% index fee): **${proj['projected_nominal_usd']:,.0f}** nominal (**${proj['projected_real_usd']:,.0f}** inflation-adjusted).\n\n"
            f"*Educational projection only — actual investment returns fluctuate and are not guaranteed.*"
        )

    return ToolResult(
        ok=True,
        tool="answer_spending_followup",
        data={
            "question": question,
            "answer": answer,
            "suggested_boost_monthly_usd": round(suggested_boost_usd, 2),
            "horizon_years": horizon,
            "summary": s,
        },
        provenance=Provenance(
            source_name="FinAdvisor Spending-to-Investing Analyzer",
            source_url="local://finadvisor/tools/spending_qa",
            as_of_utc=now_iso,
            retrieved_at_utc=now_iso,
            data_mode="sandbox_bank_feed" if custom_transactions is None else "user_csv_upload",
            age_hours=0.0,
            freshness_note="Grounded in linked transaction data + deterministic compounding math.",
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
    )
