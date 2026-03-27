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

from fastapi.testclient import TestClient


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app  # noqa: E402


DEFAULT_MODELS = ["phi4:14b", "gpt-oss:20b", "qwen3:30b"]
DEFAULT_PROMPT = (
    "Show encounter volume, financial exposure, and payer mix trends for leadership review."
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_stamp() -> str:
    return utc_now().strftime("%Y%m%d-%H%M%S")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark the Module 3 report-contract planner against a real workbook flow."
    )
    parser.add_argument(
        "--workbook",
        default=r"C:\Users\Owner\Downloads\synthetic_ehr_sql_extract_messy_5000.xlsx",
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
        default=1,
        help="Number of contract-draft attempts per model.",
    )
    parser.add_argument(
        "--prompt",
        default=DEFAULT_PROMPT,
        help="Business question used to draft the report contract.",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=float(os.getenv("MODULE3_LLM_TIMEOUT_SECONDS", "180")),
        help="Per-run wait window for contract drafting.",
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("MODULE3_OLLAMA_BASE_URL") or os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        help="Ollama base URL.",
    )
    parser.add_argument(
        "--output-root",
        default=str(REPO_ROOT / "data" / "logs" / "benchmarks" / "module3-ollama"),
        help="Directory under which timestamped benchmark output will be written.",
    )
    return parser.parse_args()


