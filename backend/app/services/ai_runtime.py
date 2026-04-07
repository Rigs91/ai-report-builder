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
_LOCAL_OLLAMA_PRESET_MODELS: dict[str, dict[str, str]] = {
    "local_fast_fallback": {
        "module2": "phi4:14b",
        "module3": "phi4:14b",
        "module4": "phi4:14b",
    },
    "local_ollama": {
        "module2": "phi4:14b",
        "module3": "phi4:14b",
        "module4": "phi4:14b",
    },
    "local_best_quality": {
        "module2": "qwen2.5:14b",
        "module3": "qwen2.5:14b",
        "module4": "qwen2.5:32b",
    },
}
DEFAULT_OLLAMA_KEEP_ALIVE = "15m"
DEFAULT_ACCEPTANCE_SEED = 20260405


@dataclass(frozen=True)
class OpenAiUsage:
    input_tokens: int
    output_tokens: int
    total_tokens: int


def _env(name: str) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else None


def _env_flag(name: str, default: bool = False) -> bool:
    value = _env(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def _launcher_env(module_key: str, suffix: str) -> str | None:
    module_name = module_key.strip().upper()
    return (
        _env(f"LAUNCHER_DESIRED_{module_name}_{suffix}")
        or _env(f"LAUNCHER_EFFECTIVE_{module_name}_{suffix}")
        or _env(f"LAUNCHER_{module_name}_{suffix}")
    )


def launcher_selected_provider(module_key: str) -> str | None:
    provider = _launcher_env(module_key, "PROVIDER")
    return provider.strip().lower() if provider else None


def local_ollama_model_for_module(module_key: str, fallback: str) -> str:
    launcher_provider = launcher_selected_provider(module_key)
    launcher_model = _launcher_env(module_key, "MODEL")
    if launcher_provider == "ollama" and launcher_model:
        return launcher_model
    preset_key = (_env("LAUNCHER_AI_PRESET") or "").strip().lower()
    preset_models = _LOCAL_OLLAMA_PRESET_MODELS.get(preset_key)
    if preset_models:
        return preset_models.get(module_key, fallback)
    return fallback


def launcher_module_is_locked_to_ollama(module_key: str) -> bool:
    return launcher_selected_provider(module_key) == "ollama"


def ollama_keep_alive() -> str:
    return _env("OLLAMA_KEEP_ALIVE") or DEFAULT_OLLAMA_KEEP_ALIVE


def acceptance_seed(default: int | None = DEFAULT_ACCEPTANCE_SEED) -> int | None:
    raw_value = _env("WORKFLOW_ACCEPTANCE_SEED") or _env("ACCEPTANCE_SEED")
    acceptance_mode = _env("WORKFLOW_ACCEPTANCE_MODE")
    enabled = (
        _env_flag("WORKFLOW_ACCEPTANCE_MODE")
        or _env_flag("PLAYWRIGHT_WORKFLOW_ACCEPTANCE")
        or (acceptance_mode is not None and acceptance_mode.strip().lower() not in {"0", "false", "no", "off"})
        or raw_value is not None
    )
    if not enabled:
        return None
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except ValueError:
        return default


def resolved_acceptance_seed(*explicit_env_names: str, default: int | None = DEFAULT_ACCEPTANCE_SEED) -> int | None:
    fallback_seed = acceptance_seed(default)
    for env_name in explicit_env_names:
        value = _env(env_name)
        if value is None:
            continue
        try:
            return int(value)
        except ValueError:
            return fallback_seed
    return fallback_seed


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
    fallback_reason_map: dict[str, str] = {}
    fallback_confirmed_map: dict[str, bool] = {}
    retry_hint_map: dict[str, str] = {}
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
        fallback_reason = _env(f"LAUNCHER_{module_key.upper()}_FALLBACK_REASON")
        retry_hint = _env(f"LAUNCHER_{module_key.upper()}_RETRY_HINT")
        if fallback_reason:
            fallback_reason_map[module_key] = fallback_reason
        if _env_flag(f"LAUNCHER_{module_key.upper()}_FALLBACK_CONFIRMED"):
            fallback_confirmed_map[module_key] = True
        if retry_hint:
            retry_hint_map[module_key] = retry_hint
    return AiRuntimeMetadata(
        launcher_selection=_env("LAUNCHER_AI_PRESET"),
        selection_source=_env("LAUNCHER_SELECTION_SOURCE"),
        desired_module_provider_map=desired_provider_map,
        desired_module_model_map=desired_model_map,
        module_provider_map=provider_map,
        module_model_map=model_map,
        module_fallback_reason_map=fallback_reason_map,
        module_fallback_confirmed_map=fallback_confirmed_map,
        module_retry_hint_map=retry_hint_map,
        cost_notes=[item for item in (_env("LAUNCHER_COST_NOTE"), _env("LAUNCHER_QUALITY_NOTE")) if item],
    )


def overlay_launcher_runtime(runtime: AiRuntimeMetadata | None, launcher_runtime: AiRuntimeMetadata | None = None) -> AiRuntimeMetadata:
    launch = launcher_runtime or launcher_runtime_from_env()
    if runtime is None:
        return launch

    merged = runtime.model_copy(deep=True)
    if launch.launcher_selection is not None:
        merged.launcher_selection = launch.launcher_selection
    if launch.selection_source is not None:
        merged.selection_source = launch.selection_source
    if launch.desired_module_provider_map:
        merged.desired_module_provider_map.update(launch.desired_module_provider_map)
    if launch.desired_module_model_map:
        merged.desired_module_model_map.update(launch.desired_module_model_map)
    if launch.module_provider_map:
        merged.module_provider_map.update(launch.module_provider_map)
    if launch.module_model_map:
        merged.module_model_map.update(launch.module_model_map)
    if launch.module_fallback_reason_map:
        merged.module_fallback_reason_map.update(launch.module_fallback_reason_map)
    if launch.module_fallback_confirmed_map:
        merged.module_fallback_confirmed_map.update(launch.module_fallback_confirmed_map)
    if launch.module_retry_hint_map:
        merged.module_retry_hint_map.update(launch.module_retry_hint_map)
    if launch.cost_notes:
        merged.cost_notes = list(launch.cost_notes)
    return merged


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
