from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
import re
from typing import Iterable

import pandas as pd
import polars as pl

from app.models.contracts import (
    DataQualityRepairPlan,
    DatasetProfile,
    ModelingStatus,
    ReadinessDecision,
    RepairAction,
    RepairActionDecision,
    RepairDecision,
    RepairExecutionReceipt,
    RepairExecutionReceiptEntry,
    RepairOperatorOutcome,
    RepairStrategyTheme,
    ResidualRiskItem,
    ResidualRiskSummary,
    SchemaDiffEntry,
    TransformationLogEntry,
    ValueMapping,
    WorkingFieldSummary,
    WorkingLayerSummary,
    WorkingLayerPreview,
    WorkingLayerPreviewFilter,
    WorkingLayerPreviewRow,
)
from app.services.profiling import PAYER_SYNONYMS
from app.services.repair_strategist import (
    RepairStrategistCandidateAction,
    RepairStrategistCandidateGroup,
    RepairStrategistRequest,
    RepairStrategistResult,
    create_repair_strategist_provider,
)


INVALID_TOKENS = {"", "n/a", "na", "null", "none", "unknown", "unk", "?", "-", "--"}
CODE_TOKENS = {"icd", "cpt", "hcpcs", "loinc", "ndc", "rxnorm", "drg", "npi"}
IDENTIFIER_TOKENS = {"mrn", "member_id", "encounter", "visit", "claim", "order", "provider_id", "patient_id"}

ACTION_CATEGORY_MAP = {
    "trim_whitespace": "structural_cleanup",
    "normalize_blank_to_null": "structural_cleanup",
    "numeric_currency_coercion": "amount_normalization",
    "numeric_coercion_review": "amount_normalization",
    "parse_datetime": "date_normalization",
    "parse_date_period": "date_normalization",
    "normalize_category_case": "category_normalization",
    "canonicalize_payer_value": "category_normalization",
    "canonicalize_state_code": "category_normalization",
    "canonicalize_sex_code": "category_normalization",
    "boolean_standardization": "flag_standardization",
    "exclude_unusable_field": "field_exclusion",
    "constant_field_exclusion": "field_exclusion",
    "text_field_annotation": "annotation_only",
}

ACTION_IMPACT_MAP = {
    "trim_whitespace": "Collapses noisy labels so the working layer can group categories consistently.",
    "normalize_blank_to_null": "Turns blank placeholders into explicit nulls so missingness is measurable downstream.",
    "numeric_currency_coercion": "Makes currency and amount fields usable for deterministic calculations.",
    "numeric_coercion_review": "Attempts numeric coercion while keeping review pressure on ambiguous values.",
    "parse_datetime": "Makes time-based grouping and trend analysis reliable in later modules.",
    "parse_date_period": "Aligns period fields so time-grain logic can reason over them consistently.",
    "normalize_category_case": "Normalizes case and surrounding whitespace without merging ambiguous category meanings.",
    "canonicalize_payer_value": "Collapses exact payer aliases into deterministic canonical labels for grouping and reporting.",
    "canonicalize_state_code": "Normalizes valid U.S. state values into uppercase two-letter codes without guessing ambiguous geography.",
    "canonicalize_sex_code": "Maps exact sex-at-birth variants to M, F, or U while preserving ambiguous values for review.",
    "boolean_standardization": "Creates a consistent flag representation for KPI and filter logic.",
    "missing_value_strategy": "Classifies sparse fields for reporting, modeling, or exclusion without inventing missing values.",
    "exclude_unusable_field": "Keeps unstable fields out of the modeled working layer.",
    "constant_field_exclusion": "Drops fields that carry no analytical variance into later modules.",
    "text_field_annotation": "Preserves free text as reference context without forcing it into structured logic.",
}

ACTION_KIND_PRIORITY = {
    "parse_datetime": 0,
    "parse_date_period": 1,
    "numeric_currency_coercion": 2,
    "numeric_coercion_review": 3,
    "boolean_standardization": 4,
    "normalize_blank_to_null": 5,
    "normalize_category_case": 6,
    "canonicalize_payer_value": 7,
    "canonicalize_state_code": 8,
    "canonicalize_sex_code": 9,
    "trim_whitespace": 10,
    "text_field_annotation": 11,
    "exclude_unusable_field": 12,
    "constant_field_exclusion": 13,
}

STRATEGY_GROUP_TITLES = {
    "structural_cleanup": "Structural Cleanup",
    "date_normalization": "Date Normalization",
    "amount_normalization": "Numeric Review",
    "category_normalization": "Category Normalization",
    "flag_standardization": "Flag Standardization",
    "field_normalization": "Field usability decisions",
    "field_exclusion": "Field Exclusion",
    "annotation_only": "Reference Text",
}

STRATEGY_GROUP_SUMMARIES = {
    "structural_cleanup": "Whitespace and blank-to-null cleanup for stable working-layer fields.",
    "date_normalization": "Datetime parsing candidates that improve encounter timelines and downstream trends.",
    "amount_normalization": "Numeric coercion and amount cleanup candidates for measurable fields.",
    "category_normalization": "Category cleanup candidates that handle case drift and exact deterministic canonicalization.",
    "flag_standardization": "Flag cleanup candidates for boolean and status-like fields.",
    "field_normalization": "Sparse or ambiguous fields that need an explicit usability decision before downstream modeling.",
    "field_exclusion": "Fields that may need to stay out of the working layer.",
    "annotation_only": "Free-text reference fields that stay descriptive rather than fully normalized.",
}

MAX_STRATEGIST_SAFE_ACTIONS = 12
MAX_STRATEGIST_REVIEW_ACTIONS = 12
MAX_STRATEGIST_ACTIONS = 28
WORKING_LAYER_PREVIEW_VISIBLE_COLUMNS = 12
WORKING_LAYER_PREVIEW_SAMPLE_ROWS = 100
WORKING_LAYER_PREVIEW_CHANGED_ROWS = 60

US_STATE_NAME_TO_CODE = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}
US_STATE_CODES = set(US_STATE_NAME_TO_CODE.values())
PAYER_CANONICALIZATION_MAP = {
    re.sub(r"\s+", " ", key.strip().lower()): value
    for key, value in {
        **PAYER_SYNONYMS,
        "united": "UnitedHealthcare",
        "kaiser": "Kaiser Permanente",
        "kaiser permanente": "Kaiser Permanente",
    }.items()
}
SEX_CODE_CANONICALIZATION_MAP = {
    "m": "M",
    "male": "M",
    "f": "F",
    "female": "F",
    "u": "U",
    "unknown": "U",
    "undifferentiated": "U",
    "undisclosed": "U",
    "unk": "U",
}


@dataclass
class RepairResultBundle:
    cleaned_frame: pl.DataFrame
    transformation_log: list[TransformationLogEntry]
    excluded_fields: list[str]
    execution_receipt: RepairExecutionReceipt
    working_layer_summary: WorkingLayerSummary
    working_layer_preview: WorkingLayerPreview
    residual_risk_summary: ResidualRiskSummary
    modeling_readiness: ReadinessDecision


@dataclass
class RepairStrategySlate:
    selected_actions: list[RepairAction]
    compact_candidates: list[RepairStrategistCandidateAction]
    candidate_groups: list[RepairStrategistCandidateGroup]
    omitted_action_ids: list[str]
    omitted_safe_action_ids: list[str]
    omitted_review_action_ids: list[str]
    preblocked_action_ids: list[str]


@dataclass
class NormalizedRepairDecisions:
    operator_outcomes: dict[str, RepairOperatorOutcome]
    modeling_statuses: dict[str, ModelingStatus]
    approved_action_ids: list[str]
    deferred_action_ids: list[str]


def _parse_date_like(value: object):
    if value is None:
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    dayfirst = bool(re.match(r"^\d{2}-\d{2}-\d{4}$", rendered) and int(rendered.split("-")[0]) > 12)
    parsed = pd.to_datetime(rendered, errors="coerce", dayfirst=dayfirst)
    if pd.isna(parsed):
        parsed = pd.to_datetime(rendered, errors="coerce", dayfirst=not dayfirst)
    return None if pd.isna(parsed) else parsed


def _normalize_lookup_key(value: object) -> str:
    if value is None:
        return ""
    rendered = str(value).strip().lower()
    if not rendered:
        return ""
    rendered = re.sub(r"[^a-z0-9]+", " ", rendered)
    return re.sub(r"\s+", " ", rendered).strip()


def _serialize_preview_value(value: object) -> object:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def _canonicalize_payer_value(value: object) -> object:
    if value is None:
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    key = _normalize_lookup_key(rendered)
    return PAYER_CANONICALIZATION_MAP.get(key, rendered)


def _canonicalize_state_code(value: object) -> object:
    if value is None:
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    compact = re.sub(r"[^A-Za-z]", "", rendered).upper()
    if len(compact) == 2 and compact in US_STATE_CODES:
        return compact
    normalized = _normalize_lookup_key(rendered)
    return US_STATE_NAME_TO_CODE.get(normalized, rendered)


