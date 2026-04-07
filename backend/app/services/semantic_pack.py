from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re

import pandas as pd

from app.models.contracts import (
    GovernedKpiDefinition,
    SemanticPack,
    SemanticPackFieldDefinition,
    SemanticPackNlqExample,
    SemanticPackSemanticField,
    SemanticPackSemanticObject,
    SemanticPackSummary,
    SemanticPackValidationIssue,
)


REQUIRED_SHEETS = {
    "data_dictionary": "Data_Dictionary",
    "semantic_objects": "Semantic_Objects",
    "semantic_fields": "Semantic_Fields",
    "kpi_catalog": "KPI_Catalog",
    "nlq_examples": "NLQ_Examples",
}
SEMANTIC_PACK_MIN_REQUIRED_SHEETS = len(REQUIRED_SHEETS)
SIGNAL_SHEETS = {"data_dictionary", "semantic_fields", "kpi_catalog"}
_SPLIT_PATTERN = re.compile(r"[;,|/]")


@dataclass(frozen=True)
class SemanticFieldMatch:
    field_definition: SemanticPackFieldDefinition | None = None
    semantic_fields: tuple[SemanticPackSemanticField, ...] = ()
    object_names: tuple[str, ...] = ()
    score: int = 0


@dataclass(frozen=True)
class SemanticPlannerGrounding:
    field_synonyms: dict[str, list[str]] = field(default_factory=dict)
    phi_policies: dict[str, str] = field(default_factory=dict)
    semantic_objects: list[SemanticPackSemanticObject] = field(default_factory=list)
    governed_kpis: list[GovernedKpiDefinition] = field(default_factory=list)
    nlq_examples: list[SemanticPackNlqExample] = field(default_factory=list)
    ambiguity_rules: list[str] = field(default_factory=list)
    matched_field_ids: list[str] = field(default_factory=list)


def _normalize_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _normalize_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value).strip().lower()).strip()


def _slug(value: str) -> str:
    normalized = _normalize_text(value).replace(" ", "_")
    return normalized or "item"


def _split_values(value: object) -> list[str]:
    text = str(value or "").strip()
    if not text or text.lower() == "nan":
        return []
    parts = _SPLIT_PATTERN.split(text)
    return [part.strip() for part in parts if part and part.strip()]


def _boolish(value: object) -> bool:
    text = _normalize_text(value)
    return text in {"y", "yes", "true", "1"}


def _read_sheet(workbook: pd.ExcelFile, sheet_name: str) -> pd.DataFrame:
    frame = pd.read_excel(workbook, sheet_name=sheet_name, dtype=object)
    frame = frame.fillna("")
    rename_map = {column: _normalize_header(column) for column in frame.columns.tolist()}
    return frame.rename(columns=rename_map)


def _sheet_lookup(workbook: pd.ExcelFile) -> dict[str, str]:
    return {_normalize_header(sheet_name): sheet_name for sheet_name in workbook.sheet_names}


def _semantic_pack_candidate_sheets(workbook: pd.ExcelFile) -> dict[str, str]:
    lookup = _sheet_lookup(workbook)
    return {
        logical_name: lookup[normalized_name]
        for normalized_name, logical_name in REQUIRED_SHEETS.items()
        if normalized_name in lookup
    }


def is_semantic_pack_workbook(path: str | Path) -> bool:
    workbook = pd.ExcelFile(path)
    present = _semantic_pack_candidate_sheets(workbook)
    if len(present) < SEMANTIC_PACK_MIN_REQUIRED_SHEETS:
        return False
    return SIGNAL_SHEETS.issubset({_normalize_header(name) for name in present.values()})


def _sha_version(path: Path) -> str:
    digest = hashlib.sha1(path.read_bytes()).hexdigest()
    return digest[:12]


