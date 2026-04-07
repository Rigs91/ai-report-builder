from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services import profiling, repair, repair_strategist as repair_strategist_service  # noqa: E402
from app.services.repair_strategist import OllamaRepairStrategist  # noqa: E402


DEFAULT_MODELS = ["phi4:14b", "qwen2.5:14b", "gpt-oss:20b"]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_stamp() -> str:
    return utc_now().strftime("%Y%m%d-%H%M%S")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark the Module 2 Ollama strategist against a real workbook request."
    )
    parser.add_argument(
        "--workbook",
        default=str(REPO_ROOT / "sample datasets" / "healthcare_showcase_1000.xlsx"),
        help="Path to the workbook to use as the benchmark input.",
    )
    parser.add_argument(
        "--models",
        nargs="+",
        default=DEFAULT_MODELS,
        help="Ollama model names to benchmark.",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=3,
        help="Number of strategist attempts per model.",
    )
    parser.add_argument(
        "--preferred-domain",
        default="healthcare",
        help="Preferred domain to force during profiling.",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        help="Ollama base URL.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(os.getenv("OLLAMA_TIMEOUT_SECONDS", "180")),
        help="Timeout passed to the Ollama strategist client.",
    )
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / "data" / "logs" / "benchmarks" / "module2-ollama"),
        help="Directory under which timestamped benchmark output will be written.",
    )
    return parser.parse_args()


def _load_request(workbook_path: Path, preferred_domain: str) -> tuple[Any, Any, list[Any], Any, Any, dict[str, Any]]:
    loaded = profiling.load_dataset(workbook_path, preferred_domain=preferred_domain)
    profile = profiling.build_profile(
        "ollama-benchmark-session",
        loaded,
        preferred_domain=preferred_domain,
        domain_locked_by_user=True,
    )
    safe_actions = [
        repair._enrich_action(action, loaded.dataframe, profile)  # noqa: SLF001
        for action in profile.repair_handoff.safe_recommendations
    ]
    review_actions = [
        repair._enrich_action(action, loaded.dataframe, profile)  # noqa: SLF001
        for action in profile.repair_handoff.review_required
    ]
    candidate_actions = safe_actions + review_actions
    strategy_slate = repair._build_strategy_slate(profile, candidate_actions)  # noqa: SLF001
    request = repair._build_strategy_request(profile, candidate_actions, strategy_slate)  # noqa: SLF001
    system_prompt, user_prompt = repair_strategist_service._build_prompt(request)  # noqa: SLF001
    profile_json_bytes = len(profile.model_dump_json().encode("utf-8"))
    request_json_bytes = len(request.model_dump_json().encode("utf-8"))
    candidate_actions_bytes = len(
        json.dumps(
            [item.model_dump(mode="json") for item in request.candidate_actions],
            separators=(",", ":"),
        ).encode("utf-8")
    )
    request_metrics = {
        "profile_json_bytes": profile_json_bytes,
        "request_json_bytes": request_json_bytes,
        "request_to_profile_ratio": round(request_json_bytes / max(profile_json_bytes, 1), 4),
        "user_prompt_bytes": len(user_prompt.encode("utf-8")),
        "system_prompt_bytes": len(system_prompt.encode("utf-8")),
        "candidate_actions_bytes": candidate_actions_bytes,
        "candidate_action_bytes_per_action": round(candidate_actions_bytes / max(len(request.candidate_actions), 1), 1),
        "strategist_action_count": len(request.candidate_actions),
        "omitted_action_count": request.omitted_action_count,
        "omitted_safe_action_count": request.omitted_safe_action_count,
        "omitted_review_action_count": request.omitted_review_action_count,
        "preblocked_action_count": request.preblocked_action_count,
        "analyze_summary_count": len(request.analyze_summary),
        "blocked_item_count": len(request.blocked_items),
        "ambiguous_item_count": len(request.ambiguous_items),
    }
    return loaded, profile, candidate_actions, strategy_slate, request, request_metrics


def _model_size_hint(model_name: str) -> float:
    match = re.search(r":(\d+(?:\.\d+)?)b$", model_name.lower())
    if not match:
        return float("inf")
    return float(match.group(1))


