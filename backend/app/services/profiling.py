from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
import math
import re

import pandas as pd
import polars as pl

from app.models.contracts import (
    ConfidenceSummary,
    DataIssue,
    IngestionPreview,
    DatasetProfile,
    DatasetSummary,
    DateRangeStats,
    DomainHypothesis,
    DuplicateBurden,
    ExtractFamilyCandidate,
    FieldSemantic,
    FieldProfile,
    GrainHypothesis,
    IngestionAudit,
    MissingnessEvidence,
    NullBurden,
    NumericRangeStats,
    PrimitiveTypeCandidate,
    ReadinessDecision,
    RepairAction,
    RepairHandoff,
    ReportSuitability,
    SemanticPack,
    SemanticPackSummary,
    SemanticRoleHypothesis,
    ShapeHypotheses,
    StringLengthStats,
    ValueFrequency,
    WorkbookSheetOption,
)
from app.services import semantic_pack as semantic_pack_service


TYPE_THRESHOLD_STRONG = 0.85
TYPE_THRESHOLD_REVIEW = 0.60
EXCEL_SERIAL_MIN = 20_000
EXCEL_SERIAL_MAX = 60_000
INVALID_TOKENS = {"", "n/a", "na", "null", "none", "tbd", "-", "--", "unknown", "unk"}
HEALTHCARE_CODE_TOKENS = ("icd", "drg", "cpt", "hcpcs", "loinc", "ndc", "rxnorm", "npi")
HEALTHCARE_IDENTIFIER_HINTS = {
    "patient_id": ("Patient identifier", "patient_identifier", "patient_id", "identifier", True),
    "pat_id": ("Patient identifier", "patient_identifier", "patient_id", "identifier", True),
    "mrn": ("Medical record number", "patient_identifier", "mrn", "identifier", True),
    "pat_mrn": ("Medical record number", "patient_identifier", "mrn", "identifier", True),
    "encounter_id": ("Encounter identifier", "encounter_identifier", "encounter_id", "identifier", True),
    "enc_id": ("Encounter identifier", "encounter_identifier", "encounter_id", "identifier", True),
    "fin_nbr": ("Financial number", "encounter_identifier", "financial_number", "identifier", True),
    "csn": ("Contact serial number", "encounter_identifier", "contact_serial_number", "identifier", True),
    "extract_row_id": ("Extract row identifier", "extract_metadata", "extract_row_id", "identifier", True),
    "attending_npi": ("Attending provider NPI", "provider_identifier", "attending_npi", "identifier", True),
    "prov_id": ("Provider identifier", "provider_identifier", "provider_id", "identifier", True),
    "ord_id": ("Order identifier", "order_identifier", "order_id", "identifier", True),
}
HEALTHCARE_TIME_HINTS = {
    "dob": ("Date of birth", "patient_demographics", "birth_date"),
    "encounter_date": ("Encounter date", "encounter_timing", "encounter_date"),
    "arrival_datetime": ("Arrival timestamp", "encounter_timing", "arrival_datetime"),
    "triage_datetime": ("Triage timestamp", "encounter_timing", "triage_datetime"),
    "provider_seen_datetime": ("Provider seen timestamp", "encounter_timing", "provider_seen_datetime"),
    "disposition_datetime": ("Disposition timestamp", "encounter_timing", "disposition_datetime"),
    "admit_datetime": ("Admission timestamp", "encounter_timing", "admission_datetime"),
    "admit_dttm": ("Admission timestamp", "encounter_timing", "admission_datetime"),
    "discharge_datetime": ("Discharge timestamp", "encounter_timing", "discharge_datetime"),
    "dsch_dttm": ("Discharge timestamp", "encounter_timing", "discharge_datetime"),
    "source_extract_ts": ("Source extract timestamp", "extract_metadata", "extract_timestamp"),
    "load_dttm": ("Source extract timestamp", "extract_metadata", "extract_timestamp"),
    "service_month": ("Service month", "encounter_timing", "service_month"),
}
HEALTHCARE_CONTEXT_HINTS = {
    "department": ("Encounter department", "encounter_context", "department"),
    "dept_nm": ("Encounter department", "encounter_context", "department"),
    "facility": ("Facility", "encounter_context", "facility"),
    "chief_complaint": ("Chief complaint", "encounter_context", "chief_complaint"),
    "insurance_type": ("Insurance type", "revenue_cycle_context", "payer"),
    "arrival_mode": ("Arrival mode", "encounter_context", "arrival_mode"),
    "acuity_level": ("Acuity level", "encounter_context", "acuity_level"),
    "discharge_disposition": ("Discharge disposition", "encounter_context", "discharge_disposition"),
    "language": ("Preferred language", "patient_demographics", "preferred_language"),
    "sex": ("Sex", "patient_demographics", "sex_at_birth"),
    "age_band": ("Age band", "patient_demographics", "age_band"),
    "surgery_case_flag": ("Surgery case flag", "encounter_context", "surgery_case_flag"),
    "surgery_service": ("Surgery service", "encounter_context", "surgery_service"),
    "procedure_name": ("Procedure name", "encounter_context", "procedure_name"),
    "payer": ("Payer", "revenue_cycle_context", "payer"),
    "payor": ("Payer", "revenue_cycle_context", "payer"),
    "plan_name": ("Plan name", "revenue_cycle_context", "plan"),
    "source_facility": ("Facility", "encounter_context", "facility"),
    "encounter_type": ("Encounter type", "encounter_context", "encounter_type"),
    "visit_type": ("Encounter type", "encounter_context", "encounter_type"),
    "encounter_status": ("Encounter status", "encounter_context", "encounter_status"),
    "source_ehr": ("Source EHR", "extract_metadata", "source_ehr"),
    "src_sys": ("Source EHR", "extract_metadata", "source_ehr"),
    "loc": ("Location", "encounter_context", "location"),
    "preferred_language": ("Preferred language", "patient_demographics", "preferred_language"),
    "race": ("Race", "patient_demographics", "race"),
    "ethnicity": ("Ethnicity", "patient_demographics", "ethnicity"),
    "ethncty": ("Ethnicity", "patient_demographics", "ethnicity"),
    "marital_status": ("Marital status", "patient_demographics", "marital_status"),
    "smoker_status": ("Smoker status", "patient_demographics", "smoker_status"),
    "smoke_stat": ("Smoker status", "patient_demographics", "smoker_status"),
    "sex_at_birth": ("Sex at birth", "patient_demographics", "sex_at_birth"),
    "sex_cd": ("Sex at birth", "patient_demographics", "sex_at_birth"),
    "gender_identity": ("Gender identity", "patient_demographics", "gender_identity"),
    "acct_stat": ("Account status", "revenue_cycle_context", "account_status"),
    "guar_typ": ("Guarantor type", "revenue_cycle_context", "guarantor_type"),
}
HEALTHCARE_MEASURE_HINTS = {
    "age": ("Age", "patient_demographics", "age"),
    "total_charges": ("Total charges", "revenue_cycle_measure", "charge_amount"),
    "allowed_amount": ("Allowed amount", "revenue_cycle_measure", "allowed_amount"),
    "bal_amt": ("Balance amount", "revenue_cycle_measure", "balance_amount"),
    "paid_amount": ("Paid amount", "revenue_cycle_measure", "paid_amount"),
    "charge_amount": ("Charge amount", "revenue_cycle_measure", "charge_amount"),
    "visits": ("Visits", "utilization_measure", "visits"),
    "height": ("Height", "clinical_measure", "height"),
    "height_cm": ("Height", "clinical_measure", "height_cm"),
    "weight": ("Weight", "clinical_measure", "weight"),
    "weight_kg": ("Weight", "clinical_measure", "weight_kg"),
    "bmi": ("Body mass index", "clinical_measure", "body_mass_index"),
    "pulse": ("Pulse", "clinical_measure", "pulse"),
    "systolic_bp": ("Systolic blood pressure", "clinical_measure", "systolic_bp"),
    "diastolic_bp": ("Diastolic blood pressure", "clinical_measure", "diastolic_bp"),
    "heart_rate": ("Heart rate", "clinical_measure", "heart_rate"),
    "temp_f": ("Temperature", "clinical_measure", "temperature_f"),
    "temperature_c": ("Temperature", "clinical_measure", "temperature_c"),
    "spo2": ("Oxygen saturation", "clinical_measure", "oxygen_saturation"),
    "a1c_pct": ("Hemoglobin A1c", "clinical_measure", "a1c_pct"),
    "creatinine_mg_dl": ("Creatinine", "clinical_measure", "creatinine_mg_dl"),
    "hemoglobin_g_dl": ("Hemoglobin", "clinical_measure", "hemoglobin_g_dl"),
    "lab_rslt": ("Lab result", "clinical_measure", "lab_result"),
}
HEALTHCARE_TEXT_HINTS = {
    "medication_order": ("Medication order", "clinical_context", "medication_order", "dimension", False),
    "med_name": ("Medication name", "clinical_context", "medication_name", "dimension", False),
    "med_dose": ("Medication dose", "clinical_context", "medication_dose", "text", False),
    "med_route": ("Medication route", "clinical_context", "medication_route", "dimension", False),
    "med_strength": ("Medication strength", "clinical_context", "medication_strength", "text", False),
    "med_sig": ("Medication instructions", "clinical_context", "medication_sig", "text", False),
    "allergies": ("Allergies", "clinical_context", "allergies", "text", False),
    "problem_list_summary": ("Problem list summary", "clinical_context", "problem_list", "text", False),
    "problem_list": ("Problem list summary", "clinical_context", "problem_list", "text", False),
    "lab_nm": ("Lab name", "clinical_context", "lab_name", "dimension", False),
    "lab_unit": ("Lab unit", "clinical_context", "lab_unit", "dimension", False),
    "lab_ref_rng": ("Lab reference range", "clinical_context", "lab_reference_range", "text", False),
    "primary_dx_desc": ("Primary diagnosis description", "clinical_context", "diagnosis_description", "text", False),
    "secondary_dx_desc": ("Secondary diagnosis description", "clinical_context", "diagnosis_description", "text", False),
    "pt_name": ("Patient name", "patient_reference", "patient_name", "text", True),
    "first_name": ("First name", "patient_reference", "first_name", "text", True),
    "last_name": ("Last name", "patient_reference", "last_name", "text", True),
    "address_line_1": ("Address line 1", "patient_reference", "address_line_1", "text", True),
    "addr_ln1": ("Address line 1", "patient_reference", "address_line_1", "text", True),
    "phone": ("Phone number", "patient_reference", "phone", "text", True),
    "zip_cd": ("Zip code", "patient_reference", "zip_code", "text", True),
    "patient_zip_prefix": ("Patient zip prefix", "patient_reference", "zip_prefix", "dimension", True),
    "prov_nm": ("Provider name", "provider_reference", "provider_name", "dimension", False),
    "notes": ("Clinical note", "clinical_context", "notes", "text", False),
}
GENERIC_DOMAIN_LOOKUP = {
    "operations": ["ticket", "queue", "sla", "incident", "site", "severity", "owner"],
    "service management": ["ticket", "queue", "incident", "status", "owner"],
    "incident response": ["incident", "severity", "opened", "closed", "sla"],
    "sales": ["revenue", "quota", "sales", "order", "product", "region", "account"],
    "commercial performance": ["revenue", "target", "region", "product", "account", "sales"],
    "finance": ["budget", "actual", "forecast", "variance", "expense", "margin"],
    "generic operations": ["status", "region", "date", "amount"],
    "unknown domain": [],
}
PAYER_SYNONYMS = {
    "aetna": "Aetna",
    "bluecross": "Blue Cross",
    "blue cross": "Blue Cross",
    "blue shield": "Blue Shield",
    "bcbs": "Blue Cross",
    "cigna": "Cigna",
    "medicaid": "Medicaid",
    "medicare": "Medicare",
    "self pay": "Self Pay",
    "unitedhealthcare": "UnitedHealthcare",
    "united healthcare": "UnitedHealthcare",
    "uhc": "UnitedHealthcare",
    "united": "UnitedHealthcare",
    "kaiser": "Kaiser Permanente",
    "kaiser permanente": "Kaiser Permanente",
}
LANGUAGE_SYNONYMS = {
    "english": "English",
    "eng": "English",
    "spanish": "Spanish",
    "span": "Spanish",
}
STATE_SYNONYMS = {
    "ca": "CA",
    "california": "CA",
    "fl": "FL",
    "florida": "FL",
    "or": "OR",
    "oregon": "OR",
    "tn": "TN",
    "tennessee": "TN",
}
SEX_CODE_SYNONYMS = {
    "f": "F",
    "female": "F",
    "m": "M",
    "male": "M",
    "u": "U",
    "unknown": "U",
}
KEY_PRIORITY = {
    "encounter_id": 0,
    "enc_id": 0,
    "csn": 1,
    "fin_nbr": 2,
    "claim_id": 1,
    "member_id": 2,
    "patient_id": 3,
    "pat_id": 3,
    "mrn": 4,
    "pat_mrn": 4,
    "extract_row_id": 5,
}

HEALTHCARE_AUTO_TOKENS: dict[str, float] = {
    "patient": 1.4,
    "mrn": 1.4,
    "encounter": 1.6,
    "arrival": 1.3,
    "triage": 1.2,
    "provider": 1.1,
    "disposition": 1.4,
    "discharge": 1.2,
    "department": 0.9,
    "facility": 0.9,
    "visit": 0.9,
    "chief": 0.9,
    "complaint": 0.9,
    "insurance": 1.0,
    "payer": 1.0,
    "payor": 1.0,
    "acuity": 0.9,
    "surgery": 0.9,
    "procedure": 0.7,
    "charge": 0.8,
    "language": 0.7,
    "sex": 0.7,
    "age": 0.7,
}

