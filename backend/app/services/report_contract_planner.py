from __future__ import annotations

import copy
import json
import os
import re
import time
from typing import Protocol, runtime_checkable
from uuid import uuid4

import httpx
from pydantic import Field, ValidationError

from app.services import provider_runtime, report_visual_registry
from app.services.ai_runtime import (
    estimate_openai_cost_usd,
    extract_openai_usage,
    launcher_module_is_locked_to_ollama,
    local_ollama_model_for_module,
    ollama_keep_alive,
    resolved_acceptance_seed,
)
from app.models.contracts import (
    AnalysisType,
    ConfidenceLevel,
    DerivedMetricDefinition,
    GovernedKpiDefinition,
    KPIRegistryCandidate,
    MetricKind,
    ReportAudience,
    ReportContract,
    ReportFilterSelection,
    ReportIntent,
    ReportMode,
    ReportStoryboard,
    SemanticPackNlqExample,
    SemanticPackSemanticObject,
    SuggestedReportQuestion,
    StoryboardBlock,
    StrictModel,
)

DEFAULT_MODULE3_PROVIDER = "openai"
DEFAULT_MODULE3_OLLAMA_MODEL = "phi4:14b"
DEFAULT_MODULE3_OPENAI_MODEL = "gpt-5.4-mini"
OPENAI_TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}
MODULE3_CONTRACT_PROMPT_VERSION = "module3-contract-v2"
MODULE3_SUGGESTION_PROMPT_VERSION = "module3-suggestions-v1"
MODULE3_OLLAMA_CONTRACT_PROMPT_VERSION = "module3-contract-ollama-v2"
MODULE3_OLLAMA_SUGGESTION_PROMPT_VERSION = "module3-suggestions-ollama-v2"
MODULE3_OLLAMA_NUM_CTX = 4096
MODULE3_OLLAMA_CONTRACT_NUM_PREDICT = 900
MODULE3_OLLAMA_SUGGESTION_NUM_PREDICT = 600
MODULE3_OLLAMA_TOP_K = 40
MODULE3_OLLAMA_TOP_P = 0.85
MODULE3_OLLAMA_REPEAT_PENALTY = 1.05
MODULE3_OLLAMA_ACCEPTANCE_SEED = 20260405
MODULE3_OLLAMA_QWEN14_NUM_CTX = 4096
MODULE3_OLLAMA_QWEN14_CONTRACT_NUM_PREDICT = 650
MODULE3_OLLAMA_QWEN14_SUGGESTION_NUM_PREDICT = 420
ROW_COUNT_MEASURE = "record_count"
_NULL_SELECTIONS = {"", "null", "none", "n/a", "na", "not needed", "not_applicable"}
_FIELD_TOKEN_EXPANSIONS = {
    "acct": "account",
    "admit": "admission",
    "amt": "amount",
    "bal": "balance",
    "cd": "code",
    "dept": "department",
    "dsch": "discharge",
    "dttm": "datetime",
    "dx": "diagnosis",
    "enc": "encounter",
    "ethncty": "ethnicity",
    "fin": "financial",
    "guar": "guarantor",
    "id": "id",
    "lab": "lab",
    "loc": "location",
    "med": "medication",
    "mrn": "mrn",
    "nm": "name",
    "ord": "order",
    "pat": "patient",
    "payor": "payer",
    "prov": "provider",
    "px": "procedure",
    "rslt": "result",
    "sex": "sex",
    "spo2": "spo2",
    "src": "source",
    "st": "state",
}
_EXPLICIT_FIELD_ALIASES: dict[str, list[str]] = {
    "admit_dttm": ["admit datetime", "admission datetime", "admission date", "admit date time"],
    "dsch_dttm": ["discharge datetime", "discharge date", "discharge date time"],
    "bal_amt": ["balance amount", "financial exposure", "balance", "exposure amount"],
    "payor": ["payer", "payer mix", "payer category"],
    "prov_nm": ["provider name"],
    "prov_id": ["provider id"],
    "sex_cd": ["sex code", "sex at birth"],
}
_ROW_COUNT_ALIASES = {
    ROW_COUNT_MEASURE,
    "record count",
    "row count",
    "row volume",
    "volume",
    "count of records",
    "count of rows",
}


class ReportContractPlannerRequest(StrictModel):
    session_id: str
    dataset_name: str
    preferred_domain: str
    resolved_domain: str | None = None
    resolved_entity: str | None = None
    domain_resolution_summary: str | None = None
    domain_resolution_confidence: ConfidenceLevel | None = "medium"
    domain_resolution_reasons: list[str] = Field(default_factory=list)
    auto_lens_applied: bool = False
    extract_family: str
    row_meaning: str
    entity_name: str
    grain: str
    working_layer_summary: list[str] = Field(default_factory=list)
    residual_risk_summary: list[str] = Field(default_factory=list)
    safe_fields: list[str] = Field(default_factory=list)
    restricted_fields: list[str] = Field(default_factory=list)
    protected_fields: list[str] = Field(default_factory=list)
    candidate_measures: list[str] = Field(default_factory=list)
    candidate_dimensions: list[str] = Field(default_factory=list)
    candidate_time_fields: list[str] = Field(default_factory=list)
    kpi_candidates: list[KPIRegistryCandidate] = Field(default_factory=list)
    derived_metrics: list[DerivedMetricDefinition] = Field(default_factory=list)
    semantic_objects: list[SemanticPackSemanticObject] = Field(default_factory=list)
    governed_kpis: list[GovernedKpiDefinition] = Field(default_factory=list)
    nlq_examples: list[SemanticPackNlqExample] = Field(default_factory=list)
    field_synonyms: dict[str, list[str]] = Field(default_factory=dict)
    phi_policies: dict[str, str] = Field(default_factory=dict)
    ambiguity_rules: list[str] = Field(default_factory=list)
    supported_archetypes: list[str] = Field(default_factory=list)
    prompt: str
    follow_up_answers: dict[str, str] = Field(default_factory=dict)


class ReportContractDraftResult(StrictModel):
    status: str = "draft"
    business_question: str
    decision_summary: str = ""
    story_title: str = ""
    audience: ReportAudience = "general"
    report_mode: ReportMode = "executive"
    analysis_type: AnalysisType = "summary"
    report_objective: str = ""
    primary_metric_intent: str = ""
    section_priority_hints: list[str] = Field(default_factory=list)
    recommended_archetype: str = "Executive Summary"
    primary_metric_kind: MetricKind = "raw"
    primary_metric_id: str | None = None
    primary_formula_hint: str | None = None
    primary_metric_unit: str | None = None
    primary_measure: str | None = None
    comparison_measure: str | None = None
    primary_dimension: str | None = None
    primary_time_field: str | None = None
    what_i_heard: list[str] = Field(default_factory=list)
    what_will_be_built: list[str] = Field(default_factory=list)
    what_still_needs_your_answer: list[str] = Field(default_factory=list)
    blocks: list[StoryboardBlock] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    usage_input_tokens: int | None = None
    usage_output_tokens: int | None = None
    usage_total_tokens: int | None = None
    estimated_cost_usd: float | None = None


class ReportSuggestionBatchResult(StrictModel):
    status: str = "ready"
    batch_id: str = ""
    notes: list[str] = Field(default_factory=list)
    suggestions: list[SuggestedReportQuestion] = Field(default_factory=list)
    usage_input_tokens: int | None = None
    usage_output_tokens: int | None = None
    usage_total_tokens: int | None = None
    estimated_cost_usd: float | None = None


class OllamaReportContractDraftResult(StrictModel):
    status: str = "draft"
    business_question: str
    decision_summary: str = ""
    story_title: str = ""
    audience: ReportAudience = "general"
    report_mode: ReportMode = "executive"
    analysis_type: AnalysisType = "summary"
    recommended_archetype: str = "Executive Summary"
    primary_metric_kind: MetricKind = "raw"
    primary_metric_id: str | None = None
    primary_measure: str | None = None
    primary_dimension: str | None = None
    primary_time_field: str | None = None
    what_i_heard: list[str] = Field(default_factory=list)
    what_will_be_built: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)


class OllamaSuggestedReportQuestion(StrictModel):
    question: str
    why_it_matters: str
    primary_metric_kind: MetricKind = "raw"
    primary_metric_id: str | None = None
    primary_measure: str | None = None
    evidence_fields: list[str] = Field(default_factory=list)
    suggested_visual_families: list[str] = Field(default_factory=list)
    default_decision_summary: str = ""
    default_story_title: str = ""
    default_analysis_type: AnalysisType = "summary"
    default_report_mode: ReportMode = "executive"


class OllamaReportSuggestionBatchResult(StrictModel):
    status: str = "ready"
    notes: list[str] = Field(default_factory=list)
    suggestions: list[OllamaSuggestedReportQuestion] = Field(default_factory=list)


class ReportContractPlannerRuntimeError(ValueError):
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
class ReportContractPlannerProvider(Protocol):
    provider_name: str
    model_name: str

    def draft_report_contract(self, request: ReportContractPlannerRequest) -> ReportContractDraftResult: ...

    def generate_report_suggestions(
        self,
        request: ReportContractPlannerRequest,
        *,
        excluded_questions: list[str] | None = None,
        desired_count: int = 4,
    ) -> ReportSuggestionBatchResult: ...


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


def _retry_delay_seconds(attempt: int) -> float:
    return min(4.0, 0.75 * max(attempt, 1))


def _module3_openai_model() -> str:
    return _env("MODULE3_OPENAI_MODEL") or _env("OPENAI_MODEL") or DEFAULT_MODULE3_OPENAI_MODEL


def _module3_ollama_model() -> str:
    return _env("MODULE3_OLLAMA_MODEL") or local_ollama_model_for_module("module3", DEFAULT_MODULE3_OLLAMA_MODEL)


def _module3_ollama_base_url() -> str:
    return provider_runtime.default_ollama_base_url("MODULE3_OLLAMA_BASE_URL", "OLLAMA_BASE_URL") or "http://127.0.0.1:11434"


def _module3_allow_ollama_fallback() -> bool:
    explicit = _env("MODULE3_ALLOW_OLLAMA_FALLBACK")
    if explicit is not None:
        return provider_runtime.env_flag("MODULE3_ALLOW_OLLAMA_FALLBACK", True)
    return not launcher_module_is_locked_to_ollama("module3")


def _module3_allow_openai_fallback() -> bool:
    explicit = _env("MODULE3_ALLOW_OPENAI_FALLBACK")
    if explicit is not None:
        return provider_runtime.env_flag("MODULE3_ALLOW_OPENAI_FALLBACK", True)
    return not launcher_module_is_locked_to_ollama("module3")


def _module3_openai_contract_max_output_tokens() -> int:
    return max(1200, _int_env("MODULE3_OPENAI_CONTRACT_MAX_OUTPUT_TOKENS", 5200))


def _module3_openai_suggestion_max_output_tokens() -> int:
    return max(1200, _int_env("MODULE3_OPENAI_SUGGESTION_MAX_OUTPUT_TOKENS", 4200))


def _module3_ollama_runner_profile(model_name: str | None = None) -> dict[str, int]:
    effective_model = (model_name or _module3_ollama_model() or "").strip().lower()
    if effective_model != "qwen2.5:14b":
        return {}
    return {
        "num_ctx": max(2048, _int_env("MODULE3_OLLAMA_QWEN14_NUM_CTX", MODULE3_OLLAMA_QWEN14_NUM_CTX)),
        "contract_num_predict": max(
            400,
            _int_env(
                "MODULE3_OLLAMA_QWEN14_CONTRACT_NUM_PREDICT",
                MODULE3_OLLAMA_QWEN14_CONTRACT_NUM_PREDICT,
            ),
        ),
        "suggestion_num_predict": max(
            280,
            _int_env(
                "MODULE3_OLLAMA_QWEN14_SUGGESTION_NUM_PREDICT",
                MODULE3_OLLAMA_QWEN14_SUGGESTION_NUM_PREDICT,
            ),
        ),
    }


def _module3_ollama_is_qwen14(model_name: str | None = None) -> bool:
    return bool(_module3_ollama_runner_profile(model_name))


def _module3_ollama_effective_suggestion_count(
    desired_count: int,
    model_name: str | None = None,
) -> int:
    target = max(1, desired_count)
    if not _module3_ollama_is_qwen14(model_name):
        return target
    return 3 if target >= 3 else target


def _module3_ollama_num_predict() -> int:
    return max(400, _int_env("MODULE3_OLLAMA_NUM_PREDICT", MODULE3_OLLAMA_CONTRACT_NUM_PREDICT))


def _module3_ollama_contract_num_predict(model_name: str | None = None) -> int:
    runner_profile = _module3_ollama_runner_profile(model_name)
    shared_budget = _int_env(
        "MODULE3_OLLAMA_NUM_PREDICT",
        int(runner_profile.get("contract_num_predict", MODULE3_OLLAMA_CONTRACT_NUM_PREDICT)),
    )
    default_budget = min(shared_budget, int(runner_profile.get("contract_num_predict", MODULE3_OLLAMA_CONTRACT_NUM_PREDICT)))
    return max(400, _int_env("MODULE3_OLLAMA_CONTRACT_NUM_PREDICT", default_budget))


def _module3_ollama_suggestion_num_predict(model_name: str | None = None) -> int:
    runner_profile = _module3_ollama_runner_profile(model_name)
    shared_budget = _int_env(
        "MODULE3_OLLAMA_NUM_PREDICT",
        int(runner_profile.get("suggestion_num_predict", MODULE3_OLLAMA_SUGGESTION_NUM_PREDICT)),
    )
    default_budget = min(
        shared_budget,
        int(runner_profile.get("suggestion_num_predict", MODULE3_OLLAMA_SUGGESTION_NUM_PREDICT)),
    )
    return max(280, _int_env("MODULE3_OLLAMA_SUGGESTION_NUM_PREDICT", default_budget))


def _module3_ollama_common_options(model_name: str | None = None) -> dict[str, object]:
    runner_profile = _module3_ollama_runner_profile(model_name)
    options: dict[str, object] = {
        "temperature": _float_env("MODULE3_OLLAMA_TEMPERATURE", 0.0),
        "num_ctx": max(2048, _int_env("MODULE3_OLLAMA_NUM_CTX", int(runner_profile.get("num_ctx", MODULE3_OLLAMA_NUM_CTX)))),
        "top_k": max(1, _int_env("MODULE3_OLLAMA_TOP_K", MODULE3_OLLAMA_TOP_K)),
        "top_p": min(1.0, max(0.1, _float_env("MODULE3_OLLAMA_TOP_P", MODULE3_OLLAMA_TOP_P))),
        "repeat_penalty": max(1.0, _float_env("MODULE3_OLLAMA_REPEAT_PENALTY", MODULE3_OLLAMA_REPEAT_PENALTY)),
    }
    seed = resolved_acceptance_seed("MODULE3_OLLAMA_SEED", default=MODULE3_OLLAMA_ACCEPTANCE_SEED)
    if seed is not None:
        options["seed"] = seed
    return options


def _module3_ollama_contract_options(model_name: str | None = None) -> dict[str, object]:
    return {
        **_module3_ollama_common_options(model_name),
        "num_predict": _module3_ollama_contract_num_predict(model_name),
    }


def _module3_ollama_suggestion_options(model_name: str | None = None) -> dict[str, object]:
    return {
        **_module3_ollama_common_options(model_name),
        "num_predict": _module3_ollama_suggestion_num_predict(model_name),
    }


def _normalize_selector(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.strip().lower()).strip()


def _field_label(name: str) -> str:
    return name.replace("_", " ").replace("-", " ").title()


def _field_aliases(name: str) -> set[str]:
    aliases = {
        name,
        name.replace("_", " "),
        _field_label(name),
    }
    tokens = [token for token in name.lower().split("_") if token]
    if tokens:
        expanded = " ".join(_FIELD_TOKEN_EXPANSIONS.get(token, token) for token in tokens)
        aliases.add(expanded)
        aliases.add(expanded.replace("datetime", "date time"))
    aliases.update(_EXPLICIT_FIELD_ALIASES.get(name.lower(), []))
    if name.lower() == ROW_COUNT_MEASURE:
        aliases.update(_ROW_COUNT_ALIASES)
    return {alias for alias in aliases if alias}


def _field_aliases_for_request(request: ReportContractPlannerRequest, field_name: str) -> list[str]:
    return sorted(
        {
            *_field_aliases(field_name),
            *request.field_synonyms.get(field_name, []),
        }
    )[:10]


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
        raise ValueError("The report contract response did not contain JSON.")
    return stripped[start : end + 1]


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
            f"{provider} report-contract planner is unavailable at {endpoint_label}. "
            f"Start the provider service or confirm its base URL, then retry."
        )
    if isinstance(exc, httpx.TimeoutException):
        return ValueError(
            f"{provider} report-contract planner timed out while contacting {endpoint_label}. Retry after the provider is responsive."
        )
    return ValueError(f"{provider} report-contract request failed at {endpoint_label}: {exc}")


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


def _allowed_field_enum(values: list[str]) -> list[str]:
    return sorted({value for value in values if value})


def _response_schema(request: ReportContractPlannerRequest) -> dict[str, object]:
    schema = copy.deepcopy(ReportContractDraftResult.model_json_schema())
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
        status = properties.get("status")
        if isinstance(status, dict):
            status["enum"] = ["draft", "needs_input", "blocked"]
        audience = properties.get("audience")
        if isinstance(audience, dict):
            audience["enum"] = ["executive", "operator", "analyst", "general"]
        report_mode = properties.get("report_mode")
        if isinstance(report_mode, dict):
            report_mode["enum"] = ["executive", "operational", "analyst"]
        analysis_type = properties.get("analysis_type")
        if isinstance(analysis_type, dict):
            analysis_type["enum"] = ["summary", "trend", "comparison", "diagnostic", "monitoring"]
        recommended_archetype = properties.get("recommended_archetype")
        if isinstance(recommended_archetype, dict):
            recommended_archetype["enum"] = request.supported_archetypes or ["Executive Summary"]
        primary_metric_kind = properties.get("primary_metric_kind")
        if isinstance(primary_metric_kind, dict):
            primary_metric_kind["enum"] = ["raw", "derived"]
        primary_metric_id = properties.get("primary_metric_id")
        if isinstance(primary_metric_id, dict):
            primary_metric_id["enum"] = [metric.metric_id for metric in request.derived_metrics] + [None]
        for field_name in ("primary_measure", "comparison_measure"):
            field_schema = properties.get(field_name)
            if isinstance(field_schema, dict):
                field_schema["enum"] = _allowed_field_enum(request.candidate_measures) + [None]
        field_schema = properties.get("primary_dimension")
        if isinstance(field_schema, dict):
            field_schema["enum"] = _allowed_field_enum(request.candidate_dimensions) + [None]
        field_schema = properties.get("primary_time_field")
        if isinstance(field_schema, dict):
            field_schema["enum"] = _allowed_field_enum(request.candidate_time_fields) + [None]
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


def _ollama_contract_response_schema(request: ReportContractPlannerRequest) -> dict[str, object]:
    schema = copy.deepcopy(OllamaReportContractDraftResult.model_json_schema())
    normalized = _normalize_openai_schema_node(schema)
    if not isinstance(normalized, dict):
        raise ValueError("Ollama report-contract schema must be an object.")

    properties = normalized.get("properties")
    if isinstance(properties, dict):
        status = properties.get("status")
        if isinstance(status, dict):
            status["enum"] = ["draft", "needs_input", "blocked"]
        audience = properties.get("audience")
        if isinstance(audience, dict):
            audience["enum"] = ["executive", "operator", "analyst", "general"]
        report_mode = properties.get("report_mode")
        if isinstance(report_mode, dict):
            report_mode["enum"] = ["executive", "operational", "analyst"]
        analysis_type = properties.get("analysis_type")
        if isinstance(analysis_type, dict):
            analysis_type["enum"] = ["summary", "trend", "comparison", "diagnostic", "monitoring"]
        recommended_archetype = properties.get("recommended_archetype")
        if isinstance(recommended_archetype, dict):
            recommended_archetype["enum"] = request.supported_archetypes or ["Executive Summary"]
        primary_metric_kind = properties.get("primary_metric_kind")
        if isinstance(primary_metric_kind, dict):
            primary_metric_kind["enum"] = ["raw", "derived"]
        primary_metric_id = properties.get("primary_metric_id")
        if isinstance(primary_metric_id, dict):
            primary_metric_id["enum"] = [metric.metric_id for metric in request.derived_metrics] + [None]
        primary_measure = properties.get("primary_measure")
        if isinstance(primary_measure, dict):
            primary_measure["enum"] = _allowed_field_enum(request.candidate_measures) + [None]
        primary_dimension = properties.get("primary_dimension")
        if isinstance(primary_dimension, dict):
            primary_dimension["enum"] = _allowed_field_enum(request.candidate_dimensions) + [None]
        primary_time_field = properties.get("primary_time_field")
        if isinstance(primary_time_field, dict):
            primary_time_field["enum"] = _allowed_field_enum(request.candidate_time_fields) + [None]
    return normalized


def _suggestion_response_schema(
    request: ReportContractPlannerRequest,
    *,
    desired_count: int,
) -> dict[str, object]:
    schema = copy.deepcopy(ReportSuggestionBatchResult.model_json_schema())
    normalized = _normalize_openai_schema_node(schema)
    if not isinstance(normalized, dict):
        raise ValueError("OpenAI suggestion response schema must be an object.")

    properties = normalized.get("properties")
    if isinstance(properties, dict):
        for field_name in (
            "usage_input_tokens",
            "usage_output_tokens",
            "usage_total_tokens",
            "estimated_cost_usd",
        ):
            properties.pop(field_name, None)
        status = properties.get("status")
        if isinstance(status, dict):
            status["enum"] = ["ready"]
        suggestions = properties.get("suggestions")
        if isinstance(suggestions, dict):
            items = suggestions.get("items")
            if isinstance(items, dict):
                item_properties = items.get("properties")
                if isinstance(item_properties, dict):
                    primary_metric_kind = item_properties.get("primary_metric_kind")
                    if isinstance(primary_metric_kind, dict):
                        primary_metric_kind["enum"] = ["raw", "derived"]
                    primary_metric_id = item_properties.get("primary_metric_id")
                    if isinstance(primary_metric_id, dict):
                        primary_metric_id["enum"] = [metric.metric_id for metric in request.derived_metrics] + [None]
                    primary_measure = item_properties.get("primary_measure")
                    if isinstance(primary_measure, dict):
                        primary_measure["enum"] = _allowed_field_enum(request.candidate_measures) + [None]
                    evidence_metric_id = item_properties.get("evidence_metric_id")
                    if isinstance(evidence_metric_id, dict):
                        evidence_metric_id["enum"] = (
                            [metric.metric_id for metric in request.derived_metrics]
                            + _allowed_field_enum(request.candidate_measures)
                            + [ROW_COUNT_MEASURE, None]
                        )
                    evidence_fields = item_properties.get("evidence_fields")
                    if isinstance(evidence_fields, dict):
                        evidence_fields["items"] = {"type": "string", "enum": _allowed_field_enum(request.safe_fields)}
                    grounding_confidence = item_properties.get("grounding_confidence")
                    if isinstance(grounding_confidence, dict):
                        grounding_confidence["enum"] = ["low", "medium", "high"]
                    default_analysis_type = item_properties.get("default_analysis_type")
                    if isinstance(default_analysis_type, dict):
                        default_analysis_type["enum"] = ["summary", "trend", "comparison", "diagnostic", "monitoring"]
                    default_report_mode = item_properties.get("default_report_mode")
                    if isinstance(default_report_mode, dict):
                        default_report_mode["enum"] = ["executive", "operational", "analyst"]
                    suggested_visual_families = item_properties.get("suggested_visual_families")
                    if isinstance(suggested_visual_families, dict):
                        suggested_visual_families["items"] = {
                            "type": "string",
                            "enum": report_visual_registry.available_visual_kinds(),
                        }
                suggestions["minItems"] = max(3, desired_count - 1)
                suggestions["maxItems"] = desired_count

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


