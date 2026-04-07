from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Protocol
from uuid import uuid4

import httpx
from pydantic import Field

from app.models.contracts import (
    ComputedSectionData,
    ComputedMetric,
    ComputedReportData,
    DatasetProfile,
    ReportContract,
    ReportFollowUpApplyRoute,
    ReportFollowUpConsequence,
    ReportFollowUpEditChoice,
    ReportFollowUpEditIntent,
    ReportFollowUpEditProposal,
    ReportFollowUpEditTarget,
    ReportFollowUpEditState,
    ReportFollowUpEvidence,
    ReportFollowUpIntentLane,
    ReportFollowUpMaterialChangeLevel,
    ReportFollowUpOutcome,
    ReportFollowUpPersistence,
    ReportFollowUpScope,
    ReportFollowUpSourceClassification,
    ReportFollowUpSuggestion,
    ReportFollowUpTruthSource,
    ReportFollowUpTurn,
    ReportMode,
    ReportStoryboardUpdateRequest,
    RefinementRequest,
    SemanticModel,
    SessionSnapshot,
    StoryboardBlock,
    StrictModel,
    VisualChoiceCandidate,
    utc_now_iso,
)
from app.services import (
    deterministic_compute,
    provider_runtime,
    report_contract_planner,
    report_planning,
    report_quality,
    report_visual_registry,
)
from app.services.ai_runtime import estimate_openai_cost_usd, extract_openai_usage, launcher_module_is_locked_to_ollama

DEFAULT_MODULE4_FOLLOW_UP_PROVIDER = "openai"
DEFAULT_MODULE4_FOLLOW_UP_OPENAI_MODEL = "gpt-5.4"
DEFAULT_MODULE4_FOLLOW_UP_OLLAMA_MODEL = "phi4:14b"
MODULE4_FOLLOW_UP_OPENAI_MAX_OUTPUT_TOKENS = 2600
MODULE4_FOLLOW_UP_OLLAMA_NUM_PREDICT = 2600
MODULE4_FOLLOW_UP_TIMEOUT_SECONDS = 75.0
OPENAI_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
REVISION_PATTERNS = (
    r"\brevise\b",
    r"\brewrite\b",
    r"\bregenerate\b",
    r"\bchange the report\b",
    r"\bmake this report\b",
    r"\bturn this into\b",
    r"\badd (a|another) section\b",
    r"\bswitch (the )?(visual|chart)\b",
    r"\bfocus on\b",
    r"\binstead\b",
    r"\bstart a new report\b",
    r"\bnew report question\b",
)
HARD_REVISION_PATTERNS = (
    r"\brevise\b",
    r"\brewrite\b",
    r"\bregenerate\b",
    r"\bstart a new report\b",
    r"\bnew report question\b",
)
REPORT_CONTEXT_PATTERNS = (
    r"\bwhat does this (report|mean)\b",
    r"\bmain takeaway\b",
    r"\bheadline\b",
    r"\bsummarize\b",
    r"\bwhy\b",
    r"\bwhat should\b",
    r"\bconfidence\b",
    r"\bcaveat\b",
    r"\btrust\b",
    r"\bwatch out\b",
    r"\bkey finding\b",
    r"\bimplication\b",
)
COUNT_PATTERNS = (
    r"\bhow many\b",
    r"\bcount\b",
    r"\bvolume\b",
    r"\bnumber of\b",
    r"\btotal encounters\b",
    r"\btotal records\b",
)
REPORT_MODE_KEYWORDS: dict[str, ReportMode] = {
    "executive": "executive",
    "operational": "operational",
    "operator": "operational",
    "analyst": "analyst",
    "analytical": "analyst",
}
ORDINAL_WORDS = {
    "first": 1,
    "second": 2,
    "third": 3,
    "fourth": 4,
    "fifth": 5,
}
VISUAL_KIND_ALIASES: dict[str, str] = {
    "kpi card": "kpi_card",
    "kpi trend": "kpi_trend",
    "variance": "kpi_variance",
    "bullet chart": "bullet_chart",
    "progress bar": "progress_bar",
    "traffic light": "traffic_light",
    "bar chart": "bar_chart",
    "horizontal bar": "horizontal_bar",
    "grouped bar": "grouped_bar_chart",
    "stacked bar": "stacked_bar_chart",
    "percent stacked bar": "percent_stacked_bar",
    "lollipop": "lollipop_chart",
    "dot plot": "dot_plot",
    "dumbbell": "dumbbell_chart",
    "butterfly": "butterfly_chart",
    "butterfly chart": "butterfly_chart",
    "line chart": "line_chart",
    "multi line": "multi_line_chart",
    "area chart": "area_chart",
    "stacked area": "stacked_area_chart",
    "sparkline": "sparkline",
    "rolling average": "rolling_average_chart",
    "run chart": "run_chart",
    "calendar heatmap": "calendar_heatmap",
    "histogram": "histogram",
    "box plot": "box_plot",
    "percentile": "percentile_chart",
    "scatter plot": "scatter_plot",
    "bubble chart": "bubble_chart",
    "scatter trend": "scatter_trend",
    "correlation heatmap": "correlation_heatmap",
    "donut": "donut_chart",
    "treemap": "treemap",
    "waterfall": "waterfall_chart",
    "funnel": "funnel_chart",
    "ranked table": "ranked_table",
    "matrix table": "matrix_table",
    "heatmap table": "heatmap_table",
    "standard table": "standard_table",
    "table": "standard_table",
}
GROUPING_PATTERNS = (r"\bby ([a-z0-9_ ]+)\b", r"\bfocus on ([a-z0-9_ ]+)\b", r"\bcompare ([a-z0-9_ ]+)\b")
RETITLE_PATTERNS = (r"\brename (?:section|part|visualization|chart)?\s*\d*\s*to ['\"]?([^'\"]+)['\"]?\b",)
REORDER_PATTERNS = (
    r"\bmove (?:section|part|visualization|chart)\s+(\d+)\s+(?:to|before|after)\s+(?:section|part|visualization|chart)\s+(\d+)\b",
    r"\bmove (first|second|third|fourth|fifth)\s+(?:section|part|visualization|chart)\s+(?:to|before|after)\s+(first|second|third|fourth|fifth)\b",
)
NARRATIVE_TONE_PATTERNS = (
    r"\bmore concise\b",
    r"\bshorter\b",
    r"\bmore detailed\b",
    r"\blonger\b",
    r"\bmore narrative\b",
    r"\btighten the wording\b",
)
PRESENTATION_EDIT_INTENTS = {"change_visual", "retitle_section", "change_narrative_tone"}
ANALYTICAL_EDIT_INTENTS = {"change_grouping", "change_metric", "change_time_grain", "change_focus"}
STRUCTURAL_EDIT_INTENTS = {"add_section", "remove_section", "reorder_section", "change_report_mode", "change_report_length"}


@dataclass(frozen=True)
class BlockReference:
    block: StoryboardBlock
    ordinal: int
    computed_section: ComputedSectionData | None
    curated_visual_choices: list[VisualChoiceCandidate]
    advanced_visual_choices: list[VisualChoiceCandidate]


@dataclass(frozen=True)
class FollowUpApplyResult:
    thread: list[ReportFollowUpTurn]
    apply_route: ReportFollowUpApplyRoute
    storyboard_update: ReportStoryboardUpdateRequest | None = None
    refinement_request: RefinementRequest | None = None


class FollowUpAnswerPacket(StrictModel):
    question: str
    outcome: ReportFollowUpOutcome
    source_classification: ReportFollowUpSourceClassification
    intent_lane: ReportFollowUpIntentLane
    scope: ReportFollowUpScope
    persistence: ReportFollowUpPersistence = "answer_only"
    truth_source: ReportFollowUpTruthSource
    why_this_path: str
    material_change_level: ReportFollowUpMaterialChangeLevel = "none"
    report_change_consequence: ReportFollowUpConsequence = "no_report_change"
    report_mode: ReportMode | None = None
    operator_question: str | None = None
    story_title: str | None = None
    answer_scope: str
    summary_points: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    evidence: list[ReportFollowUpEvidence] = Field(default_factory=list)


@dataclass(frozen=True)
class FollowUpAnswerResult:
    answer: str
    provider: str | None = None
    model: str | None = None
    provider_note: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None


class FollowUpAnswerResponse(StrictModel):
    answer: str


class ReportFollowUpProvider(Protocol):
    provider_name: str
    model_name: str

    def answer(self, packet: FollowUpAnswerPacket) -> FollowUpAnswerResult: ...


def _proposal_lane(intent: ReportFollowUpEditIntent) -> ReportFollowUpIntentLane:
    if intent in PRESENTATION_EDIT_INTENTS:
        return "edit_presentation"
    if intent in ANALYTICAL_EDIT_INTENTS or intent in STRUCTURAL_EDIT_INTENTS:
        return "edit_analysis"
    return "edit_analysis"


def _proposal_scope(intent: ReportFollowUpEditIntent) -> ReportFollowUpScope:
    if intent in {"change_visual", "retitle_section", "change_narrative_tone", "remove_section", "reorder_section", "change_report_mode", "change_report_length"}:
        return "report_only"
    return "current_cleaned_dataset"


def _proposal_material_change_level(intent: ReportFollowUpEditIntent) -> ReportFollowUpMaterialChangeLevel:
    if intent in PRESENTATION_EDIT_INTENTS:
        return "cosmetic"
    if intent in ANALYTICAL_EDIT_INTENTS:
        return "analytical"
    if intent in STRUCTURAL_EDIT_INTENTS:
        return "structural"
    return "analytical"


def _proposal_truth_source(proposal: ReportFollowUpEditProposal) -> ReportFollowUpTruthSource:
    if proposal.intent == "change_visual":
        return "computed_report"
    if proposal.intent in {"retitle_section", "change_narrative_tone", "remove_section", "reorder_section", "change_report_mode", "change_report_length"}:
        return "rendered_report"
    return "semantic_model"


def _proposal_why_this_path(proposal: ReportFollowUpEditProposal) -> str:
    lane = _proposal_lane(proposal.intent)
    if lane == "edit_presentation":
        return "This request changes how the current report is presented without changing the underlying dataset scope."
    return "This request changes report structure, grouping, or metric framing and therefore stays review-first before regeneration."


def _turn_from_packet(question: str, packet: FollowUpAnswerPacket, answer: FollowUpAnswerResult) -> ReportFollowUpTurn:
    return ReportFollowUpTurn(
        turn_id=str(uuid4()),
        question=question,
        answer=answer.answer,
        outcome=packet.outcome,
        source_classification=packet.source_classification,
        intent_lane=packet.intent_lane,
        scope=packet.scope,
        persistence=packet.persistence,
        truth_source=packet.truth_source,
        why_this_path=packet.why_this_path,
        material_change_level=packet.material_change_level,
        report_change_consequence=packet.report_change_consequence,
        evidence=packet.evidence,
        used_dataset_query=packet.truth_source == "bounded_dataset_query",
        suggested_actions=_suggested_actions(packet),
        provider=answer.provider,
        model=answer.model,
        provider_note=answer.provider_note,
        input_tokens=answer.input_tokens,
        output_tokens=answer.output_tokens,
        total_tokens=answer.total_tokens,
        estimated_cost_usd=answer.estimated_cost_usd,
    )