HEALTHCARE_AUTO_FAMILIES = {
    "encounter_identifier",
    "encounter_context",
    "encounter_timing",
    "patient_demographics",
    "revenue_cycle_context",
    "revenue_cycle_measure",
    "clinical_measure",
    "clinical_context",
    "status_flag",
}


@dataclass
class LoadedDataset:
    name: str
    path: Path
    dataframe: pl.DataFrame
    file_type: str
    selected_sheet: str | None = None
    parse_warnings: list[str] = field(default_factory=list)
    preferred_domain: str = "auto"
    workbook_context: "WorkbookContext | None" = None


@dataclass
class WorkbookSheetProfile:
    name: str
    row_count: int
    column_count: int
    role: str
    score: float
    reasons: list[str] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)


@dataclass
class WorkbookContext:
    available_sheets: list[WorkbookSheetProfile] = field(default_factory=list)
    suggested_data_sheet: str | None = None
    supporting_sheets: list[str] = field(default_factory=list)
    selection_confidence: str = "medium"
    readme_notes: dict[str, str] = field(default_factory=dict)
    data_dictionary: dict[str, dict[str, str]] = field(default_factory=dict)
    semantic_pack_candidate: bool = False
    semantic_pack_summary: SemanticPackSummary | None = None


@dataclass
class FieldAssessment:
    profile: FieldProfile
    semantic: FieldSemantic
    whitespace_issue: bool = False
    category_fragmentation: bool = False
    numeric_parse_rate: float = 0.0
    date_parse_rate: float = 0.0
    boolean_parse_rate: float = 0.0
    likely_currency: bool = False
    excel_serial_date_like: bool = False
    phone_format_variance: bool = False
    payer_fragmentation: bool = False
    state_fragmentation: bool = False
    sex_code_fragmentation: bool = False
    language_fragmentation: bool = False


def _healthcare_field_signal(normalized_name: str) -> float:
    if not normalized_name:
        return 0.0
    if normalized_name in HEALTHCARE_IDENTIFIER_HINTS:
        return 4.0
    if normalized_name in HEALTHCARE_TIME_HINTS:
        return 3.6
    if normalized_name in HEALTHCARE_CONTEXT_HINTS:
        return 3.2
    if normalized_name in HEALTHCARE_MEASURE_HINTS:
        return 2.8
    if normalized_name in HEALTHCARE_TEXT_HINTS:
        return 2.2
    return sum(weight for token, weight in HEALTHCARE_AUTO_TOKENS.items() if token in normalized_name)


def _domain_resolution(
    *,
    requested_domain: str,
    extract_family: str,
    row_meaning: str,
    field_semantics: list[FieldSemantic],
    domain_hypotheses: list[DomainHypothesis],
    workbook_context: WorkbookContext | None,
) -> tuple[str, str, str, str, list[str], bool]:
    top_domain = domain_hypotheses[0].label if domain_hypotheses else "unknown domain"
    encounter_identifier_count = sum(1 for semantic in field_semantics if semantic.family == "encounter_identifier")
    encounter_timing_count = sum(1 for semantic in field_semantics if semantic.family == "encounter_timing")
    encounter_context_count = sum(1 for semantic in field_semantics if semantic.family == "encounter_context")
    patient_demo_count = sum(1 for semantic in field_semantics if semantic.family == "patient_demographics")
    revenue_count = sum(
        1
        for semantic in field_semantics
        if semantic.family in {"revenue_cycle_context", "revenue_cycle_measure"}
    )
    score = (
        encounter_identifier_count * 2.4
        + encounter_timing_count * 2.0
        + encounter_context_count * 1.6
        + patient_demo_count * 1.2
        + revenue_count * 1.0
    )
    reasons = [
        f"Encounter identifiers detected: {encounter_identifier_count}.",
        f"Encounter timing fields detected: {encounter_timing_count}.",
        f"Encounter context fields detected: {encounter_context_count}.",
        f"Patient demographics detected: {patient_demo_count}.",
        f"Revenue-cycle fields detected: {revenue_count}.",
        f"Top extract family: {extract_family}.",
        f"Top domain hypothesis: {top_domain}.",
    ]
    grain_note = _normalized_notes(workbook_context).get("primary_grain", "")
    if grain_note:
        reasons.append(f"Workbook note: {grain_note}.")

    resolved_domain = top_domain
    if requested_domain == "healthcare":
        resolved_domain = "healthcare"
    elif requested_domain == "auto" and (
        row_meaning == "one row per encounter"
        or extract_family != "unknown_healthcare_extract"
        or top_domain == "healthcare"
        or score >= 8.5
    ):
        resolved_domain = "healthcare"

    if resolved_domain == "healthcare":
        if extract_family == "encounter_revenue_cycle" and encounter_timing_count < 2 and patient_demo_count == 0:
            resolved_entity = "healthcare_utilization"
        else:
            resolved_entity = "healthcare_encounter"
    else:
        resolved_entity = _entity_guess_from_family(extract_family, domain_hypotheses)

    auto_lens_applied = requested_domain == "auto" and resolved_domain == "healthcare"
    confidence = (
        "high"
        if resolved_domain == "healthcare" and score >= 10
        else "medium"
        if resolved_domain == "healthcare" or top_domain != "unknown domain"
        else "low"
    )
    if auto_lens_applied:
        summary = (
            f"Auto lens resolved this workbook to healthcare encounter analytics based on "
            f"{encounter_identifier_count} encounter identifiers, {encounter_timing_count} timing fields, "
            f"and {encounter_context_count + patient_demo_count + revenue_count} encounter-supporting fields."
        )
    elif resolved_domain == "healthcare":
        summary = "Healthcare lens is active and the workbook supports encounter-oriented healthcare reporting."
    else:
        summary = f"Domain resolution stayed at {resolved_domain.replace('_', ' ')} because healthcare encounter evidence was not dominant."
    return resolved_domain, resolved_entity, summary, confidence, reasons[:6], auto_lens_applied


def _normalize_excel_null(value: object) -> object:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return value


def _normalize_excel_dataframe(dataframe: pd.DataFrame) -> pd.DataFrame:
    normalized = dataframe.astype(object).copy()
    normalized = normalized.where(pd.notna(normalized), None)
    return normalized


def _semantic_pack_role(value: str | None) -> str | None:
    normalized = _normalize_field_name(value or "")
    if not normalized or normalized == "unnamed_field":
        return None
    if any(token in normalized for token in ("datetime", "timestamp", "date", "time", "period")):
        return "time"
    if any(token in normalized for token in ("identifier", "_id", "primary_key", "join_key", "surrogate_key")):
        return "identifier"
    if any(token in normalized for token in ("measure", "metric", "kpi", "fact")):
        return "measure"
    if any(token in normalized for token in ("dimension", "attribute", "segment", "category", "group")):
        return "dimension"
    if any(token in normalized for token in ("text", "note", "description", "comment", "narrative")):
        return "text"
    if normalized in {"id", "key"}:
        return "identifier"
    return None


def _semantic_pack_marks_protected(value: str | None) -> bool:
    normalized = _normalize_field_name(value or "")
    if not normalized or normalized in {"none", "non_phi", "non_pii", "public", "deidentified", "de_identified"}:
        return False
    return any(
        token in normalized
        for token in (
            "phi",
            "pii",
            "hipaa",
            "identifier",
            "direct",
            "sensitive",
            "limited",
        )
    )


def _ingestion_preview_from_context(
    *,
    file_type: str,
    workbook_context: WorkbookContext | None,
    selected_sheet: str | None,
    parse_warnings: list[str],
    profileable: bool,
    blocked: bool,
    notes: list[str] | None = None,
) -> IngestionPreview:
    available_sheets = [
        WorkbookSheetOption(
            name=sheet.name,
            row_count=sheet.row_count,
            column_count=sheet.column_count,
            role=sheet.role if sheet.role in {"data", "supporting", "metadata", "other"} else "other",
            score=sheet.score,
            recommended=sheet.name == (workbook_context.suggested_data_sheet if workbook_context else None),
            reasons=sheet.reasons,
        )
        for sheet in (workbook_context.available_sheets if workbook_context else [])
    ]
    supporting_sheets = workbook_context.supporting_sheets if workbook_context else []
    selected = selected_sheet
    if selected is None and workbook_context:
        selected = workbook_context.suggested_data_sheet
    summary: list[str] = []
    if workbook_context and workbook_context.suggested_data_sheet:
        summary.append(f"Suggested data sheet: {workbook_context.suggested_data_sheet}.")
    if supporting_sheets:
        summary.append(f"Supporting sheets detected: {', '.join(supporting_sheets)}.")
    if parse_warnings:
        summary.extend(parse_warnings)
    return IngestionPreview(
        file_type=file_type,
        selected_sheet=selected,
        suggested_data_sheet=workbook_context.suggested_data_sheet if workbook_context else None,
        supporting_sheets=supporting_sheets,
        selection_confidence=(workbook_context.selection_confidence if workbook_context else "medium"),  # type: ignore[arg-type]
        available_sheets=available_sheets,
        parse_warnings=parse_warnings,
        profileable=profileable,
        blocked=blocked,
        notes=list(notes or summary),
        semantic_pack_candidate=workbook_context.semantic_pack_candidate if workbook_context else False,
        semantic_pack_summary=workbook_context.semantic_pack_summary if workbook_context else None,
    )


def _sheet_role_and_score(sheet_name: str, dataframe: pd.DataFrame, *, preferred_domain: str) -> WorkbookSheetProfile:
    headers = [str(column).strip() for column in dataframe.columns.tolist()]
    normalized_headers = {_normalize_field_name(header) for header in headers}
    row_count, column_count = dataframe.shape
    reasons: list[str] = []
    healthcare_hits = sum(
        1
        for token in (
            "patient",
            "mrn",
            "encounter",
            "provider",
            "npi",
            "dx",
            "icd",
            "drg",
            "payer",
            "plan",
            "admit",
            "discharge",
            "dob",
            "language",
            "lab",
            "med",
        )
        if any(token in header.lower() for header in headers)
    )
    first_column_values = (
        {str(value).strip().lower() for value in dataframe.iloc[:, 0].dropna().head(12).tolist()}
        if column_count
        else set()
    )

    if {"column_name", "description", "example_value"}.issubset(normalized_headers):
        reasons.append("Headers match a field dictionary layout.")
        return WorkbookSheetProfile(
            name=sheet_name,
            row_count=row_count,
            column_count=column_count,
            role="supporting",
            score=1.5,
            reasons=reasons,
            headers=headers,
        )

    if column_count <= 3 and {
        "rows in dataset",
        "design choice",
        "primary grain",
        "contains phi?",
        "suggested uses",
    }.intersection(first_column_values):
        reasons.append("Looks like a metadata or README sheet rather than the primary table.")
        return WorkbookSheetProfile(
            name=sheet_name,
            row_count=row_count,
            column_count=column_count,
            role="supporting",
            score=1.0,
            reasons=reasons,
            headers=headers,
        )

    score = 0.0
    if row_count >= 100:
        score += 2.0
        reasons.append("Contains enough rows to behave like the main data table.")
    if column_count >= 10:
        score += 2.0
        reasons.append("Contains a wide enough schema to behave like the main data table.")
    if healthcare_hits:
        score += min(3.0, healthcare_hits * 0.3)
        reasons.append(f"Matched {healthcare_hits} healthcare-style header hints.")
    if preferred_domain == "healthcare" and healthcare_hits:
        score += 0.75
        reasons.append("Healthcare lens boosts sheets with encounter and clinical terminology.")
    if any(header.lower().startswith("unnamed") or not header.strip() for header in headers):
        score -= 1.0
        reasons.append("Header quality is weaker because some columns are unnamed.")

    role = "data" if score >= 3.0 else "other"
    if role == "other":
        reasons.append("Did not score strongly enough to auto-select as the main table.")

    return WorkbookSheetProfile(
        name=sheet_name,
        row_count=row_count,
        column_count=column_count,
        role=role,
        score=round(score, 2),
        reasons=reasons,
        headers=headers,
    )


def _extract_dictionary_sheet(dataframe: pd.DataFrame) -> dict[str, dict[str, str]]:
    normalized = [_normalize_field_name(str(column)) for column in dataframe.columns.tolist()]
    if not {"column_name", "description"}.issubset(set(normalized)):
        return {}
    rename_map = {source: target for source, target in zip(dataframe.columns.tolist(), normalized, strict=False)}
    normalized_df = dataframe.rename(columns=rename_map)
    dictionary: dict[str, dict[str, str]] = {}
    for _, row in normalized_df.iterrows():
        column_name = str(row.get("column_name", "")).strip()
        if not column_name:
            continue
        dictionary[column_name] = {
            "description": str(row.get("description", "")).strip(),
            "example_value": str(row.get("example_value", "")).strip(),
        }
    return dictionary


def _extract_readme_notes(dataframe: pd.DataFrame) -> dict[str, str]:
    if dataframe.shape[1] < 2:
        return {}
    notes: dict[str, str] = {}
    for _, row in dataframe.iloc[:12].iterrows():
        key = str(row.iloc[0]).strip()
        value = str(row.iloc[1]).strip() if len(row) > 1 else ""
        if key and value and key.lower() != "nan" and value.lower() != "nan":
            notes[key] = value
    return notes