def _summary_from_pack(pack: SemanticPack) -> SemanticPackSummary:
    severity_counts = Counter(issue.severity for issue in pack.validation_issues)
    return SemanticPackSummary(
        workbook_name=pack.workbook_name,
        workbook_version=pack.workbook_version,
        subject_area_count=len(pack.subject_areas),
        field_definition_count=len(pack.field_definitions),
        semantic_object_count=len(pack.semantic_objects),
        semantic_field_count=len(pack.semantic_fields),
        governed_kpi_count=len(pack.governed_kpis),
        nlq_example_count=len(pack.nlq_examples),
        validation_issue_count=len(pack.validation_issues),
        severity_counts=dict(severity_counts),
    )


def try_parse_semantic_pack(path: str | Path, *, cached_json_path: str | None = None) -> SemanticPack | None:
    source_path = Path(path)
    workbook = pd.ExcelFile(source_path)
    present = _semantic_pack_candidate_sheets(workbook)
    if len(present) < SEMANTIC_PACK_MIN_REQUIRED_SHEETS:
        return None

    normalized_sheet_names = {_normalize_header(name) for name in present.values()}
    if not SIGNAL_SHEETS.issubset(normalized_sheet_names):
        return None

    readme_notes: dict[str, str] = {}
    lookup = _sheet_lookup(workbook)
    if "readme" in lookup:
        readme_frame = pd.read_excel(workbook, sheet_name=lookup["readme"], dtype=object).fillna("")
        if readme_frame.shape[1] >= 2:
            for _, row in readme_frame.iloc[:20].iterrows():
                key = str(row.iloc[0]).strip()
                value = str(row.iloc[1]).strip()
                if key and value and key.lower() != "nan" and value.lower() != "nan":
                    readme_notes[key] = value

    validation_issues: list[SemanticPackValidationIssue] = []
    subject_areas: set[str] = set()

    data_dictionary_frame = _read_sheet(workbook, present["Data_Dictionary"])
    field_definitions: list[SemanticPackFieldDefinition] = []
    for _, row in data_dictionary_frame.iterrows():
        canonical_field_name = str(row.get("canonical_field_name", "")).strip()
        if not canonical_field_name:
            continue
        field_id = f"field_{_slug(row.get('canonical_entity', 'record'))}_{_slug(canonical_field_name)}"
        subject_area = str(row.get("subject_area", "")).strip() or None
        if subject_area:
            subject_areas.add(subject_area)
        field_definitions.append(
            SemanticPackFieldDefinition(
                field_id=field_id,
                subject_area=subject_area,
                subdomain=str(row.get("subdomain", "")).strip() or None,
                canonical_entity=str(row.get("canonical_entity", "")).strip() or None,
                canonical_field_name=canonical_field_name,
                business_label=str(row.get("business_label", "")).strip() or canonical_field_name,
                business_definition=str(row.get("business_definition", "")).strip() or canonical_field_name,
                data_type=str(row.get("data_type", "")).strip() or None,
                semantic_role=str(row.get("semantic_role", "")).strip() or None,
                grain=str(row.get("grain", "")).strip() or None,
                standard_mapping_family=str(row.get("standard_mapping_family", "")).strip() or None,
                common_source_modules=str(row.get("common_source_modules", "")).strip() or None,
                join_keys=_split_values(row.get("join_keys", "")),
                default_aggregation=str(row.get("default_aggregation", "")).strip() or None,
                reporting_group=str(row.get("reporting_group", "")).strip() or None,
                phi_classification=str(row.get("phi_classification", "")).strip() or None,
                coverage_tier=str(row.get("coverage_tier", "")).strip() or None,
                curation_priority=str(row.get("curation_priority", "")).strip() or None,
                ai_synonyms=_split_values(row.get("ai_synonyms", "")),
                reporting_notes=str(row.get("reporting_notes", "")).strip() or None,
            )
        )

    semantic_objects_frame = _read_sheet(workbook, present["Semantic_Objects"])
    semantic_objects: list[SemanticPackSemanticObject] = []
    for _, row in semantic_objects_frame.iterrows():
        object_name = str(row.get("semantic_object_name", "")).strip()
        if not object_name:
            continue
        semantic_objects.append(
            SemanticPackSemanticObject(
                object_id=f"object_{_slug(object_name)}",
                semantic_domain=str(row.get("semantic_domain", "")).strip() or None,
                semantic_object_name=object_name,
                object_type=str(row.get("object_type", "")).strip() or None,
                business_grain=str(row.get("business_grain", "")).strip() or None,
                description=str(row.get("description", "")).strip() or object_name,
                source_entities=_split_values(row.get("source_entities", "")),
                source_subject_areas=_split_values(row.get("source_subject_areas", "")),
                conformed_dimensions=_split_values(row.get("conformed_dimensions", "")),
                core_date_fields=_split_values(row.get("core_date_fields", "")),
                recommended_measures=_split_values(row.get("recommended_measures", "")),
                recommended_dimensions=_split_values(row.get("recommended_dimensions", "")),
                default_filters=_split_values(row.get("default_filters", "")),
                row_level_security_key=str(row.get("row_level_security_key", "")).strip() or None,
                pii_profile=str(row.get("pii_profile", "")).strip() or None,
                sample_questions=_split_values(row.get("sample_questions", "")),
                modeling_notes=str(row.get("modeling_notes", "")).strip() or None,
            )
        )

    semantic_fields_frame = _read_sheet(workbook, present["Semantic_Fields"])
    semantic_fields: list[SemanticPackSemanticField] = []
    for _, row in semantic_fields_frame.iterrows():
        object_name = str(row.get("semantic_object_name", "")).strip()
        field_name = str(row.get("semantic_field_name", "")).strip()
        if not object_name or not field_name:
            continue
        semantic_fields.append(
            SemanticPackSemanticField(
                semantic_field_id=f"semantic_field_{_slug(object_name)}_{_slug(field_name)}",
                semantic_object_name=object_name,
                semantic_field_name=field_name,
                field_role=str(row.get("field_role", "")).strip() or None,
                display_folder=str(row.get("display_folder", "")).strip() or None,
                business_label=str(row.get("business_label", "")).strip() or field_name,
                source_entity=str(row.get("source_entity", "")).strip() or None,
                source_field=str(row.get("source_field", "")).strip() or None,
                semantic_data_type=str(row.get("semantic_data_type", "")).strip() or None,
                default_aggregation=str(row.get("default_aggregation", "")).strip() or None,
                formula_or_mapping_logic=str(row.get("formula_or_mapping_logic", "")).strip() or None,
                hidden_by_default=_boolish(row.get("hidden_by_default", "")),
                pii_mask_rule=str(row.get("pii_mask_rule", "")).strip() or None,
                common_synonyms=_split_values(row.get("common_synonyms", "")),
                example_question=str(row.get("example_question", "")).strip() or None,
                notes=str(row.get("notes", "")).strip() or None,
            )
        )

    kpi_frame = _read_sheet(workbook, present["KPI_Catalog"])
    governed_kpis: list[GovernedKpiDefinition] = []
    for _, row in kpi_frame.iterrows():
        kpi_name = str(row.get("kpi_name", "")).strip()
        if not kpi_name:
            continue
        subject_area = str(row.get("subject_area", "")).strip() or None
        if subject_area:
            subject_areas.add(subject_area)
        governed_kpis.append(
            GovernedKpiDefinition(
                kpi_id=f"kpi_{_slug(kpi_name)}",
                kpi_name=kpi_name,
                subject_area=subject_area,
                semantic_object_name=str(row.get("semantic_object_name", "")).strip() or None,
                business_definition=str(row.get("business_definition", "")).strip() or kpi_name,
                calculation_logic=str(row.get("calculation_logic", "")).strip() or "see workbook",
                numerator_definition=str(row.get("numerator_definition", "")).strip() or None,
                denominator_definition=str(row.get("denominator_definition", "")).strip() or None,
                default_time_grain=str(row.get("default_time_grain", "")).strip() or None,
                recommended_dimensions=_split_values(row.get("recommended_dimensions", "")),
                common_filters=_split_values(row.get("common_filters", "")),
                data_quality_dependencies=_split_values(row.get("data_quality_dependencies", "")),
                caution_notes=_split_values(row.get("caution_notes", "")),
                example_nlq=str(row.get("example_nlq", "")).strip() or None,
            )
        )

    nlq_frame = _read_sheet(workbook, present["NLQ_Examples"])
    nlq_examples: list[SemanticPackNlqExample] = []
    for _, row in nlq_frame.iterrows():
        prompt_id = str(row.get("prompt_id", "")).strip()
        question = str(row.get("natural_language_question", "")).strip()
        if not prompt_id or not question:
            continue
        subject_area = str(row.get("subject_area", "")).strip() or None
        if subject_area:
            subject_areas.add(subject_area)
        nlq_examples.append(
            SemanticPackNlqExample(
                prompt_id=prompt_id,
                persona=str(row.get("persona", "")).strip() or None,
                subject_area=subject_area,
                natural_language_question=question,
                likely_semantic_objects=_split_values(row.get("likely_semantic_objects", "")),
                likely_kpis_or_fields=_split_values(row.get("likely_kpis_or_fields", "")),
                suggested_filters=_split_values(row.get("suggested_filters", "")),
                output_shape=str(row.get("output_shape", "")).strip() or None,
                ambiguity_notes=_split_values(row.get("ambiguity_notes", "")),
            )
        )

    pack = SemanticPack(
        workbook_name=source_path.name,
        workbook_version=_sha_version(source_path),
        source_path=str(source_path),
        cached_json_path=cached_json_path,
        workbook_notes=readme_notes,
        subject_areas=sorted(subject_areas),
        field_definitions=field_definitions,
        semantic_objects=semantic_objects,
        semantic_fields=semantic_fields,
        governed_kpis=governed_kpis,
        nlq_examples=nlq_examples,
        validation_issues=[],
    )
    validation_issues = _validate_pack(pack)
    return pack.model_copy(update={"validation_issues": validation_issues})