def _model_size_hint(model_name: str) -> float:
    match = re.search(r":(\d+(?:\.\d+)?)b$", model_name.lower())
    if not match:
        return float("inf")
    return float(match.group(1))


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _write_runs_jsonl(path: Path, runs: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for run in runs:
            handle.write(json.dumps(run) + "\n")


def _approve_default_actions(actions: list[dict[str, Any]]) -> list[dict[str, str]]:
    decisions: list[dict[str, str]] = []
    for action in actions:
        decisions.append(
            {
                "action_id": action["action_id"],
                "decision": "defer" if action.get("requires_review") else "apply",
            }
        )
    return decisions


def _prepare_session(client: TestClient, workbook_path: Path) -> tuple[str, dict[str, Any]]:
    session_id = client.post("/api/sessions").json()["session"]["session_id"]
    with workbook_path.open("rb") as handle:
        upload = client.post(
            f"/api/sessions/{session_id}/upload",
            files={
                "file": (
                    workbook_path.name,
                    handle,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    upload.raise_for_status()
    profile = client.get(f"/api/sessions/{session_id}/profile")
    profile.raise_for_status()
    repair_plan = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_plan.raise_for_status()
    repair_payload = repair_plan.json()
    approval = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": _approve_default_actions(repair_payload["repair_plan"]["actions"])},
    )
    approval.raise_for_status()
    semantic = client.get(f"/api/sessions/{session_id}/semantic-model")
    semantic.raise_for_status()
    snapshot = client.get(f"/api/sessions/{session_id}").json()
    baseline = {
        "session_id": session_id,
        "dataset_name": snapshot.get("profile", {}).get("dataset_name"),
        "selected_sheet": snapshot.get("session", {}).get("selected_sheet"),
        "extract_family": snapshot.get("profile", {}).get("extract_family"),
        "row_meaning": snapshot.get("profile", {}).get("row_meaning"),
        "safe_field_count": len(snapshot.get("working_layer_summary", {}).get("modeling_safe_fields") or []),
        "restricted_field_count": len(snapshot.get("working_layer_summary", {}).get("restricted_fields") or []),
        "protected_field_count": len(snapshot.get("working_layer_summary", {}).get("protected_fields") or []),
        "semantic_entity": snapshot.get("semantic_model", {}).get("entity_name"),
        "semantic_grain": snapshot.get("semantic_model", {}).get("grain"),
    }
    return session_id, baseline


def _poll_until_settled(
    client: TestClient,
    session_id: str,
    timeout_seconds: float,
) -> dict[str, Any]:
    deadline = time.perf_counter() + timeout_seconds
    latest = client.get(f"/api/sessions/{session_id}").json()
    while time.perf_counter() < deadline:
        latest = client.get(f"/api/sessions/{session_id}").json()
        status = (latest.get("report_contract") or {}).get("status")
        if status and status != "drafting":
            return latest
        time.sleep(1)
    return latest


def _run_single_benchmark(
    *,
    client: TestClient,
    session_id: str,
    model_name: str,
    base_url: str,
    prompt: str,
    timeout_seconds: float,
    baseline: dict[str, Any],
    run_index: int,
) -> dict[str, Any]:
    started_at = utc_now()
    run: dict[str, Any] = {
        **baseline,
        "model": model_name,
        "run_index": run_index,
        "started_at": started_at.isoformat(),
    }
    previous_provider = os.environ.get("MODULE3_LLM_PROVIDER")
    previous_base_url = os.environ.get("MODULE3_OLLAMA_BASE_URL")
    previous_model = os.environ.get("MODULE3_OLLAMA_MODEL")
    previous_timeout = os.environ.get("MODULE3_LLM_TIMEOUT_SECONDS")
    try:
        os.environ["MODULE3_LLM_PROVIDER"] = "ollama"
        os.environ["MODULE3_OLLAMA_BASE_URL"] = base_url
        os.environ["MODULE3_OLLAMA_MODEL"] = model_name
        os.environ["MODULE3_LLM_TIMEOUT_SECONDS"] = str(timeout_seconds)

        started = time.perf_counter()
        response = client.post(
            f"/api/sessions/{session_id}/report-contract/draft",
            json={"prompt": prompt},
        )
        response.raise_for_status()
        settled = _poll_until_settled(client, session_id, timeout_seconds)
        elapsed = time.perf_counter() - started

        contract = settled.get("report_contract") or {}
        run_state = settled.get("run_state") or {}
        contract_status = contract.get("status")
        confirm_status_code = None
        generate_status_code = None
        confirmed_contract_status = None
        report_archetype = None

        if contract_status in {"draft", "needs_input"}:
            confirm_response = client.post(f"/api/sessions/{session_id}/report-contract/confirm", json={})
            confirm_status_code = confirm_response.status_code
            if confirm_response.headers.get("content-type", "").startswith("application/json"):
                confirmed_payload = confirm_response.json()
                confirmed_contract_status = (confirmed_payload.get("report_contract") or {}).get("status")
                if confirm_response.status_code < 400:
                    generate_response = client.post(f"/api/sessions/{session_id}/generate-report")
                    generate_status_code = generate_response.status_code
                    if generate_response.headers.get("content-type", "").startswith("application/json"):
                        generated_payload = generate_response.json()
                        report_archetype = (generated_payload.get("report_plan") or {}).get("archetype")

        follow_up_questions = contract.get("follow_up_questions") or []
        quality_notes = contract.get("quality_notes") or []
        field_complete = bool(
            contract.get("primary_measure")
            and (contract.get("primary_dimension") or contract.get("primary_time_field"))
        )
        useful_contract = (
            contract_status in {"draft", "needs_input", "confirmed"}
            and field_complete
            and bool(contract.get("recommended_archetype"))
        )

        run.update(
            {
                "elapsed_seconds": round(elapsed, 3),
                "draft_http_status": response.status_code,
                "contract_status": contract_status,
                "run_state_status": run_state.get("status"),
                "progress_phase": run_state.get("progress_phase"),
                "primary_measure": contract.get("primary_measure"),
                "comparison_measure": contract.get("comparison_measure"),
                "primary_dimension": contract.get("primary_dimension"),
                "primary_time_field": contract.get("primary_time_field"),
                "recommended_archetype": contract.get("recommended_archetype"),
                "analysis_type": contract.get("analysis_type"),
                "audience": contract.get("audience"),
                "follow_up_question_count": len(follow_up_questions),
                "quality_note_count": len(quality_notes),
                "follow_up_questions_head": follow_up_questions[:3],
                "quality_notes_head": quality_notes[:3],
                "field_complete": field_complete,
                "confirm_status_code": confirm_status_code,
                "confirmed_contract_status": confirmed_contract_status,
                "generate_status_code": generate_status_code,
                "report_archetype": report_archetype,
                "useful_contract": useful_contract,
                "report_ready": generate_status_code == 200,
            }
        )
    except Exception as exc:  # pragma: no cover - benchmark path only
        run.update(
            {
                "elapsed_seconds": None,
                "draft_http_status": None,
                "contract_status": "error",
                "run_state_status": "error",
                "progress_phase": None,
                "primary_measure": None,
                "comparison_measure": None,
                "primary_dimension": None,
                "primary_time_field": None,
                "recommended_archetype": None,
                "analysis_type": None,
                "audience": None,
                "follow_up_question_count": 0,
                "quality_note_count": 0,
                "follow_up_questions_head": [],
                "quality_notes_head": [str(exc)],
                "field_complete": False,
                "confirm_status_code": None,
                "confirmed_contract_status": None,
                "generate_status_code": None,
                "report_archetype": None,
                "useful_contract": False,
                "report_ready": False,
                "error": str(exc),
            }
        )
    finally:
        if previous_provider is None:
            os.environ.pop("MODULE3_LLM_PROVIDER", None)
        else:
            os.environ["MODULE3_LLM_PROVIDER"] = previous_provider
        if previous_base_url is None:
            os.environ.pop("MODULE3_OLLAMA_BASE_URL", None)
        else:
            os.environ["MODULE3_OLLAMA_BASE_URL"] = previous_base_url
        if previous_model is None:
            os.environ.pop("MODULE3_OLLAMA_MODEL", None)
        else:
            os.environ["MODULE3_OLLAMA_MODEL"] = previous_model
        if previous_timeout is None:
            os.environ.pop("MODULE3_LLM_TIMEOUT_SECONDS", None)
        else:
            os.environ["MODULE3_LLM_TIMEOUT_SECONDS"] = previous_timeout
    return run


def _aggregate_model(model_name: str, runs: list[dict[str, Any]]) -> dict[str, Any]:
    latency_values = [run["elapsed_seconds"] for run in runs if isinstance(run["elapsed_seconds"], (int, float))]
    confirm_success_runs = sum(1 for run in runs if run.get("confirm_status_code") == 200)
    report_ready_runs = sum(1 for run in runs if run.get("report_ready"))
    useful_contract_runs = sum(1 for run in runs if run.get("useful_contract"))
    blocked_runs = sum(1 for run in runs if run.get("contract_status") == "blocked")
    error_runs = sum(1 for run in runs if run.get("contract_status") == "error")
    needs_input_runs = sum(1 for run in runs if run.get("contract_status") == "needs_input")
    field_complete_runs = sum(1 for run in runs if run.get("field_complete"))
    median_latency = round(statistics.median(latency_values), 3) if latency_values else None
    return {
        "model": model_name,
        "runs": len(runs),
        "draft_success_runs": sum(1 for run in runs if run.get("contract_status") in {"draft", "needs_input", "confirmed"}),
        "confirm_success_runs": confirm_success_runs,
        "report_ready_runs": report_ready_runs,
        "useful_contract_runs": useful_contract_runs,
        "field_complete_runs": field_complete_runs,
        "needs_input_runs": needs_input_runs,
        "blocked_runs": blocked_runs,
        "error_runs": error_runs,
        "median_latency_seconds": median_latency,
        "min_latency_seconds": round(min(latency_values), 3) if latency_values else None,
        "max_latency_seconds": round(max(latency_values), 3) if latency_values else None,
        "size_hint_b": _model_size_hint(model_name),
        "strictly_eligible": report_ready_runs == len(runs) and confirm_success_runs == len(runs),
    }


def _pick_winner(aggregates: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    eligible = [item for item in aggregates if item["strictly_eligible"]]
    if not eligible:
        ranked = sorted(
            aggregates,
            key=lambda item: (
                item["runs"] - item["report_ready_runs"],
                item["runs"] - item["confirm_success_runs"],
                item["runs"] - item["useful_contract_runs"],
                item["blocked_runs"],
                item["error_runs"],
                math.inf if item["median_latency_seconds"] is None else item["median_latency_seconds"],
                item["size_hint_b"],
            ),
        )
        return ranked[0] if ranked else None, "No model cleared the full report-ready gate; selected the least-bad benchmark result."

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
    return best, "Winner selected from models that drafted, confirmed, and generated reports successfully on every run."


def _summary_markdown(
    *,
    workbook_path: Path,
    prompt: str,
    baseline: dict[str, Any],
    aggregates: list[dict[str, Any]],
    winner: dict[str, Any] | None,
    winner_note: str,
) -> str:
    lines = [
        "# Module 3 Ollama Benchmark",
        "",
        f"- Workbook: `{workbook_path}`",
        f"- Prompt: `{prompt}`",
        f"- Selected sheet: `{baseline['selected_sheet']}`",
        f"- Extract family: `{baseline['extract_family']}`",
        f"- Row meaning: `{baseline['row_meaning']}`",
        f"- Semantic entity: `{baseline['semantic_entity']}`",
        f"- Semantic grain: `{baseline['semantic_grain']}`",
        f"- Safe fields: `{baseline['safe_field_count']}`",
        f"- Restricted fields: `{baseline['restricted_field_count']}`",
        "",
        "## Model Results",
        "",
        "| Model | Draft Success | Confirm Success | Report Ready | Useful Contracts | Needs Input | Blocked | Median Latency (s) |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in aggregates:
        lines.append(
            "| {model} | {draft_success_runs}/{runs} | {confirm_success_runs}/{runs} | {report_ready_runs}/{runs} | {useful_contract_runs}/{runs} | {needs_input_runs} | {blocked_runs} | {median_latency_seconds} |".format(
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

    client = TestClient(app)
    session_id, baseline = _prepare_session(client, workbook_path)
    baseline["session_id"] = session_id

    print(f"[benchmark] workbook={workbook_path}", flush=True)
    print(
        "[benchmark] selected_sheet={selected_sheet} extract_family={extract_family} row_meaning={row_meaning} "
        "safe_fields={safe_field_count} restricted_fields={restricted_field_count}".format(**baseline),
        flush=True,
    )
    print(f"[benchmark] output_dir={output_dir}", flush=True)

    runs: list[dict[str, Any]] = []
    for model_name in args.models:
        for run_index in range(1, args.runs + 1):
            print(f"[benchmark] model={model_name} run={run_index}/{args.runs}", flush=True)
            run = _run_single_benchmark(
                client=client,
                session_id=session_id,
                model_name=model_name,
                base_url=args.base_url,
                prompt=args.prompt,
                timeout_seconds=args.timeout_seconds,
                baseline=baseline,
                run_index=run_index,
            )
            runs.append(run)
            print(
                "[benchmark] result model={model} run={run_index} contract_status={contract_status} "
                "confirm={confirm_status_code} report_ready={report_ready} elapsed={elapsed_seconds}".format(**run),
                flush=True,
            )

    aggregates = [
        _aggregate_model(model_name, [run for run in runs if run["model"] == model_name])
        for model_name in args.models
    ]
    winner, winner_note = _pick_winner(aggregates)
    summary_payload = {
        "generated_at": utc_now().isoformat(),
        "workbook_path": str(workbook_path),
        "prompt": args.prompt,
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
            prompt=args.prompt,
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
