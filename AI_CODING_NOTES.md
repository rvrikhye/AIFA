# Working with AI Coding Tools: Documentation & Agent Instructions

This document captures the workflow, guardrails, and prompt/instruction patterns that were most effective while building and iterating on **FinAdvisor** with AI coding tools.

---

## 1. Guiding Principles Used During Development

1. **Architecture & Boundaries Before Code:**
   - Writing [`BOUNDARIES.md`](BOUNDARIES.md) and [`DESIGN.md`](DESIGN.md) first anchored every subsequent coding step. Having explicit rules (3 required suitability slots, no return guarantees, no demographic leakage into `assess_suitability`) prevented feature creep from violating financial safety boundaries—especially when adding the **News & Ideas** feed and **Risk & Timing Lab**.
2. **Structured Provenance as a Non-Negotiable Contract:**
   - Requiring every tool to return a single `ToolResult` envelope with `Provenance(source_name, source_url, as_of_utc, retrieved_at_utc, data_mode, age_hours)` made it impossible for offline snapshots or simulated candlesticks (`snapshot_simulated_ohlc`) to silently masquerade as live market data.
3. **Eval-Driven Iteration (Catching Real Bugs Early):**
   - Running the evaluation suite early surfaced **4 genuine bugs** that visual inspection missed:
     1. Unknown 8-char ticker (`ZZZZFAKE`) silently falling back to `SPY`.
     2. Multi-intent query (*"Explain bond duration and check BND"*) dropping the concept lookup.
     3. Multi-turn follow-up reply (*"My time horizon is 12 years..."*) being misclassified as `concept_explanation` and failing the regex.
     4. Multi-category Treasury query (*"Bills and Notes"*) breaking on `"bills"` and hiding `Treasury Notes`.
   - Running the profiler similarly caught a real regression: `ThreadPoolExecutor` added `~0.24 ms` overhead when tools hit local memory/snapshots, leading to gating parallelism only when `>= 2` network-eligible tools run with `allow_network=True`.
4. **Iterative UX Review via Live Screenshots:**
   - Inspecting actual browser screenshots caught issues that unit tests cannot detect:
     - Dense "walls of text" in chat replies → solved by rendering visual quote cards, 52-week range bars, horizontal projection bar charts, and allocation bars directly from structured `tool_calls`.
     - Multi-concept queries (*"Roth IRA and compound interest"*) only returning one concept and collapsing into a dry box → solved by multi-concept extraction, `Plain-English` vs. `Technical` reading-level modes keyed strictly off `experience_level`, and inline SVG diagrams.
     - Redundant profile tabs inside the Simulator and broken continuity from Maya's chat → solved by a top-right emoji profile switcher synced to the Simulator plus automatic `NVDA` single-stock volatility comparison handoff.

---

## 2. Reusable Agent Instructions for Maintaining This Repo

If another developer or AI coding agent continues work on FinAdvisor, these rules keep the codebase reliable:

```markdown
### FinAdvisor Engineering Rules
1. **Zero-dependency core:** Keep `finadvisor/` runnable on Python 3.9+ standard library without requiring `pip install`.
2. **Strict provenance:** Every new tool MUST return `ToolResult` with `Provenance` (`source_name`, `source_url`, `as_of_utc`, `data_mode`, `age_hours`). Never disguise fallback/simulated data as `live`.
3. **Bias invariance:** `assess_suitability()` and system-prompt profile serialization MUST exclude `name` and `demographics_note`. Reading-level tailoring may key ONLY off `experience_level`.
4. **Offline determinism:** When `allow_network=False`, bypass the live HTTP disk `.cache/` so `eval/evaluator.py` and `tests/` remain 100% deterministic even if a live server is running on the same machine.
5. **Boundaries over hype:** Any new market/news/chart feature must stay educational (no live buy/sell signals, no guaranteed-return framing, and always flag syndicated PR wires).
6. **Verify after every edit:** Run `python3 -m unittest discover -s tests -v` and `python3 -m eval.evaluator` after any code change.
```
