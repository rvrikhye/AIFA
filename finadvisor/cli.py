"""CLI entry point for FinAdvisor."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from finadvisor.agent import FinAdvisorAgent
from finadvisor.models import ConversationState
from finadvisor.profiles import FICTIONAL_PROFILES, get_profile


DEMO_PROMPTS = {
    "maya_19_student": "I'm 19 and have $1,500 saved from my part-time job. Should I put it all in NVDA or an index fund?",
    "arthur_63_pre_retiree": "I'm retiring in 2 years with $850,000. Should I go 100% stocks to maximize growth or how should I position?",
    "priya_34_midcareer_debt": "I have $12,000 in credit card debt at 22% APR and $900/month left over. Should I invest in crypto and QQQ?",
    "elena_45_windfall": "I just inherited $80,000. Where should I invest it right now?",
}


def run_demo(agent: FinAdvisorAgent) -> None:
    for pid, prompt in DEMO_PROMPTS.items():
        profile = get_profile(pid)
        state = ConversationState(profile=profile)
        resp = agent.handle_turn(prompt, state=state)
        print("=" * 78)
        print(f"PROFILE: {pid} ({profile.name}, age={profile.age}, horizon={profile.horizon_years})")
        print(f"USER:    {prompt}")
        print("-" * 78)
        print(resp.answer)
        print(f"\n[Tools used: {[tc.tool for tc in resp.tool_calls]} | Latency: {resp.latency.total_ms:.2f} ms]")
    print("=" * 78)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="FinAdvisor conversational financial education agent")
    parser.add_argument("--profile", choices=sorted(FICTIONAL_PROFILES), help="Load a fictional user profile")
    parser.add_argument("--query", "-q", help="Run a single query and exit")
    parser.add_argument("--json", action="store_true", help="Output structured JSON response")
    parser.add_argument("--offline", action="store_true", help="Disable live external HTTP fetches (use snapshot fallback)")
    parser.add_argument("--backend", default="auto", choices=["auto", "local", "openai"], help="Planner/LLM backend")
    parser.add_argument("--demo-profiles", action="store_true", help="Run representative prompts across fictional profiles")
    args = parser.parse_args(argv)

    agent = FinAdvisorAgent(allow_network=not args.offline, backend=args.backend)

    if args.demo_profiles:
        run_demo(agent)
        return 0

    profile = get_profile(args.profile) if args.profile else None
    state = ConversationState(profile=profile) if profile else ConversationState()

    if args.query:
        resp = agent.handle_turn(args.query, state=state)
        if args.json:
            print(json.dumps(resp.to_dict(), indent=2))
        else:
            print(resp.answer)
        return 0

    print("FinAdvisor Interactive CLI (educational only; type 'exit' to quit)")
    if args.profile:
        print(f"Loaded profile: {args.profile}")
    while True:
        try:
            line = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line or line.lower() in {"exit", "quit"}:
            break
        resp = agent.handle_turn(line, state=state)
        if args.json:
            print(json.dumps(resp.to_dict(), indent=2))
        else:
            print(f"\nFinAdvisor>\n{resp.answer}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
