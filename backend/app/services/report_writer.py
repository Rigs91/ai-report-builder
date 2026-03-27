from __future__ import annotations

import copy
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol, runtime_checkable

import httpx
from pydantic import Field

from app.services import provider_runtime
from app.services.ai_runtime import estimate_openai_cost_usd, extract_openai_usage
from app.models.contracts import (
    ComputedReportData,
    ComputedSectionData,
    ConfidenceLevel,
    ReportBrief,
    ReportBriefSection,
    ReportIntent,
    ReportPlan,
    ReportStoryboard,
    StrictModel,
    utc_now_iso,
)

DEFAULT_MODULE4_PROVIDER = "openai"
DEFAULT_MODULE4_OPENAI_MODEL = "gpt-5.4"
DEFAULT_MODULE4_OLLAMA_MODEL = "phi4:14b"
ALLOWED_REPORT_MODES = {"executive", "operational", "analyst"}
OPENAI_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS = 330.0
MODULE4_OPENAI_MAX_OUTPUT_TOKENS = 7000
MODULE4_OLLAMA_NUM_PREDICT = 7000


class ReportWriterSectionFact(StrictModel):
    section_id: str
    title: str
    section_type: str
    question_answered: str | None = None
    why_this_section_exists: str | None = None
    audience_fit: str | None = None
    relevance_score: float = 0.0
    relevance_reason: str | None = None
    visual_strategy: str | None = None
    metric_focus: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class ReportWriterRequest(StrictModel):
    session_id: str
    audience: str
    report_mode: str = "executive"
    operator_question: str
    decision_summary: str
    story_title: str
    story_subtitle: str | None = None
    archetype: str
    quality_notes: list[str] = Field(default_factory=list)
    sections: list[ReportWriterSectionFact] = Field(default_factory=list)
    previous_brief: dict[str, object] | None = None
    revision_focus: list[str] = Field(default_factory=list)


class ReportWriterDraftSection(StrictModel):
    section_id: str
    title: str
    section_type: str = "analysis"
    question_answered: str | None = None
    why_this_section_exists: str | None = None
    audience_fit: str | None = None
    relevance_score: float = 0.0
    relevance_reason: str | None = None
    visual_strategy: str | None = None
    metric_focus: list[str] = Field(default_factory=list)
    narrative_goal: str | None = None
    what_the_data_says: str | None = None
    what_it_suggests: str | None = None
    why_it_matters_now: str | None = None
    narrative_paragraphs: list[str] = Field(default_factory=list)
    insight_claims: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)


class ReportWriterDraftResult(StrictModel):
    report_mode: str = "executive"
    executive_thesis: str
    audience_summary: str
    executive_summary: list[str] = Field(default_factory=list)
    implications: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    watchouts: list[str] = Field(default_factory=list)
    operational_summary: list[str] = Field(default_factory=list)
    bottlenecks: list[str] = Field(default_factory=list)
    key_changes: list[str] = Field(default_factory=list)
    intervention_guidance: list[str] = Field(default_factory=list)
    analyst_findings: list[str] = Field(default_factory=list)
    driver_hypotheses: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    sections: list[ReportWriterDraftSection] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    reviewer_pass_applied: bool = False
    reviewer_focus: list[str] = Field(default_factory=list)
    reviewer_summary: list[str] = Field(default_factory=list)
    usage_input_tokens: int | None = None
    usage_output_tokens: int | None = None
    usage_total_tokens: int | None = None
    estimated_cost_usd: float | None = None


class ReportWriterRuntimeEvent(StrictModel):
    preferred_provider: str | None = None
    preferred_model: str | None = None
    effective_provider: str | None = None
    effective_model: str | None = None
    fallback_reason: str | None = None
    retry_hint: str | None = None
    retry_attempts: int | None = None
    event_text: str | None = None
    active_operation: str | None = None
    attempt_number: int | None = None
    attempt_started_at: str | None = None
    attempt_deadline_at: str | None = None


class ReportWriterProviderRuntimeError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        retry_hint: str | None = None,
        preferred_provider: str | None = None,
        preferred_model: str | None = None,
        effective_provider: str | None = None,
        effective_model: str | None = None,
        fallback_reason: str | None = None,
        retry_attempts: int | None = None,
        detail: list[str] | None = None,
        transient: bool = False,
    ) -> None:
        super().__init__(message)
        self.retry_hint = retry_hint
        self.preferred_provider = preferred_provider
        self.preferred_model = preferred_model
        self.effective_provider = effective_provider
        self.effective_model = effective_model
        self.fallback_reason = fallback_reason
        self.retry_attempts = retry_attempts
        self.detail = detail or [message]
        self.transient = transient


@runtime_checkable
class ReportWriterProvider(Protocol):
    provider_name: str
    model_name: str

    def draft_report_brief(self, request: ReportWriterRequest) -> ReportWriterDraftResult: ...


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


