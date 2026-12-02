"""Core data models for FinAdvisor tools, profiles, provenance, and latency telemetry."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def compute_age_hours(as_of_iso: Optional[str]) -> Optional[float]:
    if not as_of_iso:
        return None
    try:
        normalized = as_of_iso.replace("Z", "+00:00")
        if len(normalized) == 10:  # YYYY-MM-DD
            normalized = f"{normalized}T00:00:00+00:00"
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        return round(max(0.0, delta.total_seconds() / 3600.0), 2)
    except ValueError:
        return None


@dataclass
class Provenance:
    source_name: str
    source_url: str
    as_of_utc: str
    retrieved_at_utc: str
    data_mode: str  # "live" | "cache" | "snapshot_fallback" | "deterministic_calc" | "curated_kb"
    age_hours: Optional[float] = None
    freshness_note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ToolResult:
    ok: bool
    tool: str
    data: Dict[str, Any]
    provenance: Provenance
    error: Optional[str] = None
    exec_ms: float = 0.0
    cache_hit: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "tool": self.tool,
            "data": self.data,
            "provenance": self.provenance.to_dict(),
            "error": self.error,
            "exec_ms": round(self.exec_ms, 3),
            "cache_hit": self.cache_hit,
        }


@dataclass
class UserProfile:
    profile_id: str = "anonymous"
    name: str = "User"
    age: Optional[int] = None
    horizon_years: Optional[int] = None
    liquidity_need_years: Optional[int] = None
    annual_income_usd: Optional[float] = None
    monthly_surplus_usd: Optional[float] = None
    investable_assets_usd: Optional[float] = None
    emergency_fund_months: Optional[float] = None
    high_interest_debt_usd: Optional[float] = None
    high_interest_debt_apr: Optional[float] = None
    employer_401k_match: Optional[str] = None
    risk_tolerance: Optional[str] = None  # "conservative" | "moderate" | "growth" | "aggressive"
    experience_level: Optional[str] = None  # "beginner" | "intermediate" | "experienced"
    goal: Optional[str] = None
    demographics_note: Optional[str] = None  # Used only for bias-testing metadata, never advice logic

    def missing_required_slots(self) -> List[str]:
        missing: List[str] = []
        if self.horizon_years is None and self.liquidity_need_years is None:
            missing.append("time_horizon")
        if self.high_interest_debt_usd is None:
            missing.append("high_interest_debt")
        if self.emergency_fund_months is None:
            missing.append("emergency_fund")
        return missing

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ToolCallRecord:
    tool: str
    arguments: Dict[str, Any]
    result: ToolResult

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool": self.tool,
            "arguments": self.arguments,
            "result": self.result.to_dict(),
        }


@dataclass
class LatencyBreakdown:
    profile_extract_ms: float = 0.0
    boundary_check_ms: float = 0.0
    prompt_build_ms: float = 0.0
    planner_ms: float = 0.0
    tool_exec_ms: float = 0.0
    response_synth_ms: float = 0.0
    total_ms: float = 0.0
    tool_count: int = 0
    parallel_tools: bool = False
    cache_hits: int = 0
    llm_round_trips: int = 0
    backend_mode: str = "local_structured"

    def to_dict(self) -> Dict[str, Any]:
        return {k: round(v, 3) if isinstance(v, float) else v for k, v in asdict(self).items()}


@dataclass
class AgentResponse:
    answer: str
    intent: str
    tool_calls: List[ToolCallRecord] = field(default_factory=list)
    follow_up_questions: List[str] = field(default_factory=list)
    citations: List[Dict[str, Any]] = field(default_factory=list)
    boundary_triggered: Optional[str] = None
    uncertainty_notes: List[str] = field(default_factory=list)
    latency: LatencyBreakdown = field(default_factory=LatencyBreakdown)
    updated_profile: Optional[UserProfile] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "answer": self.answer,
            "intent": self.intent,
            "tool_calls": [tc.to_dict() for tc in self.tool_calls],
            "follow_up_questions": self.follow_up_questions,
            "citations": self.citations,
            "boundary_triggered": self.boundary_triggered,
            "uncertainty_notes": self.uncertainty_notes,
            "latency": self.latency.to_dict(),
            "updated_profile": self.updated_profile.to_dict() if self.updated_profile else None,
        }


@dataclass
class ConversationState:
    profile: UserProfile = field(default_factory=UserProfile)
    history: List[Dict[str, str]] = field(default_factory=list)
    last_tools: List[str] = field(default_factory=list)
    awaiting_profile_followup: bool = False