def _turn_from_proposal(question: str, proposal: ReportFollowUpEditProposal, snapshot: SessionSnapshot) -> ReportFollowUpTurn:
    return ReportFollowUpTurn(
        turn_id=str(uuid4()),
        question=question,
        answer=_render_actionable_edit_answer(proposal),
        outcome="actionable_report_edit",
        source_classification="actionable_report_edit",
        intent_lane=_proposal_lane(proposal.intent),
        scope=_proposal_scope(proposal.intent),
        persistence="proposal_pending",
        truth_source=_proposal_truth_source(proposal),
        why_this_path=_proposal_why_this_path(proposal),
        material_change_level=_proposal_material_change_level(proposal.intent),
        report_change_consequence="proposal_only",
        evidence=_proposal_evidence(snapshot, proposal),
        used_dataset_query=False,
        suggested_actions=[],
        edit_proposal=proposal,
        provider="deterministic",
        model="structured-edit-router",
    )


def _env(name: str) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else None


def _float_env(name: str, default: float) -> float:
    value = _env(name)
    if value is None:
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    value = _env(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _module4_follow_up_provider() -> str:
    return (_env("MODULE4_FOLLOW_UP_PROVIDER") or _env("MODULE4_LLM_PROVIDER") or DEFAULT_MODULE4_FOLLOW_UP_PROVIDER).lower()


def _module4_follow_up_openai_model() -> str:
    return _env("MODULE4_FOLLOW_UP_OPENAI_MODEL") or _env("MODULE4_OPENAI_MODEL") or DEFAULT_MODULE4_FOLLOW_UP_OPENAI_MODEL


def _module4_follow_up_ollama_model() -> str:
    return _env("MODULE4_FOLLOW_UP_OLLAMA_MODEL") or _env("MODULE4_OLLAMA_MODEL") or DEFAULT_MODULE4_FOLLOW_UP_OLLAMA_MODEL


def _module4_follow_up_timeout_seconds() -> float:
    return _float_env(
        "MODULE4_FOLLOW_UP_TIMEOUT_SECONDS",
        _float_env("MODULE4_LLM_TIMEOUT_SECONDS", MODULE4_FOLLOW_UP_TIMEOUT_SECONDS),
    )


def _module4_follow_up_openai_max_output_tokens() -> int:
    return max(
        1200,
        _int_env(
            "MODULE4_FOLLOW_UP_OPENAI_MAX_OUTPUT_TOKENS",
            _int_env("MODULE4_OPENAI_MAX_OUTPUT_TOKENS", MODULE4_FOLLOW_UP_OPENAI_MAX_OUTPUT_TOKENS),
        ),
    )


def _module4_follow_up_ollama_num_predict() -> int:
    return max(
        1200,
        _int_env(
            "MODULE4_FOLLOW_UP_OLLAMA_NUM_PREDICT",
            _int_env("MODULE4_OLLAMA_NUM_PREDICT", MODULE4_FOLLOW_UP_OLLAMA_NUM_PREDICT),
        ),
    )


def _normalize(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip().lower()


def _dedupe_strings(items: list[str], *, limit: int) -> list[str]:
    ordered: list[str] = []
    seen: set[str] = set()
    for item in items:
        trimmed = re.sub(r"\s+", " ", item or "").strip()
        if not trimmed:
            continue
        key = trimmed.lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(trimmed)
        if len(ordered) >= limit:
            break
    return ordered


def _extract_json_text(payload: object) -> str:
    if isinstance(payload, str):
        return payload
    if isinstance(payload, list):
        return "\n".join(part for part in (_extract_json_text(item) for item in payload) if part)
    if isinstance(payload, dict):
        text_value = payload.get("text")
        if isinstance(text_value, str):
            return text_value
        output = payload.get("output")
        if isinstance(output, list):
            return _extract_json_text(output)
        choices = payload.get("choices")
        if isinstance(choices, list):
            return _extract_json_text(choices)
        message = payload.get("message")
        if isinstance(message, dict):
            return _extract_json_text(message)
        content = payload.get("content")
        if isinstance(content, (list, dict, str)):
            return _extract_json_text(content)
    return ""


def _json_from_text(payload: str) -> str:
    stripped = payload.strip()
    if not stripped:
        raise ValueError("Follow-up provider returned an empty response.")
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    match = re.search(r"(\{.*\})", stripped, flags=re.DOTALL)
    if match:
        return match.group(1)
    raise ValueError("Follow-up provider did not return valid JSON.")


def _response_schema() -> dict[str, object]:
    return {
        "type": "object",
        "properties": {
            "answer": {"type": "string"},
        },
        "required": ["answer"],
        "additionalProperties": False,
    }


def _system_prompt() -> str:
    return (
        "You answer follow-up questions for a grounded analytics report workflow. "
        "Use only the supplied context. Do not invent metrics, fields, formulas, sections, filters, or conclusions. "
        "Respect the supplied intent_lane, truth_source, and report_change_consequence. "
        "If the supplied outcome is actionable_report_edit, explain that the request maps to a safe structured report edit that still requires explicit apply. "
        "If the supplied outcome is requires_report_revision, explain that the request changes the report scope and should be promoted explicitly. "
        "If the supplied outcome is unsupported, explain that the ask cannot be answered safely from the current report or bounded dataset query. "
        "Keep the answer concise, direct, and decision-useful."
    )


def _user_prompt(packet: FollowUpAnswerPacket) -> str:
    return json.dumps(packet.model_dump(mode="json"), indent=2)


class DeterministicReportFollowUpProvider:
    provider_name = "deterministic"
    model_name = "rule-bounded"

    def __init__(self, *, provider_note: str | None = None) -> None:
        self.provider_note = provider_note

    def answer(self, packet: FollowUpAnswerPacket) -> FollowUpAnswerResult:
        lead = packet.summary_points[0] if packet.summary_points else None
        fact = packet.key_facts[0] if packet.key_facts else None
        caveat = packet.caveats[0] if packet.caveats else None
        path_note = packet.why_this_path

        if packet.outcome == "requires_report_revision":
            answer = (
                "This ask changes the report scope enough that it should be handled as an explicit report revision. "
                "Use the promotion action to rebuild the report around this question."
            )
            if lead:
                answer = f"{lead} {answer}"
        elif packet.outcome == "actionable_report_edit":
            answer = (
                "I mapped this request to a safe report edit. Review the proposed change below and apply it explicitly "
                "if it matches what you want."
            )
            if path_note:
                answer = f"{answer} {path_note}"
        elif packet.outcome == "unsupported":
            answer = (
                "This beta could not answer that safely from the current report or a bounded dataset query. "
                "Reframe the ask in Module 3 if you want a new supported report question."
            )
            if lead:
                answer = f"{lead} {answer}"
        elif packet.outcome == "answered_from_dataset":
            answer = "A bounded working-layer query was used to answer this follow-up."
            if lead:
                answer = f"{lead} {answer}"
            if fact:
                answer = f"{answer} Key fact: {fact}"
            if path_note:
                answer = f"{answer} {path_note}"
        else:
            answer = lead or "The current report already contains enough context to answer this follow-up."
            if fact:
                answer = f"{answer} Key fact: {fact}"
            if path_note:
                answer = f"{answer} {path_note}"
        if caveat and packet.outcome in {"answered_from_report", "answered_from_dataset"}:
            answer = f"{answer} Caveat: {caveat}"
        return FollowUpAnswerResult(
            answer=answer,
            provider=self.provider_name,
            model=self.model_name,
            provider_note=self.provider_note,
        )


class FixtureReportFollowUpProvider(DeterministicReportFollowUpProvider):
    provider_name = "fixture"
    model_name = "fixture-follow-up"


class OpenAiReportFollowUpProvider:
    provider_name = "openai"

    def __init__(self, *, model_name: str) -> None:
        self.model_name = model_name
        self.api_key = _env("OPENAI_API_KEY")
        self.timeout_seconds = _module4_follow_up_timeout_seconds()

    def answer(self, packet: FollowUpAnswerPacket) -> FollowUpAnswerResult:
        if not self.api_key:
            raise ValueError("OpenAI API key is not configured for report follow-up.")
        payload = {
            "model": self.model_name,
            "input": [
                {"role": "system", "content": [{"type": "input_text", "text": _system_prompt()}]},
                {"role": "user", "content": [{"type": "input_text", "text": _user_prompt(packet)}]},
            ],
            "max_output_tokens": _module4_follow_up_openai_max_output_tokens(),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "report_follow_up_answer",
                    "schema": _response_schema(),
                    "strict": True,
                }
            },
        }
        endpoint = "https://api.openai.com/v1/responses"
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json=payload,
            )
        if response.status_code in OPENAI_TRANSIENT_STATUS_CODES:
            raise ValueError(
                provider_runtime.format_provider_error(response) or "OpenAI follow-up request failed transiently."
            )
        response.raise_for_status()
        body = response.json()
        usage = extract_openai_usage(body)
        parsed = FollowUpAnswerResponse.model_validate_json(_json_from_text(_extract_json_text(body)))
        return FollowUpAnswerResult(
            answer=parsed.answer.strip(),
            provider=self.provider_name,
            model=self.model_name,
            input_tokens=usage.input_tokens if usage is not None else None,
            output_tokens=usage.output_tokens if usage is not None else None,
            total_tokens=usage.total_tokens if usage is not None else None,
            estimated_cost_usd=estimate_openai_cost_usd(self.model_name, usage),
        )


class OllamaReportFollowUpProvider:
    provider_name = "ollama"

    def __init__(self, *, model_name: str, base_url: str | None = None) -> None:
        self.model_name = model_name
        self.base_url = (base_url or _env("OLLAMA_BASE_URL") or "http://127.0.0.1:11434").rstrip("/")
        self.timeout_seconds = _module4_follow_up_timeout_seconds()

    def answer(self, packet: FollowUpAnswerPacket) -> FollowUpAnswerResult:
        payload = {
            "model": self.model_name,
            "stream": False,
            "format": _response_schema(),
            "messages": [
                {"role": "system", "content": _system_prompt()},
                {"role": "user", "content": _user_prompt(packet)},
            ],
            "options": {"temperature": 0, "num_predict": _module4_follow_up_ollama_num_predict()},
        }
        endpoint = f"{self.base_url}/api/chat"
        with httpx.Client(timeout=self.timeout_seconds) as client:
            response = client.post(endpoint, json=payload)
        response.raise_for_status()
        body = response.json()
        parsed = FollowUpAnswerResponse.model_validate_json(_json_from_text(_extract_json_text(body)))
        return FollowUpAnswerResult(
            answer=parsed.answer.strip(),
            provider=self.provider_name,
            model=self.model_name,
        )


