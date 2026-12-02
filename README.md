# FinAdvisor

A grounded conversational financial markets and investment-decision exploration agent built in Python (3.9+ standard library, zero external pip dependencies).

## Documentation Index

- **[DESIGN.md](DESIGN.md)** — Architecture, framework/model choices, 5 tools, and engineering tradeoffs.
- **[BOUNDARIES.md](BOUNDARIES.md)** — Explicit advice boundaries, required suitability slots, and follow-up question policy.
- **[reports/evaluation_and_latency.md](reports/evaluation_and_latency.md)** — Example conversations across fictional profiles, evaluation rubric, baseline failures found & fixed (14/18 → 21/21), and latency profiling analysis.
- **[LIMITATIONS_AND_ROADMAP.md](LIMITATIONS_AND_ROADMAP.md)** — Known limitations and prioritized next improvements.
- **[AI_CODING_NOTES.md](AI_CODING_NOTES.md)** — Workflow and agent instructions used when building with AI coding tools.

---

## Requirements & Credentials

- **Runtime:** Python 3.9+ (uses Python standard library only — **no `pip install` required**).
- **Credentials:**
  - **Default mode (`local_structured`):** **No API keys required.** Market quotes, OHLC candlesticks, U.S. Treasury rates, and Yahoo Finance news fetch live when online and fall back transparently to bundled dated snapshots when offline (`--offline`).
  - **Optional live OpenAI LLM mode:** Set `OPENAI_API_KEY` (and optionally `FINADVISOR_MODEL`, default `gpt-4o-mini`) to run with OpenAI function-calling:
    ```bash
    export OPENAI_API_KEY="sk-..."
    export FINADVISOR_MODEL="gpt-4o-mini"
    ```

---

## Running the Agent

### 1. Web UI + JSON HTTP API (Recommended)
```bash
python3 -m finadvisor.api --port 8080
```
Open **http://127.0.0.1:8080/** in your browser:
- **Top-right emoji avatar (`🎓 Maya ▾`):** Switch fictional profiles (`Maya 19`, `Arthur 63`, `Priya 34`, `Elena 45`, `Jordan`, `Guest`).
- **Personal page:** Profile card, tailored suggested prompts, **Advisor Chat** (with visual quote/projection/allocation cards and SVG concept diagrams), and **Portfolio Simulator** (200-path Monte Carlo fan chart, customizable return/volatility/correlation, and What-If follow-up comparisons synced directly from Chat).
- **General Markets page:** **Risk & Timing Lab** (S&P 500 default candlesticks, `GOOG`/`NVDA`/`AAPL`/etc., drawdown & volatility KPIs, benchmark overlay, educational paper-trade sandbox with "Missed Best 3 Days" & tax friction) + **Market News & Ideas** (auto-synced to selected ticker with `Financial Press` vs. `Syndicated PR — Verify` badges).
- **Glossary page:** Searchable 16-term jargon guide with SVG visuals and external links to SEC Investor.gov, FINRA, IRS, Federal Reserve, and TreasuryDirect.

REST endpoints exposed by `finadvisor.api`:
- `GET /` (Web UI), `GET /health`, `GET /profiles`, `GET /api/glossary`
- `GET /api/candles?symbol=SPY&days=60`, `GET /api/news?q=AAPL&limit=6`
- `POST /chat`, `POST /api/simulate`, `POST /api/simulate_qa`

*(Pass `--offline` to `python3 -m finadvisor.api --port 8080 --offline` to force deterministic bundled snapshots.)*

### 2. Interactive CLI & Fictional-Profile Demo
```bash
# Run representative prompts across all fictional user profiles
python3 -m finadvisor --offline --demo-profiles

# Single-shot query (JSON or formatted text)
python3 -m finadvisor --profile maya_19_student -q "Should I put $1,500 in NVDA or an index fund?"
python3 -m finadvisor --profile arthur_63_pre_retiree --json -q "Should I go 100% stocks?"

# Interactive CLI session
python3 -m finadvisor --profile elena_45_windfall
```

---

## Running Evaluations, Unit Tests & Latency Profiler

```bash
# 1. Unit & API handler tests (7 tests)
python3 -m unittest discover -s tests -v

# 2. 21-case evaluation suite (factual accuracy, tool use, advice suitability, counterfactual bias)
python3 -m eval.evaluator
# Saves structured JSON results to eval/latest_eval.json

# 3. Latency & HTTP/cache benchmark
python3 -m benchmarks.profile_latency
# Saves structured JSON results to benchmarks/latest_latency.json
```