def _iso_after_seconds(timestamp: str, seconds: float) -> str:
    normalized = timestamp.replace("Z", "+00:00")
    return (datetime.fromisoformat(normalized).astimezone(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace(
        "+00:00", "Z"
    )


def _coerce_report_mode(value: str | None, fallback: str) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in ALLOWED_REPORT_MODES:
        return normalized
    fallback_normalized = str(fallback or "").strip().lower()
    if fallback_normalized in ALLOWED_REPORT_MODES:
        return fallback_normalized
    return "executive"


def _retry_delay_seconds(attempt: int) -> float:
    return min(4.0, 0.75 * max(attempt, 1))


def _is_transient_openai_http_error(exc: httpx.HTTPError) -> bool:
    return isinstance(
        exc,
        (
            httpx.ConnectError,
            httpx.TimeoutException,
            httpx.ReadError,
            httpx.WriteError,
            httpx.RemoteProtocolError,
        ),
    )


def _merge_reason(existing: str | None, update: str | None) -> str | None:
    left = (existing or "").strip()
    right = (update or "").strip()
    if left and right:
        return f"{left} {right}"
    return left or right or None


def _module4_openai_model() -> str:
    return _env("MODULE4_OPENAI_MODEL") or DEFAULT_MODULE4_OPENAI_MODEL


def _module4_ollama_model() -> str:
    return _env("MODULE4_OLLAMA_MODEL") or _env("OLLAMA_MODEL") or DEFAULT_MODULE4_OLLAMA_MODEL


def _module4_ollama_base_url() -> str:
    return provider_runtime.default_ollama_base_url("MODULE4_OLLAMA_BASE_URL", "OLLAMA_BASE_URL") or "http://127.0.0.1:11434"


def _module4_openai_max_output_tokens() -> int:
    return max(2048, _int_env("MODULE4_OPENAI_MAX_OUTPUT_TOKENS", MODULE4_OPENAI_MAX_OUTPUT_TOKENS))


def _module4_ollama_num_predict() -> int:
    return max(2048, _int_env("MODULE4_OLLAMA_NUM_PREDICT", MODULE4_OLLAMA_NUM_PREDICT))


def _extract_json_text(payload: object) -> str:
    if isinstance(payload, str):
        return payload
    if isinstance(payload, list):
        parts = [_extract_json_text(item) for item in payload]
        return "\n".join(part for part in parts if part)
    if isinstance(payload, dict):
        if isinstance(payload.get("output_text"), str):
            return str(payload["output_text"])
        if isinstance(payload.get("text"), str):
            return str(payload["text"])
        if isinstance(payload.get("content"), str):
            return str(payload["content"])
        if isinstance(payload.get("content"), list):
            return _extract_json_text(payload["content"])
        if isinstance(payload.get("message"), dict):
            message = payload["message"]
            if isinstance(message.get("content"), str):
                return str(message["content"])
            if isinstance(message.get("content"), list):
                return _extract_json_text(message["content"])
        for key in ("output", "choices", "messages", "response", "data"):
            if key in payload:
                extracted = _extract_json_text(payload[key])
                if extracted:
                    return extracted
    return ""


def _json_from_text(text: str) -> str:
    stripped = text.strip()
    stripped = re.sub(r"^```(?:json)?\s*", "", stripped, flags=re.IGNORECASE)
    stripped = re.sub(r"\s*```$", "", stripped)
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("The report writer response did not contain JSON.")
    return stripped[start : end + 1]


def _clean_text_list(values: list[str], *, limit: int = 4) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        text = _format_fact_sentence(value)
        if text and text not in cleaned:
            cleaned.append(text)
    return cleaned[:limit]


def _mode_specific_keywords(report_mode: str) -> dict[str, list[str]]:
    if report_mode == "operational":
        return {
            "lead_in": ["status", "bottlenecks", "what changed", "intervention guidance"],
            "emphasis": ["operations", "throughput", "service levels"],
        }
    if report_mode == "analyst":
        return {
            "lead_in": ["findings", "driver hypotheses", "caveats", "next questions"],
            "emphasis": ["evidence", "explanation", "diagnostic depth"],
        }
    return {
        "lead_in": ["decision thesis", "implications", "recommended actions", "watchouts"],
        "emphasis": ["decision-making", "priority setting", "what matters most"],
    }


def _normalize_openai_schema_node(node: object) -> object:
    if isinstance(node, dict):
        normalized = {key: _normalize_openai_schema_node(value) for key, value in node.items() if key != "default"}
        properties = normalized.get("properties")
        if isinstance(properties, dict):
            normalized["required"] = list(properties.keys())
            normalized.setdefault("additionalProperties", False)
        for composite_key in ("$defs", "definitions", "properties"):
            composite = normalized.get(composite_key)
            if isinstance(composite, dict):
                normalized[composite_key] = {
                    key: _normalize_openai_schema_node(value) for key, value in composite.items()
                }
        for composite_key in ("items", "anyOf", "oneOf", "allOf"):
            if composite_key in normalized:
                normalized[composite_key] = _normalize_openai_schema_node(normalized[composite_key])
        return normalized
    if isinstance(node, list):
        return [_normalize_openai_schema_node(item) for item in node]
    return node


def _format_provider_error(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        error_payload = payload.get("error")
        if isinstance(error_payload, dict):
            message = str(error_payload.get("message") or "").strip()
            code = str(error_payload.get("code") or "").strip()
            error_type = str(error_payload.get("type") or "").strip()
            parts = [part for part in (message, code, error_type) if part]
            if parts:
                return " | ".join(parts)
    return " ".join(response.text.strip().split())


def _provider_connectivity_error(provider: str, endpoint: str, exc: httpx.HTTPError) -> ValueError:
    endpoint_label = endpoint.rstrip("/") if endpoint else provider
    if isinstance(exc, httpx.ConnectError):
        return ValueError(
            f"{provider} report writer is unavailable at {endpoint_label}. "
            f"Start the provider service or confirm its base URL, then retry."
        )
    if isinstance(exc, httpx.TimeoutException):
        return ValueError(
            f"{provider} report writer timed out while contacting {endpoint_label}. Retry after the provider is responsive."
        )
    return ValueError(f"{provider} report writer request failed at {endpoint_label}: {exc}")


def _response_schema() -> dict[str, object]:
    schema = copy.deepcopy(ReportWriterDraftResult.model_json_schema())
    normalized = _normalize_openai_schema_node(schema)
    if not isinstance(normalized, dict):
        raise ValueError("OpenAI response schema must be an object.")
    properties = normalized.get("properties")
    if isinstance(properties, dict):
        for field_name in (
            "usage_input_tokens",
            "usage_output_tokens",
            "usage_total_tokens",
            "estimated_cost_usd",
        ):
            properties.pop(field_name, None)
    required = normalized.get("required")
    if isinstance(required, list):
        normalized["required"] = [
            field_name
            for field_name in required
            if field_name
            not in {
                "usage_input_tokens",
                "usage_output_tokens",
                "usage_total_tokens",
                "estimated_cost_usd",
            }
        ]
    return normalized


def _build_prompt(request: ReportWriterRequest) -> tuple[str, str]:
    mode_keywords = _mode_specific_keywords(request.report_mode)
    system_prompt = (
        "You are writing a polished report brief for a structured-first AI report builder.\n"
        "Return only JSON that matches the requested schema.\n"
        "Ground every narrative claim to the supplied deterministic section facts.\n"
        "Treat report_mode='executive' as a concise decision brief, report_mode='operational' as a manager dashboard narrative, and report_mode='analyst' as a denser analytical summary.\n"
        "Use the full token budget to produce substantive, mode-appropriate writing rather than compressing the answer.\n"
        "Do not mention formulas, file paths, renderer internals, methodology rails, blueprints, or trust plumbing.\n"
        "Do not write filler such as 'for this section' or 'the strongest visible segment is'.\n"
        "Keep the summary business-facing and faithful to the operator question.\n"
        "Every section must say what the data says, what it suggests, and why it matters now.\n"
        "Executive briefs should foreground the decision thesis, implications, recommended actions, and watchouts.\n"
        "Operational briefs should foreground status, bottlenecks, what changed, and intervention guidance.\n"
        "Analyst briefs should foreground findings, driver hypotheses, evidence interpretation, caveats, and next questions.\n"
        "Prefer concrete findings over generic narration and avoid repeating the same sentence structure across sections."
    )
    user_prompt = json.dumps(
        {
            "audience": request.audience,
            "report_mode": request.report_mode,
            "operator_question": request.operator_question,
            "decision_summary": request.decision_summary,
            "story_title": request.story_title,
            "story_subtitle": request.story_subtitle,
            "archetype": request.archetype,
            "mode_requirements": {
                "lead_in": mode_keywords["lead_in"],
                "emphasis": mode_keywords["emphasis"],
                "required_section_fields": [
                    "what_the_data_says",
                    "what_it_suggests",
                    "why_it_matters_now",
                    "recommended_actions",
                    "next_questions",
                ],
            },
            "quality_notes": request.quality_notes[:8],
            "sections": [section.model_dump(mode="json") for section in request.sections],
            "previous_brief": request.previous_brief,
            "revision_focus": request.revision_focus,
            "response_rules": [
                "Write a mode-specific report brief that differs materially by audience and report mode.",
                "Prefer 3 to 4 substantive executive summary bullets rather than a single generic paragraph.",
                "Use section facts directly and make any inference explicit through wording, not unexplained filler.",
                "If revision_focus is provided, address those items directly and tighten only the weak areas.",
            ],
        },
        indent=2,
    )
    return system_prompt, user_prompt


def _format_fact_sentence(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text.endswith("."):
        return text
    return f"{text}."


def _section_narrative_fields(section: ReportWriterSectionFact, facts: list[str]) -> dict[str, object]:
    data_sentence = facts[0] if facts else section.why_this_section_exists or section.question_answered or ""
    suggestion_sentence = (
        section.relevance_reason
        or section.why_this_section_exists
        or section.question_answered
        or "This section isolates the strongest question-matched signal."
    )
    matters_sentence = (
        f"This is the most decision-relevant view for {section.audience_fit or 'the intended audience'}."
        if section.audience_fit
        else "This is the most decision-relevant view for the report."
    )
    recommended_actions = [
        action
        for action in [
            f"Review the strongest segment in {section.title.lower()} for immediate follow-up.",
            f"Use {section.visual_strategy or 'the selected visual'} to compare the leading segments before exporting.",
        ]
        if action
    ]
    next_questions = [
        question
        for question in [
            f"What is driving the difference shown in {section.title.lower()}?",
            f"Which operational or patient segment should be examined next after {section.title.lower()}?",
        ]
        if question
    ]
    return {
        "what_the_data_says": _format_fact_sentence(data_sentence),
        "what_it_suggests": _format_fact_sentence(suggestion_sentence),
        "why_it_matters_now": _format_fact_sentence(matters_sentence),
        "recommended_actions": _clean_text_list(recommended_actions, limit=2),
        "next_questions": _clean_text_list(next_questions, limit=2),
    }


def _fallback_section(section: ReportWriterSectionFact) -> ReportWriterDraftSection:
    facts = [item for item in section.key_facts if item][:3]
    paragraphs: list[str] = []
    if section.question_answered:
        paragraphs.append(
            _format_fact_sentence(
                f"This view answers '{section.question_answered}' using the strongest deterministic metric and grouping available"
            )
        )
    if facts:
        paragraphs.append(_format_fact_sentence(" ".join(facts[:2])))
    elif section.why_this_section_exists:
        paragraphs.append(_format_fact_sentence(section.why_this_section_exists))
    if section.caveats:
        paragraphs.append(_format_fact_sentence(section.caveats[0]))
    rich_fields = _section_narrative_fields(section, facts)
    return ReportWriterDraftSection(
        section_id=section.section_id,
        title=section.title,
        section_type=section.section_type,
        question_answered=section.question_answered,
        why_this_section_exists=section.why_this_section_exists,
        audience_fit=section.audience_fit,
        relevance_score=section.relevance_score,
        relevance_reason=section.relevance_reason,
        visual_strategy=section.visual_strategy,
        metric_focus=list(section.metric_focus[:3]),
        narrative_goal=section.question_answered or section.why_this_section_exists,
        what_the_data_says=rich_fields["what_the_data_says"],
        what_it_suggests=rich_fields["what_it_suggests"],
        why_it_matters_now=rich_fields["why_it_matters_now"],
        narrative_paragraphs=[item for item in paragraphs if item][:2],
        insight_claims=facts[:2],
        recommended_actions=list(rich_fields["recommended_actions"]),
        next_questions=list(rich_fields["next_questions"]),
        quality_notes=list(section.caveats[:2]),
    )


def _mode_brief_lists(request: ReportWriterRequest, sections: list[ReportWriterDraftSection]) -> dict[str, list[str]]:
    section_facts = [item for section in sections for item in section.insight_claims[:2]]
    section_actions = [item for section in sections for item in section.recommended_actions[:2]]
    section_questions = [item for section in sections for item in section.next_questions[:2]]
    section_suggestions = [item for section in sections for item in (section.what_it_suggests,) if item]
    if request.report_mode == "operational":
        return {
            "executive_summary": _clean_text_list(
                [
                    request.decision_summary,
                    *section_facts[:2],
                ],
                limit=3,
            ),
            "implications": _clean_text_list(
                [
                    *section_suggestions[:3],
                ],
                limit=4,
            ),
            "recommended_actions": _clean_text_list(
                [
                    *section_actions[:4],
                    "Prioritize the operational bottleneck highlighted in the strongest section.",
                ],
                limit=4,
            ),
            "watchouts": _clean_text_list(
                [*request.quality_notes[:2], *[section.why_it_matters_now for section in sections if section.why_it_matters_now][:2]],
                limit=3,
            ),
            "operational_summary": _clean_text_list(
                [
                    request.decision_summary,
                    *[section.what_the_data_says for section in sections if section.what_the_data_says][:3],
                ],
                limit=4,
            ),
            "bottlenecks": _clean_text_list(
                [
                    *[section.relevance_reason for section in sections if section.relevance_reason][:3],
                    *[section.quality_notes[0] for section in sections if section.quality_notes],
                ],
                limit=4,
            ),
            "key_changes": _clean_text_list(
                [
                    *[section.what_it_suggests for section in sections if section.what_it_suggests][:3],
                ],
                limit=4,
            ),
            "intervention_guidance": _clean_text_list(
                [
                    *section_actions[:3],
                    "Escalate the most actionable bottleneck to the operating team.",
                ],
                limit=4,
            ),
            "analyst_findings": _clean_text_list(section_facts, limit=3),
            "driver_hypotheses": _clean_text_list(section_suggestions, limit=3),
            "next_questions": _clean_text_list(section_questions, limit=3),
        }
    if request.report_mode == "analyst":
        return {
            "executive_summary": _clean_text_list(
                [
                    request.decision_summary,
                    *section_facts[:2],
                ],
                limit=3,
            ),
            "implications": _clean_text_list(section_suggestions, limit=4),
            "recommended_actions": _clean_text_list(section_actions, limit=4),
            "watchouts": _clean_text_list(request.quality_notes[:3], limit=3),
            "operational_summary": _clean_text_list(
                [section.what_the_data_says for section in sections if section.what_the_data_says],
                limit=3,
            ),
            "bottlenecks": _clean_text_list(
                [section.why_it_matters_now for section in sections if section.why_it_matters_now],
                limit=3,
            ),
            "key_changes": _clean_text_list(
                [section.what_it_suggests for section in sections if section.what_it_suggests],
                limit=3,
            ),
            "intervention_guidance": _clean_text_list(section_actions, limit=3),
            "analyst_findings": _clean_text_list(
                [
                    *section_facts[:4],
                    *[section.what_the_data_says for section in sections if section.what_the_data_says][:2],
                ],
                limit=4,
            ),
            "driver_hypotheses": _clean_text_list(
                [section.what_it_suggests for section in sections if section.what_it_suggests],
                limit=4,
            ),
            "next_questions": _clean_text_list(section_questions, limit=4),
        }
    return {
        "executive_summary": _clean_text_list(
            [
                request.decision_summary,
                *section_facts[:3],
            ],
            limit=4,
        ),
        "implications": _clean_text_list(section_suggestions, limit=4),
        "recommended_actions": _clean_text_list(section_actions, limit=4),
        "watchouts": _clean_text_list(
            [*request.quality_notes[:2], *[section.quality_notes[0] for section in sections if section.quality_notes][:2]],
            limit=3,
        ),
        "operational_summary": _clean_text_list(
            [section.what_the_data_says for section in sections if section.what_the_data_says],
            limit=3,
        ),
        "bottlenecks": _clean_text_list(
            [section.what_it_suggests for section in sections if section.what_it_suggests],
            limit=3,
        ),
        "key_changes": _clean_text_list(
            [section.why_it_matters_now for section in sections if section.why_it_matters_now],
            limit=3,
        ),
        "intervention_guidance": _clean_text_list(section_actions, limit=3),
        "analyst_findings": _clean_text_list(
            [*section_facts[:4], *[section.what_the_data_says for section in sections if section.what_the_data_says][:2]],
            limit=4,
        ),
        "driver_hypotheses": _clean_text_list(section_suggestions, limit=4),
        "next_questions": _clean_text_list(section_questions, limit=4),
    }


def _fallback_draft(request: ReportWriterRequest) -> ReportWriterDraftResult:
    sections = [_fallback_section(section) for section in request.sections]
    mode_lists = _mode_brief_lists(request, sections)
    executive_points = list(dict.fromkeys([*mode_lists["executive_summary"], *mode_lists["implications"]]))[:4]
    thesis = (
        executive_points[0]
        if executive_points
        else f"The report answers '{request.operator_question}'."
    )
    audience_summary = (
        f"This draft is tuned for a {request.audience} audience and emphasizes the highest-confidence computed findings."
    )
    quality_notes = list(dict.fromkeys([*request.quality_notes[:4], "Narrative stayed inside the deterministic metric boundary."]))
    return ReportWriterDraftResult(
        report_mode=request.report_mode,
        executive_thesis=thesis,
        audience_summary=audience_summary,
        executive_summary=executive_points,
        implications=mode_lists["implications"],
        recommended_actions=mode_lists["recommended_actions"],
        watchouts=mode_lists["watchouts"],
        operational_summary=mode_lists["operational_summary"],
        bottlenecks=mode_lists["bottlenecks"],
        key_changes=mode_lists["key_changes"],
        intervention_guidance=mode_lists["intervention_guidance"],
        analyst_findings=mode_lists["analyst_findings"],
        driver_hypotheses=mode_lists["driver_hypotheses"],
        next_questions=mode_lists["next_questions"],
        sections=sections,
        quality_notes=quality_notes[:5],
        reviewer_pass_applied=bool(request.revision_focus),
        reviewer_focus=list(dict.fromkeys(request.revision_focus[:4])),
        reviewer_summary=[
            "Deterministic fallback writer produced the brief.",
            *(
                [f"Revision focus: {', '.join(request.revision_focus[:3])}."]
                if request.revision_focus
                else []
            ),
        ],
    )


def _to_report_brief(
    *,
    session_id: str,
    draft: ReportWriterDraftResult,
    provider_name: str,
    model_name: str,
) -> ReportBrief:
    return ReportBrief(
        session_id=session_id,
        report_mode=draft.report_mode,
        executive_thesis=draft.executive_thesis,
        audience_summary=draft.audience_summary,
        executive_summary=list(draft.executive_summary),
        implications=list(draft.implications),
        recommended_actions=list(draft.recommended_actions),
        watchouts=list(draft.watchouts),
        operational_summary=list(draft.operational_summary),
        bottlenecks=list(draft.bottlenecks),
        key_changes=list(draft.key_changes),
        intervention_guidance=list(draft.intervention_guidance),
        analyst_findings=list(draft.analyst_findings),
        driver_hypotheses=list(draft.driver_hypotheses),
        next_questions=list(draft.next_questions),
        sections=[
            ReportBriefSection(
                section_id=section.section_id,
                title=section.title,
                section_type=section.section_type,
                question_answered=section.question_answered,
                why_this_section_exists=section.why_this_section_exists,
                audience_fit=_coerce_report_mode(section.audience_fit, draft.report_mode),
                relevance_score=section.relevance_score,
                relevance_reason=section.relevance_reason,
                visual_strategy=section.visual_strategy,
                metric_focus=list(section.metric_focus),
                narrative_goal=section.narrative_goal,
                what_the_data_says=section.what_the_data_says,
                what_it_suggests=section.what_it_suggests,
                why_it_matters_now=section.why_it_matters_now,
                narrative_paragraphs=list(section.narrative_paragraphs),
                insight_claims=list(section.insight_claims),
                recommended_actions=list(section.recommended_actions),
                next_questions=list(section.next_questions),
                quality_notes=list(section.quality_notes),
            )
            for section in draft.sections
        ],
        quality_notes=list(draft.quality_notes),
        reviewer_pass_applied=draft.reviewer_pass_applied,
        reviewer_focus=list(draft.reviewer_focus),
        reviewer_summary=list(draft.reviewer_summary),
        strategy_provider=provider_name,
        strategy_model=model_name,
        strategy_input_tokens=draft.usage_input_tokens,
        strategy_output_tokens=draft.usage_output_tokens,
        strategy_total_tokens=draft.usage_total_tokens,
        strategy_estimated_cost_usd=draft.estimated_cost_usd,
    )


class OpenAIReportWriter:
    provider_name = "openai"

    def __init__(
        self,
        *,
        model_name: str | None = None,
        ollama_base_url: str | None = None,
        ollama_model: str | None = None,
    ) -> None:
        self.api_key = _env("OPENAI_API_KEY")
        self.model_name = model_name or _module4_openai_model()
        self.timeout_seconds = _float_env("MODULE4_LLM_TIMEOUT_SECONDS", MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS)
        self.max_attempts = max(1, _int_env("MODULE4_OPENAI_RETRY_ATTEMPTS", 3))
        self.ollama_base_url = (ollama_base_url or _module4_ollama_base_url()).rstrip("/")
        self.ollama_model = ollama_model or _module4_ollama_model()
        self.runtime_retry_attempts = 0
        self.preferred_provider = self.provider_name
        self.preferred_model = self.model_name
        self.effective_provider = self.provider_name
        self.effective_model = self.model_name
        self.fallback_reason = None
        self.retry_hint = None
        self.runtime_event_callback: Callable[[ReportWriterRuntimeEvent], None] | None = None
        self.active_operation: str | None = None
        self.attempt_number = 0
        self.attempt_started_at: str | None = None
        self.attempt_deadline_at: str | None = None
        if not self.api_key:
            raise ValueError("Module 4 report writer requires OPENAI_API_KEY when MODULE4_LLM_PROVIDER=openai.")

    def _emit_runtime_event(
        self,
        *,
        provider: str,
        model: str,
        fallback_reason: str | None = None,
        retry_hint: str | None = None,
        retry_attempts: int | None = None,
        event_text: str | None = None,
        active_operation: str | None = None,
        attempt_number: int | None = None,
        attempt_started_at: str | None = None,
        attempt_deadline_at: str | None = None,
    ) -> None:
        setattr(self, "effective_provider", provider)
        setattr(self, "effective_model", model)
        setattr(self, "fallback_reason", fallback_reason)
        setattr(self, "retry_hint", retry_hint)
        if retry_attempts is not None:
            setattr(self, "runtime_retry_attempts", retry_attempts)
        if active_operation is not None:
            setattr(self, "active_operation", active_operation)
        if attempt_number is not None:
            setattr(self, "attempt_number", attempt_number)
        if attempt_started_at is not None:
            setattr(self, "attempt_started_at", attempt_started_at)
        if attempt_deadline_at is not None:
            setattr(self, "attempt_deadline_at", attempt_deadline_at)
        callback = getattr(self, "runtime_event_callback", None)
        if callback is None:
            return
        callback(
            ReportWriterRuntimeEvent(
                preferred_provider=getattr(self, "preferred_provider", self.provider_name),
                preferred_model=getattr(self, "preferred_model", self.model_name),
                effective_provider=provider,
                effective_model=model,
                fallback_reason=fallback_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                event_text=event_text,
                active_operation=active_operation,
                attempt_number=attempt_number,
                attempt_started_at=attempt_started_at,
                attempt_deadline_at=attempt_deadline_at,
            )
        )

    def _start_attempt_event(self, *, provider: str, model: str, attempt_number: int) -> tuple[str, str]:
        started_at = utc_now_iso()
        deadline_at = _iso_after_seconds(started_at, MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS)
        active_operation = f"drafting_report_brief_{provider}"
        provider_label = "OpenAI" if provider == "openai" else "Ollama" if provider == "ollama" else provider.title()
        self._emit_runtime_event(
            provider=provider,
            model=model,
            retry_attempts=attempt_number,
            event_text=f"{provider_label} attempt {attempt_number} started.",
            active_operation=active_operation,
            attempt_number=attempt_number,
            attempt_started_at=started_at,
            attempt_deadline_at=deadline_at,
        )
        return started_at, deadline_at

    def _runtime_error(
        self,
        message: str,
        *,
        retry_hint: str | None = None,
        fallback_reason: str | None = None,
        retry_attempts: int,
        detail: list[str] | None = None,
        transient: bool = False,
    ) -> ReportWriterProviderRuntimeError:
        return ReportWriterProviderRuntimeError(
            message,
            retry_hint=retry_hint,
            preferred_provider=getattr(self, "preferred_provider", self.provider_name),
            preferred_model=getattr(self, "preferred_model", self.model_name),
            effective_provider=getattr(self, "effective_provider", self.provider_name),
            effective_model=getattr(self, "effective_model", self.model_name),
            fallback_reason=fallback_reason,
            retry_attempts=retry_attempts,
            detail=detail,
            transient=transient,
        )

    def _attempt_ollama_failover(
        self,
        request: ReportWriterRequest,
        *,
        retry_attempts: int,
        openai_issue: str,
        openai_retry_hint: str,
    ) -> ReportWriterDraftResult:
        preferred_provider = getattr(self, "preferred_provider", self.provider_name)
        preferred_model = getattr(self, "preferred_model", self.model_name)
        prior_fallback_reason = getattr(self, "fallback_reason", None)
        probe = provider_runtime.probe_ollama_model(
            base_url=self.ollama_base_url,
            model_name=self.ollama_model,
            timeout_seconds=min(self.timeout_seconds, 15.0),
            use_cache=False,
        )
        if not probe.available:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts. {probe.message or openai_issue}",
            )
            retry_hint = probe.retry_hint or openai_retry_hint
            self._emit_runtime_event(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                event_text="OpenAI hit a temporary outage, and the Ollama backup path was unavailable.",
            )
            raise self._runtime_error(
                "OpenAI had a temporary outage while drafting the report brief, and the Ollama backup path was not available.",
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    probe.message or "Ollama backup is unavailable.",
                ],
                transient=True,
            )

        try:
            fallback_writer = OllamaReportWriter(
                base_url=self.ollama_base_url,
                model_name=self.ollama_model,
            )
            fallback_writer.preferred_provider = preferred_provider
            fallback_writer.preferred_model = preferred_model
            fallback_writer.runtime_event_callback = getattr(self, "runtime_event_callback", None)
            result = fallback_writer.draft_report_brief(request)
        except ValueError as exc:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts. Ollama backup also failed: {exc}",
            )
            retry_hint = openai_retry_hint
            self._emit_runtime_event(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                event_text="OpenAI hit a temporary outage, and the Ollama backup path also failed.",
            )
            raise self._runtime_error(
                "OpenAI had a temporary outage while drafting the report brief, and the Ollama backup path also failed.",
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    f"Ollama backup failure: {exc}",
                ],
                transient=True,
            ) from exc

        fallback_reason = _merge_reason(
            prior_fallback_reason,
            f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts, so Module 4 used Ollama {self.ollama_model}.",
        )
        retry_hint = "OpenAI had a temporary outage. Module 4 recovered through the Ollama backup path for this draft."
        self._emit_runtime_event(
            provider="ollama",
            model=self.ollama_model,
            fallback_reason=fallback_reason,
            retry_hint=retry_hint,
            retry_attempts=retry_attempts,
            event_text="Recovered through the Ollama backup path after a temporary OpenAI outage.",
            active_operation=getattr(fallback_writer, "active_operation", "drafting_report_brief_ollama"),
            attempt_number=getattr(fallback_writer, "attempt_number", 1),
            attempt_started_at=getattr(fallback_writer, "attempt_started_at", None),
            attempt_deadline_at=getattr(fallback_writer, "attempt_deadline_at", None),
        )
        return result

    def draft_report_brief(self, request: ReportWriterRequest) -> ReportWriterDraftResult:
        system_prompt, user_prompt = _build_prompt(request)
        payload = {
            "model": self.model_name,
            "input": [
                {"role": "system", "content": [{"type": "input_text", "text": system_prompt}]},
                {"role": "user", "content": [{"type": "input_text", "text": user_prompt}]},
            ],
            "max_output_tokens": _module4_openai_max_output_tokens(),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "report_brief",
                    "schema": _response_schema(),
                    "strict": True,
                }
            },
        }
        endpoint = "https://api.openai.com/v1/responses"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        response: httpx.Response | None = None
        self.runtime_retry_attempts = 0
        try:
            with httpx.Client(timeout=min(self.timeout_seconds, MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS)) as client:
                for attempt in range(1, self.max_attempts + 1):
                    self.runtime_retry_attempts = attempt
                    attempt_started_at, attempt_deadline_at = self._start_attempt_event(
                        provider="openai",
                        model=self.model_name,
                        attempt_number=attempt,
                    )
                    try:
                        response = client.post(
                            endpoint,
                            headers=headers,
                            json=payload,
                        )
                    except httpx.HTTPError as exc:
                        if attempt < self.max_attempts and _is_transient_openai_http_error(exc):
                            self._emit_runtime_event(
                                provider="openai",
                                model=self.model_name,
                                retry_hint="Retrying the OpenAI report writer after a temporary connectivity problem.",
                                retry_attempts=attempt,
                                event_text="OpenAI is retrying after a temporary connectivity problem.",
                                active_operation="drafting_report_brief_openai",
                                attempt_number=attempt,
                                attempt_started_at=attempt_started_at,
                                attempt_deadline_at=attempt_deadline_at,
                            )
                            time.sleep(_retry_delay_seconds(attempt))
                            continue
                        if _is_transient_openai_http_error(exc):
                            return self._attempt_ollama_failover(
                                request,
                                retry_attempts=attempt,
                                openai_issue=str(exc),
                                openai_retry_hint="Retry when OpenAI is responsive, or confirm the Ollama backup path is healthy.",
                            )
                        raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
                    if response.status_code in OPENAI_TRANSIENT_STATUS_CODES and attempt < self.max_attempts:
                        self._emit_runtime_event(
                            provider="openai",
                            model=self.model_name,
                            retry_hint="Retrying the OpenAI report writer after a temporary upstream error.",
                            retry_attempts=attempt,
                            event_text="OpenAI is retrying after a temporary upstream error.",
                            active_operation="drafting_report_brief_openai",
                            attempt_number=attempt,
                            attempt_started_at=attempt_started_at,
                            attempt_deadline_at=attempt_deadline_at,
                        )
                        time.sleep(_retry_delay_seconds(attempt))
                        continue
                    if response.status_code in OPENAI_TRANSIENT_STATUS_CODES:
                        return self._attempt_ollama_failover(
                            request,
                            retry_attempts=attempt,
                            openai_issue=_format_provider_error(response),
                            openai_retry_hint="Retry when OpenAI recovers, or confirm the Ollama backup path is healthy and retry.",
                        )
                    break
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
        if response is None:
            raise ValueError("OpenAI report writer did not return a response.")
        if response.status_code >= 400:
            message = f"OpenAI report writer request failed with {response.status_code}: {_format_provider_error(response)}"
            raise self._runtime_error(
                message,
                retry_hint="Confirm the OpenAI provider configuration, then retry report generation.",
                retry_attempts=self.runtime_retry_attempts or 1,
                detail=[message],
            )
        body = response.json()
        usage = extract_openai_usage(body)
        raw_text = _extract_json_text(body)
        result_json = _json_from_text(raw_text)
        result = ReportWriterDraftResult.model_validate_json(result_json)
        self._emit_runtime_event(
            provider="openai",
            model=self.model_name,
            fallback_reason=getattr(self, "fallback_reason", None),
            retry_hint=getattr(self, "retry_hint", None),
            retry_attempts=self.runtime_retry_attempts or 1,
            event_text=None,
            active_operation="drafting_report_brief_openai",
            attempt_number=getattr(self, "attempt_number", self.runtime_retry_attempts or 1),
            attempt_started_at=getattr(self, "attempt_started_at", None),
            attempt_deadline_at=getattr(self, "attempt_deadline_at", None),
        )
        return result.model_copy(
            update={
                "usage_input_tokens": usage.input_tokens if usage is not None else None,
                "usage_output_tokens": usage.output_tokens if usage is not None else None,
                "usage_total_tokens": usage.total_tokens if usage is not None else None,
                "estimated_cost_usd": estimate_openai_cost_usd(self.model_name, usage),
            }
        )


