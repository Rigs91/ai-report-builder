from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from typing import Literal

import httpx


DEFAULT_OPENAI_FALLBACK_MODEL = "gpt-5.1"
DEFAULT_OLLAMA_BACKUP_MODEL = "phi4:14b"

_OPENAI_PROBE_CACHE: dict[tuple[str, str], "ModelProbe"] = {}
_OLLAMA_PROBE_CACHE: dict[tuple[str, str], "ModelProbe"] = {}


@dataclass(frozen=True)
class ModelProbe:
    provider: str
    model_name: str | None
    available: bool
    issue_kind: Literal[
        "ready",
        "key_missing",
        "model_denied",
        "provider_unreachable",
        "provider_misconfigured",
        "unknown",
    ]
    message: str | None = None
    retry_hint: str | None = None


@dataclass(frozen=True)
class ProviderRuntimeResolution:
    desired_provider: str
    desired_model: str | None
    effective_provider: str | None
    effective_model: str | None
    status: Literal["ready", "downgraded", "fallback", "blocked"]
    compatibility_status: Literal["ready", "downgraded", "fallback", "blocked"]
    fallback_reason: str | None = None
    retry_hint: str | None = None


def _env(name: str) -> str | None:
    value = os.getenv(name)
    return value.strip() if value and value.strip() else None


def env_flag(name: str, default: bool = False) -> bool:
    value = _env(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


def normalize_provider(value: str | None, *, default: str) -> str:
    normalized = (value or default).strip().lower()
    if normalized not in {"openai", "ollama"}:
        raise ValueError("Unsupported provider. Use 'openai' or 'ollama'.")
    return normalized


def unique_models(*values: str | None) -> list[str]:
    ordered: list[str] = []
    for value in values:
        if not value:
            continue
        trimmed = value.strip()
        if trimmed and trimmed not in ordered:
            ordered.append(trimmed)
    return ordered


def format_provider_error(response: httpx.Response) -> str:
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


def _openai_cache_key(api_key: str, model_name: str) -> tuple[str, str]:
    return (hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16], model_name)


def _openai_probe_payload(model_name: str) -> dict[str, object]:
    return {
        "model": model_name,
        "input": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": "Compatibility probe. Reply briefly.",
                    }
                ],
            }
        ],
        "max_output_tokens": 16,
        "store": False,
    }


def probe_openai_model(
    *,
    api_key: str | None,
    model_name: str | None,
    timeout_seconds: float = 20.0,
    use_cache: bool = True,
) -> ModelProbe:
    if not api_key:
        return ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="key_missing",
            message="OpenAI API key is not configured.",
            retry_hint="Set OPENAI_API_KEY or run scripts/setup-openai.ps1, then retry.",
        )
    if not model_name:
        return ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="provider_misconfigured",
            message="OpenAI model is not configured.",
            retry_hint="Set OPENAI_MODEL or the module-specific OpenAI model before retrying.",
        )

    cache_key = _openai_cache_key(api_key, model_name)
    if use_cache and cache_key in _OPENAI_PROBE_CACHE:
        return _OPENAI_PROBE_CACHE[cache_key]

    endpoint = "https://api.openai.com/v1/responses"
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(
                endpoint,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=_openai_probe_payload(model_name),
            )
    except httpx.ConnectError:
        probe = ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="provider_unreachable",
            message="OpenAI is unavailable right now.",
            retry_hint="Retry when OpenAI is reachable, or prepare the Ollama backup path.",
        )
    except httpx.TimeoutException:
        probe = ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="provider_unreachable",
            message="OpenAI timed out while validating model access.",
            retry_hint="Retry when OpenAI responds, or prepare the Ollama backup path.",
        )
    except httpx.HTTPError as exc:
        probe = ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="provider_unreachable",
            message=f"OpenAI request failed: {exc}",
            retry_hint="Confirm OpenAI connectivity, then retry.",
        )
    else:
        if response.status_code < 400:
            probe = ModelProbe(
                provider="openai",
                model_name=model_name,
                available=True,
                issue_kind="ready",
            )
        else:
            message = format_provider_error(response)
            lowered = message.lower()
            if response.status_code in {401, 403} and ("api key" in lowered or "invalid_api_key" in lowered):
                probe = ModelProbe(
                    provider="openai",
                    model_name=model_name,
                    available=False,
                    issue_kind="key_missing",
                    message=message,
                    retry_hint="Repair OPENAI_API_KEY or run scripts/setup-openai.ps1, then retry.",
                )
            elif "model_not_found" in lowered or "does not have access to model" in lowered or response.status_code == 404:
                probe = ModelProbe(
                    provider="openai",
                    model_name=model_name,
                    available=False,
                    issue_kind="model_denied",
                    message=message,
                    retry_hint="Use a compatible OpenAI model such as gpt-5.1, or rely on the Ollama backup path.",
                )
            else:
                probe = ModelProbe(
                    provider="openai",
                    model_name=model_name,
                    available=False,
                    issue_kind="unknown",
                    message=message,
                    retry_hint="Confirm the OpenAI provider configuration, then retry.",
                )

    if use_cache:
        _OPENAI_PROBE_CACHE[cache_key] = probe
    return probe


