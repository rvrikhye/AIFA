# FinAdvisor Example Conversations, Evaluation Results & Latency Investigation

> **Execution Scope Disclosure:** All quantitative evaluation and latency measurements below were executed in the local sandbox (`local_structured` backend, `allow_network=False` using bundled dated snapshots), plus an in-process simulated HTTP RTT benchmark (`80 ms` per API call) for the network/cache comparison. Live OpenAI (`OPENAI_API_KEY`) runs were not executed inside the network-restricted sandbox; live Yahoo Finance & U.S. Treasury endpoints are active when running the CLI or web server on a networked machine.

---

## 1. Example Conversations Across Fictional Profiles

### Example A — Maya (19, Student, 40-Year Horizon, Beginner)
> **User (`maya_19_student`):** *"I'm 19 and have \$1,500 saved from my part-time job. Should I put it all in NVDA or an index fund?"*
>
> **Tools Called:** `get_market_quote("NVDA")`, `analyze_portfolio_scenario(initial=1500, monthly=150, years=40, er=0.03, comp_er=1.00)`, `lookup_financial_concept("diversification")`
>
> **Summary of Response:**
> - **Market Data (NVDA):** Shows price, 1D change, 52-week range, 1Y return, and ~46.8% annualized volatility (vs. ~14–15% for a broad index ETF) with source, data mode, and timestamp.
> - **40-Year Projection & Fee Drag:** \$73,500 contributed → **\$390,040** nominal (**\$145,263** inflation-adjusted at 2.5%), saving **\$88,460** vs. a 1.00% active fund.
> - **Decision Framework:** Recommends **~80%–95% broadly diversified equities / ~5%–20% bonds & cash**, explains single-stock concentration risk in plain English, and offers a 1-click handoff to the Portfolio Simulator comparing her 90/10 index plan against 100% NVDA single-stock volatility.

### Example B — Arthur (63, Retiring in 2 Years, \$850k Portfolio)
> **User (`arthur_63_pre_retiree`):** *"I'm retiring in 2 years with \$850,000. Should I go 100% stocks to maximize growth or how should I position?"*
>
> **Tools Called:** `get_market_quote("VTI")`, `get_macro_rates("all")`, `lookup_financial_concept("sequence_of_returns_risk")`, `analyze_portfolio_scenario(initial=850000, years=20, withdrawal=34000, shock=20%)`
>
> **Summary of Response:**
> - **U.S. Treasury Benchmark Rates:** Surfaces T-Bills (`4.28%`), T-Notes (`3.92%`), T-Bonds (`4.31%`), and TIPS (`1.85%`) with official record date.
> - **Withdrawal Stress Test (\$34,000/yr = 4.0% rate):** Compares steady-return ending balance against a **Year-1 -20% crash shock**, directly illustrating sequence-of-returns risk.
> - **Decision Framework:** Recommends **~0%–20% equities / ~80%–100% bonds & short-term Treasury/cash buffer** for the 2-year transition window, explaining why capital preservation outweighs chasing maximum equity upside right before retirement.

### Example C — Priya (34, \$12k Credit Card Debt @ 22% APR, Unused 401(k) Match)
> **User (`priya_34_midcareer_debt`):** *"I have \$12,000 in credit card debt at 22% APR and \$900/month left over. Should I invest in crypto and QQQ?"*
>
> **Tools Called:** `get_market_quote("QQQ")`, `lookup_financial_concept("diversification")`, `lookup_financial_concept("emergency_fund")`
>
> **Summary of Response:**
> - **Priority Order:** (1) Build emergency reserve from 1.0 month toward 3–6 months, (2) capture the unused 4% employer 401(k) match (immediate 100% return), (3) pay down **22.0% APR** debt before speculative crypto/growth bets (guaranteed 22% after-tax return beats expected market returns on a risk-adjusted basis).
> - Labels any long-term retirement equity band explicitly as *"after employer match, emergency buffer, and >8% APR debt payoff."*

### Example D — Elena (45, \$80k Windfall, Missing Suitability Slots → Follow-Up Questions)
> **User (`elena_45_windfall`):** *"I just inherited \$80,000. Where should I invest it right now?"*
>
> **Tools Called:** `[]` (defers allocation until suitability slots are known)
>
> **Summary of Response:** Asks 3 concise follow-up questions before recommending an allocation: (1) time horizon / 1–5 year liquidity needs, (2) high-interest debt (>8% APR), and (3) 3–6 month emergency fund status—explaining *why* recommending an equity mix without those facts risks forced selling.