def _ollama_suggestion_response_schema(
    request: ReportContractPlannerRequest,
    *,
    desired_count: int,
    model_name: str | None = None,
) -> dict[str, object]:
    effective_desired_count = _module3_ollama_effective_suggestion_count(desired_count, model_name)
    schema = copy.deepcopy(OllamaReportSuggestionBatchResult.model_json_schema())
    normalized = _normalize_openai_schema_node(schema)
    if not isinstance(normalized, dict):
        raise ValueError("Ollama report-suggestion schema must be an object.")

    properties = normalized.get("properties")
    if isinstance(properties, dict):
        status = properties.get("status")
        if isinstance(status, dict):
            status["enum"] = ["ready"]
        suggestions = properties.get("suggestions")
        if isinstance(suggestions, dict):
            items = suggestions.get("items")
            if isinstance(items, dict):
                item_properties = items.get("properties")
                if isinstance(item_properties, dict):
                    primary_metric_kind = item_properties.get("primary_metric_kind")
                    if isinstance(primary_metric_kind, dict):
                        primary_metric_kind["enum"] = ["raw", "derived"]
                    primary_metric_id = item_properties.get("primary_metric_id")
                    if isinstance(primary_metric_id, dict):
                        primary_metric_id["enum"] = [metric.metric_id for metric in request.derived_metrics] + [None]
                    primary_measure = item_properties.get("primary_measure")
                    if isinstance(primary_measure, dict):
                        primary_measure["enum"] = _allowed_field_enum(request.candidate_measures) + [None]
                    default_analysis_type = item_properties.get("default_analysis_type")
                    if isinstance(default_analysis_type, dict):
                        default_analysis_type["enum"] = ["summary", "trend", "comparison", "diagnostic", "monitoring"]
                    default_report_mode = item_properties.get("default_report_mode")
                    if isinstance(default_report_mode, dict):
                        default_report_mode["enum"] = ["executive", "operational", "analyst"]
            suggestions["minItems"] = min(3, max(1, effective_desired_count))
            suggestions["maxItems"] = effective_desired_count
    return normalized


def _build_suggestion_prompt(
    request: ReportContractPlannerRequest,
    *,
    desired_count: int,
    excluded_questions: list[str] | None = None,
) -> tuple[str, str]:
    excluded_questions = [item for item in (excluded_questions or []) if item.strip()]
    derived_metric_catalog = [
        {
            "metric_id": metric.metric_id,
            "title": metric.title,
            "description": metric.description,
            "formula_hint": metric.formula_hint,
            "source_fields": metric.source_fields,
            "question_aliases": metric.question_aliases[:8],
            "unit": metric.unit,
            "aggregation": metric.aggregation,
        }
        for metric in request.derived_metrics[:10]
    ]
    system_prompt = (
        f"You are generating report suggestions for Module 3 of a local-first report builder. Prompt kit version: {MODULE3_SUGGESTION_PROMPT_VERSION}.\n"
        "Return only JSON that matches the schema.\n"
        "Propose high-value analysis opportunities that are actually supported by the provided semantic model and safe fields.\n"
        "Suggestions must be diverse across KPI, trend, comparison, diagnostic, or composition opportunities when the dataset supports that variety.\n"
        "Each suggestion must be mapping-ready for Define the report: it needs a clear question, mode, analysis type, metric intent, section intent, and visual family candidates.\n"
        "Do not invent fields, dimensions, KPIs, or business concepts that are not grounded in the packet.\n"
        "Use semantic-object context, governed KPI definitions, field synonyms, NLQ exemplars, and ambiguity notes when they sharpen grounding.\n"
        "Respect PHI and sensitivity notes when choosing evidence fields or question phrasing.\n"
        "Do not use row count as the hero answer for a non-count question.\n"
        "Prefer surprising but defensible questions that surface real operational or analytical value from the dataset."
    )
    user_prompt = json.dumps(
        {
            "prompt_kit_version": MODULE3_SUGGESTION_PROMPT_VERSION,
            "dataset_name": request.dataset_name,
            "resolved_domain": request.resolved_domain,
            "resolved_entity": request.resolved_entity,
            "domain_resolution_summary": request.domain_resolution_summary,
            "row_meaning": request.row_meaning,
            "grain": request.grain,
            "working_layer_summary": request.working_layer_summary[:6],
            "residual_risk_summary": request.residual_risk_summary[:4],
            "safe_fields": request.safe_fields,
            "candidate_measures": request.candidate_measures,
            "candidate_dimensions": request.candidate_dimensions,
            "candidate_time_fields": request.candidate_time_fields,
            "derived_metric_catalog": derived_metric_catalog,
            "semantic_objects": [item.model_dump(mode="json") for item in request.semantic_objects[:10]],
            "governed_kpis": [item.model_dump(mode="json") for item in request.governed_kpis[:12]],
            "field_synonyms": {key: value[:8] for key, value in list(request.field_synonyms.items())[:20]},
            "phi_policies": request.phi_policies,
            "ambiguity_rules": request.ambiguity_rules[:10],
            "nlq_examples": [item.model_dump(mode="json") for item in request.nlq_examples[:12]],
            "visual_library": report_visual_registry.available_visual_kinds(),
            "excluded_questions": excluded_questions[:12],
            "desired_count": desired_count,
            "response_rules": [
                "Use only exact field ids from safe_fields when citing evidence fields.",
                "Use only exact derived metric ids from derived_metric_catalog when citing evidence_metric_id or primary_metric_id.",
                "Return 4 suggestions by default. Returning 3 is acceptable only if a fourth suggestion would be weak or redundant.",
                "Use executive mode for decision-grade synthesis, operational for process pressure and intervention, and analyst for diagnostic depth.",
                "Each suggestion should name a likely section intent such as overall KPI, trend, ranked comparison, mix, driver drilldown, or exception watch.",
                "Candidate visual families must come from the provided visual library and should be meaningfully different where possible.",
                "Set reportability_score between 0 and 1 and reserve high scores for grounded, mapping-ready suggestions.",
            ],
        },
        indent=2,
    )
    return system_prompt, user_prompt


def _analysis_type_from_prompt(prompt: str) -> AnalysisType:
    lowered = prompt.lower()
    if any(word in lowered for word in ["trend", "over time", "month", "quarter", "daily", "weekly"]):
        return "trend"
    if any(word in lowered for word in ["compare", "versus", "vs", "benchmark"]):
        return "comparison"
    if any(word in lowered for word in ["outlier", "why", "root cause", "anomaly", "variance driver"]):
        return "diagnostic"
    if any(word in lowered for word in ["monitor", "watch", "alert", "daily ops", "backlog"]):
        return "monitoring"
    return "summary"


def _audience_from_prompt(prompt: str) -> ReportAudience:
    lowered = prompt.lower()
    if any(word in lowered for word in ["operator", "ops", "operations manager", "supervisor"]):
        return "operator"
    if any(word in lowered for word in ["exec", "board", "vp", "director", "leadership", "leaders"]):
        return "executive"
    if any(word in lowered for word in ["analyst", "analysis", "diagnostic"]):
        return "analyst"
    return "general"


def _report_mode_from_prompt(prompt: str) -> ReportMode:
    lowered = prompt.lower()
    if any(word in lowered for word in ["operator", "ops", "operations manager", "operational", "monitoring"]):
        return "operational"
    if any(word in lowered for word in ["analyst", "analysis", "diagnostic", "root cause", "hypothesis"]):
        return "analyst"
    return "executive"


def _default_business_question(prompt: str) -> str:
    question = prompt.strip().rstrip("?")
    if not question:
        return "What should the report explain?"
    if not question.endswith("?"):
        question = f"{question}?"
    return question


def _is_count_or_volume_question(prompt: str) -> bool:
    tokens = _prompt_tokens(prompt)
    return bool(tokens & {"count", "counts", "volume", "volumes", "encounters", "records", "rows", "number"})


def _requires_non_count_metric(prompt: str) -> bool:
    normalized = _normalize_selector(prompt)
    tokens = set(normalized.split())
    if _is_count_or_volume_question(prompt):
        return False
    if "how long" in normalized:
        return True
    return bool(
        tokens
        & {
            "wait",
            "waiting",
            "provider",
            "triage",
            "stay",
            "length",
            "los",
            "duration",
            "charges",
            "charge",
            "cost",
            "costs",
            "budget",
            "spend",
            "forecast",
            "variance",
            "risk",
            "age",
            "average",
            "median",
            "rate",
            "share",
            "disposition",
            "throughput",
            "time",
        }
    )


def _supported_archetypes_for_request(request: ReportContractPlannerRequest) -> list[str]:
    supported: list[str] = ["Executive Summary"]
    if request.candidate_measures:
        supported.append("KPI Performance Report")
    if request.candidate_measures and request.candidate_time_fields:
        supported.append("Trend Analysis")
    if request.candidate_measures and request.candidate_dimensions:
        supported.append("Comparison Report")
    if request.candidate_dimensions or request.residual_risk_summary:
        supported.append("Diagnostic / Outlier Report")
    if request.candidate_measures and (
        request.candidate_time_fields or any(value.lower() in {"status", "encounter_status"} for value in request.candidate_dimensions)
    ):
        supported.append("Operational Monitoring View")
    return list(dict.fromkeys(supported))


def _default_archetype(analysis_type: AnalysisType, supported_archetypes: list[str]) -> str:
    preferred = {
        "summary": "Executive Summary",
        "trend": "Trend Analysis",
        "comparison": "Comparison Report",
        "diagnostic": "Diagnostic / Outlier Report",
        "monitoring": "Operational Monitoring View",
    }[analysis_type]
    if preferred in supported_archetypes:
        return preferred
    if "KPI Performance Report" in supported_archetypes and analysis_type in {"summary", "monitoring"}:
        return "KPI Performance Report"
    return supported_archetypes[0] if supported_archetypes else "Executive Summary"


def _prompt_tokens(prompt: str) -> set[str]:
    return set(_normalize_selector(prompt).split())


def _selector_tokens(value: str | None) -> set[str]:
    normalized = _normalize_selector(value or "")
    tokens: set[str] = set()
    for token in normalized.split():
        if len(token) > 4 and token.endswith("ies"):
            tokens.add(f"{token[:-3]}y")
        elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
            tokens.add(token[:-1])
        tokens.add(token)
    return tokens


def _field_match_score(text: str | None, field_name: str | None) -> int:
    if not text or not field_name:
        return 0
    text_tokens = _selector_tokens(text)
    if not text_tokens:
        return 0
    normalized_text = _normalize_selector(text)
    field_lower = field_name.lower()
    best = 0
    for alias in _field_aliases(field_name):
        normalized_alias = _normalize_selector(alias)
        alias_tokens = _selector_tokens(alias)
        if not alias_tokens:
            continue
        overlap = alias_tokens & text_tokens
        if overlap:
            score = len(overlap) * 18
            if overlap == alias_tokens:
                score += 22
            best = max(best, score)
        if normalized_alias and normalized_alias in normalized_text:
            best = max(best, 80 + len(alias_tokens) * 10)
    if "follow each" in normalized_text or "within each" in normalized_text or "for each" in normalized_text:
        if any(token in field_lower for token in ("disposition", "status", "outcome")):
            best += 20
    return best


def _prompt_wants_time_field(prompt: str | None, analysis_type: str | None = None) -> bool:
    normalized = _normalize_selector(prompt or "")
    if not normalized:
        return False
    if analysis_type in {"trend", "monitoring"}:
        return True
    if any(
        phrase in normalized
        for phrase in (
            "over time",
            "through time",
            "by month",
            "by quarter",
            "by week",
            "by day",
            "month over month",
            "week over week",
            "day over day",
            "year over year",
        )
    ):
        return True
    return bool(
        _selector_tokens(normalized)
        & {
            "trend",
            "trending",
            "timeline",
            "timing",
            "daily",
            "weekly",
            "monthly",
            "quarterly",
            "yearly",
            "historical",
        }
    )


def _prompt_wants_secondary_measure(prompt: str | None, comparison_measure: str | None) -> bool:
    if not prompt or not comparison_measure:
        return False
    normalized = _normalize_selector(prompt)
    if any(
        phrase in normalized
        for phrase in (
            "versus",
            " vs ",
            "compared with",
            "compared to",
            "difference between",
            "relative to",
            "alongside",
            "side by side",
        )
    ):
        return True
    return _field_match_score(prompt, comparison_measure) >= 18


def _measure_priority(request: ReportContractPlannerRequest, field_name: str) -> int:
    tokens = _prompt_tokens(request.prompt)
    lowered = field_name.lower()
    non_count_prompt = _requires_non_count_metric(request.prompt)
    payer_balance_prompt = _is_payer_balance_denial_prompt(request.prompt)
    score = min(40, _field_match_score(request.prompt, field_name))
    if lowered == ROW_COUNT_MEASURE:
        score += 20
        if {"volume", "count", "counts", "trend", "trends", "encounter", "encounters", "visit", "visits"} & tokens:
            score += 30
        if {"mix", "composition", "share", "distribution", "disposition", "dispositions"} & tokens:
            score += 20
        if non_count_prompt:
            score -= 40
        if {"variance", "forecast", "budget", "spend", "risk", "cost"} & tokens:
            score -= 35
    elif non_count_prompt:
        score += 15
    if lowered == "bal_amt":
        score += 25
        if {
            "financial",
            "exposure",
            "balance",
            "balances",
            "cost",
            "spend",
            "payer",
            "payor",
            "insurance",
            "plan",
            "denial",
            "burden",
            "claim",
        } & tokens:
            score += 35
        if payer_balance_prompt:
            score += 120
    if payer_balance_prompt and lowered in {"time_to_provider_minutes", "los_minutes", "boarding_minutes", "wait_minutes"}:
        score -= 70
    if lowered == "paid_amount" and {"paid", "payment", "payments", "reimbursement", "payer", "insurance"} & tokens:
        score += 25
    if lowered == "allowed_amount" and {"allowed", "allowable", "reimbursement", "coverage"} & tokens:
        score += 20
    if lowered == "score":
        score += 20
        if {"score", "scores", "survey", "feedback", "sentiment", "quality", "satisfaction", "risk"} & tokens:
            score += 35
    if lowered == "actual_amount":
        score += 35
        if {"actual", "spend", "cost", "variance", "budget", "forecast", "risk"} & tokens:
            score += 45
    if lowered == "budget_amount":
        score += 20
        if {"budget", "variance", "target", "benchmark"} & tokens:
            score += 45
    if lowered == "forecast_amount":
        score += 20
        if {"forecast", "risk", "variance", "trend"} & tokens:
            score += 45
    if lowered in {"lab_rslt", "height", "weight", "bmi", "pulse", "temp_f", "spo2"} and {"clinical", "vital", "vitals"} & tokens:
        score += 20
    if lowered.endswith(("_cd", "_id")):
        score -= 30
    return score


def _is_boarding_hotspot_prompt(prompt: str | None) -> bool:
    tokens = _prompt_tokens(prompt)
    return bool(
        {"boarding", "boarded"} & tokens
        and {"facility", "facilities"} & tokens
        and {"shift", "shifts"} & tokens
        and {"delay", "delays", "bottleneck", "bottlenecks", "hotspot", "hotspots"} & tokens
    )


def _is_payer_balance_denial_prompt(prompt: str | None) -> bool:
    tokens = _prompt_tokens(prompt)
    if not ({"payer", "payor", "insurance", "plan"} & tokens):
        return False
    if {"balance", "balances", "burden", "exposure", "denial", "denials", "denied", "claim", "claims"} & tokens:
        return True
    normalized = _normalize_selector(prompt or "")
    return "claim status" in normalized or "financial exposure" in normalized


def _is_patient_segment_wait_prompt(prompt: str | None) -> bool:
    tokens = _selector_tokens(prompt)
    if not ({"wait", "waiting", "provider"} & tokens or "time to provider" in _normalize_selector(prompt or "")):
        return False
    return bool({"patient", "segment"} & tokens)


def _requires_tight_suggestion_alignment(prompt: str | None) -> bool:
    return _is_payer_balance_denial_prompt(prompt) or _is_patient_segment_wait_prompt(prompt)


def _suggestion_focus_alignment_score(prompt: str | None, question: str | None) -> int:
    prompt_tokens = _selector_tokens(prompt)
    question_tokens = _selector_tokens(question)
    overlap_tokens = prompt_tokens - {"which", "what", "how", "long", "largest", "highest", "driving", "experiencing"}
    score = len(overlap_tokens & question_tokens) * 8
    if _is_payer_balance_denial_prompt(prompt):
        if {"payer", "payor", "insurance", "plan"} & question_tokens:
            score += 80
        if {"balance", "denial", "claim", "burden", "exposure"} & question_tokens:
            score += 80
        if {"wait", "waiting", "provider", "stay", "staying", "complaint", "lwbs"} & question_tokens and not (
            {"payer", "payor", "insurance", "plan", "balance", "denial", "claim"} & question_tokens
        ):
            score -= 90
    elif _is_patient_segment_wait_prompt(prompt):
        if {"wait", "waiting", "provider"} & question_tokens or "time to provider" in _normalize_selector(question or ""):
            score += 80
        if {"patient", "segment", "insurance", "language", "arrival", "sex", "age", "complaint"} & question_tokens:
            score += 60
        if {"balance", "denial", "claim", "payer", "payor", "charge", "charges", "cost", "costs"} & question_tokens:
            score -= 90
        if {"stay", "staying", "disposition"} & question_tokens and not ({"wait", "waiting", "provider"} & question_tokens):
            score -= 60
    return score


def _candidate_lookup(values: list[str]) -> dict[str, str]:
    return {value.lower(): value for value in values}


def _dimension_priority(request: ReportContractPlannerRequest, field_name: str) -> int:
    tokens = _prompt_tokens(request.prompt)
    lowered = field_name.lower()
    payer_balance_prompt = _is_payer_balance_denial_prompt(request.prompt)
    score = report_visual_registry.patient_segment_dimension_score(field_name, request.prompt) + _field_match_score(
        request.prompt,
        field_name,
    )
    if lowered in {"facility", "site", "location", "department", "dept_nm", "loc"} and {
        "facility",
        "facilities",
        "site",
        "sites",
        "location",
        "locations",
        "department",
        "departments",
    } & tokens:
        score += 80
    if lowered in {"shift_bucket", "shift", "shift_name", "shift_nm"} and {"shift", "shifts"} & tokens:
        score += 80
    if lowered in {"pt_name", "notes", "allergies", "problem_list"}:
        score -= 25
    if lowered == "payor":
        score += 20
        if {"payer", "payor", "mix", "insurance"} & tokens:
            score += 40
        if payer_balance_prompt:
            score += 80
    if lowered == "insurance_type" and {"payer", "payor", "insurance", "coverage"} & tokens:
        score += 55
        if payer_balance_prompt:
            score += 45
    if lowered == "plan_name" and {"plan", "plans", "payer", "payor", "insurance"} & tokens:
        score += 65
        if payer_balance_prompt:
            score += 45
    if lowered in {"denial_flag", "claim_status"} and {"denial", "denials", "claim", "claims", "status", "burden"} & tokens:
        score += 55
        if payer_balance_prompt:
            score += 45
    if lowered in {"dept_nm", "loc"} and {"department", "location", "site", "service"} & tokens:
        score += 25
    if lowered in {"prov_nm", "prov_id"} and {"provider", "clinician", "physician"} & tokens:
        score += 25
    if lowered in {"acct_stat", "smoke_stat"} and {"status", "state"} & tokens:
        score += 15
    if lowered in {"sex_cd", "race", "ethncty", "city", "st"} and {"demographic", "segment", "cohort"} & tokens:
        score += 15
    return score


def _time_field_priority(request: ReportContractPlannerRequest, field_name: str) -> int:
    tokens = _prompt_tokens(request.prompt)
    lowered = field_name.lower()
    score = min(35, _field_match_score(request.prompt, field_name))
    if _prompt_wants_time_field(request.prompt):
        score += 10
    if lowered == "admit_dttm":
        score += 25
    elif lowered == "load_dttm":
        score += 10
    elif lowered == "dsch_dttm":
        score += 8
    elif lowered == "dob":
        score -= 20
        if {"age", "birth", "dob"} & tokens:
            score += 15
    return score


def _default_measure(request: ReportContractPlannerRequest) -> tuple[str | None, str | None]:
    measure_names = list(request.candidate_measures)
    if _is_boarding_hotspot_prompt(request.prompt):
        measure_lookup = _candidate_lookup(measure_names)
        boarding_measure = measure_lookup.get("boarding_minutes")
        if boarding_measure is not None:
            return boarding_measure, measure_lookup.get(ROW_COUNT_MEASURE)
    if _is_payer_balance_denial_prompt(request.prompt):
        balance_measure = _first_matching_field(measure_names, "balance", "balances", "financial exposure", "amount due")
        if balance_measure is not None:
            return balance_measure, None
    comparison_measure: str | None = None
    if measure_names:
        ranked_measures = sorted(
            measure_names,
            key=lambda field_name: (-_measure_priority(request, field_name), measure_names.index(field_name)),
        )
    else:
        ranked_measures = []
    primary_measure = ranked_measures[0] if ranked_measures else None
    if len(ranked_measures) > 1 and _prompt_wants_secondary_measure(request.prompt, ranked_measures[1]):
        comparison_measure = ranked_measures[1]
    for candidate in request.kpi_candidates:
        safe_source_fields = [field for field in candidate.source_fields if field in measure_names]
        lowered_name = candidate.name.lower()
        if not safe_source_fields and "count" in lowered_name and ROW_COUNT_MEASURE in measure_names:
            safe_source_fields = [ROW_COUNT_MEASURE]
        if safe_source_fields:
            first = safe_source_fields[0]
            if first in measure_names and _measure_priority(request, first) >= _measure_priority(request, primary_measure or ""):
                primary_measure = first
                if (
                    len(safe_source_fields) > 1
                    and safe_source_fields[1] in measure_names
                    and _prompt_wants_secondary_measure(request.prompt, safe_source_fields[1])
                ):
                    comparison_measure = safe_source_fields[1]
                else:
                    comparison_measure = None
                break
    return primary_measure, comparison_measure


def _default_dimension(request: ReportContractPlannerRequest) -> str | None:
    if not request.candidate_dimensions:
        return None
    if _is_boarding_hotspot_prompt(request.prompt):
        dimension_lookup = _candidate_lookup(request.candidate_dimensions)
        for candidate in ("facility", "department", "site", "location"):
            if candidate in dimension_lookup:
                return dimension_lookup[candidate]
    if _is_payer_balance_denial_prompt(request.prompt):
        for candidate in ("plan_name", "insurance_type", "payor", "claim_status", "denial_flag"):
            resolved = _first_matching_field(request.candidate_dimensions, candidate)
            if resolved is not None:
                return resolved
    ranked_dimensions = sorted(
        request.candidate_dimensions,
        key=lambda field_name: (-_dimension_priority(request, field_name), request.candidate_dimensions.index(field_name)),
    )
    return ranked_dimensions[0]


def _default_time_field(request: ReportContractPlannerRequest) -> str | None:
    if _is_boarding_hotspot_prompt(request.prompt):
        return None
    if not request.candidate_time_fields or not _prompt_wants_time_field(request.prompt):
        return None
    ranked_time_fields = sorted(
        request.candidate_time_fields,
        key=lambda field_name: (-_time_field_priority(request, field_name), request.candidate_time_fields.index(field_name)),
    )
    return ranked_time_fields[0]


def _derived_metric_aliases(metric: DerivedMetricDefinition) -> set[str]:
    aliases = {metric.metric_id, metric.title, *metric.question_aliases}
    aliases.update(metric.source_fields)
    return {_normalize_selector(alias) for alias in aliases if alias}


def _derived_metric_priority(request: ReportContractPlannerRequest, metric: DerivedMetricDefinition) -> int:
    prompt_tokens = _prompt_tokens(request.prompt)
    normalized_prompt = _normalize_selector(request.prompt)
    score = 0
    for alias in _derived_metric_aliases(metric):
        if not alias:
            continue
        if alias == normalized_prompt:
            score = max(score, 180)
            continue
        alias_tokens = set(alias.split())
        overlap = alias_tokens & prompt_tokens
        if overlap:
            score = max(score, 40 + len(overlap) * 18)
        if alias in normalized_prompt:
            score = max(score, 95)
    if metric.metric_id == "avg_time_to_provider" and (
        {"wait", "waiting", "provider", "seen"} & prompt_tokens
        or ("how long" in normalized_prompt and {"ed", "emergency"} & prompt_tokens)
    ):
        score += 120
    if metric.metric_id == "avg_time_to_triage" and {"triage"} & prompt_tokens:
        score += 120
    if metric.metric_id == "ed_length_of_stay" and {"stay", "length", "los", "boarding"} & prompt_tokens:
        score += 110
        if {"boarding", "boarded"} & prompt_tokens and "boarding_minutes" in {
            field_name.lower() for field_name in request.candidate_measures
        }:
            score -= 120
    if metric.metric_id == "left_without_being_seen_rate" and (
        {"lwbs", "left", "without", "seen"} & prompt_tokens
    ):
        score += 115
    if metric.metric_id == "budget_variance" and {"budget", "variance", "over", "under"} & prompt_tokens:
        score += 120
    if metric.metric_id == "forecast_variance" and {"forecast", "risk", "variance", "diverging"} & prompt_tokens:
        score += 115
    if metric.time_field and {"trend", "daily", "weekly", "monthly", "over", "time"} & prompt_tokens:
        score += 12
    return score


