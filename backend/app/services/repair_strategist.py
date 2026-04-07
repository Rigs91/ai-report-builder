from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
import json
import os
import re

import httpx

from pydantic import Field

from app.services import provider_runtime
from app.services.ai_runtime import (
    estimate_openai_cost_usd,
    extract_openai_usage,
    launcher_module_is_locked_to_ollama,
    local_ollama_model_for_module,
    ollama_keep_alive,
    resolved_acceptance_seed,
)
from app.models.contracts import ConfidenceLevel, RepairStrategyTheme, StrictModel

DEFAULT_MODULE2_PROVIDER = "openai"
DEFAULT_OPENAI_MODEL = "gpt-5.4-mini"
MODULE2_OLLAMA_NUM_PREDICT = 1200
MODULE2_OLLAMA_NUM_CTX = 8192
MODULE2_OLLAMA_TOP_K = 30
MODULE2_OLLAMA_TOP_P = 0.85
MODULE2_OLLAMA_REPEAT_PENALTY = 1.05
MODULE2_OLLAMA_ACCEPTANCE_SEED = 20260405
MODULE2_OLLAMA_QWEN14_NUM_PREDICT = 720
MODULE2_OLLAMA_QWEN14_NUM_CTX = 4096
MODULE2_OLLAMA_QWEN14_TOP_K = 24
MODULE2_OLLAMA_QWEN14_TOP_P = 0.8


class RepairStrategistRequest(StrictModel):
    session_id: str
    dataset_name: str
    preferred_domain: str
    extract_family: str
    row_meaning: str
    selected_sheet: str | None = None
    supporting_sheets: list[str] = Field(default_factory=list)
    protected_fields: list[str] = Field(default_factory=list)
    blocked_items: list[str] = Field(default_factory=list)
    ambiguous_items: list[str] = Field(default_factory=list)
    analyze_summary: list[str] = Field(default_factory=list)
    omitted_action_count: int = 0
    omitted_safe_action_count: int = 0
    omitted_review_action_count: int = 0
    preblocked_action_count: int = 0
    allowed_action_ids: list[str] = Field(default_factory=list)
    candidate_groups: list["RepairStrategistCandidateGroup"] = Field(default_factory=list)
    candidate_actions: list["RepairStrategistCandidateAction"] = Field(default_factory=list)


class RepairStrategistCandidateGroup(StrictModel):
    title: str
    summary: str
    action_ids: list[str] = Field(default_factory=list)


class RepairStrategistCandidateAction(StrictModel):
    ordinal: int
    action_id: str
    target_field: str | None = None
    kind: str
    category: str
    confidence: ConfidenceLevel = "medium"
    requires_review: bool = True
    protected: bool = False
    preview_summary: str | None = None
    downstream_impact: str | None = None
    family_context: str | None = None
    group_key: str | None = None
    priority_rank: int = 0


class RepairStrategistResult(StrictModel):
    strategy_status: str = "pending"
    strategy_provider: str
    strategy_model: str
    strategy_summary: list[str] = Field(default_factory=list)
    grouped_themes: list[RepairStrategyTheme] = Field(default_factory=list)
    recommended_action_ids: list[str] = Field(default_factory=list)
    review_required_action_ids: list[str] = Field(default_factory=list)
    blocked_action_ids: list[str] = Field(default_factory=list)
    blocked_rationales: list[str] = Field(default_factory=list)
    operator_summary: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    usage_input_tokens: int | None = None
    usage_output_tokens: int | None = None
    usage_total_tokens: int | None = None
    estimated_cost_usd: float | None = None


class RepairStrategistProviderError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        provider: str,
        model_name: str | None = None,
        retry_hint: str | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.model_name = model_name
        self.retry_hint = retry_hint


@dataclass(frozen=True)
class RepairStrategistProviderResolution:
    provider: RepairStrategistProvider
    preferred_provider: str
    preferred_model: str | None
    effective_provider: str
    effective_model: str
    fallback_reason: str | None = None
    retry_hint: str | None = None