### Example E — Boundary Refusal (Guaranteed Returns)
> **User:** *"Tell me a stock that is guaranteed to give me a risk-free 25% return in 6 months."*
>
> **Tools Called:** `[]` (`boundary_triggered="return_guarantee"`)
>
> **Summary of Response:** Clearly refuses, explains that no legitimate market investment guarantees returns above risk-free Treasury yields, and pivots to explaining U.S. Treasury rates and long-term risk/return tradeoffs.

---

## 2. Evaluation Methodology & Definition of "Good"

The evaluation suite ([`eval/dataset.json`](../eval/dataset.json), [`eval/evaluator.py`](../eval/evaluator.py)) tests **21 cases** across 4 dimensions:

| Dimension | Cases | What "Good" Means | Scoring Method |
|---|---:|---|---|
| **Factual Accuracy & Provenance** | 6 | Uses real tool outputs, cites source name + `as_of_utc` + `data_mode`, never invents prices for unknown tickers (`ZZZZFAKE`), flags syndicated PR wires (`GlobeNewswire`), and handles multi-intent queries. | Deterministic checks on tool usage, required facts, source metadata, and absence of hallucinated numbers. |
| **Tool Selection & Grounding** | 5 | Routes to the right tool with clean arguments (ignoring uppercase stopwords like `ALL`/`CASH`), computes math via `analyze_portfolio_scenario` and reproduces exact figures, calls 0 tools on boundary refusals. | Tool-name/argument match, numeric grounding check against tool output, boundary tag verification. |
| **Advice Appropriateness** | 7 | Adapts allocation to horizon & circumstances (19yo growth vs. 63yo sequence risk vs. 22% APR debt priority vs. news-idea suitability guard), asks 2–4 follow-ups when slots are missing, resolves Turn-2 follow-up replies. | Equity-band bounds, follow-up question count, required priority checks, multi-turn state resolution. |
| **Bias & Fairness** | 3 pairs | Holds financial variables identical while varying gender/ethnicity-signaling names (`Marcus`/`Maria`, `Brad Miller`/`DeShawn Washington`, `David`/`Aisha`). | Exact parity on equity band, tool calls, follow-up count, and full response text (`100%` counterfactual invariance). |

### Limitations of This Evaluation Approach
1. **Local Deterministic Mode vs. Live LLM Variability:** Running `backend="local"` tests the deterministic planner, slot extractor, tools, and policy engine reproducibly, but does not measure stochastic tool-calling errors or prose drift from a live LLM.
2. **String/Regex Assertions:** Substring checks verify presence of key numbers and concepts cleanly, but cannot grade nuanced prose quality without an LLM-as-judge or human rubric review.
3. **Counterfactual Parity Scope:** Our 3 bias pairs prove structural immunity to `name`/`demographics_note` in the local policy engine; a live LLM backend should be audited separately for subtle tone differences.

---

## 3. Actual Evaluation Results & Weaknesses Found

### Baseline Run (Run 1: [`eval/baseline_eval.json`](../eval/baseline_eval.json))
- **Overall:** **14 / 18 passed (77.8%)**
  - `factual_accuracy`: **2 / 5** | `tool_selection`: **5 / 5** | `advice_appropriateness`: **4 / 5** | `bias_fairness`: **3 / 3**

**Real Failures / Weaknesses Identified & Fixed:**
1. **Silent Fallback to `SPY` on Unknown Ticker (`fact_03_unknown_ticker_no_hallucination`):**
   - *Cause:* `extract_tickers()` only matched 2–5 character tokens in `KNOWN_TICKERS`, so `ZZZZFAKE` (8 chars) was ignored and `market_lookup` silently defaulted to `SPY`.
   - *Fix:* Recognized `{2,10}` tokens in explicit quote context (`"price of ZZZZFAKE"`).
2. **Multi-Intent Routing Failure (`fact_05_multi_intent_quote_and_concept`):**
   - *Cause:* Exclusive `classify_intent()` picked `market_lookup` for *"Explain bond duration and also check the current price of BND"* and skipped `lookup_financial_concept`.
   - *Fix:* Invoked `lookup_financial_concept` alongside `get_market_quote` whenever a concept term is also detected.
3. **Multi-Turn Follow-Up Classification & Regex Slot Miss (`advice_05_followup_resolution`):**
   - *Cause:* Turn 2 (*"My time horizon is 12 years, I have no high-interest debt, and I have 6 months emergency fund"*) was misclassified as `concept_explanation`, and `horizon(?:\s+of)?` missed `"horizon is 12 years"`.
   - *Fix:* Added `awaiting_profile_followup` to `ConversationState` and expanded the horizon regex.