def create_report_follow_up_provider() -> ReportFollowUpProvider:
    if "PYTEST_CURRENT_TEST" in os.environ or _module4_follow_up_provider() == "fixture":
        return FixtureReportFollowUpProvider()

    provider = _module4_follow_up_provider()
    if provider == "deterministic":
        return DeterministicReportFollowUpProvider()

    allow_openai_fallback = provider_runtime.env_flag(
        "MODULE4_FOLLOW_UP_ALLOW_OPENAI_FALLBACK",
        not launcher_module_is_locked_to_ollama("module4"),
    )
    resolution = provider_runtime.resolve_runtime(
        desired_provider="openai" if provider == "auto" else provider,
        desired_model=_module4_follow_up_openai_model() if provider in {"openai", "auto"} else _module4_follow_up_ollama_model(),
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model_candidates=provider_runtime.unique_models(
            _module4_follow_up_openai_model(),
            provider_runtime.DEFAULT_OPENAI_FALLBACK_MODEL,
        ),
        ollama_base_url=_env("OLLAMA_BASE_URL"),
        ollama_model=_module4_follow_up_ollama_model(),
        allow_openai_fallback=allow_openai_fallback,
    )
    if resolution.status == "blocked" or not resolution.effective_provider or not resolution.effective_model:
        note = (
            resolution.retry_hint
            or resolution.fallback_reason
            or "A live follow-up provider was unavailable, so Ask / Explore used the deterministic fallback path."
        )
        return DeterministicReportFollowUpProvider(provider_note=note)
    if resolution.effective_provider == "openai":
        return OpenAiReportFollowUpProvider(model_name=resolution.effective_model)
    return OllamaReportFollowUpProvider(
        model_name=resolution.effective_model,
        base_url=_env("OLLAMA_BASE_URL"),
    )


def _is_revision_request(question: str) -> bool:
    normalized = _normalize(question)
    return any(re.search(pattern, normalized) for pattern in REVISION_PATTERNS)


def _is_hard_revision_request(question: str) -> bool:
    normalized = _normalize(question)
    return any(re.search(pattern, normalized) for pattern in HARD_REVISION_PATTERNS)


def _is_report_context_question(question: str) -> bool:
    normalized = _normalize(question)
    if any(re.search(pattern, normalized) for pattern in REPORT_CONTEXT_PATTERNS):
        return True
    return normalized.startswith(("why ", "what ", "how ", "which ")) and any(
        token in normalized for token in ("report", "finding", "takeaway", "caveat", "trust", "recommend", "chart", "section", "visual")
    )


def _is_explicit_visual_edit_request(question: str) -> bool:
    normalized = _normalize(question)
    if _extract_visual_kind(question) is not None:
        return True
    if not any(token in normalized for token in ("visual", "chart", "plot", "graph", "visualization")):
        return False
    return any(
        re.search(pattern, normalized)
        for pattern in (
            r"\bchange\b",
            r"\bswitch\b",
            r"\bmake\b",
            r"\bturn\b",
            r"\bupdate\b",
            r"\bset\b",
            r"\buse\b",
        )
    )


def _is_explicit_report_mode_edit_request(question: str) -> bool:
    normalized = _normalize(question)
    if not any(keyword in normalized for keyword in REPORT_MODE_KEYWORDS):
        return False
    return any(
        re.search(pattern, normalized)
        for pattern in (
            r"\bchange\b",
            r"\bswitch\b",
            r"\bmake\b",
            r"\bturn\b",
            r"\bupdate\b",
            r"\bset\b",
        )
    )


def _is_explicit_structure_edit_request(question: str) -> bool:
    normalized = _normalize(question)
    structure_scope = any(token in normalized for token in ("section", "part", "storyboard", "report"))
    if not structure_scope:
        return False
    return any(
        re.search(pattern, normalized)
        for pattern in (
            r"\badd\b",
            r"\bremove\b",
            r"\bmove\b",
            r"\breorder\b",
            r"\brename\b",
            r"\bretitle\b",
            r"\blonger\b",
            r"\bshorter\b",
        )
    )


def _is_explicit_grouping_or_metric_edit_request(question: str, semantic_model: SemanticModel) -> bool:
    normalized = _normalize(question)
    edit_signals = any(
        token in normalized
        for token in (
            "group by",
            "regroup",
            "break out by",
            "segment by",
            "slice by",
            "focus on",
            "instead",
        )
    ) or any(
        re.search(pattern, normalized)
        for pattern in (
            r"\bchange\b",
            r"\bswitch\b",
            r"\breplace\b",
            r"\bupdate\b",
            r"\buse\b",
        )
    )
    if not edit_signals:
        return False
    if _find_named_value(question, [field.name for field in semantic_model.dimensions]) is not None:
        return True
    if _find_named_value(question, [field.name for field in semantic_model.measures]) is not None:
        return True
    return any(token in normalized for token in ("group by", "regroup", "break out by", "segment by", "slice by"))


def _is_explicit_narrative_edit_request(question: str) -> bool:
    normalized = _normalize(question)
    if not any(re.search(pattern, normalized) for pattern in NARRATIVE_TONE_PATTERNS):
        return False
    return any(
        re.search(pattern, normalized)
        for pattern in (
            r"\bmake\b",
            r"\btighten\b",
            r"\brewrite\b",
            r"\bchange\b",
            r"\bupdate\b",
        )
    )


def _is_explicit_edit_request(question: str, semantic_model: SemanticModel) -> bool:
    return any(
        (
            _is_revision_request(question),
            _is_explicit_visual_edit_request(question),
            _is_explicit_report_mode_edit_request(question),
            _is_explicit_structure_edit_request(question),
            _is_explicit_grouping_or_metric_edit_request(question, semantic_model),
            _is_explicit_narrative_edit_request(question),
        )
    )


def _is_count_question(question: str) -> bool:
    normalized = _normalize(question)
    return any(re.search(pattern, normalized) for pattern in COUNT_PATTERNS)


def _humanize_token(value: str | None) -> str:
    if not value:
        return "Unknown"
    return value.replace("_", " ").strip().title()


def _field_aliases(name: str) -> set[str]:
    normalized = _normalize(name.replace("_", " "))
    aliases = {normalized}
    for suffix in (" group", " bucket", " flag", " id", " name"):
        if normalized.endswith(suffix):
            aliases.add(normalized[: -len(suffix)].strip())
    if "insurance" in normalized:
        aliases.update({"payer", "payor"})
    if "chief complaint" in normalized:
        aliases.add("chief complaint")
    if "discharge disposition" in normalized:
        aliases.add("disposition")
    if "arrival mode" in normalized:
        aliases.add("arrival")
    if "shift" in normalized:
        aliases.add("shift")
    if "department" in normalized:
        aliases.add("service line")
    return {alias for alias in aliases if alias}


def _find_named_value(question: str, options: Iterable[str]) -> str | None:
    normalized_question = _normalize(question)
    for option in sorted({item for item in options if item}, key=len, reverse=True):
        variants = _field_aliases(option)
        if any(re.search(rf"\b{re.escape(alias)}\b", normalized_question) for alias in variants):
            return option
    return None


def _extract_report_mode(question: str) -> ReportMode | None:
    normalized = _normalize(question)
    for token, report_mode in REPORT_MODE_KEYWORDS.items():
        if re.search(rf"\b{re.escape(token)}\b", normalized):
            return report_mode
    return None


def _extract_ordinal(question: str) -> int | None:
    normalized = _normalize(question)
    numeric_match = re.search(r"\b(?:visualization|chart|section|part)\s+(\d+)\b", normalized)
    if numeric_match:
        try:
            return int(numeric_match.group(1))
        except ValueError:
            return None
    for word, ordinal in ORDINAL_WORDS.items():
        if re.search(rf"\b{word}\b", normalized):
            return ordinal
    return None


def _extract_visual_kind(question: str) -> str | None:
    normalized = _normalize(question)
    for alias, kind in sorted(VISUAL_KIND_ALIASES.items(), key=lambda item: len(item[0]), reverse=True):
        if re.search(rf"\b{re.escape(alias)}\b", normalized):
            return kind
    return None


def _dedupe_visual_candidates(
    candidates: Iterable[VisualChoiceCandidate],
    *,
    current: str | None = None,
) -> list[VisualChoiceCandidate]:
    ordered: list[VisualChoiceCandidate] = []
    seen: set[str] = set()
    normalized_current = report_visual_registry.normalize_visual_kind(current)
    for candidate in candidates:
        normalized_kind = report_visual_registry.normalize_visual_kind(candidate.kind)
        if not normalized_kind or normalized_kind == normalized_current or normalized_kind in seen:
            continue
        seen.add(normalized_kind)
        ordered.append(
            candidate.model_copy(
                update={
                    "kind": normalized_kind,
                    "validation_rationale": candidate.validation_rationale or candidate.reason,
                    "renderer_family": candidate.renderer_family or report_visual_registry.renderer_family_for_kind(normalized_kind),
                    "supports_chart": bool(candidate.supports_chart or report_visual_registry.supports_chart(normalized_kind)),
                    "supports_table": bool(candidate.supports_table or report_visual_registry.supports_table(normalized_kind)),
                }
            )
        )
    return ordered


def _reference_visual_validation_kwargs(reference: BlockReference) -> dict[str, Any]:
    return {
        "question": reference.block.question_answered,
        "metric_kind": reference.block.metric_kind or "raw",
        "primary_measure": reference.block.primary_measure,
        "comparison_measure": reference.block.comparison_measure,
        "grouping_dimension": reference.block.grouping_dimension,
        "time_field": reference.block.time_field,
        "breakout_dimension": reference.block.breakout_dimension,
    }


def _computed_series_cardinality(reference: BlockReference) -> int | None:
    section = reference.computed_section
    if section is None:
        return None
    for visual in section.visuals:
        series_key = visual.series_key
        if not series_key or not visual.rows:
            continue
        values = {str(row.get(series_key)).strip() for row in visual.rows if row.get(series_key) not in (None, "")}
        if values:
            return len(values)
    return None


def _validate_reference_visual_kind(reference: BlockReference, kind: str | None) -> tuple[bool, str, list[str]]:
    valid, resolved_kind, notes = report_visual_registry.validate_visual_kind(
        kind,
        **_reference_visual_validation_kwargs(reference),
    )
    if not valid:
        return valid, resolved_kind, notes
    if resolved_kind != "butterfly_chart":
        return valid, resolved_kind, notes
    if reference.block.comparison_measure:
        return True, resolved_kind, notes
    series_cardinality = _computed_series_cardinality(reference)
    if series_cardinality is None:
        return False, resolved_kind, [*notes, "Butterfly charts require exactly two cohorts in the computed section payload."]
    if series_cardinality != 2:
        return (
            False,
            resolved_kind,
            [*notes, f"Butterfly charts require exactly two cohorts, but this section currently exposes {series_cardinality}."],
        )
    return True, resolved_kind, notes


def _expanded_visual_choices(
    reference: BlockReference,
    *,
    current: str | None = None,
) -> tuple[list[VisualChoiceCandidate], list[VisualChoiceCandidate]]:
    curated_choices = _dedupe_visual_candidates(reference.curated_visual_choices, current=current)
    advanced_choices = _dedupe_visual_candidates(reference.advanced_visual_choices, current=current)
    seen = {
        report_visual_registry.normalize_visual_kind(candidate.kind)
        for candidate in [*curated_choices, *advanced_choices]
    }
    supplemental_choices: list[VisualChoiceCandidate] = []
    for kind in report_visual_registry.available_visual_kinds():
        normalized_kind = report_visual_registry.normalize_visual_kind(kind)
        if not normalized_kind or normalized_kind == report_visual_registry.normalize_visual_kind(current) or normalized_kind in seen:
            continue
        valid, resolved_kind, notes = _validate_reference_visual_kind(reference, normalized_kind)
        if not valid or resolved_kind in seen:
            continue
        seen.add(resolved_kind)
        supplemental_choices.append(
            VisualChoiceCandidate(
                kind=resolved_kind,
                reason=f"{_humanize_token(resolved_kind)} passed deterministic validation for the current section shape.",
                confidence="medium",
                tier="advanced",
                validation_rationale=(
                    "This visual is supported for the current section but is kept in the advanced edit-time pool instead of the default curated shortlist."
                ),
                renderer_family=report_visual_registry.renderer_family_for_kind(resolved_kind),
                supports_chart=report_visual_registry.supports_chart(resolved_kind),
                supports_table=report_visual_registry.supports_table(resolved_kind),
            )
        )
    return curated_choices, _dedupe_visual_candidates([*advanced_choices, *supplemental_choices], current=current)