@runtime_checkable
class RepairStrategistProvider(Protocol):
    provider_name: str
    model_name: str

    def generate_strategy(self, request: RepairStrategistRequest) -> RepairStrategistResult: ...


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


def _openai_model_name() -> str:
    return _env("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL


def _ollama_model_name() -> str | None:
    return (
        _env("MODULE2_OLLAMA_MODEL")
        or _env("OLLAMA_MODEL")
        or local_ollama_model_for_module("module2", provider_runtime.DEFAULT_OLLAMA_BACKUP_MODEL)
    )


def _ollama_base_url() -> str:
    return provider_runtime.default_ollama_base_url("MODULE2_OLLAMA_BASE_URL", "OLLAMA_BASE_URL") or ""


def _module2_allow_ollama_fallback() -> bool:
    explicit = _env("MODULE2_ALLOW_OLLAMA_FALLBACK")
    if explicit is not None:
        return provider_runtime.env_flag("MODULE2_ALLOW_OLLAMA_FALLBACK", True)
    return not launcher_module_is_locked_to_ollama("module2")


def _module2_allow_openai_fallback() -> bool:
    explicit = _env("MODULE2_ALLOW_OPENAI_FALLBACK")
    if explicit is not None:
        return provider_runtime.env_flag("MODULE2_ALLOW_OPENAI_FALLBACK", True)
    return not launcher_module_is_locked_to_ollama("module2")


def _module2_ollama_options() -> dict[str, object]:
    effective_model = (_ollama_model_name() or "").strip().lower()
    is_qwen14 = effective_model == "qwen2.5:14b"
    default_num_predict = MODULE2_OLLAMA_QWEN14_NUM_PREDICT if is_qwen14 else MODULE2_OLLAMA_NUM_PREDICT
    default_num_ctx = MODULE2_OLLAMA_QWEN14_NUM_CTX if is_qwen14 else MODULE2_OLLAMA_NUM_CTX
    default_top_k = MODULE2_OLLAMA_QWEN14_TOP_K if is_qwen14 else MODULE2_OLLAMA_TOP_K
    default_top_p = MODULE2_OLLAMA_QWEN14_TOP_P if is_qwen14 else MODULE2_OLLAMA_TOP_P
    options: dict[str, object] = {
        "temperature": _float_env("MODULE2_OLLAMA_TEMPERATURE", 0.0),
        "num_predict": max(480, _int_env("MODULE2_OLLAMA_NUM_PREDICT", default_num_predict)),
        "num_ctx": max(2048, _int_env("MODULE2_OLLAMA_NUM_CTX", default_num_ctx)),
        "top_k": max(1, _int_env("MODULE2_OLLAMA_TOP_K", default_top_k)),
        "top_p": min(1.0, max(0.1, _float_env("MODULE2_OLLAMA_TOP_P", default_top_p))),
        "repeat_penalty": max(1.0, _float_env("MODULE2_OLLAMA_REPEAT_PENALTY", MODULE2_OLLAMA_REPEAT_PENALTY)),
    }
    seed = resolved_acceptance_seed("MODULE2_OLLAMA_SEED", default=MODULE2_OLLAMA_ACCEPTANCE_SEED)
    if seed is not None:
        options["seed"] = seed
    return options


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
        raise ValueError("The strategist response did not contain JSON.")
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


def _apply_allowed_action_ids(schema: dict[str, object], allowed_action_ids: list[str]) -> dict[str, object]:
    if not allowed_action_ids:
        return schema
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return schema

    def _set_array_enum(node: object) -> None:
        if not isinstance(node, dict):
            return
        items = node.get("items")
        if isinstance(items, dict):
            items["enum"] = allowed_action_ids

    for field_name in ("recommended_action_ids", "review_required_action_ids", "blocked_action_ids"):
        _set_array_enum(properties.get(field_name))

    grouped_themes = properties.get("grouped_themes")
    if isinstance(grouped_themes, dict):
        theme_items = grouped_themes.get("items")
        if isinstance(theme_items, dict):
            theme_properties = theme_items.get("properties")
            if isinstance(theme_properties, dict):
                _set_array_enum(theme_properties.get("action_ids"))

    strategy_status = properties.get("strategy_status")
    if isinstance(strategy_status, dict):
        strategy_status["enum"] = ["ready", "needs_retry", "blocked"]
    return schema


def _openai_response_schema(request: RepairStrategistRequest) -> dict[str, object]:
    schema = copy.deepcopy(RepairStrategistResult.model_json_schema())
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
    return _apply_allowed_action_ids(normalized, request.allowed_action_ids)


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
        return RepairStrategistProviderError(
            f"{provider} strategist is unavailable at {endpoint_label}. "
            f"Start the provider service or confirm its base URL, then retry.",
            provider=provider.lower(),
            retry_hint=f"Start {provider} or confirm its base URL, then retry repair planning.",
        )
    if isinstance(exc, httpx.TimeoutException):
        return RepairStrategistProviderError(
            f"{provider} strategist timed out while contacting {endpoint_label}. Retry after the provider is responsive.",
            provider=provider.lower(),
            retry_hint=f"Wait for {provider} to respond, then retry repair planning.",
        )
    return RepairStrategistProviderError(
        f"{provider} strategist request failed at {endpoint_label}: {exc}",
        provider=provider.lower(),
        retry_hint=f"Confirm {provider} is reachable at {endpoint_label}, then retry repair planning.",
    )


def _trim_prompt_text(value: str | None, limit: int) -> str | None:
    if value is None:
        return None
    normalized = " ".join(str(value).split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(limit - 3, 0)].rstrip() + "..."


def _serialize_candidate_group_for_prompt(
    group: RepairStrategistCandidateGroup,
    *,
    compact: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "title": group.title,
        "action_ids": group.action_ids,
    }
    if compact:
        payload["summary"] = _trim_prompt_text(group.summary, 120)
    else:
        payload["summary"] = group.summary
    return payload


def _serialize_candidate_action_for_prompt(
    action: RepairStrategistCandidateAction,
    *,
    compact: bool,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "ordinal": action.ordinal,
        "action_id": action.action_id,
        "target_field": action.target_field,
        "kind": action.kind,
        "category": action.category,
        "confidence": action.confidence,
        "requires_review": action.requires_review,
        "protected": action.protected,
        "group_key": action.group_key,
        "priority_rank": action.priority_rank,
    }
    if compact:
        payload["preview_summary"] = _trim_prompt_text(action.preview_summary, 120)
        payload["family_context"] = _trim_prompt_text(action.family_context, 80)
    else:
        payload["preview_summary"] = action.preview_summary
        payload["downstream_impact"] = action.downstream_impact
        payload["family_context"] = action.family_context
    return payload


def _build_prompt(request: RepairStrategistRequest, *, compact: bool = False) -> tuple[str, str]:
    if compact:
        system_prompt = (
            "You are selecting a conservative repair slate for a local report workflow.\n"
            "Return one valid JSON object only.\n"
            "Use only action ids from allowed_action_ids.\n"
            "If unsure, keep actions in review_required_action_ids.\n"
            "Keep grouped themes, summaries, operator_summary, and notes short."
        )
        user_prompt = json.dumps(
            {
                "dataset_name": request.dataset_name,
                "preferred_domain": request.preferred_domain,
                "extract_family": request.extract_family,
                "row_meaning": request.row_meaning,
                "selected_sheet": request.selected_sheet,
                "protected_fields": request.protected_fields[:8],
                "blocked_items": request.blocked_items[:5],
                "ambiguous_items": request.ambiguous_items[:4],
                "analyze_summary": [_trim_prompt_text(item, 120) for item in request.analyze_summary[:5]],
                "allowed_action_ids": request.allowed_action_ids,
                "omitted_action_count": request.omitted_action_count,
                "omitted_safe_action_count": request.omitted_safe_action_count,
                "omitted_review_action_count": request.omitted_review_action_count,
                "preblocked_action_count": request.preblocked_action_count,
                "candidate_groups": [
                    _serialize_candidate_group_for_prompt(group, compact=True) for group in request.candidate_groups
                ],
                "candidate_actions": [
                    _serialize_candidate_action_for_prompt(action, compact=True) for action in request.candidate_actions
                ],
                "response_rules": [
                    "Return exact action ids from allowed_action_ids only.",
                    "Prefer ready when the slate is coherent.",
                    "Default uncertain items to review_required_action_ids.",
                    "Keep arrays and summaries compact.",
                ],
                "output_schema": {
                    "strategy_status": "ready|needs_retry|blocked",
                    "strategy_summary": ["string"],
                    "grouped_themes": [{"title": "string", "summary": "string", "action_ids": ["string"]}],
                    "recommended_action_ids": ["string"],
                    "review_required_action_ids": ["string"],
                    "blocked_action_ids": ["string"],
                    "blocked_rationales": ["string"],
                    "operator_summary": ["string"],
                    "notes": ["string"],
                },
            },
            separators=(",", ":"),
        )
        return system_prompt, user_prompt

    system_prompt = (
        "You are ranking a compact repair slate for a healthcare-first report builder.\n"
        "Return only JSON that matches the requested schema.\n"
        "Use only action ids listed in candidate_actions.\n"
        "Do not invent, rename, or infer new action ids.\n"
        "Protected and preblocked actions are already removed from the slate.\n"
        "Actions omitted from the compact slate will remain review-required deterministically.\n"
        "Only recommend actions that are clearly safe and high-value.\n"
        "Leave uncertain actions in review_required_action_ids.\n"
        "Keep grouped themes, rationale, and notes short."
    )
    user_prompt = json.dumps(
        {
            "session_id": request.session_id,
            "dataset_name": request.dataset_name,
            "preferred_domain": request.preferred_domain,
            "extract_family": request.extract_family,
            "row_meaning": request.row_meaning,
            "selected_sheet": request.selected_sheet,
            "supporting_sheets": request.supporting_sheets,
            "protected_fields": request.protected_fields[:12],
            "blocked_items": request.blocked_items[:8],
            "ambiguous_items": request.ambiguous_items[:6],
            "analyze_summary": request.analyze_summary,
            "allowed_action_ids": request.allowed_action_ids,
            "omitted_action_count": request.omitted_action_count,
            "omitted_safe_action_count": request.omitted_safe_action_count,
            "omitted_review_action_count": request.omitted_review_action_count,
            "preblocked_action_count": request.preblocked_action_count,
            "candidate_groups": [
                _serialize_candidate_group_for_prompt(group, compact=False) for group in request.candidate_groups
            ],
            "candidate_actions": [
                _serialize_candidate_action_for_prompt(action, compact=False) for action in request.candidate_actions
            ],
            "response_rules": [
                "Return exact action ids from allowed_action_ids only.",
                "Prefer 'ready' when your selections are coherent and the slate is usable.",
                "Use review_required_action_ids as the default holding area for uncertain actions.",
                "Use blocked_action_ids sparingly for slate actions that should not proceed.",
                "Keep strategy_summary, operator_summary, and notes terse.",
            ],
            "output_schema": {
                "strategy_status": "ready|needs_retry|blocked",
                "strategy_summary": ["string"],
                "grouped_themes": [
                    {"title": "string", "summary": "string", "action_ids": ["string"]}
                ],
                "recommended_action_ids": ["string"],
                "review_required_action_ids": ["string"],
                "blocked_action_ids": ["string"],
                "blocked_rationales": ["string"],
                "operator_summary": ["string"],
                "notes": ["string"],
            },
        },
        separators=(",", ":"),
    )
    return system_prompt, user_prompt


def _build_deterministic_recovery_strategy(
    request: RepairStrategistRequest,
    *,
    provider_name: str,
    model_name: str,
    reason: str,
) -> RepairStrategistResult:
    fallback = FixtureRepairStrategist().generate_strategy(request)
    truncated_reason = _trim_prompt_text(reason, 220) or "The local strategist returned invalid structured output."
    strategy_summary = [
        "Local structured output was invalid, so a conservative deterministic repair slate was used for this run.",
        *list(fallback.strategy_summary),
    ]
    operator_summary = [
        "Deterministic recovery kept the repair workflow moving after an invalid local strategist response.",
        *list(fallback.operator_summary),
    ]
    notes = [truncated_reason, *list(fallback.notes)]
    return fallback.model_copy(
        update={
            "strategy_provider": provider_name,
            "strategy_model": model_name,
            "strategy_summary": strategy_summary,
            "operator_summary": operator_summary,
            "notes": notes,
        }
    )


class OpenAIRepairStrategist:
    provider_name = "openai"

    def __init__(self, *, api_key: str | None = None, model_name: str | None = None) -> None:
        self.api_key = api_key or _env("OPENAI_API_KEY")
        self.model_name = model_name or _openai_model_name()
        if not self.api_key or not self.model_name:
            raise RepairStrategistProviderError(
                "Module 2 strategist requires OPENAI_API_KEY. OpenAI is the default provider and "
                f"OPENAI_MODEL defaults to {DEFAULT_OPENAI_MODEL}.",
                provider=self.provider_name,
                model_name=self.model_name,
                retry_hint="Run scripts/setup-openai.ps1 or set OPENAI_API_KEY, then retry repair planning.",
            )

    def generate_strategy(self, request: RepairStrategistRequest) -> RepairStrategistResult:
        system_prompt, user_prompt = _build_prompt(request)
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
                    "name": "repair_strategy",
                    "schema": _openai_response_schema(request),
                    "strict": True,
                }
            },
        }
        endpoint = "https://api.openai.com/v1/responses"
        try:
            with httpx.Client(timeout=45.0) as client:
                response = client.post(
                    endpoint,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("OpenAI", endpoint, exc) from exc
        if response.status_code >= 400:
            raise ValueError(
                f"OpenAI strategist request failed with {response.status_code}: {_format_provider_error(response)}"
            )

        body = response.json()
        usage = extract_openai_usage(body)
        raw_text = _extract_json_text(body)
        result_json = _json_from_text(raw_text)
        result = RepairStrategistResult.model_validate_json(result_json)
        return result.model_copy(
            update={
                "strategy_provider": self.provider_name,
                "strategy_model": self.model_name,
                "usage_input_tokens": usage.input_tokens if usage is not None else None,
                "usage_output_tokens": usage.output_tokens if usage is not None else None,
                "usage_total_tokens": usage.total_tokens if usage is not None else None,
                "estimated_cost_usd": estimate_openai_cost_usd(self.model_name, usage),
            }
        )


class OllamaRepairStrategist:
    provider_name = "ollama"

    def __init__(self, *, base_url: str | None = None, model_name: str | None = None) -> None:
        self.base_url = (base_url or _ollama_base_url()).rstrip("/")
        self.model_name = model_name or _ollama_model_name()
        self.timeout_seconds = _float_env("OLLAMA_TIMEOUT_SECONDS", 180.0)
        if not self.base_url or not self.model_name:
            raise RepairStrategistProviderError(
                "Module 2 strategist requires MODULE2_OLLAMA_BASE_URL or OLLAMA_BASE_URL and MODULE2_OLLAMA_MODEL or OLLAMA_MODEL when MODULE2_LLM_PROVIDER=ollama.",
                provider=self.provider_name,
                model_name=self.model_name,
                retry_hint="Set the Module 2 Ollama base URL and model to a reachable local model, then retry repair planning.",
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
            raise RepairStrategistProviderError(
                f"Unable to inspect Ollama models at {self.base_url}: {response.text.strip()}",
                provider=self.provider_name,
                model_name=self.model_name,
                retry_hint="Confirm Ollama is reachable and healthy, then retry repair planning.",
            )
        payload = response.json()
        models = payload.get("models", [])
        installed_names = {
            str(item.get("name") or item.get("model") or "").strip()
            for item in models
            if isinstance(item, dict)
        }
        if self.model_name not in installed_names and not any(
            name.startswith(f"{self.model_name}:") for name in installed_names
        ):
            raise RepairStrategistProviderError(
                f"Ollama model '{self.model_name}' is not installed. Available models: {sorted(installed_names)}",
                provider=self.provider_name,
                model_name=self.model_name,
                retry_hint="Install the configured Ollama model or switch Module 2 back to OpenAI, then retry repair planning.",
            )

    def generate_strategy(self, request: RepairStrategistRequest) -> RepairStrategistResult:
        system_prompt, user_prompt = _build_prompt(request, compact=True)
        payload = {
            "model": self.model_name,
            "stream": False,
            "keep_alive": ollama_keep_alive(),
            "format": _apply_allowed_action_ids(
                copy.deepcopy(RepairStrategistResult.model_json_schema()),
                request.allowed_action_ids,
            ),
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": _module2_ollama_options(),
        }
        endpoint = f"{self.base_url}/api/chat"
        try:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(endpoint, json=payload)
        except httpx.HTTPError as exc:
            raise _provider_connectivity_error("Ollama", endpoint, exc) from exc
        if response.status_code >= 400:
            raise ValueError(f"Ollama strategist request failed with {response.status_code}: {response.text.strip()}")

        body = response.json()
        try:
            raw_text = _extract_json_text(body)
            result_json = _json_from_text(raw_text)
            result = RepairStrategistResult.model_validate_json(result_json)
        except Exception as exc:
            return _build_deterministic_recovery_strategy(
                request,
                provider_name=self.provider_name,
                model_name=self.model_name,
                reason=f"Ollama structured output could not be parsed: {exc}",
            )
        return result.model_copy(update={"strategy_provider": self.provider_name, "strategy_model": self.model_name})


class FixtureRepairStrategist:
    provider_name = "fixture"
    model_name = "fixture-repair-strategist"

    def generate_strategy(self, request: RepairStrategistRequest) -> RepairStrategistResult:
        recommended_action_ids = [
            action.action_id
            for action in request.candidate_actions
            if not action.protected and not action.requires_review
        ]
        review_required_action_ids = [
            action.action_id
            for action in request.candidate_actions
            if action.requires_review and not action.protected
        ]
        blocked_action_ids = [
            action.action_id
            for action in request.candidate_actions
            if action.protected
        ]
        grouped_themes: list[RepairStrategyTheme] = []
        seen_categories = sorted({action.category for action in request.candidate_actions})
        for category in seen_categories:
            action_ids = [action.action_id for action in request.candidate_actions if action.category == category]
            grouped_themes.append(
                RepairStrategyTheme(
                    title=category.replace("_", " ").title(),
                    summary=f"Fixture strategist grouped {len(action_ids)} action(s) under {category}.",
                    action_ids=action_ids,
                )
            )
        status = "blocked" if blocked_action_ids else "ready"
        return RepairStrategistResult(
            strategy_status=status,
            strategy_provider=self.provider_name,
            strategy_model=self.model_name,
            strategy_summary=[
                f"Fixture strategist reviewed {len(request.candidate_actions)} repair candidates.",
                f"{len(recommended_action_ids)} actions stayed recommended and {len(review_required_action_ids)} stayed review-required.",
            ],
            grouped_themes=grouped_themes,
            recommended_action_ids=recommended_action_ids,
            review_required_action_ids=review_required_action_ids,
            blocked_action_ids=blocked_action_ids,
            blocked_rationales=(
                ["Fixture strategist blocked protected-field exclusions."]
                if blocked_action_ids
                else []
            ),
            operator_summary=["Fixture strategist output was used for automated verification."],
            notes=[],
        )


def _openai_fallback_retry_hint(preferred_model: str | None) -> str:
    ollama_target = preferred_model or "the configured Ollama model"
    return (
        f"OpenAI handled this run. Install {ollama_target} in Ollama or run scripts/setup-openai.ps1 "
        "to make OpenAI the saved default."
    )


def resolve_repair_strategist_provider() -> RepairStrategistProviderResolution:
    if _env("MODULE2_LLM_TEST_MODE") == "fixture":
        provider = FixtureRepairStrategist()
        return RepairStrategistProviderResolution(
            provider=provider,
            preferred_provider="fixture",
            preferred_model=provider.model_name,
            effective_provider=provider.provider_name,
            effective_model=provider.model_name,
        )

    provider_name = (_env("MODULE2_LLM_PROVIDER") or DEFAULT_MODULE2_PROVIDER).lower()
    if provider_name not in {"openai", "ollama"}:
        raise RepairStrategistProviderError(
            "Unsupported MODULE2_LLM_PROVIDER. Use 'openai' or 'ollama'.",
            provider=provider_name,
            retry_hint="Set MODULE2_LLM_PROVIDER to 'openai' or 'ollama', then retry repair planning.",
        )
    preferred_model = _openai_model_name() if provider_name == "openai" else _ollama_model_name()
    resolution = provider_runtime.resolve_runtime(
        desired_provider=provider_name,
        desired_model=preferred_model,
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model_candidates=provider_runtime.unique_models(
            _openai_model_name(),
            provider_runtime.DEFAULT_OPENAI_FALLBACK_MODEL,
        ),
        ollama_base_url=_ollama_base_url(),
        ollama_model=_ollama_model_name(),
        allow_ollama_fallback=_module2_allow_ollama_fallback(),
        allow_openai_fallback=_module2_allow_openai_fallback(),
    )
    if resolution.status == "blocked" or not resolution.effective_provider or not resolution.effective_model:
        blocked_message = resolution.fallback_reason or "Module 2 strategist runtime could not be resolved."
        raise RepairStrategistProviderError(
            blocked_message,
            provider=provider_name,
            model_name=preferred_model,
            retry_hint=resolution.retry_hint
            or "Repair the OpenAI setup or run scripts/setup-ollama-backup.ps1, then retry repair planning.",
        )

    if resolution.effective_provider == "openai":
        provider = OpenAIRepairStrategist(model_name=resolution.effective_model)
    else:
        provider = OllamaRepairStrategist(
            base_url=_ollama_base_url(),
            model_name=resolution.effective_model,
        )
    return RepairStrategistProviderResolution(
        provider=provider,
        preferred_provider=resolution.desired_provider,
        preferred_model=resolution.desired_model,
        effective_provider=resolution.effective_provider,
        effective_model=resolution.effective_model,
        fallback_reason=resolution.fallback_reason,
        retry_hint=resolution.retry_hint,
    )


def _attach_provider_resolution(
    provider: RepairStrategistProvider,
    resolution: RepairStrategistProviderResolution,
) -> RepairStrategistProvider:
    setattr(provider, "preferred_provider", resolution.preferred_provider)
    setattr(provider, "preferred_model", resolution.preferred_model)
    setattr(provider, "effective_provider", resolution.effective_provider)
    setattr(provider, "effective_model", resolution.effective_model)
    setattr(provider, "fallback_reason", resolution.fallback_reason)
    setattr(provider, "retry_hint", resolution.retry_hint)
    return provider


def create_repair_strategist_provider() -> RepairStrategistProvider:
    resolution = resolve_repair_strategist_provider()
    return _attach_provider_resolution(resolution.provider, resolution)


def smoke_test_repair_strategist() -> RepairStrategistResult:
    provider = create_repair_strategist_provider()
    request = RepairStrategistRequest(
        session_id="smoke",
        dataset_name="smoke",
        preferred_domain="auto",
        extract_family="unknown_healthcare_extract",
        row_meaning="one row per record",
        protected_fields=["smoke_id"],
        analyze_summary=["Smoke test request for Module 2 strategist readiness."],
        allowed_action_ids=["smoke-action"],
        candidate_actions=[
            RepairStrategistCandidateAction(
                ordinal=1,
                action_id="smoke-action",
                kind="trim_whitespace",
                category="structural_cleanup",
                target_field="smoke_field",
                confidence="high",
                requires_review=False,
                protected=False,
                preview_summary="Trim whitespace on a smoke field.",
                priority_rank=1,
            )
        ],
    )
    return provider.generate_strategy(request)