def _guardrail_downgraded(raw_result: Any, sanitized_result: Any) -> bool:
    adjustment_text = "deterministic guardrails"
    combined_notes = [
        *sanitized_result.blocked_rationales,
        *sanitized_result.notes,
        *sanitized_result.strategy_summary,
    ]
    return any(adjustment_text in note.lower() for note in combined_notes)


def _run_single_benchmark(
    *,
    model_name: str,
    base_url: str,
    timeout_seconds: float,
    profile: Any,
    candidate_actions: list[Any],
    strategy_slate: Any,
    request: Any,
    baseline: dict[str, Any],
    run_index: int,
) -> dict[str, Any]:
    started_at = utc_now()
    result: dict[str, Any] = {
        "model": model_name,
        "run_index": run_index,
        "started_at": started_at.isoformat(),
        **baseline,
    }
    try:
        os.environ["MODULE2_LLM_PROVIDER"] = "ollama"
        os.environ["OLLAMA_BASE_URL"] = base_url
        os.environ["OLLAMA_MODEL"] = model_name
        os.environ["OLLAMA_TIMEOUT_SECONDS"] = str(timeout_seconds)
        provider = OllamaRepairStrategist(base_url=base_url, model_name=model_name)
        started = time.perf_counter()
        raw_result = provider.generate_strategy(request)
        elapsed = time.perf_counter() - started
        sanitized = repair._sanitize_strategy_result(profile, strategy_slate.selected_actions, raw_result)  # noqa: SLF001
        sanitized = repair._finalize_strategy_result(sanitized, candidate_actions, strategy_slate)  # noqa: SLF001
        validation_passed = True
        validation_error = None
        try:
            repair._validate_strategy_result(profile, candidate_actions, sanitized)  # noqa: SLF001
        except Exception as exc:  # pragma: no cover - benchmark path only
            validation_passed = False
            validation_error = str(exc)

        actions = repair._apply_strategy(candidate_actions, sanitized) if validation_passed else []  # noqa: SLF001
        guardrail_downgraded = _guardrail_downgraded(raw_result, sanitized)
        non_empty_plan = bool(actions)
        usable_for_demo = (
            validation_passed
            and not guardrail_downgraded
            and sanitized.strategy_status == "ready"
            and non_empty_plan
            and bool(sanitized.grouped_themes)
            and len(sanitized.recommended_action_ids) > 0
        )

        result.update(
            {
                "elapsed_seconds": round(elapsed, 3),
                "schema_valid": True,
                "validation_passed": validation_passed,
                "error": validation_error,
                "strategy_status": sanitized.strategy_status,
                "raw_strategy_status": raw_result.strategy_status,
                "recommended_count": len(sanitized.recommended_action_ids),
                "review_required_count": len(sanitized.review_required_action_ids),
                "blocked_count": len(sanitized.blocked_action_ids),
                "theme_count": len(sanitized.grouped_themes),
                "guardrail_downgraded": guardrail_downgraded,
                "non_empty_plan": non_empty_plan,
                "usable_for_demo": usable_for_demo,
                "strategy_summary_head": sanitized.strategy_summary[:2],
                "notes_head": sanitized.notes[:3],
                "blocked_rationales_head": sanitized.blocked_rationales[:3],
            }
        )
    except Exception as exc:  # pragma: no cover - benchmark path only
        result.update(
            {
                "elapsed_seconds": None,
                "schema_valid": False,
                "validation_passed": False,
                "error": str(exc),
                "strategy_status": "error",
                "raw_strategy_status": None,
                "recommended_count": 0,
                "review_required_count": 0,
                "blocked_count": 0,
                "theme_count": 0,
                "guardrail_downgraded": False,
                "non_empty_plan": False,
                "usable_for_demo": False,
                "strategy_summary_head": [],
                "notes_head": [],
                "blocked_rationales_head": [],
            }
        )
    return result