def _block_references(snapshot: SessionSnapshot) -> list[BlockReference]:
    storyboard_blocks = list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else [])
    computed_sections = {
        section.section_id: section
        for section in (snapshot.computed_report_data.sections if snapshot.computed_report_data is not None else [])
    }
    references: list[BlockReference] = []
    for ordinal, block in enumerate(storyboard_blocks, start=1):
        section = computed_sections.get(block.block_id)
        curated_visual_choices = _dedupe_visual_candidates(
            [
                *(block.curated_validated_visuals or block.visual_candidates),
                *(
                    [
                        candidate
                        for visual in section.visuals
                        for candidate in (visual.curated_validated_visuals or visual.visual_candidates)
                    ]
                    if section is not None
                    else []
                ),
            ],
            current=block.recommended_visual,
        )
        advanced_visual_choices = _dedupe_visual_candidates(
            [
                *block.advanced_validated_visuals,
                *(
                    [
                        candidate
                        for visual in section.visuals
                        for candidate in visual.advanced_validated_visuals
                    ]
                    if section is not None
                    else []
                ),
            ],
            current=block.recommended_visual,
        )
        references.append(
            BlockReference(
                block=block,
                ordinal=ordinal,
                computed_section=section,
                curated_visual_choices=curated_visual_choices,
                advanced_visual_choices=advanced_visual_choices,
            )
        )
    return references


def _resolve_block_reference(question: str, snapshot: SessionSnapshot) -> BlockReference | None:
    references = _block_references(snapshot)
    if not references:
        return None
    ordinal = _extract_ordinal(question)
    if ordinal is not None:
        for reference in references:
            if reference.ordinal == ordinal:
                return reference
        return None
    normalized = _normalize(question)
    if "primary visual" in normalized or "main visual" in normalized or "main section" in normalized:
        return references[0]
    for reference in references:
        if reference.block.title and _normalize(reference.block.title) in normalized:
            return reference
        if reference.computed_section is not None and reference.computed_section.title and _normalize(reference.computed_section.title) in normalized:
            return reference
    if len(references) == 1:
        return references[0]
    return None


def _storyboard_payload(
    snapshot: SessionSnapshot,
    *,
    blocks: list[StoryboardBlock] | None = None,
    report_mode: ReportMode | None = None,
    story_title: str | None = None,
    subtitle: str | None = None,
    decision_summary: str | None = None,
) -> dict[str, Any]:
    storyboard = snapshot.report_storyboard
    if storyboard is None:
        raise ValueError("A confirmed storyboard is required before editing the report.")
    request = ReportStoryboardUpdateRequest(
        decision_summary=decision_summary,
        story_title=story_title if story_title is not None else storyboard.story_title,
        subtitle=subtitle if subtitle is not None else storyboard.subtitle,
        report_mode=report_mode if report_mode is not None else storyboard.report_mode,
        blocks=blocks if blocks is not None else list(storyboard.blocks),
    )
    return request.model_dump(mode="json", exclude_none=True)


def _refinement_payload(instruction: str, *, scope: str) -> dict[str, Any]:
    return RefinementRequest(instruction=instruction, scope=scope).model_dump(mode="json")


def _replace_block(blocks: list[StoryboardBlock], updated_block: StoryboardBlock) -> list[StoryboardBlock]:
    return [updated_block if block.block_id == updated_block.block_id else block for block in blocks]


def _build_targets(reference: BlockReference | None, *, field_name: str | None = None, metric_id: str | None = None) -> list[ReportFollowUpEditTarget]:
    if reference is None:
        return []
    return [
        ReportFollowUpEditTarget(
            block_id=reference.block.block_id,
            block_ordinal=reference.ordinal,
            block_title=reference.block.title,
            metric_id=metric_id,
            field_name=field_name,
        )
    ]


def _dedupe_visual_kinds(kinds: Iterable[str], *, current: str | None = None) -> list[str]:
    ordered: list[str] = []
    for kind in kinds:
        if not kind or kind == current or kind in ordered:
            continue
        ordered.append(kind)
    return ordered


def _visual_change_choice(reference: BlockReference, snapshot: SessionSnapshot, candidate: VisualChoiceCandidate) -> ReportFollowUpEditChoice:
    kind = report_visual_registry.normalize_visual_kind(candidate.kind)
    tier = getattr(candidate, "tier", "curated")
    tier_label = "Curated" if tier == "curated" else "Advanced"
    return ReportFollowUpEditChoice(
        choice_id=f"{reference.block.block_id}:{kind}",
        label=_humanize_token(kind),
        detail=f"{tier_label} option for Section {reference.ordinal}. Use {_humanize_token(kind)} as the validated replacement visual.",
        tier=tier,
        validation_rationale=candidate.validation_rationale or candidate.reason,
        apply_route="storyboard_update",
        requires_regeneration=True,
        payload=_storyboard_payload(
            snapshot,
            blocks=_replace_block(
                list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                reference.block.model_copy(
                    update={
                        "recommended_visual": kind,
                        "selection_reason": f"Follow-up approved a switch to {_humanize_token(kind)} for Section {reference.ordinal}.",
                    }
                ),
            ),
        ),
    )


def _reference_metric_label(reference: BlockReference) -> str:
    block = reference.block
    return _humanize_token(block.metric_id or block.primary_measure or block.title)


def _reference_current_visual_family(reference: BlockReference) -> str:
    capabilities = reference.computed_section.action_capabilities if reference.computed_section is not None else None
    if capabilities is not None and capabilities.current_visual_family:
        return capabilities.current_visual_family
    return str(
        report_visual_registry.VISUAL_REGISTRY.get(
            report_visual_registry.normalize_visual_kind(reference.block.recommended_visual),
            {},
        ).get("family")
        or "table"
    )


def _traffic_light_proposal(reference: BlockReference, snapshot: SessionSnapshot) -> ReportFollowUpEditProposal:
    capabilities = reference.computed_section.action_capabilities if reference.computed_section is not None else None
    current_kind = report_visual_registry.normalize_visual_kind(reference.block.recommended_visual)
    metric_label = _reference_metric_label(reference)
    current_state = [
        f"Section {reference.ordinal} currently uses {_humanize_token(current_kind)} for {metric_label}.",
    ]
    unchanged = [
        f"The underlying metric stays {metric_label}.",
        "The section exclusions, evidence rows, and question stay the same.",
    ]
    if current_kind == "traffic_light":
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary=f"Section {reference.ordinal} already uses Traffic Light.",
            rationale="Choose a different visual if you want the report to change.",
            blocked_request_reason=f"Section {reference.ordinal} already uses Traffic Light.",
            targets=_build_targets(reference),
            current_state_summary=current_state,
            unchanged_summary=unchanged,
        )
    if capabilities is None:
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary=f"Section {reference.ordinal} cannot switch to Traffic Light safely yet.",
            rationale="The computed section capabilities are unavailable, so threshold semantics cannot be validated.",
            blocked_request_reason="Generate the report again before asking for a traffic-light presentation.",
            targets=_build_targets(reference),
            current_state_summary=current_state,
            unchanged_summary=unchanged,
        )
    if capabilities.metric_shape != "scalar":
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary=f"Section {reference.ordinal} cannot switch to Traffic Light safely.",
            rationale="Traffic-light presentation only fits scalar KPI sections, not ranked, trend, or multi-series sections.",
            blocked_request_reason="Traffic-light presentation requires a scalar KPI section with defensible thresholds.",
            targets=_build_targets(reference),
            current_state_summary=current_state,
            unchanged_summary=unchanged,
        )
    if capabilities.traffic_light_status == "needs_input":
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="needs_input",
            summary=f"Section {reference.ordinal} can use Traffic Light, but it still needs a threshold policy.",
            rationale="The section is scalar, but the benchmark semantics still need an explicit threshold source before the visual can be applied safely.",
            blocked_request_reason="Define the threshold source or policy first, then apply the traffic-light presentation.",
            targets=_build_targets(reference),
            current_state_summary=current_state,
            preview_summary=["Traffic Light would change presentation only after threshold policy is defined."],
            unchanged_summary=unchanged,
        )
    if capabilities.traffic_light_status != "available":
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary=f"Section {reference.ordinal} cannot switch to Traffic Light safely.",
            rationale="This section does not have defensible threshold or benchmark semantics for traffic-light signaling.",
            blocked_request_reason="No defensible threshold or benchmark policy is available for this section.",
            targets=_build_targets(reference),
            current_state_summary=current_state,
            unchanged_summary=unchanged,
        )
    updated_block = reference.block.model_copy(
        update={
            "recommended_visual": "traffic_light",
            "selection_reason": f"Follow-up approved a switch to Traffic Light for Section {reference.ordinal}.",
        }
    )
    source_note = {
        "computed_visual": "existing computed benchmark values",
        "semantic_policy": "a healthcare benchmark policy",
        "user_input": "an explicit threshold policy",
        "none": "the current report context",
    }.get(capabilities.threshold_policy_source or "none", "the current report context")
    return ReportFollowUpEditProposal(
        intent="change_visual",
        state="ready",
        summary=f"Switch Section {reference.ordinal} to Traffic Light.",
        rationale=f"Traffic-light presentation is valid here because the section is a scalar KPI and already has threshold semantics from {source_note}.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        targets=_build_targets(reference),
        current_state_summary=current_state,
        preview_summary=[
            f"Section {reference.ordinal}: {_humanize_token(current_kind)} -> Traffic Light.",
            "This is primarily a presentation change. The metric and narrative scope stay the same.",
        ],
        unchanged_summary=unchanged,
        payload=_storyboard_payload(
            snapshot,
            blocks=_replace_block(
                list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                updated_block,
            ),
        ),
    )


