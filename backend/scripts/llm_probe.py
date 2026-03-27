from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.services import provider_runtime, repair_strategist, report_contract_planner, report_writer


def _status_for_resolution(
    *,
    desired_provider: str | None,
    desired_model: str | None,
    effective_provider: str | None,
    effective_model: str | None,
    fallback_reason: str | None,
) -> str:
    if not effective_provider or not effective_model:
        return "blocked"
    if not fallback_reason:
        return "ready"
    if desired_provider == effective_provider and desired_model != effective_model:
        return "downgraded"
    if desired_provider == effective_provider and desired_model == effective_model:
        return "ready"
    return "fallback"


def _module2_resolution() -> dict[str, Any]:
    resolution = repair_strategist.resolve_repair_strategist_provider()
    return {
        "module": "module2",
        "status": _status_for_resolution(
            desired_provider=resolution.preferred_provider,
            desired_model=resolution.preferred_model,
            effective_provider=resolution.effective_provider,
            effective_model=resolution.effective_model,
            fallback_reason=resolution.fallback_reason,
        ),
        "desired_provider": resolution.preferred_provider,
        "desired_model": resolution.preferred_model,
        "effective_provider": resolution.effective_provider,
        "effective_model": resolution.effective_model,
        "fallback_reason": resolution.fallback_reason,
        "retry_hint": resolution.retry_hint,
    }


def _module3_resolution() -> dict[str, Any]:
    planner = report_contract_planner.create_report_contract_planner_provider()
    desired_provider = getattr(planner, "preferred_provider", planner.provider_name)
    desired_model = getattr(planner, "preferred_model", planner.model_name)
    effective_provider = getattr(planner, "effective_provider", planner.provider_name)
    effective_model = getattr(planner, "effective_model", planner.model_name)
    fallback_reason = getattr(planner, "fallback_reason", None)
    retry_hint = getattr(planner, "retry_hint", None)
    return {
        "module": "module3",
        "status": _status_for_resolution(
            desired_provider=desired_provider,
            desired_model=desired_model,
            effective_provider=effective_provider,
            effective_model=effective_model,
            fallback_reason=fallback_reason,
        ),
        "desired_provider": desired_provider,
        "desired_model": desired_model,
        "effective_provider": effective_provider,
        "effective_model": effective_model,
        "fallback_reason": fallback_reason,
        "retry_hint": retry_hint,
    }


def _module4_resolution() -> dict[str, Any]:
    writer = report_writer.create_report_writer_provider()
    desired_provider = getattr(writer, "preferred_provider", writer.provider_name)
    desired_model = getattr(writer, "preferred_model", writer.model_name)
    effective_provider = getattr(writer, "effective_provider", writer.provider_name)
    effective_model = getattr(writer, "effective_model", writer.model_name)
    fallback_reason = getattr(writer, "fallback_reason", None)
    retry_hint = getattr(writer, "retry_hint", None)
    return {
        "module": "module4",
        "status": _status_for_resolution(
            desired_provider=desired_provider,
            desired_model=desired_model,
            effective_provider=effective_provider,
            effective_model=effective_model,
            fallback_reason=fallback_reason,
        ),
        "desired_provider": desired_provider,
        "desired_model": desired_model,
        "effective_provider": effective_provider,
        "effective_model": effective_model,
        "fallback_reason": fallback_reason,
        "retry_hint": retry_hint,
    }


def _resolution_for_module(module: str) -> dict[str, Any]:
    if module == "module2":
        return _module2_resolution()
    if module == "module3":
        return _module3_resolution()
    if module == "module4":
        return _module4_resolution()
    raise ValueError(f"Unsupported module '{module}'.")


def _smoke_for_module(module: str) -> dict[str, Any]:
    resolution = _resolution_for_module(module)
    if resolution["status"] == "blocked":
        return resolution

    if module == "module2":
        smoke = repair_strategist.smoke_test_repair_strategist()
        resolution["smoke_status"] = smoke.strategy_status
        resolution["summary"] = list(smoke.strategy_summary[:4])
        if smoke.strategy_status == "blocked":
            resolution["status"] = "blocked"
            resolution["fallback_reason"] = "Module 2 strategist smoke test returned a blocked result."
    elif module == "module3":
        smoke = report_contract_planner.smoke_test_report_contract_planner()
        resolution["smoke_status"] = smoke.status
        resolution["summary"] = list(smoke.what_i_heard[:2]) + list(smoke.what_will_be_built[:2])
        if smoke.status == "blocked":
            resolution["status"] = "blocked"
            resolution["fallback_reason"] = "Module 3 planner smoke test returned a blocked result."
    elif module == "module4":
        smoke = report_writer.smoke_test_report_writer()
        resolution["smoke_status"] = "ready"
        resolution["summary"] = list(smoke.executive_summary[:2]) + list(smoke.quality_notes[:2])
    else:
        raise ValueError(f"Unsupported module '{module}'.")
    return resolution


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--module", choices=("module2", "module3", "module4"), required=True)
    parser.add_argument("--mode", choices=("resolve", "smoke"), default="resolve")
    args = parser.parse_args()

    try:
        payload = _resolution_for_module(args.module) if args.mode == "resolve" else _smoke_for_module(args.module)
    except Exception as exc:  # noqa: BLE001 - probe must serialize failures cleanly
        retry_hint = getattr(exc, "retry_hint", None)
        payload = {
            "module": args.module,
            "status": "blocked",
            "desired_provider": os.getenv(f"{args.module.upper()}_LLM_PROVIDER"),
            "desired_model": None,
            "effective_provider": None,
            "effective_model": None,
            "fallback_reason": str(exc),
            "retry_hint": retry_hint,
        }

    print(json.dumps(payload))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