def _default_derived_metric(request: ReportContractPlannerRequest) -> DerivedMetricDefinition | None:
    if _is_payer_balance_denial_prompt(request.prompt):
        return None
    if not request.derived_metrics:
        return None
    ranked = sorted(
        request.derived_metrics,
        key=lambda metric: (-_derived_metric_priority(request, metric), metric.title.lower()),
    )
    best = ranked[0]
    return best if _derived_metric_priority(request, best) >= 70 else None


def _find_derived_metric(
    metric_id: str | None,
    request: ReportContractPlannerRequest,
) -> DerivedMetricDefinition | None:
    if not metric_id:
        return None
    normalized = _normalize_selector(metric_id)
    for metric in request.derived_metrics:
        if normalized == _normalize_selector(metric.metric_id):
            return metric
        if normalized in _derived_metric_aliases(metric):
            return metric
    return None


def _wait_time_follow_up(request: ReportContractPlannerRequest) -> str | None:
    normalized_prompt = _normalize_selector(request.prompt)
    prompt_tokens = set(normalized_prompt.split())
    if not ({"wait", "waiting"} & prompt_tokens or "how long" in normalized_prompt):
        return None
    if not ({"ed", "emergency", "department"} & prompt_tokens):
        return None
    available_time_labels = " / ".join(request.candidate_time_fields[:4]) if request.candidate_time_fields else "no safe time fields"
    return (
        "Which field best represents when a provider first saw the patient? "
        f"Current safe time fields: {available_time_labels}."
    )


def _default_metric_bundle(
    request: ReportContractPlannerRequest,
) -> tuple[MetricKind, DerivedMetricDefinition | None, str | None, str | None]:
    if _is_boarding_hotspot_prompt(request.prompt):
        primary_measure, comparison_measure = _default_measure(request)
        return "raw", None, primary_measure, comparison_measure
    if _is_payer_balance_denial_prompt(request.prompt):
        primary_measure, comparison_measure = _default_measure(request)
        return "raw", None, primary_measure, comparison_measure
    derived_metric = _default_derived_metric(request)
    if derived_metric is not None:
        return "derived", derived_metric, None, None
    primary_measure, comparison_measure = _default_measure(request)
    return "raw", None, primary_measure, comparison_measure


def _candidate_alias_map(
    *,
    request: ReportContractPlannerRequest,
    allowed_fields: list[str],
    field_kind: str,
) -> dict[str, str]:
    is_measure = "measure" in field_kind
    mapping: dict[str, str] = {}
    for field_name in allowed_fields:
        for alias in _field_aliases(field_name):
            mapping.setdefault(_normalize_selector(alias), field_name)
    if is_measure and ROW_COUNT_MEASURE in allowed_fields:
        for alias in _ROW_COUNT_ALIASES:
            mapping.setdefault(_normalize_selector(alias), ROW_COUNT_MEASURE)
        if (
            request.extract_family.startswith("encounter_")
            or request.entity_name == "healthcare_encounter"
            or request.resolved_entity == "healthcare_encounter"
        ):
            for alias in {"encounter count", "encounter volume", "count of encounters", "encounter_id", "encounter id"}:
                mapping.setdefault(_normalize_selector(alias), ROW_COUNT_MEASURE)
    if is_measure:
        allowed_set = set(allowed_fields)
        for candidate in request.kpi_candidates:
            target: str | None = None
            safe_source_fields = [field for field in candidate.source_fields if field in allowed_set]
            if safe_source_fields:
                target = safe_source_fields[0]
            elif "count" in candidate.name.lower() and ROW_COUNT_MEASURE in allowed_set:
                target = ROW_COUNT_MEASURE
            if not target:
                continue
            mapping.setdefault(_normalize_selector(candidate.name), target)
            for field_name in candidate.source_fields:
                if field_name not in allowed_set and target == ROW_COUNT_MEASURE:
                    mapping.setdefault(_normalize_selector(field_name), target)
    return mapping


def _resolve_selected_field(
    field_name: str | None,
    allowed_fields: list[str],
    *,
    request: ReportContractPlannerRequest,
    field_kind: str,
    fallback: str | None = None,
) -> tuple[str | None, str | None]:
    if field_name is None:
        return None, None
    rendered = field_name.strip()
    if _normalize_selector(rendered) in _NULL_SELECTIONS:
        return None, None
    if rendered in allowed_fields:
        return rendered, None

    alias_map = _candidate_alias_map(request=request, allowed_fields=allowed_fields, field_kind=field_kind)
    normalized = alias_map.get(_normalize_selector(rendered))
    if normalized:
        return normalized, f"Normalized {field_kind.replace('_', ' ')} '{rendered}' to '{normalized}'."
    if fallback and fallback in allowed_fields:
        return fallback, f"Replaced unsupported {field_kind.replace('_', ' ')} '{rendered}' with '{fallback}'."
    return None, f"Selected {field_kind.replace('_', ' ')} '{rendered}' is not available in the cleaned working layer."