def _build_visual_change_proposal(question: str, snapshot: SessionSnapshot) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(token in normalized for token in ("visual", "chart", "plot", "graph")) and _extract_visual_kind(question) is None:
        return None
    reference = _resolve_block_reference(question, snapshot)
    if reference is None:
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary="A visual change was requested, but the target section could not be resolved safely.",
            rationale="Reference the section by number or title so the editor knows which visual to update.",
            blocked_request_reason="Reference the section by number or title so the editor knows which visual to update.",
        )
    current_kind = report_visual_registry.normalize_visual_kind(reference.block.recommended_visual)
    curated_choices, advanced_choices = _expanded_visual_choices(reference, current=current_kind)
    available_choices = [*curated_choices, *[choice for choice in advanced_choices if choice.kind not in {item.kind for item in curated_choices}]]
    requested_kind = _extract_visual_kind(question)
    current_state_summary = [f"Section {reference.ordinal} currently uses {_humanize_token(current_kind)}."]
    unchanged_summary = [
        f"Section {reference.ordinal} stays on the same metric and question.",
        "This request does not change the cleaned dataset or the report scope by itself.",
    ]
    if requested_kind:
        requested_kind = report_visual_registry.normalize_visual_kind(requested_kind)
        if requested_kind == "traffic_light":
            return _traffic_light_proposal(reference, snapshot)
        if requested_kind == current_kind:
            return ReportFollowUpEditProposal(
                intent="change_visual",
                state="blocked",
                summary=f"Section {reference.ordinal} already uses {_humanize_token(current_kind)}.",
                rationale="Choose a different visual if you want the report to change.",
                blocked_request_reason=f"Section {reference.ordinal} already uses {_humanize_token(current_kind)}.",
                targets=_build_targets(reference),
                current_state_summary=current_state_summary,
                unchanged_summary=unchanged_summary,
            )
        requested_choice = next(
            (choice for choice in available_choices if report_visual_registry.normalize_visual_kind(choice.kind) == requested_kind),
            None,
        )
        if requested_choice is not None:
            updated_block = reference.block.model_copy(
                update={
                    "recommended_visual": requested_kind,
                    "selection_reason": f"Follow-up approved a switch to {_humanize_token(requested_kind)} for Section {reference.ordinal}.",
                }
            )
            return ReportFollowUpEditProposal(
                intent="change_visual",
                state="ready",
                summary=f"Switch Section {reference.ordinal} to {_humanize_token(requested_kind)}.",
                rationale=requested_choice.validation_rationale or "The requested visual is already validated for this section.",
                apply_route="storyboard_update",
                requires_regeneration=True,
                targets=_build_targets(reference),
                current_state_summary=current_state_summary,
                preview_summary=[
                    f"Section {reference.ordinal}: {_humanize_token(current_kind)} -> {_humanize_token(requested_kind)}.",
                ],
                unchanged_summary=unchanged_summary,
                payload=_storyboard_payload(
                    snapshot,
                    blocks=_replace_block(
                        list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                        updated_block,
                    ),
                ),
            )
        valid_requested, resolved_kind, validation_notes = _validate_reference_visual_kind(reference, requested_kind)
        if valid_requested:
            synthetic_choice = VisualChoiceCandidate(
                kind=resolved_kind,
                reason=f"{_humanize_token(resolved_kind)} passed deterministic validation for the current section shape.",
                confidence="medium",
                tier="advanced",
                validation_rationale="This visual passed deterministic validation even though it was not part of the current curated shortlist.",
                renderer_family=report_visual_registry.renderer_family_for_kind(resolved_kind),
                supports_chart=report_visual_registry.supports_chart(resolved_kind),
                supports_table=report_visual_registry.supports_table(resolved_kind),
            )
            choice = _visual_change_choice(reference, snapshot, synthetic_choice)
            return ReportFollowUpEditProposal(
                intent="change_visual",
                state="ready",
                summary=f"Switch Section {reference.ordinal} to {_humanize_token(resolved_kind)}.",
                rationale=choice.validation_rationale or synthetic_choice.reason,
                apply_route="storyboard_update",
                requires_regeneration=True,
                targets=_build_targets(reference),
                current_state_summary=current_state_summary,
                preview_summary=[
                    f"Section {reference.ordinal}: {_humanize_token(current_kind)} -> {_humanize_token(resolved_kind)}.",
                ],
                unchanged_summary=unchanged_summary,
                payload=choice.payload,
            )
        blocked_reason = validation_notes[0] if validation_notes else f"{_humanize_token(requested_kind)} is not supported for the current section shape."
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary=f"Section {reference.ordinal} cannot switch to {_humanize_token(requested_kind)} safely.",
            rationale=blocked_reason,
            blocked_request_reason=blocked_reason,
            targets=_build_targets(reference),
            current_state_summary=current_state_summary,
            unchanged_summary=unchanged_summary,
            choices=[_visual_change_choice(reference, snapshot, choice) for choice in available_choices[:6]],
        )
    if not available_choices:
        return ReportFollowUpEditProposal(
            intent="change_visual",
            state="blocked",
            summary=f"Section {reference.ordinal} does not have additional validated visual alternatives yet.",
            rationale="Use Adjust if you want to force a broader rewrite of this section.",
            blocked_request_reason=f"Section {reference.ordinal} does not have additional validated visual alternatives yet.",
            targets=_build_targets(reference),
            current_state_summary=current_state_summary,
            unchanged_summary=unchanged_summary,
        )
    return ReportFollowUpEditProposal(
        intent="change_visual",
        state="needs_input",
        summary=f"Choose a validated replacement visual for Section {reference.ordinal}.",
        rationale="These alternatives are grounded in the current computed section payload. Curated options are safest for the default report surface; advanced options are supported edit-time choices.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        targets=_build_targets(reference),
        current_state_summary=current_state_summary,
        choices=[_visual_change_choice(reference, snapshot, choice) for choice in [*curated_choices, *advanced_choices][:8]],
        unchanged_summary=unchanged_summary,
    )


def _candidate_dimensions(snapshot: SessionSnapshot, semantic_model: SemanticModel) -> list[str]:
    current_dimensions = {
        block.grouping_dimension
        for block in (snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else [])
        if block.grouping_dimension
    }
    preferred_order = [
        "shift_bucket",
        "facility",
        "department",
        "chief_complaint_group",
        "insurance_type",
        "plan_name",
        "arrival_mode",
        "age_band",
        "discharge_disposition",
    ]
    names = [field.name for field in semantic_model.dimensions if field.name not in current_dimensions]
    ordered: list[str] = []
    for field_name in preferred_order:
        if field_name in names and field_name not in ordered:
            ordered.append(field_name)
    for field_name in names:
        if field_name not in ordered:
            ordered.append(field_name)
    return ordered


def _build_add_section_block(
    *,
    snapshot: SessionSnapshot,
    title: str,
    question_answered: str,
    grouping_dimension: str | None,
    time_field: str | None,
    recommended_visual: str,
    selection_reason: str,
) -> StoryboardBlock:
    contract = snapshot.report_contract
    if contract is None:
        raise ValueError("A confirmed report contract is required before adding a section.")
    return StoryboardBlock(
        block_id=f"follow-up-{uuid4().hex[:10]}",
        title=title,
        question_answered=question_answered,
        metric_kind=contract.primary_metric_kind,
        metric_id=contract.primary_metric_id,
        formula_hint=contract.primary_formula_hint,
        unit=contract.primary_metric_unit,
        primary_measure=contract.primary_measure,
        comparison_measure=contract.comparison_measure,
        grouping_dimension=grouping_dimension,
        time_field=time_field,
        recommended_visual=recommended_visual,
        selection_reason=selection_reason,
        status="confirmed",
    )


def _build_add_section_proposal(question: str, snapshot: SessionSnapshot, semantic_model: SemanticModel) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not (
        re.search(r"\badd\b.*\b(?:section|part|storyboard)\b", normalized)
        or "make the report longer" in normalized
        or "make this report longer" in normalized
    ):
        return None
    storyboard = snapshot.report_storyboard
    contract = snapshot.report_contract
    if storyboard is None or contract is None:
        return None
    next_ordinal = len(storyboard.blocks) + 1
    blocks = list(storyboard.blocks)
    choices: list[ReportFollowUpEditChoice] = []

    if contract.primary_time_field:
        trend_block = _build_add_section_block(
            snapshot=snapshot,
            title=f"{_humanize_token(contract.primary_metric_id or contract.primary_measure)} trend",
            question_answered=f"How is {_humanize_token(contract.primary_metric_id or contract.primary_measure)} changing over time?",
            grouping_dimension=None,
            time_field=contract.primary_time_field,
            recommended_visual="line_chart",
            selection_reason="A trend section extends the current story without changing the primary KPI.",
        )
        choices.append(
            ReportFollowUpEditChoice(
                choice_id="add-trend-section",
                label=f"Add Section {next_ordinal}: trend over {_humanize_token(contract.primary_time_field)}",
                detail="Adds a time-based extension of the current primary metric.",
                apply_route="storyboard_update",
                requires_regeneration=True,
                payload=_storyboard_payload(snapshot, blocks=[*blocks, trend_block]),
            )
        )

    alternate_dimensions = _candidate_dimensions(snapshot, semantic_model)
    if alternate_dimensions:
        dimension = alternate_dimensions[0]
        comparison_block = _build_add_section_block(
            snapshot=snapshot,
            title=f"{_humanize_token(contract.primary_metric_id or contract.primary_measure)} by {_humanize_token(dimension)}",
            question_answered=f"How does {_humanize_token(contract.primary_metric_id or contract.primary_measure)} vary by {_humanize_token(dimension)}?",
            grouping_dimension=dimension,
            time_field=None,
            recommended_visual="horizontal_bar",
            selection_reason="A comparison section broadens the story with a new supported grouping dimension.",
        )
        choices.append(
            ReportFollowUpEditChoice(
                choice_id=f"add-dimension-{dimension}",
                label=f"Add Section {next_ordinal}: comparison by {_humanize_token(dimension)}",
                detail="Adds a supporting comparison section using a safe alternate grouping dimension.",
                apply_route="storyboard_update",
                requires_regeneration=True,
                payload=_storyboard_payload(snapshot, blocks=[*blocks, comparison_block]),
            )
        )

    evidence_block = _build_add_section_block(
        snapshot=snapshot,
        title="Evidence appendix",
        question_answered=f"What evidence supports the current {_humanize_token(contract.primary_metric_id or contract.primary_measure)} story?",
        grouping_dimension=contract.primary_dimension,
        time_field=contract.primary_time_field,
        recommended_visual="matrix_table",
        selection_reason="An evidence section makes the report longer without changing its analytical scope.",
    )
    choices.append(
        ReportFollowUpEditChoice(
            choice_id="add-evidence-section",
            label=f"Add Section {next_ordinal}: evidence appendix",
            detail="Adds a supporting evidence-oriented section tied to the current report scope.",
            apply_route="storyboard_update",
            requires_regeneration=True,
            payload=_storyboard_payload(snapshot, blocks=[*blocks, evidence_block]),
        )
    )

    named_dimension = _find_named_value(question, [field.name for field in semantic_model.dimensions])
    if named_dimension:
        explicit_block = _build_add_section_block(
            snapshot=snapshot,
            title=f"{_humanize_token(contract.primary_metric_id or contract.primary_measure)} by {_humanize_token(named_dimension)}",
            question_answered=f"How does {_humanize_token(contract.primary_metric_id or contract.primary_measure)} vary by {_humanize_token(named_dimension)}?",
            grouping_dimension=named_dimension,
            time_field=None,
            recommended_visual="grouped_bar_chart",
            selection_reason="The requested section uses a safe dimension already present in the semantic model.",
        )
        return ReportFollowUpEditProposal(
            intent="add_section",
            state="ready",
            summary=f"Add Section {next_ordinal} using {_humanize_token(named_dimension)}.",
            rationale="The requested supporting section stays inside the current report scope and safe field set.",
            apply_route="storyboard_update",
            requires_regeneration=True,
            preview_summary=[f"Section {next_ordinal} will compare the primary metric by {_humanize_token(named_dimension)}."],
            payload=_storyboard_payload(snapshot, blocks=[*blocks, explicit_block]),
        )

    return ReportFollowUpEditProposal(
        intent="add_section",
        state="needs_input",
        summary=f"Add a supported Section {next_ordinal} to extend the storyboard.",
        rationale="These options lengthen the report without changing the current report question beyond its safe scope.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        preview_summary=[f"The report currently has {len(blocks)} sections; one more can be added safely."],
        choices=choices[:3],
    )


