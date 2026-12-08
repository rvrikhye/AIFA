# FinAdvisor

A grounded conversational financial markets and investment-decision exploration agent built in Python (3.9+ standard library, zero external pip dependencies).

## Documentation Index

- **[DESIGN.md](DESIGN.md)** — Architecture, framework/model choices, tools, and engineering tradeoffs.
- **[BOUNDARIES.md](BOUNDARIES.md)** — Explicit advice boundaries, required suitability slots, and follow-up question policy.
- **[reports/evaluation_and_latency.md](reports/evaluation_and_latency.md)** — Example conversations across fictional profiles, evaluation rubric, baseline failures found & fixed (14/18 → 21/21), and latency profiling analysis.
- **[LIMITATIONS_AND_ROADMAP.md](LIMITATIONS_AND_ROADMAP.md)** — Known limitations and prioritized next improvements.
- **[AI_CODING_NOTES.md](AI_CODING_NOTES.md)** — Workflow and agent instructions used when building with AI coding tools.

---

## Dependencies & Credentials

### Dependencies
- **Python 3.9+** only — FinAdvisor uses the Python standard library (`urllib.request`, `http.server`, `concurrent.futures`, `json`, `unittest`) with **zero `pip install` dependencies**.

### Credentials
| Mode | Required Credentials | External Network Required? | Notes |
|---|---|---|---|
| **Offline / Deterministic Mode** (`--offline`) | **None** | No | Uses `LocalStructuredBackend` + bundled dated snapshots (`market_snapshot.json`, `macro_snapshot.json`, `news_snapshot.json`). Explicitly labels all data `snapshot_fallback` / `snapshot_simulated_ohlc`. |
| **Live Market Data + Local Planner** *(default)* | **None** | Yes | Fetches live quotes/OHLC/news from Yahoo Finance and official rates from U.S. Treasury Fiscal Data (cached with `TTLCache`). |
| **Live OpenAI LLM + Live Market Data** | `OPENAI_API_KEY` | Yes | Uses OpenAI `/v1/chat/completions` tool-calling (`gpt-4o-mini` by default; override with `FINADVISOR_MODEL`). |

> **Never commit API keys to git.** Export `OPENAI_API_KEY` in your shell session only.

---

## Instructions for Running the Agent

### 1. Web UI + JSON HTTP API (Recommended)

**Local / zero-key mode:**
```bash
python3 -m finadvisor.api --port 8080
```

**Live OpenAI LLM mode:**
```bash
export OPENAI_API_KEY="sk-..."
export FINADVISOR_MODEL="gpt-4o-mini"   # optional (default: gpt-4o-mini)
python3 -m finadvisor.api --port 8080
```

**Offline deterministic mode (bundled snapshots):**
```bash
python3 -m finadvisor.api --port 8080 --offline
```

Open **http://127.0.0.1:8080/** in your browser (top-right status pill shows `backend: local_structured` or `backend: openai:gpt-4o-mini`, and **`📱`** toggles an iPhone screen preview):

- **Top-right emoji avatar (`🎓 Maya ▾`):** Switch fictional profiles (`Maya 19`, `Arthur 63`, `Priya 34`, `Elena 45`, `Jordan`, `Guest`) or launch **Onboarding**.
- **Personal page:**
  - **Advisor Chat:** Seeded profile prompt cards, visual quote/projection/allocation cards, reading-level-tailored concept cards with inline SVG diagrams, and provenance/latency inspector.
  - **Spending & Cash Flow:** Read-only sandbox bank link + local CSV upload, segmented category donut chart, everyday-language spending Q&A, and 1-click redirect of monthly savings into the simulator.
  - **Portfolio Simulator:** 200-path seeded Monte Carlo fan chart synced to your active profile, customizable return/volatility/correlation ($\rho$) assumptions, and What-If overlay comparisons.
- **General Markets page:** **Risk & Timing Lab** (S&P 500 default candlesticks, `GOOG`/`NVDA`/`AAPL`/etc., max drawdown & volatility KPIs, benchmark overlay, educational paper-trade sandbox with *"Missed Best 3 Days"* & tax friction) + **Market News & Ideas** (auto-synced to selected ticker with `Financial Press` vs. `Syndicated PR — Verify` badges).
- **Glossary page:** Searchable 16-term jargon guide with SVG visuals and external links to SEC Investor.gov, FINRA, IRS, Federal Reserve, and TreasuryDirect.
- **Onboarding page:** Two-way conversational financial goals & risk preference survey (supports user clarifying questions and agent follow-ups) plus an optional quick-edit slider form.

