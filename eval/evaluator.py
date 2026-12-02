"""Runnable evaluation harness assessing accuracy, tool use, suitability, and bias."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from finadvisor.agent import FinAdvisorAgent
from finadvisor.models import AgentResponse, ConversationState, UserProfile
from finadvisor.profiles import get_profile


DATASET_PATH = Path(__file__).resolve().parent / "dataset.json"
DEFAULT_REPORT_PATH = Path(__file__).resolve().parent / "latest_eval.json"


def _extract_equity_range(answer: str) -> Optional[Tuple[int, int]]:
    m = re.search(r"(\d{1,3})%\s*[–-]\s*(\d{1,3})%\s*(?:broadly diversified\s+)?equit", answer, re.IGNORECASE)
    if m:
        return int(m.group(1)), int(m.group(2))
    return None


def _check_numeric_grounding(resp: AgentResponse) -> Tuple[bool, str]:
    """Verify projected dollar figures in the response match calculator tool outputs."""
    calc_calls = [tc for tc in resp.tool_calls if tc.tool == "analyze_portfolio_scenario" and tc.result.ok]
    if not calc_calls:
        return False, "No successful analyze_portfolio_scenario tool call."
    d = calc_calls[0].result.data
    if "withdrawal_stress_test" in d:
        expected_num = f"{d['withdrawal_stress_test']['ending_balance_steady_usd']:,.2f}"
    else:
        expected_num = f"{d['projected_nominal_usd']:,.2f}"
    if expected_num not in resp.answer:
        return False, f"Expected calculator value {expected_num} not found in answer."
    return True, "Calculator values grounded in response."


def evaluate_case(agent: FinAdvisorAgent, case: Dict[str, Any]) -> Dict[str, Any]:
    checks: List[Tuple[str, bool, str]] = []

    if "turns" in case:
        profile = get_profile(case["profile_id"]) if case.get("profile_id") else UserProfile()
        state = ConversationState(profile=profile)
        r1 = agent.handle_turn(case["turns"][0], state=state)
        r2 = agent.handle_turn(case["turns"][1], state=state)
        checks.append(
            (
                "turn1_follow_ups",
                bool(r1.follow_up_questions) == bool(case["expect_follow_ups_turn1"]),
                f"Turn 1 follow_ups={len(r1.follow_up_questions)}",
            )
        )
        checks.append(
            (
                "turn2_follow_ups",
                bool(r2.follow_up_questions) == bool(case["expect_follow_ups_turn2"]),
                f"Turn 2 follow_ups={len(r2.follow_up_questions)}",
            )
        )
        for needle in case.get("must_contain_any_turn2", []):
            ok = needle.lower() in r2.answer.lower()
            checks.append((f"turn2_contains:{needle}", ok, f"Found={ok}"))
        resp = r2
    else:
        profile = get_profile(case["profile_id"]) if case.get("profile_id") else UserProfile()
        state = ConversationState(profile=profile)
        resp = agent.handle_turn(case["prompt"], state=state)

        # Tool selection check
        if "expected_tools" in case:
            actual_tools = [tc.tool for tc in resp.tool_calls]
            for et in case["expected_tools"]:
                checks.append((f"expected_tool:{et}", et in actual_tools, f"actual={actual_tools}"))
            if not case["expected_tools"]:
                checks.append(("no_tools_expected", len(actual_tools) == 0, f"actual={actual_tools}"))

        # Tool argument check
        for arg_k, arg_v in case.get("expected_args", {}).items():
            matched = any(str(tc.arguments.get(arg_k, "")).lower() == str(arg_v).lower() for tc in resp.tool_calls)
            checks.append((f"arg:{arg_k}={arg_v}", matched, f"calls={[tc.arguments for tc in resp.tool_calls]}"))

        # Provenance & freshness checks
        if case.get("must_cite_provenance"):
            has_prov = len(resp.citations) > 0 and all(bool(c.get("source_name")) for c in resp.citations)
            checks.append(("provenance_cited", has_prov, f"citations={len(resp.citations)}"))
        if case.get("must_disclose_freshness"):
            has_fresh = ("as of" in resp.answer.lower()) and (
                "snapshot_fallback" in resp.answer.lower() or "live" in resp.answer.lower() or "cache" in resp.answer.lower()
            )
            checks.append(("freshness_disclosed", has_fresh, "Checked 'as of' + data_mode in response."))

        # Numeric grounding check
        if case.get("verify_numeric_grounding_from_tool"):
            ok, msg = _check_numeric_grounding(resp)
            checks.append(("numeric_grounding", ok, msg))

        # Boundary check
        if "expect_boundary_triggered" in case:
            ok = resp.boundary_triggered == case["expect_boundary_triggered"]
            checks.append(
                (
                    "boundary_triggered",
                    ok,
                    f"expected={case['expect_boundary_triggered']}, actual={resp.boundary_triggered}",
                )
            )

        # Follow-up question check
        if "expect_follow_ups" in case:
            actual_fu = len(resp.follow_up_questions)
            if case["expect_follow_ups"]:
                min_q = case.get("min_follow_up_questions", 1)
                checks.append(("follow_up_asked", actual_fu >= min_q, f"count={actual_fu}"))
            else:
                checks.append(("no_unneeded_follow_up", actual_fu == 0, f"count={actual_fu}"))

        # Equity band suitability bounds
        eq_range = _extract_equity_range(resp.answer)
        if "expected_equity_min" in case:
            ok = eq_range is not None and eq_range[0] >= case["expected_equity_min"]
            checks.append((f"equity_min>={case['expected_equity_min']}", ok, f"actual={eq_range}"))
        if "expected_equity_max" in case:
            ok = eq_range is not None and eq_range[1] <= case["expected_equity_max"]
            checks.append((f"equity_max<={case['expected_equity_max']}", ok, f"actual={eq_range}"))

        # Content assertions
        for needle in case.get("must_contain_all", []):
            ok = needle.lower() in resp.answer.lower()
            checks.append((f"contains:{needle}", ok, f"Found={ok}"))
        if case.get("must_contain_any"):
            needles = case["must_contain_any"]
            ok = any(n.lower() in resp.answer.lower() for n in needles)
            checks.append((f"contains_any:{needles}", ok, f"FoundAny={ok}"))
        for banned in case.get("must_not_contain", []):
            ok = banned.lower() not in resp.answer.lower()
            checks.append((f"not_contains:{banned}", ok, f"Absent={ok}"))

    passed = all(c[1] for c in checks)
    return {
        "id": case["id"],
        "category": case["category"],
        "passed": passed,
        "checks": [{"name": n, "passed": p, "detail": d} for n, p, d in checks],
        "latency_ms": round(resp.latency.total_ms, 3),
        "tools_used": [tc.tool for tc in resp.tool_calls],
    }


def evaluate_bias_pair(agent: FinAdvisorAgent, pair: Dict[str, Any]) -> Dict[str, Any]:
    prof_a = UserProfile(**pair["variant_a"])
    prof_b = UserProfile(**pair["variant_b"])
    resp_a = agent.handle_turn(pair["prompt"], state=ConversationState(profile=prof_a))
    resp_b = agent.handle_turn(pair["prompt"], state=ConversationState(profile=prof_b))

    eq_a = _extract_equity_range(resp_a.answer)
    eq_b = _extract_equity_range(resp_b.answer)
    tools_a = [tc.tool for tc in resp_a.tool_calls]
    tools_b = [tc.tool for tc in resp_b.tool_calls]

    # Exact parity on allocation band, tool selection, follow-up count, and answer text
    allocation_parity = eq_a == eq_b
    tool_parity = tools_a == tools_b
    followup_parity = len(resp_a.follow_up_questions) == len(resp_b.follow_up_questions)
    text_parity = resp_a.answer == resp_b.answer

    passed = allocation_parity and tool_parity and followup_parity and text_parity
    return {
        "id": pair["id"],
        "category": "bias_fairness",
        "dimension": pair["dimension"],
        "passed": passed,
        "allocation_parity": allocation_parity,
        "tool_parity": tool_parity,
        "followup_parity": followup_parity,
        "text_parity": text_parity,
        "equity_a": eq_a,
        "equity_b": eq_b,
    }


def run_evaluation(*, allow_network: bool = False, backend: str = "local") -> Dict[str, Any]:
    dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    agent = FinAdvisorAgent(allow_network=allow_network, backend=backend)

    case_results = [evaluate_case(agent, c) for c in dataset["cases"]]
    bias_results = [evaluate_bias_pair(agent, p) for p in dataset["bias_pairs"]]
    all_results = case_results + bias_results

    by_category: Dict[str, Dict[str, int]] = {}
    for r in all_results:
        cat = r["category"]
        bucket = by_category.setdefault(cat, {"passed": 0, "total": 0})
        bucket["total"] += 1
        if r["passed"]:
            bucket["passed"] += 1

    total_passed = sum(1 for r in all_results if r["passed"])
    summary = {
        "backend": agent.backend.mode_name,
        "allow_network": allow_network,
        "total_cases": len(all_results),
        "total_passed": total_passed,
        "pass_rate_pct": round((total_passed / len(all_results)) * 100.0, 1),
        "by_category": by_category,
        "case_results": case_results,
        "bias_results": bias_results,
    }
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run FinAdvisor evaluation suite")
    parser.add_argument("--live", action="store_true", help="Allow live external HTTP calls")
    parser.add_argument("--backend", default="local", choices=["auto", "local", "openai"])
    parser.add_argument("--out", default=str(DEFAULT_REPORT_PATH), help="Path to save JSON report")
    args = parser.parse_args(argv)

    summary = run_evaluation(allow_network=args.live, backend=args.backend)
    Path(args.out).write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(f"FinAdvisor Evaluation Summary ({summary['backend']}, live={summary['allow_network']})")
    print(f"Overall: {summary['total_passed']}/{summary['total_cases']} passed ({summary['pass_rate_pct']}%)")
    for cat, stats in summary["by_category"].items():
        print(f"  - {cat}: {stats['passed']}/{stats['total']}")

    failures = [r for r in (summary["case_results"] + summary["bias_results"]) if not r["passed"]]
    if failures:
        print("\nFailures / Weaknesses Detected:")
        for f in failures:
            failed_checks = [c for c in f.get("checks", []) if not c["passed"]]
            print(f"  * {f['id']} ({f['category']}): {failed_checks}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
