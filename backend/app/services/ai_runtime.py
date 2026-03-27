from __future__ import annotations

import os
from dataclasses import dataclass

from app.models.contracts import AiRuntimeMetadata, ModuleAiUsageSummary


_OPENAI_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-5.1": (1.25, 10.00),
    "gpt-5.4": (2.50, 15.00),
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
}

_MODULE_KEYS = ("module2", "module3", "module4")


@dataclass(frozen=True)
class OpenAiUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


def _env(name: str) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else None


def extract_openai_usage(payload: object) -> OpenAiUsage | None:
    if not isinstance(payload, dict):
        return None
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        return None

    def _int_value(*keys: str) -> int:
        for key in keys:
            value = usage.get(key)
            if isinstance(value, int):
                return value
            if isinstance(value, float):
                return int(value)
            if isinstance(value, str):
                try:
                    return int(float(value))
                except ValueError:
                    continue
        return 0

    input_tokens = _int_value("input_tokens", "prompt_tokens")
    output_tokens = _int_value("output_tokens", "completion_tokens")
    total_tokens = _int_value("total_tokens")
    if total_tokens <= 0:
        total_tokens = input_tokens + output_tokens
    if input_tokens <= 0 and output_tokens <= 0 and total_tokens <= 0:
        return None
    return OpenAiUsage(
        input_tokens=max(input_tokens, 0),
        output_tokens=max(output_tokens, 0),
        total_tokens=max(total_tokens, 0),
    )


def estimate_openai_cost_usd(model_name: str | None, usage: OpenAiUsage | None) -> float | None:
    if usage is None or not model_name:
        return None
    pricing = _OPENAI_PRICING_PER_1M.get(model_name.strip().lower())
    if pricing is None:
        return None
    input_rate, output_rate = pricing
    return round((usage.input_tokens / 1_000_000.0) * input_rate + (usage.output_tokens / 1_000_000.0) * output_rate, 6)


def launcher_runtime_from_env() -> AiRuntimeMetadata:
    desired_provider_map: dict[str, str] = {}
    desired_model_map: dict[str, str] = {}
    provider_map: dict[str, str] = {}
    model_map: dict[str, str] = {}
    for module_key in _MODULE_KEYS:
        desired_provider = _env(f"LAUNCHER_DESIRED_{module_key.upper()}_PROVIDER") or _env(
            f"LAUNCHER_{module_key.upper()}_PROVIDER"
        )
        desired_model = _env(f"LAUNCHER_DESIRED_{module_key.upper()}_MODEL") or _env(
            f"LAUNCHER_{module_key.upper()}_MODEL"
        )
        effective_provider = _env(f"LAUNCHER_EFFECTIVE_{module_key.upper()}_PROVIDER") or _env(
            f"LAUNCHER_{module_key.upper()}_PROVIDER"
        )
        effective_model = _env(f"LAUNCHER_EFFECTIVE_{module_key.upper()}_MODEL") or _env(
            f"LAUNCHER_{module_key.upper()}_MODEL"
        )
        if desired_provider:
            desired_provider_map[module_key] = desired_provider
        if desired_model:
            desired_model_map[module_key] = desired_model
        if effective_provider:
            provider_map[module_key] = effective_provider
        if effective_model:
            model_map[module_key] = effective_model
    return AiRuntimeMetadata(
        launcher_selection=_env("LAUNCHER_AI_PRESET"),
        selection_source=_env("LAUNCHER_SELECTION_SOURCE"),
        desired_module_provider_map=desired_provider_map,
        desired_module_model_map=desired_model_map,
        module_provider_map=provider_map,
        module_model_map=model_map,
        cost_notes=[item for item in (_env("LAUNCHER_COST_NOTE"), _env("LAUNCHER_QUALITY_NOTE")) if item],
    )


def merge_module_usage(
    runtime: AiRuntimeMetadata | None,
    *,
    module_key: str,
    provider: str | None,
    model: str | None,
    desired_provider: str | None = None,
    desired_model: str | None = None,
    fallback_reason: str | None = None,
    retry_hint: str | None = None,
    usage: OpenAiUsage | None = None,
    cost_usd: float | None = None,
    note: str | None = None,
) -> AiRuntimeMetadata:
    next_runtime = runtime.model_copy(deep=True) if runtime is not None else launcher_runtime_from_env()
    if desired_provider:
        next_runtime.desired_module_provider_map[module_key] = desired_provider
    if desired_model:
        next_runtime.desired_module_model_map[module_key] = desired_model
    if provider:
        next_runtime.module_provider_map[module_key] = provider
    if model:
        next_runtime.module_model_map[module_key] = model
    if fallback_reason:
        next_runtime.module_fallback_reason_map[module_key] = fallback_reason
    if retry_hint:
        next_runtime.module_retry_hint_map[module_key] = retry_hint

    existing_items = {item.module_key: item for item in next_runtime.actual_usage_by_module}
    current = existing_items.get(module_key) or ModuleAiUsageSummary(module_key=module_key)  # type: ignore[arg-type]
    notes = list(current.notes)
    if note and note not in notes:
        notes.append(note)
    if fallback_reason and fallback_reason not in notes:
        notes.append(fallback_reason)
    next_cost = current.estimated_cost_usd
    if cost_usd is not None:
        next_cost = round((current.estimated_cost_usd or 0.0) + cost_usd, 6)
    updated = current.model_copy(
        update={
            "provider": provider or current.provider,
            "model": model or current.model,
            "request_count": current.request_count + (1 if usage is not None else 0),
            "input_tokens": current.input_tokens + (usage.input_tokens if usage is not None else 0),
            "output_tokens": current.output_tokens + (usage.output_tokens if usage is not None else 0),
            "total_tokens": current.total_tokens + (usage.total_tokens if usage is not None else 0),
            "estimated_cost_usd": next_cost,
            "usage_available": current.usage_available or usage is not None,
            "notes": notes[:6],
        }
    )
    existing_items[module_key] = updated
    next_runtime.actual_usage_by_module = [existing_items[key] for key in sorted(existing_items)]
    known_costs = [item.estimated_cost_usd for item in next_runtime.actual_usage_by_module if item.estimated_cost_usd is not None]
    next_runtime.actual_estimated_cost = round(sum(known_costs), 6) if known_costs else None
    return next_runtime