---

## Web UI Walkthrough

### 1. Personal → Advisor Chat
Tailored responses grounded in tool outputs with structured quote cards (including 52-week range bars), horizontal growth/fee-drag projection bars, target allocation bars, collapsible concept cards, and 1-click continuity into the Risk Lab and Portfolio Simulator.

![Advisor Chat](docs/screenshots/advisor_chat.png)

### 2. Personal → Spending & Cash Flow
Read-only sandbox bank link (Plaid-style) or local CSV upload with a segmented **Categories This Month** donut chart, everyday-language spending Q&A, and 1-click redirection of monthly savings straight into the Portfolio Simulator.

![Spending & Cash Flow](docs/screenshots/spending_cashflow.png)

### 3. Personal → Portfolio Simulator
Synced automatically to the active profile in the top-right emoji menu. Runs 200 seeded log-normal Monte Carlo paths (`P10–P90` fan, `P50` median, `1.00%` fee-drag path), customizable market assumptions (return, volatility, and correlation $\rho$), and interactive What-If overlay comparisons.

![Portfolio Simulator](docs/screenshots/portfolio_simulator.png)

### 4. General Markets → Risk & Timing Lab + News & Ideas
Opens on the **S&P 500 (`^GSPC`)** with daily OHLC candlesticks, 20-day SMA, benchmark comparison overlay, drawdown/volatility KPIs, an educational paper-trade sandbox (*"Missed Best 3 Days"* & tax friction), and ticker-synced **Market News & Ideas** tagged by source quality (`Financial Press` vs. `Syndicated PR — Verify`).

![General Markets](docs/screenshots/general_markets.png)

### 5. Glossary
Searchable 16-term plain-English financial jargon guide with inline SVG diagrams and external links to official SEC Investor.gov, FINRA, IRS, Federal Reserve, and TreasuryDirect resources.

![Glossary](docs/screenshots/glossary.png)

### 6. Onboarding
Two-way conversational survey that gathers goals, time horizon, emergency fund, high-APR debt, and behavioral risk preferences—answering user clarifying questions and asking follow-ups for vague replies while updating a live profile strip.

![Onboarding](docs/screenshots/onboarding.png)

---

**REST Endpoints:**
- `GET /` (Web UI), `GET /health`, `GET /profiles`, `GET /api/glossary`
- `GET /api/candles?symbol=^GSPC&days=60`, `GET /api/news?q=AAPL&limit=6`
- `GET /api/spending?profile_id=maya_19_student`, `POST /api/spending`, `POST /api/spending_qa`
- `POST /chat`, `POST /api/simulate`, `POST /api/simulate_qa`
- `POST /api/profiles/custom`, `POST /api/onboarding/turn`

### 2. Interactive CLI & Fictional-Profile Demo
```bash
# Run representative prompts across all fictional user profiles
python3 -m finadvisor --offline --demo-profiles

# Single-shot query (local or live OpenAI)
python3 -m finadvisor --profile maya_19_student -q "Should I put $1,500 in NVDA or an index fund?"
python3 -m finadvisor --backend openai --profile arthur_63_pre_retiree --json -q "Should I go 100% stocks?"

# Interactive CLI session
python3 -m finadvisor --profile elena_45_windfall
```

---

## Instructions for Running Evaluations, Tests & Latency Profiler

### 1. Unit & API Integration Tests (7 tests)
```bash
python3 -m unittest discover -s tests -v
```

### 2. Evaluation Suite (21 cases: Factual Accuracy, Tool Use, Suitability, Bias)

**Deterministic offline evaluation (reproducible CI baseline, no API key needed):**
```bash
python3 -m eval.evaluator
# Writes structured results to eval/latest_eval.json
```

**Live OpenAI LLM evaluation (requires `OPENAI_API_KEY`):**
```bash
export OPENAI_API_KEY="sk-..."
python3 -m eval.evaluator --backend openai --out eval/openai_eval.json
```
*(To also hit live Yahoo Finance & U.S. Treasury APIs during evaluation, add `--live`. Note that exact snapshot-price assertions such as `602.45` for `SPY` are anchored to the bundled offline snapshot and will differ from live market prices.)*

### 3. Latency & HTTP/Cache Profiler
```bash
python3 -m benchmarks.profile_latency
# Writes structured timings to benchmarks/latest_latency.json
```