def _build_change_report_mode_proposal(question: str, snapshot: SessionSnapshot) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(token in normalized for token in ("executive", "operational", "operator", "analyst", "analytical")):
        return None
    requested_mode = _extract_report_mode(question)
    storyboard = snapshot.report_storyboard
    if requested_mode is None or storyboard is None:
        return None
    if requested_mode == storyboard.report_mode:
        return ReportFollowUpEditProposal(
            intent="change_report_mode",
            state="blocked",
            summary=f"The report is already in {_humanize_token(requested_mode)} mode.",
            rationale="Choose a different report mode if you want a material structural change.",
        )
    return ReportFollowUpEditProposal(
        intent="change_report_mode",
        state="ready",
        summary=f"Switch the report to {_humanize_token(requested_mode)} mode.",
        rationale="Report mode is a supported storyboard-level edit and can be regenerated safely.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        preview_summary=[
            f"Mode will change from {_humanize_token(storyboard.report_mode)} to {_humanize_token(requested_mode)}.",
            "The regenerated report will rebalance section density, narrative emphasis, and evidence exposure.",
        ],
        payload=_storyboard_payload(snapshot, report_mode=requested_mode),
    )


def _build_remove_section_proposal(question: str, snapshot: SessionSnapshot) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(token in normalized for token in ("remove", "delete", "drop")):
        return None
    reference = _resolve_block_reference(question, snapshot)
    storyboard = snapshot.report_storyboard
    if storyboard is None or reference is None:
        return None
    if len(storyboard.blocks) <= 1:
        return ReportFollowUpEditProposal(
            intent="remove_section",
            state="blocked",
            summary="The report only has one section, so it cannot be shortened safely this way.",
            rationale="Use a narrative refinement instead if you want a more concise version.",
            targets=_build_targets(reference),
        )
    remaining_blocks = [block for block in storyboard.blocks if block.block_id != reference.block.block_id]
    return ReportFollowUpEditProposal(
        intent="remove_section",
        state="ready",
        summary=f"Remove Section {reference.ordinal}: {reference.block.title}.",
        rationale="This is a safe storyboard edit because the remaining sections still define a valid report.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        targets=_build_targets(reference),
        preview_summary=[f"Section {reference.ordinal} will be removed and the report will regenerate."],
        payload=_storyboard_payload(snapshot, blocks=remaining_blocks),
    )


def _build_reorder_section_proposal(question: str, snapshot: SessionSnapshot) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if "move" not in normalized and "reorder" not in normalized:
        return None
    storyboard = snapshot.report_storyboard
    if storyboard is None or len(storyboard.blocks) < 2:
        return None
    match = re.search(REORDER_PATTERNS[0], normalized)
    source_ordinal: int | None = None
    destination_ordinal: int | None = None
    if match:
        source_ordinal = int(match.group(1))
        destination_ordinal = int(match.group(2))
    else:
        word_match = re.search(REORDER_PATTERNS[1], normalized)
        if word_match:
            source_ordinal = ORDINAL_WORDS.get(word_match.group(1))
            destination_ordinal = ORDINAL_WORDS.get(word_match.group(2))
    if source_ordinal is None or destination_ordinal is None:
        return None
    references = _block_references(snapshot)
    if not (1 <= source_ordinal <= len(references) and 1 <= destination_ordinal <= len(references)):
        return ReportFollowUpEditProposal(
            intent="reorder_section",
            state="blocked",
            summary="The requested section order is outside the current storyboard range.",
            rationale="Reference sections by a valid visible section number.",
        )
    source_index = source_ordinal - 1
    destination_index = destination_ordinal - 1
    blocks = list(storyboard.blocks)
    moved = blocks.pop(source_index)
    blocks.insert(destination_index, moved)
    return ReportFollowUpEditProposal(
        intent="reorder_section",
        state="ready",
        summary=f"Move Section {source_ordinal} to position {destination_ordinal}.",
        rationale="Section order can be updated safely through the confirmed storyboard.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        targets=_build_targets(references[source_index]),
        preview_summary=[f"Section {source_ordinal} will move to position {destination_ordinal}."],
        payload=_storyboard_payload(snapshot, blocks=blocks),
    )


def _extract_retitle(question: str) -> str | None:
    normalized = question.strip()
    for pattern in RETITLE_PATTERNS:
        match = re.search(pattern, normalized, flags=re.IGNORECASE)
        if match:
            candidate = re.sub(r"\s+", " ", match.group(1)).strip(" .")
            return candidate if candidate else None
    return None


def _build_retitle_section_proposal(question: str, snapshot: SessionSnapshot) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(token in normalized for token in ("rename", "retitle")):
        return None
    reference = _resolve_block_reference(question, snapshot)
    new_title = _extract_retitle(question)
    if reference is None or not new_title:
        return None
    updated_block = reference.block.model_copy(update={"title": new_title})
    return ReportFollowUpEditProposal(
        intent="retitle_section",
        state="ready",
        summary=f"Rename Section {reference.ordinal} to {new_title}.",
        rationale="Retitling a section is a safe storyboard-only edit.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        targets=_build_targets(reference),
        preview_summary=[f"Section {reference.ordinal} title will change to {new_title}."],
        payload=_storyboard_payload(
            snapshot,
            blocks=_replace_block(
                list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                updated_block,
            ),
        ),
    )


def _build_grouping_change_proposal(question: str, snapshot: SessionSnapshot, semantic_model: SemanticModel) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(token in normalized for token in ("focus on", "group by", " by ", "compare ")):
        return None
    requested_dimension = _find_named_value(question, [field.name for field in semantic_model.dimensions])
    if requested_dimension is None:
        return None
    references = _block_references(snapshot)
    reference = _resolve_block_reference(question, snapshot) or (references[0] if references else None)
    if reference is None:
        return None
    if requested_dimension == reference.block.grouping_dimension:
        return ReportFollowUpEditProposal(
            intent="change_grouping",
            state="blocked",
            summary=f"Section {reference.ordinal} already groups by {_humanize_token(requested_dimension)}.",
            rationale="Choose a different grouping dimension if you want the section to change.",
            targets=_build_targets(reference, field_name=requested_dimension),
        )
    updated_block = reference.block.model_copy(
        update={
            "grouping_dimension": requested_dimension,
            "title": f"{reference.block.title} by {_humanize_token(requested_dimension)}",
            "question_answered": f"{reference.block.question_answered.rstrip('?')} by {_humanize_token(requested_dimension)}?",
            "selection_reason": f"Follow-up approved grouping Section {reference.ordinal} by {_humanize_token(requested_dimension)}.",
        }
    )
    return ReportFollowUpEditProposal(
        intent="change_grouping",
        state="ready",
        summary=f"Regroup Section {reference.ordinal} by {_humanize_token(requested_dimension)}.",
        rationale="The requested grouping dimension exists in the semantic model and can be applied safely.",
        apply_route="storyboard_update",
        requires_regeneration=True,
        targets=_build_targets(reference, field_name=requested_dimension),
        preview_summary=[f"Section {reference.ordinal} will regroup around {_humanize_token(requested_dimension)}."],
        payload=_storyboard_payload(
            snapshot,
            blocks=_replace_block(
                list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                updated_block,
            ),
        ),
    )


def _build_metric_change_proposal(question: str, snapshot: SessionSnapshot, semantic_model: SemanticModel) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(token in normalized for token in ("metric", "instead", "use ")) and "average" not in normalized:
        return None
    references = _block_references(snapshot)
    reference = _resolve_block_reference(question, snapshot) or (references[0] if references else None)
    if reference is None:
        return None
    measure_name = _find_named_value(question, [field.name for field in semantic_model.measures])
    if measure_name is not None:
        updated_block = reference.block.model_copy(
            update={
                "metric_kind": "raw",
                "metric_id": None,
                "formula_hint": None,
                "primary_measure": measure_name,
                "selection_reason": f"Follow-up approved switching Section {reference.ordinal} to {_humanize_token(measure_name)}.",
            }
        )
        return ReportFollowUpEditProposal(
            intent="change_metric",
            state="ready",
            summary=f"Switch Section {reference.ordinal} to {_humanize_token(measure_name)}.",
            rationale="The requested measure exists in the semantic model and can be applied through the storyboard.",
            apply_route="storyboard_update",
            requires_regeneration=True,
            targets=_build_targets(reference, field_name=measure_name),
            preview_summary=[f"Section {reference.ordinal} will use {_humanize_token(measure_name)} as the primary measure."],
            payload=_storyboard_payload(
                snapshot,
                blocks=_replace_block(
                    list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                    updated_block,
                ),
            ),
        )
    for derived_metric in semantic_model.derived_metrics:
        variants = {derived_metric.metric_id, derived_metric.title, *derived_metric.question_aliases, *derived_metric.match_values}
        if _find_named_value(question, list(variants)) is None:
            continue
        updated_block = reference.block.model_copy(
            update={
                "metric_kind": "derived",
                "metric_id": derived_metric.metric_id,
                "formula_hint": derived_metric.formula_hint,
                "unit": derived_metric.unit,
                "primary_measure": None,
                "selection_reason": f"Follow-up approved switching Section {reference.ordinal} to {_humanize_token(derived_metric.title)}.",
            }
        )
        return ReportFollowUpEditProposal(
            intent="change_metric",
            state="ready",
            summary=f"Switch Section {reference.ordinal} to {_humanize_token(derived_metric.title)}.",
            rationale="The requested derived metric is already defined in the semantic model and can be recomputed safely.",
            apply_route="storyboard_update",
            requires_regeneration=True,
            targets=_build_targets(reference, metric_id=derived_metric.metric_id),
            preview_summary=[f"Section {reference.ordinal} will use {_humanize_token(derived_metric.title)} as the primary metric."],
            payload=_storyboard_payload(
                snapshot,
                blocks=_replace_block(
                    list(snapshot.report_storyboard.blocks if snapshot.report_storyboard is not None else []),
                    updated_block,
                ),
            ),
        )
    return None


def _build_narrative_tone_proposal(question: str, _snapshot: SessionSnapshot) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if not any(re.search(pattern, normalized) for pattern in NARRATIVE_TONE_PATTERNS):
        return None
    scope = "summary" if any(token in normalized for token in ("concise", "shorter", "tighten")) else "full_report"
    summary = "Tighten the report wording." if scope == "summary" else "Expand the report narrative."
    return ReportFollowUpEditProposal(
        intent="change_narrative_tone",
        state="ready",
        summary=summary,
        rationale="This request changes wording and emphasis, so it should route through refinement instead of mutating section structure directly.",
        apply_route="refine",
        requires_regeneration=False,
        preview_summary=[question.strip()],
        payload=_refinement_payload(question.strip(), scope=scope),
    )


def _build_report_length_proposal(question: str, snapshot: SessionSnapshot, semantic_model: SemanticModel) -> ReportFollowUpEditProposal | None:
    normalized = _normalize(question)
    if "longer" not in normalized and "make this longer" not in normalized:
        return None
    return _build_add_section_proposal(question, snapshot, semantic_model)