def _slug(value: str, fallback: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return normalized or fallback


def _default_decision_summary(prompt: str) -> str:
    trimmed = " ".join(prompt.strip().split())
    if not trimmed:
        return "Summarize the most decision-relevant findings from the cleaned working layer."
    if _is_payer_balance_denial_prompt(trimmed):
        return (
            "Show which payer and plan segments carry the highest balance exposure, "
            "and keep denial burden visible as supporting context."
        )
    return trimmed[:220]


def _default_decision_summary_for_metric(
    request: ReportContractPlannerRequest,
    metric: DerivedMetricDefinition,
) -> str:
    if metric.metric_id == "avg_time_to_provider":
        return (
            "Use arrival-to-provider timing to show how long patients wait before being seen, "
            "with supporting trend and segment context."
        )
    if metric.metric_id == "avg_time_to_triage":
        return "Use arrival-to-triage timing to show how quickly patients are triaged across the ED flow."
    if metric.metric_id == "ed_length_of_stay":
        return "Use arrival-to-discharge timing to show total ED length of stay with supporting trend and segment context."
    if metric.metric_id == "left_without_being_seen_rate":
        return "Show the share of encounters where patients left before provider evaluation and where the rate is concentrated."
    if metric.metric_id == "budget_variance":
        return "Use actual-minus-budget variance to show which cost centers are driving over- or under-budget performance, with forecast context kept visible."
    if metric.metric_id == "forecast_variance":
        return "Use actual-minus-forecast variance to show where forecast risk is concentrated and which owners or categories are diverging."
    return _default_decision_summary(request.prompt)


def _default_story_title(request: ReportContractPlannerRequest, archetype: str, metric: DerivedMetricDefinition | None = None) -> str:
    if metric is not None:
        if metric.metric_id == "avg_time_to_provider":
            return "ED patient wait time overview"
        if metric.metric_id == "budget_variance":
            return "Budget variance by cost center"
        if metric.metric_id == "forecast_variance":
            return "Forecast variance review"
        return metric.title
    if _is_payer_balance_denial_prompt(request.prompt):
        return "Payer balance and denial burden"
    entity = _field_label(request.entity_name)
    return f"{entity} {archetype}".strip()


def _clean_story_title(value: str | None, fallback: str) -> str:
    rendered = " ".join((value or "").strip().split()).strip(" .?!")
    if not rendered:
        return fallback
    if len(rendered) > 96 or len(rendered.split()) > 12:
        return fallback
    return rendered


def _field_exists(fields: list[str], *tokens: str) -> bool:
    normalized_tokens = {_normalize_selector(token) for token in tokens if token}
    for field_name in fields:
        aliases = {_normalize_selector(alias) for alias in _field_aliases(field_name)}
        if any(token in aliases or any(token in alias for alias in aliases) for token in normalized_tokens):
            return True
    return False


def _matching_fields(fields: list[str], *tokens: str) -> list[str]:
    normalized_tokens = {_normalize_selector(token) for token in tokens if token}
    matches: list[str] = []
    for field_name in fields:
        aliases = {_normalize_selector(alias) for alias in _field_aliases(field_name)}
        if any(token in aliases or any(token in alias for alias in aliases) for token in normalized_tokens):
            matches.append(field_name)
    return matches


def _first_matching_field(fields: list[str], *tokens: str) -> str | None:
    matches = _matching_fields(fields, *tokens)
    return matches[0] if matches else None


def _suggestion_grounding_confidence(
    *,
    evidence_fields: list[str],
    uses_derived_metric: bool,
    request: ReportContractPlannerRequest,
) -> ConfidenceLevel:
    if uses_derived_metric and request.domain_resolution_confidence in {"high", "medium"}:
        return "high"
    if len(evidence_fields) >= 3:
        return "high"
    if len(evidence_fields) >= 2 or request.domain_resolution_confidence == "high":
        return "medium"
    return "low"


def _suggested_questions_for_request(
    request: ReportContractPlannerRequest,
) -> list[SuggestedReportQuestion]:
    suggestions: list[SuggestedReportQuestion] = []
    safe_fields = list(
        dict.fromkeys(
            [
                *request.candidate_measures,
                *request.candidate_dimensions,
                *request.candidate_time_fields,
            ]
        )
    )
    derived_metrics = {metric.metric_id: metric for metric in request.derived_metrics}
    resolved_domain = request.resolved_domain or request.preferred_domain
    resolved_entity = request.resolved_entity or request.entity_name
    finance_metric_ids = {"budget_variance", "forecast_variance"}
    finance_metric_present = bool(finance_metric_ids & set(derived_metrics))
    is_finance_variance_request = (
        resolved_domain == "finance"
        and (
            resolved_entity == "finance_variance"
            or request.entity_name == "finance_variance"
            or finance_metric_present
        )
    )
    is_healthcare_encounter_request = (
        resolved_entity == "healthcare_encounter" or request.entity_name == "healthcare_encounter"
    )

    def append_suggestion(
        *,
        question: str,
        why_it_matters: str,
        primary_metric_kind: MetricKind,
        primary_metric_id: str | None,
        primary_measure: str | None,
        evidence_fields: list[str],
        evidence_metric_id: str | None,
        uses_derived_metric: bool,
        default_decision_summary: str,
        default_story_title: str,
        default_analysis_type: AnalysisType,
        default_report_mode: ReportMode,
        suggested_section_intent: str | None = None,
        suggested_visual_families: list[str] | None = None,
        reportability_score: float | None = None,
    ) -> None:
        if any(item.question == question for item in suggestions):
            return
        suggestions.append(
            SuggestedReportQuestion(
                question=question,
                why_it_matters=why_it_matters,
                primary_metric_kind=primary_metric_kind,
                primary_metric_id=primary_metric_id,
                primary_measure=primary_measure,
                evidence_fields=evidence_fields,
                evidence_metric_id=evidence_metric_id,
                grounding_confidence=_suggestion_grounding_confidence(
                    evidence_fields=evidence_fields,
                    uses_derived_metric=uses_derived_metric,
                    request=request,
                ),
                uses_derived_metric=uses_derived_metric,
                default_decision_summary=default_decision_summary,
                default_story_title=default_story_title,
                default_analysis_type=default_analysis_type,
                default_report_mode=default_report_mode,
                suggested_section_intent=suggested_section_intent or why_it_matters,
                suggested_visual_families=_coerce_visual_families(suggested_visual_families),
                reportability_score=reportability_score if reportability_score is not None else (0.92 if uses_derived_metric else 0.82),
            )
        )

    if is_finance_variance_request and request.domain_resolution_confidence in {"high", "medium"}:
        budget_variance_metric = derived_metrics.get("budget_variance")
        forecast_variance_metric = derived_metrics.get("forecast_variance")
        cost_center_field = _first_matching_field(safe_fields, "cost center")
        category_field = _first_matching_field(safe_fields, "category")
        owner_field = _first_matching_field(safe_fields, "owner")
        month_field = _first_matching_field(request.candidate_time_fields, "month", "period", "date")
        actual_amount_field = _first_matching_field(request.candidate_measures, "actual amount", "actual spend", "actual")
        budget_amount_field = _first_matching_field(request.candidate_measures, "budget amount", "budget")
        forecast_amount_field = _first_matching_field(request.candidate_measures, "forecast amount", "forecast")

        if budget_variance_metric and forecast_variance_metric:
            append_suggestion(
                question="Which cost centers have the largest budget variance and forecast risk?",
                why_it_matters="Valid because the workbook includes actual, budget, forecast, and cost-center fields, and the semantic model can derive both budget variance and forecast variance deterministically.",
                primary_metric_kind="derived",
                primary_metric_id=budget_variance_metric.metric_id,
                primary_measure=None,
                evidence_fields=[
                    field
                    for field in [
                        *budget_variance_metric.source_fields,
                        *forecast_variance_metric.source_fields,
                        cost_center_field,
                    ]
                    if field
                ],
                evidence_metric_id=budget_variance_metric.metric_id,
                uses_derived_metric=True,
                default_decision_summary="Use budget variance to show which cost centers are driving the largest over- or under-budget movement, with forecast divergence as supporting context.",
                default_story_title="Budget variance by cost center",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Lead with budget variance by cost center, then use forecast risk as supporting context.",
                suggested_visual_families=["grouped_bar_chart", "waterfall_chart", "ranked_table"],
            )
        if budget_variance_metric:
            append_suggestion(
                question="How is budget variance trending over time, and which cost centers are driving it?",
                why_it_matters="Valid because the workbook includes actual and budget fields plus a month field, so the semantic model can derive budget variance and trend it safely over time.",
                primary_metric_kind="derived",
                primary_metric_id=budget_variance_metric.metric_id,
                primary_measure=None,
                evidence_fields=[field for field in [*budget_variance_metric.source_fields, month_field, cost_center_field] if field],
                evidence_metric_id=budget_variance_metric.metric_id,
                uses_derived_metric=True,
                default_decision_summary="Trend actual-minus-budget variance over time and show which cost centers are driving the change.",
                default_story_title="Budget variance trend",
                default_analysis_type="trend",
                default_report_mode="executive",
                suggested_section_intent="Show whether variance is widening or narrowing over time before drilling into cost-center drivers.",
                suggested_visual_families=["line_chart", "multi_line_chart", "run_chart"],
            )
        if forecast_variance_metric:
            append_suggestion(
                question="Which categories or owners are most over or under forecast?",
                why_it_matters="Valid because the workbook includes actual, forecast, category, and owner fields, so the semantic model can derive forecast variance and compare it across accountable segments.",
                primary_metric_kind="derived",
                primary_metric_id=forecast_variance_metric.metric_id,
                primary_measure=None,
                evidence_fields=[
                    field
                    for field in [
                        *forecast_variance_metric.source_fields,
                        category_field,
                        owner_field,
                    ]
                    if field
                ],
                evidence_metric_id=forecast_variance_metric.metric_id,
                uses_derived_metric=True,
                default_decision_summary="Compare forecast variance across categories and owners to show where forecast risk is concentrated.",
                default_story_title="Forecast variance by category",
                default_analysis_type="diagnostic",
                default_report_mode="analyst",
                suggested_section_intent="Show where forecast variance is concentrated across accountable segments and who owns the risk.",
                suggested_visual_families=["grouped_bar_chart", "dot_plot", "ranked_table"],
            )
        if len(suggestions) < 4 and actual_amount_field:
            append_suggestion(
                question="Where is actual spend concentrated across cost centers and categories?",
                why_it_matters="Valid because the workbook includes actual spend, cost center, and category fields for a direct spend concentration view.",
                primary_metric_kind="raw",
                primary_metric_id=None,
                primary_measure=actual_amount_field,
                evidence_fields=[field for field in [actual_amount_field, cost_center_field, category_field] if field],
                evidence_metric_id=actual_amount_field,
                uses_derived_metric=False,
                default_decision_summary="Show where actual spend is concentrated across cost centers and categories before moving into variance diagnostics.",
                default_story_title="Actual spend concentration",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Quantify spend concentration before explaining variance and risk.",
                suggested_visual_families=["horizontal_bar", "treemap", "ranked_table"],
            )
        if len(suggestions) < 4 and budget_amount_field and forecast_amount_field:
            append_suggestion(
                question="How closely is actual spend tracking budget and forecast over time?",
                why_it_matters="Valid because the workbook includes actual, budget, forecast, and month fields needed for a direct tracking view.",
                primary_metric_kind="raw",
                primary_metric_id=None,
                primary_measure=actual_amount_field or budget_amount_field,
                evidence_fields=[field for field in [actual_amount_field, budget_amount_field, forecast_amount_field, month_field] if field],
                evidence_metric_id=actual_amount_field or budget_amount_field,
                uses_derived_metric=False,
                default_decision_summary="Compare actual spend against budget and forecast over time to show whether the plan is staying on track.",
                default_story_title="Budget and forecast tracking",
                default_analysis_type="trend",
                default_report_mode="executive",
                suggested_section_intent="Compare actuals, budget, and forecast over time to show whether the plan is staying on track.",
                suggested_visual_families=["multi_line_chart", "line_chart", "area_chart"],
            )
        if len(suggestions) >= 4:
            return suggestions[:4]

    primary_measure_field = next(
        (
            field
            for field in request.candidate_measures
            if _normalize_selector(field) != _normalize_selector(ROW_COUNT_MEASURE)
        ),
        None,
    )
    primary_dimension_field = next(
        (
            field
            for field in request.candidate_dimensions
            if _normalize_selector(field) != _normalize_selector("status")
        ),
        request.candidate_dimensions[0] if request.candidate_dimensions else None,
    )
    secondary_dimension_field = next(
        (
            field
            for field in request.candidate_dimensions
            if field != primary_dimension_field
        ),
        None,
    )
    primary_time_field = request.candidate_time_fields[0] if request.candidate_time_fields else None
    status_field = _first_matching_field(safe_fields, "status", "state")
    owner_field = _first_matching_field(safe_fields, "owner", "manager", "team")
    insurance_field = _first_matching_field(safe_fields, "insurance", "payer", "payor")
    plan_field = _first_matching_field(safe_fields, "plan", "plan name")
    denial_field = _first_matching_field(safe_fields, "denial", "claim status")
    balance_field = _first_matching_field(request.candidate_measures, "balance", "balance amount", "financial exposure")
    charge_field = _first_matching_field(request.candidate_measures, "charge", "charges", "cost", "balance", "amount")
    age_field = _first_matching_field(safe_fields, "age", "age band")
    language_field = _first_matching_field(safe_fields, "language")
    arrival_mode_field = _first_matching_field(safe_fields, "arrival mode")
    sex_field = _first_matching_field(safe_fields, "sex")
    chief_complaint_field = _first_matching_field(safe_fields, "chief complaint")
    disposition_field = _first_matching_field(safe_fields, "disposition")
    paid_amount_field = _first_matching_field(request.candidate_measures, "paid", "payment", "payments")
    allowed_amount_field = _first_matching_field(request.candidate_measures, "allowed", "allowable")
    payer_balance_prompt = _is_payer_balance_denial_prompt(request.prompt)
    patient_segment_wait_prompt = _is_patient_segment_wait_prompt(request.prompt)
    duration_like_field = _first_matching_field(
        request.candidate_measures,
        "hours",
        "duration",
        "time",
        "minutes",
        "days",
        "latency",
        "cycle",
        "resolution",
    )
    volume_dimension_field = primary_dimension_field or secondary_dimension_field or owner_field or status_field
    count_supporting_dimension = secondary_dimension_field or status_field or owner_field

    if patient_segment_wait_prompt and "avg_time_to_provider" in derived_metrics:
        metric = derived_metrics["avg_time_to_provider"]
        append_suggestion(
            question="Which patient segments are experiencing the longest ED waits?",
            why_it_matters="Valid because the semantic model can derive average time to provider from the available arrival and provider-seen timestamps.",
            primary_metric_kind="derived",
            primary_metric_id="avg_time_to_provider",
            primary_measure=None,
            evidence_fields=list(metric.source_fields),
            evidence_metric_id=metric.metric_id,
            uses_derived_metric=True,
            default_decision_summary="Use arrival-to-provider timing to show which patient segments are waiting longest and where delays are concentrated.",
            default_story_title="ED wait time by patient segment",
            default_analysis_type="diagnostic",
            default_report_mode="operational",
            suggested_section_intent="Lead with the patient segments experiencing the longest waits, then show where the delay concentration is strongest.",
            suggested_visual_families=["horizontal_bar", "box_plot", "dot_plot"],
            reportability_score=0.95,
        )
        if insurance_field and arrival_mode_field:
            append_suggestion(
                question="How do ED wait times differ by insurance type and arrival mode?",
                why_it_matters="Valid because the workbook includes insurance and arrival-mode fields that support patient-segment wait-time comparisons.",
                primary_metric_kind="derived",
                primary_metric_id="avg_time_to_provider",
                primary_measure=None,
                evidence_fields=[field for field in [*metric.source_fields, insurance_field, arrival_mode_field] if field],
                evidence_metric_id=metric.metric_id,
                uses_derived_metric=True,
                default_decision_summary="Compare wait time across insurance and arrival-mode segments to show which patient groups are facing the longest access delays.",
                default_story_title="ED wait time by insurance and arrival mode",
                default_analysis_type="comparison",
                default_report_mode="operational",
                suggested_section_intent="Compare patient-facing segments such as insurance and arrival mode before moving into operational follow-up.",
                suggested_visual_families=["grouped_bar_chart", "horizontal_bar", "box_plot"],
                reportability_score=0.92,
            )
        if language_field or chief_complaint_field:
            segment_fields = [field for field in [language_field, chief_complaint_field] if field]
            append_suggestion(
                question="Which language or chief complaint groups are associated with the longest waits before provider evaluation?",
                why_it_matters="Valid because the workbook includes language and complaint fields that support patient-facing wait-time segmentation.",
                primary_metric_kind="derived",
                primary_metric_id="avg_time_to_provider",
                primary_measure=None,
                evidence_fields=[field for field in [*metric.source_fields, *segment_fields] if field],
                evidence_metric_id=metric.metric_id,
                uses_derived_metric=True,
                default_decision_summary="Compare wait time across language and complaint groups to show where the longest delays cluster for patients.",
                default_story_title="ED wait time by language and complaint group",
                default_analysis_type="diagnostic",
                default_report_mode="operational",
                suggested_section_intent="Show which patient-facing subgroups carry the longest waits before drilling into operational causes.",
                suggested_visual_families=["horizontal_bar", "grouped_bar_chart", "matrix_table"],
                reportability_score=0.9,
            )
        if sex_field or age_field:
            segment_fields = [field for field in [sex_field, age_field] if field]
            append_suggestion(
                question="Do age or sex segments show meaningfully different time-to-provider delays?",
                why_it_matters="Valid because the workbook includes age and sex fields that support demographic wait-time segmentation.",
                primary_metric_kind="derived",
                primary_metric_id="avg_time_to_provider",
                primary_measure=None,
                evidence_fields=[field for field in [*metric.source_fields, *segment_fields] if field],
                evidence_metric_id=metric.metric_id,
                uses_derived_metric=True,
                default_decision_summary="Compare time to provider across age and sex segments to show whether demographic groups are experiencing uneven delays.",
                default_story_title="ED wait time by age and sex segment",
                default_analysis_type="comparison",
                default_report_mode="operational",
                suggested_section_intent="Use demographic patient segments to test whether access delays are concentrated in a specific cohort.",
                suggested_visual_families=["grouped_bar_chart", "box_plot", "dot_plot"],
                reportability_score=0.88,
            )
        if len(suggestions) >= 3:
            return suggestions[:4]

    if payer_balance_prompt and insurance_field and plan_field and balance_field:
        append_suggestion(
            question="Which payer-plan combinations are driving the largest balance and denial burden?",
            why_it_matters="Valid because the workbook includes payer, plan, balance, and claims outcome fields that support a direct revenue-cycle burden comparison.",
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=balance_field,
            evidence_fields=[field for field in [insurance_field, plan_field, balance_field, denial_field] if field],
            evidence_metric_id=balance_field,
            uses_derived_metric=False,
            default_decision_summary="Compare outstanding balance by payer-plan combination and keep denial burden visible so the largest revenue-cycle exposures are obvious.",
            default_story_title="Payer balance and denial burden",
            default_analysis_type="comparison",
            default_report_mode="executive",
            suggested_section_intent="Lead with the payer-plan combinations carrying the largest balance burden, then show where denial pressure is reinforcing that exposure.",
            suggested_visual_families=["waterfall_chart", "grouped_bar_chart", "matrix_table"],
            reportability_score=0.95,
        )
        if denial_field:
            append_suggestion(
                question="How do denial pressure and outstanding balance differ across payers?",
                why_it_matters="Valid because the workbook includes payer, denial, and balance fields that support a direct burden comparison.",
                primary_metric_kind="raw",
                primary_metric_id=None,
                primary_measure=balance_field,
                evidence_fields=[field for field in [insurance_field, denial_field, balance_field] if field],
                evidence_metric_id=balance_field,
                uses_derived_metric=False,
                default_decision_summary="Show which payers combine the highest balance exposure with the heaviest denial pressure.",
                default_story_title="Payer denial and balance burden",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Compare balance burden across payers, then use denial status as the supporting explanation for where recovery risk is concentrated.",
                suggested_visual_families=["grouped_bar_chart", "heatmap_table", "horizontal_bar"],
                reportability_score=0.92,
            )
            append_suggestion(
                question="Which claim statuses or denial patterns are reinforcing the highest payer-plan balances?",
                why_it_matters="Valid because the workbook includes plan, balance, and claim outcome fields needed to isolate the revenue-cycle patterns behind the largest exposures.",
                primary_metric_kind="raw",
                primary_metric_id=None,
                primary_measure=balance_field,
                evidence_fields=[field for field in [insurance_field, plan_field, denial_field, balance_field] if field],
                evidence_metric_id=balance_field,
                uses_derived_metric=False,
                default_decision_summary="Use claim status and denial patterns to explain which payer-plan balances are least likely to clear quickly.",
                default_story_title="Claim outcome pressure on payer-plan balances",
                default_analysis_type="diagnostic",
                default_report_mode="executive",
                suggested_section_intent="Show which denial or claim-status patterns are reinforcing the highest payer-plan balances so recovery risk is obvious.",
                suggested_visual_families=["heatmap_table", "matrix_table", "grouped_bar_chart"],
                reportability_score=0.9,
            )
        if paid_amount_field or allowed_amount_field:
            recovery_measure = paid_amount_field or allowed_amount_field
            append_suggestion(
                question="Which payer-plan combinations still carry the largest unpaid balance after payments are applied?",
                why_it_matters="Valid because the workbook includes balance plus payment or allowed-amount fields for a direct unpaid-exposure view.",
                primary_metric_kind="raw",
                primary_metric_id=None,
                primary_measure=balance_field,
                evidence_fields=[field for field in [insurance_field, plan_field, balance_field, recovery_measure] if field],
                evidence_metric_id=balance_field,
                uses_derived_metric=False,
                default_decision_summary="Compare payer-plan balances against downstream payment coverage to show which exposures are still least recovered.",
                default_story_title="Unpaid balance by payer-plan combination",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Keep the largest payer-plan balances in view while using payment coverage as the supporting context for recovery exposure.",
                suggested_visual_families=["waterfall_chart", "grouped_bar_chart", "horizontal_bar"],
                reportability_score=0.89,
            )
        if len(suggestions) >= 3:
            return suggestions[:4]

    if "avg_time_to_provider" in derived_metrics:
        metric = derived_metrics["avg_time_to_provider"]
        append_suggestion(
            question="Which patient segments are experiencing the longest ED waits?",
            why_it_matters="Valid because the semantic model can derive average time to provider from the available arrival and provider-seen timestamps.",
            primary_metric_kind="derived",
            primary_metric_id="avg_time_to_provider",
            primary_measure=None,
            evidence_fields=list(metric.source_fields),
            evidence_metric_id=metric.metric_id,
            uses_derived_metric=True,
            default_decision_summary="Use arrival-to-provider timing to show which patient segments are waiting longest and where delays are concentrated.",
            default_story_title="ED wait time by patient segment",
            default_analysis_type="diagnostic",
            default_report_mode="operational",
            suggested_section_intent="Lead with the segments experiencing the longest waits, then show where delays are concentrated.",
            suggested_visual_families=["horizontal_bar", "box_plot", "dot_plot"],
        )

    if "ed_length_of_stay" in derived_metrics:
        metric = derived_metrics["ed_length_of_stay"]
        append_suggestion(
            question="How long are patients staying overall, and which departments or dispositions have the longest stays?",
            why_it_matters="Valid because the semantic model can derive length of stay from safe arrival and disposition timestamps in this workbook.",
            primary_metric_kind="derived",
            primary_metric_id="ed_length_of_stay",
            primary_measure=None,
            evidence_fields=list(metric.source_fields),
            evidence_metric_id=metric.metric_id,
            uses_derived_metric=True,
            default_decision_summary="Use arrival-to-disposition timing to show overall patient stay duration with department and disposition context.",
            default_story_title="Overall patient stay duration",
            default_analysis_type="summary",
            default_report_mode="executive",
            suggested_section_intent="Lead with overall length of stay, then show the departments or dispositions associated with the longest stays.",
            suggested_visual_families=["kpi_card", "horizontal_bar", "box_plot"],
        )

    if insurance_field and plan_field and balance_field:
        append_suggestion(
            question="Which payer-plan combinations are driving the largest balance and denial burden?",
            why_it_matters="Valid because the workbook includes payer, plan, balance, and claims outcome fields that support a direct revenue-cycle burden comparison.",
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=balance_field,
            evidence_fields=[field for field in [insurance_field, plan_field, balance_field, denial_field] if field],
            evidence_metric_id=balance_field,
            uses_derived_metric=False,
            default_decision_summary="Compare outstanding balance by payer-plan combination and keep denial burden visible so the largest revenue-cycle exposures are obvious.",
            default_story_title="Payer balance and denial burden",
            default_analysis_type="comparison",
            default_report_mode="executive",
            suggested_section_intent="Lead with the payer-plan combinations carrying the largest balance burden, then show where denial pressure is reinforcing that exposure.",
            suggested_visual_families=["waterfall_chart", "grouped_bar_chart", "matrix_table"],
            reportability_score=0.95,
        )
    if insurance_field and balance_field and denial_field and len(suggestions) < 4:
        append_suggestion(
            question="How do denial pressure and outstanding balance differ across payers?",
            why_it_matters="Valid because the workbook includes payer, denial, and balance fields that support a direct burden comparison.",
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=balance_field,
            evidence_fields=[field for field in [insurance_field, denial_field, balance_field] if field],
            evidence_metric_id=balance_field,
            uses_derived_metric=False,
            default_decision_summary="Show which payers combine the highest balance exposure with the heaviest denial pressure.",
            default_story_title="Payer denial and balance burden",
            default_analysis_type="comparison",
            default_report_mode="executive",
            suggested_section_intent="Compare balance burden across payers, then use denial status as the supporting explanation for where recovery risk is concentrated.",
            suggested_visual_families=["grouped_bar_chart", "heatmap_table", "horizontal_bar"],
            reportability_score=0.92,
        )
    if insurance_field and charge_field and len(suggestions) < 4 and not _is_payer_balance_denial_prompt(request.prompt):
        append_suggestion(
            question="Which insurance types have the highest average charges, and how does age differ across them?",
            why_it_matters="Valid because the workbook includes insurance type, charge, and age fields that support a direct financial comparison.",
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=charge_field,
            evidence_fields=[field for field in [insurance_field, charge_field, age_field] if field],
            evidence_metric_id=charge_field,
            uses_derived_metric=False,
            default_decision_summary="Compare average charges by insurance type and explain how age varies across those groups.",
            default_story_title="Charges by insurance type",
            default_analysis_type="comparison",
            default_report_mode="executive",
            suggested_section_intent="Compare average charges by payer segment and explain whether age mix is contributing to the difference.",
            suggested_visual_families=["grouped_bar_chart", "box_plot", "ranked_table"],
        )

    if chief_complaint_field and disposition_field and len(suggestions) < 4:
        append_suggestion(
            question="Which chief complaints drive the most encounters, and what dispositions follow each complaint?",
            why_it_matters="Valid because the workbook includes both chief complaint and disposition-style fields for a direct complaint-to-outcome view.",
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=ROW_COUNT_MEASURE,
            evidence_fields=[chief_complaint_field, disposition_field, ROW_COUNT_MEASURE],
            evidence_metric_id=ROW_COUNT_MEASURE,
            uses_derived_metric=False,
            default_decision_summary="Show the highest-volume chief complaints and the disposition patterns within each complaint.",
            default_story_title="Complaint volume and disposition mix",
            default_analysis_type="comparison",
            default_report_mode="operational",
            suggested_section_intent="Lead with the highest-volume complaints, then show how dispositions differ within those complaints.",
            suggested_visual_families=["percent_stacked_bar", "stacked_bar_chart", "matrix_table"],
        )

    if "left_without_being_seen_rate" in derived_metrics and len(suggestions) < 4:
        metric = derived_metrics["left_without_being_seen_rate"]
        append_suggestion(
            question="Where is left-without-being-seen risk concentrated, and how does it relate to wait time?",
            why_it_matters="Valid because the semantic model can derive left-without-being-seen rate from the available encounter outcome fields.",
            primary_metric_kind="derived",
            primary_metric_id="left_without_being_seen_rate",
            primary_measure=None,
            evidence_fields=list(metric.source_fields),
            evidence_metric_id=metric.metric_id,
            uses_derived_metric=True,
            default_decision_summary="Show where left-without-being-seen risk is concentrated and how it moves with access delays.",
            default_story_title="Left without being seen risk",
            default_analysis_type="diagnostic",
            default_report_mode="operational",
            suggested_section_intent="Lead with the concentration of LWBS risk, then connect it to access delays.",
            suggested_visual_families=["horizontal_bar", "scatter_trend", "traffic_light"],
        )

    if len(suggestions) < 4 and "avg_time_to_provider" in derived_metrics:
        metric = derived_metrics["avg_time_to_provider"]
        append_suggestion(
            question="How is ED wait time trending over time, and where are delays increasing?",
            why_it_matters="Valid because the semantic model has a wait-time KPI and a usable arrival time field for a trend view.",
            primary_metric_kind="derived",
            primary_metric_id="avg_time_to_provider",
            primary_measure=None,
            evidence_fields=list(metric.source_fields),
            evidence_metric_id=metric.metric_id,
            uses_derived_metric=True,
            default_decision_summary="Trend arrival-to-provider time over time and identify where delays are increasing.",
            default_story_title="ED wait time trend",
            default_analysis_type="trend",
            default_report_mode="operational",
            suggested_section_intent="Show whether ED wait time is improving or worsening over time and where the delays are increasing.",
            suggested_visual_families=["line_chart", "run_chart", "calendar_heatmap"],
        )

    if len(suggestions) < 4 and primary_measure_field and primary_dimension_field:
        append_suggestion(
            question=(
                f"Which {_field_label(primary_dimension_field).lower()} segments are driving the highest "
                f"{_field_label(primary_measure_field).lower()}?"
            ),
            why_it_matters=(
                f"Valid because the working layer includes {_field_label(primary_measure_field).lower()} as a safe measure "
                f"and {_field_label(primary_dimension_field).lower()} as a comparison dimension."
            ),
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=primary_measure_field,
            evidence_fields=[field for field in [primary_measure_field, primary_dimension_field, secondary_dimension_field] if field],
            evidence_metric_id=primary_measure_field,
            uses_derived_metric=False,
            default_decision_summary=(
                f"Compare {_field_label(primary_measure_field).lower()} across {_field_label(primary_dimension_field).lower()} "
                "segments to show where performance or concentration is highest."
            ),
            default_story_title=f"{_field_label(primary_measure_field)} by {_field_label(primary_dimension_field)}",
            default_analysis_type="comparison",
            default_report_mode="operational",
            suggested_section_intent=(
                f"Lead with the {_field_label(primary_dimension_field).lower()} segments driving the largest "
                f"{_field_label(primary_measure_field).lower()}, then explain the supporting mix."
            ),
            suggested_visual_families=["horizontal_bar", "grouped_bar_chart", "dot_plot"],
            reportability_score=0.8,
        )

    if len(suggestions) < 4 and primary_measure_field and primary_time_field:
        append_suggestion(
            question=(
                f"How is {_field_label(primary_measure_field).lower()} trending over time, and where are the biggest changes?"
            ),
            why_it_matters=(
                f"Valid because the working layer includes {_field_label(primary_measure_field).lower()} and a usable "
                f"time field in {_field_label(primary_time_field).lower()}."
            ),
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=primary_measure_field,
            evidence_fields=[field for field in [primary_measure_field, primary_time_field, primary_dimension_field] if field],
            evidence_metric_id=primary_measure_field,
            uses_derived_metric=False,
            default_decision_summary=(
                f"Trend {_field_label(primary_measure_field).lower()} over time and highlight the segments driving the biggest changes."
            ),
            default_story_title=f"{_field_label(primary_measure_field)} trend",
            default_analysis_type="trend",
            default_report_mode="operational",
            suggested_section_intent=(
                f"Show whether {_field_label(primary_measure_field).lower()} is improving or worsening over time before drilling into the biggest changes."
            ),
            suggested_visual_families=["line_chart", "run_chart", "area_chart"],
            reportability_score=0.78,
        )

    if len(suggestions) < 4 and volume_dimension_field:
        append_suggestion(
            question=(
                f"Which {_field_label(volume_dimension_field).lower()} groups are carrying the most volume, "
                "and how does the mix break down?"
            ),
            why_it_matters=(
                f"Valid because the dataset includes {_field_label(volume_dimension_field).lower()} as a safe dimension and "
                "can answer a direct volume-and-mix question with encounter or record counts."
            ),
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=ROW_COUNT_MEASURE,
            evidence_fields=[field for field in [volume_dimension_field, count_supporting_dimension, ROW_COUNT_MEASURE] if field],
            evidence_metric_id=ROW_COUNT_MEASURE,
            uses_derived_metric=False,
            default_decision_summary=(
                f"Show where record volume is concentrated across {_field_label(volume_dimension_field).lower()} groups and how the mix breaks down within them."
            ),
            default_story_title=f"Volume by {_field_label(volume_dimension_field)}",
            default_analysis_type="comparison",
            default_report_mode="executive",
            suggested_section_intent=(
                f"Lead with volume concentration by {_field_label(volume_dimension_field).lower()}, then use mix detail to explain what is driving it."
            ),
            suggested_visual_families=["horizontal_bar", "percent_stacked_bar", "treemap"],
            reportability_score=0.74,
        )

    if len(suggestions) < 4 and status_field and (duration_like_field or primary_measure_field):
        bottleneck_measure = duration_like_field or primary_measure_field
        append_suggestion(
            question=(
                f"Where are the biggest workflow bottlenecks or exceptions by {_field_label(status_field).lower()}?"
            ),
            why_it_matters=(
                f"Valid because the working layer includes {_field_label(status_field).lower()} plus "
                f"{_field_label(bottleneck_measure).lower()}, which supports a direct bottleneck or exception review."
            ),
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=bottleneck_measure,
            evidence_fields=[field for field in [status_field, bottleneck_measure, primary_dimension_field] if field],
            evidence_metric_id=bottleneck_measure,
            uses_derived_metric=False,
            default_decision_summary=(
                f"Use {_field_label(status_field).lower()} to show where bottlenecks or exceptions are concentrated and which segments need attention."
            ),
            default_story_title="Bottlenecks and exceptions",
            default_analysis_type="diagnostic",
            default_report_mode="operational",
            suggested_section_intent=(
                f"Show which {_field_label(status_field).lower()} states are associated with the largest operational drag, then explain the affected segments."
            ),
            suggested_visual_families=["traffic_light", "horizontal_bar", "heatmap"],
            reportability_score=0.76,
        )

    if not suggestions and is_healthcare_encounter_request and request.domain_resolution_confidence in {"high", "medium"}:
        append_suggestion(
            question="Summarize the main encounter metrics, meaningful differences, and decision-relevant trends for leadership review.",
            why_it_matters="Valid because the workbook is resolved as encounter-level healthcare data with safe measures, dimensions, and time fields available for a summary view.",
            primary_metric_kind="raw",
            primary_metric_id=None,
            primary_measure=ROW_COUNT_MEASURE,
            evidence_fields=safe_fields[:3],
            evidence_metric_id=ROW_COUNT_MEASURE,
            uses_derived_metric=False,
            default_decision_summary="Summarize the most decision-relevant findings from the cleaned working layer for leadership review.",
            default_story_title="Leadership encounter summary",
            default_analysis_type="summary",
            default_report_mode="executive",
            suggested_section_intent="Lead with the strongest validated KPI, then add one or two supporting views that sharpen the leadership decision.",
            suggested_visual_families=["multi_kpi_panel", "horizontal_bar", "line_chart"],
        )

    return suggestions[:4]


def _suggestion_signature(question: str) -> str:
    tokens = [token for token in _selector_tokens(question) if len(token) > 2]
    return " ".join(tokens[:8])


def _coerce_visual_families(values: list[str] | None) -> list[str]:
    allowed = set(report_visual_registry.available_visual_kinds())
    visual_families: list[str] = []
    for value in values or []:
        normalized = report_visual_registry.normalize_visual_kind(value)
        if normalized in allowed and normalized not in visual_families:
            visual_families.append(normalized)
    return visual_families[:5]


def _seed_draft_from_suggestion(
    request: ReportContractPlannerRequest,
    suggestion: SuggestedReportQuestion,
) -> ReportContractDraftResult:
    analysis_type = suggestion.default_analysis_type or _analysis_type_from_prompt(suggestion.question)
    report_mode = suggestion.default_report_mode or _report_mode_from_prompt(suggestion.question)
    supported_archetypes = request.supported_archetypes or _supported_archetypes_for_request(request)
    audience: ReportAudience = "executive"
    if report_mode == "operational":
        audience = "operator"
    elif report_mode == "analyst":
        audience = "analyst"
    return ReportContractDraftResult(
        status="draft",
        business_question=_default_business_question(suggestion.question),
        decision_summary=suggestion.default_decision_summary or _default_decision_summary(suggestion.question),
        story_title=suggestion.default_story_title or _default_story_title(request, _default_archetype(analysis_type, supported_archetypes)),
        audience=audience,
        report_mode=report_mode,
        analysis_type=analysis_type,
        report_objective=suggestion.why_it_matters,
        primary_metric_intent=suggestion.suggested_section_intent or suggestion.why_it_matters,
        section_priority_hints=[
            suggestion.suggested_section_intent or "Lead with the strongest answer section first.",
            "Keep supporting sections tightly aligned with the chosen KPI and mode.",
        ],
        recommended_archetype=_default_archetype(analysis_type, supported_archetypes),
        primary_metric_kind=suggestion.primary_metric_kind,
        primary_metric_id=suggestion.primary_metric_id,
        primary_measure=suggestion.primary_measure,
        what_i_heard=[_default_business_question(suggestion.question)],
        what_will_be_built=[suggestion.suggested_section_intent or suggestion.why_it_matters],
    )


def _validated_suggestion_batch(
    request: ReportContractPlannerRequest,
    batch: ReportSuggestionBatchResult,
    *,
    excluded_questions: list[str] | None = None,
    desired_count: int,
) -> ReportSuggestionBatchResult:
    excluded_signatures = {_suggestion_signature(question) for question in (excluded_questions or []) if question.strip()}
    seen_signatures = set(excluded_signatures)
    accepted: list[SuggestedReportQuestion] = []
    notes = list(batch.notes)
    allowed_measure_ids = set(request.candidate_measures)
    allowed_derived_ids = {metric.metric_id for metric in request.derived_metrics}
    batch_id = batch.batch_id or uuid4().hex
    focused_alignment = _requires_tight_suggestion_alignment(request.prompt)

    def _confidence_rank(value: ConfidenceLevel | None) -> int:
        return {"high": 2, "medium": 1, "low": 0}.get(value or "low", 0)

    def try_accept(suggestion: SuggestedReportQuestion, *, fallback_source: bool = False) -> None:
        nonlocal accepted, notes, seen_signatures
        question = _default_business_question(suggestion.question)
        signature = _suggestion_signature(question)
        if not signature or signature in seen_signatures:
            return

        primary_metric_kind = suggestion.primary_metric_kind
        primary_metric_id = suggestion.primary_metric_id
        primary_measure = suggestion.primary_measure
        uses_derived_metric = bool(suggestion.uses_derived_metric)
        evidence_metric_id = suggestion.evidence_metric_id

        if primary_metric_kind == "derived" or primary_metric_id:
            if not primary_metric_id or primary_metric_id not in allowed_derived_ids:
                notes.append(f"Dropped unsupported derived KPI suggestion: {question}")
                return
            primary_metric_kind = "derived"
            primary_measure = None
            uses_derived_metric = True
            evidence_metric_id = primary_metric_id
        else:
            if primary_measure not in allowed_measure_ids:
                notes.append(f"Dropped unsupported raw KPI suggestion: {question}")
                return
            mismatch_reason = _question_metric_mismatch_reason(
                question,
                metric_kind="raw",
                primary_measure=primary_measure,
            )
            if mismatch_reason:
                notes.append(mismatch_reason)
                return
            evidence_metric_id = primary_measure
            uses_derived_metric = False

        evidence_fields = [field for field in suggestion.evidence_fields if field in request.safe_fields]
        if not evidence_fields:
            if uses_derived_metric and primary_metric_id:
                metric = _find_derived_metric(primary_metric_id, request)
                evidence_fields = list(metric.source_fields[:4]) if metric is not None else []
            elif primary_measure:
                evidence_fields = [primary_measure]
        if not evidence_fields:
            notes.append(f"Dropped unsupported evidence bundle for suggestion: {question}")
            return

        seeded = suggestion.model_copy(
            update={
                "question": question,
                "primary_metric_kind": primary_metric_kind,
                "primary_metric_id": primary_metric_id,
                "primary_measure": primary_measure,
                "evidence_fields": evidence_fields,
                "evidence_metric_id": evidence_metric_id,
                "uses_derived_metric": uses_derived_metric,
                "suggested_visual_families": _coerce_visual_families(suggestion.suggested_visual_families),
            }
        )
        seeded_draft = _seed_draft_from_suggestion(request, seeded)
        mapping_request = request.model_copy(update={"prompt": question})
        try:
            mapped_contract = build_report_contract(request=mapping_request, draft=seeded_draft, suggested_questions=[])
        except Exception as exc:
            notes.append(f"Dropped unmappable suggestion '{question}': {exc}")
            return
        if mapped_contract.status == "blocked" or not mapped_contract.analysis_blocks:
            notes.append(f"Dropped blocked suggestion: {question}")
            return

        suggested_visual_families = list(seeded.suggested_visual_families)
        if not suggested_visual_families:
            primary_block = mapped_contract.analysis_blocks[0]
            fallback_visuals = primary_block.curated_validated_visuals or primary_block.visual_candidates
            suggested_visual_families = [
                report_visual_registry.normalize_visual_kind(primary_block.recommended_visual),
                *[
                    report_visual_registry.normalize_visual_kind(candidate.kind)
                    for candidate in fallback_visuals[:4]
                ],
            ]
            suggested_visual_families = _coerce_visual_families(suggested_visual_families)

        reportability_score = max(0.0, min(float(seeded.reportability_score or 0.0), 1.0))
        if reportability_score == 0.0:
            reportability_score = 0.88 if mapped_contract.status == "draft" else 0.62
        if fallback_source:
            reportability_score = min(reportability_score, 0.78)

        accepted.append(
            seeded.model_copy(
                update={
                    "primary_metric_kind": mapped_contract.primary_metric_kind,
                    "primary_metric_id": mapped_contract.primary_metric_id,
                    "primary_measure": mapped_contract.primary_measure,
                    "evidence_metric_id": evidence_metric_id or mapped_contract.primary_metric_id or mapped_contract.primary_measure,
                    "grounding_confidence": _suggestion_grounding_confidence(
                        evidence_fields=evidence_fields,
                        uses_derived_metric=mapped_contract.primary_metric_kind == "derived",
                        request=request,
                    ),
                    "uses_derived_metric": mapped_contract.primary_metric_kind == "derived",
                    "default_decision_summary": mapped_contract.decision_summary or seeded.default_decision_summary,
                    "default_story_title": mapped_contract.story_title or seeded.default_story_title,
                    "default_analysis_type": mapped_contract.analysis_type,
                    "default_report_mode": mapped_contract.report_mode,
                    "suggested_section_intent": seeded.suggested_section_intent
                    or (mapped_contract.analysis_blocks[0].question_answered if mapped_contract.analysis_blocks else question),
                    "suggested_visual_families": suggested_visual_families,
                    "reportability_score": reportability_score,
                    "suggestion_batch_id": batch_id,
                }
            )
        )
        seen_signatures.add(signature)

    for suggestion in batch.suggestions:
        try_accept(suggestion)
        if not focused_alignment and len(accepted) >= desired_count:
            break

    if focused_alignment or len(accepted) < max(3, desired_count - 1):
        for fallback in _suggested_questions_for_request(request):
            try_accept(fallback, fallback_source=True)
            if not focused_alignment and len(accepted) >= desired_count:
                break

    if focused_alignment:
        scored_accepted = sorted(
            [
                (
                    _suggestion_focus_alignment_score(request.prompt, suggestion.question),
                    float(suggestion.reportability_score or 0.0),
                    _confidence_rank(suggestion.grounding_confidence),
                    1 if suggestion.uses_derived_metric else 0,
                    -index,
                    suggestion,
                )
                for index, suggestion in enumerate(accepted)
            ],
            reverse=True,
        )
        accepted = [suggestion for _, _, _, _, _, suggestion in scored_accepted]
        strictly_aligned = [
            suggestion
            for focus_score, _, _, _, _, suggestion in scored_accepted
            if focus_score >= 120
        ]
        strongly_aligned = [
            suggestion
            for focus_score, _, _, _, _, suggestion in scored_accepted
            if focus_score >= 80
        ]
        if len(strictly_aligned) >= desired_count:
            accepted = strictly_aligned
        elif len(strongly_aligned) >= max(3, desired_count - 1):
            accepted = strongly_aligned

    return batch.model_copy(
        update={
            "status": "ready",
            "batch_id": batch_id,
            "notes": list(dict.fromkeys(notes))[:12],
            "suggestions": accepted[:desired_count],
        }
    )


def fallback_report_suggestion_batch(
    request: ReportContractPlannerRequest,
    *,
    excluded_questions: list[str] | None = None,
    desired_count: int = 4,
    note: str | None = None,
) -> ReportSuggestionBatchResult:
    batch = ReportSuggestionBatchResult(
        status="ready",
        batch_id=uuid4().hex,
        notes=[note] if note else [],
        suggestions=_suggested_questions_for_request(request),
    )
    return _validated_suggestion_batch(
        request,
        batch,
        excluded_questions=excluded_questions,
        desired_count=desired_count,
    )


def _question_metric_mismatch_reason(
    question: str,
    *,
    metric_kind: MetricKind,
    primary_measure: str | None,
) -> str | None:
    if metric_kind == "derived":
        return None
    if _normalize_selector(primary_measure or "") != _normalize_selector(ROW_COUNT_MEASURE):
        return None
    if not _requires_non_count_metric(question):
        return None
    return (
        f'The question "{_default_business_question(question)}" is not count-oriented, '
        "so row count is not a valid primary KPI."
    )


def _unsupported_question_reason(
    request: ReportContractPlannerRequest,
    question: str,
) -> str | None:
    normalized = _normalize_selector(question)
    prompt_tokens = _selector_tokens(question)
    readmission_markers = {"readmission", "readmit", "readmitted", "revisit", "bounceback", "bouncebacks"}
    mentions_readmission = bool(readmission_markers & prompt_tokens) or "return visit" in normalized
    if mentions_readmission:
        supports_readmission_metric = any(
            any(
                marker in alias
                for marker in ("readmission", "readmit", "revisit", "return visit", "bounceback")
            )
            for metric in request.derived_metrics
            for alias in _derived_metric_aliases(metric)
        )
        if not supports_readmission_metric:
            return (
                f'The question "{_default_business_question(question)}" requires a supported readmission or revisit metric, '
                "but the current semantic model only supports single-encounter outcomes and does not expose a safe readmission KPI."
            )
    return None


def _recommended_visual_for_block(
    *,
    metric_kind: MetricKind = "raw",
    primary_measure: str | None,
    comparison_measure: str | None,
    grouping_dimension: str | None,
    time_field: str | None,
    breakout_dimension: str | None,
    top_n: int | None,
    question: str | None = None,
) -> str:
    selection = report_visual_registry.resolve_visual_selection(
        preferred_kind=None,
        proposed_candidates=None,
        question=question,
        metric_kind=metric_kind,
        primary_measure=primary_measure,
        comparison_measure=comparison_measure,
        grouping_dimension=grouping_dimension,
        time_field=time_field,
        breakout_dimension=breakout_dimension,
        top_n=top_n,
    )
    return selection.selected_kind


def _split_prompt_into_requests(prompt: str) -> list[str]:
    parts = re.split(r"(?:(?<=\.)\s+|(?<=\?)\s+|;|\n+)", prompt)
    normalized_parts: list[str] = []
    for part in parts:
        stripped = part.strip(" .")
        if not stripped:
            continue
        if " and " in stripped.lower() and stripped.lower().count("show ") <= 1:
            if re.search(r"\b(by|across|within|between|per)\b.*\band\b", stripped, flags=re.IGNORECASE):
                normalized_parts.append(stripped)
                continue
            if re.search(r"\band\b.*\b(each|within each|for each)\b", stripped, flags=re.IGNORECASE):
                normalized_parts.append(stripped)
                continue
            segments = [segment.strip(" .") for segment in re.split(r"\band\b", stripped, flags=re.IGNORECASE) if segment.strip(" .")]
            normalized_parts.extend(segments)
        else:
            normalized_parts.append(stripped)
    return normalized_parts[:6] or [prompt.strip()]


def _top_n_from_text(text: str) -> int | None:
    match = re.search(r"\btop\s+(\d+)\b", text, flags=re.IGNORECASE)
    if match:
        return int(match.group(1))
    return 5 if "top" in text.lower() else None


def _pick_field_for_segment(
    *,
    segment: str,
    request: ReportContractPlannerRequest,
    field_kind: str,
) -> str | None:
    candidates = (
        request.candidate_measures
        if "measure" in field_kind
        else request.candidate_time_fields
        if "time" in field_kind
        else request.candidate_dimensions
    )
    if not candidates:
        return None

    if field_kind == "primary_time_field" and not _prompt_wants_time_field(segment):
        return None

    fallback = (
        _default_measure(request)[0]
        if field_kind == "primary_measure"
        else _default_measure(request)[1]
        if field_kind == "comparison_measure"
        else _default_time_field(request)
        if field_kind == "primary_time_field"
        else _default_dimension(request)
    )
    ranked_candidates = sorted(
        candidates,
        key=lambda candidate: (
            -_field_match_score(segment, candidate),
            candidates.index(candidate),
        ),
    )
    best_match = ranked_candidates[0] if ranked_candidates else None
    if best_match and _field_match_score(segment, best_match) > 0:
        return best_match
    if field_kind == "comparison_measure" and not _prompt_wants_secondary_measure(segment, fallback):
        return None
    if field_kind in {"primary_dimension", "breakout_dimension"}:
        return None
    resolved, _ = _resolve_selected_field(
        segment,
        candidates,
        request=request,
        field_kind=field_kind,
        fallback=fallback,
    )
    return resolved


def _pick_derived_metric_for_segment(
    *,
    segment: str,
    request: ReportContractPlannerRequest,
) -> DerivedMetricDefinition | None:
    scoped_request = request.model_copy(update={"prompt": segment})
    return _default_derived_metric(scoped_request)


def _strip_duplicate_derived_share_filters(
    filters: list[ReportFilterSelection],
    derived_metric: DerivedMetricDefinition | None,
) -> tuple[list[ReportFilterSelection], list[str]]:
    if (
        derived_metric is None
        or derived_metric.formula_kind != "categorical_share"
        or derived_metric.aggregation != "share"
    ):
        return list(filters), []

    status_field = derived_metric.source_field_map.get("status_field")
    if not status_field:
        return list(filters), []

    match_values = {
        _normalize_selector(value)
        for value in derived_metric.match_values
        if _normalize_selector(value)
    }
    if not match_values:
        return list(filters), []

    sanitized: list[ReportFilterSelection] = []
    removed = False
    for filter_item in filters:
        if filter_item.field_name != status_field or filter_item.operator not in {"equals", "in"}:
            sanitized.append(filter_item)
            continue
        filter_values = {
            _normalize_selector(value)
            for value in filter_item.values
            if _normalize_selector(value)
        }
        if filter_values and filter_values.issubset(match_values):
            removed = True
            continue
        sanitized.append(filter_item)

    if not removed:
        return sanitized, []

    return sanitized, [
        (
            f"Removed a redundant {_field_label(status_field).lower()} filter because "
            f"derived metric '{derived_metric.title}' already defines the outcome condition."
        )
    ]


def _strip_incompatible_provider_seen_filters(
    filters: list[ReportFilterSelection],
    derived_metric: DerivedMetricDefinition | None,
) -> tuple[list[ReportFilterSelection], list[str]]:
    if derived_metric is None or "provider_seen_time" not in derived_metric.required_roles:
        return list(filters), []

    lwbs_outcome_values = {"left without being seen", "lwbs"}
    lwbs_flag_values = {"1", "true", "yes"}
    sanitized: list[ReportFilterSelection] = []
    removed_fields: list[str] = []

    for filter_item in filters:
        if filter_item.operator not in {"equals", "in"}:
            sanitized.append(filter_item)
            continue

        normalized_field = _normalize_selector(filter_item.field_name).replace(" ", "_")
        normalized_values = {
            _normalize_selector(value)
            for value in filter_item.values
            if _normalize_selector(value)
        }
        if not normalized_values:
            sanitized.append(filter_item)
            continue

        removes_all_provider_seen_rows = False
        if normalized_field == "left_without_being_seen_flag":
            removes_all_provider_seen_rows = normalized_values.issubset(lwbs_flag_values)
        elif "disposition" in normalized_field or normalized_field.endswith("_status"):
            removes_all_provider_seen_rows = normalized_values.issubset(lwbs_outcome_values)

        if removes_all_provider_seen_rows:
            removed_fields.append(filter_item.field_name)
            continue

        sanitized.append(filter_item)

    if not removed_fields:
        return sanitized, []

    field_label = _field_label(removed_fields[0]).lower()
    return sanitized, [
        (
            f"Removed an incompatible {field_label} filter because "
            f"derived metric '{derived_metric.title}' excludes encounters without provider-seen timestamps."
        )
    ]


def _sanitize_derived_metric_filters(
    filters: list[ReportFilterSelection],
    derived_metric: DerivedMetricDefinition | None,
) -> tuple[list[ReportFilterSelection], list[str]]:
    sanitized_filters = list(filters)
    notes: list[str] = []
    for sanitizer in (
        _strip_duplicate_derived_share_filters,
        _strip_incompatible_provider_seen_filters,
    ):
        sanitized_filters, sanitizer_notes = sanitizer(sanitized_filters, derived_metric)
        notes.extend(sanitizer_notes)
    return sanitized_filters, notes


def _clean_storyboard_title(value: str | None, *, fallback: str | None = None) -> str:
    text = str(value or fallback or "").strip()
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"[?!.;,:\s]+$", "", text)
    if not text:
        return "Section"
    return text[:1].upper() + text[1:]