def semantic_pack_summary(pack: SemanticPack) -> SemanticPackSummary:
    return _summary_from_pack(pack)


def match_field(pack: SemanticPack, field_name: str) -> SemanticFieldMatch:
    normalized = _normalize_text(field_name)
    if not normalized:
        return SemanticFieldMatch()

    best_definition: SemanticPackFieldDefinition | None = None
    best_definition_score = 0
    for definition in pack.field_definitions:
        candidates = [
            definition.canonical_field_name,
            definition.business_label,
            *definition.ai_synonyms,
        ]
        score = _best_match_score(normalized, candidates)
        if score > best_definition_score:
            best_definition = definition
            best_definition_score = score

    matched_semantic_fields: list[SemanticPackSemanticField] = []
    object_names: set[str] = set()
    for semantic_field in pack.semantic_fields:
        candidates = [
            semantic_field.semantic_field_name,
            semantic_field.source_field or "",
            semantic_field.business_label,
            *semantic_field.common_synonyms,
        ]
        score = _best_match_score(normalized, candidates)
        if score >= 120:
            matched_semantic_fields.append(semantic_field)
            object_names.add(semantic_field.semantic_object_name)

    if best_definition and best_definition_score >= 120:
        for semantic_field in pack.semantic_fields:
            source_field = _normalize_text(semantic_field.source_field or "")
            source_entity = _normalize_text(semantic_field.source_entity or "")
            if source_field == _normalize_text(best_definition.canonical_field_name):
                matched_semantic_fields.append(semantic_field)
                object_names.add(semantic_field.semantic_object_name)
            elif (
                source_field == _normalize_text(best_definition.canonical_field_name)
                and source_entity == _normalize_text(best_definition.canonical_entity or "")
            ):
                matched_semantic_fields.append(semantic_field)
                object_names.add(semantic_field.semantic_object_name)

    deduped_semantic_fields = list({item.semantic_field_id: item for item in matched_semantic_fields}.values())
    return SemanticFieldMatch(
        field_definition=best_definition if best_definition_score >= 120 else None,
        semantic_fields=tuple(deduped_semantic_fields),
        object_names=tuple(sorted(object_names)),
        score=max(best_definition_score, 120 if deduped_semantic_fields else 0),
    )