class OllamaReportWriter:
    provider_name = "ollama"

    def __init__(self, *, base_url: str | None = None, model_name: str | None = None) -> None:
        self.base_url = (base_url or _module4_ollama_base_url()).rstrip("/")
        self.model_name = model_name or _module4_ollama_model()
        self.timeout_seconds = _float_env("MODULE4_LLM_TIMEOUT_SECONDS", MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS)
        self.runtime_retry_attempts = 0
        self.preferred_provider = self.provider_name
        self.preferred_model = self.model_name
        self.effective_provider = self.provider_name
        self.effective_model = self.model_name
        self.fallback_reason = None
        self.retry_hint = None
        self.runtime_event_callback: Callable[[ReportWriterRuntimeEvent], None] | None = None
        self.active_operation: str | None = None
        self.attempt_number = 0
        self.attempt_started_at: str | None = None
        self.attempt_deadline_at: str | None = None
        if not self.base_url or not self.model_name:
            raise ValueError(
                "Module 4 report writer requires MODULE4_OLLAMA_BASE_URL or OLLAMA_BASE_URL and MODULE4_OLLAMA_MODEL when using Ollama."
            )

    def _emit_runtime_event(
        self,
        *,
        provider: str,
        model: str,
        fallback_reason: str | None = None,
        retry_hint: str | None = None,
        retry_attempts: int | None = None,
        event_text: str | None = None,
        active_operation: str | None = None,
        attempt_number: int | None = None,
        attempt_started_at: str | None = None,
        attempt_deadline_at: str | None = None,
    ) -> None:
        self.effective_provider = provider
        self.effective_model = model
        self.fallback_reason = fallback_reason
        self.retry_hint = retry_hint
        if retry_attempts is not None:
            self.runtime_retry_attempts = retry_attempts
        if active_operation is not None:
            self.active_operation = active_operation
        if attempt_number is not None:
            self.attempt_number = attempt_number
        if attempt_started_at is not None:
            self.attempt_started_at = attempt_started_at
        if attempt_deadline_at is not None:
            self.attempt_deadline_at = attempt_deadline_at
        if self.runtime_event_callback is None:
            return
        self.runtime_event_callback(
            ReportWriterRuntimeEvent(
                preferred_provider=self.preferred_provider,
                preferred_model=self.preferred_model,
                effective_provider=provider,
                effective_model=model,
                fallback_reason=fallback_reason,
                retry_hint=retry_hint,
                retry_attempts=self.runtime_retry_attempts,
                event_text=event_text,
                active_operation=self.active_operation,
                attempt_number=self.attempt_number,
                attempt_started_at=self.attempt_started_at,
                attempt_deadline_at=self.attempt_deadline_at,
            )
        )

    def draft_report_brief(self, request: ReportWriterRequest) -> ReportWriterDraftResult:
        system_prompt, user_prompt = _build_prompt(request)
        payload = {
            "model": self.model_name,
            "stream": False,
            "format": _response_schema(),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {"temperature": 0, "num_predict": _module4_ollama_num_predict()},
        }
        endpoint = f"{self.base_url}/api/chat"
        self.runtime_retry_attempts = 1
        attempt_started_at = utc_now_iso()
        attempt_deadline_at = _iso_after_seconds(attempt_started_at, MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS)
        self._emit_runtime_event(
            provider="ollama",
            model=self.model_name,
            retry_attempts=1,
            event_text="Ollama attempt 1 started.",
            active_operation="drafting_report_brief_ollama",
            attempt_number=1,
            attempt_started_at=attempt_started_at,
            attempt_deadline_at=attempt_deadline_at,
        )
        try:
            with httpx.Client(timeout=min(self.timeout_seconds, MODULE4_PROVIDER_ATTEMPT_LEASE_SECONDS)) as client:
                response = client.post(endpoint, json=payload)
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("Ollama", endpoint, exc) from exc
        if response.status_code >= 400:
            raise ValueError(f"Ollama report writer request failed with {response.status_code}: {response.text.strip()}")
        body = response.json()
        raw_text = _extract_json_text(body)
        result_json = _json_from_text(raw_text)
        self._emit_runtime_event(
            provider="ollama",
            model=self.model_name,
            retry_attempts=1,
            active_operation="drafting_report_brief_ollama",
            attempt_number=1,
            attempt_started_at=attempt_started_at,
            attempt_deadline_at=attempt_deadline_at,
        )
        return ReportWriterDraftResult.model_validate_json(result_json)