def _fallback_blocks(
    *,
    request: ReportContractPlannerRequest,
    draft: ReportContractDraftResult,
) -> list[StoryboardBlock]:
    segments = _split_prompt_into_requests(request.prompt)
    blocks: list[StoryboardBlock] = []
    dimension_lookup = _candidate_lookup(request.candidate_dimensions)
    for index, segment in enumerate(segments, start=1):
        boarding_hotspot = _is_boarding_hotspot_prompt(segment)
        segment_metric = None if boarding_hotspot else _pick_derived_metric_for_segment(segment=segment, request=request)
        primary_measure = _pick_field_for_segment(
            segment=segment,
            request=request,
            field_kind="primary_measure",
        ) or (
            None
            if segment_metric is not None
            else draft.primary_measure
            if draft.primary_metric_kind == "raw"
            else None
        ) or _default_metric_bundle(request)[2]
        if boarding_hotspot:
            primary_measure = (
                _candidate_lookup(request.candidate_measures).get("boarding_minutes")
                or primary_measure
            )
        grouping_dimension = _pick_field_for_segment(
            segment=segment,
            request=request,
            field_kind="primary_dimension",
        ) or draft.primary_dimension or _default_dimension(request)
        if boarding_hotspot:
            grouping_dimension = (
                dimension_lookup.get("facility")
                or dimension_lookup.get("department")
                or grouping_dimension
            )
        time_field = _pick_field_for_segment(
            segment=segment,
            request=request,
            field_kind="primary_time_field",
        ) or (
            segment_metric.time_field
            if segment_metric is not None
            else draft.primary_time_field
        ) or _default_time_field(request)
        if boarding_hotspot:
            time_field = None
        breakout_dimension = None
        if re.search(
            r"\bfor each\b|\bwithin each\b|\beach\b|\b(by|across|within|between|per)\b.*\band\b",
            segment,
            flags=re.IGNORECASE,
        ):
            dimension_candidates = sorted(
                [
                    field_name
                    for field_name in request.candidate_dimensions
                    if field_name != grouping_dimension and _field_match_score(segment, field_name) > 0
                ],
                key=lambda field_name: (
                    -_field_match_score(segment, field_name),
                    request.candidate_dimensions.index(field_name),
                ),
            )
            breakout_dimension = dimension_candidates[0] if dimension_candidates else None
        if boarding_hotspot:
            breakout_dimension = dimension_lookup.get("shift_bucket") or breakout_dimension
        top_n = 5 if boarding_hotspot else _top_n_from_text(segment)
        comparison_measure = (
            _candidate_lookup(request.candidate_measures).get(ROW_COUNT_MEASURE)
            if boarding_hotspot
            else draft.comparison_measure if index == 1 and draft.primary_metric_kind == "raw" else None
        )
        selection = report_visual_registry.resolve_visual_selection(
            preferred_kind=None,
            proposed_candidates=None,
            question=segment,
            metric_kind="derived" if segment_metric is not None else "raw",
            primary_measure=primary_measure,
            comparison_measure=comparison_measure,
            grouping_dimension=grouping_dimension,
            time_field=time_field,
            breakout_dimension=breakout_dimension,
            top_n=top_n,
        )
        blocks.append(
            StoryboardBlock(
                block_id=f"block-{index}-{_slug(segment, str(index))}",
                title=(
                    "Boarding Delays by Facility and Shift"
                    if boarding_hotspot
                    else segment_metric.title
                    if segment_metric is not None
                    else _clean_storyboard_title(segment[:88], fallback=segment)
                ),
                question_answered=segment.rstrip("?") + ("?" if not segment.endswith("?") else ""),
                metric_kind="derived" if segment_metric is not None else "raw",
                metric_id=segment_metric.metric_id if segment_metric is not None else None,
                formula_hint=segment_metric.formula_hint if segment_metric is not None else None,
                unit=segment_metric.unit if segment_metric is not None else None,
                primary_measure=primary_measure,
                comparison_measure=comparison_measure,
                grouping_dimension=grouping_dimension,
                time_field=time_field,
                breakout_dimension=breakout_dimension,
                top_n=top_n,
                filters=(
                    [ReportFilterSelection(field_name=dimension_lookup["bed_request_flag"], operator="equals", values=["1"])]
                    if boarding_hotspot and "bed_request_flag" in dimension_lookup
                    else []
                ),
                recommended_visual=selection.selected_kind,
                visual_candidates=selection.curated_candidates,
                curated_validated_visuals=selection.curated_candidates,
                advanced_validated_visuals=selection.advanced_candidates,
                selection_reason=(
                    f"Derived metric '{segment_metric.title}' matched from the question using the cleaned working-layer field catalog. {selection.reason}"
                    if segment_metric is not None
                    else f"Derived from the prompt using the cleaned working-layer field catalog. {selection.reason}"
                ),
                visual_validation_notes=selection.validation_notes,
                status="draft",
            )
        )
    return blocks[:4]


def _validated_blocks(
    *,
    request: ReportContractPlannerRequest,
    draft: ReportContractDraftResult,
) -> tuple[list[StoryboardBlock], list[str], list[str]]:
    blocks = draft.blocks or _fallback_blocks(request=request, draft=draft)
    quality_notes: list[str] = []
    follow_up_questions: list[str] = []
    validated: list[StoryboardBlock] = []
    _, _, default_measure, default_comparison = _default_metric_bundle(request)
    default_dimension = _default_dimension(request)
    default_time_field = _default_time_field(request)

    for index, block in enumerate(blocks, start=1):
        block_follow_up: list[str] = []
        derived_metric = (
            _find_derived_metric(block.metric_id, request)
            if block.metric_kind == "derived" or block.metric_id
            else None
        )
        if derived_metric is None and block.metric_kind == "derived":
            derived_metric = _pick_derived_metric_for_segment(
                segment=block.question_answered or block.title,
                request=request,
            )
        metric_kind: MetricKind = "derived" if derived_metric is not None else "raw"
        primary_measure, measure_note = _resolve_selected_field(
            None if metric_kind == "derived" else block.primary_measure or draft.primary_measure or default_measure,
            request.candidate_measures,
            request=request,
            field_kind="primary_measure",
            fallback=default_measure,
        )
        comparison_measure, comparison_note = _resolve_selected_field(
            block.comparison_measure
            or (
                ROW_COUNT_MEASURE
                if metric_kind == "derived" and ROW_COUNT_MEASURE in request.candidate_measures
                else draft.comparison_measure or default_comparison
            ),
            request.candidate_measures,
            request=request,
            field_kind="comparison_measure",
            fallback=default_comparison,
        )
        if comparison_measure and not _prompt_wants_secondary_measure(block.question_answered or draft.business_question, comparison_measure):
            comparison_note = (
                f"Removed secondary comparison measure '{comparison_measure}' because the section question does not ask for a paired measure."
            )
            comparison_measure = None
        grouping_dimension, dimension_note = _resolve_selected_field(
            block.grouping_dimension or draft.primary_dimension or default_dimension,
            request.candidate_dimensions,
            request=request,
            field_kind="primary_dimension",
            fallback=default_dimension,
        )
        question_wants_time = _prompt_wants_time_field(
            block.question_answered or draft.business_question,
            draft.analysis_type,
        )
        time_candidate = (
            block.time_field
            or (derived_metric.time_field if derived_metric is not None else None)
            or (draft.primary_time_field if question_wants_time else None)
            or (default_time_field if question_wants_time else None)
        )
        time_field, time_note = _resolve_selected_field(
            time_candidate,
            request.candidate_time_fields,
            request=request,
            field_kind="primary_time_field",
            fallback=derived_metric.time_field if derived_metric is not None else (default_time_field if question_wants_time else None),
        )
        if time_field and derived_metric is None and not question_wants_time:
            time_note = (
                f"Removed time field '{time_field}' because the section question is not time-oriented."
            )
            time_field = None
        breakout_dimension, breakout_note = _resolve_selected_field(
            block.breakout_dimension,
            request.candidate_dimensions,
            request=request,
            field_kind="breakout_dimension",
        )
        if metric_kind == "derived" and comparison_measure == ROW_COUNT_MEASURE:
            comparison_note = (
                "Derived metric sections do not keep record count as a paired comparison series unless the question is explicitly about volume."
            )
            comparison_measure = None
        selection = report_visual_registry.resolve_visual_selection(
            preferred_kind=block.recommended_visual,
            proposed_candidates=[
                *(block.curated_validated_visuals or block.visual_candidates),
                *block.advanced_validated_visuals,
            ],
            question=block.question_answered or draft.business_question,
            metric_kind=metric_kind,
            primary_measure=primary_measure,
            comparison_measure=comparison_measure,
            grouping_dimension=grouping_dimension,
            time_field=time_field,
            breakout_dimension=breakout_dimension,
            top_n=block.top_n,
        )
        quality_notes.extend(selection.validation_notes)
        if selection.status == "fallback":
            quality_notes.append(
                f"Block {index} switched to {selection.selected_kind} because the requested visual did not fit the section shape safely."
            )
        if metric_kind == "derived" and derived_metric is None:
            block_follow_up.append(
                _wait_time_follow_up(request)
                or f"Choose a supported derived metric for section {index}, or switch the section to a raw measure."
            )
        if metric_kind == "raw" and not primary_measure and request.candidate_measures:
            block_follow_up.append(f"Choose a usable primary measure for section {index}.")
        if block.question_answered.strip() == "":
            block_follow_up.append(f"What question should section {index} answer?")
        if block.top_n is not None and block.top_n <= 0:
            block_follow_up.append(f"Choose a positive top-N value for section {index}.")
        mismatch_reason = _question_metric_mismatch_reason(
            block.question_answered or draft.business_question,
            metric_kind=metric_kind,
            primary_measure=primary_measure,
        )
        unsupported_reason = _unsupported_question_reason(
            request,
            block.question_answered or draft.business_question,
        )
        if mismatch_reason:
            block_follow_up.append(f"{mismatch_reason} Choose a derived KPI or revise the question before confirmation.")
            quality_notes.append(mismatch_reason)
        if unsupported_reason:
            quality_notes.append(unsupported_reason)
        normalized_filters, filter_notes = _sanitize_derived_metric_filters(
            block.filters,
            derived_metric,
        )
        if metric_kind == "derived" and derived_metric is not None:
            quality_notes.append(
                f"Block {index} uses derived metric '{derived_metric.title}' ({derived_metric.formula_hint})."
            )
            quality_notes.extend(derived_metric.ambiguity_notes[:1])
        quality_notes.extend(filter_notes)
        quality_notes.extend(
            note
            for note in (measure_note, comparison_note, dimension_note, time_note, breakout_note)
            if note
        )
        follow_up_questions.extend(question for question in block_follow_up if question)
        validated.append(
            block.model_copy(
                update={
                    "block_id": block.block_id or f"block-{index}",
                    "title": block.title or (derived_metric.title if derived_metric is not None else f"Section {index}"),
                    "question_answered": block.question_answered or draft.business_question,
                    "metric_kind": metric_kind,
                    "metric_id": derived_metric.metric_id if derived_metric is not None else None,
                    "formula_hint": derived_metric.formula_hint if derived_metric is not None else None,
                    "unit": derived_metric.unit if derived_metric is not None else None,
                    "primary_measure": primary_measure,
                    "comparison_measure": None if comparison_measure == primary_measure else comparison_measure,
                    "grouping_dimension": grouping_dimension,
                    "time_field": time_field,
                    "breakout_dimension": breakout_dimension,
                    "filters": normalized_filters,
                    "recommended_visual": selection.selected_kind,
                    "visual_candidates": selection.curated_candidates,
                    "curated_validated_visuals": selection.curated_candidates,
                    "advanced_validated_visuals": selection.advanced_candidates,
                    "selection_reason": (
                        f"{block.selection_reason} Uses derived metric '{derived_metric.title}' from {', '.join(derived_metric.source_fields)}. {selection.reason}"
                        if derived_metric is not None
                        else f"{block.selection_reason} {selection.reason}".strip()
                    ),
                    "visual_validation_notes": selection.validation_notes,
                    "status": "blocked" if mismatch_reason or unsupported_reason else "draft" if not block_follow_up else "needs_input",
                }
            )
        )
    return validated, list(dict.fromkeys(follow_up_questions))[:6], list(dict.fromkeys(quality_notes))[:8]


def _validated_status(
    *,
    request: ReportContractPlannerRequest,
    draft: ReportContractDraftResult,
) -> tuple[str, list[str], list[str]]:
    questions = list(dict.fromkeys(draft.follow_up_questions))
    quality_notes = list(draft.quality_notes)
    status = draft.status
    derived_metric = _default_derived_metric(request)
    wait_time_follow_up = _wait_time_follow_up(request)

    if len(request.prompt.split()) < 7 and derived_metric is None and not _requires_non_count_metric(request.prompt):
        questions.append("What decision should this report support for the primary audience?")
    if not draft.primary_measure and request.candidate_measures and derived_metric is None:
        questions.append("Which measure should be the main headline metric?")
    if draft.analysis_type == "trend" and not draft.primary_time_field and request.candidate_time_fields:
        questions.append("Which time field should anchor the trend view?")
    if draft.analysis_type == "comparison" and not draft.primary_dimension and request.candidate_dimensions:
        questions.append("Which dimension should the comparison focus on?")
    if not (draft.blocks or _split_prompt_into_requests(request.prompt)):
        questions.append("What sections should this report contain?")
    if wait_time_follow_up and derived_metric is None:
        questions.append(wait_time_follow_up)

    if questions and status != "blocked":
        status = "needs_input"
    elif status != "blocked":
        status = "draft"

    if draft.recommended_archetype not in request.supported_archetypes:
        fallback = _default_archetype(draft.analysis_type, request.supported_archetypes)
        quality_notes.append(
            f"Replaced unsupported archetype '{draft.recommended_archetype}' with '{fallback}'."
        )
    if derived_metric is not None:
        quality_notes.append(
            f"Matched derived KPI '{derived_metric.title}' from the operator question."
        )
    return status, list(dict.fromkeys(questions))[:4], list(dict.fromkeys(quality_notes))[:6]