def _aggregate_model(model_name: str, runs: list[dict[str, Any]]) -> dict[str, Any]:
    latency_values = [run["elapsed_seconds"] for run in runs if isinstance(run["elapsed_seconds"], (int, float))]
    schema_valid_runs = sum(1 for run in runs if run["schema_valid"])
    validation_passed_runs = sum(1 for run in runs if run["validation_passed"])
    guardrail_downgraded_runs = sum(1 for run in runs if run["guardrail_downgraded"])
    blocked_runs = sum(1 for run in runs if run["strategy_status"] == "blocked")
    non_empty_plan_runs = sum(1 for run in runs if run["non_empty_plan"])
    usable_runs = sum(1 for run in runs if run["usable_for_demo"])
    median_latency = round(statistics.median(latency_values), 3) if latency_values else None
    return {
        "model": model_name,
        "runs": len(runs),
        "schema_valid_runs": schema_valid_runs,
        "validation_passed_runs": validation_passed_runs,
        "guardrail_downgraded_runs": guardrail_downgraded_runs,
        "blocked_runs": blocked_runs,
        "non_empty_plan_runs": non_empty_plan_runs,
        "usable_for_demo_runs": usable_runs,
        "median_latency_seconds": median_latency,
        "min_latency_seconds": round(min(latency_values), 3) if latency_values else None,
        "max_latency_seconds": round(max(latency_values), 3) if latency_values else None,
        "median_recommended_count": statistics.median([run["recommended_count"] for run in runs]) if runs else 0,
        "median_review_required_count": statistics.median([run["review_required_count"] for run in runs]) if runs else 0,
        "median_blocked_count": statistics.median([run["blocked_count"] for run in runs]) if runs else 0,
        "median_theme_count": statistics.median([run["theme_count"] for run in runs]) if runs else 0,
        "median_ms_per_kb_prompt": (
            round((median_latency * 1000) / max((runs[0]["user_prompt_bytes"] / 1024), 0.001), 1)
            if latency_values and runs
            else None
        ),
        "strictly_eligible": usable_runs == len(runs),
        "size_hint_b": _model_size_hint(model_name),
    }