def build_planner_grounding(pack: SemanticPack, field_names: list[str]) -> SemanticPlannerGrounding:
    matched_field_ids: list[str] = []
    field_synonyms: dict[str, list[str]] = {}
    phi_policies: dict[str, str] = {}
    object_names: set[str] = set()

    for field_name in field_names:
        match = match_field(pack, field_name)
        if match.field_definition is not None:
            matched_field_ids.append(match.field_definition.field_id)
            field_synonyms[field_name] = list(
                dict.fromkeys(
                    [
                        match.field_definition.business_label,
                        *match.field_definition.ai_synonyms,
                        *[item.semantic_field_name for item in match.semantic_fields],
                        *[item.business_label for item in match.semantic_fields],
                        *[alias for item in match.semantic_fields for alias in item.common_synonyms],
                    ]
                )
            )[:12]
            if match.field_definition.phi_classification:
                phi_policies[field_name] = match.field_definition.phi_classification
        for object_name in match.object_names:
            object_names.add(object_name)

    relevant_objects = [item for item in pack.semantic_objects if item.semantic_object_name in object_names][:12]
    if not relevant_objects:
        relevant_objects = list(pack.semantic_objects[:8])
    relevant_object_names = {item.semantic_object_name for item in relevant_objects}
    relevant_kpis = [
        item
        for item in pack.governed_kpis
        if not item.semantic_object_name or item.semantic_object_name in relevant_object_names
    ][:16]
    if not relevant_kpis:
        relevant_kpis = list(pack.governed_kpis[:12])
    relevant_nlq_examples = [
        item
        for item in pack.nlq_examples
        if not item.likely_semantic_objects or bool(relevant_object_names & set(item.likely_semantic_objects))
    ][:18]
    if not relevant_nlq_examples:
        relevant_nlq_examples = list(pack.nlq_examples[:12])

    ambiguity_rules = list(
        dict.fromkeys(
            [
                note
                for example in relevant_nlq_examples
                for note in example.ambiguity_notes
                if note
            ]
        )
    )[:12]

    return SemanticPlannerGrounding(
        field_synonyms=field_synonyms,
        phi_policies=phi_policies,
        semantic_objects=relevant_objects,
        governed_kpis=relevant_kpis,
        nlq_examples=relevant_nlq_examples,
        ambiguity_rules=ambiguity_rules,
        matched_field_ids=matched_field_ids,
    )