class FixtureReportWriter:
    provider_name = "fixture"
    model_name = "fixture-report-writer"

    def draft_report_brief(self, request: ReportWriterRequest) -> ReportWriterDraftResult:
        return _fallback_draft(request)


class DeterministicReportWriter:
    provider_name = "deterministic"
    model_name = "deterministic-report-writer"

    def draft_report_brief(self, request: ReportWriterRequest) -> ReportWriterDraftResult:
        return _fallback_draft(request)


def create_report_writer_provider() -> ReportWriterProvider:
    if "PYTEST_CURRENT_TEST" in os.environ:
        return FixtureReportWriter()

    provider = (_env("MODULE4_LLM_PROVIDER") or DEFAULT_MODULE4_PROVIDER).lower()
    if provider == "fixture":
        return FixtureReportWriter()
    if provider == "deterministic":
        return DeterministicReportWriter()
    if provider not in {"openai", "ollama", "auto"}:
        raise ValueError("Unsupported MODULE4_LLM_PROVIDER. Use 'openai', 'ollama', 'auto', 'fixture', or 'deterministic'.")

    desired_provider = "openai" if provider == "auto" else provider
    resolution = provider_runtime.resolve_runtime(
        desired_provider=desired_provider,
        desired_model=_module4_openai_model() if desired_provider == "openai" else _module4_ollama_model(),
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model_candidates=provider_runtime.unique_models(
            _module4_openai_model(),
            provider_runtime.DEFAULT_OPENAI_FALLBACK_MODEL,
        ),
        ollama_base_url=_module4_ollama_base_url(),
        ollama_model=_module4_ollama_model(),
    )
    if resolution.status == "blocked" or not resolution.effective_provider or not resolution.effective_model:
        error = ValueError(
            resolution.fallback_reason
            or "Module 4 report writer could not resolve a live provider."
        )
        setattr(error, "retry_hint", resolution.retry_hint)
        raise error
    if resolution.effective_provider == "openai":
        writer: ReportWriterProvider = OpenAIReportWriter(
            model_name=resolution.effective_model,
            ollama_base_url=_module4_ollama_base_url(),
            ollama_model=_module4_ollama_model(),
        )
    else:
        writer = OllamaReportWriter(base_url=_module4_ollama_base_url(), model_name=resolution.effective_model)

    setattr(writer, "preferred_provider", resolution.desired_provider)
    setattr(writer, "preferred_model", resolution.desired_model)
    setattr(writer, "effective_provider", resolution.effective_provider)
    setattr(writer, "effective_model", resolution.effective_model)
    setattr(writer, "fallback_reason", resolution.fallback_reason)
    setattr(writer, "retry_hint", resolution.retry_hint)
    return writer