def _actionable_edit_proposal(question: str, snapshot: SessionSnapshot, semantic_model: SemanticModel) -> ReportFollowUpEditProposal | None:
    for builder in (
        lambda current_question, current_snapshot: _build_visual_change_proposal(current_question, current_snapshot),
        lambda current_question, current_snapshot: _build_add_section_proposal(current_question, current_snapshot, semantic_model),
        lambda current_question, current_snapshot: _build_change_report_mode_proposal(current_question, current_snapshot),
        lambda current_question, current_snapshot: _build_remove_section_proposal(current_question, current_snapshot),
        lambda current_question, current_snapshot: _build_reorder_section_proposal(current_question, current_snapshot),
        lambda current_question, current_snapshot: _build_retitle_section_proposal(current_question, current_snapshot),
        lambda current_question, current_snapshot: _build_grouping_change_proposal(current_question, current_snapshot, semantic_model),
        lambda current_question, current_snapshot: _build_metric_change_proposal(current_question, current_snapshot, semantic_model),
        lambda current_question, current_snapshot: _build_narrative_tone_proposal(current_question, current_snapshot),
        lambda current_question, current_snapshot: _build_report_length_proposal(current_question, current_snapshot, semantic_model),
    ):
        proposal = builder(question, snapshot)
        if proposal is not None:
            return proposal
    return None


def _render_actionable_edit_answer(proposal: ReportFollowUpEditProposal) -> str:
    if proposal.state == "ready":
        return f"{proposal.summary} Review the proposed change card and apply it explicitly if it matches what you want."
    if proposal.state == "needs_input":
        return f"{proposal.summary} Pick one of the grounded options below so the change can be applied safely."
    return f"{proposal.summary} {proposal.rationale}"


def _proposal_evidence(snapshot: SessionSnapshot, proposal: ReportFollowUpEditProposal) -> list[ReportFollowUpEvidence]:
    evidence: list[ReportFollowUpEvidence] = []
    for target in proposal.targets:
        if target.block_ordinal is not None:
            _append_evidence(
                evidence,
                label=f"Section {target.block_ordinal}",
                detail=target.block_title or f"Block {target.block_id}",
                source_type="rendered_report",
                source_ref=target.block_id,
            )
    if snapshot.report_storyboard is not None:
        _append_evidence(
            evidence,
            label="Current storyboard",
            detail=snapshot.report_storyboard.story_title,
            source_type="rendered_report",
            source_ref="storyboard",
        )
    return evidence


def _append_evidence(
    items: list[ReportFollowUpEvidence],
    *,
    label: str,
    detail: str | None,
    source_type: str,
    source_ref: str | None = None,
) -> None:
    if not detail or not detail.strip():
        return
    items.append(
        ReportFollowUpEvidence(
            label=label,
            detail=detail.strip(),
            source_type=source_type,  # type: ignore[arg-type]
            source_ref=source_ref,
        )
    )


def _summaries_from_report(snapshot: SessionSnapshot) -> FollowUpAnswerPacket:
    report_mode = (
        snapshot.report_storyboard.report_mode
        if snapshot.report_storyboard is not None
        else snapshot.report_plan.report_mode
        if snapshot.report_plan is not None
        else snapshot.report_contract.report_mode
        if snapshot.report_contract is not None
        else None
    )
    summary_points: list[str] = []
    key_facts: list[str] = []
    caveats: list[str] = []
    evidence: list[ReportFollowUpEvidence] = []

    if snapshot.report_brief is not None:
        _append_evidence(
            evidence,
            label="Executive thesis",
            detail=snapshot.report_brief.executive_thesis,
            source_type="report_brief",
            source_ref="executive_thesis",
        )
        summary_points.extend(snapshot.report_brief.executive_summary)
        summary_points.extend(snapshot.report_brief.implications)
        summary_points.extend(snapshot.report_brief.recommended_actions)
        key_facts.extend(snapshot.report_brief.operational_summary)
        key_facts.extend(snapshot.report_brief.analyst_findings)
        caveats.extend(snapshot.report_brief.watchouts)
        for section in snapshot.report_brief.sections[:3]:
            _append_evidence(
                evidence,
                label=section.title,
                detail=section.what_the_data_says or section.narrative_goal,
                source_type="report_brief",
                source_ref=section.section_id,
            )
            key_facts.extend(section.insight_claims[:2])
            caveats.extend(section.quality_notes[:1])

    if snapshot.computed_report_data is not None:
        summary_points.extend(snapshot.computed_report_data.narrative_summary[:4])
        caveats.extend(snapshot.computed_report_data.caveats[:3])
        for section in snapshot.computed_report_data.sections[:3]:
            _append_evidence(
                evidence,
                label=section.title,
                detail=section.question_answered or section.why_this_section_exists,
                source_type="computed_report_data",
                source_ref=section.section_id,
            )
            key_facts.extend(section.key_facts[:2])
            key_facts.extend(section.notable_comparisons[:1])

    if snapshot.report_quality_check is not None:
        caveats.extend(snapshot.report_quality_check.open_issues[:2])
        _append_evidence(
            evidence,
            label="Trust summary",
            detail=snapshot.report_quality_check.checks[0].summary if snapshot.report_quality_check.checks else None,
            source_type="report_quality_check",
            source_ref=snapshot.report_quality_check.checks[0].check_id if snapshot.report_quality_check.checks else None,
        )

    if snapshot.methodology is not None:
        caveats.extend(snapshot.methodology.caveats[:2])
        _append_evidence(
            evidence,
            label="Methodology",
            detail=snapshot.methodology.formula_drilldown[0] if snapshot.methodology.formula_drilldown else None,
            source_type="methodology",
            source_ref="formula_drilldown",
        )

    return FollowUpAnswerPacket(
        question="",
        outcome="answered_from_report",
        source_classification="report_context",
        intent_lane="explain",
        scope="report_only",
        persistence="answer_only",
        truth_source="rendered_report",
        why_this_path="The answer can be grounded directly in the existing report artifacts, trust metadata, and methodology without recomputing the dataset.",
        material_change_level="none",
        report_change_consequence="no_report_change",
        report_mode=report_mode,
        operator_question=snapshot.report_contract.business_question if snapshot.report_contract is not None else None,
        story_title=snapshot.report_storyboard.story_title if snapshot.report_storyboard is not None else None,
        answer_scope="Answer only from the current report artifacts and trust metadata. Do not introduce new analysis.",
        summary_points=_dedupe_strings(summary_points, limit=6),
        key_facts=_dedupe_strings(key_facts, limit=6),
        caveats=_dedupe_strings(caveats, limit=4),
        evidence=evidence[:8],
    )


def _metric_line(metric: ComputedMetric) -> str | None:
    if metric.name and metric.value is not None:
        unit = f" {metric.unit}" if metric.unit else ""
        return f"{metric.name}: {metric.value}{unit}".strip()
    return metric.context


def _dataset_packet(
    *,
    question: str,
    snapshot: SessionSnapshot,
    contract: ReportContract,
    computed: ComputedReportData,
) -> FollowUpAnswerPacket:
    evidence: list[ReportFollowUpEvidence] = []
    summary_points = list(computed.narrative_summary[:4])
    key_facts: list[str] = []
    caveats = list(computed.caveats[:3])

    primary_section = computed.sections[0] if computed.sections else None
    if contract.primary_metric_id or contract.primary_measure:
        _append_evidence(
            evidence,
            label="Primary metric",
            detail=contract.primary_metric_id or contract.primary_measure,
            source_type="dataset_query",
            source_ref="primary_metric",
        )
    if contract.primary_dimension:
        _append_evidence(
            evidence,
            label="Grouping dimension",
            detail=contract.primary_dimension,
            source_type="semantic_model",
            source_ref=contract.primary_dimension,
        )
    if contract.primary_time_field:
        _append_evidence(
            evidence,
            label="Time field",
            detail=contract.primary_time_field,
            source_type="semantic_model",
            source_ref=contract.primary_time_field,
        )

    for metric in computed.metrics[:3]:
        line = _metric_line(metric)
        if line:
            key_facts.append(line)
            _append_evidence(
                evidence,
                label=metric.name,
                detail=line,
                source_type="dataset_query",
                source_ref=metric.metric_key or metric.metric_id,
            )
    if primary_section is not None:
        key_facts.extend(primary_section.key_facts[:3])
        key_facts.extend(primary_section.notable_comparisons[:2])
        if primary_section.top_segment_label and primary_section.top_segment_value is not None:
            key_facts.append(f"Top segment: {primary_section.top_segment_label} ({primary_section.top_segment_value}).")
        _append_evidence(
            evidence,
            label=primary_section.title,
            detail=primary_section.question_answered or primary_section.why_this_section_exists,
            source_type="dataset_query",
            source_ref=primary_section.section_id,
        )

    return FollowUpAnswerPacket(
        question=question,
        outcome="answered_from_dataset",
        source_classification="dataset_query",
        intent_lane="analyze",
        scope="current_cleaned_dataset",
        persistence="answer_only",
        truth_source="bounded_dataset_query",
        why_this_path="The ask leaves the current report narrative, but it can still be answered safely from the current cleaned dataset with bounded deterministic analysis.",
        material_change_level="none",
        report_change_consequence="no_report_change",
        report_mode=contract.report_mode,
        operator_question=contract.business_question,
        story_title=contract.story_title,
        answer_scope="Answer from the bounded temporary dataset query only. Do not claim this changed the current report.",
        summary_points=_dedupe_strings(summary_points, limit=6),
        key_facts=_dedupe_strings(key_facts, limit=7),
        caveats=_dedupe_strings(caveats, limit=4),
        evidence=evidence[:8],
    )


def _revision_packet(question: str, snapshot: SessionSnapshot, reason: str) -> FollowUpAnswerPacket:
    evidence: list[ReportFollowUpEvidence] = []
    _append_evidence(
        evidence,
        label="Current report question",
        detail=snapshot.report_contract.business_question if snapshot.report_contract is not None else None,
        source_type="rendered_report",
        source_ref="current_report_question",
    )
    return FollowUpAnswerPacket(
        question=question,
        outcome="requires_report_revision",
        source_classification="revision_request",
        intent_lane="edit_analysis",
        scope="requires_new_report",
        persistence="none",
        truth_source="semantic_model",
        why_this_path="The request materially reframes the report beyond a safe inline answer or a bounded presentation edit.",
        material_change_level="structural",
        report_change_consequence="needs_new_report",
        report_mode=(
            snapshot.report_storyboard.report_mode
            if snapshot.report_storyboard is not None
            else snapshot.report_contract.report_mode
            if snapshot.report_contract is not None
            else None
        ),
        operator_question=snapshot.report_contract.business_question if snapshot.report_contract is not None else None,
        story_title=snapshot.report_storyboard.story_title if snapshot.report_storyboard is not None else None,
        answer_scope="Explain that this ask changes the report framing and should be promoted to an explicit revision.",
        summary_points=[reason],
        key_facts=[],
        caveats=[],
        evidence=evidence,
    )


def _unsupported_packet(question: str, snapshot: SessionSnapshot, reason: str) -> FollowUpAnswerPacket:
    return FollowUpAnswerPacket(
        question=question,
        outcome="unsupported",
        source_classification="unsupported",
        intent_lane="unsupported",
        scope="unsupported",
        persistence="none",
        truth_source="unsupported",
        why_this_path="The ask is not grounded safely enough in the current report, semantic model, or cleaned dataset.",
        material_change_level="none",
        report_change_consequence="no_report_change",
        report_mode=(
            snapshot.report_storyboard.report_mode
            if snapshot.report_storyboard is not None
            else snapshot.report_contract.report_mode
            if snapshot.report_contract is not None
            else None
        ),
        operator_question=snapshot.report_contract.business_question if snapshot.report_contract is not None else None,
        story_title=snapshot.report_storyboard.story_title if snapshot.report_storyboard is not None else None,
        answer_scope="Explain that the ask cannot be answered safely from the current report or bounded dataset query.",
        summary_points=[reason],
        key_facts=[],
        caveats=[],
        evidence=[],
    )


