# Known Limitations & What I Would Improve Next

This document outlines the current limitations of **FinAdvisor** and the highest-impact engineering improvements I would prioritize next.

---

## 1. Known Limitations

### A. Reasoning & NLU Limitations (`local_structured` vs. Live LLM)
1. **Regex-Based Slot Extraction in Offline/Local Mode:**
   - When `OPENAI_API_KEY` is not set, `extract_profile_updates` ([finadvisor/profiles.py](finadvisor/profiles.py)) uses deterministic regexes. Non-numeric time phrases like *"retiring next year"* or *"buying a house soon"* are not parsed into `horizon_years=1` (as tested in `advice_06_vague_horizon_wording`). The agent fails **safely** by asking a clarifying question rather than guessing an aggressive allocation, but adds an extra conversational turn.
2. **Evaluation Coverage of Live Stochastic LLMs:**
   - The 21-case evaluation suite ([eval/dataset.json](eval/dataset.json)) ran deterministically against `local_structured` (`21/21` passed). While `OpenAICompatibleBackend` is implemented for `gpt-4o-mini` / custom models, stochastic LLM failure modes (tool-argument drift, subtle demographic tone bias, or hallucinated numbers despite tool outputs) have not yet been benchmarked live in CI.
3. **Rule-Based Evaluation Scoring:**
   - Deterministic checks cleanly verify tool routing, numeric grounding, provenance fields, and counterfactual parity, but cannot grade nuanced prose quality, empathy, or subtle tone differences without an LLM-as-judge or human rubric review.

### B. Data Sources & Financial Modeling Simplifications
4. **Hand-Authored Curated Concept KB (`CONCEPT_KB`):**
   - The 8 foundational concept cards and 8 extra glossary entries ([finadvisor/tools/concepts.py](finadvisor/tools/concepts.py)) were authored inline rather than ingested automatically from live SEC Investor.gov / FINRA / IRS feeds. While Wikipedia REST API serves as a live fallback, regulatory numbers (such as annual IRA/401(k) contribution limits) can drift over time without a scheduled refresh pipeline.
5. **Log-Normal Monte Carlo Assumptions:**
   - The 200-path portfolio simulator ([finadvisor/tools/calculator.py](finadvisor/tools/calculator.py)) uses annual log-normal draws with user-customizable nominal return, volatility, and correlation. It does **not** yet model:
     - Fat-tailed historical crashes (e.g., 2008 GFC or 2000 dot-com)
     - Taxes (ordinary income vs. capital gains, Roth vs. Traditional withdrawal ordering, RMDs)
     - Inflation-adjusted withdrawal indexing or rebalancing transaction costs
6. **Yahoo Finance Unofficial Public Endpoints & News Quality:**
   - `get_market_quote`, `get_market_candles`, and `search_market_news` use Yahoo Finance's public JSON endpoints, which are free and convenient for prototyping but carry rate-limit and schema-change risk in production. Syndicated PR wires (e.g., GlobeNewswire) are flagged as `syndicated_pr`, but deeper claim verification against SEC filings is not yet automated.
7. **In-Memory API Session Store:**
   - `SESSIONS` in [finadvisor/api.py](finadvisor/api.py) is an in-memory dictionary; restarting the server resets active web sessions.

---

## 2. Prioritized Roadmap (What I Would Improve Next)

| Priority | Improvement | Why It Matters | Key Tradeoff |
|---|---|---|---|
| **P0** | **Live Multi-Provider LLM Adapter (`Gemini` + `Anthropic` + `OpenAI`) & Live Eval Matrix** | Benchmark stochastic tool selection, citation faithfulness, and counterfactual demographic bias across real LLMs (`gemini-2.5-flash`, `gpt-4o-mini`, `claude-3.5-haiku`). | Adds API cost and non-determinism to CI; mitigate with fixed low temperature + nightly live eval runs alongside deterministic PR checks. |
| **P0** | **Hybrid Pre-Router to Collapse 2 LLM Turns → 1** | In cloud LLM mode, 2 sequential ReAct calls dominate >85% of latency (~1–2s). Pre-routing unambiguous lookups (`SPY` quote, Treasury rates) cuts TTFT by ~500–1,000 ms. | Risk of mis-routing compound queries; mitigate by falling back to full 2-turn tool planning whenever confidence is low. |
| **P1** | **SEC EDGAR Fundamentals Tool (`10-K` / `10-Q`)** | Ground single-stock and news-idea discussions in audited revenue, margins, debt, and free cash flow from `data.sec.gov/api/xbrl/companyfacts`. | Adds CIK-to-ticker resolution and XBRL tag normalization complexity. |
| **P1** | **Historical Crash Replay & Tax-Aware Simulator** | Complement log-normal Monte Carlo with real historical crisis replays (2000, 2008, 2022) and basic Roth vs. Traditional / capital-gains tax modeling. | More inputs can overwhelm beginners; keep behind progressive disclosure like the existing Market Assumptions panel. |
| **P2** | **Automated Glossary Ingestion + SQLite Persistence** | Periodically refresh SEC/FINRA/IRS glossary pages with verified timestamps and persist conversation sessions across server restarts. | Requires a background refresh job and lightweight storage schema. |
| **P2** | **Portfolio X-Ray (Holdings Overlap & Concentration)** | Let users paste current holdings (e.g., `60% QQQ + 25% NVDA + 15% AAPL`) to compute effective single-stock/sector exposure and weighted expense ratio. | Requires ETF constituent weights data (often paid or periodically updated). |
