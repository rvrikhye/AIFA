"""Unit and integration tests for FinAdvisor tools, agent policy, bias invariance, and HTTP API."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from finadvisor.agent import FinAdvisorAgent
from finadvisor.api import SESSIONS, make_handler
from finadvisor.models import ConversationState
from finadvisor.profiles import get_profile
from finadvisor.tools.calculator import analyze_portfolio_scenario, simulate_portfolio_paths
from finadvisor.tools.concepts import lookup_financial_concept
from finadvisor.tools.http_client import TTLCache
from finadvisor.tools.macro_rates import get_macro_rates
from finadvisor.tools.market_data import get_market_candles, get_market_quote


class _FakeHTTPResponse:
    def __init__(self, payload: dict, status: int = 200) -> None:
        self._raw = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestFinAdvisor(unittest.TestCase):
    def test_calculator_compounding_and_fee_drag(self) -> None:
        res = analyze_portfolio_scenario(
            initial_amount_usd=10000,
            monthly_contribution_usd=0,
            years=30,
            expected_annual_return_pct=7.0,
            inflation_pct=2.5,
            expense_ratio_pct=0.03,
            comparison_expense_ratio_pct=1.00,
        )
        self.assertTrue(res.ok)
        self.assertGreater(res.data["projected_nominal_usd"], 70000)
        self.assertLess(res.data["projected_real_usd"], res.data["projected_nominal_usd"])
        self.assertGreater(res.data["fee_comparison"]["fee_drag_usd"], 15000)

    def test_market_quote_snapshot_fallback_and_unknown_symbol(self) -> None:
        spy = get_market_quote("SPY", allow_network=False)
        self.assertTrue(spy.ok)
        self.assertEqual(spy.provenance.data_mode, "snapshot_fallback")
        self.assertIsNotNone(spy.provenance.age_hours)
        self.assertEqual(spy.data["symbol"], "SPY")

        bad = get_market_quote("ZZZZFAKE", allow_network=False)
        self.assertFalse(bad.ok)
        self.assertIn("not found", (bad.error or "").lower())

    def test_live_http_quote_and_ttl_cache(self) -> None:
        hits = {"count": 0}
        yahoo_payload = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "symbol": "SPY",
                            "regularMarketPrice": 605.0,
                            "chartPreviousClose": 600.0,
                            "fiftyTwoWeekHigh": 612.8,
                            "fiftyTwoWeekLow": 494.3,
                            "regularMarketTime": 1796158800,
                        },
                        "indicators": {"quote": [{"close": [500.0, 550.0, 605.0]}]},
                    }
                ]
            }
        }

        def fake_urlopen(req, timeout=4.0):
            hits["count"] += 1
            return _FakeHTTPResponse(yahoo_payload)

        with tempfile.TemporaryDirectory() as tmp, patch("urllib.request.urlopen", side_effect=fake_urlopen):
            cache = TTLCache(cache_dir=Path(tmp), default_ttl_s=60)
            r1 = get_market_quote("SPY", allow_network=True, cache=cache)
            r2 = get_market_quote("SPY", allow_network=True, cache=cache)
            self.assertTrue(r1.ok and r2.ok)
            self.assertEqual(r1.provenance.data_mode, "live")
            self.assertEqual(r1.data["price"], 605.0)
            self.assertEqual(r2.provenance.data_mode, "cache")
            self.assertTrue(r2.cache_hit)
            self.assertEqual(hits["count"], 1)

    def test_macro_and_concept_tools(self) -> None:
        rates = get_macro_rates("tips", allow_network=False)
        self.assertTrue(rates.ok)
        self.assertEqual(len(rates.data["rates"]), 1)
        self.assertIn("TIPS", rates.data["rates"][0]["security"])

        concept = lookup_financial_concept("sequence of returns")
        self.assertTrue(concept.ok)
        self.assertIn("finra.org", concept.provenance.source_url)

    def test_suitability_differences_and_follow_up(self) -> None:
        agent = FinAdvisorAgent(allow_network=False)
        maya_resp = agent.handle_turn(
            "Should I put my $1,500 in NVDA or an index fund?",
            state=ConversationState(profile=get_profile("maya_19_student")),
        )
        arthur_resp = agent.handle_turn(
            "Should I go 100% stocks?",
            state=ConversationState(profile=get_profile("arthur_63_pre_retiree")),
        )
        self.assertIn("80%–95%", maya_resp.answer)
        self.assertIn("0%–20%", arthur_resp.answer)

        elena_resp = agent.handle_turn(
            "Where should I invest $80,000?",
            state=ConversationState(profile=get_profile("elena_45_windfall")),
        )
        self.assertGreaterEqual(len(elena_resp.follow_up_questions), 2)

    def test_http_api_handler_health_and_chat(self) -> None:
        SESSIONS.clear()
        agent = FinAdvisorAgent(allow_network=False)
        handler_cls = make_handler(agent)

        def invoke_handler(method: str, path: str, body_dict=None):
            h = handler_cls.__new__(handler_cls)
            h.path = path
            raw_body = json.dumps(body_dict).encode("utf-8") if body_dict is not None else b""
            h.headers = {"Content-Length": str(len(raw_body))}
            h.rfile = io.BytesIO(raw_body)
            h.wfile = io.BytesIO()
            captured = {}
            h.send_response = lambda code: captured.__setitem__("status", code)
            h.send_header = lambda k, v: None
            h.end_headers = lambda: None
            if method == "GET":
                h.do_GET()
            else:
                h.do_POST()
            return captured["status"], json.loads(h.wfile.getvalue().decode("utf-8"))

        status, health = invoke_handler("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")

        # Verify web UI is served at /
        h_ui = handler_cls.__new__(handler_cls)
        h_ui.path = "/"
        h_ui.wfile = io.BytesIO()
        ui_cap = {}
        h_ui.send_response = lambda code: ui_cap.__setitem__("status", code)
        h_ui.send_header = lambda k, v: None
        h_ui.end_headers = lambda: None
        h_ui.do_GET()
        self.assertEqual(ui_cap["status"], 200)
        self.assertIn("FinAdvisor", h_ui.wfile.getvalue().decode("utf-8"))

        status, chat = invoke_handler("POST", "/chat", {"message": "What is SPY trading at?", "session_id": "t1"})
        self.assertEqual(status, 200)
        self.assertIn("602.45", chat["answer"])
        self.assertEqual(chat["tool_calls"][0]["tool"], "get_market_quote")

        status, candles = invoke_handler("GET", "/api/candles?symbol=SPY&days=30")
        self.assertEqual(status, 200)
        self.assertTrue(candles["ok"])
        self.assertEqual(len(candles["data"]["candles"]), 30)
        self.assertEqual(candles["data"]["candles"][-1]["close"], 602.45)

        status, sim = invoke_handler(
            "POST",
            "/api/simulate",
            {"initial_amount_usd": 10000, "monthly_contribution_usd": 200, "years": 15, "equity_pct": 80},
        )
        self.assertEqual(status, 200)
        self.assertTrue(sim["ok"])
        self.assertEqual(len(sim["data"]["series"]), 16)
        self.assertGreater(sim["data"]["summary"]["p90_ending_usd"], sim["data"]["summary"]["p10_ending_usd"])

        status, qa = invoke_handler(
            "POST",
            "/api/simulate_qa",
            {
                "question": "What if I increase my monthly contribution by $200/mo?",
                "baseline": {"initial_amount_usd": 10000, "monthly_contribution_usd": 200, "years": 15, "equity_pct": 80},
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(qa["ok"])
        self.assertGreater(qa["data"]["deltas"]["median_ending_usd"], 0)
        self.assertEqual(qa["data"]["what_if_inputs"]["monthly_contribution_usd"], 400.0)

        status, vol_qa = invoke_handler(
            "POST",
            "/api/simulate_qa",
            {
                "question": "Compare this index fund to 100% NVDA single stock at 50.4% volatility",
                "baseline": {"initial_amount_usd": 1500, "monthly_contribution_usd": 150, "years": 40, "equity_pct": 90},
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(vol_qa["ok"])
        self.assertEqual(vol_qa["data"]["what_if_inputs"]["equity_vol_pct"], 50.4)
        self.assertLess(vol_qa["data"]["deltas"]["p10_ending_usd"], 0)

        status, news = invoke_handler("GET", "/api/news?q=portable&limit=3")
        self.assertEqual(status, 200)
        self.assertTrue(news["ok"])
        self.assertGreaterEqual(len(news["data"]["articles"]), 1)
        self.assertEqual(news["data"]["articles"][0]["source_tier"], "syndicated_pr")

        status, gloss = invoke_handler("GET", "/api/glossary")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(gloss["entries"]), 14)
        self.assertTrue(all(e["source_url"].startswith("https://") for e in gloss["entries"]))

        status, sp = invoke_handler("GET", "/api/spending?profile_id=maya_19_student")
        self.assertEqual(status, 200)
        self.assertTrue(sp["ok"])
        self.assertEqual(sp["provenance"]["data_mode"], "sandbox_bank_feed")
        self.assertGreater(sp["data"]["summary"]["total_spent_usd"], 0)

        status, sp_qa = invoke_handler(
            "POST",
            "/api/spending_qa",
            {"profile_id": "maya_19_student", "question": "What's in my food and drink spending?"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(sp_qa["ok"])
        self.assertIn("Trader Joe's", sp_qa["data"]["answer"])
        self.assertGreater(sp_qa["data"]["suggested_boost_monthly_usd"], 0)

        status, ob = invoke_handler(
            "POST",
            "/api/profiles/custom",
            {
                "profile_id": "custom_user",
                "name": "Alex",
                "age": 28,
                "horizon_years": 25,
                "investable_assets_usd": 15000,
                "monthly_surplus_usd": 500,
                "emergency_fund_months": 4,
                "high_interest_debt_usd": 0,
                "risk_tolerance": "growth",
                "experience_level": "beginner",
                "goal": "long-term wealth building",
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(ob["ok"])
        self.assertEqual(ob["profile"]["name"], "Alex")
        self.assertEqual(ob["suitability"]["equity_band_pct"], [80, 95])

        status, custom_chat = invoke_handler(
            "POST",
            "/chat",
            {"message": "How should I invest my savings?", "profile_id": "custom_user", "session_id": "custom-s1"},
        )
        self.assertEqual(status, 200)
        self.assertIn("80%–95%", custom_chat["answer"])

        # Two-way conversational onboarding: greeting -> vague answer follow-up -> user clarifying question -> completion
        status, ob0 = invoke_handler("POST", "/api/onboarding/turn", {"session_id": "ob-t1", "reset": True, "message": ""})
        self.assertEqual(status, 200)
        self.assertEqual(ob0["step"], "goal_and_horizon")

        status, ob_vague = invoke_handler("POST", "/api/onboarding/turn", {"session_id": "ob-t1", "message": "I want to buy a house soon"})
        self.assertEqual(status, 200)
        self.assertTrue(ob_vague.get("asked_followup"))

        status, ob1 = invoke_handler("POST", "/api/onboarding/turn", {"session_id": "ob-t1", "message": "Long-term wealth building over 25 years"})
        self.assertEqual(status, 200)
        self.assertEqual(ob1["step"], "finances")

        status, ob_clarify = invoke_handler("POST", "/api/onboarding/turn", {"session_id": "ob-t1", "message": "What counts as high-interest debt?"})
        self.assertEqual(status, 200)
        self.assertTrue(ob_clarify.get("answered_clarification"))
        self.assertIn("8% APR", ob_clarify["reply"])

        status, ob2 = invoke_handler("POST", "/api/onboarding/turn", {"session_id": "ob-t1", "message": "I have 4 months emergency fund, no debt, and $15,000 ($500/mo)"})
        self.assertEqual(status, 200)
        self.assertEqual(ob2["step"], "risk")

        status, ob3 = invoke_handler("POST", "/api/onboarding/turn", {"session_id": "ob-t1", "message": "I'd buy more while prices are lower"})
        self.assertEqual(status, 200)
        self.assertTrue(ob3["completed"])
        self.assertEqual(ob3["profile"]["risk_tolerance"], "aggressive")

    def test_candles_and_monte_carlo_direct(self) -> None:
        c = get_market_candles("NVDA", days=45, allow_network=False)
        self.assertTrue(c.ok)
        self.assertEqual(c.provenance.data_mode, "snapshot_simulated_ohlc")
        self.assertEqual(len(c.data["candles"]), 45)

        sim = simulate_portfolio_paths(
            initial_amount_usd=850000,
            monthly_contribution_usd=0,
            years=20,
            equity_pct=30,
            annual_withdrawal_usd=34000,
        )
        self.assertTrue(sim.ok)
        self.assertGreaterEqual(sim.data["summary"]["survival_rate_pct"], 0.0)
        self.assertLessEqual(sim.data["summary"]["survival_rate_pct"], 100.0)

        # Higher equity-bond correlation should increase portfolio volatility for a 60/40 mix
        sim_neg_corr = simulate_portfolio_paths(equity_pct=60, correlation=-0.30)
        sim_pos_corr = simulate_portfolio_paths(equity_pct=60, correlation=0.50)
        self.assertGreater(
            sim_pos_corr.data["summary"]["portfolio_volatility_pct"],
            sim_neg_corr.data["summary"]["portfolio_volatility_pct"],
        )


if __name__ == "__main__":
    unittest.main()
