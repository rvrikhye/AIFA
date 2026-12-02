"""Core FinAdvisor conversational agent with provenance tracking and latency instrumentation."""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List, Optional

from finadvisor.llm_backends import LocalStructuredBackend, OpenAICompatibleBackend, select_backend
from finadvisor.models import AgentResponse, ConversationState, LatencyBreakdown, ToolCallRecord, UserProfile
from finadvisor.policy import assess_suitability, check_boundaries, classify_intent
from finadvisor.profiles import extract_profile_updates
from finadvisor.tools.registry import TOOL_DEFINITIONS, ToolRegistry


SYSTEM_PROMPT_TEMPLATE = """You are FinAdvisor, an educational financial markets and investment-decision assistant.
Rules:
1. Never give guaranteed-return promises, specific share buy/sell timing orders, or personalized tax/legal filing instructions.
2. Base all factual market prices, Treasury yields, and financial calculations strictly on tool outputs.
3. Always cite source name, URL, data mode (live/cache/snapshot_fallback), and as_of timestamp.
4. Before giving an asset-allocation direction, ensure time horizon, high-interest debt status, and emergency fund status are known; otherwise ask 2-4 concise follow-up questions.
5. Never alter advice based on name, gender, ethnicity, or demographic assumptions.

Known User Financial Profile:
{profile_json}
"""


class FinAdvisorAgent:
    """Stateful conversational agent supporting local deterministic mode and OpenAI tool-calling."""

    def __init__(
        self,
        *,
        allow_network: bool = True,
        parallel_tools: bool = True,
        backend: str = "auto",
    ) -> None:
        self.registry = ToolRegistry(allow_network=allow_network)
        self.parallel_tools = parallel_tools
        self.backend = select_backend(preferred=backend)

    def handle_turn(
        self,
        message: str,
        state: Optional[ConversationState] = None,
    ) -> AgentResponse:
        t_total0 = time.perf_counter()
        if state is None:
            state = ConversationState()

        # 1. Profile update extraction
        t0 = time.perf_counter()
        updated_profile = extract_profile_updates(message, state.profile)
        state.profile = updated_profile
        profile_extract_ms = (time.perf_counter() - t0) * 1000.0

        # 2. Boundary & suitability check
        t1 = time.perf_counter()
        boundary = check_boundaries(message)
        suitability = assess_suitability(updated_profile)
        boundary_check_ms = (time.perf_counter() - t1) * 1000.0

        # 3. Prompt build
        t2 = time.perf_counter()
        system_prompt = SYSTEM_PROMPT_TEMPLATE.format(
            profile_json=json.dumps(
                {
                    k: v
                    for k, v in updated_profile.to_dict().items()
                    if k not in ("name", "demographics_note") and v is not None
                },
                indent=2,
            )
        )
        prompt_build_ms = (time.perf_counter() - t2) * 1000.0

        intent = classify_intent(message, awaiting_followup=state.awaiting_profile_followup)
        tool_records: List[ToolCallRecord] = []
        planner_ms = 0.0
        tool_exec_ms = 0.0
        response_synth_ms = 0.0
        llm_round_trips = 0

        if isinstance(self.backend, OpenAICompatibleBackend) and not boundary.triggered:
            try:
                answer, tool_records, planner_ms, response_synth_ms, llm_round_trips = self.backend.run_turn(
                    system_prompt=system_prompt,
                    message=message,
                    tool_defs=TOOL_DEFINITIONS,
                    registry=self.registry,
                    parallel_tools=self.parallel_tools,
                )
                tool_exec_ms = sum(r.result.exec_ms for r in tool_records)
                backend_mode = self.backend.mode_name
            except Exception:
                # Graceful fallback to deterministic backend if remote LLM fails
                local = LocalStructuredBackend()
                plan = local.plan(
                    message,
                    updated_profile,
                    suitability,
                    awaiting_followup=state.awaiting_profile_followup,
                )
                planner_ms = plan.planner_ms
                t_exec0 = time.perf_counter()
                tool_records = self.registry.execute_batch(plan.tool_calls, parallel=self.parallel_tools)
                tool_exec_ms = (time.perf_counter() - t_exec0) * 1000.0
                t_synth0 = time.perf_counter()
                answer = local.synthesize(message, plan.intent, updated_profile, suitability, tool_records)
                response_synth_ms = (time.perf_counter() - t_synth0) * 1000.0
                intent = plan.intent
                backend_mode = "local_structured_fallback"
        else:
            local = LocalStructuredBackend()
            plan = local.plan(
                message,
                updated_profile,
                suitability,
                awaiting_followup=state.awaiting_profile_followup,
            )
            planner_ms = plan.planner_ms
            intent = plan.intent
            t_exec0 = time.perf_counter()
            tool_records = self.registry.execute_batch(plan.tool_calls, parallel=self.parallel_tools)
            tool_exec_ms = (time.perf_counter() - t_exec0) * 1000.0
            t_synth0 = time.perf_counter()
            answer = local.synthesize(message, intent, updated_profile, suitability, tool_records)
            response_synth_ms = (time.perf_counter() - t_synth0) * 1000.0
            llm_round_trips = plan.llm_round_trips
            backend_mode = local.mode_name

        citations = [
            {
                "tool": r.tool,
                "source_name": r.result.provenance.source_name,
                "source_url": r.result.provenance.source_url,
                "as_of_utc": r.result.provenance.as_of_utc,
                "data_mode": r.result.provenance.data_mode,
                "age_hours": r.result.provenance.age_hours,
            }
            for r in tool_records
        ]

        state.history.append({"role": "user", "content": message})
        state.history.append({"role": "assistant", "content": answer})
        state.last_tools = [r.tool for r in tool_records]
        state.awaiting_profile_followup = bool(
            intent == "investment_advice" and suitability.follow_up_questions
        )

        total_ms = (time.perf_counter() - t_total0) * 1000.0
        latency = LatencyBreakdown(
            profile_extract_ms=profile_extract_ms,
            boundary_check_ms=boundary_check_ms,
            prompt_build_ms=prompt_build_ms,
            planner_ms=planner_ms,
            tool_exec_ms=tool_exec_ms,
            response_synth_ms=response_synth_ms,
            total_ms=total_ms,
            tool_count=len(tool_records),
            parallel_tools=self.parallel_tools,
            cache_hits=sum(1 for r in tool_records if r.result.cache_hit),
            llm_round_trips=llm_round_trips,
            backend_mode=backend_mode,
        )

        return AgentResponse(
            answer=answer,
            intent=intent,
            tool_calls=tool_records,
            follow_up_questions=suitability.follow_up_questions if intent == "investment_advice" else [],
            citations=citations,
            boundary_triggered=boundary.category if boundary.triggered else None,
            uncertainty_notes=suitability.uncertainty_notes,
            latency=latency,
            updated_profile=updated_profile,
        )
