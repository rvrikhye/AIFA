"""Lightweight JSON HTTP API for FinAdvisor."""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, urlparse

from finadvisor.agent import FinAdvisorAgent
from finadvisor.models import ConversationState
from finadvisor.profiles import FICTIONAL_PROFILES, get_profile
from finadvisor.tools.calculator import answer_simulation_followup, simulate_portfolio_paths
from finadvisor.tools.concepts import get_glossary_entries
from finadvisor.tools.market_data import get_market_candles
from finadvisor.tools.market_news import search_market_news
from finadvisor.tools.spending import analyze_spending, answer_spending_followup


SESSIONS: Dict[str, ConversationState] = {}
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
                self._send_json(
                    200,
                    {"profiles": {k: v.to_dict() for k, v in FICTIONAL_PROFILES.items()}},
                )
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
            if path not in ("/chat", "/api/simulate", "/api/simulate_qa", "/api/spending", "/api/spending_qa"):
                self._send_json(404, {"error": "Not found"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                body = json.loads(raw)
            except ValueError:
                self._send_json(400, {"error": "Invalid JSON body"})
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
                if profile_id and profile_id in FICTIONAL_PROFILES:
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