def build_report_contract(
    *,
    request: ReportContractPlannerRequest,
    draft: ReportContractDraftResult,
    suggested_questions: list[SuggestedReportQuestion] | None = None,
) -> ReportContract:
    supported_archetypes = request.supported_archetypes or _supported_archetypes_for_request(request)
    default_metric_kind, default_derived_metric, default_measure, default_comparison = _default_metric_bundle(request)
    default_dimension = _default_dimension(request)
    default_time_field = _default_time_field(request)
    recommended_archetype = draft.recommended_archetype or _default_archetype(draft.analysis_type, supported_archetypes)
    if recommended_archetype not in supported_archetypes:
        recommended_archetype = _default_archetype(draft.analysis_type, supported_archetypes)

    primary_metric_kind: MetricKind = draft.primary_metric_kind or default_metric_kind
    primary_derived_metric = (
        _find_derived_metric(draft.primary_metric_id, request)
        if draft.primary_metric_kind == "derived" or draft.primary_metric_id
        else default_derived_metric
    )
    if primary_derived_metric is not None:
        primary_metric_kind = "derived"

    validated_measure, measure_note = _resolve_selected_field(
        None if primary_metric_kind == "derived" else draft.primary_measure or default_measure,
        request.candidate_measures,
        request=request,
        field_kind="primary_measure",
        fallback=default_measure,
    )
    validated_comparison, comparison_note = _resolve_selected_field(
        draft.comparison_measure
        or (
            ROW_COUNT_MEASURE
            if primary_metric_kind == "derived" and ROW_COUNT_MEASURE in request.candidate_measures
            else default_comparison
        ),
        request.candidate_measures,
        request=request,
        field_kind="comparison_measure",
        fallback=default_comparison,
    )
    if validated_comparison and not _prompt_wants_secondary_measure(draft.business_question or request.prompt, validated_comparison):
        comparison_note = (
            f"Removed secondary comparison measure '{validated_comparison}' because the report question does not ask for a paired measure."
        )
        validated_comparison = None
    if validated_comparison == validated_measure:
        validated_comparison = None
    validated_dimension, dimension_note = _resolve_selected_field(
        draft.primary_dimension or default_dimension,
        request.candidate_dimensions,
        request=request,
        field_kind="primary_dimension",
        fallback=default_dimension,
    )
    report_wants_time = _prompt_wants_time_field(draft.business_question or request.prompt, draft.analysis_type)
    validated_time, time_note = _resolve_selected_field(
        draft.primary_time_field
        or (primary_derived_metric.time_field if primary_derived_metric is not None else None)
        or (default_time_field if report_wants_time else None),
        request.candidate_time_fields,
        request=request,
        field_kind="primary_time_field",
        fallback=primary_derived_metric.time_field if primary_derived_metric is not None else (default_time_field if report_wants_time else None),
    )
    if validated_time and primary_derived_metric is None and not report_wants_time:
        time_note = f"Removed time field '{validated_time}' because the report question is not time-oriented."
        validated_time = None
    validated_blocks, block_questions, block_quality_notes = _validated_blocks(
        request=request,
        draft=draft,
    )
    if primary_derived_metric is None:
        primary_derived_metric = next(
            (_find_derived_metric(block.metric_id, request) for block in validated_blocks if block.metric_id),
            None,
        )
        if primary_derived_metric is not None:
            primary_metric_kind = "derived"

    status, follow_up_questions, quality_notes = _validated_status(request=request, draft=draft)
    quality_notes.extend(
        note
        for note in (measure_note, comparison_note, dimension_note, time_note)
        if note
    )
    follow_up_questions.extend(block_questions)
    quality_notes.extend(block_quality_notes)
    if draft.primary_measure and not validated_measure and request.candidate_measures:
        status = "needs_input" if status != "blocked" else status
    if draft.primary_dimension and not validated_dimension and request.candidate_dimensions:
        status = "needs_input" if status != "blocked" else status
    if draft.primary_time_field and not validated_time and request.candidate_time_fields:
        status = "needs_input" if status != "blocked" else status
    if primary_metric_kind == "derived" and primary_derived_metric is None:
        status = "needs_input" if status != "blocked" else status

    primary_mismatch_reason = _question_metric_mismatch_reason(
        draft.business_question or request.prompt,
        metric_kind=primary_metric_kind,
        primary_measure=validated_measure,
    )
    if primary_mismatch_reason:
        status = "blocked"
        quality_notes.append(primary_mismatch_reason)
    unsupported_reason = _unsupported_question_reason(
        request,
        draft.business_question or request.prompt,
    )
    if unsupported_reason:
        status = "blocked"
        quality_notes.append(unsupported_reason)

    derived_decision_summary = (
        _default_decision_summary_for_metric(request, primary_derived_metric)
        if primary_derived_metric is not None
        else None
    )
    suggested_questions = list(suggested_questions or _suggested_questions_for_request(request))
    fallback_story_title = _default_story_title(request, recommended_archetype, primary_derived_metric)
    story_title = _clean_story_title(draft.story_title, fallback_story_title)
    what_i_heard = draft.what_i_heard or [
        (
            f'Interpreted "{request.prompt.strip()}" as {primary_derived_metric.title.lower()} using '
            f'{", ".join(primary_derived_metric.source_fields)}.'
            if primary_derived_metric is not None
            else request.prompt.strip()
        )
    ]
    what_will_be_built = draft.what_will_be_built or (
        [
            f"An overall {primary_derived_metric.title.lower()} KPI.",
            *(
                [f"A trend section anchored on {_field_label(validated_time)}."]
                if validated_time
                else []
            ),
            *(
                [f"A segmented comparison by {_field_label(validated_dimension)}."]
                if validated_dimension
                else []
            ),
        ]
        if primary_derived_metric is not None
        else [block.question_answered for block in validated_blocks[:3]]
    )

    domain_resolution_confidence = request.domain_resolution_confidence or "medium"

    return ReportContract(
        session_id=request.session_id,
        status=status,  # type: ignore[arg-type]
        raw_prompt=request.prompt,
        entity_name=request.entity_name,
        grain=request.grain,
        safe_fields=request.safe_fields,
        business_question=draft.business_question or _default_business_question(request.prompt),
        decision_summary=draft.decision_summary or derived_decision_summary or _default_decision_summary(request.prompt),
        story_title=story_title,
        audience=draft.audience,
        report_mode=draft.report_mode or _report_mode_from_prompt(draft.business_question or request.prompt),
        analysis_type=draft.analysis_type,
        recommended_archetype=recommended_archetype,
        primary_metric_kind=primary_metric_kind,
        primary_metric_id=primary_derived_metric.metric_id if primary_derived_metric is not None else None,
        primary_formula_hint=primary_derived_metric.formula_hint if primary_derived_metric is not None else None,
        primary_metric_unit=primary_derived_metric.unit if primary_derived_metric is not None else None,
        primary_measure=validated_measure,
        comparison_measure=validated_comparison,
        primary_dimension=validated_dimension,
        primary_time_field=validated_time,
        what_i_heard=what_i_heard,
        what_will_be_built=what_will_be_built,
        what_still_needs_your_answer=draft.what_still_needs_your_answer or follow_up_questions,
        suggested_questions=suggested_questions,
        analysis_blocks=validated_blocks,
        follow_up_questions=list(dict.fromkeys(follow_up_questions))[:6],
        follow_up_answers=request.follow_up_answers,
        caveats=list(dict.fromkeys(draft.caveats + request.residual_risk_summary[:2]))[:6],
        quality_notes=quality_notes,
        resolved_domain=request.resolved_domain,
        resolved_entity=request.resolved_entity,
        domain_resolution_summary=request.domain_resolution_summary,
        domain_resolution_confidence=domain_resolution_confidence,
        domain_resolution_reasons=list(request.domain_resolution_reasons),
        auto_lens_applied=request.auto_lens_applied,
    )


def build_report_intent(contract: ReportContract) -> ReportIntent:
    return ReportIntent(
        session_id=contract.session_id,
        status=contract.status,
        raw_prompt=contract.raw_prompt,
        operator_question=contract.business_question,
        decision_summary=contract.decision_summary or contract.business_question,
        story_title=contract.story_title,
        audience=contract.audience,
        report_mode=contract.report_mode,
        analysis_type=contract.analysis_type,
        what_i_heard=contract.what_i_heard,
        what_will_be_built=contract.what_will_be_built,
        what_still_needs_your_answer=contract.what_still_needs_your_answer or contract.follow_up_questions,
        suggested_questions=contract.suggested_questions,
        semantic_model_explainer=(
            (
                f"{contract.domain_resolution_summary} "
                if contract.domain_resolution_summary
                else ""
            )
            + "The semantic model is the system's structured reading of the cleaned working layer. "
            "It does not change the dataset. It limits Module 4 to safe measures, dimensions, and time fields."
        ),
        quality_notes=contract.quality_notes,
        resolved_domain=contract.resolved_domain,
        resolved_entity=contract.resolved_entity,
        domain_resolution_summary=contract.domain_resolution_summary,
        domain_resolution_confidence=contract.domain_resolution_confidence,
        domain_resolution_reasons=list(contract.domain_resolution_reasons),
        auto_lens_applied=contract.auto_lens_applied,
        strategy_provider=contract.strategy_provider,
        strategy_model=contract.strategy_model,
        strategy_input_tokens=contract.strategy_input_tokens,
        strategy_output_tokens=contract.strategy_output_tokens,
        strategy_total_tokens=contract.strategy_total_tokens,
        strategy_estimated_cost_usd=contract.strategy_estimated_cost_usd,
    )


def build_report_storyboard(contract: ReportContract) -> ReportStoryboard:
    blocks = list(contract.analysis_blocks)
    if not blocks:
        selection = report_visual_registry.resolve_visual_selection(
            preferred_kind=_recommended_visual_for_block(
                metric_kind=contract.primary_metric_kind,
                primary_measure=contract.primary_measure,
                comparison_measure=contract.comparison_measure,
                grouping_dimension=contract.primary_dimension,
                time_field=contract.primary_time_field,
                breakout_dimension=None,
                top_n=None,
                question=contract.business_question,
            ),
            proposed_candidates=None,
            metric_kind=contract.primary_metric_kind,
            primary_measure=contract.primary_measure,
            comparison_measure=contract.comparison_measure,
            grouping_dimension=contract.primary_dimension,
            time_field=contract.primary_time_field,
            breakout_dimension=None,
            top_n=None,
            question=contract.business_question,
        )
        blocks = [
            StoryboardBlock(
                block_id="contract-primary",
                title=contract.story_title or contract.primary_metric_id or contract.recommended_archetype or "Primary analysis",
                question_answered=contract.business_question,
                metric_kind=contract.primary_metric_kind,
                metric_id=contract.primary_metric_id,
                formula_hint=contract.primary_formula_hint,
                unit=contract.primary_metric_unit,
                primary_measure=contract.primary_measure or ROW_COUNT_MEASURE,
                comparison_measure=contract.comparison_measure,
                grouping_dimension=contract.primary_dimension,
                time_field=contract.primary_time_field,
                recommended_visual=selection.selected_kind,
                visual_candidates=selection.curated_candidates,
                curated_validated_visuals=selection.curated_candidates,
                advanced_validated_visuals=selection.advanced_candidates,
                selection_reason=f"Synthesized from the confirmed report contract fields for compatibility. {selection.reason}".strip(),
                visual_validation_notes=selection.validation_notes,
                status="confirmed" if contract.status == "confirmed" else "draft",
            )
        ]
    story_title = next(
        (block.title for block in blocks if block.metric_kind == "derived" and block.title),
        None,
    ) or contract.story_title or contract.recommended_archetype
    return ReportStoryboard(
        session_id=contract.session_id,
        status=contract.status,
        story_title=story_title,
        entity_name=contract.entity_name,
        grain=contract.grain,
        report_mode=contract.report_mode,
        blocks=blocks,
        follow_up_questions=contract.follow_up_questions,
        follow_up_answers=contract.follow_up_answers,
        caveats=contract.caveats,
        quality_notes=contract.quality_notes,
    )


def report_contract_to_intent_brief(contract: ReportContract):
    from app.models.contracts import IntentBrief

    return IntentBrief(
        session_id=contract.session_id,
        raw_prompt=contract.raw_prompt,
        audience=contract.audience,
        tone="concise" if contract.audience == "executive" else "neutral",
        analysis_type=contract.analysis_type,
        success_question=contract.business_question,
        constraints=[
            "Use the confirmed report contract as the source of truth.",
            *([f"Primary KPI: {contract.primary_metric_id}."] if contract.primary_metric_kind == "derived" and contract.primary_metric_id else []),
            *([f"Primary measure: {contract.primary_measure}."] if contract.primary_measure else []),
            *([f"Primary dimension: {contract.primary_dimension}."] if contract.primary_dimension else []),
            *([f"Primary time field: {contract.primary_time_field}."] if contract.primary_time_field else []),
            *(
                [f"Storyboard sections: {len(contract.analysis_blocks)}."]
                if contract.analysis_blocks
                else []
            ),
        ],
        follow_up_needed=contract.status == "needs_input",
        recommended_archetypes=[contract.recommended_archetype],
    )


def merge_report_contract_confirmation(
    contract: ReportContract,
    *,
    business_question: str | None = None,
    decision_summary: str | None = None,
    story_title: str | None = None,
    audience: ReportAudience | None = None,
    report_mode: ReportMode | None = None,
    analysis_type: AnalysisType | None = None,
    recommended_archetype: str | None = None,
    primary_metric_kind: MetricKind | None = None,
    primary_metric_id: str | None = None,
    primary_formula_hint: str | None = None,
    primary_metric_unit: str | None = None,
    primary_measure: str | None = None,
    comparison_measure: str | None = None,
    primary_dimension: str | None = None,
    primary_time_field: str | None = None,
    analysis_blocks: list[StoryboardBlock] | None = None,
    follow_up_answers: dict[str, str] | None = None,
    caveats: list[str] | None = None,
) -> ReportContract:
    merged_answers = dict(contract.follow_up_answers)
    if follow_up_answers:
        merged_answers.update({key: value for key, value in follow_up_answers.items() if value.strip()})
    return contract.model_copy(
        update={
            "business_question": business_question or contract.business_question,
            "decision_summary": decision_summary or contract.decision_summary or contract.business_question,
            "story_title": story_title if story_title is not None else contract.story_title,
            "audience": audience or contract.audience,
            "report_mode": report_mode or contract.report_mode,
            "analysis_type": analysis_type or contract.analysis_type,
            "recommended_archetype": recommended_archetype or contract.recommended_archetype,
            "primary_metric_kind": primary_metric_kind or contract.primary_metric_kind,
            "primary_metric_id": primary_metric_id if primary_metric_id is not None else contract.primary_metric_id,
            "primary_formula_hint": primary_formula_hint if primary_formula_hint is not None else contract.primary_formula_hint,
            "primary_metric_unit": primary_metric_unit if primary_metric_unit is not None else contract.primary_metric_unit,
            "primary_measure": primary_measure if primary_measure is not None else contract.primary_measure,
            "comparison_measure": comparison_measure if comparison_measure is not None else contract.comparison_measure,
            "primary_dimension": primary_dimension if primary_dimension is not None else contract.primary_dimension,
            "primary_time_field": primary_time_field if primary_time_field is not None else contract.primary_time_field,
            "analysis_blocks": analysis_blocks if analysis_blocks is not None else contract.analysis_blocks,
            "follow_up_answers": merged_answers,
            "caveats": caveats if caveats is not None else contract.caveats,
        }
    )


def validate_confirmed_report_contract(
    contract: ReportContract,
    *,
    request: ReportContractPlannerRequest,
) -> ReportContract:
    validated_blocks, block_questions, block_quality_notes = _validated_blocks(
        request=request,
        draft=ReportContractDraftResult(
            status=contract.status,
            business_question=contract.business_question,
            decision_summary=contract.decision_summary or contract.business_question,
            audience=contract.audience,
            analysis_type=contract.analysis_type,
            recommended_archetype=contract.recommended_archetype,
            primary_metric_kind=contract.primary_metric_kind,
            primary_metric_id=contract.primary_metric_id,
            primary_formula_hint=contract.primary_formula_hint,
            primary_metric_unit=contract.primary_metric_unit,
            primary_measure=contract.primary_measure,
            comparison_measure=contract.comparison_measure,
            primary_dimension=contract.primary_dimension,
            primary_time_field=contract.primary_time_field,
            what_i_heard=contract.what_i_heard,
            what_will_be_built=contract.what_will_be_built,
            what_still_needs_your_answer=contract.what_still_needs_your_answer,
            blocks=contract.analysis_blocks,
            follow_up_questions=contract.follow_up_questions,
            caveats=contract.caveats,
            quality_notes=contract.quality_notes,
        ),
    )
    primary_measure, measure_note = _resolve_selected_field(
        contract.primary_measure,
        request.candidate_measures,
        request=request,
        field_kind="primary_measure",
        fallback=_default_measure(request)[0],
    )
    comparison_measure, comparison_note = _resolve_selected_field(
        contract.comparison_measure,
        request.candidate_measures,
        request=request,
        field_kind="comparison_measure",
        fallback=_default_measure(request)[1],
    )
    primary_dimension, dimension_note = _resolve_selected_field(
        contract.primary_dimension,
        request.candidate_dimensions,
        request=request,
        field_kind="primary_dimension",
    )
    primary_time_field, time_note = _resolve_selected_field(
        contract.primary_time_field,
        request.candidate_time_fields,
        request=request,
        field_kind="primary_time_field",
    )

    supported_archetypes = request.supported_archetypes or _supported_archetypes_for_request(request)
    recommended_archetype = contract.recommended_archetype
    if recommended_archetype not in supported_archetypes:
        raise ValueError(
            f"'{recommended_archetype}' is not supported by the current working-layer shape. "
            f"Supported archetypes: {', '.join(supported_archetypes)}"
        )

    if not contract.business_question.strip():
        raise ValueError("Report contract confirmation requires a non-empty business question.")
    if block_questions:
        raise ValueError("Answer the remaining storyboard follow-up questions before confirming the report.")
    primary_derived_metric = next(
        (_find_derived_metric(block.metric_id, request) for block in validated_blocks if block.metric_id),
        _find_derived_metric(contract.primary_metric_id, request) if contract.primary_metric_id else None,
    )
    primary_metric_kind: MetricKind = "derived" if primary_derived_metric is not None else "raw"
    mismatch_reason = _question_metric_mismatch_reason(
        contract.business_question,
        metric_kind=primary_metric_kind,
        primary_measure=primary_measure,
    )
    if mismatch_reason:
        raise ValueError(f"{mismatch_reason} Confirm a derived KPI or revise the question before generating the report.")
    unsupported_reason = _unsupported_question_reason(request, contract.business_question)
    if unsupported_reason:
        raise ValueError(f"{unsupported_reason} Load longitudinal revisit history or revise the question before generating the report.")

    return contract.model_copy(
        update={
            "status": "confirmed",
            "story_title": _clean_story_title(
                contract.story_title,
                _default_story_title(request, contract.recommended_archetype, primary_derived_metric),
            ),
            "primary_metric_kind": primary_metric_kind,
            "primary_metric_id": primary_derived_metric.metric_id if primary_derived_metric is not None else None,
            "primary_formula_hint": primary_derived_metric.formula_hint if primary_derived_metric is not None else None,
            "primary_metric_unit": primary_derived_metric.unit if primary_derived_metric is not None else None,
            "primary_measure": primary_measure,
            "comparison_measure": None if comparison_measure == primary_measure else comparison_measure,
            "primary_dimension": primary_dimension,
            "primary_time_field": primary_time_field,
            "analysis_blocks": [
                block.model_copy(update={"status": "confirmed"}) for block in validated_blocks
            ],
            "what_still_needs_your_answer": [],
            "follow_up_questions": [],
            "quality_notes": list(
                dict.fromkeys(
                    [
                        *contract.quality_notes,
                        *block_quality_notes,
                        *[
                            note
                            for note in (measure_note, comparison_note, dimension_note, time_note)
                            if note
                        ],
                    ]
                )
            )[:8],
        }
    )


def _build_prompt(request: ReportContractPlannerRequest) -> tuple[str, str]:
    default_metric_kind, default_derived_metric, default_measure, default_comparison = _default_metric_bundle(request)
    default_dimension = _default_dimension(request)
    default_time_field = _default_time_field(request)
    opportunity_summary: list[str] = []
    if request.derived_metrics:
        opportunity_summary.extend(
            [
                f"Derived KPI available: {metric.metric_id} -> {metric.title} ({metric.formula_hint})."
                for metric in request.derived_metrics[:6]
            ]
        )
    if request.candidate_dimensions:
        opportunity_summary.append(
            "Best grouping candidates: " + ", ".join(request.candidate_dimensions[:8]) + "."
        )
    if request.candidate_time_fields:
        opportunity_summary.append(
            "Time fields available for trend coverage: " + ", ".join(request.candidate_time_fields[:4]) + "."
        )
    if request.candidate_measures:
        opportunity_summary.append(
            "Raw measures available: " + ", ".join(request.candidate_measures[:8]) + "."
        )
    system_prompt = (
        f"You are drafting a report contract for a local-first report builder. Prompt kit version: {MODULE3_CONTRACT_PROMPT_VERSION}.\n"
        "Return only JSON that matches the schema.\n"
        "Use only exact field ids from the provided candidate catalogs.\n"
        "Never return human-readable labels when an id is required.\n"
        "Draft a concise but high-value report definition that a user can immediately confirm into Module 4.\n"
        "Choose report_mode explicitly. Executive should stay decision-grade and concise, operational should surface bottlenecks and intervention detail, and analyst should keep denser evidence and hypotheses.\n"
        "Prefer a derived KPI when the operator asks an operational or analytical question that maps to a supported formula.\n"
        "Choose the strongest primary metric intent before choosing supporting sections.\n"
        "Decompose compound asks into multiple storyboard blocks when needed, but keep the report focused.\n"
        "Prefer the most decision-relevant sections first, not generic leadership filler.\n"
        "Use semantic-object context, field synonyms, governed KPI definitions, NLQ exemplars, and ambiguity rules to improve grounding when available.\n"
        "Respect PHI and sensitivity notes when selecting evidence fields, dimensions, or follow-up prompts.\n"
        "If the prompt is underspecified, return 'needs_input' with focused follow-up questions.\n"
        "If the ask cannot be answered safely from the provided fields and derived KPIs, return 'blocked'.\n"
        "If a field is not needed, return null for that field."
    )
    user_prompt = json.dumps(
        {
            "prompt_kit_version": MODULE3_CONTRACT_PROMPT_VERSION,
            "session_id": request.session_id,
            "dataset_name": request.dataset_name,
            "preferred_domain": request.preferred_domain,
            "resolved_domain": request.resolved_domain,
            "resolved_entity": request.resolved_entity,
            "domain_resolution_summary": request.domain_resolution_summary,
            "domain_resolution_confidence": request.domain_resolution_confidence,
            "extract_family": request.extract_family,
            "row_meaning": request.row_meaning,
            "entity_name": request.entity_name,
            "grain": request.grain,
            "working_layer_summary": request.working_layer_summary[:6],
            "residual_risk_summary": request.residual_risk_summary[:4],
            "opportunity_summary": opportunity_summary[:8],
            "safe_fields": request.safe_fields,
            "restricted_fields": request.restricted_fields[:12],
            "protected_fields": request.protected_fields[:12],
            "candidate_measures": request.candidate_measures,
            "candidate_measure_catalog": [
                {
                    "id": field_name,
                    "label": _field_label(field_name),
                    "aliases": _field_aliases_for_request(request, field_name),
                }
                for field_name in request.candidate_measures
            ],
            "candidate_dimensions": request.candidate_dimensions,
            "candidate_dimension_catalog": [
                {
                    "id": field_name,
                    "label": _field_label(field_name),
                    "aliases": _field_aliases_for_request(request, field_name),
                }
                for field_name in request.candidate_dimensions
            ],
            "candidate_time_fields": request.candidate_time_fields,
            "candidate_time_catalog": [
                {
                    "id": field_name,
                    "label": _field_label(field_name),
                    "aliases": _field_aliases_for_request(request, field_name),
                }
                for field_name in request.candidate_time_fields
            ],
            "kpi_candidates": [candidate.model_dump(mode="json") for candidate in request.kpi_candidates[:8]],
            "semantic_objects": [item.model_dump(mode="json") for item in request.semantic_objects[:10]],
            "governed_kpis": [item.model_dump(mode="json") for item in request.governed_kpis[:12]],
            "field_synonyms": {key: value[:8] for key, value in list(request.field_synonyms.items())[:20]},
            "phi_policies": request.phi_policies,
            "ambiguity_rules": request.ambiguity_rules[:10],
            "nlq_examples": [item.model_dump(mode="json") for item in request.nlq_examples[:12]],
            "derived_metric_catalog": [
                {
                    "metric_id": metric.metric_id,
                    "title": metric.title,
                    "description": metric.description,
                    "formula_kind": metric.formula_kind,
                    "formula_hint": metric.formula_hint,
                    "source_fields": metric.source_fields,
                    "source_field_map": metric.source_field_map,
                    "time_field": metric.time_field,
                    "question_aliases": metric.question_aliases[:8],
                    "confidence": metric.confidence,
                    "unit": metric.unit,
                    "aggregation": metric.aggregation,
                    "ambiguity_notes": metric.ambiguity_notes[:3],
                }
                for metric in request.derived_metrics[:8]
            ],
            "supported_archetypes": request.supported_archetypes,
            "allowed_visual_registry": report_visual_registry.available_visual_kinds(),
            "prompt": request.prompt,
            "follow_up_answers": request.follow_up_answers,
            "recommended_defaults": {
                "primary_metric_kind": default_metric_kind,
                "primary_metric_id": default_derived_metric.metric_id if default_derived_metric is not None else None,
                "primary_formula_hint": default_derived_metric.formula_hint if default_derived_metric is not None else None,
                "primary_metric_unit": default_derived_metric.unit if default_derived_metric is not None else None,
                "primary_measure": default_measure,
                "comparison_measure": default_comparison,
                "primary_dimension": default_dimension,
                "primary_time_field": default_time_field,
            },
              "response_rules": [
                  "Use only exact ids from the candidate catalogs.",
                  f"Use '{ROW_COUNT_MEASURE}' for row-count or encounter-volume analysis.",
                  "When a derived metric answers the question better than a raw field, set primary_metric_kind='derived' and return the metric_id.",
                  "Return story_title as a short report title, not a paragraph, caveat, or failure explanation.",
                  "Return report_mode explicitly as executive, operational, or analyst.",
                  "Return report_objective as one sentence that explains what the report should help the user decide or understand.",
                  "Return primary_metric_intent as one sentence that states why the chosen KPI is the hero answer.",
                  "Return section_priority_hints as 2-5 short strings explaining the intended ordering or section emphasis.",
                  "Choose one recommended archetype from supported_archetypes.",
                  "Create one storyboard block per distinct report ask when the prompt contains multiple asks.",
                  "Choose recommended_visual and visual_candidates only from allowed_visual_registry.",
                  "Return one primary visual plus a broader validated shortlist in visual_candidates for each block.",
                  "Use a matrix-style visual when the user asks for a nested breakdown such as 'top dispositions within each complaint'.",
                  "Do not let a non-count question collapse to row count as the main answer.",
                  "Prefer the fewest sections needed to answer the question well for the chosen report_mode.",
                  "Only ask follow-up questions that materially improve the report contract.",
                  "Keep caveats and quality notes short.",
              ],
              "output_schema": {
                  "status": "draft|needs_input|blocked",
                  "business_question": "string",
                  "decision_summary": "string",
                  "story_title": "string",
                  "audience": "executive|operator|analyst|general",
                  "report_mode": "executive|operational|analyst",
                  "analysis_type": "summary|trend|comparison|diagnostic|monitoring",
                  "report_objective": "string",
                  "primary_metric_intent": "string",
                  "section_priority_hints": ["string"],
                  "recommended_archetype": "string",
                  "primary_metric_kind": "raw|derived",
                  "primary_metric_id": "string|null",
                  "primary_formula_hint": "string|null",
                  "primary_metric_unit": "string|null",
                "primary_measure": "string|null",
                "comparison_measure": "string|null",
                "primary_dimension": "string|null",
                "primary_time_field": "string|null",
                "what_i_heard": ["string"],
                "what_will_be_built": ["string"],
                "what_still_needs_your_answer": ["string"],
                "blocks": [
                    {
                        "block_id": "string",
                        "title": "string",
                        "question_answered": "string",
                        "metric_kind": "raw|derived",
                        "metric_id": "string|null",
                        "formula_hint": "string|null",
                        "unit": "string|null",
                        "primary_measure": "string|null",
                        "comparison_measure": "string|null",
                        "grouping_dimension": "string|null",
                        "time_field": "string|null",
                        "breakout_dimension": "string|null",
                        "top_n": "integer|null",
                        "recommended_visual": "string",
                        "visual_candidates": [{"kind": "string", "reason": "string", "confidence": "low|medium|high"}],
                        "selection_reason": "string",
                        "status": "draft|needs_input|blocked",
                    }
                ],
                "follow_up_questions": ["string"],
                "caveats": ["string"],
                "quality_notes": ["string"],
            },
        },
        separators=(",", ":"),
    )
    return system_prompt, user_prompt