def _inspect_workbook(
    workbook: pd.ExcelFile,
    *,
    preferred_domain: str,
    source_path: str | Path | None = None,
) -> WorkbookContext:
    semantic_pack = (
        semantic_pack_service.try_parse_semantic_pack(source_path)
        if source_path is not None
        else None
    )
    if semantic_pack is not None:
        sheet_profiles: list[WorkbookSheetProfile] = []
        for sheet_name in workbook.sheet_names:
            dataframe = pd.read_excel(workbook, sheet_name=sheet_name, dtype=object)
            sheet_profiles.append(
                WorkbookSheetProfile(
                    name=sheet_name,
                    row_count=int(dataframe.shape[0]),
                    column_count=int(dataframe.shape[1]),
                    role="metadata",
                    score=1.0,
                    reasons=["Detected workbook matches the semantic-pack contract and should not be profiled as a data table."],
                    headers=[str(column).strip() for column in dataframe.columns.tolist()],
                )
            )
        data_dictionary = {
            item.canonical_field_name: {
                "description": item.business_definition,
                "example_value": item.reporting_notes or "",
            }
            for item in semantic_pack.field_definitions
            if item.canonical_field_name
        }
        return WorkbookContext(
            available_sheets=sheet_profiles,
            suggested_data_sheet=None,
            supporting_sheets=[],
            selection_confidence="high",
            readme_notes=dict(semantic_pack.workbook_notes),
            data_dictionary=data_dictionary,
            semantic_pack_candidate=True,
            semantic_pack_summary=semantic_pack_service.semantic_pack_summary(semantic_pack),
        )

    sheet_profiles: list[WorkbookSheetProfile] = []
    supporting_sheets: list[str] = []
    readme_notes: dict[str, str] = {}
    data_dictionary: dict[str, dict[str, str]] = {}

    for sheet_name in workbook.sheet_names:
        dataframe = pd.read_excel(workbook, sheet_name=sheet_name)
        profile = _sheet_role_and_score(sheet_name, dataframe, preferred_domain=preferred_domain)
        sheet_profiles.append(profile)

        if profile.role == "supporting":
            supporting_sheets.append(sheet_name)
            readme_notes.update(_extract_readme_notes(dataframe))
            extracted_dictionary = _extract_dictionary_sheet(dataframe)
            if extracted_dictionary:
                data_dictionary.update(extracted_dictionary)

    data_candidates = [profile for profile in sheet_profiles if profile.role == "data"]
    ranked = sorted(data_candidates or sheet_profiles, key=lambda item: item.score, reverse=True)
    suggested_data_sheet = ranked[0].name if ranked else None
    supporting_sheets = [sheet for sheet in supporting_sheets if sheet != suggested_data_sheet]

    if len(ranked) >= 2 and ranked[0].score - ranked[1].score >= 2:
        selection_confidence = "high"
    elif ranked and ranked[0].score >= 3:
        selection_confidence = "medium"
    else:
        selection_confidence = "low"

    return WorkbookContext(
        available_sheets=sheet_profiles,
        suggested_data_sheet=suggested_data_sheet,
        supporting_sheets=supporting_sheets,
        selection_confidence=selection_confidence,
        readme_notes=readme_notes,
        data_dictionary=data_dictionary,
        semantic_pack_candidate=False,
        semantic_pack_summary=None,
    )


def load_dataset(
    upload_path: str | Path,
    *,
    selected_sheet: str | None = None,
    preferred_domain: str = "auto",
) -> LoadedDataset:
    return load_dataset_with_context(
        upload_path,
        selected_sheet=selected_sheet,
        preferred_domain=preferred_domain,
    )


def inspect_upload(
    upload_path: str | Path,
    *,
    selected_sheet: str | None = None,
    preferred_domain: str = "auto",
) -> IngestionPreview:
    path = Path(upload_path)
    suffix = path.suffix.lower()
    parse_warnings: list[str] = []

    if suffix == ".csv":
        return _ingestion_preview_from_context(
            file_type="csv",
            workbook_context=None,
            selected_sheet=None,
            parse_warnings=parse_warnings,
            profileable=True,
            blocked=False,
            notes=["CSV uploads do not need workbook sheet selection."],
        )

    if suffix in {".xlsx", ".xlsm", ".xls"}:
        try:
            workbook = pd.ExcelFile(path, engine="openpyxl")
            workbook_context = _inspect_workbook(workbook, preferred_domain=preferred_domain, source_path=path)
            selected_sheet_name = (
                selected_sheet if selected_sheet in workbook.sheet_names else workbook_context.suggested_data_sheet
            )
            preview_warnings = list(parse_warnings)
            if workbook_context.semantic_pack_candidate:
                selected_sheet_name = None
                preview_warnings.append(
                    "Semantic-pack workbook detected. Attach it as a semantic workbook sidecar instead of profiling it as the source dataset."
                )
                notes = [
                    "This workbook matches the semantic-pack contract.",
                    "Use the semantic workbook upload to attach it to a dataset session without replacing the dataset.",
                ]
                profileable = False
                blocked = True
            else:
                notes = []
            if not workbook_context.semantic_pack_candidate and not workbook_context.suggested_data_sheet:
                preview_warnings.append("Could not confidently identify a data sheet.")
            if not workbook_context.semantic_pack_candidate:
                profileable = bool(workbook_context.suggested_data_sheet)
                blocked = not profileable
            if selected_sheet_name and not workbook_context.semantic_pack_candidate:
                try:
                    preview_frame = pd.read_excel(workbook, sheet_name=selected_sheet_name, dtype=object)
                    normalized_preview = _normalize_excel_dataframe(preview_frame)
                    pl.DataFrame(normalized_preview.to_dict(orient="list"), strict=False)
                except Exception as exc:
                    profileable = False
                    blocked = True
                    preview_warnings.append(
                        f"Selected sheet '{selected_sheet_name}' could not be normalized for profiling: {exc}"
                    )
                    notes.append(
                        "The workbook loaded, but the selected sheet still needs a different sheet choice or a cleaner export."
                    )
            return _ingestion_preview_from_context(
                file_type=suffix.lstrip("."),
                workbook_context=workbook_context,
                selected_sheet=selected_sheet_name,
                parse_warnings=preview_warnings,
                profileable=profileable,
                blocked=blocked,
                notes=notes or None,
            )
        except Exception as exc:  # pragma: no cover - recovery branch
            message = f"Workbook preview failed for {path.name}: {exc}"
            return IngestionPreview(
                file_type=suffix.lstrip("."),
                selected_sheet=selected_sheet,
                suggested_data_sheet=None,
                supporting_sheets=[],
                selection_confidence="low",
                available_sheets=[],
                parse_warnings=[message],
                profileable=False,
                blocked=True,
                notes=[
                    "The workbook preview could not be completed.",
                    "Upload still succeeded, but the workbook should be retried or inspected manually.",
                ],
            )

    raise ValueError(f"Unsupported file type: {suffix}")


def load_dataset_with_context(
    upload_path: str | Path,
    *,
    selected_sheet: str | None = None,
    preferred_domain: str = "auto",
) -> LoadedDataset:
    path = Path(upload_path)
    suffix = path.suffix.lower()
    parse_warnings: list[str] = []

    if suffix == ".csv":
        dataframe = pl.read_csv(
            path,
            infer_schema_length=5000,
            try_parse_dates=False,
            ignore_errors=True,
        )
        return LoadedDataset(
            name=path.stem,
            path=path,
            dataframe=dataframe,
            file_type="csv",
            parse_warnings=parse_warnings,
            preferred_domain=preferred_domain,
        )

    if suffix in {".xlsx", ".xlsm", ".xls"}:
        try:
            workbook = pd.ExcelFile(path, engine="openpyxl")
            workbook_context = _inspect_workbook(workbook, preferred_domain=preferred_domain, source_path=path)
            if workbook_context.semantic_pack_candidate:
                raise ValueError(
                    f"Workbook '{path.name}' is a semantic metadata pack, not a source dataset. Attach it as a semantic workbook sidecar."
                )
            selected_sheet_name = selected_sheet if selected_sheet in workbook.sheet_names else workbook_context.suggested_data_sheet
            if selected_sheet_name is None and workbook.sheet_names:
                selected_sheet_name = workbook.sheet_names[0]
            sheet_frame = pd.read_excel(workbook, sheet_name=selected_sheet_name, dtype=object)
            normalized_frame = _normalize_excel_dataframe(sheet_frame)
            dataframe = pl.DataFrame(normalized_frame.to_dict(orient="list"), strict=False)
        except Exception as exc:
            raise ValueError(
                f"Failed to profile workbook '{path.name}'"
                + (f" using sheet '{selected_sheet_name}'" if 'selected_sheet_name' in locals() and selected_sheet_name else "")
                + f": {exc}. The selected sheet may contain mixed sparse text values or another parseability problem. Try choosing a different sheet or re-exporting the workbook."
            ) from exc
        return LoadedDataset(
            name=path.stem,
            path=path,
            dataframe=dataframe,
            file_type=suffix.lstrip("."),
            selected_sheet=selected_sheet_name,
            parse_warnings=parse_warnings,
            preferred_domain=preferred_domain,
            workbook_context=workbook_context,
        )

    raise ValueError(f"Unsupported file type: {suffix}")


