"""Two-way conversational onboarding engine for financial goals and risk preferences."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from finadvisor.models import UserProfile
from finadvisor.policy import assess_suitability
from finadvisor.profiles import extract_profile_updates
from finadvisor.tools.concepts import lookup_financial_concept


@dataclass
class OnboardingSession:
    profile: UserProfile = field(
        default_factory=lambda: UserProfile(
            profile_id="custom_user",
            name="You",
            experience_level="beginner",
        )
    )
    step: str = "goal_and_horizon"  # goal_and_horizon -> finances -> risk -> done
    completed: bool = False
    history: List[Dict[str, str]] = field(default_factory=list)


CLARIFICATION_ANSWERS: Dict[str, str] = {
    "risk": (
        "**Risk preference** is how comfortable you feel watching your account bounce up and down in the short term "
        "in exchange for higher long-term growth. For example, a *conservative* investor prefers smaller swings (more bonds/cash), "
        "a *moderate* investor accepts a 15%–20% dip without panic-selling, and a *growth/aggressive* investor is okay with 30%+ swings over decades."
    ),
    "horizon": (
        "**Time horizon** is how many years until you plan to spend the money. Money needed in 1–3 years (like a home down payment) "
        "shouldn't sit in volatile stocks because a bad year could hit right when you need cash—whereas money for 20+ years away has decades to recover."
    ),
    "debt": (
        "**High-interest debt** usually means debt above ~8% APR—most commonly credit cards (often 18%–25% APR). "
        "Paying off a 20% credit card gives you a guaranteed 20% return, which almost always beats investing in the stock market first. "
        "Low-rate debt like a 4% mortgage or federal student loan does *not* usually count as high-interest."
    ),
    "emergency": (
        "An **emergency fund** is 3–6 months of essential bills kept in safe, accessible cash (like a high-yield savings account). "
        "It prevents a surprise expense or job loss from forcing you to sell stocks at a loss."
    ),
    "match": (
        "An **employer 401(k) match** is free money your employer contributes to your retirement account when you contribute from your paycheck "
        "(e.g., matching up to 4% of your salary)—an instant 100% return on matched dollars."
    ),
    "why": (
        "I ask about your goal, timeline, cash buffer, debt, and risk comfort because those five factors determine whether "
        "putting money into stocks is safe for you right now—or whether building cash or paying down debt comes first."
    ),
}


def _detect_user_question(message: str) -> Optional[str]:
    """Detect if the user is asking a clarifying question during onboarding."""
    text = message.strip().lower()
    is_q = "?" in text or any(
        text.startswith(p)
        for p in ("what is", "what does", "what's", "why do", "why are", "explain", "can you explain", "i don't understand", "not sure what")
    )
    if not is_q:
        return None
    if any(k in text for k in ("risk", "tolerance", "conservative", "aggressive", "moderate")):
        return CLARIFICATION_ANSWERS["risk"]
    if any(k in text for k in ("horizon", "timeline", "how many years")):
        return CLARIFICATION_ANSWERS["horizon"]
    if any(k in text for k in ("high-interest", "high interest", "apr", "debt", "mortgage")):
        return CLARIFICATION_ANSWERS["debt"]
    if any(k in text for k in ("emergency", "cash buffer", "rainy day")):
        return CLARIFICATION_ANSWERS["emergency"]
    if any(k in text for k in ("401k", "401(k)", "match")):
        return CLARIFICATION_ANSWERS["match"]
    if any(k in text for k in ("why", "need to know", "asking")):
        return CLARIFICATION_ANSWERS["why"]
    # Try curated concept KB for general terms like Roth IRA, expense ratio, etc.
    kb = lookup_financial_concept(text, allow_network=False)
    if kb.ok:
        d = kb.data
        return f"**{d['title']}:** {d.get('beginner_explanation') or d['definition']}"
    return CLARIFICATION_ANSWERS["why"]


def _extract_onboarding_fields(message: str, prof: UserProfile) -> Tuple[UserProfile, Optional[str]]:
    """Extract profile fields from conversational replies; return optional follow-up if vague."""
    updated = extract_profile_updates(message, prof)
    text = message.strip().lower()
    vague_followup: Optional[str] = None

    # Name detection ("my name is Alex", "I'm Alex", "call me Sam")
    name_m = re.search(r"\b(?:my name is|call me|i'?m)\s+([A-Z][a-z]{1,20})\b", message)
    if name_m and name_m.group(1).lower() not in {"saving", "looking", "trying", "investing", "retiring", "planning", "beginner", "moderate", "conservative", "aggressive"}:
        updated.name = name_m.group(1)

    # Goal detection
    goal_map = [
        (("retire", "retirement"), "retiring comfortably"),
        (("house", "home", "down payment"), "saving for a home down payment"),
        (("debt", "credit card", "pay off"), "paying off debt and starting to invest"),
        (("windfall", "inherit", "bonus"), "investing a lump-sum windfall"),
        (("wealth", "grow", "long-term", "long term", "college", "tuition"), "long-term wealth building"),
    ]
    for keywords, label in goal_map:
        if any(k in text for k in keywords):
            updated.goal = label
            break

    # Horizon: catch bare "10 years" / "25 yrs" / "in 3 years"
    if updated.horizon_years is None:
        yr_m = re.search(r"\b(\d{1,2})\s*(?:years?|yrs?)\b", text)
        if yr_m:
            h = int(yr_m.group(1))
            if 1 <= h <= 60:
                updated.horizon_years = h
                if h <= 5:
                    updated.liquidity_need_years = h
        elif any(v in text for v in ("soon", "few years", "shortly", "next year", "a while", "someday", "not sure")):
            vague_followup = (
                "Got it — could you narrow down that timeline a bit? Is it closer to **1–3 years** (short-term), "
                "**5–7 years** (medium-term), or **15+ years** (long-term)? That makes a big difference in how much stock risk makes sense."
            )

    # Monthly surplus / savings
    mo_m = re.search(r"\$(\d[\d,]*(?:\.\d+)?)\s*(?:/\s*mo|per\s+month|a\s+month|monthly)", text)
    if mo_m:
        updated.monthly_surplus_usd = float(mo_m.group(1).replace(",", ""))

    # Bare debt mentions ("some debt" without amount or APR)
    if updated.high_interest_debt_usd is None:
        if any(p in text for p in ("no debt", "zero debt", "debt free", "debt-free", "none")):
            updated.high_interest_debt_usd = 0.0
            updated.high_interest_debt_apr = 0.0
        elif "debt" in text and not re.search(r"\$\d", text):
            vague_followup = (
                "Thanks for mentioning debt — is any of it **high-interest debt** (above ~8% APR, like credit cards), "
                "and roughly how much? (Low-rate mortgages or student loans are treated differently.)"
            )

    # Bare emergency fund ("yes I have one" vs "none")
    if updated.emergency_fund_months is None:
        if re.search(r"\b(no|zero|don'?t have|none)\b.*emergency", text):
            updated.emergency_fund_months = 0.0
        elif re.search(r"\b(have|yes|solid|full)\b.*emergency", text):
            updated.emergency_fund_months = 4.0

    # Experience / reading level
    if any(k in text for k in ("beginner", "new to investing", "just starting", "plain english")):
        updated.experience_level = "beginner"
    elif any(k in text for k in ("intermediate", "some experience", "know the basics")):
        updated.experience_level = "intermediate"
    elif any(k in text for k in ("experienced", "advanced", "technical")):
        updated.experience_level = "experienced"

    # Risk tolerance from behavioral reaction
    if any(k in text for k in ("sell", "panic", "pull out", "safe", "protect principal", "can't stomach", "conservative")):
        updated.risk_tolerance = "conservative"
    elif any(k in text for k in ("buy more", "opportunity", "maximize", "aggressive", "30%", "40%")):
        updated.risk_tolerance = "growth" if "growth" in text else "aggressive"
    elif any(k in text for k in ("hold", "wait it out", "stay invested", "balanced", "moderate", "middle")):
        updated.risk_tolerance = "moderate"

    return updated, vague_followup


def _next_prompt_for_profile(prof: UserProfile) -> Tuple[str, str, List[str]]:
    """Return (step_name, agent_question, quick_reply_chips) for the next missing slot."""
    if prof.goal is None or prof.horizon_years is None:
        return (
            "goal_and_horizon",
            "What is your main financial goal (for example: long-term wealth, buying a home, or retiring), and roughly **how many years** until you'll need the money?",
            [
                "Long-term wealth building over 25 years",
                "Buying a home in 3 years",
                "Retiring in 5 years",
                "Why do you need my time horizon?",
            ],
        )
    if prof.emergency_fund_months is None or prof.high_interest_debt_usd is None:
        return (
            "finances",
            "Before looking at investments, two quick safety checks: do you have **3–6 months of expenses** in an emergency fund, and do you carry any **high-interest debt** (like credit cards above ~8% APR)? Also feel free to share roughly how much you're starting with.",
            [
                "I have 4 months emergency fund, no high-interest debt, and $15,000 to invest ($500/mo)",
                "I have 1 month emergency fund and $8,000 in credit card debt at 21% APR",
                "What counts as high-interest debt?",
                "What is an emergency fund?",
            ],
        )
    if prof.risk_tolerance is None:
        return (
            "risk",
            "Last question — **risk preference**: If your investments dropped **20%** during a rough year, would you most likely **sell to stop losses**, **hold steady and wait**, or **buy more while prices are lower**?",
            [
                "I'd hold steady and wait it out (Moderate)",
                "I'd buy more while prices are lower (Growth / Aggressive)",
                "I'd probably sell to protect my money (Conservative)",
                "What does risk tolerance mean?",
            ],
        )
    return ("done", "", [])


def get_initial_onboarding_greeting(session: OnboardingSession) -> Dict[str, Any]:
    step, q, chips = _next_prompt_for_profile(session.profile)
    session.step = step
    greeting = (
        "Hi! I'm **FinAdvisor** — let's build your personalized financial profile in 3 quick questions.\n\n"
        "You can answer in plain language, pick a quick reply below, **or ask me to explain any term** along the way.\n\n"
        f"**First:** {q}"
    )
    return {
        "ok": True,
        "reply": greeting,
        "step": step,
        "completed": False,
        "profile": session.profile.to_dict(),
        "quick_replies": chips,
        "suitability": None,
    }


def handle_onboarding_turn(message: str, session: OnboardingSession) -> Dict[str, Any]:
    """Process one conversational onboarding turn, supporting two-way clarification."""
    text = message.strip()
    session.history.append({"role": "user", "content": text})

    # 1. Check if the user is asking a clarifying question first
    clarification = _detect_user_question(text)
    if clarification:
        step, q, chips = _next_prompt_for_profile(session.profile)
        reply = f"{clarification}\n\n---\nWhenever you're ready: {q}" if q else clarification
        session.history.append({"role": "assistant", "content": reply})
        return {
            "ok": True,
            "reply": reply,
            "step": step,
            "completed": session.completed,
            "answered_clarification": True,
            "profile": session.profile.to_dict(),
            "quick_replies": chips,
            "suitability": None,
        }

    # 2. Extract fields and detect if agent needs to ask a follow-up clarification
    updated, vague_followup = _extract_onboarding_fields(text, session.profile)
    session.profile = updated

    if vague_followup:
        step, _, chips = _next_prompt_for_profile(session.profile)
        session.history.append({"role": "assistant", "content": vague_followup})
        return {
            "ok": True,
            "reply": vague_followup,
            "step": step,
            "completed": False,
            "asked_followup": True,
            "profile": session.profile.to_dict(),
            "quick_replies": chips,
            "suitability": None,
        }

    # 3. Advance to next missing slot or finish onboarding
    step, next_q, chips = _next_prompt_for_profile(session.profile)
    session.step = step

    if step != "done":
        ack_parts: List[str] = []
        if session.profile.goal:
            ack_parts.append(f"goal: **{session.profile.goal}**")
        if session.profile.horizon_years is not None:
            ack_parts.append(f"horizon: **{session.profile.horizon_years} yrs**")
        if session.profile.emergency_fund_months is not None:
            ack_parts.append(f"emergency fund: **{session.profile.emergency_fund_months:.0f} mos**")
        if session.profile.high_interest_debt_usd is not None:
            ack_parts.append(f"high-APR debt: **${session.profile.high_interest_debt_usd:,.0f}**")
        ack = f"Got it ({', '.join(ack_parts)}).\n\n" if ack_parts else ""
        reply = f"{ack}{next_q}"
        session.history.append({"role": "assistant", "content": reply})
        return {
            "ok": True,
            "reply": reply,
            "step": step,
            "completed": False,
            "profile": session.profile.to_dict(),
            "quick_replies": chips,
            "suitability": None,
        }

    # Completed! Fill sensible defaults if assets/surplus weren't mentioned
    if session.profile.investable_assets_usd is None:
        session.profile.investable_assets_usd = 10000.0
    if session.profile.monthly_surplus_usd is None:
        session.profile.monthly_surplus_usd = 300.0

    session.completed = True
    suit = assess_suitability(session.profile)
    eq = suit.equity_band_pct
    bd = suit.bond_cash_band_pct
    band_str = f"**{eq[0]}%–{eq[1]}% broadly diversified equities / {bd[0]}%–{bd[1]}% bonds & cash**" if eq and bd else "personalized priorities below"
    priorities_md = "\n".join(f"- {s}" for s in suit.priority_steps)
    reply = (
        f"Awesome — your personalized profile is ready!\n\n"
        f"**Summary:** Goal: *{session.profile.goal}* · Horizon: **{session.profile.horizon_years} yrs** · "
        f"Risk preference: **{session.profile.risk_tolerance}** · Emergency fund: **{session.profile.emergency_fund_months:.0f} mos** · "
        f"High-APR debt: **${session.profile.high_interest_debt_usd:,.0f}**.\n\n"
        f"**Illustrative Target Mix:** {band_str}\n\n"
        f"**Top Priorities:**\n{priorities_md}\n\n"
        "You can jump straight into **Advisor Chat** or open your synced **Portfolio Simulator** below—or ask me any follow-up question right here!"
    )
    session.history.append({"role": "assistant", "content": reply})
    return {
        "ok": True,
        "reply": reply,
        "step": "done",
        "completed": True,
        "profile": copy.deepcopy(session.profile).to_dict(),
        "quick_replies": [
            "Why does my time horizon change the equity percentage?",
            "What is an expense ratio?",
        ],
        "suitability": {
            "equity_band_pct": suit.equity_band_pct,
            "bond_cash_band_pct": suit.bond_cash_band_pct,
            "priority_steps": suit.priority_steps,
            "reasoning_points": suit.reasoning_points,
        },
    }