def _pick_winner(aggregates: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    eligible = [item for item in aggregates if item["strictly_eligible"]]
    if not eligible:
        ranked = sorted(
            aggregates,
            key=lambda item: (
                item["runs"] - item["schema_valid_runs"],
                item["runs"] - item["validation_passed_runs"],
                item["guardrail_downgraded_runs"],
                item["runs"] - item["non_empty_plan_runs"],
                item["blocked_runs"],
                -(item["usable_for_demo_runs"]),
                math.inf if item["median_latency_seconds"] is None else item["median_latency_seconds"],
                item["size_hint_b"],
            ),
        )
        return ranked[0] if ranked else None, "No model met the strict winner gate; selected the least-bad benchmark result."

    eligible = sorted(
        eligible,
        key=lambda item: (
            math.inf if item["median_latency_seconds"] is None else item["median_latency_seconds"],
            item["size_hint_b"],
        ),
    )
    best = eligible[0]
    best_latency = best["median_latency_seconds"]
    if best_latency is not None:
        comparable = [
            item
            for item in eligible
            if item["median_latency_seconds"] is not None
            and item["median_latency_seconds"] <= best_latency * 1.15
        ]
        comparable.sort(key=lambda item: (item["size_hint_b"], item["median_latency_seconds"]))
        best = comparable[0]
    return best, "Winner selected from models with zero invalid, blocked, or guardrail-downgraded runs."


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _write_runs_jsonl(path: Path, runs: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for run in runs:
            handle.write(json.dumps(run) + "\n")


def _summary_markdown(
    *,
    workbook_path: Path,
    baseline: dict[str, Any],
    aggregates: list[dict[str, Any]],
    winner: dict[str, Any] | None,
    winner_note: str,
) -> str:
    lines = [
        "# Module 2 Ollama Benchmark",
        "",
        f"- Workbook: `{workbook_path}`",
        f"- Selected sheet: `{baseline['selected_sheet']}`",
        f"- Extract family: `{baseline['extract_family']}`",
        f"- Row meaning: `{baseline['row_meaning']}`",
        f"- Candidate actions: `{baseline['candidate_action_count']}`",
        f"- Strategist slate actions: `{baseline['strategist_action_count']}`",
        f"- Safe actions: `{baseline['safe_action_count']}`",
        f"- Review actions: `{baseline['review_action_count']}`",
        f"- Omitted actions: `{baseline['omitted_action_count']}`",
        f"- Preblocked actions: `{baseline['preblocked_action_count']}`",
        f"- Request/Profile ratio: `{baseline['request_to_profile_ratio']}`",
        f"- Protected fields: `{', '.join(baseline['protected_fields'][:12])}`",
        "",
        "## Model Results",
        "",
        "| Model | Usable Runs | Schema Valid | Validation Passed | Guardrail Downgrades | Blocked Runs | Median Latency (s) | Median ms/KB prompt |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in aggregates:
        lines.append(
            "| {model} | {usable_for_demo_runs}/{runs} | {schema_valid_runs}/{runs} | {validation_passed_runs}/{runs} | {guardrail_downgraded_runs} | {blocked_runs} | {median_latency_seconds} | {median_ms_per_kb_prompt} |".format(
                **item
            )
        )
    lines.extend(
        [
            "",
            "## Winner",
            "",
            winner_note,
            "",
            json.dumps(winner, indent=2) if winner else "No winner selected.",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    args = parse_args()
    workbook_path = Path(args.workbook)
    if not workbook_path.exists():
        raise SystemExit(f"Workbook not found: {workbook_path}")

    output_dir = Path(args.output_root) / utc_stamp()
    output_dir.mkdir(parents=True, exist_ok=True)

    loaded, profile, candidate_actions, strategy_slate, request, request_metrics = _load_request(
        workbook_path,
        args.preferred_domain,
    )
    baseline = {
        "workbook_path": str(workbook_path),
        "dataset_name": profile.dataset_name,
        "preferred_domain": profile.preferred_domain,
        "selected_sheet": loaded.selected_sheet,
        "supporting_sheets": profile.ingestion_audit.supporting_sheets,
        "extract_family": profile.extract_family,
        "row_meaning": profile.row_meaning,
        "candidate_action_count": len(candidate_actions),
        "safe_action_count": len(profile.repair_handoff.safe_recommendations),
        "review_action_count": len(profile.repair_handoff.review_required),
        "protected_fields": profile.protected_fields,
        **request_metrics,
    }

    print(f"[benchmark] workbook={workbook_path}", flush=True)
    print(
        f"[benchmark] selected_sheet={loaded.selected_sheet} extract_family={profile.extract_family} row_meaning={profile.row_meaning}",
        flush=True,
    )
    print(
        "[benchmark] candidate_actions={candidate_count} strategist_actions={strategist_count} omitted={omitted_count} "
        "request_bytes={request_bytes} ratio={ratio} protected_fields={protected_fields} output_dir={output_dir}".format(
            candidate_count=len(candidate_actions),
            strategist_count=request_metrics["strategist_action_count"],
            omitted_count=request_metrics["omitted_action_count"],
            request_bytes=request_metrics["request_json_bytes"],
            ratio=request_metrics["request_to_profile_ratio"],
            protected_fields=len(profile.protected_fields),
            output_dir=output_dir,
        ),
        flush=True,
    )

    runs: list[dict[str, Any]] = []
    for model_name in args.models:
        for run_index in range(1, args.runs + 1):
            print(f"[benchmark] model={model_name} run={run_index}/{args.runs}", flush=True)
            run = _run_single_benchmark(
                model_name=model_name,
                base_url=args.base_url,
                timeout_seconds=args.timeout_seconds,
                profile=profile,
                candidate_actions=candidate_actions,
                strategy_slate=strategy_slate,
                request=request,
                baseline=baseline,
                run_index=run_index,
            )
            runs.append(run)
            print(
                "[benchmark] result model={model} run={run_index} schema_valid={schema_valid} "
                "status={strategy_status} usable_for_demo={usable_for_demo} elapsed={elapsed_seconds}".format(**run),
                flush=True,
            )

    aggregates = [
        _aggregate_model(model_name, [run for run in runs if run["model"] == model_name])
        for model_name in args.models
    ]
    winner, winner_note = _pick_winner(aggregates)
    summary_payload = {
        "generated_at": utc_now().isoformat(),
        "baseline": baseline,
        "aggregates": aggregates,
        "winner": winner,
        "winner_note": winner_note,
    }

    _write_json(output_dir / "summary.json", summary_payload)
    _write_runs_jsonl(output_dir / "runs.jsonl", runs)
    (output_dir / "summary.md").write_text(
        _summary_markdown(
            workbook_path=workbook_path,
            baseline=baseline,
            aggregates=aggregates,
            winner=winner,
            winner_note=winner_note,
        ),
        encoding="utf-8",
    )

    print(f"[benchmark] winner={winner['model'] if winner else 'none'}", flush=True)
    print(f"[benchmark] summary={output_dir / 'summary.json'}", flush=True)
    print(f"[benchmark] markdown={output_dir / 'summary.md'}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