def _compact_prompt_entry(payload: dict[str, object], keys: tuple[str, ...]) -> dict[str, object]:
    return {key: payload[key] for key in keys if key in payload}


def _compact_field_catalog(
    request: ReportContractPlannerRequest,
    field_names: list[str],
    *,
    limit: int,
) -> list[dict[str, object]]:
    return [
        {
            "id": field_name,
            "aliases": _field_aliases_for_request(request, field_name)[:4],
        }
        for field_name in field_names[:limit]
    ]


def _compact_metric_catalog(
    request: ReportContractPlannerRequest,
    *,
    limit: int,
) -> list[dict[str, object]]:
    return [
        {
            "metric_id": metric.metric_id,
            "title": metric.title,
            "formula_hint": metric.formula_hint,
            "source_fields": metric.source_fields[:4],
            "unit": metric.unit,
            "aggregation": metric.aggregation,
            "question_aliases": metric.question_aliases[:4],
        }
        for metric in request.derived_metrics[:limit]
    ]


def _compact_model_dump_list(
    items: list[StrictModel],
    *,
    limit: int,
    keys: tuple[str, ...],
) -> list[dict[str, object]]:
    return [
        _compact_prompt_entry(item.model_dump(mode="json"), keys)
        for item in items[:limit]
    ]


def _ollama_example_visuals() -> list[str]:
    available = report_visual_registry.available_visual_kinds()
    preferred = [kind for kind in ("scorecard", "line_chart", "horizontal_bar") if kind in available]
    if preferred:
        return preferred
    return available[:3]


def _tight_ollama_focus_guidance(request: ReportContractPlannerRequest) -> list[str]:
    if _is_payer_balance_denial_prompt(request.prompt):
        return [
            "This is a payer balance and denial question.",
            "Prefer bal_amt as the primary raw measure when available.",
            "Prefer plan_name, insurance_type, payor, claim_status, or denial_flag as payer-facing dimensions.",
            "Do not use record_count as the primary KPI for this question.",
        ]
    if _is_patient_segment_wait_prompt(request.prompt):
        return [
            "This is a patient-segment wait-time question.",
            "Prefer avg_time_to_provider when available, otherwise use the strongest wait-duration measure.",
            "Prefer patient-facing segment dimensions such as insurance, language, arrival mode, sex, or age band.",
            "Do not drift into payer balance, charge, complaint-volume, or length-of-stay questions.",
        ]
    return []


def _expand_ollama_contract_draft(
    request: ReportContractPlannerRequest,
    compact: OllamaReportContractDraftResult,
) -> ReportContractDraftResult:
    derived_metric = (
        _find_derived_metric(compact.primary_metric_id, request)
        if compact.primary_metric_kind == "derived" or compact.primary_metric_id
        else None
    )
    recommended_archetype = compact.recommended_archetype or _default_archetype(
        compact.analysis_type,
        request.supported_archetypes or _supported_archetypes_for_request(request),
    )
    decision_summary = (
        compact.decision_summary
        or (
            _default_decision_summary_for_metric(request, derived_metric)
            if derived_metric is not None
            else _default_decision_summary(request.prompt)
        )
    )
    story_title = compact.story_title or _default_story_title(request, recommended_archetype, derived_metric)
    return ReportContractDraftResult(
        status=compact.status,
        business_question=compact.business_question,
        decision_summary=decision_summary,
        story_title=story_title,
        audience=compact.audience,
        report_mode=compact.report_mode,
        analysis_type=compact.analysis_type,
        report_objective="Summarize the strongest grounded answer this dataset can support for the question.",
        primary_metric_intent=(
            f"Lead with {derived_metric.title.lower()} because it best answers the operator question."
            if derived_metric is not None
            else "Lead with the strongest validated raw metric for the question."
        ),
        section_priority_hints=[
            "Lead with the strongest question-matched KPI first.",
            "Add only the supporting sections that sharpen the decision.",
        ],
        recommended_archetype=recommended_archetype,
        primary_metric_kind=compact.primary_metric_kind,
        primary_metric_id=derived_metric.metric_id if derived_metric is not None else compact.primary_metric_id,
        primary_formula_hint=derived_metric.formula_hint if derived_metric is not None else None,
        primary_metric_unit=derived_metric.unit if derived_metric is not None else None,
        primary_measure=compact.primary_measure,
        primary_dimension=compact.primary_dimension,
        primary_time_field=compact.primary_time_field,
        what_i_heard=compact.what_i_heard,
        what_will_be_built=compact.what_will_be_built,
        blocks=[],
        follow_up_questions=compact.follow_up_questions,
        caveats=compact.caveats,
        quality_notes=compact.quality_notes,
    )


def _expand_ollama_suggestion_batch(
    request: ReportContractPlannerRequest,
    compact: OllamaReportSuggestionBatchResult,
    *,
    desired_count: int,
    excluded_questions: list[str] | None,
) -> ReportSuggestionBatchResult:
    batch = ReportSuggestionBatchResult(
        status=compact.status,
        notes=compact.notes,
        suggestions=[
            SuggestedReportQuestion(
                question=item.question,
                why_it_matters=item.why_it_matters,
                primary_metric_kind=item.primary_metric_kind,
                primary_metric_id=item.primary_metric_id,
                primary_measure=item.primary_measure,
                evidence_fields=item.evidence_fields,
                evidence_metric_id=item.primary_metric_id if item.primary_metric_kind == "derived" else None,
                grounding_confidence="high" if item.evidence_fields else "medium",
                uses_derived_metric=item.primary_metric_kind == "derived",
                suggested_visual_families=item.suggested_visual_families,
                reportability_score=0.72,
                default_decision_summary=item.default_decision_summary or _default_decision_summary(item.question),
                default_story_title=item.default_story_title or _default_story_title(
                    request,
                    _default_archetype(item.default_analysis_type, request.supported_archetypes or _supported_archetypes_for_request(request)),
                    _find_derived_metric(item.primary_metric_id, request) if item.primary_metric_kind == "derived" else None,
                ),
                default_analysis_type=item.default_analysis_type,
                default_report_mode=item.default_report_mode,
            )
            for item in compact.suggestions
        ],
    )
    return _validated_suggestion_batch(
        request,
        batch,
        excluded_questions=excluded_questions,
        desired_count=desired_count,
    )


def _build_ollama_contract_prompt(request: ReportContractPlannerRequest) -> tuple[str, str]:
    default_metric_kind, default_derived_metric, default_measure, default_comparison = _default_metric_bundle(request)
    default_dimension = _default_dimension(request)
    default_time_field = _default_time_field(request)
    analysis_type = _analysis_type_from_prompt(request.prompt)
    supported_archetypes = request.supported_archetypes or _supported_archetypes_for_request(request)
    recommended_archetype = _default_archetype(analysis_type, supported_archetypes)
    decision_summary = (
        _default_decision_summary_for_metric(request, default_derived_metric)
        if default_derived_metric is not None
        else _default_decision_summary(request.prompt)
    )
    example_visuals = _ollama_example_visuals()
    example_primary_visual = example_visuals[0] if example_visuals else "scorecard"
    example_response = {
        "status": "draft",
        "business_question": _default_business_question(request.prompt),
        "decision_summary": decision_summary,
        "story_title": _default_story_title(request, recommended_archetype, default_derived_metric),
        "audience": _audience_from_prompt(request.prompt),
        "report_mode": _report_mode_from_prompt(request.prompt),
        "analysis_type": analysis_type,
        "recommended_archetype": recommended_archetype,
        "primary_metric_kind": default_metric_kind,
        "primary_metric_id": default_derived_metric.metric_id if default_derived_metric is not None else None,
        "primary_measure": default_measure,
        "primary_dimension": default_dimension,
        "primary_time_field": default_time_field,
        "what_i_heard": [_default_business_question(request.prompt)],
        "what_will_be_built": ["A focused report contract with one primary KPI and the minimum supporting sections."],
        "follow_up_questions": [],
        "caveats": [],
        "quality_notes": ["Use only exact ids from the allowed field and metric lists."],
    }
    system_prompt = (
        f"You are drafting a Module 3 report contract on a local Ollama runtime. Prompt kit version: {MODULE3_OLLAMA_CONTRACT_PROMPT_VERSION}.\n"
        "Return JSON only.\n"
        "Stay inside the allowed ids.\n"
        "Use null instead of guessing.\n"
        "Return the minimum contract fields needed for the deterministic planner to finish the storyboard.\n"
        "Prefer one strong primary KPI and the fewest supporting cues needed.\n"
        "If the ask is underspecified, return needs_input.\n"
        "If the ask is unsupported by the allowed fields and metrics, return blocked."
    )
    user_prompt = json.dumps(
        {
            "prompt_kit_version": MODULE3_OLLAMA_CONTRACT_PROMPT_VERSION,
            "task": "Draft a focused, mapping-ready report contract.",
            "prompt": request.prompt,
            "dataset": {
                "name": request.dataset_name,
                "resolved_domain": request.resolved_domain,
                "resolved_entity": request.resolved_entity,
                "row_meaning": request.row_meaning,
                "grain": request.grain,
            },
            "working_layer_summary": request.working_layer_summary[:3],
            "residual_risk_summary": request.residual_risk_summary[:3],
            "allowed_fields": {
                "measures": _compact_field_catalog(request, request.candidate_measures, limit=8),
                "dimensions": _compact_field_catalog(request, request.candidate_dimensions, limit=8),
                "time_fields": _compact_field_catalog(request, request.candidate_time_fields, limit=4),
            },
            "derived_metrics": _compact_metric_catalog(request, limit=6),
            "semantic_hints": {
                "governed_kpis": _compact_model_dump_list(
                    request.governed_kpis,
                    limit=6,
                    keys=("metric_id", "title", "business_definition", "question_aliases"),
                ),
                "semantic_objects": _compact_model_dump_list(
                    request.semantic_objects,
                    limit=4,
                    keys=("object_id", "title", "description", "field_ids"),
                ),
                "nlq_examples": _compact_model_dump_list(
                    request.nlq_examples,
                    limit=4,
                    keys=("question", "resolved_metric_id", "resolved_fields"),
                ),
            },
            "recommended_defaults": {
                "primary_metric_kind": default_metric_kind,
                "primary_metric_id": default_derived_metric.metric_id if default_derived_metric is not None else None,
                "primary_measure": default_measure,
                "primary_dimension": default_dimension,
                "primary_time_field": default_time_field,
                "recommended_archetype": recommended_archetype,
            },
            "focus_guidance": _tight_ollama_focus_guidance(request),
            "response_rules": [
                "Only use ids that appear in allowed_fields or derived_metrics.",
                f"Use '{ROW_COUNT_MEASURE}' only for explicit count or volume questions.",
                "Do not invent labels, sections, or business concepts outside the packet.",
                "Keep what_i_heard and what_will_be_built to one or two short lines each.",
                "Keep follow-up questions short and only ask them when the contract would materially improve.",
            ],
            "example_response": example_response,
        },
        separators=(",", ":"),
    )
    return system_prompt, user_prompt


def _build_ollama_suggestion_prompt(
    request: ReportContractPlannerRequest,
    *,
    desired_count: int,
    excluded_questions: list[str] | None = None,
    model_name: str | None = None,
) -> tuple[str, str]:
    excluded_questions = [item for item in (excluded_questions or []) if item.strip()]
    qwen14_profile = _module3_ollama_is_qwen14(model_name)
    effective_desired_count = _module3_ollama_effective_suggestion_count(desired_count, model_name)
    example_visuals = _ollama_example_visuals()
    example_response = {
        "suggestions": [
            {
                "question": _default_business_question(request.prompt),
                "why_it_matters": "This is grounded in the allowed metric and field packet.",
                "primary_metric_kind": "derived" if request.derived_metrics else "raw",
                "primary_metric_id": request.derived_metrics[0].metric_id if request.derived_metrics else None,
                "primary_measure": request.candidate_measures[0] if request.candidate_measures else None,
                "evidence_fields": request.safe_fields[:3],
                "suggested_visual_families": example_visuals[:2],
                "default_decision_summary": _default_decision_summary(request.prompt),
                "default_story_title": _default_story_title(
                    request,
                    _default_archetype(_analysis_type_from_prompt(request.prompt), request.supported_archetypes or _supported_archetypes_for_request(request)),
                    request.derived_metrics[0] if request.derived_metrics else None,
                ),
                "default_analysis_type": _analysis_type_from_prompt(request.prompt),
                "default_report_mode": _report_mode_from_prompt(request.prompt),
            }
        ],
        "notes": ["Use only exact ids from the packet."],
    }
    system_prompt = (
        f"You are generating Module 3 report suggestions on a local Ollama runtime. Prompt kit version: {MODULE3_OLLAMA_SUGGESTION_PROMPT_VERSION}.\n"
        "Return JSON only.\n"
        "Use only exact ids from the allowed fields and derived metrics.\n"
        "Keep suggestions diverse, but never invent unsupported concepts.\n"
        "Prefer concise, mapping-ready questions over broad brainstorming.\n"
        f"Return exactly {effective_desired_count} strong suggestions unless the packet safely supports fewer."
    )
    user_prompt = json.dumps(
        {
            "prompt_kit_version": MODULE3_OLLAMA_SUGGESTION_PROMPT_VERSION,
            "task": "Generate focused report suggestions that can map directly into Define the report.",
            "dataset": {
                "name": request.dataset_name,
                "resolved_domain": request.resolved_domain,
                "resolved_entity": request.resolved_entity,
                "row_meaning": request.row_meaning,
                "grain": request.grain,
            },
            "allowed_fields": {
                "safe_fields": request.safe_fields[: (8 if qwen14_profile else 12)],
                "measures": _compact_field_catalog(request, request.candidate_measures, limit=(6 if qwen14_profile else 8)),
                "dimensions": _compact_field_catalog(request, request.candidate_dimensions, limit=(6 if qwen14_profile else 8)),
                "time_fields": _compact_field_catalog(request, request.candidate_time_fields, limit=(3 if qwen14_profile else 4)),
            },
            "derived_metrics": _compact_metric_catalog(request, limit=(4 if qwen14_profile else 6)),
            "semantic_hints": {
                "governed_kpis": _compact_model_dump_list(
                    request.governed_kpis,
                    limit=(4 if qwen14_profile else 6),
                    keys=("metric_id", "title", "business_definition", "question_aliases"),
                ),
                "nlq_examples": _compact_model_dump_list(
                    request.nlq_examples,
                    limit=(3 if qwen14_profile else 4),
                    keys=("question", "resolved_metric_id", "resolved_fields"),
                ),
                "ambiguity_rules": request.ambiguity_rules[: (4 if qwen14_profile else 6)],
            },
            "visual_library": example_visuals if qwen14_profile else report_visual_registry.available_visual_kinds(),
            "excluded_questions": excluded_questions[: (6 if qwen14_profile else 8)],
            "desired_count": effective_desired_count,
            "focus_guidance": _tight_ollama_focus_guidance(request),
            "response_rules": [
                "Each suggestion must include a grounded question, why_it_matters, the primary metric choice, and a visual family.",
                "Do not use row count as the hero answer for a non-count question.",
                "Use evidence_fields only from safe_fields.",
                f"Return exactly {effective_desired_count} strong suggestions unless the packet safely supports fewer.",
            ],
            "example_response": example_response,
        },
        separators=(",", ":"),
    )
    return system_prompt, user_prompt