def probe_ollama_model(
    *,
    base_url: str | None,
    model_name: str | None,
    timeout_seconds: float = 10.0,
    use_cache: bool = True,
) -> ModelProbe:
    if not base_url or not model_name:
        return ModelProbe(
            provider="ollama",
            model_name=model_name,
            available=False,
            issue_kind="provider_misconfigured",
            message="Ollama requires a base URL and model name.",
            retry_hint="Set OLLAMA_BASE_URL and the module's Ollama model, or run scripts/setup-ollama-backup.ps1.",
        )

    normalized_url = base_url.rstrip("/")
    cache_key = (normalized_url, model_name)
    if use_cache and cache_key in _OLLAMA_PROBE_CACHE:
        return _OLLAMA_PROBE_CACHE[cache_key]

    endpoint = f"{normalized_url}/api/tags"
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.get(endpoint)
            response.raise_for_status()
    except httpx.ConnectError:
        probe = ModelProbe(
            provider="ollama",
            model_name=model_name,
            available=False,
            issue_kind="provider_unreachable",
            message=f"Ollama is unavailable at {endpoint}.",
            retry_hint="Start Ollama or run scripts/setup-ollama-backup.ps1, then retry.",
        )
    except httpx.TimeoutException:
        probe = ModelProbe(
            provider="ollama",
            model_name=model_name,
            available=False,
            issue_kind="provider_unreachable",
            message=f"Ollama timed out at {endpoint}.",
            retry_hint="Wait for Ollama to respond, or rerun scripts/setup-ollama-backup.ps1.",
        )
    except httpx.HTTPError as exc:
        probe = ModelProbe(
            provider="ollama",
            model_name=model_name,
            available=False,
            issue_kind="provider_unreachable",
            message=f"Ollama request failed at {endpoint}: {exc}",
            retry_hint="Confirm the Ollama base URL and service health, then retry.",
        )
    else:
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        installed_names: list[str] = []
        models = payload.get("models")
        if isinstance(models, list):
            for item in models:
                if not isinstance(item, dict):
                    continue
                name = item.get("name") or item.get("model")
                if isinstance(name, str) and name.strip():
                    installed_names.append(name.strip())
        available = model_name in installed_names or any(name.startswith(f"{model_name}:") for name in installed_names)
        if available:
            probe = ModelProbe(
                provider="ollama",
                model_name=model_name,
                available=True,
                issue_kind="ready",
            )
        else:
            probe = ModelProbe(
                provider="ollama",
                model_name=model_name,
                available=False,
                issue_kind="model_denied",
                message=f"Ollama model '{model_name}' is not installed. Available models: [{', '.join(installed_names)}]",
                retry_hint="Install the configured Ollama model or run scripts/setup-ollama-backup.ps1, then retry.",
            )

    if use_cache:
        _OLLAMA_PROBE_CACHE[cache_key] = probe
    return probe


def unload_ollama_model(
    *,
    base_url: str | None,
    model_name: str | None,
    timeout_seconds: float = 10.0,
) -> bool:
    if not base_url or not model_name:
        return False

    endpoint = f"{base_url.rstrip('/')}/api/generate"
    try:
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(
                endpoint,
                json={
                    "model": model_name,
                    "keep_alive": 0,
                },
            )
            response.raise_for_status()
    except httpx.HTTPError:
        return False
    return True


def default_ollama_base_url(*names: str) -> str | None:
    for name in names:
        value = _env(name)
        if value:
            return value
    return "http://127.0.0.1:11434"


