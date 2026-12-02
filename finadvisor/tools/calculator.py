"""Deterministic financial scenario & compounding calculator tool."""

from __future__ import annotations

import math
import random
import re
import time
from typing import Any, Dict, List, Optional

from finadvisor.models import Provenance, ToolResult, utc_now_iso


def analyze_portfolio_scenario(
    initial_amount_usd: float = 0.0,
    monthly_contribution_usd: float = 0.0,
    years: int = 10,
    expected_annual_return_pct: float = 7.0,
    inflation_pct: float = 2.5,
    expense_ratio_pct: float = 0.05,
    comparison_expense_ratio_pct: Optional[float] = None,
    annual_withdrawal_usd: Optional[float] = None,
    early_drawdown_pct: Optional[float] = None,
) -> ToolResult:
    """Compute compounding projections, inflation-adjusted value, fee drag, and withdrawal stress tests."""
    t0 = time.perf_counter()
    now_iso = utc_now_iso()

    if years < 1 or years > 80 or initial_amount_usd < 0 or monthly_contribution_usd < 0:
        return ToolResult(
            ok=False,
            tool="analyze_portfolio_scenario",
            data={},
            provenance=Provenance(
                source_name="Deterministic Financial Math Engine",
                source_url="local://finadvisor/tools/calculator",
                as_of_utc=now_iso,
                retrieved_at_utc=now_iso,
                data_mode="deterministic_calc",
                age_hours=0.0,
                freshness_note="Input validation failed.",
            ),
            error="Invalid numeric inputs (years must be 1..80; balances/contributions >= 0).",
            exec_ms=(time.perf_counter() - t0) * 1000.0,
        )

    def _simulate_growth(net_annual_rate: float) -> float:
        monthly_rate = (1.0 + net_annual_rate) ** (1.0 / 12.0) - 1.0
        balance = float(initial_amount_usd)
        for _ in range(years * 12):
            balance = balance * (1.0 + monthly_rate) + float(monthly_contribution_usd)
        return balance

    gross_r = expected_annual_return_pct / 100.0
    net_r = gross_r - (expense_ratio_pct / 100.0)
    final_nominal = _simulate_growth(net_r)
    total_contributed = float(initial_amount_usd) + float(monthly_contribution_usd) * 12 * years
    inflation_factor = (1.0 + inflation_pct / 100.0) ** years
    final_real = final_nominal / inflation_factor

    data: Dict[str, Any] = {
        "assumptions": {
            "initial_amount_usd": round(initial_amount_usd, 2),
            "monthly_contribution_usd": round(monthly_contribution_usd, 2),
            "years": years,
            "gross_annual_return_pct": expected_annual_return_pct,
            "expense_ratio_pct": expense_ratio_pct,
            "net_annual_return_pct": round(net_r * 100.0, 4),
            "inflation_pct": inflation_pct,
        },
        "total_contributed_usd": round(total_contributed, 2),
        "projected_nominal_usd": round(final_nominal, 2),
        "projected_real_usd": round(final_real, 2),
        "investment_gains_nominal_usd": round(final_nominal - total_contributed, 2),
    }

    if comparison_expense_ratio_pct is not None:
        comp_net_r = gross_r - (comparison_expense_ratio_pct / 100.0)
        comp_nominal = _simulate_growth(comp_net_r)
        data["fee_comparison"] = {
            "comparison_expense_ratio_pct": comparison_expense_ratio_pct,
            "comparison_nominal_usd": round(comp_nominal, 2),
            "fee_drag_usd": round(final_nominal - comp_nominal, 2),
        }

    if annual_withdrawal_usd is not None and initial_amount_usd > 0:
        w_rate_pct = (annual_withdrawal_usd / initial_amount_usd) * 100.0
        # Baseline steady path vs Year-1 shock simulation
        bal_steady = float(initial_amount_usd)
        bal_shock = float(initial_amount_usd)
        shock_pct = (early_drawdown_pct if early_drawdown_pct is not None else 20.0) / 100.0
        for yr in range(1, years + 1):
            r_steady = net_r
            r_shock = -shock_pct if yr == 1 else net_r
            bal_steady = max(0.0, (bal_steady - annual_withdrawal_usd) * (1.0 + r_steady))
            bal_shock = max(0.0, (bal_shock - annual_withdrawal_usd) * (1.0 + r_shock))
        data["withdrawal_stress_test"] = {
            "annual_withdrawal_usd": round(annual_withdrawal_usd, 2),
            "initial_withdrawal_rate_pct": round(w_rate_pct, 2),
            "ending_balance_steady_usd": round(bal_steady, 2),
            "year1_shock_pct": round(shock_pct * 100.0, 2),
            "ending_balance_after_year1_shock_usd": round(bal_shock, 2),
        }

    return ToolResult(
        ok=True,
        tool="analyze_portfolio_scenario",
        data=data,
        provenance=Provenance(
            source_name="Deterministic Financial Math Engine",
            source_url="local://finadvisor/tools/calculator",
            as_of_utc=now_iso,
            retrieved_at_utc=now_iso,
            data_mode="deterministic_calc",
            age_hours=0.0,
            freshness_note="Hypothetical constant-rate projection for educational comparison; actual market returns vary.",
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
    )


def simulate_portfolio_paths(
    *,
    initial_amount_usd: float = 10000.0,
    monthly_contribution_usd: float = 300.0,
    years: int = 20,
    equity_pct: float = 80.0,
    expense_ratio_pct: float = 0.05,
    inflation_pct: float = 2.5,
    annual_withdrawal_usd: float = 0.0,
    equity_return_pct: float = 8.0,
    equity_vol_pct: float = 16.0,
    bond_return_pct: float = 4.0,
    bond_vol_pct: float = 5.0,
    correlation: float = 0.15,
    num_paths: int = 200,
    seed: int = 42,
) -> ToolResult:
    """Run seeded Monte Carlo percentile fan + deterministic fee-drag portfolio simulation."""
    t0 = time.perf_counter()
    now_iso = utc_now_iso()

    years = max(1, min(50, int(years)))
    equity_w = max(0.0, min(100.0, float(equity_pct))) / 100.0
    bond_w = 1.0 - equity_w
    num_paths = max(50, min(500, int(num_paths)))

    eq_r = max(-10.0, min(25.0, float(equity_return_pct))) / 100.0
    eq_vol = max(0.5, min(60.0, float(equity_vol_pct))) / 100.0
    bd_r = max(-5.0, min(15.0, float(bond_return_pct))) / 100.0
    bd_vol = max(0.1, min(30.0, float(bond_vol_pct))) / 100.0
    corr = max(-0.95, min(0.95, float(correlation)))

    gross_mu = equity_w * eq_r + bond_w * bd_r
    net_mu = gross_mu - (expense_ratio_pct / 100.0)
    high_fee_mu = gross_mu - 0.01  # 1.00% active-fund benchmark
    port_var = max(
        1e-8,
        (equity_w * eq_vol) ** 2
        + (bond_w * bd_vol) ** 2
        + 2.0 * corr * equity_w * bond_w * eq_vol * bd_vol,
    )
    port_vol = math.sqrt(port_var)

    rng = random.Random(seed)
    yearly_balances: List[List[float]] = [[] for _ in range(years + 1)]
    survived_count = 0

    for _ in range(num_paths):
        bal = float(initial_amount_usd)
        yearly_balances[0].append(bal)
        survived = True
        for yr in range(1, years + 1):
            # Log-normal annual return draw
            annual_ret = math.exp((net_mu - 0.5 * port_vol ** 2) + port_vol * rng.gauss(0.0, 1.0)) - 1.0
            bal = bal * (1.0 + annual_ret) + (monthly_contribution_usd * 12.0) - annual_withdrawal_usd
            if bal <= 0.0:
                bal = 0.0
                survived = False
            yearly_balances[yr].append(bal)
        if survived:
            survived_count += 1

    def _pct(vals: List[float], q: float) -> float:
        s = sorted(vals)
        idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
        return round(s[idx], 2)

    series: List[Dict[str, Any]] = []
    det_low = float(initial_amount_usd)
    det_high = float(initial_amount_usd)
    for yr in range(years + 1):
        if yr > 0:
            det_low = max(0.0, det_low * (1.0 + net_mu) + monthly_contribution_usd * 12.0 - annual_withdrawal_usd)
            det_high = max(0.0, det_high * (1.0 + high_fee_mu) + monthly_contribution_usd * 12.0 - annual_withdrawal_usd)
        contributed = max(0.0, float(initial_amount_usd) + monthly_contribution_usd * 12.0 * yr - annual_withdrawal_usd * yr)
        series.append(
            {
                "year": yr,
                "p10": _pct(yearly_balances[yr], 0.10),
                "p25": _pct(yearly_balances[yr], 0.25),
                "p50": _pct(yearly_balances[yr], 0.50),
                "p75": _pct(yearly_balances[yr], 0.75),
                "p90": _pct(yearly_balances[yr], 0.90),
                "deterministic_low_fee": round(det_low, 2),
                "deterministic_1pct_fee": round(det_high, 2),
                "net_contributed": round(contributed, 2),
            }
        )

    final = series[-1]
    infl_factor = (1.0 + inflation_pct / 100.0) ** years
    summary = {
        "expected_nominal_return_pct": round(gross_mu * 100.0, 2),
        "net_return_pct": round(net_mu * 100.0, 2),
        "portfolio_volatility_pct": round(port_vol * 100.0, 2),
        "median_ending_usd": final["p50"],
        "real_median_ending_usd": round(final["p50"] / infl_factor, 2),
        "p10_ending_usd": final["p10"],
        "p90_ending_usd": final["p90"],
        "fee_drag_vs_1pct_usd": round(max(0.0, final["deterministic_low_fee"] - final["deterministic_1pct_fee"]), 2),
        "survival_rate_pct": round((survived_count / num_paths) * 100.0, 1),
    }

    return ToolResult(
        ok=True,
        tool="simulate_portfolio_paths",
        data={
            "inputs": {
                "initial_amount_usd": initial_amount_usd,
                "monthly_contribution_usd": monthly_contribution_usd,
                "years": years,
                "equity_pct": round(equity_w * 100.0, 1),
                "bond_cash_pct": round(bond_w * 100.0, 1),
                "expense_ratio_pct": expense_ratio_pct,
                "inflation_pct": inflation_pct,
                "annual_withdrawal_usd": annual_withdrawal_usd,
                "equity_return_pct": round(eq_r * 100.0, 2),
                "equity_vol_pct": round(eq_vol * 100.0, 2),
                "bond_return_pct": round(bd_r * 100.0, 2),
                "bond_vol_pct": round(bd_vol * 100.0, 2),
                "correlation": round(corr, 2),
                "num_paths": num_paths,
            },
            "summary": summary,
            "series": series,
        },
        provenance=Provenance(
            source_name="FinAdvisor Monte Carlo Portfolio Simulator",
            source_url="local://finadvisor/tools/calculator/simulate",
            as_of_utc=now_iso,
            retrieved_at_utc=now_iso,
            data_mode="deterministic_calc",
            age_hours=0.0,
            freshness_note=(
                f"Hypothetical {num_paths}-path log-normal Monte Carlo simulation "
                f"(Equities {eq_r*100:.1f}% ret / {eq_vol*100:.1f}% vol; "
                f"Bonds {bd_r*100:.1f}% ret / {bd_vol*100:.1f}% vol; corr {corr:+.2f}); "
                "not a guarantee of future results."
            ),
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
    )


def answer_simulation_followup(
    question: str,
    baseline_params: Dict[str, Any],
) -> ToolResult:
    """Parse a user's what-if question about their current simulation and compare baseline vs. modified runs."""
    t0 = time.perf_counter()
    now_iso = utc_now_iso()
    q = question.strip().lower()

    base = {
        "initial_amount_usd": float(baseline_params.get("initial_amount_usd", 10000.0)),
        "monthly_contribution_usd": float(baseline_params.get("monthly_contribution_usd", 300.0)),
        "years": int(baseline_params.get("years", 20)),
        "equity_pct": float(baseline_params.get("equity_pct", 80.0)),
        "expense_ratio_pct": float(baseline_params.get("expense_ratio_pct", 0.05)),
        "inflation_pct": float(baseline_params.get("inflation_pct", 2.5)),
        "annual_withdrawal_usd": float(baseline_params.get("annual_withdrawal_usd", 0.0)),
        "equity_return_pct": float(baseline_params.get("equity_return_pct", 8.0)),
        "equity_vol_pct": float(baseline_params.get("equity_vol_pct", 16.0)),
        "bond_return_pct": float(baseline_params.get("bond_return_pct", 4.0)),
        "bond_vol_pct": float(baseline_params.get("bond_vol_pct", 5.0)),
        "correlation": float(baseline_params.get("correlation", 0.15)),
        "num_paths": int(baseline_params.get("num_paths", 200)),
    }
    alt = dict(base)
    scenario_label = ""
    reasoning = ""

    # 1. Single-stock volatility concentration comparison (e.g., "compare to 100% NVDA at 50% volatility")
    if any(k in q for k in ("single stock", "nvda", "concentrat", "volatility")) and re.search(r"(\d+(?:\.\d+)?)\s*%\s*vol", q):
        vol_m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*vol", q)
        target_vol = float(vol_m.group(1)) if vol_m else 45.0
        alt["equity_pct"] = 100.0
        alt["equity_vol_pct"] = max(10.0, min(60.0, target_vol))
        scenario_label = f"100% single-stock concentration ({alt['equity_vol_pct']:.1f}% annual volatility vs. {base['equity_vol_pct']:.1f}% broad index)"
        reasoning = (
            "In geometric compounding, higher volatility creates 'volatility drag' (mean return - 0.5 × σ²): "
            "even with the same expected return, 45%–50% single-stock volatility dramatically pulls down both "
            "the median (P50) and downside (P10) wealth paths compared to a diversified index fund."
        )

    # 2. Monthly contribution change (e.g., "add $200/mo", "increase monthly by $250")
    elif any(k in q for k in ("monthly", "contribute", "contribution", "/mo", "per month", "save more")):
        m = re.search(r"\$?(\d[\d,]*)", q)
        delta = float(m.group(1).replace(",", "")) if m else 200.0
        if any(w in q for w in ("less", "cut", "reduce", "decrease", "drop")):
            alt["monthly_contribution_usd"] = max(0.0, base["monthly_contribution_usd"] - delta)
            scenario_label = f"Reduce monthly contribution by ${delta:,.0f}/mo (to ${alt['monthly_contribution_usd']:,.0f}/mo)"
        else:
            alt["monthly_contribution_usd"] = base["monthly_contribution_usd"] + delta
            scenario_label = f"Increase monthly contribution by ${delta:,.0f}/mo (to ${alt['monthly_contribution_usd']:,.0f}/mo)"
        reasoning = (
            "Higher regular contributions boost both the median (P50) and downside (P10) outcomes directly "
            "without taking on additional portfolio volatility."
        )

    # 2. Equity / bond allocation shift (e.g., "shift to 60/40", "raise equities to 80%", "more conservative")
    elif any(k in q for k in ("equit", "stock", "bond", "60/40", "50/50", "40/60", "80/20", "conservative", "aggressive", "downside")):
        ratio_m = re.search(r"\b(\d{1,3})\s*/\s*(\d{1,3})\b", q)
        pct_m = re.search(r"\b(\d{1,3})\s*%", q)
        if ratio_m:
            target_eq = float(ratio_m.group(1))
        elif pct_m:
            target_eq = float(pct_m.group(1))
        elif "conservative" in q or "less risk" in q or "reduce" in q or "downside" in q:
            target_eq = max(20.0, base["equity_pct"] - 20.0)
        else:
            target_eq = min(100.0, base["equity_pct"] + 20.0)
        alt["equity_pct"] = max(0.0, min(100.0, target_eq))
        scenario_label = f"Shift allocation to {alt['equity_pct']:.0f}% equities / {100.0 - alt['equity_pct']:.0f}% bonds"
        if alt["equity_pct"] < base["equity_pct"]:
            reasoning = (
                "Lowering equity exposure reduces portfolio volatility and narrows the P10–P90 spread, "
                "cushioning drawdowns at the tradeoff of lower expected long-term median growth."
            )
        else:
            reasoning = (
                "Increasing equity exposure raises expected long-term compounding (P50/P90), "
                "at the tradeoff of wider short- and medium-term volatility and deeper downside risk."
            )

    # 3. Withdrawal / retirement sustainability change
    elif any(k in q for k in ("withdraw", "spending", "survival", "retire")):
        m = re.search(r"\$?(\d[\d,]*)", q)
        delta = float(m.group(1).replace(",", "")) if m else 4000.0
        if any(w in q for w in ("more", "increase", "higher", "raise")):
            alt["annual_withdrawal_usd"] = base["annual_withdrawal_usd"] + delta
            scenario_label = f"Increase annual withdrawal by ${delta:,.0f}/yr (to ${alt['annual_withdrawal_usd']:,.0f}/yr)"
        else:
            alt["annual_withdrawal_usd"] = max(0.0, base["annual_withdrawal_usd"] - delta)
            scenario_label = f"Lower annual withdrawal by ${delta:,.0f}/yr (to ${alt['annual_withdrawal_usd']:,.0f}/yr)"
        reasoning = (
            "Withdrawal rate is one of the strongest levers on retirement survival: even modest spending flexibility "
            "sharply reduces sequence-of-returns depletion risk."
        )

    # 4. Expense ratio / fee comparison
    elif any(k in q for k in ("fee", "expense", "active fund", "1%", "1.00%", "0.05%", "index")):
        pct_m = re.search(r"(\d+(?:\.\d+)?)\s*%", q)
        if pct_m:
            target_fee = float(pct_m.group(1))
        else:
            target_fee = 0.05 if base["expense_ratio_pct"] >= 0.20 else 1.00
        alt["expense_ratio_pct"] = max(0.0, min(2.5, target_fee))
        scenario_label = f"Change expense ratio from {base['expense_ratio_pct']:.2f}% to {alt['expense_ratio_pct']:.2f}%"
        reasoning = (
            "Expense ratios compound negatively every single year regardless of market direction—lowering fees "
            "improves both median and downside outcomes with zero extra risk."
        )

    # 5. Time horizon change (e.g., "extend by 5 years", "wait 5 more years")
    elif any(k in q for k in ("year", "horizon", "longer", "sooner", "earlier", "later", "delay")):
        m = re.search(r"\b(\d{1,2})\s*(?:more\s+)?years?\b", q)
        delta_yr = int(m.group(1)) if m else 5
        if any(w in q for w in ("sooner", "earlier", "shorter", "less", "cut")):
            alt["years"] = max(2, base["years"] - delta_yr)
            scenario_label = f"Shorten horizon by {delta_yr} years (to {alt['years']} years)"
        else:
            alt["years"] = min(45, base["years"] + delta_yr)
            scenario_label = f"Extend horizon by {delta_yr} years (to {alt['years']} years)"
        reasoning = (
            "Compounding accelerates in later years: adding extra years lets existing gains generate their own returns "
            "while giving equity volatility more time to smooth out."
        )

    # 6. Default fallback: compare a +$200/mo or 20% equity rebalance
    else:
        if base["annual_withdrawal_usd"] > 0:
            alt["annual_withdrawal_usd"] = max(0.0, base["annual_withdrawal_usd"] - 4000.0)
            scenario_label = f"Lower annual withdrawal by $4,000/yr (to ${alt['annual_withdrawal_usd']:,.0f}/yr)"
            reasoning = "Reducing annual withdrawals lowers sequence-of-returns stress and raises portfolio survival."
        else:
            alt["monthly_contribution_usd"] = base["monthly_contribution_usd"] + 200.0
            scenario_label = f"Increase monthly contribution by $200/mo (to ${alt['monthly_contribution_usd']:,.0f}/mo)"
            reasoning = "Increasing monthly contributions is a reliable way to lift both median and downside ending wealth."

    base_sim = simulate_portfolio_paths(**base).data
    alt_sim = simulate_portfolio_paths(**alt).data
    bs = base_sim["summary"]
    as_ = alt_sim["summary"]

    delta_p50 = round(as_["median_ending_usd"] - bs["median_ending_usd"], 2)
    delta_p10 = round(as_["p10_ending_usd"] - bs["p10_ending_usd"], 2)
    delta_surv = round(as_["survival_rate_pct"] - bs["survival_rate_pct"], 1)

    sign_p50 = "+" if delta_p50 >= 0 else ""
    sign_p10 = "+" if delta_p10 >= 0 else ""
    answer = (
        f"**What-If Scenario: {scenario_label}**\n\n"
        f"- **Median Ending Balance (P50):** ${bs['median_ending_usd']:,.0f} → **${as_['median_ending_usd']:,.0f}** ({sign_p50}${delta_p50:,.0f})\n"
        f"- **Downside Outcome (P10):** ${bs['p10_ending_usd']:,.0f} → **${as_['p10_ending_usd']:,.0f}** ({sign_p10}${delta_p10:,.0f})\n"
        f"- **Upside Outcome (P90):** ${bs['p90_ending_usd']:,.0f} → **${as_['p90_ending_usd']:,.0f}**\n"
        f"- **Portfolio Volatility / Survival Rate:** {bs['portfolio_volatility_pct']}% → {as_['portfolio_volatility_pct']}% vol | "
        f"{bs['survival_rate_pct']}% → **{as_['survival_rate_pct']}%** survival ({'+' if delta_surv >= 0 else ''}{delta_surv:.1f} pp)\n\n"
        f"**Why this happens:** {reasoning}\n\n"
        f"*Uncertainty note: Both paths use the same 200 seeded log-normal Monte Carlo draws (8% nominal equity / 4% bond assumptions) "
        f"so the comparison isolates your parameter change; real market returns vary widely and are never guaranteed.*"
    )

    return ToolResult(
        ok=True,
        tool="answer_simulation_followup",
        data={
            "question": question,
            "scenario_label": scenario_label,
            "answer": answer,
            "baseline_inputs": base,
            "what_if_inputs": alt,
            "baseline_summary": bs,
            "what_if_summary": as_,
            "deltas": {
                "median_ending_usd": delta_p50,
                "p10_ending_usd": delta_p10,
                "survival_rate_pp": delta_surv,
            },
            "what_if_series": alt_sim["series"],
        },
        provenance=Provenance(
            source_name="FinAdvisor Comparative Monte Carlo Simulator",
            source_url="local://finadvisor/tools/calculator/simulate_qa",
            as_of_utc=now_iso,
            retrieved_at_utc=now_iso,
            data_mode="deterministic_calc",
            age_hours=0.0,
            freshness_note="Paired seeded Monte Carlo comparison (common random numbers across baseline and what-if).",
        ),
        exec_ms=(time.perf_counter() - t0) * 1000.0,
    )