class OpenAIReportContractPlanner:
    provider_name = "openai"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model_name: str | None = None,
        ollama_base_url: str | None = None,
        ollama_model: str | None = None,
        allow_ollama_failover: bool | None = None,
    ) -> None:
        self.api_key = api_key or _env("OPENAI_API_KEY")
        self.model_name = model_name or _module3_openai_model()
        self.timeout_seconds = _float_env("MODULE3_LLM_TIMEOUT_SECONDS", 180.0)
        self.max_attempts = max(1, _int_env("MODULE3_OPENAI_RETRY_ATTEMPTS", 3))
        self.ollama_base_url = (ollama_base_url or _module3_ollama_base_url()).rstrip("/")
        self.ollama_model = ollama_model or _module3_ollama_model()
        self.allow_ollama_failover = (
            _module3_allow_ollama_fallback() if allow_ollama_failover is None else bool(allow_ollama_failover)
        )
        self.runtime_retry_attempts = 0
        self.preferred_provider = self.provider_name
        self.preferred_model = self.model_name
        self.effective_provider = self.provider_name
        self.effective_model = self.model_name
        self.fallback_reason = None
        self.retry_hint = None
        if not self.api_key or not self.model_name:
            raise ValueError(
                "Module 3 report-contract planner requires OPENAI_API_KEY when MODULE3_LLM_PROVIDER=openai."
            )

    def _request_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _record_effective_runtime(
        self,
        *,
        provider: str,
        model: str,
        fallback_reason: str | None = None,
        retry_hint: str | None = None,
        retry_attempts: int | None = None,
    ) -> None:
        setattr(self, "effective_provider", provider)
        setattr(self, "effective_model", model)
        setattr(self, "fallback_reason", fallback_reason)
        setattr(self, "retry_hint", retry_hint)
        if retry_attempts is not None:
            setattr(self, "runtime_retry_attempts", retry_attempts)

    def _transient_runtime_error(
        self,
        message: str,
        *,
        fallback_reason: str | None = None,
        retry_hint: str | None = None,
        retry_attempts: int,
        detail: list[str] | None = None,
    ) -> ReportContractPlannerRuntimeError:
        return ReportContractPlannerRuntimeError(
            message,
            retry_hint=retry_hint,
            preferred_provider=getattr(self, "preferred_provider", self.provider_name),
            preferred_model=getattr(self, "preferred_model", self.model_name),
            effective_provider=getattr(self, "effective_provider", self.provider_name),
            effective_model=getattr(self, "effective_model", self.model_name),
            fallback_reason=fallback_reason,
            retry_attempts=retry_attempts,
            detail=detail,
            transient=True,
        )

    def _attempt_ollama_failover(
        self,
        request: ReportContractPlannerRequest,
        *,
        retry_attempts: int,
        openai_issue: str,
        openai_retry_hint: str,
    ) -> ReportContractDraftResult:
        preferred_provider = getattr(self, "preferred_provider", self.provider_name)
        preferred_model = getattr(self, "preferred_model", self.model_name)
        prior_fallback_reason = getattr(self, "fallback_reason", None)
        if not self.allow_ollama_failover:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts. Ollama fallback was not confirmed for this launch.",
            )
            self._record_effective_runtime(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=openai_retry_hint,
                retry_attempts=retry_attempts,
            )
            raise self._transient_runtime_error(
                "OpenAI had a temporary outage while drafting the report contract, and Ollama fallback is disabled for this launch.",
                fallback_reason=combined_reason,
                retry_hint=openai_retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    openai_issue,
                    "Ollama fallback was not confirmed for Module 3 in this launch.",
                ],
            )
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
            self._record_effective_runtime(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
            )
            raise self._transient_runtime_error(
                "OpenAI had a temporary outage while drafting the report contract, and the Ollama backup path was not available.",
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    probe.message or "Ollama backup is unavailable.",
                ],
            )

        try:
            fallback_planner = OllamaReportContractPlanner(
                base_url=self.ollama_base_url,
                model_name=self.ollama_model,
            )
            result = fallback_planner.draft_report_contract(request)
        except ValueError as exc:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts. Ollama backup also failed: {exc}",
            )
            retry_hint = openai_retry_hint
            self._record_effective_runtime(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
            )
            raise self._transient_runtime_error(
                "OpenAI had a temporary outage while drafting the report contract, and the Ollama backup path also failed.",
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    f"Ollama backup failure: {exc}",
                ],
            ) from exc

        fallback_reason = _merge_reason(
            prior_fallback_reason,
            f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts, so Module 3 used Ollama {self.ollama_model}.",
        )
        retry_hint = (
            "OpenAI had a temporary outage. Module 3 recovered through the Ollama backup path for this draft."
        )
        self._record_effective_runtime(
            provider="ollama",
            model=self.ollama_model,
            fallback_reason=fallback_reason,
            retry_hint=retry_hint,
            retry_attempts=retry_attempts,
        )
        return result

    def _attempt_ollama_suggestion_failover(
        self,
        request: ReportContractPlannerRequest,
        *,
        excluded_questions: list[str] | None,
        desired_count: int,
        retry_attempts: int,
        openai_issue: str,
        openai_retry_hint: str,
    ) -> ReportSuggestionBatchResult:
        preferred_provider = getattr(self, "preferred_provider", self.provider_name)
        preferred_model = getattr(self, "preferred_model", self.model_name)
        prior_fallback_reason = getattr(self, "fallback_reason", None)
        if not self.allow_ollama_failover:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage while generating suggestions after {retry_attempts} attempts. Ollama fallback was not confirmed for this launch.",
            )
            self._record_effective_runtime(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=openai_retry_hint,
                retry_attempts=retry_attempts,
            )
            raise self._transient_runtime_error(
                "OpenAI had a temporary outage while generating Module 3 suggestions, and Ollama fallback is disabled for this launch.",
                fallback_reason=combined_reason,
                retry_hint=openai_retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    openai_issue,
                    "Ollama fallback was not confirmed for Module 3 in this launch.",
                ],
            )
        probe = provider_runtime.probe_ollama_model(
            base_url=self.ollama_base_url,
            model_name=self.ollama_model,
            timeout_seconds=min(self.timeout_seconds, 15.0),
            use_cache=False,
        )
        if not probe.available:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage while generating suggestion questions after {retry_attempts} attempts. {probe.message or openai_issue}",
            )
            retry_hint = probe.retry_hint or openai_retry_hint
            self._record_effective_runtime(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
            )
            raise self._transient_runtime_error(
                "OpenAI had a temporary outage while generating Module 3 suggestions, and the Ollama backup path was not available.",
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    probe.message or "Ollama backup is unavailable.",
                ],
            )

        try:
            fallback_planner = OllamaReportContractPlanner(
                base_url=self.ollama_base_url,
                model_name=self.ollama_model,
            )
            result = fallback_planner.generate_report_suggestions(
                request,
                excluded_questions=excluded_questions,
                desired_count=desired_count,
            )
        except ValueError as exc:
            combined_reason = _merge_reason(
                prior_fallback_reason,
                f"OpenAI {self.model_name} had a temporary outage while generating suggestions after {retry_attempts} attempts. Ollama backup also failed: {exc}",
            )
            retry_hint = openai_retry_hint
            self._record_effective_runtime(
                provider="openai",
                model=self.model_name,
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
            )
            raise self._transient_runtime_error(
                "OpenAI had a temporary outage while generating Module 3 suggestions, and the Ollama backup path also failed.",
                fallback_reason=combined_reason,
                retry_hint=retry_hint,
                retry_attempts=retry_attempts,
                detail=[
                    f"Preferred runtime: {preferred_provider} / {preferred_model}.",
                    f"OpenAI runtime failed transiently after {retry_attempts} attempts.",
                    f"Ollama backup failure: {exc}",
                ],
            ) from exc

        fallback_reason = _merge_reason(
            prior_fallback_reason,
            f"OpenAI {self.model_name} had a temporary outage after {retry_attempts} attempts, so Module 3 suggestions used Ollama {self.ollama_model}.",
        )
        retry_hint = "OpenAI had a temporary outage. Module 3 suggestion generation recovered through the Ollama backup path."
        self._record_effective_runtime(
            provider="ollama",
            model=self.ollama_model,
            fallback_reason=fallback_reason,
            retry_hint=retry_hint,
            retry_attempts=retry_attempts,
        )
        return result.model_copy(update={"notes": list(dict.fromkeys([*result.notes, retry_hint]))[:12]})

    def draft_report_contract(self, request: ReportContractPlannerRequest) -> ReportContractDraftResult:
        system_prompt, user_prompt = _build_ollama_contract_prompt(request)
        payload = {
            "model": self.model_name,
            "input": [
                {
                    "role": "system",
                    "content": [{"type": "input_text", "text": system_prompt}],
                },
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": user_prompt}],
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "report_contract",
                    "schema": _response_schema(request),
                    "strict": True,
                }
            },
            "max_output_tokens": _module3_openai_contract_max_output_tokens(),
        }
        endpoint = "https://api.openai.com/v1/responses"
        headers = self._request_headers()
        response: httpx.Response | None = None
        self.runtime_retry_attempts = 0
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                for attempt in range(1, self.max_attempts + 1):
                    self.runtime_retry_attempts = attempt
                    try:
                        response = client.post(
                            endpoint,
                            headers=headers,
                            json=payload,
                        )
                    except httpx.HTTPError as exc:
                        if attempt < self.max_attempts and _is_transient_openai_http_error(exc):
                            time.sleep(_retry_delay_seconds(attempt))
                            continue
                        if _is_transient_openai_http_error(exc):
                            openai_issue = f"OpenAI request failed temporarily: {exc}"
                            openai_retry_hint = (
                                "Retry when OpenAI is responsive, or confirm the Ollama backup path is healthy."
                            )
                            return self._attempt_ollama_failover(
                                request,
                                retry_attempts=attempt,
                                openai_issue=openai_issue,
                                openai_retry_hint=openai_retry_hint,
                            )
                        raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
                    if response.status_code in OPENAI_TRANSIENT_STATUS_CODES:
                        if attempt < self.max_attempts:
                            time.sleep(_retry_delay_seconds(attempt))
                            continue
                        openai_issue = _format_provider_error(response)
                        openai_retry_hint = (
                            "Retry when OpenAI recovers, or confirm the Ollama backup path is healthy and retry."
                        )
                        return self._attempt_ollama_failover(
                            request,
                            retry_attempts=attempt,
                            openai_issue=openai_issue,
                            openai_retry_hint=openai_retry_hint,
                        )
                    break
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
        if response is None:
            raise ValueError("OpenAI report-contract planner did not return a response.")
        if response.status_code >= 400:
            raise ReportContractPlannerRuntimeError(
                f"OpenAI report-contract request failed with {response.status_code}: {_format_provider_error(response)}",
                retry_hint="Confirm the OpenAI provider configuration, then retry report-contract drafting.",
                preferred_provider=getattr(self, "preferred_provider", self.provider_name),
                preferred_model=getattr(self, "preferred_model", self.model_name),
                effective_provider=getattr(self, "effective_provider", self.provider_name),
                effective_model=getattr(self, "effective_model", self.model_name),
                fallback_reason=getattr(self, "fallback_reason", None),
                retry_attempts=self.runtime_retry_attempts,
            )
        body = response.json()
        usage = extract_openai_usage(body)
        raw_text = _extract_json_text(body)
        result_json = _json_from_text(raw_text)
        result = ReportContractDraftResult.model_validate_json(result_json)
        return result.model_copy(
            update={
                "usage_input_tokens": usage.input_tokens if usage is not None else None,
                "usage_output_tokens": usage.output_tokens if usage is not None else None,
                "usage_total_tokens": usage.total_tokens if usage is not None else None,
                "estimated_cost_usd": estimate_openai_cost_usd(self.model_name, usage),
            }
        )

    def generate_report_suggestions(
        self,
        request: ReportContractPlannerRequest,
        *,
        excluded_questions: list[str] | None = None,
        desired_count: int = 4,
    ) -> ReportSuggestionBatchResult:
        system_prompt, user_prompt = _build_ollama_suggestion_prompt(
            request,
            excluded_questions=excluded_questions,
            desired_count=desired_count,
        )
        payload = {
            "model": self.model_name,
            "input": [
                {
                    "role": "system",
                    "content": [{"type": "input_text", "text": system_prompt}],
                },
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": user_prompt}],
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "report_suggestions",
                    "schema": _suggestion_response_schema(request, desired_count=desired_count),
                    "strict": True,
                }
            },
            "max_output_tokens": _module3_openai_suggestion_max_output_tokens(),
        }
        endpoint = "https://api.openai.com/v1/responses"
        headers = self._request_headers()
        response: httpx.Response | None = None
        self.runtime_retry_attempts = 0
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                for attempt in range(1, self.max_attempts + 1):
                    self.runtime_retry_attempts = attempt
                    try:
                        response = client.post(endpoint, headers=headers, json=payload)
                    except httpx.HTTPError as exc:
                        if attempt < self.max_attempts and _is_transient_openai_http_error(exc):
                            time.sleep(_retry_delay_seconds(attempt))
                            continue
                        if _is_transient_openai_http_error(exc):
                            return self._attempt_ollama_suggestion_failover(
                                request,
                                excluded_questions=excluded_questions,
                                desired_count=desired_count,
                                retry_attempts=attempt,
                                openai_issue=f"OpenAI request failed temporarily: {exc}",
                                openai_retry_hint="Retry when OpenAI is responsive, or confirm the Ollama backup path is healthy.",
                            )
                        raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
                    if response.status_code in OPENAI_TRANSIENT_STATUS_CODES:
                        if attempt < self.max_attempts:
                            time.sleep(_retry_delay_seconds(attempt))
                            continue
                        return self._attempt_ollama_suggestion_failover(
                            request,
                            excluded_questions=excluded_questions,
                            desired_count=desired_count,
                            retry_attempts=attempt,
                            openai_issue=_format_provider_error(response),
                            openai_retry_hint="Retry when OpenAI recovers, or confirm the Ollama backup path is healthy and retry.",
                        )
                    break
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
        if response is None:
            raise ValueError("OpenAI report-suggestion planner did not return a response.")
        if response.status_code >= 400:
            raise ReportContractPlannerRuntimeError(
                f"OpenAI report-suggestion request failed with {response.status_code}: {_format_provider_error(response)}",
                retry_hint="Confirm the OpenAI provider configuration, then retry question generation.",
                preferred_provider=getattr(self, "preferred_provider", self.provider_name),
                preferred_model=getattr(self, "preferred_model", self.model_name),
                effective_provider=getattr(self, "effective_provider", self.provider_name),
                effective_model=getattr(self, "effective_model", self.model_name),
                fallback_reason=getattr(self, "fallback_reason", None),
                retry_attempts=self.runtime_retry_attempts,
            )
        body = response.json()
        usage = extract_openai_usage(body)
        raw_text = _extract_json_text(body)
        result_json = _json_from_text(raw_text)
        result = ReportSuggestionBatchResult.model_validate_json(result_json)
        return _validated_suggestion_batch(
            request,
            result.model_copy(
                update={
                    "usage_input_tokens": usage.input_tokens if usage is not None else None,
                    "usage_output_tokens": usage.output_tokens if usage is not None else None,
                    "usage_total_tokens": usage.total_tokens if usage is not None else None,
                    "estimated_cost_usd": estimate_openai_cost_usd(self.model_name, usage),
                }
            ),
            excluded_questions=excluded_questions,
            desired_count=desired_count,
        )


class OllamaReportContractPlanner:
    provider_name = "ollama"

    def __init__(self, *, base_url: str | None = None, model_name: str | None = None) -> None:
        self.base_url = (base_url or _module3_ollama_base_url()).rstrip("/")
        self.model_name = model_name or _module3_ollama_model()
        self.timeout_seconds = _float_env("MODULE3_LLM_TIMEOUT_SECONDS", 180.0)
        self.preferred_provider = self.provider_name
        self.preferred_model = self.model_name
        self.effective_provider = self.provider_name
        self.effective_model = self.model_name
        self.fallback_reason = None
        self.retry_hint = None
        if not self.base_url or not self.model_name:
            raise ValueError(
                "Module 3 report-contract planner requires MODULE3_OLLAMA_BASE_URL or OLLAMA_BASE_URL and MODULE3_OLLAMA_MODEL when MODULE3_LLM_PROVIDER=ollama."
            )
        self._assert_model_installed()

    def _assert_model_installed(self) -> None:
        endpoint = f"{self.base_url}/api/tags"
        try:
            with httpx.Client(timeout=15.0) as client:
                response = client.get(endpoint)
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("Ollama", endpoint, exc) from exc
        if response.status_code >= 400:
            raise ValueError(f"Unable to inspect Ollama models at {self.base_url}: {response.text.strip()}")
        payload = response.json()
        models = payload.get("models", [])
        installed_names = {
            str(item.get("name") or item.get("model") or "").strip()
            for item in models
            if isinstance(item, dict)
        }
        if self.model_name not in installed_names and not any(name.startswith(f"{self.model_name}:") for name in installed_names):
            raise ValueError(
                f"Ollama model '{self.model_name}' is not installed. Available models: {sorted(installed_names)}"
            )

    def draft_report_contract(self, request: ReportContractPlannerRequest) -> ReportContractDraftResult:
        system_prompt, user_prompt = _build_ollama_contract_prompt(request)
        endpoint = f"{self.base_url}/api/chat"
        options = _module3_ollama_contract_options(self.model_name)
        for attempt_index in range(2):
            payload = {
                "model": self.model_name,
                "stream": False,
                "keep_alive": ollama_keep_alive(),
                "format": _ollama_contract_response_schema(request),
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "options": options,
            }
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    response = client.post(endpoint, json=payload)
            except httpx.HTTPError as exc:
                raise _provider_connectivity_error("Ollama", endpoint, exc) from exc
            if response.status_code >= 400:
                raise ReportContractPlannerRuntimeError(
                    f"Ollama report-contract request failed with {response.status_code}: {response.text.strip()}",
                    retry_hint="Confirm Ollama is healthy and the configured model is installed, then retry report-contract drafting.",
                    preferred_provider=getattr(self, "preferred_provider", self.provider_name),
                    preferred_model=getattr(self, "preferred_model", self.model_name),
                    effective_provider=getattr(self, "effective_provider", self.provider_name),
                    effective_model=getattr(self, "effective_model", self.model_name),
                    fallback_reason=getattr(self, "fallback_reason", None),
                )
            body = response.json()
            try:
                raw_text = _extract_json_text(body)
                result_json = _json_from_text(raw_text)
                try:
                    compact_result = OllamaReportContractDraftResult.model_validate_json(result_json)
                except ValidationError:
                    return ReportContractDraftResult.model_validate_json(result_json)
                return _expand_ollama_contract_draft(request, compact_result)
            except (ValidationError, ValueError) as exc:
                if attempt_index == 0:
                    options = {
                        **options,
                        "num_predict": max(int(options["num_predict"]) + 180, int(options["num_predict"])),
                        "num_ctx": max(int(options["num_ctx"]), 4096),
                    }
                    continue
                raise ReportContractPlannerRuntimeError(
                    f"Ollama report-contract response could not be validated: {exc}",
                    retry_hint="Retry report-contract drafting after Ollama is responsive. If this persists, reduce prompt complexity or use the fallback question set.",
                    preferred_provider=getattr(self, "preferred_provider", self.provider_name),
                    preferred_model=getattr(self, "preferred_model", self.model_name),
                    effective_provider=getattr(self, "effective_provider", self.provider_name),
                    effective_model=getattr(self, "effective_model", self.model_name),
                    fallback_reason=getattr(self, "fallback_reason", None),
                ) from exc

    def generate_report_suggestions(
        self,
        request: ReportContractPlannerRequest,
        *,
        excluded_questions: list[str] | None = None,
        desired_count: int = 4,
    ) -> ReportSuggestionBatchResult:
        effective_desired_count = _module3_ollama_effective_suggestion_count(desired_count, self.model_name)
        system_prompt, user_prompt = _build_ollama_suggestion_prompt(
            request,
            excluded_questions=excluded_questions,
            desired_count=effective_desired_count,
            model_name=self.model_name,
        )
        endpoint = f"{self.base_url}/api/chat"
        options = _module3_ollama_suggestion_options(self.model_name)
        for attempt_index in range(2):
            payload = {
                "model": self.model_name,
                "stream": False,
                "keep_alive": ollama_keep_alive(),
                "format": _ollama_suggestion_response_schema(
                    request,
                    desired_count=effective_desired_count,
                    model_name=self.model_name,
                ),
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "options": options,
            }
            try:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    response = client.post(endpoint, json=payload)
            except httpx.HTTPError as exc:
                raise _provider_connectivity_error("Ollama", endpoint, exc) from exc
            if response.status_code >= 400:
                raise ReportContractPlannerRuntimeError(
                    f"Ollama report-suggestion request failed with {response.status_code}: {response.text.strip()}",
                    retry_hint="Confirm Ollama is healthy and the configured model is installed, then retry question generation.",
                    preferred_provider=getattr(self, "preferred_provider", self.provider_name),
                    preferred_model=getattr(self, "preferred_model", self.model_name),
                    effective_provider=getattr(self, "effective_provider", self.provider_name),
                    effective_model=getattr(self, "effective_model", self.model_name),
                    fallback_reason=getattr(self, "fallback_reason", None),
                )
            body = response.json()
            try:
                raw_text = _extract_json_text(body)
                result_json = _json_from_text(raw_text)
                try:
                    compact_result = OllamaReportSuggestionBatchResult.model_validate_json(result_json)
                except ValidationError:
                    result = ReportSuggestionBatchResult.model_validate_json(result_json)
                    return _validated_suggestion_batch(
                        request,
                        result,
                        excluded_questions=excluded_questions,
                        desired_count=effective_desired_count,
                    )
                return _expand_ollama_suggestion_batch(
                    request,
                    compact_result,
                    excluded_questions=excluded_questions,
                    desired_count=effective_desired_count,
                )
            except (ValidationError, ValueError) as exc:
                if attempt_index == 0:
                    options = {
                        **options,
                        "num_predict": max(int(options["num_predict"]) + 180, int(options["num_predict"])),
                        "num_ctx": max(int(options["num_ctx"]), 4096),
                    }
                    continue
                return fallback_report_suggestion_batch(
                    request,
                    excluded_questions=excluded_questions,
                    desired_count=effective_desired_count,
                    note="Ollama suggestion output was incomplete; using the deterministic suggestion set for this draft.",
                )


class FixtureReportContractPlanner:
    provider_name = "fixture"
    model_name = "fixture-report-contract"

    def draft_report_contract(self, request: ReportContractPlannerRequest) -> ReportContractDraftResult:
        analysis_type = _analysis_type_from_prompt(request.prompt)
        audience = _audience_from_prompt(request.prompt)
        report_mode = _report_mode_from_prompt(request.prompt)
        primary_metric_kind, derived_metric, primary_measure, comparison_measure = _default_metric_bundle(request)
        primary_dimension = _default_dimension(request)
        primary_time_field = derived_metric.time_field if derived_metric is not None else _default_time_field(request)
        supported_archetypes = request.supported_archetypes or _supported_archetypes_for_request(request)
        recommended_archetype = _default_archetype(analysis_type, supported_archetypes)
        questions: list[str] = []
        if len(request.prompt.split()) < 7 and derived_metric is None and not _requires_non_count_metric(request.prompt):
            questions.append("What decision should the report support for the primary audience?")
        if _wait_time_follow_up(request) and derived_metric is None:
            questions.append(_wait_time_follow_up(request) or "")
        decision_summary = (
            _default_decision_summary_for_metric(request, derived_metric)
            if derived_metric is not None
            else _default_decision_summary(request.prompt)
        )
        return ReportContractDraftResult(
            status="needs_input" if questions else "draft",
            business_question=_default_business_question(request.prompt),
            decision_summary=decision_summary,
            story_title=_default_story_title(request, recommended_archetype, derived_metric),
            audience=audience,
            report_mode=report_mode,
            analysis_type=analysis_type,
            report_objective="Summarize the strongest grounded answer this dataset can support for the question.",
            primary_metric_intent=(
                f"Lead with {derived_metric.title.lower()} because it best answers the operator question."
                if derived_metric is not None
                else "Lead with the strongest validated raw metric for the question."
            ),
            section_priority_hints=[
                "Lead with the strongest question-matched KPI first.",
                "Use one or two supporting sections only when they sharpen the decision.",
            ],
            recommended_archetype=recommended_archetype,
            primary_metric_kind=primary_metric_kind,
            primary_metric_id=derived_metric.metric_id if derived_metric is not None else None,
            primary_formula_hint=derived_metric.formula_hint if derived_metric is not None else None,
            primary_metric_unit=derived_metric.unit if derived_metric is not None else None,
            primary_measure=primary_measure,
            comparison_measure=comparison_measure,
            primary_dimension=primary_dimension,
            primary_time_field=primary_time_field,
            what_i_heard=[
                (
                    f'Interpreted "{request.prompt.strip()}" as {derived_metric.title.lower()} using {", ".join(derived_metric.source_fields)}.'
                    if derived_metric is not None
                    else request.prompt.strip()
                )
            ],
            what_will_be_built=(
                [
                    f"An overall {derived_metric.title.lower()} KPI.",
                    *(
                        [f"A trend section anchored on {_field_label(primary_time_field)}."]
                        if primary_time_field
                        else []
                    ),
                    *(
                        [f"A segmented comparison by {_field_label(primary_dimension)}."]
                        if primary_dimension
                        else []
                    ),
                ]
                if derived_metric is not None
                else [segment for segment in _split_prompt_into_requests(request.prompt)[:3]]
            ),
            what_still_needs_your_answer=questions,
            blocks=_fallback_blocks(
                request=request,
                draft=ReportContractDraftResult(
                    business_question=_default_business_question(request.prompt),
                    decision_summary=decision_summary,
                    audience=audience,
                    report_mode=report_mode,
                    analysis_type=analysis_type,
                    recommended_archetype=recommended_archetype,
                    primary_metric_kind=primary_metric_kind,
                    primary_metric_id=derived_metric.metric_id if derived_metric is not None else None,
                    primary_formula_hint=derived_metric.formula_hint if derived_metric is not None else None,
                    primary_metric_unit=derived_metric.unit if derived_metric is not None else None,
                    primary_measure=primary_measure,
                    comparison_measure=comparison_measure,
                    primary_dimension=primary_dimension,
                    primary_time_field=primary_time_field,
                ),
            ),
            follow_up_questions=questions,
            caveats=request.residual_risk_summary[:2],
            quality_notes=["Fixture planner output was used for automated verification."],
        )

    def generate_report_suggestions(
        self,
        request: ReportContractPlannerRequest,
        *,
        excluded_questions: list[str] | None = None,
        desired_count: int = 4,
    ) -> ReportSuggestionBatchResult:
        return fallback_report_suggestion_batch(
            request,
            excluded_questions=excluded_questions,
            desired_count=desired_count,
            note="Fixture suggestion planner output was used for automated verification.",
        )


def create_report_contract_planner_provider() -> ReportContractPlannerProvider:
    if _env("MODULE3_LLM_TEST_MODE") == "fixture":
        return FixtureReportContractPlanner()

    provider = (_env("MODULE3_LLM_PROVIDER") or DEFAULT_MODULE3_PROVIDER).lower()
    allow_ollama_fallback = _module3_allow_ollama_fallback()
    resolution = provider_runtime.resolve_runtime(
        desired_provider=provider,
        desired_model=_module3_openai_model() if provider == "openai" else _module3_ollama_model(),
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model_candidates=provider_runtime.unique_models(
            _module3_openai_model(),
            provider_runtime.DEFAULT_OPENAI_FALLBACK_MODEL,
        ),
        ollama_base_url=_module3_ollama_base_url(),
        ollama_model=_module3_ollama_model(),
        allow_ollama_fallback=allow_ollama_fallback,
        allow_openai_fallback=_module3_allow_openai_fallback(),
    )
    if resolution.status == "blocked" or not resolution.effective_provider or not resolution.effective_model:
        error = ValueError(
            resolution.fallback_reason
            or "Module 3 report-contract planner could not resolve a live provider."
        )
        setattr(error, "retry_hint", resolution.retry_hint)
        raise error
    if resolution.effective_provider == "openai":
        planner: ReportContractPlannerProvider = OpenAIReportContractPlanner(
            model_name=resolution.effective_model,
            ollama_base_url=_module3_ollama_base_url(),
            ollama_model=_module3_ollama_model(),
            allow_ollama_failover=allow_ollama_fallback,
        )
    elif resolution.effective_provider == "ollama":
        planner = OllamaReportContractPlanner(
            base_url=_module3_ollama_base_url(),
            model_name=resolution.effective_model,
        )
    else:
        raise ValueError("Unsupported MODULE3_LLM_PROVIDER. Use 'openai' or 'ollama'.")
    setattr(planner, "preferred_provider", resolution.desired_provider)
    setattr(planner, "preferred_model", resolution.desired_model)
    setattr(planner, "effective_provider", resolution.effective_provider)
    setattr(planner, "effective_model", resolution.effective_model)
    setattr(planner, "fallback_reason", resolution.fallback_reason)
    setattr(planner, "retry_hint", resolution.retry_hint)
    setattr(planner, "runtime_retry_attempts", 0)
    return planner


def smoke_test_report_contract_planner() -> ReportContractDraftResult:
    provider = create_report_contract_planner_provider()
    request = ReportContractPlannerRequest(
        session_id="smoke",
        dataset_name="smoke",
        preferred_domain="healthcare",
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=["Smoke test request for Module 3 planner readiness."],
        safe_fields=["arrival_datetime", "provider_seen_datetime", "encounter_type"],
        restricted_fields=["encounter_id"],
        protected_fields=["patient_id"],
        candidate_measures=[ROW_COUNT_MEASURE],
        candidate_dimensions=["encounter_type"],
        candidate_time_fields=["arrival_datetime"],
        kpi_candidates=[
            KPIRegistryCandidate(
                name="Encounter Count",
                description="Count of encounters in the working layer.",
                formula_hint="count_rows()",
                source_fields=[],
                confidence="medium",
            )
        ],
        derived_metrics=[
            DerivedMetricDefinition(
                metric_id="avg_time_to_provider",
                title="Average Time to Provider",
                description="Average minutes from arrival to provider seen.",
                formula_kind="datetime_diff_minutes",
                formula_hint="provider_seen_datetime - arrival_datetime",
                source_fields=["arrival_datetime", "provider_seen_datetime"],
                confidence="high",
                unit="minutes",
                time_field="arrival_datetime",
                source_field_map={
                    "start": "arrival_datetime",
                    "end": "provider_seen_datetime",
                },
                required_roles=["time"],
                supported_domains=["healthcare"],
                question_aliases=["wait time", "time to provider"],
            )
        ],
        supported_archetypes=["Executive Summary", "Trend Analysis", "Comparison Report"],
        prompt="How long are patients waiting before they see a provider?",
    )
    return provider.draft_report_contract(request)