def _canonicalize_sex_code(value: object) -> object:
    if value is None:
        return None
    rendered = str(value).strip()
    if not rendered:
        return None
    key = _normalize_lookup_key(rendered)
    return SEX_CODE_CANONICALIZATION_MAP.get(key, rendered)


def _render_value(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _trimmed(value: object) -> str:
    return str(value).strip() if value is not None else ""


def _example_values(values: list[object], *, limit: int = 4, changed_mask: list[bool] | None = None) -> list[str]:
    examples: list[str] = []
    for index, value in enumerate(values):
        if changed_mask is not None and not changed_mask[index]:
            continue
        rendered = _render_value(value)
        if not rendered:
            continue
        if rendered not in examples:
            examples.append(rendered)
        if len(examples) >= limit:
            break
    if examples or changed_mask is not None:
        return examples

    for value in values:
        rendered = _render_value(value)
        if not rendered:
            continue
        if rendered not in examples:
            examples.append(rendered)
        if len(examples) >= limit:
            break
    return examples


def _parse_numeric(value: object) -> float | None:
    rendered = _trimmed(value)
    if rendered.lower() in INVALID_TOKENS:
        return None
    cleaned = rendered.replace("$", "").replace(",", "").replace("%", "")
    cleaned = re.sub(r"^\((.*)\)$", r"-\1", cleaned)
    try:
        return float(cleaned)
    except ValueError:
        return None


def _parse_bool(value: object) -> str | None:
    rendered = _trimmed(value).lower()
    lookup = {
        "true": "Yes",
        "false": "No",
        "yes": "Yes",
        "no": "No",
        "y": "Yes",
        "n": "No",
        "1": "Yes",
        "0": "No",
    }
    return lookup.get(rendered)


def _parse_success(values: list[object], kind: str) -> float | None:
    cleaned = [value for value in values if _trimmed(value)]
    if not cleaned:
        return None
    if kind in {"numeric_currency_coercion", "numeric_coercion_review"}:
        parsed = sum(1 for value in cleaned if _parse_numeric(value) is not None)
    elif kind in {"parse_datetime", "parse_date_period"}:
        parsed = sum(1 for value in cleaned if _parse_date_like(value) is not None)
    elif kind == "boolean_standardization":
        parsed = sum(1 for value in cleaned if _parse_bool(value) is not None)
    else:
        return None
    return round(parsed / len(cleaned), 4)


def _residual_invalid(values: list[object], kind: str) -> int | None:
    cleaned = [value for value in values if _trimmed(value)]
    if not cleaned:
        return 0 if kind in {"numeric_currency_coercion", "numeric_coercion_review", "parse_datetime", "parse_date_period", "boolean_standardization"} else None
    if kind in {"numeric_currency_coercion", "numeric_coercion_review"}:
        return sum(1 for value in cleaned if _parse_numeric(value) is None)
    if kind in {"parse_datetime", "parse_date_period"}:
        return sum(1 for value in cleaned if _parse_date_like(value) is None)
    if kind == "boolean_standardization":
        return sum(1 for value in cleaned if _parse_bool(value) is None)
    return None


def _mapping_summary(before_values: list[object], after_values: list[object], changed_mask: list[bool]) -> list[ValueMapping]:
    counter: Counter[tuple[str, str]] = Counter()
    for before, after, changed in zip(before_values, after_values, changed_mask, strict=False):
        if not changed:
            continue
        counter[(_render_value(before), _render_value(after))] += 1
    return [
        ValueMapping(from_value=before, to_value=after, count=count)
        for (before, after), count in counter.most_common(5)
    ]


def _protected_fields(profile: DatasetProfile) -> set[str]:
    protected: set[str] = set()
    for field in profile.field_profiles or profile.fields:
        lowered = field.normalized_name.lower()
        if field.semantic_role == "identifier":
            protected.add(field.name)
            continue
        if any(token in lowered for token in CODE_TOKENS | IDENTIFIER_TOKENS):
            protected.add(field.name)
    return protected


def _normalize_action_decisions(
    repair_plan: DataQualityRepairPlan,
    action_decisions: Iterable[RepairActionDecision | str],
) -> NormalizedRepairDecisions:
    action_lookup = {action.action_id: action for action in repair_plan.actions}
    operator_outcomes: dict[str, RepairOperatorOutcome] = {}
    modeling_statuses: dict[str, ModelingStatus] = {}
    duplicates: set[str] = set()
    legacy_string_mode = True

    for item in action_decisions:
        action_id = item if isinstance(item, str) else item.action_id
        if not isinstance(item, str):
            legacy_string_mode = False
        if action_id not in action_lookup:
            raise ValueError(f"Unknown repair action decision: {action_id}")
        if action_id in operator_outcomes or action_id in modeling_statuses:
            duplicates.add(action_id)
            continue
        action = action_lookup[action_id]
        if isinstance(item, str):
            if action.decision_mode == "modeling_status":
                operator_outcomes[action_id] = action.recommended_modeling_status or "restricted"
                modeling_statuses[action_id] = action.recommended_modeling_status or "restricted"
            else:
                operator_outcomes[action_id] = "apply"
            continue
        if action.decision_mode == "modeling_status":
            if item.modeling_status is None:
                raise ValueError(f"Repair action '{action_id}' requires a modeling status decision.")
            operator_outcomes[action_id] = item.modeling_status
            modeling_statuses[action_id] = item.modeling_status
            continue
        operator_outcomes[action_id] = item.decision or "apply"

    if duplicates:
        duplicate_ids = ", ".join(sorted(duplicates))
        raise ValueError(f"Duplicate repair decisions were submitted for: {duplicate_ids}")

    unresolved_review_actions = [
        action.action_id
        for action in repair_plan.actions
        if action.requires_review and action.action_id not in operator_outcomes
    ]
    if unresolved_review_actions:
        if legacy_string_mode:
            for action_id in unresolved_review_actions:
                action = action_lookup[action_id]
                if action.decision_mode == "modeling_status":
                    operator_outcomes[action_id] = action.recommended_modeling_status or "restricted"
                    modeling_statuses[action_id] = action.recommended_modeling_status or "restricted"
                else:
                    operator_outcomes[action_id] = "defer"
        else:
            unresolved = ", ".join(unresolved_review_actions[:5])
            unresolved_copy = "explicit modeling-status" if any(
                action_lookup[action_id].decision_mode == "modeling_status" for action_id in unresolved_review_actions
            ) else "explicit apply-or-defer"
            raise ValueError(
                f"Review-required repairs need an {unresolved_copy} decision before building the working layer: {unresolved}"
            )

    if not legacy_string_mode:
        for action in repair_plan.actions:
            if action.decision_mode == "modeling_status":
                continue
            operator_outcomes.setdefault(action.action_id, "apply")

    approved_action_ids = [
        action.action_id
        for action in repair_plan.actions
        if operator_outcomes.get(action.action_id) != "defer"
    ]
    defer_ids = [action.action_id for action in repair_plan.actions if operator_outcomes.get(action.action_id) == "defer"]
    if not approved_action_ids:
        raise ValueError("Select at least one repair to apply before building the working layer.")
    return NormalizedRepairDecisions(
        operator_outcomes=operator_outcomes,
        modeling_statuses=modeling_statuses,
        approved_action_ids=approved_action_ids,
        deferred_action_ids=defer_ids,
    )


def _row_values_for_preview(dataframe: pl.DataFrame, row_index: int) -> dict[str, object]:
    values = dataframe.row(row_index, named=True)
    return {column: _serialize_preview_value(values.get(column)) for column in dataframe.columns}


def _build_working_layer_preview(
    session_id: str,
    cleaned_frame: pl.DataFrame,
    receipt_entries: list[RepairExecutionReceiptEntry],
    row_action_map: dict[int, set[str]],
    row_field_map: dict[int, set[str]],
) -> WorkingLayerPreview:
    prioritized_columns: list[str] = []
    for entry in receipt_entries:
        if entry.status == "applied" and entry.field_name and entry.field_name in cleaned_frame.columns:
            if entry.field_name not in prioritized_columns:
                prioritized_columns.append(entry.field_name)
    for column in cleaned_frame.columns:
        if column not in prioritized_columns:
            prioritized_columns.append(column)
    visible_columns = prioritized_columns[:WORKING_LAYER_PREVIEW_VISIBLE_COLUMNS]

    changed_row_indices = sorted(row_action_map.keys())
    changed_row_limit = min(WORKING_LAYER_PREVIEW_CHANGED_ROWS, WORKING_LAYER_PREVIEW_SAMPLE_ROWS)
    sampled_changed_rows = changed_row_indices[:changed_row_limit]
    remaining_slots = max(WORKING_LAYER_PREVIEW_SAMPLE_ROWS - len(sampled_changed_rows), 0)
    unchanged_rows = [
        row_index for row_index in range(cleaned_frame.height) if row_index not in row_action_map
    ][:remaining_slots]
    sampled_row_indices = [*sampled_changed_rows, *unchanged_rows]

    rows = [
        WorkingLayerPreviewRow(
            row_index=row_index,
            changed=row_index in row_action_map,
            changed_fields=sorted(row_field_map.get(row_index, set())),
            action_ids=sorted(row_action_map.get(row_index, set())),
            values=_row_values_for_preview(cleaned_frame, row_index),
        )
        for row_index in sampled_row_indices
    ]

    action_counts: Counter[str] = Counter()
    field_counts: Counter[str] = Counter()
    for row_index, action_ids in row_action_map.items():
        for action_id in action_ids:
            action_counts[action_id] += 1
        for field_name in row_field_map.get(row_index, set()):
            field_counts[field_name] += 1

    action_labels = {entry.action_id: entry.description for entry in receipt_entries}
    action_filters = [
        WorkingLayerPreviewFilter(key=action_id, label=action_labels.get(action_id, action_id), count=count)
        for action_id, count in action_counts.most_common()
    ]
    field_filters = [
        WorkingLayerPreviewFilter(key=field_name, label=field_name, count=count)
        for field_name, count in field_counts.most_common()
    ]
    deferred_entries = [entry for entry in receipt_entries if entry.status == "deferred"]

    return WorkingLayerPreview(
        session_id=session_id,
        row_count=cleaned_frame.height,
        changed_row_count=len(changed_row_indices),
        sample_size=len(rows),
        truncated=cleaned_frame.height > len(rows),
        null_export_behavior="blank_csv",
        sample_strategy="Changed rows are sampled first, followed by unchanged context rows.",
        mode="all",
        active_action_id=None,
        active_field_name=None,
        empty_reason=None,
        visible_columns=visible_columns,
        rows=rows,
        action_filters=action_filters,
        field_filters=field_filters,
        deferred_action_ids=[entry.action_id for entry in deferred_entries],
        deferred_summary=[
            f"Deferred for review: {entry.description}"
            for entry in deferred_entries[:4]
        ],
    )


def _final_type_for_values(values: list[object]) -> str:
    sample = [value for value in values if value is not None]
    if not sample:
        return "unknown"
    first = sample[0]
    if isinstance(first, (int, float)):
        return "number"
    if isinstance(first, date):
        return "date"
    return "string"


def _category_for_action(kind: str) -> str:
    return ACTION_CATEGORY_MAP.get(kind, "field_normalization")


def _impact_for_action(kind: str) -> str:
    return ACTION_IMPACT_MAP.get(kind, "Improves the working layer for downstream semantic modeling.")


def _resolution_label(
    action: RepairAction,
    operator_decision: RepairOperatorOutcome,
    modeling_status: ModelingStatus | None = None,
) -> str:
    if action.decision_mode == "modeling_status":
        return {
            "safe": "Modeling allowed",
            "restricted": "Restricted from modeling",
            "excluded": "Excluded from working layer",
        }.get(modeling_status or operator_decision, "Modeling decision recorded")
    if operator_decision == "defer":
        return "Deferred"
    return "Applied"


def _transform_values(values: list[object], kind: str) -> list[object]:
    if kind == "trim_whitespace":
        return [None if value is None else str(value).strip() for value in values]
    if kind == "normalize_blank_to_null":
        normalized: list[object] = []
        for value in values:
            if value is None:
                normalized.append(None)
                continue
            stripped = str(value).strip()
            normalized.append(None if stripped == "" else value)
        return normalized
    if kind in {"numeric_currency_coercion", "numeric_coercion_review"}:
        return [_parse_numeric(value) for value in values]
    if kind in {"parse_datetime", "parse_date_period"}:
        return [parsed.date() if (parsed := _parse_date_like(value)) is not None else None for value in values]
    if kind == "normalize_category_case":
        return [None if value is None else str(value).strip().title() for value in values]
    if kind == "canonicalize_payer_value":
        return [_canonicalize_payer_value(value) for value in values]
    if kind == "canonicalize_state_code":
        return [_canonicalize_state_code(value) for value in values]
    if kind == "canonicalize_sex_code":
        return [_canonicalize_sex_code(value) for value in values]
    if kind == "boolean_standardization":
        normalized = []
        for value in values:
            if value is None:
                normalized.append(None)
                continue
            normalized.append(_parse_bool(value) or str(value).strip())
        return normalized
    if kind == "text_field_annotation":
        return list(values)
    return list(values)


def _build_preview_metrics(values: list[object], kind: str) -> dict[str, object]:
    transformed = _transform_values(values, kind)
    changed_mask = [_render_value(before) != _render_value(after) for before, after in zip(values, transformed, strict=False)]
    rows_changed = sum(1 for changed in changed_mask if changed)
    return {
        "preview_before_examples": _example_values(values, changed_mask=changed_mask),
        "preview_after_examples": _example_values(transformed, changed_mask=changed_mask),
        "preview_rows_affected": rows_changed,
        "preview_rows_unchanged": max(len(values) - rows_changed, 0),
        "preview_mapping_summary": _mapping_summary(values, transformed, changed_mask),
        "preview_parse_success_before": _parse_success(values, kind),
        "preview_parse_success_after": _parse_success(transformed, kind),
        "residual_invalid_estimate": _residual_invalid(transformed, kind),
    }


def _enrich_action(action: RepairAction, dataframe: pl.DataFrame, profile: DatasetProfile) -> RepairAction:
    updates = {
        "category": _category_for_action(action.kind),
        "downstream_impact": _impact_for_action(action.kind),
        "family_context": profile.domain_hypothesis_labels[0] if profile.domain_hypothesis_labels else profile.dataset_name,
    }
    field = action.target_field
    if field and field in dataframe.columns and action.kind not in {"exclude_unusable_field", "constant_field_exclusion"}:
        updates.update(_build_preview_metrics(dataframe.get_column(field).to_list(), action.kind))
    elif field and field in dataframe.columns:
        values = dataframe.get_column(field).to_list()
        updates.update(
            {
                "preview_before_examples": _example_values(values),
                "preview_after_examples": ["Field excluded from working layer"],
                "preview_rows_affected": dataframe.height,
                "preview_rows_unchanged": 0,
                "preview_mapping_summary": [],
                "preview_parse_success_before": None,
                "preview_parse_success_after": None,
                "residual_invalid_estimate": None,
            }
        )
    return action.model_copy(update=updates)


def _is_no_op_cleanup_action(action: RepairAction) -> bool:
    if action.kind not in {"trim_whitespace"}:
        return False
    if action.preview_rows_affected:
        return False
    if action.preview_mapping_summary:
        return False
    if _parse_gain(action) > 0:
        return False
    return True


def _prune_redundant_no_op_actions(actions: list[RepairAction]) -> list[RepairAction]:
    kept_actions: list[RepairAction] = []
    kept_no_op_kinds: set[str] = set()
    for action in actions:
        if not _is_no_op_cleanup_action(action):
            kept_actions.append(action)
            continue
        if action.kind in kept_no_op_kinds:
            continue
        kept_no_op_kinds.add(action.kind)
        kept_actions.append(action)
    return kept_actions


def _confidence_rank(confidence: str) -> int:
    return {"high": 0, "medium": 1, "low": 2}.get(confidence, 3)


def _parse_gain(action: RepairAction) -> float:
    before = action.preview_parse_success_before
    after = action.preview_parse_success_after
    if before is None or after is None:
        return 0.0
    return round(max(after - before, 0.0), 4)


def _action_priority_key(action: RepairAction) -> tuple[object, ...]:
    return (
        _confidence_rank(action.confidence),
        0 if not action.requires_review else 1,
        ACTION_KIND_PRIORITY.get(action.kind, 99),
        -_parse_gain(action),
        -(action.preview_rows_affected or 0),
        0 if action.preview_mapping_summary else 1,
        action.target_field or "",
        action.action_id,
    )


def _preview_summary_for_strategy(action: RepairAction) -> str:
    fragments: list[str] = []
    if action.preview_rows_affected:
        fragments.append(f"{action.preview_rows_affected} rows affected")
    if action.preview_parse_success_before is not None and action.preview_parse_success_after is not None:
        before_pct = round(action.preview_parse_success_before * 100, 1)
        after_pct = round(action.preview_parse_success_after * 100, 1)
        fragments.append(f"parse {before_pct}% -> {after_pct}%")
    elif action.preview_mapping_summary:
        top_mapping = action.preview_mapping_summary[0]
        fragments.append(
            f"{top_mapping.from_value} -> {top_mapping.to_value} x{top_mapping.count}"
        )
    if action.residual_invalid_estimate is not None:
        fragments.append(f"residual invalid {action.residual_invalid_estimate}")
    if not fragments and action.downstream_impact:
        fragments.append(action.downstream_impact)
    if not fragments:
        fragments.append(action.description)
    return "; ".join(fragments[:2])


def _theme_title_for_category(category: str) -> str:
    return STRATEGY_GROUP_TITLES.get(category, category.replace("_", " ").title())


def _theme_summary_for_category(category: str, action_count: int) -> str:
    summary = STRATEGY_GROUP_SUMMARIES.get(category, "Ranked repair candidates for this action family.")
    return f"{summary} ({action_count} action(s))."


def _select_representative_actions(actions: list[RepairAction], limit: int) -> list[RepairAction]:
    if limit <= 0:
        return []
    ranked = sorted(actions, key=_action_priority_key)
    selected: list[RepairAction] = []
    selected_ids: set[str] = set()
    seen_fields: set[str] = set()

    for action in ranked:
        field_key = action.target_field or f"__{action.category}"
        if field_key in seen_fields:
            continue
        selected.append(action)
        selected_ids.add(action.action_id)
        seen_fields.add(field_key)
        if len(selected) >= limit:
            return selected

    for action in ranked:
        if action.action_id in selected_ids:
            continue
        selected.append(action)
        if len(selected) >= limit:
            break
    return selected


def _build_candidate_groups(actions: list[RepairAction]) -> list[RepairStrategistCandidateGroup]:
    grouped: dict[str, list[str]] = {}
    for action in actions:
        grouped.setdefault(action.category, []).append(action.action_id)
    return [
        RepairStrategistCandidateGroup(
            title=_theme_title_for_category(category),
            summary=_theme_summary_for_category(category, len(action_ids)),
            action_ids=action_ids,
        )
        for category, action_ids in grouped.items()
    ]


def _compact_candidate_from_action(
    action: RepairAction,
    *,
    ordinal: int,
    protected: bool,
) -> RepairStrategistCandidateAction:
    return RepairStrategistCandidateAction(
        ordinal=ordinal,
        action_id=action.action_id,
        target_field=action.target_field,
        kind=action.kind,
        category=action.category,
        confidence=action.confidence,
        requires_review=action.requires_review,
        protected=protected,
        preview_summary=_preview_summary_for_strategy(action),
        downstream_impact=action.downstream_impact,
        family_context=action.family_context,
        group_key=action.category,
        priority_rank=ordinal,
    )


def _build_strategy_slate(profile: DatasetProfile, actions: list[RepairAction]) -> RepairStrategySlate:
    preblocked_action_ids = _dedupe_preserving_order(sorted(_blocked_action_ids(profile, actions)))
    preblocked_set = set(preblocked_action_ids)
    eligible_actions = [action for action in actions if action.action_id not in preblocked_set]
    safe_actions = [action for action in eligible_actions if not action.requires_review]
    review_actions = [action for action in eligible_actions if action.requires_review]

    selected_actions: list[RepairAction] = []
    selected_ids: set[str] = set()

    for action in _select_representative_actions(safe_actions, MAX_STRATEGIST_SAFE_ACTIONS):
        if action.action_id in selected_ids:
            continue
        selected_actions.append(action)
        selected_ids.add(action.action_id)

    for action in _select_representative_actions(review_actions, MAX_STRATEGIST_REVIEW_ACTIONS):
        if action.action_id in selected_ids:
            continue
        selected_actions.append(action)
        selected_ids.add(action.action_id)

    if len(selected_actions) < MAX_STRATEGIST_ACTIONS:
        for action in sorted(eligible_actions, key=_action_priority_key):
            if action.action_id in selected_ids:
                continue
            selected_actions.append(action)
            selected_ids.add(action.action_id)
            if len(selected_actions) >= MAX_STRATEGIST_ACTIONS:
                break

    selected_actions = sorted(selected_actions, key=_action_priority_key)
    omitted_safe_action_ids = [
        action.action_id for action in safe_actions if action.action_id not in selected_ids
    ]
    omitted_review_action_ids = [
        action.action_id for action in review_actions if action.action_id not in selected_ids
    ]
    omitted_action_ids = omitted_safe_action_ids + omitted_review_action_ids
    compact_candidates = [
        _compact_candidate_from_action(
            action,
            ordinal=index,
            protected=action.action_id in preblocked_set,
        )
        for index, action in enumerate(selected_actions, start=1)
    ]
    return RepairStrategySlate(
        selected_actions=selected_actions,
        compact_candidates=compact_candidates,
        candidate_groups=_build_candidate_groups(selected_actions),
        omitted_action_ids=omitted_action_ids,
        omitted_safe_action_ids=omitted_safe_action_ids,
        omitted_review_action_ids=omitted_review_action_ids,
        preblocked_action_ids=preblocked_action_ids,
    )


def _build_strategy_request(
    profile: DatasetProfile,
    actions: list[RepairAction],
    slate: RepairStrategySlate | None = None,
) -> RepairStrategistRequest:
    slate = slate or _build_strategy_slate(profile, actions)
    return RepairStrategistRequest(
        session_id=profile.session_id,
        dataset_name=profile.dataset_name,
        preferred_domain=profile.preferred_domain,
        extract_family=profile.extract_family,
        row_meaning=profile.row_meaning,
        selected_sheet=profile.ingestion_audit.selected_sheet,
        supporting_sheets=profile.ingestion_audit.supporting_sheets,
        protected_fields=profile.protected_fields,
        blocked_items=profile.repair_handoff.blocked_items[:8],
        ambiguous_items=profile.repair_handoff.ambiguous_items[:6],
        analyze_summary=[
            *profile.operator_brief[:4],
            *profile.confidence_summary.observed_facts[:2],
            *profile.confidence_summary.inferred_hypotheses[:2],
        ][:8],
        omitted_action_count=len(slate.omitted_action_ids),
        omitted_safe_action_count=len(slate.omitted_safe_action_ids),
        omitted_review_action_count=len(slate.omitted_review_action_ids),
        preblocked_action_count=len(slate.preblocked_action_ids),
        allowed_action_ids=[action.action_id for action in slate.selected_actions],
        candidate_groups=slate.candidate_groups,
        candidate_actions=slate.compact_candidates,
    )


def _all_strategy_ids(strategy: RepairStrategistResult) -> set[str]:
    return {
        *strategy.recommended_action_ids,
        *strategy.review_required_action_ids,
        *strategy.blocked_action_ids,
    }


def _dedupe_preserving_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _blocked_action_ids(profile: DatasetProfile, actions: list[RepairAction]) -> set[str]:
    blocked_fields = set(profile.protected_fields)
    blocked_notes = [item.lower() for item in profile.repair_handoff.blocked_items]
    blocked_ids: set[str] = set()
    for action in actions:
        if action.target_field and action.target_field in blocked_fields:
            blocked_ids.add(action.action_id)
            continue
        haystacks = [
            action.action_id.lower(),
            action.kind.lower(),
            action.description.lower(),
            (action.target_field or "").lower(),
        ]
        if any(note and any(note in hay for hay in haystacks) for note in blocked_notes):
            blocked_ids.add(action.action_id)
    return blocked_ids


def _sanitize_strategy_result(
    profile: DatasetProfile,
    actions: list[RepairAction],
    strategy: RepairStrategistResult,
) -> RepairStrategistResult:
    candidate_ids = {action.action_id for action in actions}
    blocked_candidates = _blocked_action_ids(profile, actions)
    valid_statuses = {"ready", "needs_retry", "blocked"}

    recommended_ids = [action_id for action_id in strategy.recommended_action_ids if action_id in candidate_ids]
    review_required_ids = [action_id for action_id in strategy.review_required_action_ids if action_id in candidate_ids]
    blocked_action_ids = [action_id for action_id in strategy.blocked_action_ids if action_id in candidate_ids]
    blocked_rationales = list(strategy.blocked_rationales)
    notes = list(strategy.notes)
    strategy_summary = list(strategy.strategy_summary)
    operator_summary = list(strategy.operator_summary)
    adjustments: list[str] = []

    unknown_ids = _all_strategy_ids(strategy) - candidate_ids
    if unknown_ids:
        adjustments.append(
            "Deterministic guardrails ignored unknown strategist action ids: "
            + ", ".join(sorted(unknown_ids))
            + "."
        )

    unsafe_recommendations = set(recommended_ids) & blocked_candidates
    if unsafe_recommendations:
        recommended_ids = [action_id for action_id in recommended_ids if action_id not in unsafe_recommendations]
        blocked_action_ids.extend(sorted(unsafe_recommendations))
        blocked_rationales.append(
            "Deterministic guardrails blocked unsafe recommended actions: "
            + ", ".join(sorted(unsafe_recommendations))
            + "."
        )
        adjustments.append(
            "The strategist recommended protected or blocked actions; those were downgraded to blocked."
        )

    unsafe_review_required = set(review_required_ids) & blocked_candidates
    if unsafe_review_required:
        review_required_ids = [action_id for action_id in review_required_ids if action_id not in unsafe_review_required]
        blocked_action_ids.extend(sorted(unsafe_review_required))
        blocked_rationales.append(
            "Deterministic guardrails blocked review-required actions that targeted protected fields: "
            + ", ".join(sorted(unsafe_review_required))
            + "."
        )
        adjustments.append(
            "The strategist flagged protected actions for review; those were downgraded to blocked."
        )

    overlap = set(recommended_ids) & set(review_required_ids)
    if overlap:
        recommended_ids = [action_id for action_id in recommended_ids if action_id not in overlap]
        adjustments.append(
            "Deterministic guardrails removed overlapping recommended/review-required actions: "
            + ", ".join(sorted(overlap))
            + "."
        )

    status = strategy.strategy_status if strategy.strategy_status in valid_statuses else "needs_retry"
    if strategy.strategy_status not in valid_statuses:
        adjustments.append(
            f"Deterministic guardrails replaced invalid strategist status '{strategy.strategy_status}' with 'needs_retry'."
        )

    if adjustments:
        fallback_blocked_ids = _dedupe_preserving_order(
            blocked_action_ids + sorted(blocked_candidates)
        )
        fallback_review_ids = [
            action.action_id for action in actions if action.action_id not in set(fallback_blocked_ids)
        ]
        return strategy.model_copy(
            update={
                "strategy_status": "blocked",
                "strategy_summary": [
                    "Strategist output failed deterministic validation. Showing a review-only repair plan.",
                    *strategy_summary,
                ],
                "operator_summary": [
                    "Review the guarded repair strategy before approval.",
                    *operator_summary,
                ],
                "recommended_action_ids": [],
                "review_required_action_ids": _dedupe_preserving_order(fallback_review_ids),
                "blocked_action_ids": fallback_blocked_ids,
                "blocked_rationales": _dedupe_preserving_order(blocked_rationales + adjustments),
                "notes": _dedupe_preserving_order(notes + adjustments),
            }
        )

    return strategy.model_copy(
        update={
            "strategy_status": status,
            "strategy_summary": strategy_summary,
            "operator_summary": operator_summary,
            "recommended_action_ids": _dedupe_preserving_order(recommended_ids),
            "review_required_action_ids": _dedupe_preserving_order(review_required_ids),
            "blocked_action_ids": _dedupe_preserving_order(blocked_action_ids),
            "blocked_rationales": _dedupe_preserving_order(blocked_rationales),
            "notes": _dedupe_preserving_order(notes),
        }
    )


def _sanitize_grouped_themes(
    grouped_themes: list[RepairStrategyTheme],
    action_lookup: dict[str, RepairAction],
    ordered_action_ids: list[str],
) -> list[RepairStrategyTheme]:
    sanitized: list[RepairStrategyTheme] = []
    assigned_ids: set[str] = set()

    for theme in grouped_themes:
        valid_action_ids: list[str] = []
        for action_id in theme.action_ids:
            if action_id not in action_lookup or action_id in assigned_ids:
                continue
            valid_action_ids.append(action_id)
            assigned_ids.add(action_id)
        if not valid_action_ids:
            continue
        first_action = action_lookup[valid_action_ids[0]]
        title = " ".join((theme.title or "").split()) or _theme_title_for_category(first_action.category)
        summary = " ".join((theme.summary or "").split()) or _theme_summary_for_category(
            first_action.category,
            len(valid_action_ids),
        )
        if len(summary) > 180:
            summary = summary[:177].rstrip() + "..."
        sanitized.append(
            RepairStrategyTheme(
                title=title,
                summary=summary,
                action_ids=valid_action_ids,
            )
        )

    remaining_by_category: dict[str, list[str]] = {}
    for action_id in ordered_action_ids:
        if action_id in assigned_ids or action_id not in action_lookup:
            continue
        remaining_by_category.setdefault(action_lookup[action_id].category, []).append(action_id)

    for category, action_ids in remaining_by_category.items():
        sanitized.append(
            RepairStrategyTheme(
                title=_theme_title_for_category(category),
                summary=_theme_summary_for_category(category, len(action_ids)),
                action_ids=action_ids,
            )
        )
    return sanitized


def _finalize_strategy_result(
    strategy: RepairStrategistResult,
    all_actions: list[RepairAction],
    slate: RepairStrategySlate,
) -> RepairStrategistResult:
    selected_lookup = {action.action_id: action for action in slate.selected_actions}
    all_lookup = {action.action_id: action for action in all_actions}

    recommended_ids = _dedupe_preserving_order(
        [action_id for action_id in strategy.recommended_action_ids if action_id in selected_lookup]
    )
    blocked_ids = _dedupe_preserving_order(
        [action_id for action_id in strategy.blocked_action_ids if action_id in selected_lookup]
        + slate.preblocked_action_ids
    )
    blocked_set = set(blocked_ids)
    recommended_ids = [action_id for action_id in recommended_ids if action_id not in blocked_set]
    recommended_set = set(recommended_ids)

    review_required_ids = _dedupe_preserving_order(
        [action_id for action_id in strategy.review_required_action_ids if action_id in selected_lookup]
        + slate.omitted_action_ids
    )
    review_required_ids = [
        action_id
        for action_id in review_required_ids
        if action_id not in blocked_set and action_id not in recommended_set
    ]
    review_set = set(review_required_ids)

    for action in all_actions:
        if action.action_id in blocked_set or action.action_id in recommended_set or action.action_id in review_set:
            continue
        review_required_ids.append(action.action_id)
        review_set.add(action.action_id)

    ordered_theme_ids = recommended_ids + review_required_ids
    themed_action_lookup = {action_id: all_lookup[action_id] for action_id in ordered_theme_ids if action_id in all_lookup}
    grouped_themes = _sanitize_grouped_themes(strategy.grouped_themes, themed_action_lookup, ordered_theme_ids)

    strategy_summary = [
        f"Reviewed {len(slate.selected_actions)} compact-slate actions from {len(all_actions)} total repair candidates.",
        f"Recommended {len(recommended_ids)} action(s), left {len(review_required_ids)} review-required, and blocked {len(blocked_ids)}.",
    ]
    operator_summary = []
    if recommended_ids:
        operator_summary.append("Recommended actions are the high-confidence subset of the compact slate.")
    if slate.omitted_action_ids:
        operator_summary.append(
            f"{len(slate.omitted_action_ids)} lower-priority actions stayed review-required outside the compact slate."
        )
    if slate.preblocked_action_ids:
        operator_summary.append(
            f"{len(slate.preblocked_action_ids)} protected or blocked-field actions were kept out of the LLM slate."
        )
    if strategy.strategy_status == "blocked":
        strategy_summary.insert(0, "Deterministic validation rejected part of the strategist output. Showing a guarded repair plan.")
    elif strategy.strategy_status == "needs_retry":
        strategy_summary.insert(0, "Strategist returned a retry-needed result. Showing a conservative review plan.")

    blocked_rationales = list(strategy.blocked_rationales)
    if slate.preblocked_action_ids:
        blocked_rationales.append(
            f"Protected or blocked-field rules preblocked {len(slate.preblocked_action_ids)} action(s) before the strategist call."
        )

    notes = list(strategy.notes)
    if slate.omitted_action_ids:
        notes.append(
            f"Compact strategist slate omitted {len(slate.omitted_action_ids)} lower-priority action(s); they remain review-required."
        )
    if slate.preblocked_action_ids:
        notes.append(
            f"Compact strategist slate excluded {len(slate.preblocked_action_ids)} protected or blocked-field action(s)."
        )

    return strategy.model_copy(
        update={
            "recommended_action_ids": recommended_ids,
            "review_required_action_ids": _dedupe_preserving_order(review_required_ids),
            "blocked_action_ids": blocked_ids,
            "blocked_rationales": _dedupe_preserving_order(blocked_rationales),
            "grouped_themes": grouped_themes,
            "strategy_summary": strategy_summary,
            "operator_summary": operator_summary,
            "notes": _dedupe_preserving_order(notes),
        }
    )


def _validate_strategy_result(
    profile: DatasetProfile,
    actions: list[RepairAction],
    strategy: RepairStrategistResult,
) -> None:
    if strategy.strategy_status not in {"ready", "needs_retry", "blocked"}:
        raise ValueError(f"The strategist returned an invalid status: {strategy.strategy_status}.")
    candidate_ids = {action.action_id for action in actions}
    unknown_ids = _all_strategy_ids(strategy) - candidate_ids
    if unknown_ids:
        raise ValueError(
            f"The strategist referenced unknown repair action ids: {', '.join(sorted(unknown_ids))}."
        )

    blocked_candidates = _blocked_action_ids(profile, actions)
    unsafe_recommendations = set(strategy.recommended_action_ids) & blocked_candidates
    if unsafe_recommendations:
        raise ValueError(
            "The strategist marked blocked or protected repairs as safe: "
            + ", ".join(sorted(unsafe_recommendations))
            + "."
        )

    overlap = set(strategy.recommended_action_ids) & set(strategy.review_required_action_ids)
    if overlap:
        raise ValueError(
            "The strategist returned the same action in both recommended and review-required sets: "
            + ", ".join(sorted(overlap))
            + "."
        )


def _apply_strategy(actions: list[RepairAction], strategy: RepairStrategistResult) -> list[RepairAction]:
    recommended_ids = set(strategy.recommended_action_ids)
    review_required_ids = set(strategy.review_required_action_ids)
    blocked_ids = set(strategy.blocked_action_ids)
    ordered_actions: list[RepairAction] = []

    for action in actions:
        if action.action_id in blocked_ids:
            continue
        updates = {
            "recommended": action.recommended if action.action_id not in recommended_ids else True,
            "requires_review": action.requires_review if action.action_id not in review_required_ids else True,
        }
        if strategy.strategy_status == "blocked":
            updates["recommended"] = False
            updates["requires_review"] = True
        ordered_actions.append(action.model_copy(update=updates))

    ordered_actions.sort(
        key=lambda action: (
            0 if action.action_id in recommended_ids else 1 if action.action_id in review_required_ids else 2,
            action.category,
            action.action_id,
        )
    )
    return ordered_actions


def build_repair_plan(profile: DatasetProfile, dataframe: pl.DataFrame) -> DataQualityRepairPlan:
    safe_actions = [_enrich_action(item, dataframe, profile) for item in profile.repair_handoff.safe_recommendations]
    review_actions = [_enrich_action(item, dataframe, profile) for item in profile.repair_handoff.review_required]
    candidate_actions = _prune_redundant_no_op_actions(safe_actions + review_actions)
    strategy_slate = _build_strategy_slate(profile, candidate_actions)
    strategist = create_repair_strategist_provider()
    preferred_provider = getattr(strategist, "preferred_provider", getattr(strategist, "provider_name", None))
    preferred_model = getattr(strategist, "preferred_model", getattr(strategist, "model_name", None))
    effective_provider = getattr(strategist, "effective_provider", getattr(strategist, "provider_name", None))
    effective_model = getattr(strategist, "effective_model", getattr(strategist, "model_name", None))
    fallback_reason = getattr(strategist, "fallback_reason", None)
    strategy_retry_hint = getattr(strategist, "retry_hint", None)
    strategist_result = strategist.generate_strategy(_build_strategy_request(profile, candidate_actions, strategy_slate))
    strategist_result = _sanitize_strategy_result(
        profile,
        strategy_slate.selected_actions,
        strategist_result,
    )
    strategist_result = _finalize_strategy_result(strategist_result, candidate_actions, strategy_slate)
    _validate_strategy_result(profile, candidate_actions, strategist_result)
    actions = _apply_strategy(candidate_actions, strategist_result)
    strategy_summary = list(strategist_result.strategy_summary)
    if fallback_reason and preferred_provider and effective_provider and preferred_provider != effective_provider:
        preferred_label = " ".join(part for part in [preferred_provider, preferred_model] if part)
        effective_label = " ".join(
            part for part in [effective_provider, effective_model or strategist_result.strategy_model] if part
        )
        if preferred_label and effective_label:
            strategy_summary.insert(
                0,
                f"Module 2 preferred {preferred_label}, but used {effective_label} for this run.",
            )
    summary = [
        f"Generated {len(actions)} repair proposals from the profiling handoff.",
        f"Strategy provider {strategist_result.strategy_provider}/{strategist_result.strategy_model} returned {strategist_result.strategy_status}.",
        *strategy_summary[:2],
    ]
    if fallback_reason and preferred_provider and effective_provider and preferred_provider != effective_provider:
        summary.insert(
            1,
            f"Preferred {preferred_provider}/{preferred_model or 'default'} was unavailable, so Module 2 used {effective_provider}/{effective_model or strategist_result.strategy_model}.",
        )
    warnings = list(profile.repair_handoff.blocked_items)
    warnings.extend(strategist_result.blocked_rationales)
    if fallback_reason and preferred_provider and effective_provider and preferred_provider != effective_provider:
        warnings.append(
            f"Preferred Module 2 strategist {preferred_provider}/{preferred_model or 'default'} was unavailable: {fallback_reason}"
        )
        if strategy_retry_hint:
            warnings.append(strategy_retry_hint)
    low_confidence_notes = list(profile.repair_handoff.ambiguous_items)
    low_confidence_notes.extend(profile.repair_handoff.do_not_auto_apply_notes)
    low_confidence_notes.extend(strategist_result.notes)

    if any(action.confidence == "low" for action in candidate_actions):
        for action in candidate_actions:
            if action.confidence == "low":
                low_confidence_notes.append(f"{action.description} remains low-confidence and should be reviewed explicitly.")

    if profile.readiness_decision.status == "blocked":
        warnings.append("Profiling marked the dataset as blocked; repairs may remain incomplete until upstream issues are resolved.")

    low_confidence_notes = _dedupe_preserving_order(low_confidence_notes)

    quality_after = min(1.0, profile.quality_score + max(0.04, len(actions) * 0.02 + len(review_actions) * 0.015))
    return DataQualityRepairPlan(
        session_id=profile.session_id,
        dataset_name=profile.dataset_name,
        quality_score_before=profile.quality_score,
        quality_score_after_estimate=round(quality_after, 2),
        strategy_status=strategist_result.strategy_status,
        preferred_strategy_provider=preferred_provider,
        preferred_strategy_model=preferred_model,
        strategy_provider=strategist_result.strategy_provider,
        strategy_model=strategist_result.strategy_model,
        strategy_fallback_reason=fallback_reason,
        strategy_retry_hint=strategy_retry_hint,
        strategy_input_tokens=strategist_result.usage_input_tokens,
        strategy_output_tokens=strategist_result.usage_output_tokens,
        strategy_total_tokens=strategist_result.usage_total_tokens,
        strategy_estimated_cost_usd=strategist_result.estimated_cost_usd,
        strategy_summary=strategy_summary,
        strategy_themes=strategist_result.grouped_themes,
        summary=summary,
        actions=actions,
        warnings=warnings,
        low_confidence_notes=low_confidence_notes,
    )


def _build_log_and_receipt_entry(
    *,
    action: RepairAction,
    approved: bool,
    operator_decision: RepairOperatorOutcome,
    status: str,
    before_values: list[object],
    after_values: list[object],
    rows_changed: int,
    rows_unchanged: int,
    final_working_type: str | None,
    resolution_label: str | None = None,
    modeling_status: ModelingStatus | None = None,
) -> tuple[TransformationLogEntry, RepairExecutionReceiptEntry]:
    changed_mask = [_render_value(before) != _render_value(after) for before, after in zip(before_values, after_values, strict=False)]
    mapping_summary = _mapping_summary(before_values, after_values, changed_mask)
    before_examples = _example_values(before_values, changed_mask=changed_mask)
    after_examples = _example_values(after_values, changed_mask=changed_mask)
    parse_before = _parse_success(before_values, action.kind)
    parse_after = _parse_success(after_values, action.kind)
    residual_invalid = _residual_invalid(after_values, action.kind)
    applied = status == "applied"

    log_entry = TransformationLogEntry(
        action_id=action.action_id,
        kind=action.kind,
        category=action.category,
        field_name=action.target_field,
        description=action.description,
        applied=applied,
        approved=approved,
        status=status,  # type: ignore[arg-type]
        before_sample=before_examples,
        after_sample=after_examples,
        mapping_summary=mapping_summary,
        rows_changed=rows_changed,
        rows_unchanged=rows_unchanged,
        parse_success_before=parse_before,
        parse_success_after=parse_after,
        residual_invalid_count=residual_invalid,
        final_working_type=final_working_type,
        downstream_impact=action.downstream_impact,
        requires_review=action.requires_review,
        operator_decision=operator_decision,
        resolution_label=resolution_label,
        modeling_status=modeling_status,
    )
    receipt_entry = RepairExecutionReceiptEntry(
        action_id=action.action_id,
        kind=action.kind,
        category=action.category,
        field_name=action.target_field,
        description=action.description,
        approved=approved,
        status=status,  # type: ignore[arg-type]
        before_examples=before_examples,
        after_examples=after_examples,
        mapping_summary=mapping_summary,
        rows_changed=rows_changed,
        rows_unchanged=rows_unchanged,
        parse_success_before=parse_before,
        parse_success_after=parse_after,
        residual_invalid_count=residual_invalid,
        final_working_type=final_working_type,
        downstream_impact=action.downstream_impact,
        requires_review=action.requires_review,
        operator_decision=operator_decision,
        operator_summary=action.operator_summary,
        defer_consequence=action.defer_consequence,
        resolution_label=resolution_label,
        modeling_status=modeling_status,
    )
    return log_entry, receipt_entry


def _build_working_layer_summary(
    profile: DatasetProfile,
    cleaned_frame: pl.DataFrame,
    cleaned_dataset_version_id: str | None,
    excluded_fields: list[str],
    protected_fields: set[str],
    usability_actions_by_field: dict[str, RepairAction],
    modeling_statuses_by_field: dict[str, ModelingStatus],
    receipt: RepairExecutionReceipt,
    residual_risk_summary: ResidualRiskSummary,
) -> tuple[WorkingLayerSummary, ReadinessDecision]:
    schema_diff: list[SchemaDiffEntry] = []
    fields: list[WorkingFieldSummary] = []
    modeling_safe_fields: list[str] = []
    restricted_fields: list[str] = []

    field_lookup = {field.name: field for field in profile.field_profiles or profile.fields}
    for field_name, field in field_lookup.items():
        before_type = field.selected_working_type or field.detected_type
        usability_action = usability_actions_by_field.get(field_name)
        usability_decision = modeling_statuses_by_field.get(field_name)
        excluded = field_name in excluded_fields or usability_decision == "excluded"
        protected = field_name in protected_fields
        after_type = None
        if field_name in cleaned_frame.columns:
            after_type = str(cleaned_frame.schema[field_name]).lower()
        if excluded:
            schema_diff.append(
                SchemaDiffEntry(
                    field_name=field_name,
                    change_type="excluded",
                    before_type=before_type,
                    after_type=None,
                    details="Field excluded from the working layer by an approved repair.",
                )
            )
        elif protected:
            schema_diff.append(
                SchemaDiffEntry(
                    field_name=field_name,
                    change_type="protected",
                    before_type=before_type,
                    after_type=after_type,
                    details="Protected identifier or coded field preserved conservatively.",
                )
            )
        elif after_type and after_type != str(before_type).lower():
            schema_diff.append(
                SchemaDiffEntry(
                    field_name=field_name,
                    change_type="type_changed",
                    before_type=before_type,
                    after_type=after_type,
                    details="Working-layer type changed after approved repair execution.",
                )
            )
        else:
            schema_diff.append(
                SchemaDiffEntry(
                    field_name=field_name,
                    change_type="preserved",
                    before_type=before_type,
                    after_type=after_type or before_type,
                    details="Field carried forward without a structural type change.",
                )
            )

        if excluded:
            safe_for_modeling = False
            classification = "excluded"
            notes = ["Excluded from the working layer."]
            classification_reason = "Operator excluded this sparse field from the working layer."
            downstream_note = "Module 3 and Module 4 will not see this field."
        else:
            semantic_safe = field.semantic_role in {"measure", "dimension", "time"} and not protected
            classification = "safe"
            safe_for_modeling = semantic_safe
            notes = []
            if protected:
                classification = "protected"
                safe_for_modeling = False
                classification_reason = "Protected identifier or coded field preserved conservatively."
                downstream_note = "Visible in the working layer for traceability, but not eligible for modeled KPI selection."
                notes.append("Protected field kept as reference and should not drive KPI logic directly.")
            elif usability_decision == "restricted":
                classification = "restricted"
                safe_for_modeling = False
                classification_reason = "Operator kept the field reportable but restricted it from modeling because missingness is material."
                downstream_note = "The field remains downloadable, but Modules 3 and 4 will not use it for metric or grouping selection."
            else:
                classification_reason = (
                    "Operator kept the field eligible for downstream modeling."
                    if usability_decision == "safe"
                    else "Field remains eligible based on semantic role and approved repairs."
                )
                downstream_note = (
                    "The field remains available for Module 3 and Module 4 selection."
                    if safe_for_modeling
                    else "The field remains available as context, but downstream modeling still treats it conservatively."
                )
            if field.semantic_role == "text":
                notes.append("Free-text field kept as reference context, not as a primary modeled metric.")
            if field.warnings:
                notes.extend(field.warnings[:2])
        if usability_action and usability_action.missingness_evidence:
            evidence = usability_action.missingness_evidence
            notes.append(
                f"Missingness burden: {evidence.null_count} null rows, {evidence.blank_count} blank rows, {evidence.null_ratio:.0%} missing overall."
            )
            if evidence.non_null_examples:
                notes.append(f"Observed populated values include: {', '.join(evidence.non_null_examples[:3])}.")
            if evidence.downstream_risk:
                notes.append(evidence.downstream_risk)
        if safe_for_modeling:
            modeling_safe_fields.append(field_name)
        else:
            restricted_fields.append(field_name)
        fields.append(
            WorkingFieldSummary(
                name=field_name,
                source_field=field_name,
                working_type=after_type or str(before_type),
                safe_for_modeling=safe_for_modeling,
                protected=protected,
                excluded=excluded,
                classification=classification,  # type: ignore[arg-type]
                usability_decision=usability_decision,
                role_hint=field.semantic_role,
                notes=notes,
                classification_reason=classification_reason,
                downstream_note=downstream_note,
            )
        )

    status = residual_risk_summary.status
    if not modeling_safe_fields and status != "blocked":
        status = "needs_review"
    readiness = ReadinessDecision(
        status=status,  # type: ignore[arg-type]
        reasons=list(dict.fromkeys([*residual_risk_summary.summary[:3], f"{len(modeling_safe_fields)} fields remain safe for modeling."]))[:4],
    )
    deferred_count = len(receipt.deferred_action_ids)
    summary = [
        f"{len(receipt.applied_action_ids)} approved repairs materially changed the working layer.",
        f"{deferred_count} review decision(s) were deferred into residual risk."
        if deferred_count
        else "No review-required decisions were deferred.",
        f"{len(modeling_statuses_by_field)} sparse-field usability decision(s) were carried into downstream modeling gates."
        if modeling_statuses_by_field
        else "No sparse-field usability decisions were required.",
        f"{len(modeling_safe_fields)} fields are currently marked safe for semantic modeling.",
        f"{len(restricted_fields)} fields remain protected, excluded, or reference-only.",
    ]
    working_layer = WorkingLayerSummary(
        session_id=profile.session_id,
        dataset_name=profile.dataset_name,
        cleaned_dataset_version_id=cleaned_dataset_version_id,
        row_count=cleaned_frame.height,
        column_count=cleaned_frame.width,
        schema_diff=schema_diff,
        protected_fields=sorted(protected_fields),
        excluded_fields=excluded_fields,
        modeling_safe_fields=modeling_safe_fields,
        restricted_fields=restricted_fields,
        fields=fields,
        summary=summary,
    )
    return working_layer, readiness


def _build_residual_risk_summary(
    profile: DatasetProfile,
    repair_plan: DataQualityRepairPlan,
    receipt_entries: list[RepairExecutionReceiptEntry],
) -> ResidualRiskSummary:
    items: list[ResidualRiskItem] = []
    approved_action_ids = {entry.action_id for entry in receipt_entries if entry.approved}
    deferred_action_ids = {entry.action_id for entry in receipt_entries if entry.status == "deferred"}

    for warning in repair_plan.warnings:
        items.append(
            ResidualRiskItem(
                code="repair_warning",
                severity="warning",
                title="Repair warning",
                description=warning,
            )
        )
    for note in repair_plan.low_confidence_notes[:5]:
        items.append(
            ResidualRiskItem(
                code="low_confidence_repair",
                severity="warning",
                title="Low-confidence repair note",
                description=note,
            )
        )
    for action in repair_plan.actions:
        if action.action_id in deferred_action_ids:
            items.append(
                ResidualRiskItem(
                    code=(
                        "deferred_review_required_repair"
                        if action.requires_review
                        else "deferred_repair"
                    ),
                    severity="warning" if action.requires_review else "info",
                    title=(
                        "Review-required repair was deferred"
                        if action.requires_review
                        else "Repair was deferred"
                    ),
                    description=(
                        f"{action.description} was deferred by the operator and remains unresolved in the working layer."
                    ),
                    affected_fields=[action.target_field] if action.target_field else [],
                )
            )
            continue
        if action.requires_review and action.action_id not in approved_action_ids:
            items.append(
                ResidualRiskItem(
                    code="unapproved_review_required_repair",
                    severity="warning",
                    title="Review-required repair was left unapplied",
                    description=f"{action.description} remains unresolved until reviewed explicitly.",
                    affected_fields=[action.target_field] if action.target_field else [],
                )
            )
    for entry in receipt_entries:
        if entry.status == "failed":
            items.append(
                ResidualRiskItem(
                    code="repair_failed",
                    severity="error",
                    title="Repair failed during execution",
                    description=f"{entry.description} could not be applied cleanly.",
                    affected_fields=[entry.field_name] if entry.field_name else [],
                )
            )
        elif (entry.residual_invalid_count or 0) > 0:
            items.append(
                ResidualRiskItem(
                    code="residual_invalid_values",
                    severity="warning",
                    title="Residual invalid values remain",
                    description=f"{entry.description} still leaves {entry.residual_invalid_count} values unresolved after execution.",
                    affected_fields=[entry.field_name] if entry.field_name else [],
                )
            )

    unique_items: list[ResidualRiskItem] = []
    seen_keys: set[tuple[str, str, tuple[str, ...]]] = set()
    for item in items:
        key = (item.code, item.description, tuple(item.affected_fields))
        if key not in seen_keys:
            unique_items.append(item)
            seen_keys.add(key)

    has_error = any(item.severity == "error" for item in unique_items)
    status: str
    if has_error or profile.readiness_decision.status == "blocked":
        status = "blocked"
    elif len(unique_items) >= 4:
        status = "needs_review"
    elif unique_items:
        status = "ready_with_caveats"
    else:
        status = "ready"

    summary = [
        f"{len(unique_items)} residual risks remain after working-layer construction.",
        "Deferred review-required repairs remain visible as unresolved working-layer caveats."
        if any(item.code == "deferred_review_required_repair" for item in unique_items)
        else "Review-required repairs that were left unapplied still appear as residual risks."
        if any(item.code == "unapproved_review_required_repair" for item in unique_items)
        else "No review-required repairs were left unapplied.",
    ]
    return ResidualRiskSummary(
        session_id=profile.session_id,
        status=status,  # type: ignore[arg-type]
        summary=summary,
        items=unique_items[:10],
    )


def apply_repairs(
    dataframe: pl.DataFrame,
    repair_plan: DataQualityRepairPlan,
    action_decisions: Iterable[RepairActionDecision | str],
    profile: DatasetProfile,
) -> RepairResultBundle:
    normalized_decisions = _normalize_action_decisions(
        repair_plan,
        action_decisions,
    )
    operator_outcomes = normalized_decisions.operator_outcomes
    modeling_statuses = normalized_decisions.modeling_statuses
    approved_action_ids = normalized_decisions.approved_action_ids
    deferred_action_ids = normalized_decisions.deferred_action_ids
    approved = set(approved_action_ids)
    deferred = set(deferred_action_ids)
    cleaned = dataframe.clone()
    logs: list[TransformationLogEntry] = []
    receipt_entries: list[RepairExecutionReceiptEntry] = []
    excluded_fields: list[str] = []
    protected_fields = _protected_fields(profile)
    usability_actions_by_field: dict[str, RepairAction] = {}
    modeling_statuses_by_field: dict[str, ModelingStatus] = {}
    row_action_map: dict[int, set[str]] = {}
    row_field_map: dict[int, set[str]] = {}

    def mark_changed_rows(action_id: str, field_name: str | None, changed_rows: list[int]) -> None:
        for row_index in changed_rows:
            row_action_map.setdefault(row_index, set()).add(action_id)
            if field_name:
                row_field_map.setdefault(row_index, set()).add(field_name)

    for action in repair_plan.actions:
        field = action.target_field
        operator_decision = operator_outcomes.get(action.action_id, "apply")
        modeling_status = modeling_statuses.get(action.action_id)
        approved_action = action.action_id in approved
        deferred_action = action.action_id in deferred
        if deferred_action:
            current_values = cleaned.get_column(field).to_list() if field and field in cleaned.columns else []
            log_entry, receipt_entry = _build_log_and_receipt_entry(
                action=action,
                approved=False,
                operator_decision="defer",
                status="deferred",
                before_values=current_values,
                after_values=current_values,
                rows_changed=0,
                rows_unchanged=dataframe.height,
                final_working_type=None,
                resolution_label=_resolution_label(action, "defer"),
            )
            logs.append(log_entry)
            receipt_entries.append(receipt_entry)
            continue
        if not approved_action:
            log_entry, receipt_entry = _build_log_and_receipt_entry(
                action=action,
                approved=False,
                operator_decision=operator_decision,
                status="skipped",
                before_values=[],
                after_values=[],
                rows_changed=0,
                rows_unchanged=dataframe.height,
                final_working_type=None,
                resolution_label=_resolution_label(action, operator_decision, modeling_status),
                modeling_status=modeling_status,
            )
            logs.append(log_entry)
            receipt_entries.append(receipt_entry)
            continue

        if action.decision_mode == "modeling_status" and field:
            usability_actions_by_field[field] = action
            chosen_status = modeling_status or action.recommended_modeling_status or "restricted"
            modeling_statuses_by_field[field] = chosen_status
            if chosen_status == "excluded" and field in cleaned.columns:
                before_values = cleaned.get_column(field).to_list()
                changed_rows = list(range(len(before_values)))
                cleaned = cleaned.drop(field)
                excluded_fields.append(field)
                mark_changed_rows(action.action_id, field, changed_rows)
                log_entry, receipt_entry = _build_log_and_receipt_entry(
                    action=action,
                    approved=True,
                    operator_decision=chosen_status,
                    status="applied",
                    before_values=before_values,
                    after_values=["Field excluded from working layer"] * len(before_values),
                    rows_changed=len(before_values),
                    rows_unchanged=0,
                    final_working_type=None,
                    resolution_label=_resolution_label(action, chosen_status, chosen_status),
                    modeling_status=chosen_status,
                )
            else:
                current_values = cleaned.get_column(field).to_list() if field in cleaned.columns else []
                log_entry, receipt_entry = _build_log_and_receipt_entry(
                    action=action,
                    approved=True,
                    operator_decision=chosen_status,
                    status="applied",
                    before_values=current_values,
                    after_values=current_values,
                    rows_changed=0,
                    rows_unchanged=len(current_values),
                    final_working_type=str(cleaned.schema[field]).lower() if field in cleaned.columns else None,
                    resolution_label=_resolution_label(action, chosen_status, chosen_status),
                    modeling_status=chosen_status,
                )
            logs.append(log_entry)
            receipt_entries.append(receipt_entry)
            continue

        if action.kind in {"exclude_unusable_field", "constant_field_exclusion"} and field and field in cleaned.columns:
            before_values = cleaned.get_column(field).to_list()
            changed_rows = list(range(len(before_values)))
            cleaned = cleaned.drop(field)
            excluded_fields.append(field)
            mark_changed_rows(action.action_id, field, changed_rows)
            log_entry, receipt_entry = _build_log_and_receipt_entry(
                action=action,
                approved=True,
                operator_decision=operator_decision,
                status="applied",
                before_values=before_values,
                after_values=["Field excluded from working layer"] * len(before_values),
                rows_changed=len(before_values),
                rows_unchanged=0,
                final_working_type=None,
                resolution_label=_resolution_label(action, operator_decision, modeling_status),
                modeling_status=modeling_status,
            )
            logs.append(log_entry)
            receipt_entries.append(receipt_entry)
            continue

        if not field or field not in cleaned.columns:
            log_entry, receipt_entry = _build_log_and_receipt_entry(
                action=action,
                approved=True,
                operator_decision=operator_decision,
                status="failed",
                before_values=[],
                after_values=[],
                rows_changed=0,
                rows_unchanged=dataframe.height,
                final_working_type=None,
                resolution_label=_resolution_label(action, operator_decision, modeling_status),
                modeling_status=modeling_status,
            )
            logs.append(log_entry)
            receipt_entries.append(receipt_entry)
            continue

        before_values = cleaned.get_column(field).to_list()
        after_values = _transform_values(before_values, action.kind)
        cleaned = cleaned.with_columns(pl.Series(field, after_values))
        changed_rows = [
            row_index
            for row_index, (before, after) in enumerate(zip(before_values, after_values, strict=False))
            if _render_value(before) != _render_value(after)
        ]
        if changed_rows:
            mark_changed_rows(action.action_id, field, changed_rows)
        rows_changed = len(changed_rows)
        rows_unchanged = max(len(before_values) - rows_changed, 0)
        final_working_type = _final_type_for_values(after_values)
        status = "applied" if rows_changed > 0 or action.kind == "text_field_annotation" else "no_op"
        log_entry, receipt_entry = _build_log_and_receipt_entry(
            action=action,
            approved=True,
            operator_decision=operator_decision,
            status=status,
            before_values=before_values,
            after_values=after_values,
            rows_changed=rows_changed,
            rows_unchanged=rows_unchanged,
            final_working_type=final_working_type,
            resolution_label=_resolution_label(action, operator_decision, modeling_status),
            modeling_status=modeling_status,
        )
        logs.append(log_entry)
        receipt_entries.append(receipt_entry)

    receipt = RepairExecutionReceipt(
        session_id=repair_plan.session_id,
        total_rows=dataframe.height,
        approved_action_ids=approved_action_ids,
        applied_action_ids=[entry.action_id for entry in receipt_entries if entry.status == "applied"],
        deferred_action_ids=deferred_action_ids,
        skipped_action_ids=[entry.action_id for entry in receipt_entries if entry.status in {"skipped", "no_op"}],
        summary=[
            f"{sum(1 for entry in receipt_entries if entry.status == 'applied')} approved repairs materially changed the working layer.",
            f"{len(deferred_action_ids)} repair decision(s) were deferred and now remain as explicit residual risk."
            if deferred_action_ids
            else "No review-required repairs were deferred.",
            f"{sum(1 for entry in receipt_entries if entry.status == 'no_op')} approved repairs were effectively no-ops.",
            f"{sum(1 for entry in receipt_entries if entry.status == 'failed')} repairs failed and require review.",
        ],
        entries=receipt_entries,
    )
    residual_risk_summary = _build_residual_risk_summary(profile, repair_plan, receipt_entries)
    working_layer_summary, modeling_readiness = _build_working_layer_summary(
        profile,
        cleaned,
        None,
        excluded_fields,
        protected_fields,
        usability_actions_by_field,
        modeling_statuses_by_field,
        receipt,
        residual_risk_summary,
    )
    working_layer_preview = _build_working_layer_preview(
        session_id=repair_plan.session_id,
        cleaned_frame=cleaned,
        receipt_entries=receipt_entries,
        row_action_map=row_action_map,
        row_field_map=row_field_map,
    )
    return RepairResultBundle(
        cleaned_frame=cleaned,
        transformation_log=logs,
        excluded_fields=excluded_fields,
        execution_receipt=receipt,
        working_layer_summary=working_layer_summary,
        working_layer_preview=working_layer_preview,
        residual_risk_summary=residual_risk_summary,
        modeling_readiness=modeling_readiness,
    )