def _best_match_score(normalized_target: str, candidates: list[str]) -> int:
    score = 0
    target_tokens = set(normalized_target.split())
    for candidate in candidates:
        normalized_candidate = _normalize_text(candidate)
        if not normalized_candidate:
            continue
        if normalized_candidate == normalized_target:
            score = max(score, 220)
            continue
        candidate_tokens = set(normalized_candidate.split())
        overlap = target_tokens & candidate_tokens
        if overlap:
            token_score = len(overlap) * 35
            if target_tokens <= candidate_tokens or candidate_tokens <= target_tokens:
                token_score += 40
            score = max(score, token_score)
        if normalized_target in normalized_candidate or normalized_candidate in normalized_target:
            score = max(score, 140)
    return score


def _validate_pack(pack: SemanticPack) -> list[SemanticPackValidationIssue]:
    issues: list[SemanticPackValidationIssue] = []

    def add_duplicate_issues(items, attr: str, code: str, sheet: str) -> None:
        seen: set[str] = set()
        duplicates: set[str] = set()
        for item in items:
            value = getattr(item, attr)
            if value in seen:
                duplicates.add(value)
            seen.add(value)
        for duplicate in sorted(duplicates):
            issues.append(
                SemanticPackValidationIssue(
                    code=code,
                    severity="error",
                    message=f"Duplicate {attr.replace('_', ' ')} detected: {duplicate}.",
                    sheet=sheet,
                    record_id=duplicate,
                )
            )

    add_duplicate_issues(pack.field_definitions, "field_id", "duplicate_field_id", "Data_Dictionary")
    add_duplicate_issues(pack.semantic_fields, "semantic_field_id", "duplicate_semantic_field_id", "Semantic_Fields")
    add_duplicate_issues(pack.governed_kpis, "kpi_id", "duplicate_kpi_id", "KPI_Catalog")
    add_duplicate_issues(pack.nlq_examples, "prompt_id", "duplicate_prompt_id", "NLQ_Examples")

    object_names = {item.semantic_object_name for item in pack.semantic_objects}
    field_pairs = {
        (_normalize_text(item.canonical_entity or ""), _normalize_text(item.canonical_field_name)): item.field_id
        for item in pack.field_definitions
    }

    for item in pack.semantic_fields:
        if item.semantic_object_name not in object_names:
            issues.append(
                SemanticPackValidationIssue(
                    code="unknown_semantic_object",
                    severity="warning",
                    message=f"Semantic field '{item.semantic_field_name}' references unknown object '{item.semantic_object_name}'.",
                    sheet="Semantic_Fields",
                    record_id=item.semantic_field_id,
                )
            )
        if item.source_field and (
            _normalize_text(item.source_entity or ""),
            _normalize_text(item.source_field),
        ) not in field_pairs and ("", _normalize_text(item.source_field)) not in field_pairs:
            issues.append(
                SemanticPackValidationIssue(
                    code="unmapped_source_field",
                    severity="warning",
                    message=(
                        f"Semantic field '{item.semantic_field_name}' references source field "
                        f"'{item.source_entity or 'unknown'}.{item.source_field}' that is not present in Data_Dictionary."
                    ),
                    sheet="Semantic_Fields",
                    record_id=item.semantic_field_id,
                )
            )

    for item in pack.governed_kpis:
        if item.semantic_object_name and item.semantic_object_name not in object_names:
            issues.append(
                SemanticPackValidationIssue(
                    code="unknown_kpi_object",
                    severity="warning",
                    message=f"KPI '{item.kpi_name}' references unknown object '{item.semantic_object_name}'.",
                    sheet="KPI_Catalog",
                    record_id=item.kpi_id,
                )
            )

    for item in pack.nlq_examples:
        missing_objects = [name for name in item.likely_semantic_objects if name not in object_names]
        if missing_objects:
            issues.append(
                SemanticPackValidationIssue(
                    code="unknown_nlq_object",
                    severity="warning",
                    message=(
                        f"NLQ example '{item.prompt_id}' references unknown objects: {', '.join(missing_objects[:3])}."
                    ),
                    sheet="NLQ_Examples",
                    record_id=item.prompt_id,
                )
            )

    synonym_map: dict[str, set[str]] = defaultdict(set)
    for item in pack.field_definitions:
        for synonym in [item.canonical_field_name, *item.ai_synonyms]:
            normalized = _normalize_text(synonym)
            if normalized:
                synonym_map[normalized].add(item.field_id)
    for item in pack.semantic_fields:
        for synonym in [item.semantic_field_name, *item.common_synonyms]:
            normalized = _normalize_text(synonym)
            if normalized:
                synonym_map[normalized].add(item.semantic_field_id)
    for synonym, record_ids in sorted(synonym_map.items()):
        if len(record_ids) > 1:
            issues.append(
                SemanticPackValidationIssue(
                    code="synonym_collision",
                    severity="warning",
                    message=f"Synonym '{synonym}' maps to multiple semantic records.",
                    sheet="Semantic_Fields",
                    record_id=",".join(sorted(record_ids)[:4]),
                )
            )

    return issues
