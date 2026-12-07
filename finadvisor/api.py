"""Lightweight JSON HTTP API for FinAdvisor."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, urlparse

from finadvisor.agent import FinAdvisorAgent
from finadvisor.models import ConversationState, UserProfile
from finadvisor.onboarding import OnboardingSession, get_initial_onboarding_greeting, handle_onboarding_turn
from finadvisor.policy import assess_suitability
from finadvisor.profiles import FICTIONAL_PROFILES, get_profile
from finadvisor.tools.calculator import answer_simulation_followup, simulate_portfolio_paths
from finadvisor.tools.concepts import get_glossary_entries
from finadvisor.tools.market_data import get_market_candles
from finadvisor.tools.market_news import search_market_news
from finadvisor.tools.spending import analyze_spending, answer_spending_followup


SESSIONS: Dict[str, ConversationState] = {}
CUSTOM_PROFILES: Dict[str, UserProfile] = {}
ONBOARDING_SESSIONS: Dict[str, OnboardingSession] = {}
STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"


def make_handler(agent: FinAdvisorAgent):
    class FinAdvisorHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload, indent=2).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_html(self, code: int, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", "/index.html"):
                if STATIC_INDEX.exists():
                    self._send_html(200, STATIC_INDEX.read_text(encoding="utf-8"))
                else:
                    self._send_json(404, {"error": "UI index.html not found"})
                return
            if path == "/health":
                self._send_json(200, {"status": "ok", "backend": agent.backend.mode_name})
                return
            if path == "/profiles":
                merged = {k: v.to_dict() for k, v in FICTIONAL_PROFILES.items()}
                for k, v in CUSTOM_PROFILES.items():
                    merged[k] = v.to_dict()
                self._send_json(200, {"profiles": merged})
                return
            if path == "/api/candles":
                qs = parse_qs(parsed.query)
                symbol = (qs.get("symbol") or ["SPY"])[0]
                try:
                    days = int((qs.get("days") or ["60"])[0])
                except ValueError:
                    days = 60
                res = get_market_candles(
                    symbol=symbol,
                    days=days,
                    allow_network=agent.registry.allow_network,
                )
                self._send_json(200 if res.ok else 404, res.to_dict())
                return
            if path == "/api/news":
                qs = parse_qs(parsed.query)
                query = (qs.get("q") or ["stock market investing"])[0]
                try:
                    limit = int((qs.get("limit") or ["6"])[0])
                except ValueError:
                    limit = 6
                res = search_market_news(
                    query=query,
                    limit=limit,
                    allow_network=agent.registry.allow_network,
                )
                self._send_json(200 if res.ok else 404, res.to_dict())
                return
            if path == "/api/glossary":
                self._send_json(200, {"entries": get_glossary_entries()})
                return
            if path == "/api/spending":
                qs = parse_qs(parsed.query)
                profile_id = (qs.get("profile_id") or ["maya_19_student"])[0]
                res = analyze_spending(profile_id=profile_id)
                self._send_json(200, res.to_dict())
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            if path not in (
                "/chat",
                "/api/simulate",
                "/api/simulate_qa",
                "/api/spending",
                "/api/spending_qa",
                "/api/profiles/custom",
                "/api/onboarding/turn",
            ):
                self._send_json(404, {"error": "Not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                body = json.loads(raw)
            except ValueError:
                self._send_json(400, {"error": "Invalid JSON body"})
                return

            if path == "/api/onboarding/turn":
                sid = str(body.get("session_id") or "ob-default")
                if body.get("reset") or sid not in ONBOARDING_SESSIONS:
                    ONBOARDING_SESSIONS[sid] = OnboardingSession()
                ob_session = ONBOARDING_SESSIONS[sid]
                msg = str(body.get("message") or "").strip()
                if not msg:
                    self._send_json(200, get_initial_onboarding_greeting(ob_session))
                    return
                res = handle_onboarding_turn(msg, ob_session)
                if res.get("completed"):
                    import copy

                    CUSTOM_PROFILES["custom_user"] = copy.deepcopy(ob_session.profile)
                self._send_json(200, res)
                return

            if path == "/api/profiles/custom":
                try:
                    pid = str(body.get("profile_id") or "custom_user").strip()
                    horizon_raw = body.get("horizon_years")
                    horizon_val = int(horizon_raw) if horizon_raw not in (None, "") else 10
                    debt_usd = float(body.get("high_interest_debt_usd") or 0.0)
                    debt_apr = float(body.get("high_interest_debt_apr") or (20.0 if debt_usd > 0 else 0.0))
                    prof = UserProfile(
                        profile_id=pid,
                        name=str(body.get("name") or "You").strip()[:40],
                        age=int(body["age"]) if body.get("age") not in (None, "") else None,
                        horizon_years=horizon_val,
                        liquidity_need_years=horizon_val if horizon_val <= 5 else None,
                        annual_income_usd=float(body["annual_income_usd"]) if body.get("annual_income_usd") not in (None, "") else None,
                        monthly_surplus_usd=float(body.get("monthly_surplus_usd") or 300.0),
                        investable_assets_usd=float(body.get("investable_assets_usd") or 5000.0),
                        emergency_fund_months=float(body.get("emergency_fund_months") if body.get("emergency_fund_months") is not None else 3.0),
                        high_interest_debt_usd=debt_usd,
                        high_interest_debt_apr=debt_apr,
                        employer_401k_match=str(body.get("employer_401k_match") or "none"),
                        risk_tolerance=str(body.get("risk_tolerance") or "moderate").lower(),
                        experience_level=str(body.get("experience_level") or "beginner").lower(),
                        goal=str(body.get("goal") or "long-term wealth building"),
                    )
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": f"Invalid profile fields: {exc}"})
                    return
                CUSTOM_PROFILES[pid] = prof
                suit = assess_suitability(prof)
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "profile": prof.to_dict(),
                        "suitability": {
                            "equity_band_pct": suit.equity_band_pct,
                            "bond_cash_band_pct": suit.bond_cash_band_pct,
                            "priority_steps": suit.priority_steps,
                            "reasoning_points": suit.reasoning_points,
                        },
                    },
                )
                return

            if path == "/api/spending":
                res = analyze_spending(
                    profile_id=body.get("profile_id"),
                    custom_transactions=body.get("transactions"),
                    custom_income_usd=body.get("monthly_income_usd"),
                )
                self._send_json(200, res.to_dict())
                return

            if path == "/api/spending_qa":
                question = str(body.get("question", "")).strip()
                if not question:
                    self._send_json(400, {"error": "Field 'question' is required"})
                    return
                res = answer_spending_followup(
                    question=question,
                    profile_id=body.get("profile_id"),
                    custom_transactions=body.get("transactions"),
                    custom_income_usd=body.get("monthly_income_usd"),
                )
                self._send_json(200, res.to_dict())
                return

            if path == "/api/simulate_qa":
                question = str(body.get("question", "")).strip()
                baseline = body.get("baseline") or {}
                if not question:
                    self._send_json(400, {"error": "Field 'question' is required"})
                    return
                try:
                    qa = answer_simulation_followup(question=question, baseline_params=baseline)
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": f"Invalid simulation follow-up: {exc}"})
                    return
                self._send_json(200, qa.to_dict())
                return

            if path == "/api/simulate":
                try:
                    sim = simulate_portfolio_paths(
                        initial_amount_usd=float(body.get("initial_amount_usd", 10000.0)),
                        monthly_contribution_usd=float(body.get("monthly_contribution_usd", 300.0)),
                        years=int(body.get("years", 20)),
                        equity_pct=float(body.get("equity_pct", 80.0)),
                        expense_ratio_pct=float(body.get("expense_ratio_pct", 0.05)),
                        inflation_pct=float(body.get("inflation_pct", 2.5)),
                        annual_withdrawal_usd=float(body.get("annual_withdrawal_usd", 0.0)),
                        equity_return_pct=float(body.get("equity_return_pct", 8.0)),
                        equity_vol_pct=float(body.get("equity_vol_pct", 16.0)),
                        bond_return_pct=float(body.get("bond_return_pct", 4.0)),
                        bond_vol_pct=float(body.get("bond_vol_pct", 5.0)),
                        correlation=float(body.get("correlation", 0.15)),
                        num_paths=int(body.get("num_paths", 200)),
                    )
                except (TypeError, ValueError) as exc:
                    self._send_json(400, {"error": f"Invalid simulation parameters: {exc}"})
                    return
                self._send_json(200, sim.to_dict())
                return

            message = str(body.get("message", "")).strip()
            if not message:
                self._send_json(400, {"error": "Field 'message' is required"})
                return

            session_id = str(body.get("session_id", "default"))
            if session_id not in SESSIONS:
                profile_id = body.get("profile_id")
                if profile_id and profile_id in CUSTOM_PROFILES:
                    import copy

                    SESSIONS[session_id] = ConversationState(profile=copy.deepcopy(CUSTOM_PROFILES[profile_id]))
                elif profile_id and profile_id in FICTIONAL_PROFILES:
                    SESSIONS[session_id] = ConversationState(profile=get_profile(profile_id))
                else:
                    SESSIONS[session_id] = ConversationState()

            resp = agent.handle_turn(message, state=SESSIONS[session_id])
            self._send_json(200, resp.to_dict())

        def log_message(self, format: str, *args: Any) -> None:
            return

    return FinAdvisorHandler


def serve(host: str = "127.0.0.1", port: int = 8080, *, allow_network: bool = True) -> None:
    agent = FinAdvisorAgent(allow_network=allow_network)
    server = ThreadingHTTPServer((host, port), make_handler(agent))
    print(f"FinAdvisor API listening on http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run FinAdvisor HTTP API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    serve(host=args.host, port=args.port, allow_network=not args.offline)
