from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services import profiling, semantic
from app.services import report_contract_planner as report_contract_planner_service
from app.services import semantic_pack
from app.services.sessions import SessionStore


def _build_semantic_pack_workbook(path: Path, *, invalid: bool = False) -> None:
    readme = pd.DataFrame(
        {
            "section": ["owner", "purpose"],
            "value": ["analytics", "Govern encounter reporting semantics."],
        }
    )
    data_dictionary = pd.DataFrame(
        [
            {
                "subject_area": "patient_access",
                "canonical_entity": "encounter",
                "canonical_field_name": "encounter_id",
                "business_label": "Encounter ID",
                "business_definition": "Unique encounter identifier.",
                "data_type": "string",
                "semantic_role": "identifier",
                "grain": "encounter",
                "default_aggregation": "",
                "phi_classification": "",
                "coverage_tier": "gold",
                "curation_priority": "high",
                "ai_synonyms": "visit id;encounter number",
            },
            {
                "subject_area": "patient_access",
                "canonical_entity": "encounter",
                "canonical_field_name": "patient_id",
                "business_label": "Patient ID",
                "business_definition": "Patient identifier.",
                "data_type": "string",
                "semantic_role": "identifier",
                "grain": "encounter",
                "default_aggregation": "",
                "phi_classification": "PHI",
                "coverage_tier": "gold",
                "curation_priority": "high",
                "ai_synonyms": "mrn;medical record number",
            },
            {
                "subject_area": "patient_access",
                "canonical_entity": "encounter",
                "canonical_field_name": "admit_datetime",
                "business_label": "Admit Datetime",
                "business_definition": "Encounter admit timestamp.",
                "data_type": "datetime",
                "semantic_role": "time",
                "grain": "encounter",
                "default_aggregation": "",
                "phi_classification": "",
                "coverage_tier": "gold",
                "curation_priority": "high",
                "ai_synonyms": "arrival time;admit time",
            },
            {
                "subject_area": "patient_access",
                "canonical_entity": "encounter",
                "canonical_field_name": "payer",
                "business_label": "Primary Payer",
                "business_definition": "Primary payer for the encounter.",
                "data_type": "string",
                "semantic_role": "dimension",
                "grain": "encounter",
                "default_aggregation": "",
                "phi_classification": "",
                "coverage_tier": "gold",
                "curation_priority": "medium",
                "ai_synonyms": "insurance;payor",
            },
            {
                "subject_area": "patient_access",
                "canonical_entity": "encounter",
                "canonical_field_name": "total_charges",
                "business_label": "Total Charges",
                "business_definition": "Total charges for the encounter.",
                "data_type": "number",
                "semantic_role": "measure",
                "grain": "encounter",
                "default_aggregation": "sum",
                "phi_classification": "",
                "coverage_tier": "silver",
                "curation_priority": "medium",
                "ai_synonyms": "charges;gross charges",
            },
        ]
    )
    semantic_objects = pd.DataFrame(
        [
            {
                "semantic_domain": "healthcare",
                "semantic_object_name": "Encounter",
                "object_type": "fact",
                "business_grain": "One row per encounter",
                "description": "Encounter-level reporting object.",
                "source_entities": "encounter",
                "source_subject_areas": "patient_access",
                "recommended_measures": "total_charges",
                "recommended_dimensions": "payer",
                "core_date_fields": "admit_datetime",
                "sample_questions": "How many encounters occurred by payer?;What is the charge trend?",
            }
        ]
    )
    semantic_fields = pd.DataFrame(
        [
            {
                "semantic_object_name": "Encounter",
                "semantic_field_name": "Encounter Count",
                "field_role": "measure",
                "display_folder": "KPI",
                "business_label": "Encounter Volume",
                "source_entity": "encounter",
                "source_field": "encounter_id",
                "semantic_data_type": "number",
                "default_aggregation": "count",
                "common_synonyms": "encounter volume;visit volume",
                "example_question": "How many encounters occurred by payer?",
            },
            {
                "semantic_object_name": "Encounter",
                "semantic_field_name": "Admit Datetime",
                "field_role": "time",
                "display_folder": "Timeline",
                "business_label": "Admit Datetime",
                "source_entity": "encounter",
                "source_field": "admit_datetime",
                "semantic_data_type": "datetime",
                "default_aggregation": "",
                "common_synonyms": "arrival time;admit time",
                "example_question": "What is the admit trend over time?",
            },
            {
                "semantic_object_name": "Encounter",
                "semantic_field_name": "Primary Payer",
                "field_role": "dimension",
                "display_folder": "Segments",
                "business_label": "Primary Payer",
                "source_entity": "encounter",
                "source_field": "payer",
                "semantic_data_type": "string",
                "default_aggregation": "",
                "common_synonyms": "insurance;payor",
                "example_question": "Which payer has the highest volume?",
            },
            {
                "semantic_object_name": "Encounter",
                "semantic_field_name": "Total Charges",
                "field_role": "measure",
                "display_folder": "Finance",
                "business_label": "Total Charges",
                "source_entity": "encounter",
                "source_field": "total_charges",
                "semantic_data_type": "number",
                "default_aggregation": "sum",
                "common_synonyms": "gross charges;charges",
                "example_question": "What are total charges by payer?",
            },
        ]
    )
    if invalid:
        semantic_fields = pd.concat(
            [
                semantic_fields,
                pd.DataFrame(
                    [
                        {
                            "semantic_object_name": "Unknown Object",
                            "semantic_field_name": "Mystery Metric",
                            "field_role": "measure",
                            "display_folder": "Broken",
                            "business_label": "Mystery Metric",
                            "source_entity": "encounter",
                            "source_field": "missing_source_field",
                            "semantic_data_type": "number",
                            "default_aggregation": "sum",
                            "common_synonyms": "mystery metric",
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )

    kpi_catalog = pd.DataFrame(
        [
            {
                "subject_area": "patient_access",
                "semantic_object_name": "Encounter",
                "kpi_name": "Encounter Volume",
                "business_definition": "Count of encounters.",
                "calculation_logic": "count(encounter_id)",
                "default_time_grain": "day",
                "recommended_dimensions": "payer",
                "example_nlq": "How many encounters occurred by payer over time?",
            }
        ]
    )
    if invalid:
        kpi_catalog = pd.concat(
            [
                kpi_catalog,
                pd.DataFrame(
                    [
                        {
                            "subject_area": "patient_access",
                            "semantic_object_name": "Unknown Object",
                            "kpi_name": "Broken KPI",
                            "business_definition": "Broken object reference.",
                            "calculation_logic": "sum(missing_source_field)",
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )

    nlq_examples = pd.DataFrame(
        [
            {
                "prompt_id": "nlq_encounter_volume",
                "persona": "director",
                "subject_area": "patient_access",
                "natural_language_question": "How many encounters occurred by payer over time?",
                "likely_semantic_objects": "Encounter",
                "likely_kpis_or_fields": "Encounter Volume;Primary Payer;Admit Datetime",
                "suggested_filters": "facility;department",
                "output_shape": "trend",
                "ambiguity_notes": "Clarify whether encounter count should use admit date or discharge date.",
            }
        ]
    )
    if invalid:
        nlq_examples = pd.concat(
            [
                nlq_examples,
                pd.DataFrame(
                    [
                        {
                            "prompt_id": "nlq_broken",
                            "persona": "director",
                            "subject_area": "patient_access",
                            "natural_language_question": "Show the broken object metric.",
                            "likely_semantic_objects": "Unknown Object",
                            "likely_kpis_or_fields": "Broken KPI",
                            "ambiguity_notes": "Broken object reference for validation.",
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        readme.to_excel(writer, sheet_name="README", index=False)
        data_dictionary.to_excel(writer, sheet_name="Data_Dictionary", index=False)
        semantic_objects.to_excel(writer, sheet_name="Semantic_Objects", index=False)
        semantic_fields.to_excel(writer, sheet_name="Semantic_Fields", index=False)
        kpi_catalog.to_excel(writer, sheet_name="KPI_Catalog", index=False)
        nlq_examples.to_excel(writer, sheet_name="NLQ_Examples", index=False)


def _build_encounter_dataset(path: Path) -> None:
    frame = pd.DataFrame(
        {
            "encounter_id": ["E-1001", "E-1002", "E-1003"],
            "patient_id": ["P-11", "P-12", "P-13"],
            "admit_datetime": ["2026-01-01 08:15:00", "2026-01-02 10:00:00", "2026-01-03 11:45:00"],
            "payer": ["Blue Cross", "Medicare", "Blue Cross"],
            "total_charges": [1250.0, 980.0, 1415.0],
        }
    )
    frame.to_csv(path, index=False)


def _planner_request_with_grounding(pack: semantic_pack.SemanticPack) -> report_contract_planner_service.ReportContractPlannerRequest:
    grounding = semantic_pack.build_planner_grounding(
        pack,
        ["encounter_id", "patient_id", "admit_datetime", "payer", "total_charges"],
    )
    request = report_contract_planner_service.ReportContractPlannerRequest(
        session_id="semantic-pack-contract",
        dataset_name="encounters",
        preferred_domain="healthcare",
        resolved_domain="healthcare",
        resolved_entity="encounter",
        domain_resolution_summary="Encounter-level healthcare extract.",
        extract_family="encounter_extract",
        row_meaning="one row per encounter",
        entity_name="encounter",
        grain="encounter",
        working_layer_summary=["Encounter working layer is available."],
        residual_risk_summary=[],
        safe_fields=["encounter_id", "patient_id", "admit_datetime", "payer", "total_charges"],
        restricted_fields=["patient_id"],
        protected_fields=["patient_id"],
        candidate_measures=[report_contract_planner_service.ROW_COUNT_MEASURE, "total_charges"],
        candidate_dimensions=["payer"],
        candidate_time_fields=["admit_datetime"],
        kpi_candidates=[],
        derived_metrics=[],
        semantic_objects=list(grounding.semantic_objects),
        governed_kpis=list(grounding.governed_kpis),
        nlq_examples=list(grounding.nlq_examples),
        field_synonyms=dict(grounding.field_synonyms),
        phi_policies=dict(grounding.phi_policies),
        ambiguity_rules=list(grounding.ambiguity_rules),
        prompt="Show encounter volume and charge trends by payer for leadership.",
    )
    return request.model_copy(
        update={
            "supported_archetypes": report_contract_planner_service._supported_archetypes_for_request(request)
        }
    )


def test_semantic_pack_parser_validation_and_ingest_detection(tmp_path) -> None:
    workbook_path = tmp_path / "enterprise_semantic_pack_invalid.xlsx"
    _build_semantic_pack_workbook(workbook_path, invalid=True)

    pack = semantic_pack.try_parse_semantic_pack(workbook_path)
    assert pack is not None

    issue_codes = {issue.code for issue in pack.validation_issues}
    assert "unknown_semantic_object" in issue_codes
    assert "unmapped_source_field" in issue_codes
    assert "unknown_kpi_object" in issue_codes
    assert "unknown_nlq_object" in issue_codes

    summary = semantic_pack.semantic_pack_summary(pack)
    assert summary.field_definition_count == 5
    assert summary.semantic_object_count == 1
    assert summary.governed_kpi_count == 2
    assert summary.validation_issue_count == len(pack.validation_issues)

    grounding = semantic_pack.build_planner_grounding(pack, ["payer", "patient_id"])
    assert "payer" in grounding.field_synonyms
    assert "patient_id" in grounding.phi_policies
    assert grounding.semantic_objects
    assert grounding.governed_kpis
    assert grounding.nlq_examples

    preview = profiling.inspect_upload(workbook_path)
    assert preview.semantic_pack_candidate is True
    assert preview.semantic_pack_summary is not None
    assert preview.profileable is False
    assert preview.blocked is True
    assert preview.suggested_data_sheet is None
    assert all(sheet.role == "metadata" for sheet in preview.available_sheets)

    with pytest.raises(ValueError, match="semantic metadata pack"):
        profiling.load_dataset(workbook_path)


def test_profile_and_semantic_model_apply_semantic_pack_grounding(tmp_path) -> None:
    workbook_path = tmp_path / "enterprise_semantic_pack.xlsx"
    dataset_path = tmp_path / "encounters.csv"
    _build_semantic_pack_workbook(workbook_path)
    _build_encounter_dataset(dataset_path)

    pack = semantic_pack.try_parse_semantic_pack(workbook_path)
    assert pack is not None

    loaded = profiling.load_dataset(dataset_path, preferred_domain="healthcare")
    profile = profiling.build_profile(
        "semantic-pack-profile",
        loaded,
        preferred_domain="healthcare",
        domain_locked_by_user=True,
        semantic_pack=pack,
    )

    patient_field = next(item for item in profile.field_semantics if item.field_name == "patient_id")
    admit_field = next(item for item in profile.field_semantics if item.field_name == "admit_datetime")
    assert patient_field.protected is True
    assert patient_field.review_required is True
    assert admit_field.role == "time"
    assert any("semantic pack" in item.lower() for item in profile.operator_brief)

    model = semantic.build_semantic_model(profile, loaded.dataframe, semantic_pack=pack)
    assert model.semantic_pack_applied is True
    assert model.semantic_pack_name == workbook_path.name
    assert model.semantic_pack_match_count >= 4
    assert "Encounter" in model.semantic_pack_objects
    assert any(item.name == "Encounter Volume" for item in model.kpi_candidates)

    governed_patient = next(
        field
        for field in [*model.measures, *model.dimensions, *model.time_fields]
        if field.name == "patient_id"
    )
    governed_charges = next(
        field
        for field in [*model.measures, *model.dimensions, *model.time_fields]
        if field.name == "total_charges"
    )
    assert governed_patient.phi_classification == "PHI"
    assert governed_charges.governed_field_id is not None
    assert "gross charges" in governed_charges.aliases


def test_semantic_pack_grounding_is_included_in_report_contract_prompts(tmp_path) -> None:
    workbook_path = tmp_path / "enterprise_semantic_pack.xlsx"
    _build_semantic_pack_workbook(workbook_path)

    pack = semantic_pack.try_parse_semantic_pack(workbook_path)
    assert pack is not None
    request = _planner_request_with_grounding(pack)

    contract_system_prompt, contract_user_prompt = report_contract_planner_service._build_prompt(request)
    contract_payload = json.loads(contract_user_prompt)
    assert "semantic-object context" in contract_system_prompt.lower()
    assert contract_payload["semantic_objects"]
    assert contract_payload["governed_kpis"]
    assert contract_payload["field_synonyms"]["payer"]
    assert contract_payload["phi_policies"]["patient_id"] == "PHI"
    assert contract_payload["ambiguity_rules"]
    assert contract_payload["nlq_examples"]

    suggestion_system_prompt, suggestion_user_prompt = report_contract_planner_service._build_suggestion_prompt(
        request,
        desired_count=4,
    )
    suggestion_payload = json.loads(suggestion_user_prompt)
    assert "field synonyms" in suggestion_system_prompt.lower()
    assert suggestion_payload["semantic_objects"]
    assert suggestion_payload["governed_kpis"]
    assert suggestion_payload["field_synonyms"]["payer"]
    assert suggestion_payload["nlq_examples"]


def test_semantic_pack_upload_endpoint_attaches_sidecar_and_rebuilds_profile(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("MODULE2_LLM_TEST_MODE", "fixture")

    dataset_path = tmp_path / "encounters.csv"
    workbook_path = tmp_path / "enterprise_semantic_pack.xlsx"
    _build_encounter_dataset(dataset_path)
    _build_semantic_pack_workbook(workbook_path)

    with TestClient(app) as client:
        session_response = client.post("/api/sessions")
        session_response.raise_for_status()
        session_id = session_response.json()["session"]["session_id"]

        with dataset_path.open("rb") as dataset_handle:
            upload_response = client.post(
                f"/api/sessions/{session_id}/upload",
                files={"file": (dataset_path.name, dataset_handle, "text/csv")},
            )
        upload_response.raise_for_status()

        with workbook_path.open("rb") as workbook_handle:
            semantic_response = client.post(
                f"/api/sessions/{session_id}/semantic-pack/upload",
                files={"file": (workbook_path.name, workbook_handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
        semantic_response.raise_for_status()
        payload = semantic_response.json()

    assert payload["session"]["semantic_pack_available"] is True
    assert payload["session"]["semantic_pack_name"].endswith(workbook_path.name)
    assert payload["semantic_pack"]["workbook_name"].endswith(workbook_path.name)
    assert payload["profile"] is not None
    assert payload["repair_plan"] is not None
    assert payload["methodology"]["semantic_pack_summary"]
    assert payload["methodology"]["semantic_pack_validation_summary"]


def test_dataset_upload_endpoint_routes_semantic_pack_as_sidecar(tmp_path) -> None:
    workbook_path = tmp_path / "enterprise_semantic_pack.xlsx"
    _build_semantic_pack_workbook(workbook_path)

    with TestClient(app) as client:
        session_response = client.post("/api/sessions")
        session_response.raise_for_status()
        session_id = session_response.json()["session"]["session_id"]

        with workbook_path.open("rb") as workbook_handle:
            upload_response = client.post(
                f"/api/sessions/{session_id}/upload",
                files={"file": (workbook_path.name, workbook_handle, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
        upload_response.raise_for_status()

    payload = upload_response.json()
    assert payload["session"]["stage"] == "semantic_pack_uploaded"
    assert payload["session"]["raw_upload_available"] is False
    assert payload["session"]["semantic_pack_available"] is True
    assert payload["semantic_pack"]["workbook_name"].endswith(workbook_path.name)
    assert payload["profile"] is None

    store = SessionStore(get_settings())
    row = store.get_row(session_id)
    assert row["raw_upload_path"] is None
    assert row["semantic_pack_json"]
    assert row["semantic_pack_name"].endswith(workbook_path.name)