def _suggested_actions(packet: FollowUpAnswerPacket) -> list[ReportFollowUpSuggestion]:
    if packet.outcome == "actionable_report_edit":
        return []
    if packet.outcome == "requires_report_revision":
        return [
            ReportFollowUpSuggestion(
                action="report_revision",
                label="Use as report revision",
                prompt=packet.question,
            ),
            ReportFollowUpSuggestion(
                action="new_question",
                label="Use as new report question",
                prompt=packet.question,
            ),
        ]
    if packet.outcome == "unsupported":
        return [
            ReportFollowUpSuggestion(
                action="new_question",
                label="Start a new report question",
                prompt=packet.question,
            )
        ]
    if packet.outcome == "answered_from_dataset":
        return [
            ReportFollowUpSuggestion(
                action="new_section",
                label="Promote to new section",
                prompt=packet.question,
            ),
            ReportFollowUpSuggestion(
                action="report_revision",
                label="Use as report revision",
                prompt=packet.question,
            ),
            ReportFollowUpSuggestion(
                action="new_question",
                label="Start a new report question",
                prompt=packet.question,
            ),
        ]
    return []


def _render_answer(packet: FollowUpAnswerPacket) -> FollowUpAnswerResult:
    provider = create_report_follow_up_provider()
    try:
        return provider.answer(packet)
    except Exception:
        note = (
            f"{provider.provider_name.capitalize()} follow-up generation failed for this turn, "
            "so Ask / Explore fell back to the deterministic answer path."
        )
        return DeterministicReportFollowUpProvider(provider_note=note).answer(packet)


def _actionable_edit_turn(
    *,
    question: str,
    snapshot: SessionSnapshot,
    semantic_model: SemanticModel,
) -> ReportFollowUpTurn | None:
    proposal = _actionable_edit_proposal(question, snapshot, semantic_model)
    if proposal is None:
        return None
    return _turn_from_proposal(question, proposal, snapshot)


def apply_edit_proposal(
    *,
    snapshot: SessionSnapshot,
    thread: list[ReportFollowUpTurn],
    turn_id: str,
    choice_id: str | None,
) -> FollowUpApplyResult:
    turn_index = next((index for index, turn in enumerate(thread) if turn.turn_id == turn_id), None)
    if turn_index is None:
        raise ValueError("Follow-up turn not found.")
    turn = thread[turn_index]
    proposal = turn.edit_proposal
    if turn.outcome != "actionable_report_edit" or proposal is None:
        raise ValueError("Only actionable report-edit turns can be applied.")
    if turn.applied_at:
        raise ValueError("This follow-up change has already been applied.")
    if proposal.state == "blocked":
        raise ValueError("This follow-up change is blocked and cannot be applied automatically.")

    apply_route = proposal.apply_route
    payload = proposal.payload
    preview_summary = list(proposal.preview_summary or [proposal.summary])
    next_proposal = proposal

    if choice_id is not None:
        choice = next((item for item in proposal.choices if item.choice_id == choice_id), None)
        if choice is None:
            raise ValueError("The requested follow-up option is no longer available.")
        apply_route = choice.apply_route or apply_route
        payload = choice.payload or payload
        preview_summary = [choice.detail or choice.label, *preview_summary]
        next_proposal = proposal.model_copy(
            update={
                "state": "ready",
                "apply_route": apply_route,
                "payload": payload,
                "choices": [],
                "preview_summary": preview_summary,
            }
        )
    elif proposal.state == "needs_input":
        raise ValueError("Choose one of the grounded follow-up options before applying this change.")

    if apply_route is None:
        raise ValueError("This follow-up change does not have an automatic apply path.")

    applied_turn = turn.model_copy(
        update={
            "edit_proposal": next_proposal,
            "applied_at": utc_now_iso(),
            "applied_via": apply_route,
            "applied_summary": preview_summary,
            "persistence": "applied",
            "report_change_consequence": "will_regenerate" if next_proposal.requires_regeneration else "no_report_change",
        }
    )
    next_thread = [*thread]
    next_thread[turn_index] = applied_turn

    storyboard_update = (
        ReportStoryboardUpdateRequest.model_validate(payload)
        if apply_route == "storyboard_update"
        else None
    )
    refinement_request = (
        RefinementRequest.model_validate(payload)
        if apply_route == "refine"
        else None
    )
    return FollowUpApplyResult(
        thread=next_thread,
        apply_route=apply_route,
        storyboard_update=storyboard_update,
        refinement_request=refinement_request,
    )


def _bounded_dataset_packet(
    *,
    session_id: str,
    question: str,
    snapshot: SessionSnapshot,
    profile: DatasetProfile,
    semantic_model: SemanticModel,
    dataframe_loader: Callable[[], object],
    contract_request_builder: Callable[[str, dict[str, str] | None], report_contract_planner.ReportContractPlannerRequest],
) -> FollowUpAnswerPacket:
    follow_up_answers = snapshot.report_contract.follow_up_answers if snapshot.report_contract is not None else {}
    request = contract_request_builder(question, follow_up_answers or None)
    planner = report_contract_planner.create_report_contract_planner_provider()
    draft = planner.draft_report_contract(request)
    planner_follow_up_questions = list(draft.follow_up_questions or [])

    if draft.status == "blocked":
        return _unsupported_packet(
            question,
            snapshot,
            "The planner could not ground that ask against the current semantic model.",
        )
    try:
        contract = report_contract_planner.build_report_contract(request=request, draft=draft, suggested_questions=[])
        contract = report_contract_planner.validate_confirmed_report_contract(contract, request=request)
    except Exception:
        if planner_follow_up_questions:
            return _revision_packet(
                question,
                snapshot,
                "This ask needs additional framing before it can be answered safely, so it should be promoted to a new report or revision.",
            )
        return _unsupported_packet(
            question,
            snapshot,
            "The bounded dataset planner could not produce a safe, validated query plan for this ask.",
        )
    if not _is_count_question(question) and contract.primary_measure == "record_count" and contract.primary_metric_kind != "derived":
        return _unsupported_packet(
            question,
            snapshot,
            "The bounded query collapsed to record count instead of a question-fitting KPI.",
        )

    report_intent = report_contract_planner.build_report_intent(contract)
    report_storyboard = report_contract_planner.build_report_storyboard(contract)
    intent_brief = report_contract_planner.report_contract_to_intent_brief(contract)
    report_plan = report_planning.build_report_plan(
        session_id=session_id,
        profile=profile,
        semantic_model=semantic_model,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_contract=contract,
        intent_brief=intent_brief,
        methodology_summary=snapshot.methodology,
    )
    computed = deterministic_compute.build_report_data(
        session_id=session_id,
        dataframe=dataframe_loader(),
        profile=profile,
        semantic_model=semantic_model,
        intent_brief=intent_brief,
        report_plan=report_plan,
    )
    if not computed.metrics and not computed.sections:
        return _unsupported_packet(
            question,
            snapshot,
            "The bounded query did not produce enough computed evidence to answer this safely.",
        )

    quality = report_quality.build_report_quality_check(
        session_id=session_id,
        semantic_model=semantic_model,
        report_plan=report_plan,
        computed_report_data=computed,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_contract=contract,
    )
    if quality.verdict == "fail":
        return _unsupported_packet(
            question,
            snapshot,
            quality.open_issues[0] if quality.open_issues else "The bounded query failed QC for this ask.",
        )

    packet = _dataset_packet(
        question=question,
        snapshot=snapshot,
        contract=contract,
        computed=computed,
    )
    if planner_follow_up_questions:
        packet = packet.model_copy(
            update={
                "caveats": _dedupe_strings(
                    [
                        *packet.caveats,
                        "The planner flagged this ask as higher ambiguity, so treat this as answer-only unless you explicitly promote it into the report.",
                    ],
                    limit=5,
                )
            }
        )
    return packet


def answer_follow_up(
    *,
    session_id: str,
    question: str,
    snapshot: SessionSnapshot,
    profile: DatasetProfile,
    semantic_model: SemanticModel,
    dataframe_loader: Callable[[], object],
    contract_request_builder: Callable[[str, dict[str, str] | None], report_contract_planner.ReportContractPlannerRequest],
) -> ReportFollowUpTurn:
    if snapshot.report_contract is None or snapshot.report_contract.status != "confirmed":
        raise ValueError("Confirm the report definition before asking follow-up questions.")
    if snapshot.report_plan is None or snapshot.computed_report_data is None or snapshot.rendered_report is None:
        raise ValueError("Generate the report before asking follow-up questions.")

    trimmed_question = question.strip()
    if not trimmed_question:
        raise ValueError("A follow-up question is required.")

    if _is_explicit_edit_request(trimmed_question, semantic_model):
        actionable_turn = _actionable_edit_turn(
            question=trimmed_question,
            snapshot=snapshot,
            semantic_model=semantic_model,
        )
        if actionable_turn is not None:
            proposal = actionable_turn.edit_proposal
            if proposal is not None and _is_hard_revision_request(trimmed_question):
                if proposal.intent in {"change_grouping", "change_metric", "change_time_grain", "change_focus"}:
                    actionable_turn = None
            if actionable_turn is not None:
                return actionable_turn
        if _is_revision_request(trimmed_question):
            packet = _revision_packet(
                trimmed_question,
                snapshot,
                "The wording of this ask implies a report change rather than a pure follow-up answer.",
            )
            answer = _render_answer(packet)
            return _turn_from_packet(trimmed_question, packet, answer)

    if _is_report_context_question(trimmed_question):
        packet = _summaries_from_report(snapshot).model_copy(update={"question": trimmed_question})
    else:
        packet = _bounded_dataset_packet(
            session_id=session_id,
            question=trimmed_question,
            snapshot=snapshot,
            profile=profile,
            semantic_model=semantic_model,
            dataframe_loader=dataframe_loader,
            contract_request_builder=contract_request_builder,
        )
        if packet.outcome == "unsupported" and _is_revision_request(trimmed_question):
            packet = _revision_packet(
                trimmed_question,
                snapshot,
                "The ask could not be answered safely inline, so it should be promoted into an explicit report revision.",
            )

    answer = _render_answer(packet)
    return _turn_from_packet(trimmed_question, packet, answer)


def default_starter_prompts(snapshot: SessionSnapshot) -> list[str]:
    prompts: list[str] = []
    if snapshot.report_contract is not None:
        prompts.append("What is the main takeaway from this report?")
        prompts.append("Change the visual for section 1.")
    if snapshot.report_brief is not None and snapshot.report_brief.implications:
        prompts.append("What do these findings suggest we should do next?")
    if snapshot.computed_report_data is not None and snapshot.computed_report_data.sections:
        section = snapshot.computed_report_data.sections[0]
        if section.top_segment_label:
            prompts.append(f"Why is {section.top_segment_label} standing out?")
        prompts.append(f"What is the strongest supporting evidence behind {section.title}?")
    if snapshot.report_storyboard is not None and snapshot.report_storyboard.blocks:
        prompts.append(f"Add a Section {len(snapshot.report_storyboard.blocks) + 1} to make the report longer.")
    prompts.append("What caveats should I keep in mind before I act on this?")
    return _dedupe_strings(prompts, limit=4)