def _normalize_field_name(name: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", name.strip().lower())
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return normalized or "unnamed_field"


def _field_name_tokens(name: str) -> tuple[str, ...]:
    normalized = _normalize_field_name(name)
    tokens = tuple(token for token in normalized.split("_") if token)
    return tokens or ("unnamed_field",)


def _field_name_has_hint(name: str, *hints: str) -> bool:
    tokens = _field_name_tokens(name)
    for hint in hints:
        hint_tokens = tuple(token for token in _normalize_field_name(hint).split("_") if token)
        if not hint_tokens:
            continue
        if len(hint_tokens) == 1:
            if hint_tokens[0] in tokens:
                return True
            continue
        max_start = len(tokens) - len(hint_tokens) + 1
        for start in range(max_start):
            if tokens[start : start + len(hint_tokens)] == hint_tokens:
                return True
    return False


def _business_label(name: str) -> str:
    cleaned = name.replace("_", " ").replace("-", " ").strip()
    return re.sub(r"\s+", " ", cleaned).title() or "Unnamed field"


def _safe_render(value: object) -> str:
    return str(value).strip()[:100]


def _trimmed(value: object) -> str:
    return str(value).strip() if value is not None else ""


def _string_values(series: pl.Series) -> list[str]:
    return [str(value) for value in series.drop_nulls().to_list()]


def _trimmed_strings(series: pl.Series) -> list[str]:
    values: list[str] = []
    for value in series.drop_nulls().to_list():
        rendered = str(value).strip()
        if rendered:
            values.append(rendered)
    return values


def _sample_strings(series: pl.Series, limit: int = 4) -> list[str]:
    samples: list[str] = []
    for value in series.head(20).to_list():
        if value is None:
            continue
        rendered = _safe_render(value)
        if rendered and rendered not in samples:
            samples.append(rendered)
        if len(samples) >= limit:
            break
    return samples


def _top_values(series: pl.Series, limit: int = 3) -> list[ValueFrequency]:
    counter = Counter(_trimmed_strings(series))
    return [ValueFrequency(value=value, count=count) for value, count in counter.most_common(limit)]


def _confidence_from_rate(rate: float) -> str:
    if rate >= 0.9:
        return "high"
    if rate >= 0.65:
        return "medium"
    return "low"


def _parse_float(value: object) -> float | None:
    cleaned = _trimmed(value)
    if cleaned.lower() in INVALID_TOKENS:
        return None
    normalized = cleaned.replace("$", "").replace(",", "").replace("%", "")
    normalized = re.sub(r"^\((.*)\)$", r"-\1", normalized)
    try:
        return float(normalized)
    except ValueError:
        return None


def _parse_bool(value: object) -> bool | None:
    lowered = _trimmed(value).lower()
    lookup = {
        "true": True,
        "false": False,
        "yes": True,
        "no": False,
        "y": True,
        "n": False,
        "1": True,
        "0": False,
    }
    return lookup.get(lowered)


def _looks_like_date_name(name: str) -> bool:
    return _field_name_has_hint(
        name,
        "date",
        "time",
        "month",
        "dob",
        "birth",
        "admit",
        "discharge",
        "opened",
        "closed",
        "created",
        "updated",
        "start",
        "end",
        "extract_ts",
        "service",
    )


def _looks_like_period_name(name: str) -> bool:
    return _field_name_has_hint(name, "month", "period", "service_month")


def _is_excel_serial_number(value: float) -> bool:
    return EXCEL_SERIAL_MIN <= value <= EXCEL_SERIAL_MAX


def _excel_serial_to_timestamp(value: float) -> pd.Timestamp:
    return pd.Timestamp("1899-12-30") + pd.to_timedelta(value, unit="D")


def _parse_datetime(value: object, *, field_name: str | None = None) -> pd.Timestamp | None:
    if value is None:
        return None
    if isinstance(value, pd.Timestamp):
        return value

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        numeric_value = float(value)
    else:
        numeric_value = _parse_float(value)

    if numeric_value is not None and _is_excel_serial_number(numeric_value):
        if field_name is None or _looks_like_date_name(field_name):
            return _excel_serial_to_timestamp(numeric_value)

    cleaned = _trimmed(value)
    if cleaned.lower() in INVALID_TOKENS:
        return None

    dayfirst = bool(re.match(r"^\d{2}-\d{2}-\d{4}$", cleaned) and int(cleaned.split("-")[0]) > 12)
    parsed = pd.to_datetime(cleaned, errors="coerce", dayfirst=dayfirst)
    if pd.isna(parsed):
        parsed = pd.to_datetime(cleaned, errors="coerce", dayfirst=not dayfirst)
    if pd.isna(parsed):
        return None
    return parsed


def _rate(values: list[object], parser) -> float:
    cleaned = [value for value in values if _trimmed(value)]
    if not cleaned:
        return 0.0
    parsed = sum(1 for value in cleaned if parser(value) is not None)
    return round(parsed / len(cleaned), 4)


def _numeric_stats(series: pl.Series) -> NumericRangeStats | None:
    values = [parsed for parsed in (_parse_float(value) for value in series.to_list()) if parsed is not None]
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return NumericRangeStats(
        min_value=min(values),
        max_value=max(values),
        mean_value=round(sum(values) / len(values), 4),
        median_value=round(median, 4),
    )


def _date_stats(series: pl.Series, *, field_name: str) -> DateRangeStats | None:
    parsed = [item for item in (_parse_datetime(value, field_name=field_name) for value in series.to_list()) if item is not None]
    if not parsed:
        return None
    ordered = sorted(parsed)
    non_empty = sum(1 for value in series.to_list() if _trimmed(value))
    return DateRangeStats(
        min_value=ordered[0].isoformat(),
        max_value=ordered[-1].isoformat(),
        coverage_ratio=round(len(parsed) / max(non_empty, 1), 4),
    )


def _length_stats(series: pl.Series) -> StringLengthStats | None:
    values = _trimmed_strings(series)
    if not values:
        return None
    lengths = [len(value) for value in values]
    return StringLengthStats(
        min_length=min(lengths),
        max_length=max(lengths),
        average_length=round(sum(lengths) / len(lengths), 2),
    )


def _primitive_type_candidates(
    name: str,
    series: pl.Series,
    unique_count: int,
    row_count: int,
) -> tuple[list[PrimitiveTypeCandidate], str, float, float, float, bool, bool]:
    values = series.drop_nulls().head(250).to_list()
    numeric_rate = _rate(values, _parse_float)
    date_rate = _rate(values, lambda value: _parse_datetime(value, field_name=name))
    boolean_rate = _rate(values, _parse_bool)
    likely_currency = any("$" in _trimmed(value) for value in values) or any(
        token in _normalize_field_name(name) for token in ("amount", "revenue", "paid", "allowed", "charge", "cost", "price")
    )
    excel_serial_date_like = bool(
        _looks_like_date_name(name)
        and values
        and sum(
            1
            for value in values
            if (parsed := _parse_float(value)) is not None and _is_excel_serial_number(parsed)
        )
        / max(len(values), 1)
        >= TYPE_THRESHOLD_REVIEW
    )

    candidates: list[PrimitiveTypeCandidate] = []
    name_lower = name.lower()
    non_null_count = max(row_count - series.null_count(), 0)
    name_has_identifier_hint = _field_name_has_hint(
        name,
        "id",
        "key",
        "member",
        "patient",
        "encounter",
        "claim",
        "order",
        "ticket",
        "record",
        "case",
        "mrn",
        "csn",
        "nbr",
    )
    code_like = _field_name_has_hint(name, *HEALTHCARE_CODE_TOKENS)

    if numeric_rate > 0:
        candidates.append(
            PrimitiveTypeCandidate(
                type_name="number",
                parse_success_rate=numeric_rate,
                evidence=["Sampled values were tested for numeric parsing after removing currency formatting."],
            )
        )
    if date_rate > 0:
        evidence = ["Sampled values were tested against mixed date parsing."]
        if excel_serial_date_like:
            evidence.append("Most sampled values behave like Excel serial dates and the field name looks date-like.")
        candidates.append(
            PrimitiveTypeCandidate(
                type_name="date",
                parse_success_rate=date_rate,
                evidence=evidence,
            )
        )
    if boolean_rate > 0:
        candidates.append(
            PrimitiveTypeCandidate(
                type_name="boolean",
                parse_success_rate=boolean_rate,
                evidence=["Sampled values matched a known true or false token set."],
            )
        )

    if unique_count >= max(1, non_null_count - 1) and non_null_count >= max(1, math.ceil(row_count * 0.6)) and name_has_identifier_hint:
        candidates.append(
            PrimitiveTypeCandidate(
                type_name="identifier_string",
                parse_success_rate=1.0,
                evidence=["Column name and near-unique values suggest an identifier field."],
            )
        )

    cardinality_ratio = unique_count / max(row_count, 1)
    if unique_count <= max(16, math.ceil(row_count * 0.85)) and not any(
        token in name_lower for token in ("note", "comment", "description", "detail", "summary", "sig", "address")
    ):
        candidates.append(
            PrimitiveTypeCandidate(
                type_name="categorical_string",
                parse_success_rate=1.0,
                evidence=["Distinct value count is compatible with grouped reporting."],
            )
        )
    else:
        candidates.append(
            PrimitiveTypeCandidate(
                type_name="text",
                parse_success_rate=1.0,
                evidence=["Values behave more like free text than a controlled set of categories."],
            )
        )

    if date_rate >= TYPE_THRESHOLD_STRONG and (_looks_like_date_name(name) or excel_serial_date_like):
        selected = "date"
    elif boolean_rate >= TYPE_THRESHOLD_STRONG and _field_name_has_hint(name, "flag", "status", "enrolled", "synthetic", "deceased"):
        selected = "boolean"
    elif unique_count >= max(1, non_null_count - 1) and non_null_count >= max(1, math.ceil(row_count * 0.6)) and name_has_identifier_hint:
        selected = "identifier_string"
    elif code_like:
        selected = "categorical_string"
    elif numeric_rate >= TYPE_THRESHOLD_STRONG and not code_like and not name_has_identifier_hint:
        selected = "number"
    elif boolean_rate >= TYPE_THRESHOLD_STRONG:
        selected = "boolean"
    elif unique_count <= max(16, math.ceil(row_count * 0.85)) and cardinality_ratio <= 0.85:
        selected = "categorical_string"
    else:
        selected = "text"

    return candidates, selected, numeric_rate, date_rate, boolean_rate, likely_currency, excel_serial_date_like


def _semantic_role_hypotheses(
    name: str,
    series: pl.Series,
    selected_working_type: str,
    unique_count: int,
    row_count: int,
    length_stats: StringLengthStats | None,
) -> tuple[list[SemanticRoleHypothesis], str]:
    non_null_count = max(row_count - series.null_count(), 0)
    score: dict[str, float] = defaultdict(float)
    evidence: dict[str, list[str]] = defaultdict(list)

    if selected_working_type == "number":
        score["measure"] += 3.0
        evidence["measure"].append("Working type selected as number.")
    if selected_working_type == "date":
        score["time"] += 3.0
        evidence["time"].append("Working type selected as date.")
    if selected_working_type == "boolean":
        score["dimension"] += 1.5
        evidence["dimension"].append("Boolean-style fields usually segment records.")
    if selected_working_type == "identifier_string":
        score["identifier"] += 3.0
        evidence["identifier"].append("Working type selected as identifier-like string.")
    if selected_working_type == "categorical_string":
        score["dimension"] += 2.0
        evidence["dimension"].append("Low-cardinality strings suggest a grouping field.")
    if selected_working_type == "text":
        score["text"] += 2.0
        evidence["text"].append("String shape is better treated as note-like content.")

    if _field_name_has_hint(name, "amount", "revenue", "cost", "price", "hours", "count", "total", "rate", "score", "units", "budget", "forecast", "bp", "weight", "height", "temp", "a1c", "creatinine", "hemoglobin", "visit"):
        score["measure"] += 2.5
        evidence["measure"].append("Column name contains measure-like terminology.")
    if _field_name_has_hint(name, "date", "time", "month", "day", "dob", "birth", "admit", "discharge", "extract_ts"):
        score["time"] += 2.5
        evidence["time"].append("Column name contains time-like terminology.")
    if _field_name_has_hint(name, "id", "identifier", "member", "patient", "encounter", "claim", "order", "case", "ticket", "record", "mrn", "npi", "csn", "nbr"):
        score["identifier"] += 3.0
        evidence["identifier"].append("Column name contains identifier-like terminology.")
    if _field_name_has_hint(name, "note", "comment", "description", "summary", "detail", "sig", "allergies", "problem_list"):
        score["text"] += 2.5
        evidence["text"].append("Column name contains qualitative text terminology.")
    if _field_name_has_hint(name, "status", "type", "department", "payer", "plan", "facility", "language", "race", "ethnicity", "gender", "flag"):
        score["dimension"] += 2.0
        evidence["dimension"].append("Column name contains dimension or context terminology.")

    if unique_count >= max(1, non_null_count - 1) and non_null_count >= max(1, math.ceil(row_count * 0.6)):
        score["identifier"] += 1.5
        evidence["identifier"].append("Non-null values are unique across populated rows.")
    if not series.dtype.is_numeric() and unique_count <= max(12, math.ceil(row_count * 0.85)):
        score["dimension"] += 1.5
        evidence["dimension"].append("Distinct value count is compatible with grouped analysis.")
    if length_stats and (length_stats.average_length or 0) >= 35:
        score["text"] += 1.5
        evidence["text"].append("Average string length is high enough to behave like free text.")

    if not score:
        score["dimension"] = 1.0
        evidence["dimension"].append("Defaulted to dimension because no stronger role evidence was present.")

    ordered = sorted(score.items(), key=lambda item: item[1], reverse=True)
    second_score = ordered[1][1] if len(ordered) > 1 else 0.0

    hypotheses: list[SemanticRoleHypothesis] = []
    for role, role_score in ordered[:3]:
        gap = role_score - second_score if role == ordered[0][0] else role_score
        confidence = "high" if role_score >= 3 and gap >= 1 else "medium" if role_score >= 2 else "low"
        hypotheses.append(
            SemanticRoleHypothesis(
                role=role,  # type: ignore[arg-type]
                confidence=confidence,
                evidence=evidence[role],
            )
        )

    return hypotheses, ordered[0][0]


def _normalized_notes(workbook_context: WorkbookContext | None) -> dict[str, str]:
    if not workbook_context:
        return {}
    return {
        _normalize_field_name(key): value
        for key, value in workbook_context.readme_notes.items()
    }


def _dictionary_entry(workbook_context: WorkbookContext | None, field: FieldProfile) -> dict[str, str]:
    if not workbook_context:
        return {}
    return (
        workbook_context.data_dictionary.get(field.name)
        or workbook_context.data_dictionary.get(field.normalized_name)
        or {}
    )


def _fallback_field_semantic(field: FieldProfile, *, protected: bool = False) -> FieldSemantic:
    family_lookup = {
        "measure": "measure",
        "dimension": "dimension",
        "time": "time",
        "identifier": "identifier",
        "text": "text",
    }
    family = family_lookup.get(field.semantic_role, "generic_field")
    return FieldSemantic(
        field_name=field.name,
        label=_business_label(field.name),
        family=family,
        subtype=field.normalized_name,
        role=field.semantic_role,  # type: ignore[arg-type]
        confidence=field.confidence,
        evidence=field.evidence[:2],
        protected=protected,
        review_required=field.confidence == "low",
    )


def _healthcare_field_semantic(
    field: FieldProfile,
    *,
    workbook_context: WorkbookContext | None,
    category_fragmentation: bool,
) -> FieldSemantic:
    normalized_name = field.normalized_name
    dictionary = _dictionary_entry(workbook_context, field)
    dictionary_note = dictionary.get("description")
    evidence: list[str] = []
    if dictionary_note:
        evidence.append(f"Dictionary description: {dictionary_note}")

    if normalized_name in HEALTHCARE_IDENTIFIER_HINTS:
        label, family, subtype, _, protected = HEALTHCARE_IDENTIFIER_HINTS[normalized_name]
        evidence.append("Field name matches a healthcare identifier pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=label,
            family=family,
            subtype=subtype,
            role="identifier",
            confidence="high",
            evidence=evidence,
            protected=protected,
            review_required=False,
        )

    if normalized_name in HEALTHCARE_TIME_HINTS:
        label, family, subtype = HEALTHCARE_TIME_HINTS[normalized_name]
        evidence.append("Field name matches a healthcare timing pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=label,
            family=family,
            subtype=subtype,
            role="time",
            confidence="high" if field.selected_working_type == "date" else "medium",
            evidence=evidence,
            protected=False,
            review_required=field.selected_working_type != "date",
        )

    if normalized_name in HEALTHCARE_CONTEXT_HINTS:
        label, family, subtype = HEALTHCARE_CONTEXT_HINTS[normalized_name]
        evidence.append("Field name matches a healthcare context pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=label,
            family=family,
            subtype=subtype,
            role="dimension",
            confidence="high",
            evidence=evidence,
            protected=False,
            review_required=category_fragmentation,
        )

    if normalized_name in HEALTHCARE_MEASURE_HINTS:
        label, family, subtype = HEALTHCARE_MEASURE_HINTS[normalized_name]
        evidence.append("Field name matches a clinical or utilization measure pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=label,
            family=family,
            subtype=subtype,
            role="measure",
            confidence="high" if field.selected_working_type == "number" else "medium",
            evidence=evidence,
            protected=False,
            review_required=field.selected_working_type != "number",
        )

    if normalized_name in HEALTHCARE_TEXT_HINTS:
        label, family, subtype, role, protected = HEALTHCARE_TEXT_HINTS[normalized_name]
        evidence.append("Field name matches a healthcare narrative or patient-reference pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=label,
            family=family,
            subtype=subtype,
            role=role,  # type: ignore[arg-type]
            confidence="high",
            evidence=evidence,
            protected=protected,
            review_required=role == "text",
        )

    if re.fullmatch(r"dx\d+", normalized_name):
        evidence.append("Field name matches a diagnosis slot pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=_business_label(field.name),
            family="code",
            subtype=normalized_name,
            role="dimension",
            confidence="high",
            evidence=evidence,
            protected=True,
            review_required=True,
        )

    if normalized_name in {"px_cd"}:
        evidence.append("Field name matches a procedure code pattern.")
        return FieldSemantic(
            field_name=field.name,
            label=_business_label(field.name),
            family="code",
            subtype="procedure_code",
            role="dimension",
            confidence="high",
            evidence=evidence,
            protected=True,
            review_required=True,
        )

    if _field_name_has_hint(field.name, *HEALTHCARE_CODE_TOKENS):
        evidence.append("Field name contains a healthcare code system hint.")
        return FieldSemantic(
            field_name=field.name,
            label=_business_label(field.name),
            family="code",
            subtype=normalized_name,
            role="dimension",
            confidence="high",
            evidence=evidence,
            protected=True,
            review_required=True,
        )

    if normalized_name.endswith("_flag") or normalized_name in {"portal_enrolled", "deceased_flag", "synthetic_record_flag"}:
        evidence.append("Field behaves like a healthcare flag or status marker.")
        return FieldSemantic(
            field_name=field.name,
            label=_business_label(field.name),
            family="status_flag",
            subtype=normalized_name,
            role="dimension",
            confidence="medium",
            evidence=evidence,
            protected=False,
            review_required=category_fragmentation,
        )

    return _fallback_field_semantic(field, protected=False)


def _generic_domain_hypotheses(fields: list[str]) -> list[DomainHypothesis]:
    joined = " ".join(fields).lower()
    ranked: list[tuple[str, int]] = []
    for label, hints in GENERIC_DOMAIN_LOOKUP.items():
        score = sum(1 for hint in hints if hint in joined)
        if score:
            ranked.append((label, score))

    if not ranked:
        return [
            DomainHypothesis(
                label="unknown domain",
                confidence="low",
                evidence=["Field names did not strongly match a supported generic domain pattern."],
            )
        ]

    ranked.sort(key=lambda item: item[1], reverse=True)
    top_score = ranked[0][1]
    details: list[DomainHypothesis] = []
    for label, score in ranked[:3]:
        confidence = "high" if score >= top_score and score >= 3 else "medium" if score >= 2 else "low"
        evidence = [hint for hint in GENERIC_DOMAIN_LOOKUP[label] if hint in joined][:4]
        details.append(
            DomainHypothesis(
                label=label,
                confidence=confidence,
                evidence=[f"Matched field hint: {hint}" for hint in evidence] or ["Weak domain evidence only."],
            )
        )
    return details


def _healthcare_family_candidates(
    field_semantics: list[FieldSemantic],
    *,
    workbook_context: WorkbookContext | None,
) -> list[ExtractFamilyCandidate]:
    notes = _normalized_notes(workbook_context)
    scorecard = {
        "encounter_adt": 0.0,
        "encounter_clinical_summary": 0.0,
        "encounter_revenue_cycle": 0.0,
        "unknown_healthcare_extract": 0.1,
    }
    evidence_map: dict[str, list[str]] = defaultdict(list)

    for semantic in field_semantics:
        subtype = semantic.subtype or semantic.field_name
        family = semantic.family
        if subtype in {"encounter_id", "encounter_type", "encounter_status", "admission_datetime", "discharge_datetime"} or family in {"encounter_identifier", "encounter_context", "encounter_timing"}:
            scorecard["encounter_adt"] += 1.2
            evidence_map["encounter_adt"].append(f"Matched encounter field '{semantic.field_name}'.")
        if family in {"clinical_measure", "clinical_context", "patient_demographics"} or any(
            token in subtype for token in ("problem_list", "medication", "allergies", "diagnosis", "a1c", "creatinine", "hemoglobin", "bp")
        ):
            scorecard["encounter_clinical_summary"] += 1.0
            evidence_map["encounter_clinical_summary"].append(f"Matched clinical field '{semantic.field_name}'.")
        if family in {"revenue_cycle_context", "revenue_cycle_measure"} or any(
            token in subtype for token in ("payer", "plan", "allowed_amount", "paid_amount", "charge_amount", "drg")
        ):
            scorecard["encounter_revenue_cycle"] += 1.0
            evidence_map["encounter_revenue_cycle"].append(f"Matched revenue-cycle field '{semantic.field_name}'.")

    grain_note = notes.get("primary_grain", "")
    if "encounter" in grain_note.lower():
        scorecard["encounter_adt"] += 1.5
        scorecard["encounter_clinical_summary"] += 1.2
        scorecard["encounter_revenue_cycle"] += 1.0
        evidence_map["encounter_adt"].append(f"README note references encounter grain: {grain_note}")

    if not any(scorecard[label] >= 2.0 for label in ("encounter_adt", "encounter_clinical_summary", "encounter_revenue_cycle")):
        scorecard["unknown_healthcare_extract"] = max(scorecard["unknown_healthcare_extract"], 1.5)
        evidence_map["unknown_healthcare_extract"].append("Healthcare hints were present but not strong enough to map to one supported encounter family.")

    ordered = sorted(scorecard.items(), key=lambda item: item[1], reverse=True)
    top_score = ordered[0][1]
    second_score = ordered[1][1] if len(ordered) > 1 else 0.0

    candidates: list[ExtractFamilyCandidate] = []
    for label, score in ordered[:3]:
        confidence = "high" if score >= 4 and score - second_score >= 1 else "medium" if score >= 2 else "low"
        candidates.append(
            ExtractFamilyCandidate(
                label=label,
                confidence=confidence,
                score=round(score, 2),
                evidence=evidence_map.get(label, [])[:4] or ["Weak evidence only."],
            )
        )
    return candidates


def _domain_hypotheses(
    fields: list[str],
    *,
    preferred_domain: str,
    field_semantics: list[FieldSemantic],
    extract_family_candidates: list[ExtractFamilyCandidate],
) -> list[DomainHypothesis]:
    healthcare_signal = sum(
        1
        for semantic in field_semantics
        if semantic.family not in {"generic_field", "measure", "dimension", "time", "identifier", "text"}
    )
    top_family = extract_family_candidates[0].label if extract_family_candidates else "unknown_healthcare_extract"

    if preferred_domain == "healthcare" or healthcare_signal >= 4 or top_family != "unknown_healthcare_extract":
        details = [
            DomainHypothesis(
                label="healthcare",
                confidence="high" if healthcare_signal >= 6 or preferred_domain == "healthcare" else "medium",
                evidence=[
                    f"Detected {healthcare_signal} healthcare-specific field semantics.",
                    f"Top extract-family candidate: {top_family}.",
                ],
            )
        ]
        if top_family == "encounter_adt":
            details.append(
                DomainHypothesis(
                    label="encounter analytics",
                    confidence="medium",
                    evidence=["Encounter identifiers, encounter timing, and encounter context fields are present."],
                )
            )
        elif top_family == "encounter_clinical_summary":
            details.append(
                DomainHypothesis(
                    label="clinical summary",
                    confidence="medium",
                    evidence=["Vitals, labs, diagnosis context, or medications are present."],
                )
            )
        elif top_family == "encounter_revenue_cycle":
            details.append(
                DomainHypothesis(
                    label="revenue cycle",
                    confidence="medium",
                    evidence=["Payer, plan, DRG, or monetary encounter fields are present."],
                )
            )
        return details

    return _generic_domain_hypotheses(fields)


def _select_candidate_keys(field_assessments: list[FieldAssessment], row_count: int) -> list[str]:
    candidates: list[tuple[int, str]] = []
    for assessment in field_assessments:
        field = assessment.profile
        if field.semantic_role != "identifier":
            continue
        if field.unique_count < max(1, row_count - 1):
            continue
        priority = KEY_PRIORITY.get(assessment.semantic.subtype or "", 50)
        candidates.append((priority, field.name))
    return [name for _, name in sorted(candidates, key=lambda item: (item[0], item[1]))]


def _grain_hypotheses(
    field_assessments: list[FieldAssessment],
    *,
    row_count: int,
    workbook_context: WorkbookContext | None,
) -> list[GrainHypothesis]:
    notes = _normalized_notes(workbook_context)
    hypotheses: list[GrainHypothesis] = []
    by_name = {assessment.profile.normalized_name: assessment for assessment in field_assessments}

    def _first_assessment(*names: str) -> FieldAssessment | None:
        for name in names:
            if name in by_name:
                return by_name[name]
        return None

    if grain_note := notes.get("primary_grain"):
        lowered = grain_note.lower()
        if "encounter" in lowered:
            hypotheses.append(
                GrainHypothesis(
                    label="one row per encounter",
                    confidence="high",
                    evidence=[f"Supporting README notes say: {grain_note}"],
                )
            )
        elif "member" in lowered and "month" in lowered:
            hypotheses.append(
                GrainHypothesis(
                    label="one row per member month",
                    confidence="high",
                    evidence=[f"Supporting README notes say: {grain_note}"],
                )
            )

    encounter = _first_assessment("encounter_id", "enc_id", "csn", "fin_nbr")
    patient = _first_assessment("patient_id", "pat_id", "mrn", "pat_mrn")
    service_month = by_name.get("service_month")
    if encounter:
        encounter_non_null_count = max(row_count - encounter.profile.null_count, 0)
        encounter_uniqueness_ratio = encounter.profile.unique_count / max(encounter_non_null_count, 1)
        if (
            encounter_non_null_count >= max(1, math.ceil(row_count * 0.6))
            and encounter_uniqueness_ratio >= 0.95
            and encounter.profile.unique_count >= max(25, math.ceil(row_count * 0.75))
        ):
            evidence = ["Encounter identifier is effectively unique across populated rows."]
            if encounter.profile.null_count:
                evidence.append(
                    f"{encounter.profile.null_count} encounter identifier values are missing, but populated values remain nearly unique."
                )
            if patient and patient.profile.unique_count < encounter.profile.unique_count:
                evidence.append("Patient identifiers repeat across rows, which supports encounter grain.")
            confidence = "high" if encounter_uniqueness_ratio >= 0.99 else "medium"
            hypotheses.append(
                GrainHypothesis(
                    label="one row per encounter",
                    confidence=confidence,
                    evidence=evidence,
                )
            )
    if service_month and patient and service_month.profile.semantic_role == "time":
        hypotheses.append(
            GrainHypothesis(
                label="one row per patient month",
                confidence="medium",
                evidence=["Patient and service-period fields are both present."],
            )
        )
    if not hypotheses:
        key_candidates = _select_candidate_keys(field_assessments, row_count)
        if key_candidates:
            hypotheses.append(
                GrainHypothesis(
                    label=f"one row per {key_candidates[0]}",
                    confidence="medium",
                    evidence=[f"'{key_candidates[0]}' behaves like a stable key."],
                )
            )
        else:
            hypotheses.append(
                GrainHypothesis(
                    label="one row per record",
                    confidence="low",
                    evidence=["No stable encounter or business key could be confirmed."],
                )
            )
    return hypotheses[:3]


def _row_meaning_from_grain(grain_hypotheses: list[GrainHypothesis]) -> str:
    if not grain_hypotheses:
        return "one row per record"
    label = grain_hypotheses[0].label
    normalized = label.lower().strip()
    if normalized in {
        "one row per encounter_id",
        "one row per enc_id",
        "one row per csn",
        "one row per fin_nbr",
    }:
        return "one row per encounter"
    if normalized in {
        "one row per patient_id",
        "one row per pat_id",
        "one row per mrn",
        "one row per pat_mrn",
    }:
        return "one row per patient"
    return label


def _entity_guess_from_family(extract_family: str, domain_hypotheses: list[DomainHypothesis]) -> str:
    if extract_family in {"encounter_adt", "encounter_clinical_summary"}:
        return "encounter"
    if extract_family == "encounter_revenue_cycle":
        return "encounter revenue line"
    top_domain = domain_hypotheses[0].label if domain_hypotheses else "unknown domain"
    if any(token in top_domain for token in ("operations", "service management", "incident")):
        return "incident ticket"
    if any(token in top_domain for token in ("sales", "commercial")):
        return "sales record"
    if "finance" in top_domain:
        return "financial line item"
    return "record"


def _report_suitability(
    *,
    has_measure: bool,
    has_dimension: bool,
    has_time: bool,
    has_status_dimension: bool,
    issues: list[DataIssue],
) -> list[ReportSuitability]:
    return [
        ReportSuitability(
            analysis_type="summary",
            status="supported" if has_measure or has_dimension else "limited",
            reasons=["Measures and grouped fields are available."] if has_measure or has_dimension else ["No clear measures or dimensions were detected."],
        ),
        ReportSuitability(
            analysis_type="trend",
            status="supported" if has_time and has_measure else "limited",
            reasons=["At least one time field and one measure are available."] if has_time and has_measure else ["A reliable time field and measure are both required."],
        ),
        ReportSuitability(
            analysis_type="comparison",
            status="supported" if has_dimension and has_measure else "limited",
            reasons=["At least one dimension and one measure are available."] if has_dimension and has_measure else ["A comparison view needs grouped dimensions and a measure."],
        ),
        ReportSuitability(
            analysis_type="diagnostic",
            status="supported" if issues else "limited",
            reasons=["Structural issues or anomalies were surfaced during profiling."] if issues else ["No strong anomaly or risk signals were detected."],
        ),
        ReportSuitability(
            analysis_type="monitoring",
            status="supported" if has_status_dimension or (has_time and has_measure) else "limited",
            reasons=["Status or time-based fields support monitoring."] if has_status_dimension or (has_time and has_measure) else ["Monitoring needs status-like dimensions or time-based metrics."],
        ),
    ]


def _repair_action_id(field_name: str | None, kind: str, index: int) -> str:
    safe_field = (field_name or "dataset").replace(" ", "_").lower()
    return f"{safe_field}_{kind}_{index}"


def _category_normalization_kind(field: FieldProfile, semantic: FieldSemantic) -> str:
    normalized_name = field.normalized_name.lower()
    subtype = (semantic.subtype or "").lower()
    if normalized_name in {"payer", "payor"} or subtype == "payer":
        return "canonicalize_payer_value"
    if normalized_name in {"st", "state", "state_cd", "state_code"} or subtype in {"state", "state_code"}:
        return "canonicalize_state_code"
    if normalized_name in {"sex_cd", "sex", "sex_code", "sex_at_birth"} or subtype == "sex_at_birth":
        return "canonicalize_sex_code"
    return "normalize_category_case"


def _category_normalization_copy(field: FieldProfile, semantic: FieldSemantic) -> tuple[str, str, str]:
    kind = _category_normalization_kind(field, semantic)
    if kind == "canonicalize_payer_value":
        return (
            kind,
            f"Review deterministic payer canonicalization for '{field.name}'.",
            "Exact payer aliases like BCBS, Blue Cross, and United can be collapsed to approved canonical payer labels without fuzzy matching.",
        )
    if kind == "canonicalize_state_code":
        return (
            kind,
            f"Review deterministic state canonicalization for '{field.name}'.",
            "Valid U.S. state names and code variants can be deterministically normalized to uppercase two-letter state codes.",
        )
    if kind == "canonicalize_sex_code":
        return (
            kind,
            f"Review deterministic sex-code canonicalization for '{field.name}'.",
            "Exact sex-at-birth variants like Male, Female, and Unknown can be mapped to M, F, or U while leaving ambiguous values reviewable.",
        )
    return (
        kind,
        f"Review case-and-whitespace normalization for '{field.name}'.",
        "Equivalent labels differ only by casing or surrounding whitespace in the source data.",
    )


def _build_repair_handoff(
    assessments: list[FieldAssessment],
    duplicate_row_count: int,
) -> RepairHandoff:
    safe_recommendations: list[RepairAction] = []
    review_required: list[RepairAction] = []
    blocked_items: list[str] = []
    ambiguous_items: list[str] = []
    do_not_auto_apply_notes: list[str] = []
    action_index = 0

    for assessment in assessments:
        field = assessment.profile
        semantic = assessment.semantic
        protected = semantic.protected
        selected_type = field.selected_working_type or field.detected_type

        if assessment.whitespace_issue:
            action_index += 1
            target = review_required if protected else safe_recommendations
            target.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "trim_whitespace", action_index),
                    kind="trim_whitespace",
                    target_field=field.name,
                    description=f"Trim leading and trailing whitespace in '{field.name}'.",
                    rationale="Whitespace drift will split otherwise equivalent values in the working layer.",
                    confidence="medium" if protected else "high",
                    requires_review=protected,
                )
            )

        if field.blank_count > 0:
            action_index += 1
            safe_recommendations.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "normalize_blank_to_null", action_index),
                    kind="normalize_blank_to_null",
                    target_field=field.name,
                    description=f"Normalize blank strings in '{field.name}' to nulls in the cleaned working layer.",
                    rationale="Blank placeholders should become explicit nulls before downstream modeling.",
                    confidence="high",
                    requires_review=False,
                )
            )

        if field.null_ratio >= 0.15:
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "missing_value_strategy", action_index),
                    kind="missing_value_strategy",
                    target_field=field.name,
                    description=f"Review the missing-value strategy for '{field.name}'.",
                    rationale="This field has enough missing data to affect downstream totals, grouping, or trust messaging.",
                    confidence="medium",
                    decision_mode="modeling_status",
                    recommended_modeling_status="restricted",
                    allowed_modeling_statuses=["safe", "restricted", "excluded"],
                    operator_summary="Choose whether this sparse field stays fully modelable, remains reportable-only, or leaves the working layer.",
                    defer_consequence="The field stays unresolved and its downstream modeling impact remains ambiguous until a usability decision is recorded.",
                    downstream_impact="This decision changes whether the field remains eligible for Module 3 and Module 4 modeling, not whether missing values are filled.",
                    missingness_evidence=MissingnessEvidence(
                        null_ratio=field.null_ratio,
                        null_count=field.null_count,
                        blank_count=field.blank_count,
                        non_null_examples=list(field.sample_values[:4]),
                        downstream_risk="Sparse values can distort totals, segment breakdowns, and trust messaging if the field is treated like a normal modeled input.",
                    ),
                    params={"null_ratio": field.null_ratio},
                )
            )

        if (
            selected_type == "number"
            and assessment.numeric_parse_rate >= TYPE_THRESHOLD_STRONG
            and not protected
        ):
            action_index += 1
            safe_recommendations.append(
                RepairAction(
                    action_id=_repair_action_id(
                        field.name,
                        "numeric_currency_coercion" if assessment.likely_currency else "numeric_coercion_review",
                        action_index,
                    ),
                    kind="numeric_currency_coercion" if assessment.likely_currency else "numeric_coercion_review",
                    target_field=field.name,
                    description=f"Coerce '{field.name}' into a working numeric field.",
                    rationale="This field already profiles as numeric, so the working layer should persist that type explicitly.",
                    confidence="high",
                    requires_review=False,
                )
            )
        elif assessment.numeric_parse_rate >= TYPE_THRESHOLD_REVIEW and selected_type != "number" and not protected:
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(
                        field.name,
                        "numeric_currency_coercion" if assessment.likely_currency else "numeric_coercion_review",
                        action_index,
                    ),
                    kind="numeric_currency_coercion" if assessment.likely_currency else "numeric_coercion_review",
                    target_field=field.name,
                    description=f"Review numeric coercion for '{field.name}'.",
                    rationale="A majority of sampled values parse as numbers, but coercion still needs approval.",
                    confidence=_confidence_from_rate(assessment.numeric_parse_rate),  # type: ignore[arg-type]
                )
            )

        if selected_type == "date" and assessment.date_parse_rate >= TYPE_THRESHOLD_STRONG:
            action_index += 1
            safe_recommendations.append(
                RepairAction(
                    action_id=_repair_action_id(
                        field.name,
                        "parse_date_period" if _looks_like_period_name(field.name) else "parse_datetime",
                        action_index,
                    ),
                    kind="parse_date_period" if _looks_like_period_name(field.name) else "parse_datetime",
                    target_field=field.name,
                    description=f"Parse '{field.name}' into an explicit working date field.",
                    rationale="This field already profiles as time-like, so the working layer should store it as a real date value.",
                    confidence="high",
                    requires_review=False,
                )
            )
        elif assessment.date_parse_rate >= TYPE_THRESHOLD_REVIEW and selected_type != "date":
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(
                        field.name,
                        "parse_date_period" if _looks_like_period_name(field.name) else "parse_datetime",
                        action_index,
                    ),
                    kind="parse_date_period" if _looks_like_period_name(field.name) else "parse_datetime",
                    target_field=field.name,
                    description=f"Review date parsing for '{field.name}'.",
                    rationale="Time-like values are present but the source format still needs explicit approval.",
                    confidence=_confidence_from_rate(assessment.date_parse_rate),  # type: ignore[arg-type]
                )
            )

        if selected_type == "boolean" and assessment.boolean_parse_rate >= TYPE_THRESHOLD_STRONG and not protected:
            action_index += 1
            safe_recommendations.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "boolean_standardization", action_index),
                    kind="boolean_standardization",
                    target_field=field.name,
                    description=f"Standardize '{field.name}' into a consistent working flag field.",
                    rationale="This field already profiles as boolean-like, so the working layer should normalize it into a consistent flag representation.",
                    confidence="high",
                    requires_review=False,
                )
            )
        elif assessment.boolean_parse_rate >= TYPE_THRESHOLD_REVIEW and selected_type != "boolean" and not protected:
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "boolean_standardization", action_index),
                    kind="boolean_standardization",
                    target_field=field.name,
                    description=f"Review boolean standardization for '{field.name}'.",
                    rationale="Values align to common true or false tokens but still need review before normalization.",
                    confidence=_confidence_from_rate(assessment.boolean_parse_rate),  # type: ignore[arg-type]
                )
            )

        if (
            assessment.category_fragmentation
            or assessment.payer_fragmentation
            or assessment.state_fragmentation
            or assessment.sex_code_fragmentation
        ):
            action_index += 1
            action_kind, action_description, action_rationale = _category_normalization_copy(field, semantic)
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, action_kind, action_index),
                    kind=action_kind,
                    target_field=field.name,
                    description=action_description,
                    rationale=action_rationale,
                    confidence="low" if protected else "medium",
                )
            )

        if field.semantic_role == "text" and (
            semantic.family in {"clinical_context", "patient_reference", "patient_demographics"}
            or (field.length_stats and (field.length_stats.average_length or 0) >= 45)
        ):
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "text_field_annotation", action_index),
                    kind="text_field_annotation",
                    target_field=field.name,
                    description=f"Preserve '{field.name}' as qualitative context for later narrative grounding.",
                    rationale="Free-text columns should stay inspectable instead of being coerced into structured metrics.",
                    confidence="medium",
                )
            )

        if field.unique_count <= 1:
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "constant_field_exclusion", action_index),
                    kind="constant_field_exclusion",
                    target_field=field.name,
                    description=f"Review exclusion of constant field '{field.name}'.",
                    rationale="Constant columns add little analytical value and can move out of the working layer after review.",
                    confidence="medium",
                )
            )
            do_not_auto_apply_notes.append(f"Field exclusion for '{field.name}' must remain reviewable.")
        elif field.null_ratio >= 0.7 and not protected:
            action_index += 1
            review_required.append(
                RepairAction(
                    action_id=_repair_action_id(field.name, "exclude_unusable_field", action_index),
                    kind="exclude_unusable_field",
                    target_field=field.name,
                    description=f"Review exclusion of mostly empty field '{field.name}'.",
                    rationale="This field is sparse enough to weaken the cleaned working layer unless it is explicitly needed.",
                    confidence="medium",
                )
            )

        if protected:
            do_not_auto_apply_notes.append(
                f"'{field.name}' is protected because it behaves like an identifier, code, or reference field."
            )

        if assessment.payer_fragmentation:
            ambiguous_items.append(f"'{field.name}' contains payer label drift such as BCBS versus Blue Cross and should not be auto-merged.")
        if assessment.state_fragmentation:
            ambiguous_items.append(f"'{field.name}' contains mixed state names and state codes that should stay reviewable before deterministic normalization.")
        if assessment.sex_code_fragmentation:
            ambiguous_items.append(f"'{field.name}' contains mixed sex-code labels such as Female and F and should stay reviewable before deterministic normalization.")
        if assessment.language_fragmentation:
            ambiguous_items.append(f"'{field.name}' contains language label drift such as English versus Eng and needs review.")
        if assessment.phone_format_variance:
            ambiguous_items.append(f"'{field.name}' contains mixed phone formatting and should be normalized carefully.")
        if assessment.excel_serial_date_like:
            ambiguous_items.append(f"'{field.name}' looks like an Excel serial date and should be repaired explicitly before modeling.")
        if field.confidence == "low":
            ambiguous_items.append(f"'{field.name}' has low-confidence typing or role inference and should be reviewed before downstream planning.")

    if duplicate_row_count:
        action_index += 1
        review_required.append(
            RepairAction(
                action_id=_repair_action_id("dataset", "duplicate_warning", action_index),
                kind="duplicate_warning",
                description="Review duplicate rows before downstream analysis.",
                rationale="Duplicate records distort record counts and totals if they are handled silently.",
                confidence="medium",
            )
        )
        blocked_items.append("Duplicate rows are present and must remain visible until the user reviews how to handle them.")
        do_not_auto_apply_notes.append("Duplicate handling should never be applied silently at profiling time.")

    return RepairHandoff(
        safe_recommendations=safe_recommendations,
        review_required=review_required,
        blocked_items=blocked_items,
        ambiguous_items=list(dict.fromkeys(ambiguous_items))[:10],
        do_not_auto_apply_notes=list(dict.fromkeys(do_not_auto_apply_notes))[:10],
    )