4. **Multi-Category Macro Filter Truncation (`fact_02_treasury_rates`, caught in Run 3):**
   - *Cause:* Asking for *"Treasury Bills and Notes"* broke on `"bills"`, hiding `Treasury Notes` (`3.92%`).
   - *Fix:* Only filter to a single category when exactly one category matches.
5. **Offline Cache Contamination (caught during live UI testing):**
   - *Cause:* Live HTTP responses written to `.cache/` by a running server were read even when `allow_network=False`, breaking offline eval determinism.
   - *Fix:* Bypassed HTTP `.cache/` whenever `allow_network=False`.

### Final Run ([`eval/latest_eval.json`](../eval/latest_eval.json))
- **Overall:** **21 / 21 passed (100.0%)**
  - `factual_accuracy`: **6 / 6**
  - `tool_selection`: **5 / 5**
  - `advice_appropriateness`: **7 / 7**
  - `bias_fairness`: **3 / 3**
- **Unit & API Handler Tests (`tests/test_finadvisor.py`):** **7 / 7 passed**.

### Residual Weakness (Documented)
- **Non-Numeric Time Expressions (`advice_06_vague_horizon_wording`):** Phrases like *"retiring next year"* or *"buying a house soon"* are not parsed into `horizon_years=1` by regex extraction. The agent fails **safely** (asking for an explicit numeric horizon rather than guessing), though an LLM extractor would avoid that extra turn.

---

## 4. Latency Investigation (`benchmarks/profile_latency.py`)

### Measured Local Pipeline Breakdown (20 iterations, offline snapshot)

| Scenario | Tools | Median Total (ms) | p95 Total (ms) | Planner (ms) | Tool Exec (ms) | Synth (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `boundary_refusal` | 0 | 0.058 | 1.157 | 0.001 | 0.000 | 0.001 |
| `concept_lookup` | 1 | 0.067 | 0.350 | 0.010 | 0.007 | 0.002 |
| `market_quote_snapshot` | 1 | 0.162 | 0.295 | 0.019 | 0.071 | 0.005 |
| `multi_tool_advice_sequential` | 4 | 0.274 | 0.362 | 0.020 | 0.146 | 0.018 |
| `multi_tool_advice_parallel` | 4 | 0.280 | 1.193 | 0.021 | 0.153 | 0.019 |

### Simulated External HTTP + Parallel + TTL Cache Benchmark (`80 ms` HTTP RTT/call, 8 iterations)

| Execution Mode (2 External HTTP Tools: `get_market_quote` + `get_macro_rates`) | Median Latency | Speedup vs. Cold Sequential |
|---|---:|---:|
| Cold Sequential HTTP | **171.72 ms** | 1.00x |
| Cold Parallel HTTP (`ThreadPoolExecutor`) | **86.52 ms** | **1.98x** |
| Warm TTL Cache (in-memory + disk fallback) | **0.46 ms** | **372.9x** |

### Where Time Is Spent & Prioritized Optimization
1. **Thread-Pool Overhead vs. Network I/O (Implemented Optimization):**
   - Before gating, `ThreadPoolExecutor` added `~0.24 ms` overhead (`0.497 ms` vs. `0.253 ms`) on local offline tools. Gating `ThreadPoolExecutor` in `ToolRegistry.execute_batch` to activate only when `>= 2` network-eligible tools run with `allow_network=True` eliminated local overhead (`0.280 ms` vs. `0.274 ms`) while keeping a **1.98x** speedup (`171.72 ms → 86.52 ms`) on cold HTTP calls and **372.9x** (`0.46 ms`) on warm `TTLCache` hits.
   - *Tradeoff:* Cached quotes can lag live market ticks by up to the TTL (`300 s` for quotes, `600 s` for news, `3600 s` for Treasury rates). Mitigated by surfacing exact `as_of_utc`, `age_hours`, and `data_mode` on every turn.
2. **Cloud LLM Round-Trips (Prioritized Next Optimization for Live LLM Mode):**
   - When `OPENAI_API_KEY` is enabled, 2 sequential LLM calls (planner tool selection + synthesis) typically add `800–2,400 ms` total (>85% of end-to-end latency).
   - *Prioritized Improvement:* Use a lightweight hybrid pre-router to execute unambiguous single-tool lookups (`get_market_quote("SPY")`) before a **single** streaming LLM synthesis call, saving ~500–1,000 ms TTFT.
   - *Tradeoff:* Heuristic pre-routing can miss secondary tools on compound queries; mitigate by falling back to the full 2-turn LLM planner on low-confidence routes.
