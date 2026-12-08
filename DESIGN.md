# FinAdvisor Architecture, Framework & Tradeoffs

## 1. Language, Framework & Model Choices

| Decision | Choice | Rationale & Tradeoffs |
|---|---|---|
| **Language** | **Python 3.9+ (stdlib only)** | Zero `pip install` or dependency-resolution friction; full control over HTTP timeouts, caching, and instrumentation. *Tradeoff:* Manual HTTP/JSON boilerplate instead of `httpx`/`pydantic`. |
| **Agent Loop** | **Custom lightweight ReAct / tool-calling loop** (`finadvisor/agent.py`) | Chosen over LangGraph / OpenAI Agents SDK for complete per-stage latency telemetry (`profile_extract`, `boundary_check`, `prompt_build`, `planner`, `tool_exec`, `response_synth`), strict `BoundaryGuard` enforcement, and zero framework overhead. *Tradeoff:* No built-in graph visualization or checkpoint persistence. |
| **LLM / Planner Backends** | **Pluggable `OpenAICompatibleBackend` (`gpt-4o-mini` / `FINADVISOR_MODEL`) + `LocalStructuredBackend` default** | Enables live LLM tool-calling when `OPENAI_API_KEY` is set while remaining 100% runnable, free, and deterministic offline or in CI without API keys. *Tradeoff:* Local regex NLU misses vague non-numeric phrasing (e.g., *"retiring next year"*), failing safely to clarifying questions. |
| **UI Layer** | **Zero-dependency HTML/Canvas/SVG SPA served by `finadvisor/api.py`** | Keeps CLI, JSON REST API, and interactive web UI (visual chat cards, Spending & Cash Flow, Monte Carlo simulator, Risk & Timing Lab, News & Ideas, Glossary, Conversational Onboarding, and `📱` iPhone preview) in one lightweight server with `Cache-Control: no-store`. |

---

## 2. Six Grounded Tools & Provenance Contract

Every tool returns a standardized `ToolResult` containing a `Provenance` object (`source_name`, `source_url`, `as_of_utc`, `retrieved_at_utc`, `data_mode`, `age_hours`, `freshness_note`):

1. **`get_market_quote` & `get_market_candles`** ([finadvisor/tools/market_data.py](finadvisor/tools/market_data.py))
   - *External Source:* Yahoo Finance Chart API (`range=1y&interval=1d` for quotes/volatility; `range=3mo/6mo` for OHLC candlesticks).
   - *Resilience:* Two-tier `TTLCache` (300s) + dated offline snapshot ([market_snapshot.json](finadvisor/data/market_snapshot.json)), explicitly labeled `snapshot_fallback` or `snapshot_simulated_ohlc`.
2. **`get_macro_rates`** ([finadvisor/tools/macro_rates.py](finadvisor/tools/macro_rates.py))
   - *External Source:* U.S. Treasury Fiscal Data API (`avg_interest_rates` for Bills, Notes, Bonds, TIPS) + dated snapshot fallback ([macro_snapshot.json](finadvisor/data/macro_snapshot.json)).
3. **`search_market_news`** ([finadvisor/tools/market_news.py](finadvisor/tools/market_news.py))
   - *External Source:* Yahoo Finance News Search API (600s TTL cache) + snapshot fallback ([news_snapshot.json](finadvisor/data/news_snapshot.json)).
   - *Source-Quality Tiering:* Classifies headlines into `primary_official`, `financial_press`, `syndicated_pr` (flags PR Newswire / GlobeNewswire promos with an explicit verification caution), or `general_media`.
4. **`lookup_financial_concept` & Glossary** ([finadvisor/tools/concepts.py](finadvisor/tools/concepts.py))
   - *Sources:* 8 curated concept cards citing SEC Investor.gov, FINRA, IRS, and CFPB (with both `beginner_explanation` and technical `definition`/`formula`), 8 extra glossary entries, plus live Wikipedia REST Summary API fallback.
5. **`analyze_portfolio_scenario`, `simulate_portfolio_paths` & `answer_simulation_followup`** ([finadvisor/tools/calculator.py](finadvisor/tools/calculator.py))
   - *Source:* Deterministic local financial math engine — compound growth, inflation adjustment, expense-ratio fee drag, retirement withdrawal shock testing, and 200-path seeded Monte Carlo simulations with customizable return, volatility, and equity–bond correlation ($\rho$).
6. **`analyze_spending` & `answer_spending_followup`** ([finadvisor/tools/spending.py](finadvisor/tools/spending.py)) + **Conversational Onboarding** ([finadvisor/onboarding.py](finadvisor/onboarding.py))
   - *Source:* Read-only sandbox bank transaction feeds (`sandbox_bank_feed`) or locally parsed user CSV statements (`user_csv_upload`), tying monthly surplus and discretionary trims directly into long-term compounding projections; two-way onboarding chat gathers goals and risk preferences while answering user clarifying questions.

---

## 3. End-to-End Turn Pipeline

```text
User Message (+ UserProfile)
   │
   ▼
[1] Profile Slot Extractor ─────► Updates ConversationState (age, horizon, debt, emergency fund, risk tolerance)
   │
   ▼
[2] Boundary & Suitability Check ► Blocks guarantees/timing/tax-filing; checks 3 required slots (horizon, debt, cash buffer)
   │
   ▼
[3] Planner / LLM Backend ──────► Selects 0..N tools (OpenAI function-calling or deterministic local router)
   │
   ▼
[4] Tool Executor (Cache + HTTP) ► Conditional ThreadPoolExecutor (>=2 live HTTP tools) + TTLCache + Provenance
   │
   ▼
[5] Synthesizer & Visual Cards ─► Tailors reading level by experience_level; cites source, mode & timestamp; strips name/demographics from suitability math
```