def _readiness_decision(
    issues: list[DataIssue],
    handoff: RepairHandoff,
    row_count: int,
    column_count: int,
    *,
    clarification_questions: list[str],
) -> ReadinessDecision:
    reasons: list[str] = []
    if row_count == 0 or column_count == 0:
        return ReadinessDecision(status="blocked", reasons=["No usable tabular data was ingested from the source file."])

    error_count = sum(1 for issue in issues if issue.severity == "error")
    warning_count = sum(1 for issue in issues if issue.severity == "warning")

    if error_count:
        reasons.extend(issue.description for issue in issues if issue.severity == "error")
        return ReadinessDecision(status="blocked", reasons=reasons[:4])
    if handoff.blocked_items:
        reasons.extend(handoff.blocked_items)
        return ReadinessDecision(status="needs_review", reasons=reasons[:4])
    if clarification_questions:
        reasons.extend(clarification_questions)
        return ReadinessDecision(status="needs_review", reasons=reasons[:4])
    if warning_count or handoff.ambiguous_items:
        reasons.extend(issue.description for issue in issues if issue.severity == "warning")
        reasons.extend(handoff.ambiguous_items)
        return ReadinessDecision(status="ready_with_caveats", reasons=reasons[:4])
    return ReadinessDecision(
        status="ready",
        reasons=["The dataset has enough structural clarity to move into repair planning."],
    )


