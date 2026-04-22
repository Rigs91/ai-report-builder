from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import time
from io import BytesIO

import httpx
import pandas as pd
import polars as pl
import pytest
from pandas.testing import assert_frame_equal
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.models.contracts import (
    CleanedDatasetVersion,
    RepairAction,
    RepairActionDecision,
)
from app.services import demo_datasets, profiling, provider_runtime, repair, semantic, showcase_dataset
from app.services import repair_strategist as repair_strategist_service
from app.services import report_contract_planner as report_contract_planner_service
from app.services.repair_strategist import (
    DEFAULT_OPENAI_MODEL,
    FixtureRepairStrategist,
    OpenAIRepairStrategist,
    OllamaRepairStrategist,
    RepairStrategistProviderError,
    RepairStrategistCandidateAction,
    RepairStrategistCandidateGroup,
    RepairStrategistRequest,
    RepairStrategistResult,
    RepairStrategyTheme,
    resolve_repair_strategist_provider,
    smoke_test_repair_strategist,
)
from app.services.report_contract_planner import FixtureReportContractPlanner
from app.services.sessions import SessionStore
from backend.tests.helpers import dataset_path, load_manifest, sample_dataset_path


REPO_ROOT = Path(__file__).resolve().parents[2]


def _wait_for_report_contract(client: TestClient, session_id: str, *, timeout_seconds: float = 5.0) -> dict:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        response = client.get(f"/api/sessions/{session_id}")
        response.raise_for_status()
        payload = response.json()
        report_contract = payload.get("report_contract")
        if report_contract and report_contract.get("status") != "drafting":
            return payload
        time.sleep(0.05)
    raise AssertionError("Timed out waiting for report-contract draft to finish.")