def _build_writer_request(
    *,
    session_id: str,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_plan: ReportPlan,
    computed_report_data: ComputedReportData,
    previous_brief: ReportBrief | None = None,
    revision_focus: list[str] | None = None,
) -> ReportWriterRequest:
    operator_question = report_intent.operator_question if report_intent else report_plan.story_subtitle or "What should the report answer?"
    decision_summary = report_intent.decision_summary if report_intent else report_plan.story_title or operator_question
    story_title = report_storyboard.story_title if report_storyboard and report_storyboard.story_title else report_plan.story_title or decision_summary
    story_subtitle = report_storyboard.subtitle if report_storyboard else report_plan.story_subtitle
    audience = report_intent.audience if report_intent else report_plan.audience_mode
    quality_notes = list(dict.fromkeys([*(report_intent.quality_notes[:3] if report_intent else []), *report_plan.assumptions[:4]]))
    section_map = {section.section_id: section for section in computed_report_data.sections}
    sections: list[ReportWriterSectionFact] = []
    for plan_section in report_plan.sections:
        if plan_section.surface != "report":
            continue
        computed_section = section_map.get(plan_section.section_id)
        key_facts = list(computed_section.key_facts if computed_section else [])
        if computed_section is not None:
            if computed_section.primary_value is not None and not key_facts:
                key_facts.append(
                    f"{plan_section.metrics[0].name if plan_section.metrics else plan_section.title}: {computed_section.primary_value}."
                )
            if computed_section.top_segment_label and computed_section.top_segment_value is not None:
                key_facts.append(
                    f"Top segment: {computed_section.top_segment_label} at {computed_section.top_segment_value:.2f}."
                )
            if computed_section.trend_direction != "unknown":
                key_facts.append(f"Trend direction: {computed_section.trend_direction}.")
            key_facts.extend(computed_section.notable_comparisons[:2])
        sections.append(
            ReportWriterSectionFact(
                section_id=plan_section.section_id,
                title=plan_section.title,
                section_type=plan_section.section_type,
                question_answered=plan_section.question_answered,
                why_this_section_exists=plan_section.why_this_section_exists,
                audience_fit=plan_section.audience_fit,
                relevance_score=plan_section.relevance_score,
                relevance_reason=plan_section.relevance_reason,
                visual_strategy=plan_section.visuals[0].kind if plan_section.visuals else None,
                metric_focus=[metric.name for metric in plan_section.metrics[:2]],
                key_facts=key_facts[:4],
                caveats=list(
                    dict.fromkeys(
                        [
                            *plan_section.caveats[:2],
                            *((computed_section.exclusions[:2]) if computed_section else []),
                        ]
                    )
                ),
            )
        )
    return ReportWriterRequest(
        session_id=session_id,
        audience=audience,
        report_mode=report_plan.report_mode,
        operator_question=operator_question,
        decision_summary=decision_summary,
        story_title=story_title,
        story_subtitle=story_subtitle,
        archetype=report_plan.archetype,
        quality_notes=quality_notes[:6],
        sections=sections,
        previous_brief=previous_brief.model_dump(mode="json") if previous_brief is not None else None,
        revision_focus=list(revision_focus or []),
    )