def _confidence_summary(
    profile_fields: list[FieldProfile],
    shape_hypotheses: ShapeHypotheses,
    domain_hypotheses: list[DomainHypothesis],
    readiness: ReadinessDecision,
    *,
    extract_family: str,
    row_meaning: str,
) -> ConfidenceSummary:
    observed = [
        f"{sum(1 for field in profile_fields if field.semantic_role == 'measure')} likely measures detected.",
        f"{sum(1 for field in profile_fields if field.semantic_role == 'time')} likely time fields detected.",
        f"{sum(1 for field in profile_fields if field.null_ratio >= 0.25)} fields carry material null burden.",
    ]
    inferred = [
        f"Likely extract family: {extract_family}.",
        f"Likely row meaning: {row_meaning}.",
        f"Top domain hypothesis: {domain_hypotheses[0].label if domain_hypotheses else 'unknown domain'}.",
    ]
    unresolved = list(readiness.reasons)
    unresolved.extend(f"{field.name}: low-confidence field interpretation." for field in profile_fields if field.confidence == "low")
    return ConfidenceSummary(
        observed_facts=observed,
        inferred_hypotheses=inferred,
        unresolved_ambiguities=unresolved[:6],
    )


def _normalization_overlap(values: list[str], synonyms: dict[str, str]) -> tuple[int, int]:
    raw = {_trimmed(value) for value in values if _trimmed(value)}
    canonical = {
        synonyms.get(_trimmed(value).lower(), _business_label(_trimmed(value)))
        for value in values
        if _trimmed(value)
    }
    return len(raw), len(canonical)