def resolve_runtime(
    *,
    desired_provider: str,
    desired_model: str | None,
    openai_api_key: str | None,
    openai_model_candidates: list[str],
    ollama_base_url: str | None,
    ollama_model: str | None,
    allow_ollama_fallback: bool = True,
    allow_openai_fallback: bool = True,
) -> ProviderRuntimeResolution:
    provider = normalize_provider(desired_provider, default="openai")
    desired_model = desired_model.strip() if desired_model else None
    openai_candidates = unique_models(*openai_model_candidates, DEFAULT_OPENAI_FALLBACK_MODEL)
    if provider == "openai":
        last_openai_probe: ModelProbe | None = None
        for candidate_model in openai_candidates:
            probe = probe_openai_model(api_key=openai_api_key, model_name=candidate_model)
            if probe.available:
                requested_model = desired_model or openai_candidates[0]
                is_requested_model = candidate_model == requested_model
                return ProviderRuntimeResolution(
                    desired_provider=provider,
                    desired_model=requested_model,
                    effective_provider="openai",
                    effective_model=candidate_model,
                    status="ready" if is_requested_model else "downgraded",
                    compatibility_status="ready" if is_requested_model else "downgraded",
                    fallback_reason=None
                    if is_requested_model
                    else f"OpenAI model '{requested_model}' is unavailable to this project. Using '{candidate_model}' instead.",
                    retry_hint=None
                    if is_requested_model
                    else "Run scripts/setup-openai.ps1 to save the compatible OpenAI model, or keep using this run-scoped downgrade.",
                )
            last_openai_probe = probe

        if allow_ollama_fallback:
            ollama_probe = probe_ollama_model(base_url=ollama_base_url, model_name=ollama_model)
            if ollama_probe.available:
                return ProviderRuntimeResolution(
                    desired_provider=provider,
                    desired_model=desired_model or (openai_candidates[0] if openai_candidates else None),
                    effective_provider="ollama",
                    effective_model=ollama_model,
                    status="fallback",
                    compatibility_status="fallback",
                    fallback_reason=(last_openai_probe.message if last_openai_probe else None)
                    or "OpenAI is unavailable, so the Ollama backup handled this run.",
                    retry_hint="OpenAI is unavailable or this project cannot access the requested model. The Ollama backup handled this run.",
                )

        blocked_reason = (last_openai_probe.message if last_openai_probe else None) or "OpenAI is unavailable."
        retry_hint = (
            last_openai_probe.retry_hint
            if last_openai_probe and last_openai_probe.retry_hint
            else "Repair the OpenAI setup or run scripts/setup-ollama-backup.ps1, then retry."
        )
        return ProviderRuntimeResolution(
            desired_provider=provider,
            desired_model=desired_model or (openai_candidates[0] if openai_candidates else None),
            effective_provider=None,
            effective_model=None,
            status="blocked",
            compatibility_status="blocked",
            fallback_reason=blocked_reason,
            retry_hint=retry_hint,
        )

    ollama_probe = probe_ollama_model(base_url=ollama_base_url, model_name=ollama_model)
    if ollama_probe.available:
        return ProviderRuntimeResolution(
            desired_provider=provider,
            desired_model=desired_model or ollama_model,
            effective_provider="ollama",
            effective_model=ollama_model,
            status="ready",
            compatibility_status="ready",
        )

    if not allow_openai_fallback:
        blocked_reason = ollama_probe.message or "Ollama is unavailable."
        retry_hint = ollama_probe.retry_hint or "Confirm the local Ollama runtime and requested model are available, then retry."
        return ProviderRuntimeResolution(
            desired_provider=provider,
            desired_model=desired_model or ollama_model,
            effective_provider=None,
            effective_model=None,
            status="blocked",
            compatibility_status="blocked",
            fallback_reason=blocked_reason,
            retry_hint=retry_hint,
        )

    last_openai_probe = None
    for candidate_model in openai_candidates:
        probe = probe_openai_model(api_key=openai_api_key, model_name=candidate_model)
        if probe.available:
            return ProviderRuntimeResolution(
                desired_provider=provider,
                desired_model=desired_model or ollama_model,
                effective_provider="openai",
                effective_model=candidate_model,
                status="fallback",
                compatibility_status="fallback",
                fallback_reason=ollama_probe.message,
                retry_hint="Ollama was unavailable, so OpenAI handled this run.",
            )
        last_openai_probe = probe

    blocked_reason = " ".join(part for part in [ollama_probe.message, last_openai_probe.message if last_openai_probe else None] if part)
    retry_hint = (
        last_openai_probe.retry_hint
        if last_openai_probe and last_openai_probe.retry_hint
        else ollama_probe.retry_hint
    ) or "Prepare either OpenAI or the Ollama backup path, then retry."
    return ProviderRuntimeResolution(
        desired_provider=provider,
        desired_model=desired_model or ollama_model,
        effective_provider=None,
        effective_model=None,
        status="blocked",
        compatibility_status="blocked",
        fallback_reason=blocked_reason,
        retry_hint=retry_hint,
    )