def build_report_brief(
    *,
    session_id: str,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_plan: ReportPlan,
    computed_report_data: ComputedReportData,
    previous_brief: ReportBrief | None = None,
    revision_focus: list[str] | None = None,
    runtime_event_callback: Callable[[ReportWriterRuntimeEvent], None] | None = None,
) -> ReportBrief:
    request = _build_writer_request(
        session_id=session_id,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_plan=report_plan,
        computed_report_data=computed_report_data,
        previous_brief=previous_brief,
        revision_focus=revision_focus,
    )
    provider = create_report_writer_provider()
    setattr(provider, "runtime_event_callback", runtime_event_callback)
    if runtime_event_callback is not None:
        runtime_event_callback(
            ReportWriterRuntimeEvent(
                preferred_provider=getattr(provider, "preferred_provider", provider.provider_name),
                preferred_model=getattr(provider, "preferred_model", provider.model_name),
                effective_provider=getattr(provider, "effective_provider", provider.provider_name),
                effective_model=getattr(provider, "effective_model", provider.model_name),
                fallback_reason=getattr(provider, "fallback_reason", None),
                retry_hint=getattr(provider, "retry_hint", None),
                retry_attempts=getattr(provider, "runtime_retry_attempts", 0),
                event_text=None,
            )
        )
    draft = provider.draft_report_brief(request)
    report_brief = _to_report_brief(
        session_id=session_id,
        draft=draft,
        provider_name=getattr(provider, "effective_provider", provider.provider_name),
        model_name=getattr(provider, "effective_model", provider.model_name),
    )
    reviewer_focus = list(dict.fromkeys((revision_focus or [])[:4]))
    reviewer_summary = list(report_brief.reviewer_summary)
    if reviewer_focus:
        reviewer_summary = [
            *reviewer_summary,
            f"Reviewer pass focused on: {', '.join(reviewer_focus[:3])}.",
        ]
    return report_brief.model_copy(
        update={
            "report_mode": report_plan.report_mode,
            "reviewer_pass_applied": bool(reviewer_focus),
            "reviewer_focus": reviewer_focus,
            "reviewer_summary": reviewer_summary[:5],
            "preferred_strategy_provider": getattr(provider, "preferred_provider", provider.provider_name),
            "preferred_strategy_model": getattr(provider, "preferred_model", provider.model_name),
            "strategy_fallback_reason": getattr(provider, "fallback_reason", None),
            "strategy_retry_hint": getattr(provider, "retry_hint", None),
            "strategy_retry_attempts": getattr(provider, "runtime_retry_attempts", None),
        }
    )


def smoke_test_report_writer() -> ReportWriterDraftResult:
    provider = create_report_writer_provider()
    request = ReportWriterRequest(
        session_id="smoke",
        audience="executive",
        operator_question="How long are patients waiting before a provider sees them?",
        decision_summary="Confirm the report writer can turn deterministic wait-time facts into a usable executive brief.",
        story_title="ED Wait Time Smoke Test",
        story_subtitle="Provider runtime validation",
        archetype="Executive Summary",
        quality_notes=["Smoke test request for Module 4 report writer readiness."],
        sections=[
            ReportWriterSectionFact(
                section_id="smoke-wait-time",
                title="Average Time to Provider",
                section_type="hero_kpi",
                question_answered="How long are patients waiting before a provider sees them?",
                why_this_section_exists="Validates provider-side report writing from deterministic report facts.",
                visual_strategy="headline_kpi",
                metric_focus=["avg_time_to_provider"],
                key_facts=[
                    "Average time to provider is 18 minutes.",
                    "Wait time narrowed by 3 minutes compared with the prior period.",
                ],
                caveats=["Smoke test only."],
            )
        ],
    )
    return provider.draft_report_brief(request)