def _run_powershell(command: str, *, env_overrides: dict[str, str | None] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for name, value in (env_overrides or {}).items():
        if value is None:
            env.pop(name, None)
        else:
            env[name] = value

    return subprocess.run(
        [
            "powershell",
            "-NoLogo",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            command,
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_get_settings_uses_runtime_root_override(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AI_REPORT_BUILDER_RUNTIME_ROOT", str(tmp_path))

    settings = get_settings()

    assert settings.data_dir == tmp_path / "data"
    assert settings.output_dir == tmp_path / "output"
    assert settings.tmp_dir == tmp_path / "tmp"
    assert settings.sqlite_path == tmp_path / "data" / "app.db"
    assert settings.duckdb_path == tmp_path / "data" / "analytics.duckdb"


@pytest.mark.parametrize(
    "script_path",
    [
        "scripts/start-dev.ps1",
        "scripts/run-tests.ps1",
        "scripts/run-workflow-acceptance.ps1",
    ],
)
def test_repo_managed_backend_launch_scripts_use_single_process_uvicorn(script_path: str) -> None:
    script_text = (REPO_ROOT / script_path).read_text(encoding="utf-8")
    uvicorn_launch = re.search(r'Start-Process[\s\S]+?"uvicorn"[\s\S]+?\)\s*`?\s*(?:-PassThru|\-RedirectStandardOutput|-PassThru)', script_text)

    assert '"uvicorn"' in script_text
    assert uvicorn_launch is not None
    assert "--workers" not in uvicorn_launch.group(0)


def _read_user_environment_variable(name: str) -> str:
    result = _run_powershell('[Environment]::GetEnvironmentVariable("{0}", "User")'.format(name))
    assert result.returncode == 0
    return result.stdout.strip()


def _build_healthcare_workbook(path) -> None:
    readme = pd.DataFrame(
        {
            "section": [
                "Primary grain",
                "Rows in dataset",
                "Suggested uses",
            ],
            "value": [
                "One row per encounter",
                "6",
                "Encounter throughput and clinical review",
            ],
        }
    )
    ehr_extract = pd.DataFrame(
        {
            "extract_row_id": [1, 2, 3, 4, 5, 6],
            "encounter_id": [101, 102, 103, 104, 105, 106],
            "patient_id": [11, 11, 12, 13, 13, 14],
            "mrn": ["MRN-001", "MRN-001", "MRN-002", "MRN-003", "MRN-003", "MRN-004"],
            "attending_npi": ["1234567890", "1234567890", "2345678901", "3456789012", "3456789012", "4567890123"],
            "admit_datetime": [45500, 45502, 45503, 45504, 45506, 45507],
            "discharge_datetime": [45501, None, 45504, None, 45507, 45508],
            "dob": [30000, 31000, 32000, 33000, 34000, 35000],
            "payer": ["Blue Cross", "BCBS", "UnitedHealthcare", "UHC", "Blue Cross", "BCBS"],
            "plan_name": ["Blue PPO", "Blue PPO", "United HMO", "United HMO", "Blue PPO", "Blue PPO"],
            "preferred_language": ["English", "Eng", "ENGLISH", "Spanish", "English", "Eng"],
            "phone": ["(763) 651-1323", "7636511323", "350.677.3461", "350-677-3461", "(763) 651-1323", "7636511323"],
            "department": ["ED", "ED", "Cardiology", "Med Surg", "Med Surg", "ED"],
            "encounter_type": ["Emergency", "Emergency", "Inpatient", "Observation", "Observation", "Emergency"],
            "encounter_status": ["Discharged", "Admitted", "Discharged", "Admitted", "Discharged", "Discharged"],
            "primary_dx_icd10": ["I10", "I10", "E11.9", "J18.9", "J18.9", "R07.9"],
            "drg_code": [None, None, "470", None, None, None],
            "a1c_pct": [7.1, None, 8.2, None, None, None],
            "creatinine_mg_dl": [1.0, None, 1.3, 1.2, None, None],
            "problem_list_summary": ["HTN", "HTN", "Diabetes", "Pneumonia", "Pneumonia", "Chest pain"],
            "medication_order": ["Lisinopril", "Lisinopril", "Metformin", "Azithromycin", "Azithromycin", "Aspirin"],
            "source_facility": ["North", "North", "South", "West", "West", "North"],
            "source_extract_ts": [45510, 45510, 45510, 45510, 45510, 45510],
        }
    )
    dictionary = pd.DataFrame(
        {
            "column_name": ["encounter_id", "payer", "admit_datetime"],
            "description": [
                "Unique encounter identifier",
                "Primary payer at the encounter level",
                "Admission timestamp from the source EHR",
            ],
            "example_value": ["101", "Blue Cross", "45500"],
        }
    )
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        readme.to_excel(writer, sheet_name="README", index=False)
        ehr_extract.to_excel(writer, sheet_name="EHR_Extract", index=False)
        dictionary.to_excel(writer, sheet_name="Data_Dictionary", index=False)


def _build_sql_messy_healthcare_workbook(path) -> None:
    raw_extract = pd.DataFrame(
        {
            "pat_id": ["770487", "770487", "182582", "182582", "991001", "991001"],
            "PAT_MRN": ["MRN2867825", "MRN2867825", "MRN2437026", "MRN2437026", "MRN1111001", "MRN1111001"],
            "pt_name": ["Mary White", "Mary White", "Ava Clark", "Ava Clark", "Noah Carter", "Noah Carter"],
            "dob": ["12/10/1978", "12/10/1978", "07/25/1957", "07/25/1957", "03/11/1989", "03/11/1989"],
            "sex_cd": ["F", "Female", "", "M", "Male", "Unknown"],
            "ethncty": ["Declined", "Declined", "Not Hispanic or Latino", "Not Hispanic or Latino", "", ""],
            "st": ["ca", "California", "florida", "FL", "or", "Tn"],
            "addr_ln1": ["9754 Cedar St", "9754 Cedar St", "4161 Maple St", "4161 Maple St", "19 Oak Ave", "19 Oak Ave"],
            "zip_cd": ["95814", "95814", "", "", "94107", "94107"],
            "enc_id": ["31429110", "31429111", "55377076", "55377077", "99000001", None],
            "fin_nbr": ["FIN100", "FIN101", "", "", "FIN200", "FIN201"],
            "csn": ["6756332150", "6756332151", "", "", "888000001", "888000002"],
            "admit_dttm": ["2023-08-05 18:21:03", "2023-08-08 07:15:00", "2025-10-21T21:17:36", "2025-10-24T09:11:12", "2024-01-06 08:12:45", "2024-01-07 08:12:45"],
            "dsch_dttm": ["2023-08-13 00:21:03", "2023-08-11 10:05:00", "10/27/2025 18:17", "", "2024-01-08 10:00:00", ""],
            "dept_nm": ["Family Practice", "Family Practice", "ICU", "ED", "Cardiology", "Cardiology"],
            "prov_id": ["5837", "5837", "5482", "5482", "9001", "9001"],
            "visit_type": [" Clinic", "Clinic", "ED", "ED", "Inpatient", "Inpatient"],
            "dx1": ["Z00.00", "I10", "Z00.00", "E11.9", "R07.9", "R07.9"],
            "px_cd": ["93000", "93000", "71045", "71045", "99223", "99223"],
            "ord_id": ["", "ORD100", "", "ORD200", "ORD300", "ORD301"],
            "payor": ["UNITED", "UNITED", "KAISER", "KAISER", "BLUE CROSS", "BCBS"],
            "acct_stat": ["CLOSED", "OPEN", "OPEN", "OPEN", "PENDING", "PENDING"],
            "load_dttm": ["03/22/2026 01:15", "03/22/2026 01:15", "?", "03/22/2026 02:15", "03/23/2026 07:30", "03/23/2026 07:30"],
            "med_route": [" TOP", "PO", "IV", "IV", "", ""],
            "lab_unit": ["ng/L", "ng/L", "mmol/L ", "mmol/L", "", ""],
        }
    )
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        raw_extract.to_excel(writer, sheet_name="raw_extract", index=False)


def _build_large_operations_csv(path: Path, *, repeat_count: int = 18) -> pd.DataFrame:
    source = pd.read_csv(dataset_path("messy_operations"))
    repeated = pd.concat([source] * repeat_count, ignore_index=True)
    repeated.insert(0, "synthetic_row_id", [f"row-{index:04d}" for index in range(len(repeated))])
    repeated.to_csv(path, index=False)
    return repeated


def _create_repair_session(
    client: TestClient,
    dataset_file: Path,
    *,
    upload_name: str,
    content_type: str = "text/csv",
) -> tuple[str, dict[str, object]]:
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_file.open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": (upload_name, handle, content_type)},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()

    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_response.raise_for_status()
    return session_id, repair_response.json()


def _build_action_decisions(
    actions: list[dict[str, object]],
    *,
    apply_kinds: set[str] | None = None,
) -> tuple[list[str], list[str], list[dict[str, str]]]:
    apply_ids = [
        str(item["action_id"])
        for item in actions
        if item.get("kind") in (apply_kinds or set())
    ]
    deferred_ids = [
        str(item["action_id"])
        for item in actions
        if item.get("requires_review") and item["action_id"] not in apply_ids
    ]
    decisions = [
        *[{"action_id": action_id, "decision": "apply"} for action_id in apply_ids],
        *[
            (
                {
                    "action_id": str(item["action_id"]),
                    "modeling_status": str(item.get("recommended_modeling_status") or "restricted"),
                }
                if item.get("decision_mode") == "modeling_status"
                else {"action_id": str(item["action_id"]), "decision": "defer"}
            )
            for item in actions
            if item.get("requires_review") and item["action_id"] not in apply_ids
        ],
    ]
    return apply_ids, deferred_ids, decisions


class _StubRepairStrategistProvider:
    provider_name = "test"
    model_name = "test-model"

    def generate_strategy(self, request):
        recommended_action_ids = []
        review_required_action_ids = []
        blocked_action_ids = []
        grouped: dict[str, list[str]] = {}
        for action in request.candidate_actions:
            grouped.setdefault(action.category, []).append(action.action_id)
            if action.target_field in request.protected_fields:
                blocked_action_ids.append(action.action_id)
                continue
            if action.requires_review:
                review_required_action_ids.append(action.action_id)
            else:
                recommended_action_ids.append(action.action_id)

        return RepairStrategistResult(
            strategy_status="ready",
            strategy_provider=self.provider_name,
            strategy_model=self.model_name,
            strategy_summary=["Test strategist accepted the deterministic repair candidates."],
            grouped_themes=[
                RepairStrategyTheme(
                    title=category.replace("_", " ").title(),
                    summary="Grouped for test coverage.",
                    action_ids=action_ids,
                )
                for category, action_ids in grouped.items()
            ],
            recommended_action_ids=recommended_action_ids,
            review_required_action_ids=review_required_action_ids,
            blocked_action_ids=blocked_action_ids,
            blocked_rationales=(
                ["Test strategist blocked protected-field actions."]
                if blocked_action_ids
                else []
            ),
            operator_summary=["Test strategist completed successfully."],
            notes=[],
        )


class _InvalidRepairStrategistProvider:
    provider_name = "test"
    model_name = "test-model"

    def generate_strategy(self, request):
        return RepairStrategistResult(
            strategy_status="ready",
            strategy_provider=self.provider_name,
            strategy_model=self.model_name,
            strategy_summary=["Invalid strategist output for validation coverage."],
            grouped_themes=[],
            recommended_action_ids=["unknown-action-id"],
            review_required_action_ids=[],
            blocked_action_ids=[],
            blocked_rationales=[],
            operator_summary=["This output should be rejected."],
            notes=[],
        )


class _DuplicateNotesRepairStrategistProvider(_StubRepairStrategistProvider):
    def generate_strategy(self, request):
        result = super().generate_strategy(request)
        return result.model_copy(
            update={
                "notes": [
                    "Shared low-confidence note.",
                    "Provider-specific review note.",
                    "Shared low-confidence note.",
                    "Provider-specific review note.",
                ]
            }
        )


class _FallbackMetadataRepairStrategistProvider(_StubRepairStrategistProvider):
    provider_name = "openai"
    model_name = DEFAULT_OPENAI_MODEL

    def __init__(self) -> None:
        self.preferred_provider = "ollama"
        self.preferred_model = "phi4:14b"
        self.effective_provider = self.provider_name
        self.effective_model = self.model_name
        self.fallback_reason = "Ollama model 'phi4:14b' is not installed. Available models: []"
        self.retry_hint = (
            "OpenAI handled this run. Install phi4:14b in Ollama or run scripts/setup-openai.ps1 "
            "to make OpenAI the saved default."
        )


class _UnavailableOllamaRepairStrategist:
    provider_name = "ollama"

    def __init__(self, *args, **kwargs) -> None:
        raise RepairStrategistProviderError(
            "Ollama model 'phi4:14b' is not installed. Available models: []",
            provider="ollama",
            model_name="phi4:14b",
            retry_hint="Install phi4:14b or switch Module 2 back to OpenAI.",
        )


class _OpenAiFallbackRepairStrategist:
    provider_name = "openai"

    def __init__(self, *args, **kwargs) -> None:
        self.model_name = DEFAULT_OPENAI_MODEL

    def generate_strategy(self, request):
        return _StubRepairStrategistProvider().generate_strategy(request)


class _StubHttpxResponse:
    def __init__(self, status_code: int, payload: dict[str, object]) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = str(payload)

    def json(self) -> dict[str, object]:
        return self._payload


def _report_contract_test_request(
    *,
    prompt: str = "Show the main operational risks.",
) -> report_contract_planner_service.ReportContractPlannerRequest:
    return report_contract_planner_service.ReportContractPlannerRequest(
        session_id="report-contract-runtime",
        dataset_name="encounters",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary="Auto lens resolved this workbook to healthcare encounter.",
        domain_resolution_confidence="high",
        domain_resolution_reasons=["Encounter timing and identifiers are present."],
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=["arrival_datetime", "provider_seen_datetime", "department", "insurance_type"],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE],
        candidate_dimensions=["department", "insurance_type"],
        candidate_time_fields=["arrival_datetime"],
        kpi_candidates=[
            report_contract_planner_service.KPIRegistryCandidate(
                name="Encounter Count",
                description="Count of encounters in the working layer.",
                formula_hint="count_rows()",
                source_fields=[],
                confidence="medium",
            )
        ],
        supported_archetypes=["Executive Summary", "Comparison Report", "Trend Analysis"],
        prompt=prompt,
    )


def _report_contract_openai_success_payload(
    *,
    business_question: str = "How are the main operational risks changing?",
) -> dict[str, object]:
    draft = report_contract_planner_service.ReportContractDraftResult(
        status="draft",
        business_question=business_question,
        decision_summary="Review the main operational risks and where they are concentrated.",
        story_title="Operational Risk Review",
        audience="operator",
        analysis_type="comparison",
        recommended_archetype="Comparison Report",
        primary_measure=report_contract_planner_service.ROW_COUNT_MEASURE,
        primary_dimension="department",
        primary_time_field="arrival_datetime",
        what_i_heard=["The user wants an operations summary."],
        what_will_be_built=["A ranked comparison by department."],
        blocks=[],
        follow_up_questions=[],
        caveats=[],
        quality_notes=[],
    )
    return {
        "output_text": draft.model_dump_json(),
        "usage": {"input_tokens": 120, "output_tokens": 80, "total_tokens": 200},
    }


def _report_contract_ollama_success_payload(
    *,
    business_question: str = "How are the main operational risks changing?",
) -> dict[str, object]:
    draft = report_contract_planner_service.ReportContractDraftResult(
        status="draft",
        business_question=business_question,
        decision_summary="Fallback planner recovered the report draft on Ollama.",
        story_title="Operational Risk Review",
        audience="operator",
        analysis_type="comparison",
        recommended_archetype="Comparison Report",
        primary_measure=report_contract_planner_service.ROW_COUNT_MEASURE,
        primary_dimension="department",
        primary_time_field="arrival_datetime",
        what_i_heard=["The user wants an operations summary."],
        what_will_be_built=["A ranked comparison by department."],
        blocks=[],
        follow_up_questions=[],
        caveats=[],
        quality_notes=[],
    )
    return {"message": {"content": draft.model_dump_json()}}


def _strategy_request() -> RepairStrategistRequest:
    return RepairStrategistRequest(
        session_id="repair-session",
        dataset_name="Encounter Extract",
        preferred_domain="healthcare",
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        protected_fields=["encounter_id"],
        analyze_summary=["Encounter-centric healthcare extract."],
        allowed_action_ids=["trim-payer"],
        candidate_groups=[
            RepairStrategistCandidateGroup(
                title="Structural Cleanup",
                summary="Whitespace cleanup candidates.",
                action_ids=["trim-payer"],
            )
        ],
        candidate_actions=[
            RepairStrategistCandidateAction(
                ordinal=1,
                action_id="trim-payer",
                kind="trim_whitespace",
                category="structural_cleanup",
                target_field="payer",
                confidence="high",
                requires_review=False,
                protected=False,
                preview_summary="Trims payer whitespace.",
                downstream_impact="Stabilizes payer grouping.",
                family_context="healthcare",
                group_key="structural_cleanup",
                priority_rank=1,
            )
        ],
    )


def test_profile_matches_fixture_bounds_for_clean_sales() -> None:
    loaded = profiling.load_dataset(dataset_path("clean_sales"))
    manifest = load_manifest("clean_sales")
    profile = profiling.build_profile("clean-sales-session", loaded)

    expected = manifest["expected_profile"]
    assert profile.row_count == expected["row_count"]
    assert profile.column_count == expected["column_count"]
    assert expected["quality_score"]["min"] <= profile.quality_score <= expected["quality_score"]["max"]
    assert set(expected["candidate_time_fields"]).issubset(set(profile.candidate_time_fields))
    assert set(expected["candidate_measure_fields"]).issubset(set(profile.candidate_measures))
    assert profile.ingestion_audit.file_type == "csv"
    assert profile.field_profiles
    assert profile.readiness_decision.status in {"ready", "ready_with_caveats"}
    assert profile.dataset_summary.report_archetype_hints


def test_build_strategy_request_compacts_sql_style_healthcare_actions(tmp_path) -> None:
    xlsx_path = tmp_path / "synthetic_ehr_sql_extract_messy.xlsx"
    _build_sql_messy_healthcare_workbook(xlsx_path)

    loaded = profiling.load_dataset(xlsx_path, preferred_domain="healthcare")
    profile = profiling.build_profile("ehr-sql-request", loaded, preferred_domain="healthcare", domain_locked_by_user=True)
    safe_actions = [repair._enrich_action(action, loaded.dataframe, profile) for action in profile.repair_handoff.safe_recommendations]
    review_actions = [repair._enrich_action(action, loaded.dataframe, profile) for action in profile.repair_handoff.review_required]
    candidate_actions = safe_actions + review_actions
    request = repair._build_strategy_request(profile, candidate_actions)
    blocked_ids = set(repair._blocked_action_ids(profile, candidate_actions))
    expected_omitted = max(len(candidate_actions) - len(blocked_ids) - len(request.candidate_actions), 0)

    assert len(request.candidate_actions) <= repair.MAX_STRATEGIST_ACTIONS
    assert request.omitted_action_count == expected_omitted
    assert request.preblocked_action_count == len(blocked_ids)
    assert len(request.allowed_action_ids) == len(request.candidate_actions)
    assert request.omitted_action_count + request.preblocked_action_count + len(request.candidate_actions) == len(candidate_actions)
    assert [item.ordinal for item in request.candidate_actions] == list(range(1, len(request.candidate_actions) + 1))
    assert request.candidate_groups
    assert len(request.analyze_summary) <= 8
    assert set(request.candidate_actions[0].model_dump(mode="json")) == {
        "ordinal",
        "action_id",
        "target_field",
        "kind",
        "category",
        "confidence",
        "requires_review",
        "protected",
        "preview_summary",
        "downstream_impact",
        "family_context",
        "group_key",
        "priority_rank",
    }
    assert all(item.action_id in request.allowed_action_ids for item in request.candidate_actions)
    assert all(not item.protected for item in request.candidate_actions)
    assert all(item.action_id not in blocked_ids for item in request.candidate_actions)
    assert len(request.model_dump_json().encode("utf-8")) < len(profile.model_dump_json().encode("utf-8"))


def test_repair_plan_matches_messy_operations_contract(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    manifest = load_manifest("messy_operations")
    profile = profiling.build_profile("ops-session", loaded)
    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    action_kinds = {action.kind for action in repair_plan.actions}
    required = set(manifest["expected_repairs"]["required_action_kinds"])
    assert required.issubset(action_kinds)
    assert len(repair_plan.actions) <= manifest["expected_repairs"]["max_actions"] + 4
    assert repair_plan.low_confidence_notes
    assert profile.repair_handoff.review_required
    assert profile.readiness_decision.status in {"ready_with_caveats", "needs_review"}
    assert any(action.preview_before_examples or action.preview_after_examples for action in repair_plan.actions)
    assert any(action.preview_rows_affected >= 0 for action in repair_plan.actions)


def test_repair_plan_api_surfaces_effective_provider_after_fallback(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _FallbackMetadataRepairStrategistProvider())
    client = TestClient(app)

    session_id, payload = _create_repair_session(
        client,
        dataset_path("messy_operations"),
        upload_name="messy_operations.csv",
    )

    assert session_id
    repair_plan = payload["repair_plan"]
    assert repair_plan["preferred_strategy_provider"] == "ollama"
    assert repair_plan["strategy_provider"] == "openai"
    assert "not installed" in repair_plan["strategy_fallback_reason"].lower()
    assert "setup-openai" in repair_plan["strategy_retry_hint"]
    assert any("used openai" in item.lower() for item in payload["run_state"]["detail"])


def test_repair_plan_dedupes_low_confidence_notes_with_order_preserved(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _DuplicateNotesRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session-notes", loaded)
    profile = profile.model_copy(
        update={
            "repair_handoff": profile.repair_handoff.model_copy(
                update={
                    "ambiguous_items": [
                        "Shared low-confidence note.",
                        "Shared low-confidence note.",
                        "Ambiguous handoff note.",
                    ],
                    "do_not_auto_apply_notes": [
                        "Shared low-confidence note.",
                        "Do not auto-apply without review.",
                    ],
                }
            )
        }
    )

    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    assert repair_plan.low_confidence_notes[:4] == [
        "Shared low-confidence note.",
        "Ambiguous handoff note.",
        "Do not auto-apply without review.",
        "Provider-specific review note.",
    ]
    assert repair_plan.low_confidence_notes.count("Shared low-confidence note.") == 1
    assert repair_plan.low_confidence_notes.count("Provider-specific review note.") == 1


def test_apply_repairs_emits_receipt_and_working_layer_artifacts(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)
    approved = [
        action.action_id
        for action in repair_plan.actions
        if action.kind in {"trim_whitespace", "normalize_category_case", "parse_datetime"}
    ]

    result = repair.apply_repairs(loaded.dataframe, repair_plan, approved, profile)

    assert result.execution_receipt.entries
    assert set(approved).issubset(set(result.execution_receipt.approved_action_ids))
    assert any(entry.status == "applied" for entry in result.execution_receipt.entries if entry.approved)
    assert len(result.execution_receipt.entries) == len(repair_plan.actions)
    assert any(entry.rows_changed > 0 for entry in result.execution_receipt.entries if entry.status == "applied")
    assert any(entry.mapping_summary or entry.before_examples or entry.after_examples for entry in result.execution_receipt.entries)
    assert result.working_layer_summary.fields
    assert result.working_layer_summary.schema_diff
    assert result.working_layer_summary.modeling_safe_fields or result.working_layer_summary.restricted_fields
    assert result.residual_risk_summary.summary
    assert result.modeling_readiness.status in {"ready", "ready_with_caveats", "needs_review", "blocked"}


def test_apply_repairs_tracks_deferred_review_and_preview_artifacts(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session-decisions", loaded)
    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)
    apply_ids, deferred_ids, _ = _build_action_decisions(
        [action.model_dump(mode="json") for action in repair_plan.actions],
        apply_kinds={"trim_whitespace", "normalize_category_case", "parse_datetime"},
    )
    assert deferred_ids

    result = repair.apply_repairs(
        loaded.dataframe,
        repair_plan,
        [
            *[RepairActionDecision(action_id=action_id, decision="apply") for action_id in apply_ids],
            *[RepairActionDecision(action_id=action_id, decision="defer") for action_id in deferred_ids],
        ],
        profile,
    )

    assert result.working_layer_preview.rows
    assert set(result.execution_receipt.deferred_action_ids) == set(deferred_ids)
    assert not set(result.execution_receipt.applied_action_ids).intersection(deferred_ids)
    assert all(
        entry.status == "deferred" and entry.operator_decision == "defer"
        for entry in result.execution_receipt.entries
        if entry.action_id in deferred_ids
    )
    assert set(result.working_layer_preview.deferred_action_ids) == set(deferred_ids)
    assert all(
        not set(row.action_ids).intersection(deferred_ids)
        for row in result.working_layer_preview.rows
    )
    assert result.working_layer_preview.sample_size == len(result.working_layer_preview.rows)
    assert any("deferred" in summary.lower() for summary in result.residual_risk_summary.summary)


def test_missingness_review_actions_require_modeling_status_decision(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    dataframe = pl.DataFrame(
        {
            "encounter_id": [1, 2, 3, 4, 5],
            "chief_complaint": [None, None, None, "Chest pain", ""],
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-01T09:00:00",
                "2026-01-01T10:00:00",
                "2026-01-01T11:00:00",
                "2026-01-01T12:00:00",
            ],
        }
    )
    loaded = profiling.LoadedDataset(
        name="sparse-chief-complaint",
        path=dataset_path("clean_sales"),
        dataframe=dataframe,
        file_type="csv",
    )
    profile = profiling.build_profile(
        "missingness-session",
        loaded,
        preferred_domain="healthcare",
        domain_locked_by_user=True,
    )

    repair_plan = repair.build_repair_plan(profile, dataframe)
    action = next(
        item
        for item in repair_plan.actions
        if item.kind == "missing_value_strategy" and item.target_field == "chief_complaint"
    )

    assert action.decision_mode == "modeling_status"
    assert action.recommended_modeling_status == "restricted"
    assert action.allowed_modeling_statuses == ["safe", "restricted", "excluded"]
    assert action.missingness_evidence is not None
    assert action.missingness_evidence.null_count >= 3
    assert action.missingness_evidence.non_null_examples


def test_apply_repairs_can_restrict_sparse_field_without_dropping_it(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    dataframe = pl.DataFrame(
        {
            "encounter_id": [1, 2, 3, 4, 5],
            "chief_complaint": [None, None, None, "Chest pain", ""],
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-01T09:00:00",
                "2026-01-01T10:00:00",
                "2026-01-01T11:00:00",
                "2026-01-01T12:00:00",
            ],
        }
    )
    loaded = profiling.LoadedDataset(
        name="sparse-chief-complaint",
        path=dataset_path("clean_sales"),
        dataframe=dataframe,
        file_type="csv",
    )
    profile = profiling.build_profile(
        "missingness-restrict-session",
        loaded,
        preferred_domain="healthcare",
        domain_locked_by_user=True,
    )
    repair_plan = repair.build_repair_plan(profile, dataframe)
    action = next(
        item
        for item in repair_plan.actions
        if item.kind == "missing_value_strategy" and item.target_field == "chief_complaint"
    )
    action_decisions = [
        (
            RepairActionDecision(action_id=item.action_id, modeling_status="restricted")
            if item.action_id == action.action_id
            else RepairActionDecision(
                action_id=item.action_id,
                modeling_status=item.recommended_modeling_status or "restricted",
            )
            if item.decision_mode == "modeling_status"
            else RepairActionDecision(action_id=item.action_id, decision="defer")
        )
        for item in repair_plan.actions
        if item.requires_review
    ]

    result = repair.apply_repairs(dataframe, repair_plan, action_decisions, profile)

    assert "chief_complaint" in result.cleaned_frame.columns
    assert "chief_complaint" not in result.working_layer_summary.modeling_safe_fields
    assert "chief_complaint" in result.working_layer_summary.restricted_fields
    field_summary = next(field for field in result.working_layer_summary.fields if field.name == "chief_complaint")
    assert field_summary.usability_decision == "restricted"
    assert field_summary.classification == "restricted"
    assert "downloadable" in (field_summary.downstream_note or "").lower()
    receipt_entry = next(entry for entry in result.execution_receipt.entries if entry.action_id == action.action_id)
    assert receipt_entry.modeling_status == "restricted"
    assert receipt_entry.resolution_label == "Restricted from modeling"


def test_apply_repairs_can_exclude_sparse_field_from_working_layer(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    dataframe = pl.DataFrame(
        {
            "encounter_id": [1, 2, 3, 4, 5],
            "chief_complaint": [None, None, None, "Chest pain", ""],
            "arrival_datetime": [
                "2026-01-01T08:00:00",
                "2026-01-01T09:00:00",
                "2026-01-01T10:00:00",
                "2026-01-01T11:00:00",
                "2026-01-01T12:00:00",
            ],
        }
    )
    loaded = profiling.LoadedDataset(
        name="sparse-chief-complaint",
        path=dataset_path("clean_sales"),
        dataframe=dataframe,
        file_type="csv",
    )
    profile = profiling.build_profile(
        "missingness-exclude-session",
        loaded,
        preferred_domain="healthcare",
        domain_locked_by_user=True,
    )
    repair_plan = repair.build_repair_plan(profile, dataframe)
    action = next(
        item
        for item in repair_plan.actions
        if item.kind == "missing_value_strategy" and item.target_field == "chief_complaint"
    )
    action_decisions = [
        (
            RepairActionDecision(action_id=item.action_id, modeling_status="excluded")
            if item.action_id == action.action_id
            else RepairActionDecision(
                action_id=item.action_id,
                modeling_status=item.recommended_modeling_status or "restricted",
            )
            if item.decision_mode == "modeling_status"
            else RepairActionDecision(action_id=item.action_id, decision="defer")
        )
        for item in repair_plan.actions
        if item.requires_review
    ]

    result = repair.apply_repairs(dataframe, repair_plan, action_decisions, profile)

    assert "chief_complaint" not in result.cleaned_frame.columns
    assert "chief_complaint" in result.working_layer_summary.excluded_fields
    field_summary = next(field for field in result.working_layer_summary.fields if field.name == "chief_complaint")
    assert field_summary.usability_decision == "excluded"
    assert field_summary.classification == "excluded"
    assert field_summary.excluded is True
    receipt_entry = next(entry for entry in result.execution_receipt.entries if entry.action_id == action.action_id)
    assert receipt_entry.modeling_status == "excluded"
    assert receipt_entry.resolution_label == "Excluded from working layer"


def test_semantic_model_uses_fixture_entity_and_kpis() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    manifest = load_manifest("finance_variance")
    profile = profiling.build_profile("finance-session", loaded)
    model = semantic.build_semantic_model(profile, loaded.dataframe)

    assert model.entity_name == manifest["expected_semantic"]["entity_name"]
    assert set(manifest["expected_semantic"]["required_measures"]).issubset({item.name for item in model.measures})
    assert set(manifest["expected_semantic"]["kpi_candidates"]).issubset({item.name for item in model.kpi_candidates})
    assert {"budget_variance", "forecast_variance"}.issubset({item.metric_id for item in model.derived_metrics})


def test_xlsx_ingest_works_from_temp_file(tmp_path) -> None:
    source = pd.read_csv(dataset_path("clean_sales"))
    xlsx_path = tmp_path / "clean_sales.xlsx"
    source.to_excel(xlsx_path, index=False)
    loaded = profiling.load_dataset(xlsx_path)

    assert loaded.dataframe.height == 8
    assert loaded.dataframe.width == 7


def test_xlsx_ingest_handles_sparse_text_columns(tmp_path) -> None:
    workbook_path = tmp_path / "sparse_text_workbook.xlsx"
    frame = pd.DataFrame(
        {
            "record_id": [1, 2, 3, 4],
            "notes": ["alpha", None, "beta", ""],
            "payer": ["Blue Cross", "BCBS", None, "UHC"],
        }
    )
    with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
        frame.to_excel(writer, sheet_name="Encounter_Data", index=False)

    loaded = profiling.load_dataset(workbook_path)

    assert loaded.selected_sheet == "Encounter_Data"
    assert loaded.dataframe.height == 4
    assert loaded.dataframe.width == 3
    assert loaded.dataframe.get_column("notes").null_count() >= 1


def test_upload_persists_preview_and_profile_returns_recoverable_error(tmp_path, monkeypatch) -> None:
    workbook_path = tmp_path / "recoverable_upload.xlsx"
    with pd.ExcelWriter(workbook_path, engine="openpyxl") as writer:
        pd.DataFrame({"encounter_id": [1, 2], "notes": ["alpha", "beta"]}).to_excel(
            writer, sheet_name="EHR_Extract", index=False
        )

    def _broken_inspect_workbook(*args, **kwargs):
        raise ValueError("Workbook sheet 'EHR_Extract' is malformed.")

    monkeypatch.setattr(profiling, "_inspect_workbook", _broken_inspect_workbook)

    client = TestClient(app)
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with workbook_path.open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={
                "file": (
                    "recoverable_upload.xlsx",
                    handle,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )

    upload_response.raise_for_status()
    upload_payload = upload_response.json()
    assert upload_payload["ingestion_preview"]["blocked"] is True
    assert upload_payload["run_state"]["module1_status"] == "blocked"

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    assert profile_response.status_code == 400
    assert "Workbook sheet 'EHR_Extract' is malformed" in profile_response.json()["detail"]

    session_snapshot = client.get(f"/api/sessions/{session_id}").json()
    assert session_snapshot["ingestion_preview"]["blocked"] is True
    assert session_snapshot["run_state"]["status"] == "blocked"
    assert session_snapshot["run_state"]["last_error"]


def test_repair_plan_blocks_when_strategist_provider_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        repair,
        "create_repair_strategist_provider",
        lambda: (_ for _ in ()).throw(
            ValueError("Module 2 strategist requires OPENAI_API_KEY and OPENAI_MODEL when MODULE2_LLM_PROVIDER=openai.")
        ),
    )

    client = TestClient(app)
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_path("messy_operations").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("messy_operations.csv", handle, "text/csv")},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()

    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    assert repair_response.status_code == 400
    assert "strategist" in repair_response.json()["detail"].lower()

    session_snapshot = client.get(f"/api/sessions/{session_id}").json()
    assert session_snapshot["run_state"]["repair_strategy_status"] == "blocked"
    assert session_snapshot["run_state"]["retry_hint"]


def test_repair_plan_blocks_when_ollama_service_is_unavailable(monkeypatch) -> None:
    monkeypatch.setattr(
        repair,
        "create_repair_strategist_provider",
        lambda: (_ for _ in ()).throw(
            ValueError(
                "Ollama strategist is unavailable at http://127.0.0.1:11434/api/tags. "
                "Start the provider service or confirm its base URL, then retry."
            )
        ),
    )

    client = TestClient(app)
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_path("messy_operations").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("messy_operations.csv", handle, "text/csv")},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()

    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    assert repair_response.status_code == 400
    assert "Ollama strategist is unavailable" in repair_response.json()["detail"]

    session_snapshot = client.get(f"/api/sessions/{session_id}").json()
    assert session_snapshot["run_state"]["repair_strategy_status"] == "blocked"
    assert session_snapshot["run_state"]["status"] == "blocked"
    assert session_snapshot["run_state"]["retry_hint"]


def test_repair_plan_rejects_invalid_strategist_output(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _InvalidRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)

    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    assert repair_plan.strategy_status == "blocked"
    assert repair_plan.actions
    assert all(action.requires_review for action in repair_plan.actions)
    assert all(not action.recommended for action in repair_plan.actions)
    assert any("unknown strategist action ids" in note.lower() for note in repair_plan.low_confidence_notes)


def test_repair_approval_requires_explicit_review_decisions(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    client = TestClient(app)
    session_id, repair_payload = _create_repair_session(
        client,
        dataset_path("messy_operations"),
        upload_name="messy_operations.csv",
    )
    actions = repair_payload["repair_plan"]["actions"]
    assert any(item["requires_review"] for item in actions)
    first_safe_action = next(item for item in actions if not item["requires_review"])

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": [{"action_id": first_safe_action["action_id"], "decision": "apply"}]},
    )

    assert approval_response.status_code == 400
    assert "explicit apply-or-defer decision" in approval_response.json()["detail"].lower()


def test_sanitize_strategy_result_downgrades_protected_recommendations() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)
    profile = profile.model_copy(
        update={
            "protected_fields": ["drg_code"],
            "repair_handoff": profile.repair_handoff.model_copy(update={"blocked_items": ["drg_code"]}),
        }
    )
    actions = [
        RepairAction(
            action_id="unsafe-protected",
            kind="normalize_category_case",
            category="category_normalization",
            target_field="drg_code",
            description="Normalize protected DRG code labels.",
            rationale="Smoke unsafe action.",
            confidence="high",
            requires_review=False,
            recommended=True,
        )
    ]
    strategy = RepairStrategistResult(
        strategy_status="ready",
        strategy_provider="ollama",
        strategy_model="phi4:14b",
        strategy_summary=["Unsafe recommendation returned by the strategist."],
        grouped_themes=[RepairStrategyTheme(title="Protected", summary="Bad recommendation", action_ids=["unsafe-protected"])],
        recommended_action_ids=["unsafe-protected"],
        review_required_action_ids=[],
        blocked_action_ids=[],
        blocked_rationales=[],
        operator_summary=[],
        notes=[],
    )

    sanitized = repair._sanitize_strategy_result(profile, actions, strategy)

    assert sanitized.strategy_status == "blocked"
    assert sanitized.recommended_action_ids == []
    assert sanitized.blocked_action_ids == ["unsafe-protected"]
    assert sanitized.review_required_action_ids == []
    assert any("guardrails blocked unsafe recommended actions" in note.lower() for note in sanitized.blocked_rationales)
    repair._validate_strategy_result(profile, actions, sanitized)


def test_openai_repair_strategist_parses_responses_api_payload(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:  # noqa: D401 - test stub
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, *, headers=None, json=None):
            captured["url"] = url
            captured["headers"] = headers
            captured["json"] = json
            return _StubHttpxResponse(
                200,
                {
                    "output": [
                        {
                            "content": [
                                {
                                    "text": """
{
  "strategy_status": "ready",
  "strategy_provider": "openai",
  "strategy_model": "gpt-test",
  "strategy_summary": ["OpenAI strategist accepted the repair plan."],
  "grouped_themes": [{"title": "Structural Cleanup", "summary": "Trim noisy labels.", "action_ids": ["trim-payer"]}],
  "recommended_action_ids": ["trim-payer"],
  "review_required_action_ids": [],
  "blocked_action_ids": [],
  "blocked_rationales": [],
  "operator_summary": ["Ready to repair."],
  "notes": []
}
""".strip()
                                }
                            ]
                        }
                    ]
                },
            )

    monkeypatch.setattr(repair_strategist_service.httpx, "Client", _StubClient)
    strategist = OpenAIRepairStrategist(api_key="test-key", model_name="gpt-test")
    result = strategist.generate_strategy(_strategy_request())

    assert captured["url"] == "https://api.openai.com/v1/responses"
    assert captured["headers"]["Authorization"] == "Bearer test-key"
    assert captured["json"]["text"]["format"]["type"] == "json_schema"
    schema = captured["json"]["text"]["format"]["schema"]
    assert schema["required"] == [
        "strategy_status",
        "strategy_provider",
        "strategy_model",
        "strategy_summary",
        "grouped_themes",
        "recommended_action_ids",
        "review_required_action_ids",
        "blocked_action_ids",
        "blocked_rationales",
        "operator_summary",
        "notes",
    ]
    assert schema["additionalProperties"] is False
    theme_schema = schema["$defs"]["RepairStrategyTheme"]
    assert theme_schema["required"] == ["title", "summary", "action_ids"]
    assert theme_schema["additionalProperties"] is False
    assert schema["properties"]["recommended_action_ids"]["items"]["enum"] == ["trim-payer"]
    prompt_payload = json.loads(captured["json"]["input"][1]["content"][0]["text"])
    assert set(prompt_payload) == {
        "session_id",
        "dataset_name",
        "preferred_domain",
        "extract_family",
        "row_meaning",
        "selected_sheet",
        "supporting_sheets",
        "protected_fields",
        "blocked_items",
        "ambiguous_items",
        "analyze_summary",
        "allowed_action_ids",
        "omitted_action_count",
        "omitted_safe_action_count",
        "omitted_review_action_count",
        "preblocked_action_count",
        "candidate_groups",
        "candidate_actions",
        "response_rules",
        "output_schema",
    }
    assert prompt_payload["candidate_actions"][0]["action_id"] == "trim-payer"
    assert prompt_payload["candidate_actions"][0]["ordinal"] == 1
    assert prompt_payload["candidate_actions"][0]["preview_summary"] == "Trims payer whitespace."
    assert prompt_payload["allowed_action_ids"] == ["trim-payer"]
    assert "field_profiles" not in prompt_payload
    assert "quality_findings" not in prompt_payload
    assert "dataset_summary" not in prompt_payload
    assert "readiness_decision" not in prompt_payload
    assert "confidence_summary" not in prompt_payload
    assert result.strategy_provider == "openai"
    assert result.strategy_model == "gpt-test"
    assert result.recommended_action_ids == ["trim-payer"]


def test_ollama_repair_strategist_checks_tags_and_parses_chat_payload(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []
    payloads: list[dict[str, object]] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:  # noqa: D401 - test stub
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def get(self, url):
            calls.append(("GET", url))
            return _StubHttpxResponse(200, {"models": [{"name": "llama3.1:8b"}]})

        def post(self, url, *, json=None):
            calls.append(("POST", url))
            payloads.append(json)
            assert json["model"] == "llama3.1:8b"
            return _StubHttpxResponse(
                200,
                {
                    "message": {
                        "content": """
{
  "strategy_status": "ready",
  "strategy_provider": "ollama",
  "strategy_model": "llama3.1:8b",
  "strategy_summary": ["Ollama strategist accepted the repair plan."],
  "grouped_themes": [{"title": "Structural Cleanup", "summary": "Trim noisy labels.", "action_ids": ["trim-payer"]}],
  "recommended_action_ids": ["trim-payer"],
  "review_required_action_ids": [],
  "blocked_action_ids": [],
  "blocked_rationales": [],
  "operator_summary": ["Ready to repair."],
  "notes": []
}
""".strip()
                    }
                },
            )

    monkeypatch.setattr(repair_strategist_service.httpx, "Client", _StubClient)
    monkeypatch.setenv("WORKFLOW_ACCEPTANCE_MODE", "true")
    monkeypatch.setenv("MODULE2_OLLAMA_SEED", "20260405")
    strategist = OllamaRepairStrategist(base_url="http://localhost:11434", model_name="llama3.1:8b")
    result = strategist.generate_strategy(_strategy_request())

    assert calls[0] == ("GET", "http://localhost:11434/api/tags")
    assert calls[1] == ("POST", "http://localhost:11434/api/chat")
    assert payloads[0]["keep_alive"] == "15m"
    assert payloads[0]["options"]["temperature"] == 0
    assert payloads[0]["options"]["num_ctx"] == 8192
    assert payloads[0]["options"]["top_k"] == 30
    assert payloads[0]["options"]["top_p"] == 0.85
    assert payloads[0]["options"]["repeat_penalty"] == 1.05
    assert payloads[0]["options"]["seed"] == 20260405
    assert "local report workflow" in payloads[0]["messages"][0]["content"]
    prompt_payload = json.loads(payloads[0]["messages"][1]["content"])
    assert prompt_payload["candidate_actions"][0]["action_id"] == "trim-payer"
    assert prompt_payload["candidate_actions"][0]["preview_summary"] == "Trims payer whitespace."
    assert "downstream_impact" not in prompt_payload["candidate_actions"][0]
    assert result.strategy_provider == "ollama"
    assert result.strategy_model == "llama3.1:8b"
    assert result.recommended_action_ids == ["trim-payer"]


def test_ollama_repair_strategist_recovers_from_invalid_json_with_deterministic_plan(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:  # noqa: D401 - test stub
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def get(self, url):
            calls.append(("GET", url))
            return _StubHttpxResponse(200, {"models": [{"name": "qwen2.5:14b"}]})

        def post(self, url, *, json=None):
            calls.append(("POST", url))
            return _StubHttpxResponse(
                200,
                {
                    "message": {
                        "content": (
                            '{"strategy_status":"ready","strategy_provider":"ollama","strategy_model":"qwen2.5:14b",'
                            '"strategy_summary":["Partial local response"],"grouped_themes":[{"title":"Structural Cleanup",'
                            '"summary":"Trim noisy labels.","action_ids":["trim-payer"]}],"recommended_action_ids":["trim-payer"],'
                            '"review_required_action_ids":['
                        )
                    }
                },
            )

    monkeypatch.setattr(repair_strategist_service.httpx, "Client", _StubClient)

    strategist = OllamaRepairStrategist(base_url="http://localhost:11434", model_name="qwen2.5:14b")
    result = strategist.generate_strategy(_strategy_request())

    assert calls[0] == ("GET", "http://localhost:11434/api/tags")
    assert calls[1] == ("POST", "http://localhost:11434/api/chat")
    assert result.strategy_provider == "ollama"
    assert result.strategy_model == "qwen2.5:14b"
    assert result.strategy_status == "ready"
    assert result.recommended_action_ids == ["trim-payer"]
    assert any("deterministic recovery" in item.lower() for item in result.operator_summary)
    assert any("invalid" in item.lower() for item in result.notes)


def test_ollama_repair_strategist_wraps_connectivity_failures_as_value_error(monkeypatch) -> None:
    class _OfflineClient:
        def __init__(self, *args, **kwargs) -> None:  # noqa: D401 - test stub
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def get(self, url):
            request = httpx.Request("GET", url)
            raise httpx.ConnectError("[WinError 10061] actively refused", request=request)

    monkeypatch.setattr(repair_strategist_service.httpx, "Client", _OfflineClient)

    with pytest.raises(ValueError, match="Ollama strategist is unavailable"):
        OllamaRepairStrategist(base_url="http://127.0.0.1:11434", model_name="phi4:14b")


def test_smoke_test_repair_strategist_supports_fixture_mode(monkeypatch) -> None:
    monkeypatch.setenv("MODULE2_LLM_TEST_MODE", "fixture")
    monkeypatch.delenv("MODULE2_LLM_PROVIDER", raising=False)

    result = smoke_test_repair_strategist()

    assert isinstance(repair_strategist_service.create_repair_strategist_provider(), FixtureRepairStrategist)
    assert result.strategy_provider == "fixture"
    assert result.strategy_status == "ready"
    assert result.recommended_action_ids == ["smoke-action"]


def test_create_repair_strategist_provider_defaults_to_openai(monkeypatch) -> None:
    monkeypatch.delenv("MODULE2_LLM_TEST_MODE", raising=False)
    monkeypatch.delenv("MODULE2_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(
        repair_strategist_service.provider_runtime,
        "resolve_runtime",
        lambda **kwargs: provider_runtime.ProviderRuntimeResolution(
            desired_provider="openai",
            desired_model=DEFAULT_OPENAI_MODEL,
            effective_provider="openai",
            effective_model=DEFAULT_OPENAI_MODEL,
            status="ready",
            compatibility_status="ready",
        ),
    )

    provider = repair_strategist_service.create_repair_strategist_provider()

    assert isinstance(provider, OpenAIRepairStrategist)
    assert provider.model_name == DEFAULT_OPENAI_MODEL


def test_resolve_repair_strategist_provider_falls_back_to_openai_when_ollama_is_unavailable(
    monkeypatch,
) -> None:
    monkeypatch.delenv("MODULE2_LLM_TEST_MODE", raising=False)
    monkeypatch.setenv("MODULE2_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "phi4:14b")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
    monkeypatch.setattr(repair_strategist_service, "OpenAIRepairStrategist", _OpenAiFallbackRepairStrategist)
    monkeypatch.setattr(
        repair_strategist_service.provider_runtime,
        "resolve_runtime",
        lambda **kwargs: provider_runtime.ProviderRuntimeResolution(
            desired_provider="ollama",
            desired_model="phi4:14b",
            effective_provider="openai",
            effective_model=DEFAULT_OPENAI_MODEL,
            status="fallback",
            compatibility_status="fallback",
            fallback_reason="Ollama model 'phi4:14b' is not installed. Available models: []",
            retry_hint="OpenAI handled this run. Install phi4:14b in Ollama or run scripts/setup-openai.ps1 to make OpenAI the saved default.",
        ),
    )

    resolution = resolve_repair_strategist_provider()
    provider = repair_strategist_service.create_repair_strategist_provider()

    assert resolution.preferred_provider == "ollama"
    assert resolution.preferred_model == "phi4:14b"
    assert resolution.effective_provider == "openai"
    assert resolution.effective_model == DEFAULT_OPENAI_MODEL
    assert "not installed" in (resolution.fallback_reason or "").lower()
    assert isinstance(provider, _OpenAiFallbackRepairStrategist)
    assert getattr(provider, "preferred_provider") == "ollama"
    assert getattr(provider, "effective_provider") == "openai"
    assert "setup-openai" in (getattr(provider, "retry_hint") or "")


def test_resolve_repair_strategist_provider_blocks_when_ollama_fails_and_openai_is_missing(
    monkeypatch,
) -> None:
    monkeypatch.delenv("MODULE2_LLM_TEST_MODE", raising=False)
    monkeypatch.setenv("MODULE2_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("OLLAMA_MODEL", "phi4:14b")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(
        repair_strategist_service.provider_runtime,
        "resolve_runtime",
        lambda **kwargs: provider_runtime.ProviderRuntimeResolution(
            desired_provider="ollama",
            desired_model="phi4:14b",
            effective_provider=None,
            effective_model=None,
            status="blocked",
            compatibility_status="blocked",
            fallback_reason="Ollama model 'phi4:14b' is not installed. Available models: [] OpenAI is not configured.",
            retry_hint="Install the configured Ollama model or set OPENAI_API_KEY, then retry repair planning.",
        ),
    )

    with pytest.raises(RepairStrategistProviderError) as exc_info:
        resolve_repair_strategist_provider()

    assert "openai is not configured" in str(exc_info.value).lower()
    assert "install the configured ollama model" in (exc_info.value.retry_hint or "").lower()


def test_module2_local_best_quality_defaults_to_qwen14_and_disables_fallback(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("LAUNCHER_DESIRED_MODULE2_PROVIDER", "ollama")
    monkeypatch.delenv("MODULE2_OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("MODULE2_ALLOW_OLLAMA_FALLBACK", raising=False)

    assert repair_strategist_service._ollama_model_name() == "qwen2.5:14b"
    assert repair_strategist_service._module2_allow_ollama_fallback() is False


def test_repair_plan_records_provider_fallback_metadata(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _FallbackMetadataRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session-fallback", loaded)

    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    assert repair_plan.preferred_strategy_provider == "ollama"
    assert repair_plan.preferred_strategy_model == "phi4:14b"
    assert repair_plan.strategy_provider == "openai"
    assert repair_plan.strategy_model == DEFAULT_OPENAI_MODEL
    assert "not installed" in (repair_plan.strategy_fallback_reason or "").lower()
    assert "setup-openai" in (repair_plan.strategy_retry_hint or "")
    assert any("used openai" in item.lower() for item in repair_plan.summary)
    assert any("preferred module 2 strategist ollama" in item.lower() for item in repair_plan.warnings)


def test_module2_preflight_blocks_when_openai_key_is_missing_without_confirmed_fallback() -> None:
    result = _run_powershell(
        ". .\\scripts\\module2-llm-preflight.ps1; "
        "$result = Invoke-Module2LlmPreflight -RepoRoot (Get-Location).Path -FailureMode SoftFail; "
        "$result | ConvertTo-Json -Depth 5 -Compress",
        env_overrides={
            "MODULE2_LLM_TEST_MODE": "1",
            "MODULE2_LLM_PROVIDER": "openai",
            "OPENAI_API_KEY": None,
            "OPENAI_MODEL": None,
            "OLLAMA_BASE_URL": None,
            "OLLAMA_MODEL": None,
        },
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["status"] == "blocked"
    assert payload["provider"] == "openai"
    assert payload["preferred_provider"] == "openai"
    assert "openai" in (payload["message"] or "").lower()
    assert payload["retry_hint"]


def test_module2_preflight_autostarts_local_ollama_when_loopback_is_refused() -> None:
    command = r"""
$script:probeCount = 0
$script:started = $false
function Invoke-WebRequest {
  param([string]$Uri, [string]$Method, [int]$TimeoutSec, [switch]$UseBasicParsing, [string]$ErrorAction)
  $script:probeCount += 1
  if ($script:probeCount -eq 1) {
    throw [System.Exception]::new("No connection could be made because the target machine actively refused it")
  }
  return [pscustomobject]@{ StatusCode = 200 }
}
function Invoke-RestMethod {
  param([string]$Uri, [string]$Method, [int]$TimeoutSec, [string]$ErrorAction)
  if ($Uri -like "*api/tags") {
    return [pscustomobject]@{ models = @([pscustomobject]@{ name = "phi4:14b" }) }
  }
  throw "Unexpected URI: $Uri"
}
function Get-Command {
  param([string]$Name, [string]$ErrorAction)
  if ($Name -eq "ollama") {
    return [pscustomobject]@{ Source = "C:\mock\ollama.exe" }
  }
  throw "Unexpected command lookup: $Name"
}
function Start-Process {
  param([string]$FilePath, [object[]]$ArgumentList, [string]$WindowStyle, [switch]$PassThru)
  $script:started = $true
  return [pscustomobject]@{ Id = 4242 }
}
function Start-Sleep {
  param([int]$Milliseconds)
}
. .\scripts\module2-llm-preflight.ps1
$result = Invoke-Module2LlmPreflight -RepoRoot (Get-Location).Path -FailureMode HardFail
[pscustomobject]@{
  started = $script:started
  probes = $script:probeCount
  status = $result.status
  provider = $result.provider
  model = $result.model
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(
        command,
        env_overrides={
            "MODULE2_LLM_TEST_MODE": "fixture",
            "MODULE2_LLM_PROVIDER": "ollama",
            "OPENAI_API_KEY": None,
            "OPENAI_MODEL": None,
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
            "OLLAMA_MODEL": "phi4:14b",
        },
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["started"] is True
    assert payload["probes"] >= 2
    assert payload["status"] == "ready"
    assert payload["provider"] == "ollama"


def test_module2_preflight_falls_back_to_openai_when_ollama_model_is_missing() -> None:
    command = r"""
function Invoke-WebRequest {
  param([string]$Uri, [string]$Method, [int]$TimeoutSec, [switch]$UseBasicParsing, [string]$ErrorAction)
  return [pscustomobject]@{ StatusCode = 200 }
}
function Invoke-RestMethod {
  param([string]$Uri, [string]$Method, [int]$TimeoutSec, [string]$ErrorAction)
  if ($Uri -like "*api/tags") {
    return [pscustomobject]@{ models = @() }
  }
  throw "Unexpected URI: $Uri"
}
. .\scripts\module2-llm-preflight.ps1
$result = Invoke-Module2LlmPreflight -RepoRoot (Get-Location).Path -FailureMode HardFail
[pscustomobject]@{
  status = $result.status
  provider = $result.provider
  preferred_provider = $result.preferred_provider
  fallback_reason = $result.fallback_reason
  retry_hint = $result.retry_hint
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(
        command,
        env_overrides={
            "MODULE2_LLM_TEST_MODE": "fixture",
            "MODULE2_LLM_PROVIDER": "ollama",
            "OPENAI_API_KEY": "test-key",
            "OPENAI_MODEL": DEFAULT_OPENAI_MODEL,
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
            "OLLAMA_MODEL": "phi4:14b",
        },
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["status"] == "ready"
    assert payload["provider"] == "openai"
    assert payload["preferred_provider"] == "ollama"
    assert "not installed" in payload["fallback_reason"].lower()
    assert "setup-openai" in payload["retry_hint"]


def test_module2_preflight_hardfail_blocks_when_key_is_missing_without_confirmed_fallback() -> None:
    result = _run_powershell(
        ". .\\scripts\\module2-llm-preflight.ps1; "
        "Invoke-Module2LlmPreflight -RepoRoot (Get-Location).Path -FailureMode HardFail",
        env_overrides={
            "MODULE2_LLM_TEST_MODE": "1",
            "MODULE2_LLM_PROVIDER": "openai",
            "OPENAI_API_KEY": None,
            "OPENAI_MODEL": None,
            "OLLAMA_BASE_URL": None,
            "OLLAMA_MODEL": None,
        },
    )

    assert result.returncode != 0
    combined_output = "\n".join(part for part in [result.stdout, result.stderr] if part)
    assert "openai" in combined_output.lower()
    assert "fallback" in combined_output.lower()


def test_sample_encounter_workbook_auto_resolves_to_healthcare_lens() -> None:
    workbook_path = REPO_ROOT / "sample datasets" / "clinical_encounter_demo_500.xlsx"

    loaded = profiling.load_dataset(workbook_path)
    profile = profiling.build_profile("sample-encounter", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)

    assert profile.preferred_domain == "auto"
    assert profile.resolved_domain == "healthcare"
    assert profile.resolved_entity == "healthcare_encounter"
    assert profile.auto_lens_applied is True
    assert "healthcare" in (profile.domain_resolution_summary or "").lower()
    assert semantic_model.entity_name == "healthcare_encounter"
    assert any(metric.metric_id == "avg_time_to_provider" for metric in semantic_model.derived_metrics)
    assert any(metric.metric_id == "ed_length_of_stay" for metric in semantic_model.derived_metrics)


def test_setup_ollama_backup_ignores_conflicting_global_helper_names() -> None:
    command = r"""
function Get-OllamaCommand { throw "global Get-OllamaCommand collision invoked" }
function Test-OllamaModelInstalled { throw "global Test-OllamaModelInstalled collision invoked" }
function Install-OllamaModel { throw "global Install-OllamaModel collision invoked" }
function Resolve-BackendPython { throw "global Resolve-BackendPython collision invoked" }
function Invoke-BackendLlmProbe { throw "global Invoke-BackendLlmProbe collision invoked" }
function Set-ScopedProcessEnvValue { throw "global Set-ScopedProcessEnvValue collision invoked" }
function Test-OllamaReachable { throw "global Test-OllamaReachable collision invoked" }
function Ensure-OllamaRunning { throw "global Ensure-OllamaRunning collision invoked" }
. .\scripts\setup-ollama-backup.ps1
function Backup-WriteMessage {
  param([string]$Message, [string]$Level = "INFO")
}
function Backup-ResolveBackendPython {
  param([string]$ResolvedRepoRoot)
  return "C:\mock\python.exe"
}
function Backup-GetOllamaCommand {
  return [pscustomobject]@{ Source = "C:\mock\ollama.exe" }
}
function Backup-TestOllamaModelInstalled {
  param([string]$BaseUrl, [string]$ModelName)
  return [pscustomobject]@{
    installed = $true
    installed_models = @("phi4:14b")
    message = ""
  }
}
function Backup-SetScopedProcessEnvValue {
  param([string]$Name, [string]$Value)
}
function Backup-InvokeBackendLlmProbe {
  param([string]$ResolvedRepoRoot, [string]$BackendPython, [string]$ModuleKey, [string]$Mode)
  return [pscustomobject]@{
    module = $ModuleKey
    status = "ready"
    effective_provider = "ollama"
    effective_model = "phi4:14b"
    fallback_reason = $null
  }
}
$result = Invoke-OllamaBackupSetup -ResolvedRepoRoot (Get-Location).Path -FailureMode HardFail -SkipInstallPrompt
[pscustomobject]@{
  status = $result.status
  provider = $result.provider
  model = $result.model
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["status"] == "ready"
    assert payload["provider"] == "ollama"
    assert payload["model"] == "phi4:14b"


def test_setup_ollama_backup_reports_invalid_helper_shape_cleanly() -> None:
    command = r"""
. .\scripts\setup-ollama-backup.ps1
function Backup-WriteMessage {
  param([string]$Message, [string]$Level = "INFO")
}
function Backup-ResolveBackendPython {
  param([string]$ResolvedRepoRoot)
  return "C:\mock\python.exe"
}
function Backup-GetOllamaCommand {
  return [pscustomobject]@{ Source = "C:\mock\ollama.exe" }
}
function Backup-TestOllamaModelInstalled {
  param([string]$BaseUrl, [string]$ModelName)
  return $true
}
Invoke-OllamaBackupSetup -ResolvedRepoRoot (Get-Location).Path -FailureMode HardFail -SkipInstallPrompt
"""

    result = _run_powershell(command)

    assert result.returncode != 0
    combined_output = "\n".join(part for part in [result.stdout, result.stderr] if part)
    assert "launcher integration error" in combined_output.lower()
    assert "invalid shape" in combined_output.lower()


def test_module2_preflight_ignores_conflicting_global_helper_names() -> None:
    command = r"""
function Resolve-BackendPython { throw "global Resolve-BackendPython collision invoked" }
function Invoke-BackendLlmProbe { throw "global Invoke-BackendLlmProbe collision invoked" }
function Set-ScopedProcessEnvValue { throw "global Set-ScopedProcessEnvValue collision invoked" }
function Test-OllamaReachable { throw "global Test-OllamaReachable collision invoked" }
function Ensure-OllamaRunning { throw "global Ensure-OllamaRunning collision invoked" }
. .\scripts\module2-llm-preflight.ps1
$result = Invoke-Module2LlmPreflight -RepoRoot (Get-Location).Path -FailureMode SoftFail
[pscustomobject]@{
  status = $result.status
  provider = $result.provider
  preferred_provider = $result.preferred_provider
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(
        command,
        env_overrides={
            "MODULE2_LLM_TEST_MODE": "1",
            "MODULE2_LLM_PROVIDER": "openai",
            "OPENAI_API_KEY": None,
            "OPENAI_MODEL": None,
            "OLLAMA_BASE_URL": None,
            "OLLAMA_MODEL": None,
        },
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["status"] == "blocked"
    assert payload["provider"] == "openai"
    assert payload["preferred_provider"] == "openai"


def test_probe_openai_model_uses_responses_endpoint(monkeypatch) -> None:
    captured: dict[str, object] = {}

    class _Response:
        status_code = 200

        def json(self) -> dict[str, object]:
            return {"id": "resp_probe"}

    class _Client:
        def __init__(self, *, timeout: float) -> None:
            captured["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url: str, *, headers: dict[str, str], json: dict[str, object]):
            captured["url"] = url
            captured["headers"] = headers
            captured["payload"] = json
            return _Response()

    monkeypatch.setattr(provider_runtime.httpx, "Client", _Client)

    probe = provider_runtime.probe_openai_model(
        api_key="test-key",
        model_name="gpt-5.4-mini",
        use_cache=False,
    )

    assert probe.available is True
    assert captured["url"] == "https://api.openai.com/v1/responses"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["model"] == "gpt-5.4-mini"
    assert payload["max_output_tokens"] == 16
    assert payload["store"] is False


def test_resolve_runtime_downgrades_to_compatible_openai_model(monkeypatch) -> None:
    def _probe_openai_model(*, model_name: str | None, **_: object) -> provider_runtime.ModelProbe:
        if model_name == "gpt-5.1":
            return provider_runtime.ModelProbe(
                provider="openai",
                model_name=model_name,
                available=True,
                issue_kind="ready",
            )
        return provider_runtime.ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="model_denied",
            message="Project does not have access to model gpt-5.4-mini.",
            retry_hint="Use a compatible OpenAI model.",
        )

    monkeypatch.setattr(provider_runtime, "probe_openai_model", _probe_openai_model)
    monkeypatch.setattr(
        provider_runtime,
        "probe_ollama_model",
        lambda **_: provider_runtime.ModelProbe(
            provider="ollama",
            model_name="phi4:14b",
            available=True,
            issue_kind="ready",
        ),
    )

    resolution = provider_runtime.resolve_runtime(
        desired_provider="openai",
        desired_model="gpt-5.4-mini",
        openai_api_key="test-key",
        openai_model_candidates=["gpt-5.4-mini", "gpt-5.1"],
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    assert resolution.status == "downgraded"
    assert resolution.effective_provider == "openai"
    assert resolution.effective_model == "gpt-5.1"
    assert "gpt-5.4-mini" in (resolution.fallback_reason or "")


def test_resolve_runtime_falls_back_to_ollama_when_openai_models_are_denied(monkeypatch) -> None:
    monkeypatch.setattr(
        provider_runtime,
        "probe_openai_model",
        lambda *, model_name, **_: provider_runtime.ModelProbe(
            provider="openai",
            model_name=model_name,
            available=False,
            issue_kind="model_denied",
            message="Project does not have access to the requested OpenAI model.",
            retry_hint="Use a compatible OpenAI model.",
        ),
    )
    monkeypatch.setattr(
        provider_runtime,
        "probe_ollama_model",
        lambda **_: provider_runtime.ModelProbe(
            provider="ollama",
            model_name="phi4:14b",
            available=True,
            issue_kind="ready",
        ),
    )

    resolution = provider_runtime.resolve_runtime(
        desired_provider="openai",
        desired_model="gpt-5.4",
        openai_api_key="test-key",
        openai_model_candidates=["gpt-5.4", "gpt-5.1"],
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    assert resolution.status == "fallback"
    assert resolution.effective_provider == "ollama"
    assert resolution.effective_model == "phi4:14b"
    assert "OpenAI" in (resolution.retry_hint or "")


def test_resolve_runtime_blocks_when_local_ollama_lock_disables_openai_fallback(monkeypatch) -> None:
    monkeypatch.setattr(
        provider_runtime,
        "probe_ollama_model",
        lambda **_: provider_runtime.ModelProbe(
            provider="ollama",
            model_name="qwen2.5:14b",
            available=False,
            issue_kind="model_missing",
            message="Ollama model 'qwen2.5:14b' is not installed.",
            retry_hint="Pull qwen2.5:14b in Ollama, then retry.",
        ),
    )
    monkeypatch.setattr(
        provider_runtime,
        "probe_openai_model",
        lambda *, model_name, **_: provider_runtime.ModelProbe(
            provider="openai",
            model_name=model_name,
            available=True,
            issue_kind="ready",
        ),
    )

    resolution = provider_runtime.resolve_runtime(
        desired_provider="ollama",
        desired_model="qwen2.5:14b",
        openai_api_key="test-key",
        openai_model_candidates=["gpt-5.4-mini", "gpt-5.1"],
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="qwen2.5:14b",
        allow_openai_fallback=False,
    )

    assert resolution.status == "blocked"
    assert resolution.effective_provider is None
    assert resolution.fallback_reason == "Ollama model 'qwen2.5:14b' is not installed."
    assert resolution.retry_hint == "Pull qwen2.5:14b in Ollama, then retry."


def test_launcher_ai_selection_allows_mixed_openai_and_ollama_without_count_crash() -> None:
    command = r"""
function Get-ResolvedEnvValue {
  param([string]$Name)
  if ($Name -eq "OPENAI_API_KEY") {
    return "test-key"
  }
  return $null
}
function Test-OllamaModelInstalled {
  param([string]$ModelName)
  return $true
}
function Read-MenuChoice {
  throw "Read-MenuChoice should not be called when phi4:14b is already installed."
}
function Install-OllamaModel {
  param([string]$ModelName)
  throw "Install-OllamaModel should not be called when phi4:14b is already installed."
}
. .\scripts\launcher-ai-selection.ps1
function Test-LauncherOllamaRuntimeReady {
  param([string]$ModuleKey, [string]$BaseUrl, [string]$ModelName)
  return [pscustomobject]@{
    available = $true
    message = $null
    retry_hint = $null
  }
}
$selection = [pscustomobject]@{
  module2 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
  module3 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module4 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4" }
}
[pscustomobject]@{
  runnable = (Ensure-LauncherSelectionIsRunnable -Selection $selection)
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["runnable"] is True


def test_launcher_ai_preset_helpers_are_strict_mode_safe() -> None:
    command = r"""
Set-StrictMode -Version Latest
. .\scripts\launcher-ai-selection.ps1
$advanced = New-AdvancedLauncherSelection `
  -Module2 ([pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }) `
  -Module3 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }) `
  -Module4 ([pscustomobject]@{ provider = "openai"; model = "gpt-5.4" })
[pscustomobject]@{
  recommended_cost_note = (Get-LauncherPresetSelection -PresetKey "recommended_quality_cost").cost_note
  lower_cost_note = (Get-LauncherPresetSelection -PresetKey "lower_cost").cost_note
  local_cost_note = (Get-LauncherPresetSelection -PresetKey "local_fast_fallback").cost_note
  best_quality_note = (Get-LauncherPresetSelection -PresetKey "local_best_quality").quality_note
  fast_module3_model = (Get-LauncherPresetSelection -PresetKey "local_fast_fallback").module3.model
  best_module3_model = (Get-LauncherPresetSelection -PresetKey "local_best_quality").module3.model
  advanced_label = $advanced.preset_label
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert "$0.018" in payload["recommended_cost_note"]
    assert "$0.014" in payload["lower_cost_note"]
    assert "zero for this launch" in payload["local_cost_note"].lower()
    assert "strongest local tier" in payload["best_quality_note"].lower()
    assert payload["fast_module3_model"] == "phi4:14b"
    assert payload["best_module3_model"] == "qwen2.5:14b"
    assert payload["advanced_label"] == "Advanced"


def test_launcher_ai_selection_allows_local_ollama_without_count_crash() -> None:
    command = r"""
function Get-ResolvedEnvValue {
  param([string]$Name)
  return $null
}
function Test-OllamaModelInstalled {
  param([string]$ModelName)
  return $true
}
function Read-MenuChoice {
  throw "Read-MenuChoice should not be called when phi4:14b is already installed."
}
function Install-OllamaModel {
  param([string]$ModelName)
  throw "Install-OllamaModel should not be called when phi4:14b is already installed."
}
. .\scripts\launcher-ai-selection.ps1
function Test-LauncherOllamaRuntimeReady {
  param([string]$ModuleKey, [string]$BaseUrl, [string]$ModelName)
  return [pscustomobject]@{
    available = $true
    message = $null
    retry_hint = $null
  }
}
$selection = [pscustomobject]@{
  module2 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
  module3 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
  module4 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
}
[pscustomobject]@{
  runnable = (Ensure-LauncherSelectionIsRunnable -Selection $selection)
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["runnable"] is True


def test_launcher_ai_selection_blocks_openai_without_api_key() -> None:
    command = r"""
function Get-ResolvedEnvValue {
  param([string]$Name)
  return $null
}
function Test-OllamaModelInstalled {
  param([string]$ModelName)
  return $true
}
function Read-MenuChoice {
  throw "Read-MenuChoice should not be called for this validation failure."
}
function Install-OllamaModel {
  param([string]$ModelName)
  throw "Install-OllamaModel should not be called for this validation failure."
}
. .\scripts\launcher-ai-selection.ps1
$selection = [pscustomobject]@{
  module2 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module3 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module4 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4" }
}
Ensure-LauncherSelectionIsRunnable -Selection $selection
"""

    result = _run_powershell(command)

    assert result.returncode != 0
    combined_output = "\n".join(part for part in [result.stdout, result.stderr] if part)
    assert "OPENAI_API_KEY" in combined_output


def test_launcher_ai_selection_offers_back_path_when_ollama_model_is_missing() -> None:
    command = r"""
$script:promptCount = 0
$script:installCount = 0
function Get-ResolvedEnvValue {
  param([string]$Name)
  return $null
}
function Test-OllamaModelInstalled {
  param([string]$ModelName)
  return $false
}
function Read-MenuChoice {
  param([string]$Title, [object[]]$Options, [int]$DefaultIndex)
  $script:promptCount += 1
  return [pscustomobject]@{ index = 2; label = "Back to provider selection" }
}
function Install-OllamaModel {
  param([string]$ModelName)
  $script:installCount += 1
}
. .\scripts\launcher-ai-selection.ps1
$selection = [pscustomobject]@{
  module2 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
  module3 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
  module4 = [pscustomobject]@{ provider = "ollama"; model = "phi4:14b" }
}
[pscustomobject]@{
  runnable = (Ensure-LauncherSelectionIsRunnable -Selection $selection)
  prompt_count = $script:promptCount
  install_count = $script:installCount
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["runnable"] is False
    assert payload["prompt_count"] == 1
    assert payload["install_count"] == 0


def test_launcher_ai_selection_validates_exact_best_quality_ollama_model() -> None:
    command = r"""
$script:checkedModels = @()
$script:lastPromptTitle = ""
function Get-ResolvedEnvValue {
  param([string]$Name)
  return $null
}
function Test-OllamaModelInstalled {
  param([string]$ModelName)
  $script:checkedModels += $ModelName
  return ($ModelName -eq "qwen2.5:14b")
}
function Read-MenuChoice {
  param([string]$Title, [object[]]$Options, [int]$DefaultIndex)
  $script:lastPromptTitle = $Title
  return [pscustomobject]@{ index = 2; label = "Back to provider selection" }
}
function Install-OllamaModel {
  param([string]$ModelName)
  throw "Install-OllamaModel should not be called when the user backs out."
}
. .\scripts\launcher-ai-selection.ps1
$selection = Get-LauncherPresetSelection -PresetKey "local_best_quality"
[pscustomobject]@{
  runnable = (Ensure-LauncherSelectionIsRunnable -Selection $selection)
  checked_models = @($script:checkedModels)
  prompt_title = $script:lastPromptTitle
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["runnable"] is False
    assert "qwen2.5:14b" in payload["checked_models"]
    assert "qwen2.5:32b" in payload["checked_models"]
    assert "qwen2.5:32b" in payload["prompt_title"]


def test_launcher_ai_selection_blocks_when_runtime_smoke_fails_for_local_best_quality() -> None:
    command = r"""
$script:runtimeChecks = @()
$script:lastPromptTitle = ""
function Get-ResolvedEnvValue {
  param([string]$Name)
  return $null
}
function Test-OllamaModelInstalled {
  param([string]$ModelName)
  return $true
}
function Read-MenuChoice {
  param([string]$Title, [object[]]$Options, [int]$DefaultIndex)
  $script:lastPromptTitle = $Title
  return [pscustomobject]@{ index = 2; label = "Back to provider selection" }
}
function Install-OllamaModel {
  param([string]$ModelName)
  throw "Install-OllamaModel should not be called when runtime smoke fails."
}
. .\scripts\launcher-ai-selection.ps1
function Test-LauncherOllamaRuntimeReady {
  param([string]$ModuleKey, [string]$BaseUrl, [string]$ModelName)
  $script:runtimeChecks += ("{0}:{1}" -f $ModuleKey, $ModelName)
  if ($ModelName -eq "qwen2.5:32b") {
    return [pscustomobject]@{
      available = $false
      message = "qwen2.5:32b failed the local smoke probe."
      retry_hint = "Retry after Ollama is responsive."
    }
  }
  return [pscustomobject]@{
    available = $true
    message = $null
    retry_hint = $null
  }
}
$selection = Get-LauncherPresetSelection -PresetKey "local_best_quality"
[pscustomobject]@{
  runnable = (Ensure-LauncherSelectionIsRunnable -Selection $selection)
  runtime_checks = @($script:runtimeChecks)
  prompt_title = $script:lastPromptTitle
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["runnable"] is False
    assert "module2:qwen2.5:14b" in payload["runtime_checks"]
    assert "module4:qwen2.5:32b" in payload["runtime_checks"]
    assert "qwen2.5:32b" in payload["prompt_title"]


def test_setup_ollama_backup_scopes_smoke_checks_to_requested_modules() -> None:
    command = r"""
. .\scripts\setup-ollama-backup.ps1
function Backup-WriteMessage {
  param([string]$Message, [string]$Level = "INFO")
}
function Backup-ResolveBackendPython {
  param([string]$ResolvedRepoRoot)
  return "C:\mock\python.exe"
}
function Backup-GetOllamaCommand {
  return [pscustomobject]@{ Source = "C:\mock\ollama.exe" }
}
function Backup-TestOllamaModelInstalled {
  param([string]$BaseUrl, [string]$ModelName)
  return [pscustomobject]@{
    installed = $true
    installed_models = @("phi4:14b")
    message = ""
  }
}
$script:probed = @()
function Backup-SetScopedProcessEnvValue {
  param([string]$Name, [string]$Value)
}
function Backup-InvokeBackendLlmProbe {
  param([string]$ResolvedRepoRoot, [string]$BackendPython, [string]$ModuleKey, [string]$Mode)
  $script:probed += $ModuleKey
  return [pscustomobject]@{
    module = $ModuleKey
    status = "ready"
    effective_provider = "ollama"
    effective_model = "phi4:14b"
  }
}
$result = Invoke-OllamaBackupSetup -ResolvedRepoRoot (Get-Location).Path -FailureMode HardFail -SkipInstallPrompt -ModuleKeys @("module3")
[pscustomobject]@{
  probed = @($script:probed)
  summary = @($result.summary)
} | ConvertTo-Json -Depth 5 -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["probed"] == ["module3"]
    assert any("Module 3 smoke" in item for item in payload["summary"])


def test_run_me_skips_ollama_backup_for_clean_openai_launch() -> None:
    command = r"""
. .\scripts\run-me.ps1
$script:backupCalls = 0
$script:allowFlags = @{}
function Resolve-ModuleSelectionRuntime {
  param([string]$ModuleKey, [object]$ModuleSelection, [bool]$AllowOllamaFallback = $true, [switch]$AllowBlockedResult)
  $script:allowFlags[$ModuleKey] = $AllowOllamaFallback
  return [pscustomobject]@{
    provider = $ModuleSelection.provider
    model = $ModuleSelection.model
    desired_provider = $ModuleSelection.provider
    desired_model = $ModuleSelection.model
    status = "ready"
    fallback_reason = $null
    retry_hint = $null
  }
}
function Invoke-OllamaBackupSetup {
  param([string]$ResolvedRepoRoot, [string]$FailureMode, [switch]$SkipInstallPrompt, [string[]]$ModuleKeys)
  $script:backupCalls += 1
  return [pscustomobject]@{ summary = @("unexpected backup call") }
}
$selection = [pscustomobject]@{
  preset_key = "recommended_quality_cost"
  preset_label = "Recommended quality/cost"
  cost_note = "cost"
  quality_note = "quality"
  module2 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module3 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module4 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4" }
}
$resolved = Resolve-EffectiveLauncherSelection -Selection $selection
[pscustomobject]@{
  backup_calls = $script:backupCalls
  module2_allow = $script:allowFlags["module2"]
  module3_allow = $script:allowFlags["module3"]
  module4_allow = $script:allowFlags["module4"]
  module4_provider = $resolved.module4.provider
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["backup_calls"] == 0
    assert payload["module2_allow"] is False
    assert payload["module3_allow"] is False
    assert payload["module4_allow"] is False
    assert payload["module4_provider"] == "openai"


def test_run_me_confirms_before_openai_falls_back_to_ollama() -> None:
    command = r"""
. .\scripts\run-me.ps1
$script:backupModuleKeys = @()
function Resolve-ModuleSelectionRuntime {
  param([string]$ModuleKey, [object]$ModuleSelection, [bool]$AllowOllamaFallback = $true, [switch]$AllowBlockedResult)
  if ($ModuleSelection.provider -eq "ollama") {
    return [pscustomobject]@{
      provider = "ollama"
      model = "phi4:14b"
      desired_provider = "ollama"
      desired_model = "phi4:14b"
      status = "ready"
      fallback_reason = $null
      retry_hint = $null
    }
  }
  if ($ModuleKey -eq "module3") {
    return [pscustomobject]@{
      provider = $null
      model = $null
      desired_provider = "openai"
      desired_model = "gpt-5.4-mini"
      status = "blocked"
      fallback_reason = "insufficient_quota"
      retry_hint = "Confirm the OpenAI billing state."
    }
  }
  return [pscustomobject]@{
    provider = "openai"
    model = $ModuleSelection.model
    desired_provider = "openai"
    desired_model = $ModuleSelection.model
    status = "ready"
    fallback_reason = $null
    retry_hint = $null
  }
}
function Read-MenuChoice {
  param([string]$Title, [object[]]$Options, [int]$DefaultIndex)
  return [pscustomobject]@{ index = 1; label = "Use Ollama for affected modules" }
}
function Invoke-OllamaBackupSetup {
  param([string]$ResolvedRepoRoot, [string]$FailureMode, [switch]$SkipInstallPrompt, [string[]]$ModuleKeys)
  $script:backupModuleKeys = @($ModuleKeys)
  return [pscustomobject]@{ summary = @("backup ok") }
}
$selection = [pscustomobject]@{
  preset_key = "recommended_quality_cost"
  preset_label = "Recommended quality/cost"
  cost_note = "cost"
  quality_note = "quality"
  module2 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module3 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module4 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4" }
}
$resolved = Resolve-EffectiveLauncherSelection -Selection $selection
[pscustomobject]@{
  backup_keys = @($script:backupModuleKeys)
  module3_provider = $resolved.module3.provider
  module3_desired_provider = $resolved.module3.desired_provider
  module3_fallback_confirmed = $resolved.module3.fallback_confirmed
  module3_fallback_reason = $resolved.module3.fallback_reason
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["backup_keys"] == ["module3"]
    assert payload["module3_provider"] == "ollama"
    assert payload["module3_desired_provider"] == "openai"
    assert payload["module3_fallback_confirmed"] is True
    assert payload["module3_fallback_reason"] == "insufficient_quota"


def test_run_me_returns_to_selection_when_fallback_is_declined() -> None:
    command = r"""
. .\scripts\run-me.ps1
$script:backupCalls = 0
function Resolve-ModuleSelectionRuntime {
  param([string]$ModuleKey, [object]$ModuleSelection, [bool]$AllowOllamaFallback = $true, [switch]$AllowBlockedResult)
  if ($ModuleKey -eq "module4") {
    return [pscustomobject]@{
      provider = $null
      model = $null
      desired_provider = "openai"
      desired_model = "gpt-5.4"
      status = "blocked"
      fallback_reason = "insufficient_quota"
      retry_hint = "Confirm the OpenAI billing state."
    }
  }
  return [pscustomobject]@{
    provider = "openai"
    model = $ModuleSelection.model
    desired_provider = "openai"
    desired_model = $ModuleSelection.model
    status = "ready"
    fallback_reason = $null
    retry_hint = $null
  }
}
function Read-MenuChoice {
  param([string]$Title, [object[]]$Options, [int]$DefaultIndex)
  return [pscustomobject]@{ index = 2; label = "Back to provider selection" }
}
function Invoke-OllamaBackupSetup {
  param([string]$ResolvedRepoRoot, [string]$FailureMode, [switch]$SkipInstallPrompt, [string[]]$ModuleKeys)
  $script:backupCalls += 1
  throw "backup should not run when fallback is declined"
}
$selection = [pscustomobject]@{
  preset_key = "recommended_quality_cost"
  preset_label = "Recommended quality/cost"
  cost_note = "cost"
  quality_note = "quality"
  module2 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module3 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4-mini" }
  module4 = [pscustomobject]@{ provider = "openai"; model = "gpt-5.4" }
}
$resolved = Resolve-EffectiveLauncherSelection -Selection $selection
[pscustomobject]@{
  returned_to_selection = ($null -eq $resolved)
  backup_calls = $script:backupCalls
} | ConvertTo-Json -Compress
"""

    result = _run_powershell(command)

    assert result.returncode == 0
    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["returned_to_selection"] is True
    assert payload["backup_calls"] == 0


def test_setup_openai_rejects_invalid_key_without_persisting_user_env() -> None:
    before_provider = _read_user_environment_variable("MODULE2_LLM_PROVIDER")
    before_key = _read_user_environment_variable("OPENAI_API_KEY")
    before_model = _read_user_environment_variable("OPENAI_MODEL")

    result = _run_powershell(
        "& .\\scripts\\setup-openai.ps1 -ApiKey 'bad-key' -Model 'gpt-5.4-mini'",
        env_overrides={
            "MODULE2_LLM_TEST_MODE": None,
        },
    )

    assert result.returncode != 0
    combined_output = "\n".join(part for part in [result.stdout, result.stderr] if part)
    assert "starting with 'sk-'" in combined_output
    assert _read_user_environment_variable("MODULE2_LLM_PROVIDER") == before_provider
    assert _read_user_environment_variable("OPENAI_API_KEY") == before_key
    assert _read_user_environment_variable("OPENAI_MODEL") == before_model


def test_partial_module2_completion_does_not_count_as_complete(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    client = TestClient(app)
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_path("messy_operations").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("messy_operations.csv", handle, "text/csv")},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()

    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_response.raise_for_status()
    repair_payload = repair_response.json()
    actions = repair_payload["repair_plan"]["actions"]
    approved = [
        item["action_id"]
        for item in actions
        if item["kind"] in {"trim_whitespace", "normalize_category_case", "parse_datetime"}
    ]
    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={
            "action_decisions": [
                *[{"action_id": action_id, "decision": "apply"} for action_id in approved],
                *[
                    {"action_id": item["action_id"], "decision": "defer"}
                    for item in actions
                    if item.get("requires_review") and item["action_id"] not in approved
                ],
            ]
        },
    )
    approval_response.raise_for_status()

    store = SessionStore(get_settings())
    store.update_fields(
        session_id,
        repair_execution_receipt_json=None,
        working_layer_summary_json=None,
        residual_risk_summary_json=None,
        modeling_readiness_json=None,
        run_state_json=None,
    )
    snapshot = store.get_snapshot(session_id)

    assert snapshot.cleaned_dataset is not None
    assert snapshot.run_state.repair_execution_status == "needs_retry"
    assert snapshot.run_state.status != "complete"


def test_working_layer_download_and_preview_routes_return_deterministic_sample(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    large_csv = tmp_path / "large_operations.csv"
    repeated = _build_large_operations_csv(large_csv)
    client = TestClient(app)
    session_id, repair_payload = _create_repair_session(
        client,
        large_csv,
        upload_name="large_operations.csv",
    )
    actions = repair_payload["repair_plan"]["actions"]
    apply_ids, deferred_ids, decisions = _build_action_decisions(
        actions,
        apply_kinds={"trim_whitespace", "normalize_category_case", "parse_datetime"},
    )
    assert apply_ids

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": decisions},
    )
    approval_response.raise_for_status()
    approval_payload = approval_response.json()
    preview_snapshot = approval_payload["working_layer_preview"]

    assert preview_snapshot["row_count"] == len(repeated)
    assert preview_snapshot["changed_row_count"] > 0
    assert preview_snapshot["truncated"] is True
    assert 0 < preview_snapshot["sample_size"] <= 100
    assert len(preview_snapshot["rows"]) == preview_snapshot["sample_size"]
    if deferred_ids:
        assert set(preview_snapshot["deferred_action_ids"]) == set(deferred_ids)
        assert all(
            not set(row["action_ids"]).intersection(deferred_ids)
            for row in preview_snapshot["rows"]
        )

    preview_response_a = client.get(f"/api/sessions/{session_id}/working-layer/preview")
    preview_response_a.raise_for_status()
    preview_response_b = client.get(f"/api/sessions/{session_id}/working-layer/preview")
    preview_response_b.raise_for_status()
    assert preview_response_a.json() == preview_response_b.json()
    assert preview_response_a.json()["rows"] == preview_snapshot["rows"]
    assert preview_response_a.json()["mode"] == "all"
    assert preview_response_a.json()["active_action_id"] is None
    assert preview_response_a.json()["active_field_name"] is None
    assert preview_response_a.json()["empty_reason"] is None

    changed_only_response = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"mode": "changed_only"},
    )
    changed_only_response.raise_for_status()
    changed_only_payload = changed_only_response.json()
    assert changed_only_payload["rows"]
    assert changed_only_payload["sample_size"] == len(changed_only_payload["rows"])
    assert all(row["changed"] for row in changed_only_payload["rows"])

    field_filter = preview_snapshot["field_filters"][0]["key"]
    filtered_by_field = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"field_name": field_filter},
    )
    filtered_by_field.raise_for_status()
    filtered_by_field_payload = filtered_by_field.json()
    assert filtered_by_field_payload["rows"]
    assert all(field_filter in row["changed_fields"] for row in filtered_by_field_payload["rows"])

    action_filter = preview_snapshot["action_filters"][0]["key"]
    filtered_by_action = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"action_id": action_filter},
    )
    filtered_by_action.raise_for_status()
    filtered_by_action_payload = filtered_by_action.json()
    assert filtered_by_action_payload["rows"]
    assert all(action_filter in row["action_ids"] for row in filtered_by_action_payload["rows"])
    assert filtered_by_action_payload["mode"] == "all"
    assert filtered_by_action_payload["active_action_id"] == action_filter
    assert filtered_by_action_payload["active_field_name"] is None

    receipt_entries = approval_payload["repair_execution_receipt"]["entries"]
    empty_focus_entry = next((entry for entry in receipt_entries if entry["rows_changed"] == 0), None)
    assert empty_focus_entry is not None
    empty_focus_response = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"mode": "changed_only", "action_id": empty_focus_entry["action_id"]},
    )
    empty_focus_response.raise_for_status()
    empty_focus_payload = empty_focus_response.json()
    assert empty_focus_payload["rows"] == []
    assert empty_focus_payload["sample_size"] == 0
    assert empty_focus_payload["mode"] == "changed_only"
    assert empty_focus_payload["active_action_id"] == empty_focus_entry["action_id"]
    assert empty_focus_payload["active_field_name"] is None
    assert empty_focus_payload["empty_reason"] == "No sampled changed rows match the current preview focus."
    if deferred_ids:
        assert all(
            entry["status"] == "deferred"
            for entry in receipt_entries
            if entry["action_id"] in deferred_ids
        )

    download_response = client.get(f"/api/sessions/{session_id}/working-layer/download")
    download_response.raise_for_status()
    assert download_response.headers["content-type"].startswith("text/csv")
    assert "large_operations_working_layer.csv" in download_response.headers["content-disposition"]

    downloaded_frame = pd.read_csv(BytesIO(download_response.content))
    assert downloaded_frame.shape[0] == len(repeated)
    assert downloaded_frame.shape[1] == approval_payload["cleaned_dataset"]["column_count"]


def test_xlsx_ingest_prefers_data_sheet_and_healthcare_context(tmp_path) -> None:
    xlsx_path = tmp_path / "synthetic_ehr_extract.xlsx"
    _build_healthcare_workbook(xlsx_path)

    loaded = profiling.load_dataset(xlsx_path, preferred_domain="healthcare")
    profile = profiling.build_profile("ehr-session", loaded, preferred_domain="healthcare", domain_locked_by_user=True)

    assert loaded.selected_sheet == "EHR_Extract"
    assert profile.ingestion_audit.suggested_data_sheet == "EHR_Extract"
    assert set(profile.ingestion_audit.supporting_sheets) == {"README", "Data_Dictionary"}
    assert profile.extract_family in {"encounter_adt", "encounter_clinical_summary", "encounter_revenue_cycle"}
    assert profile.row_meaning == "one row per encounter"
    assert "encounter_id" in profile.protected_fields
    assert any(item.field_name == "payer" and item.family == "revenue_cycle_context" for item in profile.field_semantics)
    assert any(issue.code == "excel_serial_dates" and issue.field_name == "admit_datetime" for issue in profile.quality_findings)
    assert any("Supporting sheets were used to improve confidence." == note for note in profile.operator_brief)


def test_sql_style_healthcare_workbook_profiles_as_encounter_with_protected_fields(tmp_path) -> None:
    xlsx_path = tmp_path / "synthetic_ehr_sql_extract_messy.xlsx"
    _build_sql_messy_healthcare_workbook(xlsx_path)

    loaded = profiling.load_dataset(xlsx_path, preferred_domain="healthcare")
    profile = profiling.build_profile("ehr-sql-session", loaded, preferred_domain="healthcare", domain_locked_by_user=True)

    assert loaded.selected_sheet == "raw_extract"
    assert profile.extract_family in {"encounter_adt", "encounter_clinical_summary", "encounter_revenue_cycle"}
    assert profile.row_meaning == "one row per encounter"
    assert {"pat_id", "PAT_MRN", "enc_id", "fin_nbr", "csn", "prov_id"}.issubset(set(profile.protected_fields))
    assert any(item.field_name == "admit_dttm" and item.role == "time" for item in profile.field_semantics)
    assert any(item.field_name == "dsch_dttm" and item.role == "time" for item in profile.field_semantics)
    assert any(item.field_name == "dept_nm" and item.family == "encounter_context" for item in profile.field_semantics)
    assert any(item.field_name == "payor" and item.family == "revenue_cycle_context" for item in profile.field_semantics)
    assert any(item.field_name == "load_dttm" and item.family == "extract_metadata" for item in profile.field_semantics)
    assert profile.repair_handoff.safe_recommendations or profile.repair_handoff.review_required


def test_sql_style_healthcare_workbook_repair_plan_is_useful(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    xlsx_path = tmp_path / "synthetic_ehr_sql_extract_messy.xlsx"
    _build_sql_messy_healthcare_workbook(xlsx_path)

    loaded = profiling.load_dataset(xlsx_path, preferred_domain="healthcare")
    profile = profiling.build_profile("ehr-sql-repair", loaded, preferred_domain="healthcare", domain_locked_by_user=True)
    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    assert repair_plan.strategy_status == "ready"
    assert repair_plan.actions
    assert repair_plan.summary
    assert any(action.recommended for action in repair_plan.actions)
    assert any(action.category for action in repair_plan.actions)
    assert any(action.preview_before_examples or action.preview_after_examples for action in repair_plan.actions)


def test_sql_style_healthcare_workbook_uses_deterministic_canonicalization_actions(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    xlsx_path = tmp_path / "synthetic_ehr_sql_extract_messy.xlsx"
    _build_sql_messy_healthcare_workbook(xlsx_path)

    loaded = profiling.load_dataset(xlsx_path, preferred_domain="healthcare")
    profile = profiling.build_profile("ehr-sql-canonical", loaded, preferred_domain="healthcare", domain_locked_by_user=True)
    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    action_lookup = {(action.target_field, action.kind) for action in repair_plan.actions}
    assert ("payor", "canonicalize_payer_value") in action_lookup
    assert ("st", "canonicalize_state_code") in action_lookup
    assert ("sex_cd", "canonicalize_sex_code") in action_lookup


def test_sql_style_healthcare_repairs_align_preview_and_download(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    client = TestClient(app)
    workbook_path = tmp_path / "synthetic_ehr_sql_extract_messy.xlsx"
    _build_sql_messy_healthcare_workbook(workbook_path)

    session_id, repair_payload = _create_repair_session(
        client,
        workbook_path,
        upload_name="synthetic_ehr_sql_extract_messy.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    actions = repair_payload["repair_plan"]["actions"]
    apply_kinds = {
        "trim_whitespace",
        "normalize_blank_to_null",
        "parse_datetime",
        "parse_date_period",
        "canonicalize_payer_value",
        "canonicalize_state_code",
        "canonicalize_sex_code",
    }
    apply_ids, deferred_ids, decisions = _build_action_decisions(actions, apply_kinds=apply_kinds)
    assert deferred_ids

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": decisions},
    )
    approval_response.raise_for_status()
    approval_payload = approval_response.json()

    preview_payload = approval_payload["working_layer_preview"]
    assert preview_payload["null_export_behavior"] == "blank_csv"
    assert "Changed rows are sampled first" in preview_payload["sample_strategy"]
    assert preview_payload["rows"]
    assert any(row["values"].get("sex_cd") is None for row in preview_payload["rows"])
    assert all("null" not in row["values"].values() for row in preview_payload["rows"])

    payor_action = next(item for item in actions if item["kind"] == "canonicalize_payer_value")
    filtered_preview_response = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"action_id": payor_action["action_id"], "field_name": "payor"},
    )
    filtered_preview_response.raise_for_status()
    filtered_preview_payload = filtered_preview_response.json()
    assert filtered_preview_payload["rows"]
    assert filtered_preview_payload["visible_columns"][0] == "payor"
    assert all("payor" in row["values"] for row in filtered_preview_payload["rows"])
    assert {row["values"]["payor"] for row in filtered_preview_payload["rows"]} <= {
        "UnitedHealthcare",
        "Kaiser Permanente",
        "Blue Cross",
    }

    download_response = client.get(f"/api/sessions/{session_id}/working-layer/download")
    download_response.raise_for_status()
    cleaned_path = Path(approval_payload["cleaned_dataset"]["cleaned_path"])
    assert download_response.text == cleaned_path.read_text(encoding="utf-8")

    cleaned_frame = pd.read_csv(cleaned_path, keep_default_na=False)
    assert set(cleaned_frame["payor"]) == {"UnitedHealthcare", "Kaiser Permanente", "Blue Cross"}
    assert set(cleaned_frame["st"]) == {"CA", "FL", "OR", "TN"}
    assert set(value for value in cleaned_frame["sex_cd"] if value) <= {"F", "M", "U"}
    assert "" in cleaned_frame["sex_cd"].tolist()


def test_end_to_end_session_api_flow(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    monkeypatch.setattr(
        report_contract_planner_service,
        "create_report_contract_planner_provider",
        lambda: FixtureReportContractPlanner(),
    )
    client = TestClient(app)

    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_path("messy_operations").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("operations.csv", handle, "text/csv")},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()
    profile_payload = profile_response.json()
    assert profile_payload["profile"]["row_count"] == 9

    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_response.raise_for_status()
    repair_payload = repair_response.json()
    actions = repair_payload["repair_plan"]["actions"]
    approved = [item["action_id"] for item in actions if item["kind"] in {"trim_whitespace", "normalize_category_case", "parse_datetime"}]

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={
            "action_decisions": [
                *[{"action_id": action_id, "decision": "apply"} for action_id in approved],
                *[
                    {"action_id": item["action_id"], "decision": "defer"}
                    for item in actions
                    if item.get("requires_review") and item["action_id"] not in approved
                ],
            ]
        },
    )
    approval_response.raise_for_status()
    approval_payload = approval_response.json()
    assert approval_payload["cleaned_dataset"]["cleaned_path"]
    assert approval_payload["repair_execution_receipt"]["entries"]
    assert approval_payload["working_layer_summary"]["fields"]
    assert approval_payload["residual_risk_summary"]["summary"]
    assert approval_payload["working_layer_preview"]["rows"]
    assert approval_payload["working_layer_preview"]["visible_columns"]
    assert approval_payload["modeling_readiness"]["status"] in {"ready", "ready_with_caveats", "needs_review", "blocked"}
    assert any(
        entry["status"] in {"applied", "no_op", "skipped", "failed", "deferred"}
        for entry in approval_payload["transformation_log"]
    )
    deferred_action_ids = set(approval_payload["repair_execution_receipt"]["deferred_action_ids"])
    assert deferred_action_ids
    assert all(
        deferred_action_ids.isdisjoint(set(row["action_ids"]))
        for row in approval_payload["working_layer_preview"]["rows"]
        if row["changed"]
    )

    preview_response = client.get(f"/api/sessions/{session_id}/working-layer/preview")
    preview_response.raise_for_status()
    preview_payload = preview_response.json()
    assert preview_payload["rows"]
    assert preview_payload["visible_columns"]
    assert preview_payload["sample_size"] == len(preview_payload["rows"])
    assert preview_payload["null_export_behavior"] == "blank_csv"
    assert preview_payload["sample_strategy"]
    assert preview_payload["mode"] == "all"
    assert preview_payload["active_action_id"] is None
    assert preview_payload["active_field_name"] is None
    assert preview_payload["empty_reason"] is None
    assert any(row["changed"] for row in preview_payload["rows"])

    changed_only_response = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"mode": "changed_only"},
    )
    changed_only_response.raise_for_status()
    changed_only_payload = changed_only_response.json()
    assert changed_only_payload["rows"]
    assert all(row["changed"] for row in changed_only_payload["rows"])

    applied_entry = next(
        entry
        for entry in approval_payload["repair_execution_receipt"]["entries"]
        if entry["status"] == "applied" and entry["field_name"] and entry["rows_changed"] > 0
    )
    filtered_preview_response = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"action_id": applied_entry["action_id"], "field_name": applied_entry["field_name"]},
    )
    filtered_preview_response.raise_for_status()
    filtered_preview_payload = filtered_preview_response.json()
    assert filtered_preview_payload["rows"]
    assert applied_entry["field_name"] in filtered_preview_payload["visible_columns"]
    assert all(applied_entry["action_id"] in row["action_ids"] for row in filtered_preview_payload["rows"])
    assert all(applied_entry["field_name"] in row["changed_fields"] for row in filtered_preview_payload["rows"])
    assert filtered_preview_payload["active_action_id"] == applied_entry["action_id"]
    assert filtered_preview_payload["active_field_name"] == applied_entry["field_name"]

    zero_row_entry = next(
        entry
        for entry in approval_payload["repair_execution_receipt"]["entries"]
        if entry["rows_changed"] == 0
    )
    empty_preview_response = client.get(
        f"/api/sessions/{session_id}/working-layer/preview",
        params={"mode": "changed_only", "action_id": zero_row_entry["action_id"]},
    )
    empty_preview_response.raise_for_status()
    empty_preview_payload = empty_preview_response.json()
    assert empty_preview_payload["rows"] == []
    assert empty_preview_payload["sample_size"] == 0
    assert empty_preview_payload["mode"] == "changed_only"
    assert empty_preview_payload["active_action_id"] == zero_row_entry["action_id"]
    assert empty_preview_payload["empty_reason"] == "No sampled changed rows match the current preview focus."

    download_response = client.get(f"/api/sessions/{session_id}/working-layer/download")
    download_response.raise_for_status()
    assert download_response.headers["content-type"].startswith("text/csv")
    assert "filename=" in download_response.headers["content-disposition"]
    assert "opened_at" in download_response.text

    suggestions_response = client.post(
        f"/api/sessions/{session_id}/report-suggestions",
        json={"prompt": "What are the strongest grounded report opportunities in this dataset?", "desired_count": 4},
    )
    suggestions_response.raise_for_status()
    suggestions_payload = suggestions_response.json()
    assert len(suggestions_payload["report_contract"]["suggested_questions"]) == 4
    assert all(
        item["suggested_visual_families"]
        for item in suggestions_payload["report_contract"]["suggested_questions"]
    )
    assert all(
        item["reportability_score"] > 0
        for item in suggestions_payload["report_contract"]["suggested_questions"]
    )

    draft_response = client.post(
        f"/api/sessions/{session_id}/report-contract/draft",
        json={"prompt": "Show me the incident trends and SLA risk for exec review"},
    )
    draft_response.raise_for_status()
    draft_payload = _wait_for_report_contract(client, session_id)
    assert draft_payload["semantic_model"]["entity_name"] == "incident_operations"
    assert draft_payload["report_contract"]["recommended_archetype"] in {
        "Trend Analysis",
        "Operational Monitoring View",
        "Executive Summary",
    }

    confirm_response = client.post(
        f"/api/sessions/{session_id}/report-contract/confirm",
        json={
            "business_question": "Which queue carries the highest backlog and SLA risk right now?",
            "audience": "operator",
            "analysis_type": "monitoring",
            "recommended_archetype": "Operational Monitoring View",
            "primary_measure": draft_payload["report_contract"]["primary_measure"],
            "comparison_measure": draft_payload["report_contract"]["comparison_measure"],
            "primary_dimension": draft_payload["report_contract"]["primary_dimension"],
            "primary_time_field": draft_payload["report_contract"]["primary_time_field"],
            "follow_up_answers": {},
            "caveats": [],
        },
    )
    confirm_response.raise_for_status()
    confirm_payload = confirm_response.json()
    assert confirm_payload["report_contract"]["status"] == "confirmed"
    assert confirm_payload["report_contract"]["business_question"] == (
        "Which queue carries the highest backlog and SLA risk right now?"
    )
    assert confirm_payload["report_contract"]["analysis_type"] == "monitoring"
    assert confirm_payload["report_contract"]["caveats"] == []
    assert confirm_payload["intent_brief"]["analysis_type"] == "monitoring"

    generate_response = client.post(f"/api/sessions/{session_id}/generate-report")
    generate_response.raise_for_status()
    generate_payload = generate_response.json()
    assert generate_payload["report_plan"]["archetype"]
    assert generate_payload["rendered_report"]["blocks"]

    methodology_response = client.get(f"/api/sessions/{session_id}/methodology")
    methodology_response.raise_for_status()
    methodology_payload = methodology_response.json()
    assert methodology_payload["methodology"]["deterministic_boundary"]
    assert methodology_payload["methodology"]["report_contract_summary"]


def test_report_contract_provider_failure_becomes_blocked_state_not_500(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())

    def _raise_provider_error():
        raise ValueError("Ollama report-contract planner is unavailable at http://127.0.0.1:11434.")

    monkeypatch.setattr(
        report_contract_planner_service,
        "create_report_contract_planner_provider",
        _raise_provider_error,
    )
    client = TestClient(app)

    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_path("messy_operations").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("operations.csv", handle, "text/csv")},
        )
    upload_response.raise_for_status()
    client.get(f"/api/sessions/{session_id}/profile").raise_for_status()
    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_response.raise_for_status()
    actions = repair_response.json()["repair_plan"]["actions"]
    action_decisions = [
        {
            "action_id": item["action_id"],
            "decision": "defer" if item.get("requires_review") else "apply",
        }
        for item in actions
    ]
    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": action_decisions},
    )
    approval_response.raise_for_status()

    draft_response = client.post(
        f"/api/sessions/{session_id}/report-contract/draft",
        json={"prompt": "Show the main operational risks."},
    )
    draft_response.raise_for_status()
    payload = _wait_for_report_contract(client, session_id)
    assert payload["run_state"]["status"] == "blocked"
    assert payload["run_state"]["module"] == "contract"
    assert payload["report_contract"]["status"] == "blocked"
    assert "unavailable" in payload["run_state"]["last_error"].lower()


def test_openai_report_contract_planner_retries_transient_500_then_succeeds(monkeypatch) -> None:
    request = _report_contract_test_request()
    responses = [
        _StubHttpxResponse(
            500,
            {"error": {"message": "temporary outage", "code": "server_error", "type": "server_error"}},
        ),
        _StubHttpxResponse(200, _report_contract_openai_success_payload()),
    ]
    post_urls: list[str] = []

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            post_urls.append(url)
            return responses.pop(0)

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_contract_planner_service.time, "sleep", lambda *_args: None)

    planner = report_contract_planner_service.OpenAIReportContractPlanner(
        api_key="test-key",
        model_name=report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL,
    )

    result = planner.draft_report_contract(request)

    assert result.business_question == "How are the main operational risks changing?"
    assert len(post_urls) == 2
    assert planner.runtime_retry_attempts == 2
    assert planner.effective_provider == "openai"
    assert planner.effective_model == report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL


def test_openai_report_contract_planner_retries_connectivity_failure_then_succeeds(monkeypatch) -> None:
    request = _report_contract_test_request()
    request_error = httpx.Request("POST", "https://api.openai.com/v1/responses")
    outcomes = [
        httpx.ConnectError("connection reset", request=request_error),
        _StubHttpxResponse(200, _report_contract_openai_success_payload()),
    ]
    post_attempts = 0

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            nonlocal post_attempts
            post_attempts += 1
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_contract_planner_service.time, "sleep", lambda *_args: None)

    planner = report_contract_planner_service.OpenAIReportContractPlanner(
        api_key="test-key",
        model_name=report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL,
    )

    result = planner.draft_report_contract(request)

    assert result.business_question == "How are the main operational risks changing?"
    assert post_attempts == 2
    assert planner.runtime_retry_attempts == 2


def test_openai_report_contract_planner_does_not_retry_non_transient_400(monkeypatch) -> None:
    request = _report_contract_test_request()
    post_attempts = 0

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            nonlocal post_attempts
            post_attempts += 1
            return _StubHttpxResponse(
                400,
                {"error": {"message": "schema mismatch", "code": "invalid_request_error", "type": "invalid_request_error"}},
            )

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_contract_planner_service.time, "sleep", lambda *_args: None)

    planner = report_contract_planner_service.OpenAIReportContractPlanner(
        api_key="test-key",
        model_name=report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL,
    )

    with pytest.raises(report_contract_planner_service.ReportContractPlannerRuntimeError, match="400"):
        planner.draft_report_contract(request)

    assert post_attempts == 1
    assert planner.runtime_retry_attempts == 1


def test_openai_report_contract_planner_falls_back_to_ollama_after_transient_failures(monkeypatch) -> None:
    request = _report_contract_test_request()
    openai_attempts = 0
    ollama_attempts = 0
    ollama_tag_checks = 0

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def get(self, url):
            nonlocal ollama_tag_checks
            ollama_tag_checks += 1
            assert url.endswith("/api/tags")
            return _StubHttpxResponse(200, {"models": [{"name": "phi4:14b"}]})

        def post(self, url, headers=None, json=None):
            nonlocal openai_attempts, ollama_attempts
            if "api.openai.com" in url:
                openai_attempts += 1
                return _StubHttpxResponse(
                    500,
                    {"error": {"message": "temporary outage", "code": "server_error", "type": "server_error"}},
                )
            if url.endswith("/api/chat"):
                ollama_attempts += 1
                return _StubHttpxResponse(200, _report_contract_ollama_success_payload())
            raise AssertionError(f"Unexpected URL: {url}")

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_contract_planner_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(
        report_contract_planner_service.provider_runtime,
        "probe_ollama_model",
        lambda **kwargs: provider_runtime.ModelProbe(
            provider="ollama",
            model_name="phi4:14b",
            available=True,
            issue_kind="ready",
        ),
    )

    planner = report_contract_planner_service.OpenAIReportContractPlanner(
        api_key="test-key",
        model_name=report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    result = planner.draft_report_contract(request)

    assert result.business_question == "How are the main operational risks changing?"
    assert openai_attempts == 3
    assert ollama_tag_checks >= 1
    assert ollama_attempts == 1
    assert planner.runtime_retry_attempts == 3
    assert planner.effective_provider == "ollama"
    assert planner.effective_model == "phi4:14b"
    assert "temporary outage" in (planner.fallback_reason or "").lower()
    assert "ollama" in (planner.retry_hint or "").lower()


def test_openai_report_contract_planner_blocks_when_transient_failure_exhausts_and_ollama_is_unavailable(
    monkeypatch,
) -> None:
    request = _report_contract_test_request()
    openai_attempts = 0

    class _StubClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> bool:
            return False

        def post(self, url, headers=None, json=None):
            nonlocal openai_attempts
            openai_attempts += 1
            return _StubHttpxResponse(
                500,
                {"error": {"message": "temporary outage", "code": "server_error", "type": "server_error"}},
            )

    monkeypatch.setattr(report_contract_planner_service.httpx, "Client", _StubClient)
    monkeypatch.setattr(report_contract_planner_service.time, "sleep", lambda *_args: None)
    monkeypatch.setattr(
        report_contract_planner_service.provider_runtime,
        "probe_ollama_model",
        lambda **kwargs: provider_runtime.ModelProbe(
            provider="ollama",
            model_name="phi4:14b",
            available=False,
            issue_kind="provider_unreachable",
            message="Ollama is unavailable at http://127.0.0.1:11434/api/tags.",
            retry_hint="Start Ollama or run scripts/setup-ollama-backup.ps1, then retry.",
        ),
    )

    planner = report_contract_planner_service.OpenAIReportContractPlanner(
        api_key="test-key",
        model_name=report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL,
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="phi4:14b",
    )

    with pytest.raises(report_contract_planner_service.ReportContractPlannerRuntimeError) as exc_info:
        planner.draft_report_contract(request)

    assert openai_attempts == 3
    assert exc_info.value.transient is True
    assert exc_info.value.retry_attempts == 3
    assert "temporary outage" in str(exc_info.value).lower()
    assert "start ollama" in (exc_info.value.retry_hint or "").lower()
    assert "ollama is unavailable" in (exc_info.value.fallback_reason or "").lower()


def test_report_contract_runtime_failover_updates_session_metadata(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())

    class _FallbackPlannerProvider:
        provider_name = "openai"
        model_name = report_contract_planner_service.DEFAULT_MODULE3_OPENAI_MODEL

        def __init__(self) -> None:
            self.preferred_provider = "openai"
            self.preferred_model = self.model_name
            self.effective_provider = "openai"
            self.effective_model = self.model_name
            self.fallback_reason = None
            self.retry_hint = None
            self.runtime_retry_attempts = 0

        def draft_report_contract(self, request):
            self.effective_provider = "ollama"
            self.effective_model = "phi4:14b"
            self.fallback_reason = (
                f"OpenAI {self.model_name} had a temporary outage after 3 attempts, so Module 3 used Ollama phi4:14b."
            )
            self.retry_hint = (
                "OpenAI had a temporary outage. Module 3 recovered through the Ollama backup path for this draft."
            )
            self.runtime_retry_attempts = 3
            return FixtureReportContractPlanner().draft_report_contract(request)

    monkeypatch.setattr(
        report_contract_planner_service,
        "create_report_contract_planner_provider",
        lambda: _FallbackPlannerProvider(),
    )
    client = TestClient(app)

    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with dataset_path("messy_operations").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("operations.csv", handle, "text/csv")},
        )
    upload_response.raise_for_status()
    client.get(f"/api/sessions/{session_id}/profile").raise_for_status()
    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_response.raise_for_status()
    actions = repair_response.json()["repair_plan"]["actions"]
    action_decisions = [
        {
            "action_id": item["action_id"],
            "decision": "defer" if item.get("requires_review") else "apply",
        }
        for item in actions
    ]
    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": action_decisions},
    )
    approval_response.raise_for_status()

    draft_response = client.post(
        f"/api/sessions/{session_id}/report-contract/draft",
        json={"prompt": "Show the main operational risks."},
    )
    draft_response.raise_for_status()
    payload = _wait_for_report_contract(client, session_id)

    assert payload["run_state"]["status"] != "blocked"
    assert payload["report_contract"]["preferred_strategy_provider"] == "openai"
    assert payload["report_contract"]["strategy_provider"] == "ollama"
    assert payload["report_contract"]["strategy_model"] == "phi4:14b"
    assert "temporary outage" in (payload["report_contract"]["strategy_fallback_reason"] or "").lower()
    assert "ollama backup path" in (payload["report_contract"]["strategy_retry_hint"] or "").lower()
    assert any("planner retry attempts: 3." in item.lower() for item in payload["run_state"]["detail"])


def test_report_contract_normalizes_row_count_and_humanized_field_aliases() -> None:
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="report-contract-session",
        dataset_name="synthetic_ehr_sql_extract_messy_5000",
        preferred_domain="healthcare",
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=["Some deferred repairs remain for review."],
        safe_fields=["bal_amt", "payor", "admit_dttm"],
        restricted_fields=["enc_id"],
        protected_fields=["pat_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, "bal_amt"],
        candidate_dimensions=["payor"],
        candidate_time_fields=["admit_dttm"],
        kpi_candidates=[
            report_contract_planner_service.KPIRegistryCandidate(
                name="Encounter Count",
                description="Count of encounters in the working layer.",
                formula_hint="count_rows()",
                source_fields=[],
                confidence="medium",
            )
        ],
        supported_archetypes=["Executive Summary", "Trend Analysis", "Comparison Report"],
        prompt="Show encounter volume, financial exposure, and payer mix trends for leadership review.",
    )
    draft = report_contract_planner_service.ReportContractDraftResult(
        status="draft",
        business_question="How are encounter volume, financial exposure, and payer mix trending?",
        audience="executive",
        analysis_type="trend",
        recommended_archetype="Trend Analysis",
        primary_measure="Encounter Count",
        primary_dimension="payer",
        primary_time_field="admission datetime",
        quality_notes=["Local planner selected a humanized KPI label."],
    )

    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.status in {"draft", "needs_input"}
    assert contract.primary_measure == report_contract_planner_service.ROW_COUNT_MEASURE
    assert contract.primary_dimension == "payor"
    assert contract.primary_time_field == "admit_dttm"
    assert any("Normalized primary measure" in note for note in contract.quality_notes)


def test_report_contract_prefers_wait_time_derived_kpi_for_ed_prompt() -> None:
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="report-contract-session",
        dataset_name="ed_wait_times",
        preferred_domain="healthcare",
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per ED encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=["arrival_datetime", "provider_seen_datetime", "sex", "department"],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE],
        candidate_dimensions=["sex", "department"],
        candidate_time_fields=["arrival_datetime", "provider_seen_datetime"],
        kpi_candidates=[
            report_contract_planner_service.KPIRegistryCandidate(
                name="Encounter Count",
                description="Count of encounters in the working layer.",
                formula_hint="count_rows()",
                source_fields=[],
                confidence="medium",
            )
        ],
        derived_metrics=[
            report_contract_planner_service.DerivedMetricDefinition(
                metric_id="avg_time_to_provider",
                title="Average Time to Provider",
                description="Average minutes from patient arrival to first provider contact.",
                formula_kind="datetime_diff_minutes",
                formula_hint="average_minutes(provider_seen_datetime - arrival_datetime)",
                source_fields=["arrival_datetime", "provider_seen_datetime"],
                source_field_map={"start_time": "arrival_datetime", "end_time": "provider_seen_datetime"},
                required_roles=["arrival_time", "provider_seen_time"],
                supported_domains=["healthcare"],
                question_aliases=["how long are patients waiting in the ed", "ed wait time", "time to provider"],
                confidence="high",
                unit="minutes",
                aggregation="average",
                time_field="arrival_datetime",
                exclusion_rules=[
                    "Exclude rows where arrival or provider-seen timestamps are missing.",
                    "Exclude rows where provider-seen time is earlier than arrival.",
                ],
            )
        ],
        supported_archetypes=["Executive Summary", "Trend Analysis", "KPI Performance Report"],
        prompt="How long are patients waiting in the ED?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.primary_metric_kind == "derived"
    assert contract.primary_metric_id == "avg_time_to_provider"
    assert contract.primary_metric_unit == "minutes"
    assert contract.primary_measure is None
    assert contract.primary_time_field == "arrival_datetime"
    assert "arrival-to-provider" in (contract.decision_summary or "").lower()
    assert contract.analysis_blocks[0].metric_kind == "derived"
    assert contract.analysis_blocks[0].metric_id == "avg_time_to_provider"


def test_report_contract_derives_los_from_disposition_datetime_and_generates_suggestions() -> None:
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="los-session",
        dataset_name="encounters",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary="Auto lens resolved this workbook to healthcare encounter because arrival, disposition, payer, and encounter identifiers are present.",
        domain_resolution_confidence="high",
        domain_resolution_reasons=["Encounter identifiers and encounter timing fields matched the healthcare lens."],
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[
            "arrival_datetime",
            "disposition_datetime",
            "insurance_type",
            "total_charges",
            "age",
            "chief_complaint",
            "discharge_disposition",
            "department",
        ],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, "total_charges", "age"],
        candidate_dimensions=["insurance_type", "chief_complaint", "discharge_disposition", "department"],
        candidate_time_fields=["arrival_datetime", "disposition_datetime"],
        kpi_candidates=[
            report_contract_planner_service.KPIRegistryCandidate(
                name="Total Charges",
                description="Charges across the selected encounter scope.",
                formula_hint="average(total_charges)",
                source_fields=["total_charges"],
                confidence="medium",
            )
        ],
        derived_metrics=[
            report_contract_planner_service.DerivedMetricDefinition(
                metric_id="ed_length_of_stay",
                title="ED Length of Stay",
                description="Average minutes from arrival to disposition.",
                formula_kind="datetime_diff_minutes",
                formula_hint="average_minutes(disposition_datetime - arrival_datetime)",
                source_fields=["arrival_datetime", "disposition_datetime"],
                source_field_map={"start_time": "arrival_datetime", "end_time": "disposition_datetime"},
                required_roles=["arrival_time", "discharge_time"],
                supported_domains=["healthcare"],
                question_aliases=["how long are patients staying overall", "overall patient stay duration"],
                confidence="high",
                unit="minutes",
                aggregation="average",
                time_field="arrival_datetime",
                exclusion_rules=[
                    "Exclude rows where arrival or disposition timestamps are missing.",
                    "Exclude rows where disposition time is earlier than arrival.",
                ],
            )
        ],
        supported_archetypes=["Executive Summary", "Trend Analysis", "Comparison Report"],
        prompt="How long are patients staying overall?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.primary_metric_kind == "derived"
    assert contract.primary_metric_id == "ed_length_of_stay"
    assert contract.primary_formula_hint == "average_minutes(disposition_datetime - arrival_datetime)"
    assert contract.story_title == "ED Length of Stay"
    assert len(contract.suggested_questions) == 4
    assert any("staying overall" in item.question.lower() for item in contract.suggested_questions)
    assert any("insurance types" in item.question.lower() for item in contract.suggested_questions)
    assert all(item.evidence_fields for item in contract.suggested_questions)
    assert all(item.grounding_confidence in {"medium", "high"} for item in contract.suggested_questions)
    assert any(item.uses_derived_metric for item in contract.suggested_questions)
    assert all(item.suggested_section_intent for item in contract.suggested_questions)
    assert all(item.suggested_visual_families for item in contract.suggested_questions)
    assert all(item.reportability_score > 0 for item in contract.suggested_questions)


def test_report_contract_keeps_complaint_disposition_mix_grounded_without_time_or_secondary_age() -> None:
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="complaint-mix-session",
        dataset_name="encounters",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary="Auto lens resolved this workbook to healthcare encounter because complaint, disposition, arrival, and encounter identifiers are present.",
        domain_resolution_confidence="high",
        domain_resolution_reasons=["Encounter context and timing fields matched the healthcare lens."],
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[
            "chief_complaint",
            "discharge_disposition",
            "arrival_datetime",
            "encounter_date",
            "language",
            "age",
            "total_charges",
        ],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, "age", "total_charges"],
        candidate_dimensions=["chief_complaint", "discharge_disposition", "language", "department"],
        candidate_time_fields=["encounter_date", "arrival_datetime"],
        kpi_candidates=[
            report_contract_planner_service.KPIRegistryCandidate(
                name="Encounter Count",
                description="Count of encounters in the working layer.",
                formula_hint="count_rows()",
                source_fields=[],
                confidence="medium",
            )
        ],
        derived_metrics=[],
        supported_archetypes=["Executive Summary", "Comparison Report", "Operational Monitoring View"],
        prompt="Which chief complaints drive the most encounters, and what dispositions follow each complaint?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.primary_metric_kind == "raw"
    assert contract.primary_measure == report_contract_planner_service.ROW_COUNT_MEASURE
    assert contract.primary_dimension == "chief_complaint"
    assert contract.primary_time_field is None
    assert contract.comparison_measure is None
    assert contract.analysis_blocks
    assert contract.analysis_blocks[0].grouping_dimension == "chief_complaint"
    assert contract.analysis_blocks[0].breakout_dimension == "discharge_disposition"
    assert contract.analysis_blocks[0].time_field is None
    assert contract.analysis_blocks[0].recommended_visual in {
        "percent_stacked_bar",
        "stacked_bar_chart",
        "matrix_table",
        "heatmap_table",
    }


def test_report_contract_prefers_finance_budget_variance_and_generates_grounded_finance_suggestions() -> None:
    loaded = profiling.load_dataset(dataset_path("finance_variance"))
    profile = profiling.build_profile("finance-contract-session", loaded).model_copy(
        update={
            "resolved_domain": "finance",
            "resolved_entity": "financial line item",
            "domain_resolution_summary": "Auto lens resolved this workbook to finance variance because actual, budget, forecast, and cost-center fields are present.",
            "domain_resolution_confidence": "high",
            "domain_resolution_reasons": ["Variance-ready finance measures and accountable dimensions were present in the working layer."],
            "auto_lens_applied": True,
        }
    )
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="finance-contract-session",
        dataset_name="finance_variance",
        preferred_domain="finance",
        resolved_domain="finance",
        resolved_entity="financial line item",
        domain_resolution_summary=profile.domain_resolution_summary,
        domain_resolution_confidence=profile.domain_resolution_confidence,
        domain_resolution_reasons=list(profile.domain_resolution_reasons),
        auto_lens_applied=True,
        extract_family=profile.extract_family,
        row_meaning=profile.row_meaning,
        entity_name=semantic_model.entity_name,
        grain=semantic_model.grain,
        working_layer_summary=["One row per month, cost center, and category in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[item.name for item in [*semantic_model.dimensions, *semantic_model.measures, *semantic_model.time_fields]],
        restricted_fields=[],
        protected_fields=[],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, *[item.name for item in semantic_model.measures]],
        candidate_dimensions=[item.name for item in semantic_model.dimensions],
        candidate_time_fields=[item.name for item in semantic_model.time_fields],
        kpi_candidates=list(semantic_model.kpi_candidates),
        derived_metrics=list(semantic_model.derived_metrics),
        supported_archetypes=["KPI Performance Report", "Comparison Report", "Trend Analysis", "Diagnostic / Outlier Report"],
        prompt="Which cost centers have the largest budget variance and forecast risk?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.primary_metric_kind == "derived"
    assert contract.primary_metric_id == "budget_variance"
    assert contract.primary_measure is None
    assert contract.primary_dimension == "cost_center"
    assert len(contract.suggested_questions) == 4
    assert all(item.evidence_fields for item in contract.suggested_questions)
    assert any(item.primary_metric_id == "budget_variance" for item in contract.suggested_questions)
    assert any(item.primary_metric_id == "forecast_variance" for item in contract.suggested_questions)
    assert all(item.grounding_confidence in {"medium", "high"} for item in contract.suggested_questions)
    assert all(item.suggested_visual_families for item in contract.suggested_questions)
    assert all(item.reportability_score > 0 for item in contract.suggested_questions)
    assert contract.analysis_blocks[0].metric_kind == "derived"
    assert contract.analysis_blocks[0].metric_id == "budget_variance"
    assert contract.analysis_blocks[0].recommended_visual in {"horizontal_bar", "bar_chart", "grouped_bar_chart", "waterfall_chart", "bullet_chart", "kpi_variance"}
    assert "budget variance" in (contract.decision_summary or "").lower()


def test_report_contract_blocks_non_count_question_when_only_row_count_is_available() -> None:
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="blocked-session",
        dataset_name="records",
        preferred_domain="healthcare",
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=["record_count"],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE],
        candidate_dimensions=[],
        candidate_time_fields=[],
        kpi_candidates=[],
        derived_metrics=[],
        supported_archetypes=["Executive Summary"],
        prompt="How long are patients staying overall?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.status == "blocked"
    assert any("row count is not a valid primary kpi" in note.lower() for note in contract.quality_notes)


def test_report_contract_blocks_unsupported_readmission_question_without_longitudinal_metric() -> None:
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="readmission-blocked-session",
        dataset_name="encounters",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="healthcare_encounter",
        domain_resolution_summary="Auto lens resolved this workbook to healthcare encounter analytics with single-encounter timing and disposition fields.",
        domain_resolution_confidence="high",
        domain_resolution_reasons=["Encounter identifiers, encounter timing fields, and disposition fields are present."],
        auto_lens_applied=True,
        extract_family="encounter_clinical_summary",
        row_meaning="one row per encounter",
        entity_name="healthcare_encounter",
        grain="row-per-encounter",
        working_layer_summary=["One row per encounter in the cleaned working layer."],
        residual_risk_summary=[],
        safe_fields=[
            "arrival_datetime",
            "provider_seen_datetime",
            "disposition_datetime",
            "discharge_disposition",
            "chief_complaint",
        ],
        restricted_fields=[],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE],
        candidate_dimensions=["discharge_disposition", "chief_complaint", "department"],
        candidate_time_fields=["arrival_datetime", "disposition_datetime"],
        kpi_candidates=[],
        derived_metrics=[
            report_contract_planner_service.DerivedMetricDefinition(
                metric_id="avg_time_to_provider",
                title="Average Time to Provider",
                description="Average minutes from patient arrival to first provider contact.",
                formula_kind="datetime_diff_minutes",
                formula_hint="average_minutes(provider_seen_datetime - arrival_datetime)",
                source_fields=["arrival_datetime", "provider_seen_datetime"],
                source_field_map={"start_time": "arrival_datetime", "end_time": "provider_seen_datetime"},
                required_roles=["arrival_time", "provider_seen_time"],
                supported_domains=["healthcare"],
                question_aliases=["ed wait time", "time to provider"],
                confidence="high",
                unit="minutes",
                aggregation="average",
                time_field="arrival_datetime",
            ),
            report_contract_planner_service.DerivedMetricDefinition(
                metric_id="left_without_being_seen_rate",
                title="Left Without Being Seen Rate",
                description="Share of encounters where the patient left before provider evaluation.",
                formula_kind="categorical_share",
                formula_hint="share_of_rows(discharge_disposition in ['left without being seen', 'lwbs'])",
                source_fields=["discharge_disposition"],
                source_field_map={"status_field": "discharge_disposition"},
                required_roles=["disposition_status"],
                supported_domains=["healthcare"],
                question_aliases=["left without being seen rate", "lwbs rate"],
                confidence="high",
                unit="percent",
                aggregation="share",
                time_field="arrival_datetime",
            ),
        ],
        supported_archetypes=["Executive Summary", "Trend Analysis", "Comparison Report"],
        prompt="What is the 30-day readmission rate by discharge disposition?",
    )

    draft = FixtureReportContractPlanner().draft_report_contract(request)
    contract = report_contract_planner_service.build_report_contract(request=request, draft=draft)

    assert contract.status == "blocked"
    assert any("readmission or revisit metric" in note.lower() for note in contract.quality_notes)


def test_review_required_repairs_need_explicit_decisions(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    client = TestClient(app)
    workbook_path = tmp_path / "synthetic_ehr_sql_extract_messy.xlsx"
    _build_sql_messy_healthcare_workbook(workbook_path)

    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with workbook_path.open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("synthetic_ehr_sql_extract_messy.xlsx", handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()

    repair_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_response.raise_for_status()
    actions = repair_response.json()["repair_plan"]["actions"]

    safe_actions = [item["action_id"] for item in actions if not item["requires_review"]]
    review_actions = [item["action_id"] for item in actions if item["requires_review"]]

    assert safe_actions
    assert review_actions

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={
            "action_decisions": [
                {"action_id": action_id, "decision": "apply"}
                for action_id in safe_actions[:3]
            ]
        },
    )

    assert approval_response.status_code == 400
    assert "explicit " in approval_response.json()["detail"]
    assert "decision" in approval_response.json()["detail"]


def test_analysis_context_patch_reprofiles_selected_sheet(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    client = TestClient(app)
    workbook_path = tmp_path / "synthetic_ehr_extract.xlsx"
    _build_healthcare_workbook(workbook_path)

    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with workbook_path.open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("synthetic_ehr_extract.xlsx", handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    upload_response.raise_for_status()

    profile_response = client.get(f"/api/sessions/{session_id}/profile")
    profile_response.raise_for_status()
    initial_payload = profile_response.json()
    assert initial_payload["profile"]["ingestion_audit"]["selected_sheet"] == "EHR_Extract"

    patch_response = client.patch(
        f"/api/sessions/{session_id}/analysis-context",
        json={"preferred_domain": "healthcare", "selected_sheet": "README", "domain_locked_by_user": True},
    )
    patch_response.raise_for_status()
    patched_payload = patch_response.json()
    assert patched_payload["session"]["preferred_domain"] == "healthcare"
    assert patched_payload["session"]["selected_sheet"] == "README"
    assert patched_payload["profile"]["ingestion_audit"]["selected_sheet"] == "README"
    assert patched_payload["profile"]["clarification_needed"] is True


def test_profile_exposes_nested_sections_and_parse_rates() -> None:
    loaded = profiling.load_dataset(dataset_path("messy_operations"))
    profile = profiling.build_profile("ops-session", loaded)

    opened_at = next(field for field in profile.field_profiles if field.name == "opened_at")
    actual_hours = next(field for field in profile.field_profiles if field.name == "actual_hours")

    assert profile.ingestion_audit.detected_table_shape == "single_table"
    assert profile.dataset_summary.candidate_keys
    assert opened_at.primitive_type_candidates
    assert any(candidate.type_name == "date" and candidate.parse_success_rate >= 0.6 for candidate in opened_at.primitive_type_candidates)
    assert actual_hours.selected_working_type == "number"
    assert profile.confidence_summary.observed_facts


def test_broken_schema_profile_stays_reviewable_and_non_blocking(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    loaded = profiling.load_dataset(dataset_path("broken_schema"))
    profile = profiling.build_profile("broken-session", loaded)
    repair_plan = repair.build_repair_plan(profile, loaded.dataframe)

    assert profile.readiness_decision.status in {"ready_with_caveats", "needs_review", "blocked"}
    assert profile.quality_findings
    assert profile.repair_handoff.review_required
    assert any(action.kind in {"parse_datetime", "numeric_coercion_review", "exclude_unusable_field"} for action in repair_plan.actions)


def test_healthcare_showcase_generator_is_deterministic_and_matches_checked_in_csv() -> None:
    generated_once = showcase_dataset.build_healthcare_showcase_dataframe()
    generated_twice = showcase_dataset.build_healthcare_showcase_dataframe()

    assert len(generated_once) == showcase_dataset.SHOWCASE_ROW_COUNT
    assert len(generated_once.columns) == 45
    assert_frame_equal(generated_once, generated_twice, check_dtype=False)

    csv_snapshot = pd.read_csv(sample_dataset_path("healthcare_showcase_1000.csv"))
    generated_csv = generated_once.copy()
    for column in (
        "encounter_date",
        "arrival_datetime",
        "triage_datetime",
        "provider_seen_datetime",
        "admit_datetime",
        "disposition_datetime",
        "discharge_datetime",
    ):
        generated_csv[column] = pd.to_datetime(generated_csv[column], errors="coerce").dt.strftime("%Y-%m-%d %H:%M:%S")
    generated_csv["encounter_date"] = pd.to_datetime(generated_once["encounter_date"], errors="coerce").dt.strftime("%Y-%m-%d")
    for frame in (csv_snapshot, generated_csv):
        frame["patient_zip_prefix"] = frame["patient_zip_prefix"].astype(str)
    csv_snapshot = csv_snapshot.where(pd.notna(csv_snapshot), None)
    generated_csv = generated_csv.where(pd.notna(generated_csv), None)

    assert_frame_equal(csv_snapshot, generated_csv, check_dtype=False)


def test_public_sample_demo_catalog_prioritizes_portfolio_workbooks() -> None:
    settings = get_settings()
    demos = demo_datasets.list_demo_datasets(settings)
    demo_ids = [item.dataset_id for item in demos]

    assert demo_ids[:2] == ["hc_showcase_payer_balance_denial", "hc_upload_wait_by_patient_segment"]
    assert demo_datasets.preferred_domain_for_demo("hc_showcase_payer_balance_denial") == "healthcare"
    assert demo_datasets.preferred_domain_for_demo("hc_upload_wait_by_patient_segment") == "healthcare"

    payer_demo, payer_path = demo_datasets.resolve_demo_dataset(settings, "hc_showcase_payer_balance_denial")
    wait_demo, wait_path = demo_datasets.resolve_demo_dataset(settings, "hc_upload_wait_by_patient_segment")

    assert payer_demo.primary_file == "healthcare_showcase_1000.xlsx"
    assert wait_demo.primary_file == "clinical_encounter_demo_500.xlsx"
    assert payer_path == sample_dataset_path("healthcare_showcase_1000.xlsx")
    assert wait_path == sample_dataset_path("clinical_encounter_demo_500.xlsx")


def test_healthcare_showcase_workbook_profiles_as_healthcare_encounter_with_required_metrics() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    profile = profiling.build_profile("showcase-healthcare-session", loaded)
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)

    assert loaded.dataframe.height == 1000
    assert loaded.dataframe.width == 45
    assert semantic_model.entity_name == "healthcare_encounter"
    assert {field.name for field in semantic_model.dimensions} >= {
        "facility",
        "department",
        "chief_complaint",
        "chief_complaint_group",
        "discharge_disposition",
        "claim_status",
    }
    assert {field.name for field in semantic_model.measures} >= {
        "total_charges",
        "allowed_amount",
        "paid_amount",
        "bal_amt",
        "boarding_minutes",
    }
    assert {field.name for field in semantic_model.time_fields} >= {
        "arrival_datetime",
        "triage_datetime",
        "provider_seen_datetime",
        "disposition_datetime",
        "discharge_datetime",
    }
    assert {metric.metric_id for metric in semantic_model.derived_metrics} >= {
        "ed_length_of_stay",
        "avg_time_to_provider",
        "avg_time_to_triage",
        "left_without_being_seen_rate",
    }


def test_clinical_encounter_demo_profiles_as_healthcare_wait_time_dataset() -> None:
    loaded = profiling.load_dataset(sample_dataset_path("clinical_encounter_demo_500.xlsx"), preferred_domain="healthcare")
    profile = profiling.build_profile("clinical-encounter-demo-session", loaded, preferred_domain="healthcare")
    semantic_model = semantic.build_semantic_model(profile, loaded.dataframe)

    assert loaded.dataframe.height == 500
    assert profile.resolved_domain == "healthcare"
    assert semantic_model.entity_name == "healthcare_encounter"
    assert "avg_time_to_provider" in {metric.metric_id for metric in semantic_model.derived_metrics}
    assert {"arrival_datetime", "provider_seen_datetime"} <= {field.name for field in semantic_model.time_fields}


def test_healthcare_showcase_planted_story_metrics_surface_as_expected() -> None:
    dataframe = pd.read_excel(sample_dataset_path("healthcare_showcase_1000.xlsx"))
    normalized = dataframe.copy()
    normalized["insurance_type"] = normalized["insurance_type"].astype(str).str.strip().str.title()
    normalized["claim_status"] = normalized["claim_status"].astype(str).str.strip().str.title()
    normalized["plan_name"] = normalized["plan_name"].fillna("Unknown Plan")
    normalized["denied"] = normalized["denial_flag"].astype(str).str.lower().eq("yes").astype(int)
    normalized["lwbs"] = normalized["left_without_being_seen_flag"].astype(str).str.lower().eq("yes").astype(int)
    normalized["wait_minutes"] = (
        pd.to_datetime(normalized["provider_seen_datetime"], errors="coerce")
        - pd.to_datetime(normalized["arrival_datetime"], errors="coerce")
    ).dt.total_seconds() / 60.0
    normalized["los_minutes"] = (
        pd.to_datetime(normalized["discharge_datetime"], errors="coerce")
        - pd.to_datetime(normalized["arrival_datetime"], errors="coerce")
    ).dt.total_seconds() / 60.0

    highest_wait = (
        normalized.dropna(subset=["wait_minutes"])
        .groupby(["facility", "shift_bucket"])["wait_minutes"]
        .mean()
        .sort_values(ascending=False)
        .index[0]
    )
    highest_boarding_facility = (
        normalized.loc[normalized["discharge_disposition"].isin(["Admitted Inpatient", "Transferred Acute Care"])]
        .groupby("facility")["boarding_minutes"]
        .mean()
        .sort_values(ascending=False)
        .index[0]
    )
    exchange_silver = normalized.loc[
        (normalized["insurance_type"] == "Exchange") & (normalized["plan_name"] == "Silver Exchange 4500")
    ]
    lwbs_hotspot = (
        normalized.groupby(["facility", "shift_bucket"])["lwbs"]
        .mean()
        .sort_values(ascending=False)
        .index[0]
    )

    assert highest_wait == ("Harbor View Medical Center", "Night")
    assert highest_boarding_facility == "Summit Regional Hospital"
    assert exchange_silver["bal_amt"].mean() > normalized.loc[normalized["insurance_type"] == "Commercial", "bal_amt"].mean()
    assert exchange_silver["denied"].mean() >= 0.3
    assert lwbs_hotspot == ("Harbor View Medical Center", "Night")
    assert normalized.groupby("chief_complaint_group")["los_minutes"].mean().sort_values(ascending=False).index[0] in {
        "Behavioral Health",
        "Infection and Sepsis",
    }


def test_healthcare_showcase_upload_generates_four_grounded_report_suggestions(monkeypatch) -> None:
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())
    monkeypatch.setattr(
        report_contract_planner_service,
        "create_report_contract_planner_provider",
        lambda: FixtureReportContractPlanner(),
    )
    client = TestClient(app)

    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with sample_dataset_path("healthcare_showcase_1000.xlsx").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("healthcare_showcase_1000.xlsx", handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    upload_response.raise_for_status()

    client.get(f"/api/sessions/{session_id}/profile").raise_for_status()
    repair_plan_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_plan_response.raise_for_status()
    actions = repair_plan_response.json()["repair_plan"]["actions"]
    decisions = []
    for item in actions:
        if item.get("decision_mode") == "modeling_status":
            decisions.append(
                {
                    "action_id": str(item["action_id"]),
                    "modeling_status": str(item.get("recommended_modeling_status") or "modeled"),
                }
            )
        else:
            decisions.append({"action_id": str(item["action_id"]), "decision": "apply"})

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": decisions},
    )
    approval_response.raise_for_status()
    client.get(f"/api/sessions/{session_id}/semantic-model").raise_for_status()

    suggestions_response = client.post(
        f"/api/sessions/{session_id}/report-suggestions",
        json={"prompt": "What are the strongest grounded report opportunities in this dataset?", "desired_count": 4},
    )
    suggestions_response.raise_for_status()
    suggestions = suggestions_response.json()["report_contract"]["suggested_questions"]

    assert len(suggestions) == 4
    assert all(item["reportability_score"] > 0 for item in suggestions)
    assert all(item["suggested_visual_families"] for item in suggestions)
    assert any(item.get("uses_derived_metric") for item in suggestions)
    combined_questions = " ".join(str(item["question"]).lower() for item in suggestions)
    assert any(token in combined_questions for token in ("stay", "wait", "boarding"))
    assert any(token in combined_questions for token in ("payer", "insurance", "complaint", "disposition", "left without being seen", "lwbs"))


def _payer_aligned_suggestion_batch() -> report_contract_planner_service.ReportSuggestionBatchResult:
    return report_contract_planner_service.ReportSuggestionBatchResult(
        status="ready",
        batch_id="payer-aligned-batch",
        notes=["Generated payer-aligned suggestions."],
        suggestions=[
            report_contract_planner_service.SuggestedReportQuestion(
                question="Which payer-plan combinations are driving the largest balance and denial burden?",
                why_it_matters="Valid because the workbook includes payer, plan, balance, and denial fields that support a direct burden comparison.",
                primary_metric_kind="raw",
                primary_measure="bal_amt",
                evidence_fields=["insurance_type", "plan_name", "bal_amt", "denial_flag"],
                grounding_confidence="high",
                uses_derived_metric=False,
                default_decision_summary="Show which payer-plan segments carry the largest unpaid balance and denial burden.",
                default_story_title="Payer-plan balance and denial burden",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Lead with the payer-plan segments carrying the largest balance and denial burden.",
                suggested_visual_families=["horizontal_bar", "ranked_table"],
                reportability_score=0.96,
                suggestion_batch_id="payer-aligned-batch",
            ),
            report_contract_planner_service.SuggestedReportQuestion(
                question="How do denial pressure and outstanding balance differ across payers?",
                why_it_matters="Valid because payer, denial, and balance fields are available for a direct revenue-cycle comparison.",
                primary_metric_kind="raw",
                primary_measure="bal_amt",
                evidence_fields=["insurance_type", "denial_flag", "bal_amt"],
                grounding_confidence="high",
                uses_derived_metric=False,
                default_decision_summary="Compare payer-level balance exposure with denial pressure.",
                default_story_title="Payer balance exposure and denial pressure",
                default_analysis_type="comparison",
                default_report_mode="executive",
                suggested_section_intent="Compare balance exposure and denial burden across payers.",
                suggested_visual_families=["horizontal_bar", "grouped_bar_chart"],
                reportability_score=0.95,
                suggestion_batch_id="payer-aligned-batch",
            ),
            report_contract_planner_service.SuggestedReportQuestion(
                question="Which claim statuses or denial patterns are reinforcing the highest payer-plan balances?",
                why_it_matters="Valid because the workbook includes plan, balance, and claim outcome fields needed to isolate the largest exposures.",
                primary_metric_kind="raw",
                primary_measure="bal_amt",
                evidence_fields=["insurance_type", "plan_name", "denial_flag", "bal_amt"],
                grounding_confidence="high",
                uses_derived_metric=False,
                default_decision_summary="Show which denial or claim-status patterns are reinforcing the biggest payer-plan balances.",
                default_story_title="Denial patterns behind payer-plan balances",
                default_analysis_type="diagnostic",
                default_report_mode="executive",
                suggested_section_intent="Connect payer-plan balances to denial and claim-status patterns.",
                suggested_visual_families=["horizontal_bar", "ranked_table"],
                reportability_score=0.94,
                suggestion_batch_id="payer-aligned-batch",
            ),
        ],
    )


def test_local_locked_report_contract_draft_reuses_grounded_guided_suggestions(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("MODULE3_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())

    class _StubLocalPlanner:
        provider_name = "ollama"
        model_name = "qwen2.5:14b"
        preferred_provider = "ollama"
        preferred_model = "qwen2.5:14b"
        effective_provider = "ollama"
        effective_model = "qwen2.5:14b"
        fallback_reason = None
        retry_hint = None
        runtime_retry_attempts = 0

        def draft_report_contract(self, request):
            return FixtureReportContractPlanner().draft_report_contract(request)

    suggestion_generation_calls = 0

    def _stub_suggestion_batch(*_args, **_kwargs):
        nonlocal suggestion_generation_calls
        suggestion_generation_calls += 1
        return _payer_aligned_suggestion_batch()

    monkeypatch.setattr(
        report_contract_planner_service,
        "create_report_contract_planner_provider",
        lambda: _StubLocalPlanner(),
    )
    monkeypatch.setattr(SessionStore, "_generate_suggestion_batch_with_provider", _stub_suggestion_batch)

    client = TestClient(app)
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with sample_dataset_path("healthcare_showcase_1000.xlsx").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("healthcare_showcase_1000.xlsx", handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    upload_response.raise_for_status()

    client.get(f"/api/sessions/{session_id}/profile").raise_for_status()
    repair_plan_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_plan_response.raise_for_status()
    actions = repair_plan_response.json()["repair_plan"]["actions"]
    decisions = []
    for item in actions:
        if item.get("decision_mode") == "modeling_status":
            decisions.append(
                {
                    "action_id": str(item["action_id"]),
                    "modeling_status": str(item.get("recommended_modeling_status") or "modeled"),
                }
            )
        else:
            decisions.append({"action_id": str(item["action_id"]), "decision": "apply"})

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": decisions},
    )
    approval_response.raise_for_status()

    initial_suggestions_response = client.post(
        f"/api/sessions/{session_id}/report-suggestions",
        json={"prompt": "Suggest the strongest grounded report questions this dataset can answer.", "desired_count": 3},
    )
    initial_suggestions_response.raise_for_status()
    initial_batch_id = next(
        (
            item["suggestion_batch_id"]
            for item in initial_suggestions_response.json()["report_contract"]["suggested_questions"]
            if item.get("suggestion_batch_id")
        ),
        None,
    )
    refreshed_response = client.post(
        f"/api/sessions/{session_id}/report-suggestions",
        json={
            "prompt": "Which payer-plan combinations are driving the largest balance and denial burden?",
            "desired_count": 4,
            "prior_batch_id": initial_batch_id,
        },
    )
    refreshed_response.raise_for_status()

    draft_response = client.post(
        f"/api/sessions/{session_id}/report-contract/draft",
        json={"prompt": "Which payer-plan combinations are driving the largest balance and denial burden?"},
    )
    draft_response.raise_for_status()
    payload = _wait_for_report_contract(client, session_id)

    assert payload["run_state"]["status"] != "blocked"
    assert payload["report_contract"]["status"] in {"draft", "needs_input", "confirmed"}
    assert payload["report_contract"]["primary_measure"] == "bal_amt"
    assert len(payload["report_contract"]["suggested_questions"]) >= 3
    assert suggestion_generation_calls == 1
    assert any(
        "reused the current guided question set" in str(note).lower()
        for note in payload["report_contract"]["quality_notes"]
    )


def test_local_locked_report_contract_draft_refocuses_when_visible_questions_are_generic(monkeypatch) -> None:
    monkeypatch.setenv("LAUNCHER_AI_PRESET", "local_best_quality")
    monkeypatch.setenv("MODULE3_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("MODULE3_OLLAMA_MODEL", "qwen2.5:14b")
    monkeypatch.setattr(repair, "create_repair_strategist_provider", lambda: _StubRepairStrategistProvider())

    class _StubLocalPlanner:
        provider_name = "ollama"
        model_name = "qwen2.5:14b"
        preferred_provider = "ollama"
        preferred_model = "qwen2.5:14b"
        effective_provider = "ollama"
        effective_model = "qwen2.5:14b"
        fallback_reason = None
        retry_hint = None
        runtime_retry_attempts = 0

        def draft_report_contract(self, request):
            return FixtureReportContractPlanner().draft_report_contract(request)

    suggestion_generation_calls = 0

    def _stub_suggestion_batch(*_args, **_kwargs):
        nonlocal suggestion_generation_calls
        suggestion_generation_calls += 1
        return _payer_aligned_suggestion_batch()

    monkeypatch.setattr(
        report_contract_planner_service,
        "create_report_contract_planner_provider",
        lambda: _StubLocalPlanner(),
    )
    monkeypatch.setattr(SessionStore, "_generate_suggestion_batch_with_provider", _stub_suggestion_batch)

    client = TestClient(app)
    session_response = client.post("/api/sessions")
    session_response.raise_for_status()
    session_id = session_response.json()["session"]["session_id"]

    with sample_dataset_path("healthcare_showcase_1000.xlsx").open("rb") as handle:
        upload_response = client.post(
            f"/api/sessions/{session_id}/upload",
            files={"file": ("healthcare_showcase_1000.xlsx", handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
    upload_response.raise_for_status()

    client.get(f"/api/sessions/{session_id}/profile").raise_for_status()
    repair_plan_response = client.post(f"/api/sessions/{session_id}/repair-plan")
    repair_plan_response.raise_for_status()
    actions = repair_plan_response.json()["repair_plan"]["actions"]
    decisions = []
    for item in actions:
        if item.get("decision_mode") == "modeling_status":
            decisions.append(
                {
                    "action_id": str(item["action_id"]),
                    "modeling_status": str(item.get("recommended_modeling_status") or "modeled"),
                }
            )
        else:
            decisions.append({"action_id": str(item["action_id"]), "decision": "apply"})

    approval_response = client.post(
        f"/api/sessions/{session_id}/repair-approval",
        json={"action_decisions": decisions},
    )
    approval_response.raise_for_status()

    initial_suggestions_response = client.post(
        f"/api/sessions/{session_id}/report-suggestions",
        json={"prompt": "Suggest the strongest grounded report questions this dataset can answer.", "desired_count": 3},
    )
    initial_suggestions_response.raise_for_status()
    initial_questions = [
        item["question"]
        for item in initial_suggestions_response.json()["report_contract"]["suggested_questions"]
    ]
    assert any("patient segments" in question.lower() or "staying overall" in question.lower() for question in initial_questions)
    assert any("how long are patients staying overall" in question.lower() for question in initial_questions)
    assert suggestion_generation_calls == 0

    draft_response = client.post(
        f"/api/sessions/{session_id}/report-contract/draft",
        json={"prompt": "Which payer-plan combinations are driving the largest balance and denial burden?"},
    )
    draft_response.raise_for_status()
    payload = _wait_for_report_contract(client, session_id)

    assert payload["run_state"]["status"] != "blocked"
    assert payload["report_contract"]["status"] in {"draft", "needs_input", "confirmed"}
    assert payload["report_contract"]["primary_measure"] == "bal_amt"
    assert suggestion_generation_calls == 0
    contract_questions = [item["question"] for item in payload["report_contract"]["suggested_questions"]]
    assert any("how do denial pressure and outstanding balance differ across payers" in question.lower() for question in contract_questions)
    assert any(
        "refocused the question set for the selected prompt" in str(note).lower()
        for note in payload["report_contract"]["quality_notes"]
    )
    assert not any(
        "reused the current guided question set" in str(note).lower()
        for note in payload["report_contract"]["quality_notes"]
    )