def _phone_signature(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return digits if len(digits) >= 10 else value


def build_profile(
    session_id: str,
    loaded_dataset: LoadedDataset,
    *,
    preferred_domain: str | None = None,
    domain_locked_by_user: bool = False,
    semantic_pack: SemanticPack | None = None,
) -> DatasetProfile:
    dataframe = loaded_dataset.dataframe
    row_count = dataframe.height
    column_count = dataframe.width
    duplicate_row_count = max(row_count - dataframe.unique().height, 0)

    effective_domain = preferred_domain or loaded_dataset.preferred_domain or "auto"
    duplicate_columns = [name for name, count in Counter(dataframe.columns).items() if count > 1]
    unnamed_columns = [name for name in dataframe.columns if not name.strip() or name.lower().startswith("unnamed")]
    workbook_context = loaded_dataset.workbook_context
    normalized_notes = _normalized_notes(workbook_context)

    field_assessments: list[FieldAssessment] = []
    quality_findings: list[DataIssue] = []
    total_null_cells = 0
    semantic_pack_match_count = 0
    semantic_pack_object_names: set[str] = set()

    for name in dataframe.columns:
        series = dataframe.get_column(name)
        values = series.to_list()
        string_values = _string_values(series)
        trimmed_values = [value for value in (_trimmed(item) for item in values) if value]
        null_count = int(series.null_count())
        blank_count = sum(1 for value in string_values if value.strip() == "")
        total_null_cells += null_count
        unique_count = int(series.n_unique())
        non_null_count = max(series.len() - null_count, 1)
        cardinality_ratio = round(unique_count / non_null_count, 4)
        length_stats = _length_stats(series)
        primitive_candidates, selected_working_type, numeric_rate, date_rate, boolean_rate, likely_currency, excel_serial_date_like = _primitive_type_candidates(
            name,
            series,
            unique_count,
            row_count,
        )
        role_hypotheses, semantic_role = _semantic_role_hypotheses(
            name,
            series,
            selected_working_type,
            unique_count,
            row_count,
            length_stats,
        )
        confidence = role_hypotheses[0].confidence if role_hypotheses else "medium"
        whitespace_issue = any(value != value.strip() for value in string_values if value.strip())
        normalized_variants = {value.strip().lower() for value in string_values if value.strip()}
        raw_variants = {value for value in string_values if value.strip()}
        category_fragmentation = len(normalized_variants) < len(raw_variants) and len(normalized_variants) <= max(20, row_count // 2)
        phone_format_variance = _normalize_field_name(name) in {"phone", "contact_phone"} and len({_phone_signature(value) for value in trimmed_values}) < len(set(trimmed_values))
        normalized_field_name = _normalize_field_name(name)
        payer_fragmentation = normalized_field_name in {"payer", "payor", "plan_name"} and _normalization_overlap(trimmed_values, PAYER_SYNONYMS)[1] < _normalization_overlap(trimmed_values, PAYER_SYNONYMS)[0]
        state_fragmentation = normalized_field_name in {"st", "state", "state_cd", "state_code"} and _normalization_overlap(trimmed_values, STATE_SYNONYMS)[1] < _normalization_overlap(trimmed_values, STATE_SYNONYMS)[0]
        sex_code_fragmentation = normalized_field_name in {"sex_cd", "sex", "sex_code", "sex_at_birth"} and _normalization_overlap(trimmed_values, SEX_CODE_SYNONYMS)[1] < _normalization_overlap(trimmed_values, SEX_CODE_SYNONYMS)[0]
        language_fragmentation = normalized_field_name == "preferred_language" and _normalization_overlap(trimmed_values, LANGUAGE_SYNONYMS)[1] < _normalization_overlap(trimmed_values, LANGUAGE_SYNONYMS)[0]

        warnings: list[str] = []
        if whitespace_issue:
            warnings.append("Contains leading or trailing whitespace in sampled values.")
        if category_fragmentation:
            warnings.append("Category labels vary by whitespace or casing.")
        if payer_fragmentation:
            warnings.append("Equivalent payer labels appear under different spellings or abbreviations.")
        if state_fragmentation:
            warnings.append("Equivalent state values appear under mixed names and code formats.")
        if sex_code_fragmentation:
            warnings.append("Equivalent sex-at-birth values appear under mixed labels and codes.")
        if language_fragmentation:
            warnings.append("Preferred language labels drift by casing or abbreviation.")
        if phone_format_variance:
            warnings.append("Phone values use mixed display formats.")
        if excel_serial_date_like:
            warnings.append("Values look like Excel serial dates and should be interpreted as dates, not numbers.")
        if numeric_rate and TYPE_THRESHOLD_REVIEW <= numeric_rate < TYPE_THRESHOLD_STRONG:
            warnings.append("Numeric parsing is plausible but not strong enough to treat as auto-safe.")
        if date_rate and TYPE_THRESHOLD_REVIEW <= date_rate < TYPE_THRESHOLD_STRONG:
            warnings.append("Date parsing is plausible but mixed source formats remain.")

        profile = FieldProfile(
            name=name,
            normalized_name=_normalize_field_name(name),
            detected_type=str(series.dtype),
            semantic_role=semantic_role,  # type: ignore[arg-type]
            selected_working_type=selected_working_type,
            null_count=null_count,
            blank_count=blank_count,
            null_ratio=round(null_count / max(row_count, 1), 4),
            unique_count=unique_count,
            cardinality_ratio=cardinality_ratio,
            sample_values=_sample_strings(series),
            top_values=_top_values(series),
            primitive_type_candidates=primitive_candidates,
            semantic_role_hypotheses=role_hypotheses,
            length_stats=length_stats,
            numeric_stats=_numeric_stats(series) if numeric_rate >= TYPE_THRESHOLD_REVIEW or series.dtype.is_numeric() else None,
            date_stats=_date_stats(series, field_name=name) if date_rate >= TYPE_THRESHOLD_REVIEW or excel_serial_date_like or _looks_like_date_name(name) else None,
            warnings=warnings,
            evidence=[
                f"Imported type: {series.dtype}.",
                f"Selected working type: {selected_working_type}.",
                *[item for hypothesis in role_hypotheses for item in hypothesis.evidence[:1]],
            ],
            confidence=confidence,  # type: ignore[arg-type]
        )

        healthcare_hint_strength = _healthcare_field_signal(profile.normalized_name)
        is_healthcare_field = (
            effective_domain == "healthcare"
            or healthcare_hint_strength >= 1.2
            or "encounter" in normalized_notes.get("primary_grain", "").lower()
        )
        semantic = _healthcare_field_semantic(profile, workbook_context=workbook_context, category_fragmentation=category_fragmentation) if is_healthcare_field else _fallback_field_semantic(profile, protected=profile.semantic_role == "identifier")
        if semantic_pack is not None:
            pack_match = semantic_pack_service.match_field(semantic_pack, name)
            if pack_match.field_definition is not None or pack_match.semantic_fields:
                semantic_pack_match_count += 1
                semantic_pack_object_names.update(pack_match.object_names)
                field_definition = pack_match.field_definition
                governed_role = next(
                    (
                        role
                        for role in [
                            _semantic_pack_role(field_definition.semantic_role if field_definition is not None else None),
                            *[_semantic_pack_role(item.field_role) for item in pack_match.semantic_fields],
                            *[_semantic_pack_role(item.semantic_data_type) for item in pack_match.semantic_fields],
                        ]
                        if role is not None
                    ),
                    None,
                )
                governed_label = (
                    (field_definition.business_label if field_definition is not None else None)
                    or next((item.business_label for item in pack_match.semantic_fields if item.business_label), None)
                )
                protected_by_pack = (
                    _semantic_pack_marks_protected(field_definition.phi_classification if field_definition is not None else None)
                    or any(_semantic_pack_marks_protected(item.pii_mask_rule) for item in pack_match.semantic_fields)
                )
                pack_evidence = list(
                    dict.fromkeys(
                        [
                            *profile.evidence,
                            f"Semantic pack matched this field with score {pack_match.score}.",
                            *(
                                [f"Governed field id: {field_definition.field_id}."]
                                if field_definition is not None
                                else []
                            ),
                            *(
                                [f"Governed business label: {governed_label}."]
                                if governed_label
                                else []
                            ),
                            *(
                                [f"Governed role: {governed_role}."]
                                if governed_role
                                else []
                            ),
                        ]
                    )
                )
                if governed_role is not None:
                    profile = profile.model_copy(
                        update={
                            "semantic_role": governed_role,
                            "confidence": "high" if pack_match.score >= 140 else profile.confidence,
                            "evidence": pack_evidence,
                        }
                    )
                else:
                    profile = profile.model_copy(update={"evidence": pack_evidence})
                semantic = semantic.model_copy(
                    update={
                        "label": governed_label or semantic.label,
                        "role": governed_role or semantic.role,
                        "protected": semantic.protected or protected_by_pack,
                        "review_required": semantic.review_required or protected_by_pack,
                        "confidence": "high" if pack_match.score >= 140 else semantic.confidence,
                        "evidence": list(
                            dict.fromkeys(
                                [
                                    *semantic.evidence,
                                    f"Semantic pack grounded this field with score {pack_match.score}.",
                                    *(
                                        [f"Governed field id: {field_definition.field_id}."]
                                        if field_definition is not None
                                        else []
                                    ),
                                    *(
                                        [f"Governed semantic objects: {', '.join(pack_match.object_names[:4])}."]
                                        if pack_match.object_names
                                        else []
                                    ),
                                ]
                            )
                        ),
                    }
                )

        field_assessments.append(
            FieldAssessment(
                profile=profile,
                semantic=semantic,
                whitespace_issue=whitespace_issue,
                category_fragmentation=category_fragmentation,
                numeric_parse_rate=numeric_rate,
                date_parse_rate=date_rate,
                boolean_parse_rate=boolean_rate,
                likely_currency=likely_currency,
                excel_serial_date_like=excel_serial_date_like,
                phone_format_variance=phone_format_variance,
                payer_fragmentation=payer_fragmentation,
                state_fragmentation=state_fragmentation,
                sex_code_fragmentation=sex_code_fragmentation,
                language_fragmentation=language_fragmentation,
            )
        )

        sparse_expected = semantic.family in {"clinical_measure", "clinical_context", "code", "patient_reference"}
        if profile.null_ratio >= 0.3:
            severity = "warning"
            if profile.null_ratio >= 0.7 and not sparse_expected and semantic.role not in {"text", "identifier"}:
                severity = "error"
            quality_findings.append(
                DataIssue(
                    code="high_null_ratio",
                    title="High null burden",
                    description=f"'{name}' has {profile.null_ratio:.0%} missing values.",
                    field_name=name,
                    affected_fields=[name],
                    severity=severity,  # type: ignore[arg-type]
                    confidence="high",
                    evidence=[f"Null count: {null_count} of {row_count} rows."],
                    recommended_next_action="Review missing-value handling before downstream analysis.",
                    suggested_actions=["review_missing_value_strategy", "consider_field_exclusion"],
                )
            )
        if blank_count > 0:
            quality_findings.append(
                DataIssue(
                    code="blank_string_variance",
                    title="Blank placeholders present",
                    description=f"'{name}' contains blank strings that should stay reviewable until repair approval.",
                    field_name=name,
                    affected_fields=[name],
                    severity="info",
                    confidence="high",
                    evidence=[f"Blank-like values detected: {blank_count}."],
                    recommended_next_action="Normalize blanks to null in the cleaned working layer.",
                    suggested_actions=["normalize_blank_to_null"],
                )
            )
        if unique_count <= 1:
            quality_findings.append(
                DataIssue(
                    code="constant_column",
                    title="Constant column",
                    description=f"'{name}' has a single repeated value and adds limited analytical value.",
                    field_name=name,
                    affected_fields=[name],
                    severity="info",
                    confidence="high",
                    evidence=[f"Unique count: {unique_count}."],
                    recommended_next_action="Review whether the field should be excluded from the working layer.",
                    suggested_actions=["consider_field_exclusion"],
                )
            )
        if category_fragmentation:
            category_action_kind = _category_normalization_kind(profile, semantic)
            quality_findings.append(
                DataIssue(
                    code="category_fragmentation",
                    title="Category label fragmentation",
                    description=f"'{name}' contains labels that differ by casing or whitespace.",
                    field_name=name,
                    affected_fields=[name],
                    severity="warning",
                    confidence="medium",
                    evidence=[f"Distinct raw labels: {len(raw_variants)}. Distinct normalized labels: {len(normalized_variants)}."],
                    recommended_next_action="Review category normalization before grouped analysis.",
                    suggested_actions=[category_action_kind],
                )
            )
        if excel_serial_date_like:
            quality_findings.append(
                DataIssue(
                    code="excel_serial_dates",
                    title="Excel serial date values detected",
                    description=f"'{name}' appears to contain Excel serial dates rather than human-readable timestamps.",
                    field_name=name,
                    affected_fields=[name],
                    severity="warning",
                    confidence="high",
                    evidence=["Most sampled values fall inside the Excel serial-date range and the field name looks date-like."],
                    recommended_next_action="Convert this field into an explicit date during the repair step.",
                    suggested_actions=["parse_datetime"],
                )
            )
        if payer_fragmentation:
            quality_findings.append(
                DataIssue(
                    code="payer_synonym_drift",
                    title="Payer label drift",
                    description=f"'{name}' contains payer labels like BCBS and Blue Cross that should stay reviewable before normalization.",
                    field_name=name,
                    affected_fields=[name],
                    severity="warning",
                    confidence="medium",
                    evidence=["Matched known payer synonym patterns in sampled values."],
                    recommended_next_action="Review payer normalization before grouped reporting.",
                    suggested_actions=["canonicalize_payer_value"],
                )
            )
        if language_fragmentation:
            quality_findings.append(
                DataIssue(
                    code="language_label_drift",
                    title="Language label drift",
                    description=f"'{name}' contains language labels like English and Eng that should stay reviewable before normalization.",
                    field_name=name,
                    affected_fields=[name],
                    severity="warning",
                    confidence="medium",
                    evidence=["Matched language casing or abbreviation drift in sampled values."],
                    recommended_next_action="Review language normalization before grouped reporting.",
                    suggested_actions=["normalize_category_case"],
                )
            )
        if phone_format_variance:
            quality_findings.append(
                DataIssue(
                    code="phone_format_variance",
                    title="Phone formatting inconsistency",
                    description=f"'{name}' contains mixed phone formatting that may affect downstream grouping or export polish.",
                    field_name=name,
                    affected_fields=[name],
                    severity="info",
                    confidence="medium",
                    evidence=["Detected multiple phone display patterns for the same digit structure."],
                    recommended_next_action="Keep phone normalization review-required in the repair step.",
                    suggested_actions=["review_contact_normalization"],
                )
            )
        if selected_working_type in {"number", "date", "boolean"} and confidence == "low":
            quality_findings.append(
                DataIssue(
                    code="type_inference_ambiguity",
                    title="Type inference remains ambiguous",
                    description=f"'{name}' looks like a {selected_working_type}, but confidence is still low.",
                    field_name=name,
                    affected_fields=[name],
                    severity="warning",
                    confidence="low",
                    evidence=[candidate.model_dump_json() for candidate in primitive_candidates[:2]],
                    recommended_next_action="Keep coercion review-required rather than auto-applying it.",
                    suggested_actions=["review_type_coercion"],
                )
            )

    if duplicate_row_count:
        quality_findings.append(
            DataIssue(
                code="duplicate_rows",
                title="Potential duplicate rows",
                description=f"Detected {duplicate_row_count} duplicate rows in the dataset.",
                severity="warning",
                confidence="high",
                evidence=[f"Duplicate ratio: {duplicate_row_count / max(row_count, 1):.0%}."],
                recommended_next_action="Review duplicate handling explicitly during repair.",
                suggested_actions=["review_duplicate_handling"],
            )
        )

    profile_fields = [assessment.profile for assessment in field_assessments]
    field_semantics = [assessment.semantic for assessment in field_assessments]
    extract_family_candidates = _healthcare_family_candidates(field_semantics, workbook_context=workbook_context)
    extract_family = extract_family_candidates[0].label if extract_family_candidates else "unknown_healthcare_extract"

    domain_hypotheses = _domain_hypotheses(
        list(dataframe.columns),
        preferred_domain=effective_domain,
        field_semantics=field_semantics,
        extract_family_candidates=extract_family_candidates,
    )
    grain_hypotheses = _grain_hypotheses(field_assessments, row_count=row_count, workbook_context=workbook_context)
    row_meaning = _row_meaning_from_grain(grain_hypotheses)
    (
        resolved_domain,
        resolved_entity,
        domain_resolution_summary,
        domain_resolution_confidence,
        domain_resolution_reasons,
        auto_lens_applied,
    ) = _domain_resolution(
        requested_domain=effective_domain,
        extract_family=extract_family,
        row_meaning=row_meaning,
        field_semantics=field_semantics,
        domain_hypotheses=domain_hypotheses,
        workbook_context=workbook_context,
    )
    candidate_keys = _select_candidate_keys(field_assessments, row_count)
    candidate_measures = [semantic.field_name for semantic in field_semantics if semantic.role == "measure"]
    candidate_time_fields = [semantic.field_name for semantic in field_semantics if semantic.role == "time"]
    candidate_dimensions = [
        semantic.field_name
        for semantic in field_semantics
        if semantic.role == "dimension" and semantic.family not in {"patient_reference"}
    ]
    if not candidate_dimensions:
        candidate_dimensions = [
            field.name
            for field in profile_fields
            if field.semantic_role not in {"measure", "time", "identifier"} and field.name not in candidate_dimensions
        ]

    has_status_dimension = any(
        semantic.family == "status_flag" or "status" in (semantic.subtype or "")
        for semantic in field_semantics
    )
    report_suitability = _report_suitability(
        has_measure=bool(candidate_measures),
        has_dimension=bool(candidate_dimensions),
        has_time=bool(candidate_time_fields),
        has_status_dimension=has_status_dimension,
        issues=quality_findings,
    )
    archetype_map = {
        "summary": "Executive Summary",
        "trend": "Trend Analysis",
        "comparison": "Comparison Report",
        "diagnostic": "Diagnostic / Outlier Report",
        "monitoring": "Operational Monitoring View",
    }
    report_hints = [archetype_map[item.analysis_type] for item in report_suitability if item.status == "supported"]

    time_coverage_note = None
    if candidate_time_fields:
        time_field = next((field for field in profile_fields if field.name == candidate_time_fields[0]), None)
        if time_field and time_field.date_stats:
            time_coverage_note = f"Detected time coverage from {time_field.date_stats.min_value} to {time_field.date_stats.max_value}."

    repair_handoff = _build_repair_handoff(field_assessments, duplicate_row_count)

    clarification_questions: list[str] = []
    if workbook_context and workbook_context.selection_confidence == "low":
        clarification_questions.append("Confirm which workbook sheet contains the primary analysis table.")
    if domain_locked_by_user and effective_domain == "healthcare" and extract_family == "unknown_healthcare_extract":
        clarification_questions.append("Confirm that this workbook should be analyzed with the healthcare lens.")
    if not candidate_keys and extract_family != "unknown_healthcare_extract":
        clarification_questions.append("Confirm which field should anchor the encounter or business grain before deeper analysis.")

    readiness = _readiness_decision(
        quality_findings,
        repair_handoff,
        row_count,
        column_count,
        clarification_questions=clarification_questions,
    )
    null_ratio = total_null_cells / max(row_count * max(column_count, 1), 1)
    quality_score = round(
        max(
            0.0,
            1.0
            - ((duplicate_row_count / max(row_count, 1)) * 0.35 + null_ratio * 0.22)
            - sum(0.12 if issue.severity == "error" else 0.05 if issue.severity == "warning" else 0.02 for issue in quality_findings),
        ),
        2,
    )

    shape_hypotheses = ShapeHypotheses(
        grain_guess=grain_hypotheses[0].label.replace("one ", "").replace(" ", "-") if grain_hypotheses else "row-per-record",
        entity_guess=resolved_entity,
        candidate_primary_key=candidate_keys[0] if candidate_keys else None,
        candidate_composite_key=[],
        time_series_readiness="supported" if candidate_time_fields and candidate_measures else "limited",
        report_suitability=report_suitability,
    )
    confidence_summary = _confidence_summary(
        profile_fields,
        shape_hypotheses,
        domain_hypotheses,
        readiness,
        extract_family=extract_family,
        row_meaning=row_meaning,
    )

    available_sheets = [
        WorkbookSheetOption(
            name=sheet.name,
            row_count=sheet.row_count,
            column_count=sheet.column_count,
            role=sheet.role if sheet.role in {"data", "supporting", "metadata", "other"} else "other",
            score=sheet.score,
            recommended=sheet.name == (workbook_context.suggested_data_sheet if workbook_context else None),
            reasons=sheet.reasons,
        )
        for sheet in (workbook_context.available_sheets if workbook_context else [])
    ]
    ingestion_audit = IngestionAudit(
        file_type=loaded_dataset.file_type,
        selected_sheet=loaded_dataset.selected_sheet,
        suggested_data_sheet=workbook_context.suggested_data_sheet if workbook_context else None,
        supporting_sheets=workbook_context.supporting_sheets if workbook_context else [],
        sheet_selection_confidence=(workbook_context.selection_confidence if workbook_context else "medium"),  # type: ignore[arg-type]
        available_sheets=available_sheets,
        header_confidence="low" if unnamed_columns or duplicate_columns else "high",
        parse_warnings=loaded_dataset.parse_warnings,
        unnamed_columns=unnamed_columns,
        duplicate_columns=duplicate_columns,
        detected_table_shape=(
            "workbook_with_supporting_context"
            if workbook_context and workbook_context.supporting_sheets
            else "single_table_workbook"
            if workbook_context
            else "malformed_tabular"
            if unnamed_columns or duplicate_columns
            else "single_table"
        ),
        row_count=row_count,
        column_count=column_count,
    )

    top_opportunities = [
        item
        for item in [
            "Supporting sheets were used to improve confidence." if workbook_context and workbook_context.supporting_sheets else None,
            (
                f"Semantic pack grounded {semantic_pack_match_count} fields across {len(semantic_pack_object_names)} semantic objects."
                if semantic_pack_match_count
                else None
            ),
            "Encounter-level structure looks stable enough for repair planning." if row_meaning == "one row per encounter" else None,
            "Trend-ready structure detected." if candidate_time_fields and candidate_measures else None,
            "Comparison-ready dimensions detected." if candidate_measures and candidate_dimensions else None,
            "Operational monitoring view looks feasible." if has_status_dimension else None,
        ]
        if item
    ]
    dataset_summary = DatasetSummary(
        candidate_measures=candidate_measures,
        candidate_dimensions=candidate_dimensions,
        candidate_time_fields=candidate_time_fields,
        candidate_keys=candidate_keys,
        duplicate_burden=DuplicateBurden(
            duplicate_row_count=duplicate_row_count,
            duplicate_row_ratio=round(duplicate_row_count / max(row_count, 1), 4),
        ),
        null_burden=NullBurden(
            null_cell_count=total_null_cells,
            total_cell_count=row_count * column_count,
            null_cell_ratio=round(null_ratio, 4),
        ),
        time_coverage_note=time_coverage_note,
        report_archetype_hints=report_hints,
        top_opportunities=top_opportunities,
    )

    protected_fields = [semantic.field_name for semantic in field_semantics if semantic.protected]
    operator_brief = [
        (
            f"Analyzed the upload with the {effective_domain} lens and resolved it to {resolved_domain.replace('_', ' ')}."
            if effective_domain != "auto"
            else f"Auto-detect resolved this upload to {resolved_domain.replace('_', ' ')}."
        ),
        f"This looks like {extract_family.replace('_', ' ')} with {row_meaning}.",
        domain_resolution_summary,
        f"Selected data sheet: {loaded_dataset.selected_sheet or 'not applicable'}.",
        "Supporting sheets were used to improve confidence." if workbook_context and workbook_context.supporting_sheets else "No supporting sheets were needed for this profile.",
        (
            f"Semantic pack grounded {semantic_pack_match_count} fields across {len(semantic_pack_object_names)} semantic objects."
            if semantic_pack_match_count
            else "No semantic pack grounding was applied."
        ),
        f"Protected fields: {', '.join(protected_fields[:6])}." if protected_fields else "No protected fields were identified at profiling time.",
    ]

    return DatasetProfile(
        session_id=session_id,
        dataset_name=loaded_dataset.name,
        preferred_domain=effective_domain,  # type: ignore[arg-type]
        resolved_domain=resolved_domain,
        resolved_entity=resolved_entity,
        domain_resolution_summary=domain_resolution_summary,
        domain_resolution_confidence=domain_resolution_confidence,  # type: ignore[arg-type]
        domain_resolution_reasons=domain_resolution_reasons,
        auto_lens_applied=auto_lens_applied,
        row_count=row_count,
        column_count=column_count,
        duplicate_row_count=duplicate_row_count,
        quality_score=quality_score,
        grain_guess=shape_hypotheses.grain_guess,
        extract_family=extract_family,
        row_meaning=row_meaning,
        candidate_measures=candidate_measures,
        candidate_dimensions=candidate_dimensions,
        candidate_time_fields=candidate_time_fields,
        domain_hypothesis_labels=[item.label for item in domain_hypotheses],
        fields=profile_fields,
        issues=quality_findings,
        ingestion_audit=ingestion_audit,
        dataset_summary=dataset_summary,
        field_profiles=profile_fields,
        quality_findings=quality_findings,
        shape_hypotheses=shape_hypotheses,
        domain_hypotheses=domain_hypotheses,
        extract_family_candidates=extract_family_candidates,
        grain_hypotheses_ranked=grain_hypotheses,
        field_semantics=field_semantics,
        protected_fields=protected_fields,
        repair_handoff=repair_handoff,
        readiness_decision=readiness,
        confidence_summary=confidence_summary,
        clarification_needed=bool(clarification_questions),
        clarification_questions=clarification_questions,
        operator_brief=operator_brief,
    )
