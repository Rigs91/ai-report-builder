from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


ConfidenceLevel = Literal["low", "medium", "high"]
SeverityLevel = Literal["info", "warning", "error"]
RefinementScope = Literal["full_report", "summary", "title", "caveats"]
ExportFormat = Literal["html", "pdf"]
ReadinessStatus = Literal["ready", "ready_with_caveats", "needs_review", "blocked"]
SuitabilityStatus = Literal["supported", "limited", "not_recommended"]
SemanticRole = Literal["measure", "dimension", "time", "identifier", "text", "unknown"]
AnalysisType = Literal["summary", "trend", "comparison", "diagnostic", "monitoring"]
RepairExecutionStatus = Literal["applied", "deferred", "skipped", "no_op", "failed"]
DomainPreference = Literal["healthcare", "auto", "finance", "supply_chain", "commercial"]
RunStateStatus = Literal["idle", "running", "blocked", "needs_retry", "complete"]
RepairStrategyRunStatus = Literal["pending", "ready", "needs_retry", "blocked"]
RepairDecision = Literal["apply", "defer"]
RepairDecisionMode = Literal["apply_defer", "modeling_status"]
ModelingStatus = Literal["safe", "restricted", "excluded"]
RepairOperatorOutcome = Literal["apply", "defer", "safe", "restricted", "excluded"]
ReportAudience = Literal["executive", "operator", "analyst", "general"]
ReportMode = Literal["executive", "operational", "analyst"]
ReportContractStatus = Literal["pending", "drafting", "draft", "needs_input", "confirmed", "blocked"]
WorkingFieldClassification = Literal["safe", "restricted", "protected", "excluded"]
StoryboardBlockStatus = Literal["draft", "needs_input", "confirmed", "blocked"]
MetricKind = Literal["raw", "derived"]
MetricAggregation = Literal["count", "sum", "average", "median", "share"]
MetricAggregationFamily = Literal[
    "additive_measure",
    "average_candidate",
    "distribution_attribute",
    "duration_metric",
    "rate_metric",
    "identifier_like",
    "non_aggregatable",
]
MetricEligibility = Literal["eligible", "restricted", "disallowed"]
MetricSemanticValidity = Literal["valid", "warn", "invalid"]
SectionSurface = Literal["report", "trust"]
VisualValidationStatus = Literal["validated", "fallback", "unsupported", "failed"]
VisualChoiceTier = Literal["curated", "advanced"]
ReportVisualKind = Literal[
    "kpi_card",
    "multi_kpi_panel",
    "kpi_trend",
    "kpi_variance",
    "bullet_chart",
    "progress_bar",
    "traffic_light",
    "bar_chart",
    "horizontal_bar",
    "grouped_bar_chart",
    "stacked_bar_chart",
    "percent_stacked_bar",
    "lollipop_chart",
    "dot_plot",
    "dumbbell_chart",
    "butterfly_chart",
    "line_chart",
    "multi_line_chart",
    "area_chart",
    "stacked_area_chart",
    "sparkline",
    "rolling_average_chart",
    "run_chart",
    "calendar_heatmap",
    "histogram",
    "box_plot",
    "percentile_chart",
    "scatter_plot",
    "bubble_chart",
    "scatter_trend",
    "correlation_heatmap",
    "donut_chart",
    "treemap",
    "waterfall_chart",
    "funnel_chart",
    "ranked_table",
    "matrix_table",
    "heatmap_table",
    "standard_table",
    "table",
    "hierarchical_table",
    "kpi_row",
]
DerivedMetricFormulaKind = Literal[
    "datetime_diff_minutes",
    "datetime_diff_hours",
    "numeric_difference",
    "numeric_greater_than_share",
    "non_null_rate",
    "categorical_share",
]
ReportGenerationRunStatus = Literal["idle", "running", "blocked", "complete"]
ReportGenerationWatchdogStatus = Literal["healthy", "lease_active", "recovering", "blocked"]
ReportGenerationStage = Literal[
    "interpreting_storyboard",
    "drafting_report_brief",
    "compiling_plan",
    "computing_metrics",
    "rendering_report",
    "running_qc",
    "repairing_plan",
    "auto_revising",
    "complete",
    "blocked",
]
QualityCheckVerdict = Literal["pass", "warn", "fail"]
AiModuleKey = Literal["module2", "module3", "module4"]
TrendDirection = Literal["up", "down", "flat", "mixed", "unknown"]
ReportFollowUpOutcome = Literal[
    "answered_from_report",
    "answered_from_dataset",
    "actionable_report_edit",
    "requires_report_revision",
    "unsupported",
]
ReportFollowUpIntentLane = Literal["explain", "analyze", "edit_presentation", "edit_analysis", "unsupported"]
ReportFollowUpScope = Literal["report_only", "current_cleaned_dataset", "requires_new_report", "unsupported"]
ReportFollowUpPersistence = Literal["none", "answer_only", "proposal_pending", "applied"]
ReportFollowUpTruthSource = Literal[
    "rendered_report",
    "computed_report",
    "methodology",
    "bounded_dataset_query",
    "semantic_model",
    "unsupported",
]
ReportFollowUpMaterialChangeLevel = Literal["none", "cosmetic", "analytical", "structural"]
ReportFollowUpConsequence = Literal["no_report_change", "proposal_only", "will_regenerate", "needs_new_report"]
ReportFollowUpEvidenceSource = Literal[
    "report_brief",
    "rendered_report",
    "computed_report_data",
    "report_quality_check",
    "methodology",
    "semantic_model",
    "dataset_query",
]
ReportFollowUpSourceClassification = Literal[
    "report_context",
    "dataset_query",
    "actionable_report_edit",
    "revision_request",
    "unsupported",
]
ReportFollowUpPromotionAction = Literal["report_revision", "new_question", "new_section"]
ReportFollowUpEditIntent = Literal[
    "change_visual",
    "add_section",
    "remove_section",
    "reorder_section",
    "retitle_section",
    "change_report_mode",
    "change_focus",
    "change_grouping",
    "change_metric",
    "change_time_grain",
    "change_narrative_tone",
    "change_report_length",
]
ReportFollowUpEditState = Literal["ready", "needs_input", "blocked"]
ReportFollowUpApplyRoute = Literal["storyboard_update", "refine", "new_question"]


class DataIssue(StrictModel):
    code: str
    title: str
    description: str
    field_name: str | None = None
    affected_fields: list[str] = Field(default_factory=list)
    severity: SeverityLevel = "warning"
    confidence: ConfidenceLevel = "medium"
    evidence: list[str] = Field(default_factory=list)
    recommended_next_action: str | None = None
    suggested_actions: list[str] = Field(default_factory=list)
    why_it_matters: str | None = None
    review_surface: str | None = None
    operator_action: str | None = None
    linked_field_names: list[str] = Field(default_factory=list)


class PrimitiveTypeCandidate(StrictModel):
    type_name: str
    parse_success_rate: float = 0.0
    evidence: list[str] = Field(default_factory=list)


class SemanticRoleHypothesis(StrictModel):
    role: SemanticRole = "unknown"
    confidence: ConfidenceLevel = "medium"
    evidence: list[str] = Field(default_factory=list)


class ValueFrequency(StrictModel):
    value: str
    count: int = 0


class ValueMapping(StrictModel):
    from_value: str
    to_value: str
    count: int = 0


class StringLengthStats(StrictModel):
    min_length: int | None = None
    max_length: int | None = None
    average_length: float | None = None


class NumericRangeStats(StrictModel):
    min_value: float | None = None
    max_value: float | None = None
    mean_value: float | None = None
    median_value: float | None = None


class DateRangeStats(StrictModel):
    min_value: str | None = None
    max_value: str | None = None
    coverage_ratio: float | None = None


class FieldProfile(StrictModel):
    name: str
    normalized_name: str
    detected_type: str
    semantic_role: SemanticRole = "unknown"
    selected_working_type: str | None = None
    null_count: int = 0
    blank_count: int = 0
    null_ratio: float = 0.0
    unique_count: int = 0
    cardinality_ratio: float = 0.0
    sample_values: list[str] = Field(default_factory=list)
    top_values: list[ValueFrequency] = Field(default_factory=list)
    primitive_type_candidates: list[PrimitiveTypeCandidate] = Field(default_factory=list)
    semantic_role_hypotheses: list[SemanticRoleHypothesis] = Field(default_factory=list)
    length_stats: StringLengthStats | None = None
    numeric_stats: NumericRangeStats | None = None
    date_stats: DateRangeStats | None = None
    warnings: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel = "medium"


class WorkbookSheetOption(StrictModel):
    name: str
    row_count: int = 0
    column_count: int = 0
    role: Literal["data", "supporting", "metadata", "other"] = "other"
    score: float = 0.0
    recommended: bool = False
    reasons: list[str] = Field(default_factory=list)


class SemanticPackValidationIssue(StrictModel):
    code: str
    severity: SeverityLevel = "warning"
    message: str
    sheet: str | None = None
    record_id: str | None = None


class SemanticPackSummary(StrictModel):
    workbook_name: str
    workbook_version: str
    subject_area_count: int = 0
    field_definition_count: int = 0
    semantic_object_count: int = 0
    semantic_field_count: int = 0
    governed_kpi_count: int = 0
    nlq_example_count: int = 0
    validation_issue_count: int = 0
    severity_counts: dict[str, int] = Field(default_factory=dict)


class SemanticPackFieldDefinition(StrictModel):
    field_id: str
    subject_area: str | None = None
    subdomain: str | None = None
    canonical_entity: str | None = None
    canonical_field_name: str
    business_label: str
    business_definition: str
    data_type: str | None = None
    semantic_role: str | None = None
    grain: str | None = None
    standard_mapping_family: str | None = None
    common_source_modules: str | None = None
    join_keys: list[str] = Field(default_factory=list)
    default_aggregation: str | None = None
    reporting_group: str | None = None
    phi_classification: str | None = None
    coverage_tier: str | None = None
    curation_priority: str | None = None
    ai_synonyms: list[str] = Field(default_factory=list)
    reporting_notes: str | None = None


class SemanticPackSemanticObject(StrictModel):
    object_id: str
    semantic_domain: str | None = None
    semantic_object_name: str
    object_type: str | None = None
    business_grain: str | None = None
    description: str
    source_entities: list[str] = Field(default_factory=list)
    source_subject_areas: list[str] = Field(default_factory=list)
    conformed_dimensions: list[str] = Field(default_factory=list)
    core_date_fields: list[str] = Field(default_factory=list)
    recommended_measures: list[str] = Field(default_factory=list)
    recommended_dimensions: list[str] = Field(default_factory=list)
    default_filters: list[str] = Field(default_factory=list)
    row_level_security_key: str | None = None
    pii_profile: str | None = None
    sample_questions: list[str] = Field(default_factory=list)
    modeling_notes: str | None = None


class SemanticPackSemanticField(StrictModel):
    semantic_field_id: str
    semantic_object_name: str
    semantic_field_name: str
    field_role: str | None = None
    display_folder: str | None = None
    business_label: str
    source_entity: str | None = None
    source_field: str | None = None
    semantic_data_type: str | None = None
    default_aggregation: str | None = None
    formula_or_mapping_logic: str | None = None
    hidden_by_default: bool = False
    pii_mask_rule: str | None = None
    common_synonyms: list[str] = Field(default_factory=list)
    example_question: str | None = None
    notes: str | None = None


class GovernedKpiDefinition(StrictModel):
    kpi_id: str
    kpi_name: str
    subject_area: str | None = None
    semantic_object_name: str | None = None
    business_definition: str
    calculation_logic: str
    numerator_definition: str | None = None
    denominator_definition: str | None = None
    default_time_grain: str | None = None
    recommended_dimensions: list[str] = Field(default_factory=list)
    common_filters: list[str] = Field(default_factory=list)
    data_quality_dependencies: list[str] = Field(default_factory=list)
    caution_notes: list[str] = Field(default_factory=list)
    example_nlq: str | None = None


class SemanticPackNlqExample(StrictModel):
    prompt_id: str
    persona: str | None = None
    subject_area: str | None = None
    natural_language_question: str
    likely_semantic_objects: list[str] = Field(default_factory=list)
    likely_kpis_or_fields: list[str] = Field(default_factory=list)
    suggested_filters: list[str] = Field(default_factory=list)
    output_shape: str | None = None
    ambiguity_notes: list[str] = Field(default_factory=list)


class SemanticPack(StrictModel):
    title: str = "SemanticPack"
    workbook_name: str
    workbook_version: str
    source_path: str | None = None
    cached_json_path: str | None = None
    workbook_notes: dict[str, str] = Field(default_factory=dict)
    subject_areas: list[str] = Field(default_factory=list)
    field_definitions: list[SemanticPackFieldDefinition] = Field(default_factory=list)
    semantic_objects: list[SemanticPackSemanticObject] = Field(default_factory=list)
    semantic_fields: list[SemanticPackSemanticField] = Field(default_factory=list)
    governed_kpis: list[GovernedKpiDefinition] = Field(default_factory=list)
    nlq_examples: list[SemanticPackNlqExample] = Field(default_factory=list)
    validation_issues: list[SemanticPackValidationIssue] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ExtractFamilyCandidate(StrictModel):
    label: str
    confidence: ConfidenceLevel = "medium"
    score: float = 0.0
    evidence: list[str] = Field(default_factory=list)


class GrainHypothesis(StrictModel):
    label: str
    confidence: ConfidenceLevel = "medium"
    evidence: list[str] = Field(default_factory=list)


class FieldSemantic(StrictModel):
    field_name: str
    label: str
    family: str
    subtype: str | None = None
    role: SemanticRole = "unknown"
    confidence: ConfidenceLevel = "medium"
    evidence: list[str] = Field(default_factory=list)
    protected: bool = False
    review_required: bool = False


class RepairAction(StrictModel):
    action_id: str
    kind: str
    category: str = "field_normalization"
    target_field: str | None = None
    description: str
    rationale: str
    confidence: ConfidenceLevel = "medium"
    requires_review: bool = True
    recommended: bool = True
    family_context: str | None = None
    downstream_impact: str | None = None
    preview_before_examples: list[str] = Field(default_factory=list)
    preview_after_examples: list[str] = Field(default_factory=list)
    preview_rows_affected: int = 0
    preview_rows_unchanged: int = 0
    preview_mapping_summary: list[ValueMapping] = Field(default_factory=list)
    preview_parse_success_before: float | None = None
    preview_parse_success_after: float | None = None
    residual_invalid_estimate: int | None = None
    issue_family: str | None = None
    operator_summary: str | None = None
    defer_consequence: str | None = None
    decision_mode: RepairDecisionMode = "apply_defer"
    recommended_modeling_status: ModelingStatus | None = None
    allowed_modeling_statuses: list[ModelingStatus] = Field(default_factory=list)
    missingness_evidence: "MissingnessEvidence | None" = None
    params: dict[str, Any] = Field(default_factory=dict)


class IngestionAudit(StrictModel):
    file_type: str
    selected_sheet: str | None = None
    suggested_data_sheet: str | None = None
    supporting_sheets: list[str] = Field(default_factory=list)
    sheet_selection_confidence: ConfidenceLevel = "medium"
    available_sheets: list[WorkbookSheetOption] = Field(default_factory=list)
    header_confidence: ConfidenceLevel = "medium"
    header_confidence_reasons: list[str] = Field(default_factory=list)
    parse_warnings: list[str] = Field(default_factory=list)
    unnamed_columns: list[str] = Field(default_factory=list)
    duplicate_columns: list[str] = Field(default_factory=list)
    detected_table_shape: str = "single_table"
    row_count: int = 0
    column_count: int = 0
    semantic_pack_candidate: bool = False
    semantic_pack_summary: SemanticPackSummary | None = None


class IngestionPreview(StrictModel):
    title: str = "IngestionPreview"
    file_type: str
    selected_sheet: str | None = None
    suggested_data_sheet: str | None = None
    supporting_sheets: list[str] = Field(default_factory=list)
    selection_confidence: ConfidenceLevel = "medium"
    available_sheets: list[WorkbookSheetOption] = Field(default_factory=list)
    parse_warnings: list[str] = Field(default_factory=list)
    profileable: bool = True
    blocked: bool = False
    notes: list[str] = Field(default_factory=list)
    semantic_pack_candidate: bool = False
    semantic_pack_summary: SemanticPackSummary | None = None
    generated_at: str = Field(default_factory=utc_now_iso)


class DuplicateBurden(StrictModel):
    duplicate_row_count: int = 0
    duplicate_row_ratio: float = 0.0


class NullBurden(StrictModel):
    null_cell_count: int = 0
    total_cell_count: int = 0
    null_cell_ratio: float = 0.0


class ReportSuitability(StrictModel):
    analysis_type: AnalysisType
    status: SuitabilityStatus = "limited"
    reasons: list[str] = Field(default_factory=list)


class DatasetSummary(StrictModel):
    candidate_measures: list[str] = Field(default_factory=list)
    candidate_dimensions: list[str] = Field(default_factory=list)
    candidate_time_fields: list[str] = Field(default_factory=list)
    candidate_keys: list[str] = Field(default_factory=list)
    candidate_key_evidence: list[str] = Field(default_factory=list)
    duplicate_burden: DuplicateBurden = Field(default_factory=DuplicateBurden)
    null_burden: NullBurden = Field(default_factory=NullBurden)
    time_coverage_note: str | None = None
    report_archetype_hints: list[str] = Field(default_factory=list)
    top_opportunities: list[str] = Field(default_factory=list)


class ShapeHypotheses(StrictModel):
    grain_guess: str
    entity_guess: str | None = None
    candidate_primary_key: str | None = None
    candidate_composite_key: list[str] = Field(default_factory=list)
    time_series_readiness: SuitabilityStatus = "limited"
    report_suitability: list[ReportSuitability] = Field(default_factory=list)


class DomainHypothesis(StrictModel):
    label: str
    confidence: ConfidenceLevel = "medium"
    evidence: list[str] = Field(default_factory=list)


class RepairHandoff(StrictModel):
    safe_recommendations: list[RepairAction] = Field(default_factory=list)
    review_required: list[RepairAction] = Field(default_factory=list)
    blocked_items: list[str] = Field(default_factory=list)
    ambiguous_items: list[str] = Field(default_factory=list)
    do_not_auto_apply_notes: list[str] = Field(default_factory=list)
    operator_questions: list[str] = Field(default_factory=list)
    risk_if_deferred: list[str] = Field(default_factory=list)


class RepairStrategyTheme(StrictModel):
    title: str
    summary: str
    action_ids: list[str] = Field(default_factory=list)


class ReadinessDecision(StrictModel):
    status: ReadinessStatus = "needs_review"
    reasons: list[str] = Field(default_factory=list)


class ConfidenceSummary(StrictModel):
    observed_facts: list[str] = Field(default_factory=list)
    inferred_hypotheses: list[str] = Field(default_factory=list)
    unresolved_ambiguities: list[str] = Field(default_factory=list)


class MissingnessEvidence(StrictModel):
    null_ratio: float = 0.0
    null_count: int = 0
    blank_count: int = 0
    non_null_examples: list[str] = Field(default_factory=list)
    downstream_risk: str | None = None


class RepairActionDecision(StrictModel):
    action_id: str
    decision: RepairDecision | None = None
    modeling_status: ModelingStatus | None = None


class RunState(StrictModel):
    title: str = "RunState"
    session_id: str
    module: Literal["upload", "repair", "intent", "contract", "report"] = "upload"
    status: RunStateStatus = "idle"
    module1_status: Literal["idle", "uploaded", "profiled", "blocked"] = "idle"
    repair_strategy_status: RepairStrategyRunStatus = "pending"
    repair_execution_status: RepairStrategyRunStatus = "pending"
    report_contract_status: ReportContractStatus = "pending"
    progress_phase: str | None = None
    started_at: str | None = None
    last_error: str | None = None
    retry_hint: str | None = None
    detail: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class DatasetProfile(StrictModel):
    title: str = "DatasetProfile"
    session_id: str
    dataset_name: str
    preferred_domain: DomainPreference = "auto"
    resolved_domain: str | None = None
    resolved_entity: str | None = None
    domain_resolution_summary: str | None = None
    domain_resolution_confidence: ConfidenceLevel = "medium"
    domain_resolution_reasons: list[str] = Field(default_factory=list)
    auto_lens_applied: bool = False
    row_count: int
    column_count: int
    duplicate_row_count: int = 0
    quality_score: float = 0.0
    grain_guess: str
    extract_family: str = "unknown_healthcare_extract"
    row_meaning: str = "one row per record"
    candidate_measures: list[str] = Field(default_factory=list)
    candidate_dimensions: list[str] = Field(default_factory=list)
    candidate_time_fields: list[str] = Field(default_factory=list)
    domain_hypothesis_labels: list[str] = Field(default_factory=list)
    fields: list[FieldProfile] = Field(default_factory=list)
    issues: list[DataIssue] = Field(default_factory=list)
    ingestion_audit: IngestionAudit
    dataset_summary: DatasetSummary
    field_profiles: list[FieldProfile] = Field(default_factory=list)
    quality_findings: list[DataIssue] = Field(default_factory=list)
    shape_hypotheses: ShapeHypotheses
    domain_hypotheses: list[DomainHypothesis] = Field(default_factory=list)
    extract_family_candidates: list[ExtractFamilyCandidate] = Field(default_factory=list)
    grain_hypotheses_ranked: list[GrainHypothesis] = Field(default_factory=list)
    field_semantics: list[FieldSemantic] = Field(default_factory=list)
    protected_fields: list[str] = Field(default_factory=list)
    repair_handoff: RepairHandoff = Field(default_factory=RepairHandoff)
    readiness_decision: ReadinessDecision = Field(default_factory=ReadinessDecision)
    confidence_summary: ConfidenceSummary = Field(default_factory=ConfidenceSummary)
    clarification_needed: bool = False
    clarification_questions: list[str] = Field(default_factory=list)
    operator_brief: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class DataQualityRepairPlan(StrictModel):
    title: str = "DataQualityRepairPlan"
    session_id: str
    dataset_name: str
    quality_score_before: float
    quality_score_after_estimate: float
    strategy_status: RepairStrategyRunStatus = "pending"
    preferred_strategy_provider: str | None = None
    preferred_strategy_model: str | None = None
    strategy_provider: str | None = None
    strategy_model: str | None = None
    strategy_fallback_reason: str | None = None
    strategy_retry_hint: str | None = None
    strategy_input_tokens: int | None = None
    strategy_output_tokens: int | None = None
    strategy_total_tokens: int | None = None
    strategy_estimated_cost_usd: float | None = None
    strategy_summary: list[str] = Field(default_factory=list)
    strategy_themes: list[RepairStrategyTheme] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)
    actions: list[RepairAction] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    low_confidence_notes: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class TransformationLogEntry(StrictModel):
    title: str = "TransformationLogEntry"
    timestamp: str = Field(default_factory=utc_now_iso)
    action_id: str
    kind: str
    category: str = "field_normalization"
    field_name: str | None = None
    description: str
    applied: bool
    approved: bool = False
    status: RepairExecutionStatus = "skipped"
    before_sample: list[str] = Field(default_factory=list)
    after_sample: list[str] = Field(default_factory=list)
    mapping_summary: list[ValueMapping] = Field(default_factory=list)
    rows_changed: int = 0
    rows_unchanged: int = 0
    parse_success_before: float | None = None
    parse_success_after: float | None = None
    residual_invalid_count: int | None = None
    final_working_type: str | None = None
    downstream_impact: str | None = None
    requires_review: bool = True
    operator_decision: RepairOperatorOutcome = "apply"
    resolution_label: str | None = None
    modeling_status: ModelingStatus | None = None
    approved_by: str = "user"


class RepairExecutionReceiptEntry(StrictModel):
    action_id: str
    kind: str
    category: str = "field_normalization"
    field_name: str | None = None
    description: str
    approved: bool = False
    status: RepairExecutionStatus = "skipped"
    before_examples: list[str] = Field(default_factory=list)
    after_examples: list[str] = Field(default_factory=list)
    mapping_summary: list[ValueMapping] = Field(default_factory=list)
    rows_changed: int = 0
    rows_unchanged: int = 0
    parse_success_before: float | None = None
    parse_success_after: float | None = None
    residual_invalid_count: int | None = None
    final_working_type: str | None = None
    downstream_impact: str | None = None
    requires_review: bool = True
    operator_decision: RepairOperatorOutcome = "apply"
    operator_summary: str | None = None
    defer_consequence: str | None = None
    resolution_label: str | None = None
    modeling_status: ModelingStatus | None = None


class RepairExecutionReceipt(StrictModel):
    title: str = "RepairExecutionReceipt"
    session_id: str
    total_rows: int = 0
    approved_action_ids: list[str] = Field(default_factory=list)
    applied_action_ids: list[str] = Field(default_factory=list)
    deferred_action_ids: list[str] = Field(default_factory=list)
    skipped_action_ids: list[str] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)
    entries: list[RepairExecutionReceiptEntry] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class SchemaDiffEntry(StrictModel):
    field_name: str
    change_type: Literal["type_changed", "excluded", "protected", "preserved"]
    before_type: str | None = None
    after_type: str | None = None
    details: str | None = None


class WorkingFieldSummary(StrictModel):
    name: str
    source_field: str | None = None
    working_type: str
    safe_for_modeling: bool = True
    protected: bool = False
    excluded: bool = False
    classification: WorkingFieldClassification = "safe"
    usability_decision: ModelingStatus | None = None
    role_hint: SemanticRole = "unknown"
    notes: list[str] = Field(default_factory=list)
    classification_reason: str | None = None
    downstream_note: str | None = None


class WorkingLayerSummary(StrictModel):
    title: str = "WorkingLayerSummary"
    session_id: str
    dataset_name: str
    cleaned_dataset_version_id: str | None = None
    row_count: int = 0
    column_count: int = 0
    schema_diff: list[SchemaDiffEntry] = Field(default_factory=list)
    protected_fields: list[str] = Field(default_factory=list)
    excluded_fields: list[str] = Field(default_factory=list)
    modeling_safe_fields: list[str] = Field(default_factory=list)
    restricted_fields: list[str] = Field(default_factory=list)
    fields: list[WorkingFieldSummary] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ResidualRiskItem(StrictModel):
    code: str
    severity: SeverityLevel = "warning"
    title: str
    description: str
    affected_fields: list[str] = Field(default_factory=list)
    why_it_matters: str | None = None
    next_review_surface: str | None = None


class ResidualRiskSummary(StrictModel):
    title: str = "ResidualRiskSummary"
    session_id: str
    status: ReadinessStatus = "needs_review"
    summary: list[str] = Field(default_factory=list)
    items: list[ResidualRiskItem] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class WorkingLayerPreviewFilter(StrictModel):
    key: str
    label: str
    count: int = 0


class WorkingLayerPreviewRow(StrictModel):
    row_index: int
    changed: bool = False
    changed_fields: list[str] = Field(default_factory=list)
    action_ids: list[str] = Field(default_factory=list)
    values: dict[str, Any] = Field(default_factory=dict)


class WorkingLayerPreview(StrictModel):
    title: str = "WorkingLayerPreview"
    session_id: str
    cleaned_dataset_version_id: str | None = None
    row_count: int = 0
    changed_row_count: int = 0
    sample_size: int = 0
    truncated: bool = False
    null_export_behavior: str = "blank_csv"
    sample_strategy: str = "Changed rows are sampled first, followed by unchanged context rows."
    mode: Literal["all", "changed_only"] = "all"
    active_action_id: str | None = None
    active_field_name: str | None = None
    empty_reason: str | None = None
    visible_columns: list[str] = Field(default_factory=list)
    rows: list[WorkingLayerPreviewRow] = Field(default_factory=list)
    action_filters: list[WorkingLayerPreviewFilter] = Field(default_factory=list)
    field_filters: list[WorkingLayerPreviewFilter] = Field(default_factory=list)
    deferred_action_ids: list[str] = Field(default_factory=list)
    deferred_summary: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class CleanedDatasetVersion(StrictModel):
    title: str = "CleanedDatasetVersion"
    session_id: str
    version_id: str
    source_upload_name: str
    cleaned_path: str
    row_count: int
    column_count: int
    applied_actions: list[str] = Field(default_factory=list)
    excluded_fields: list[str] = Field(default_factory=list)
    protected_fields: list[str] = Field(default_factory=list)
    safe_for_modeling_fields: list[str] = Field(default_factory=list)
    restricted_fields: list[str] = Field(default_factory=list)
    readiness: ReadinessStatus = "needs_review"
    created_at: str = Field(default_factory=utc_now_iso)


class SemanticField(StrictModel):
    name: str
    business_name: str
    role: Literal["measure", "dimension", "time", "identifier", "text"]
    description: str
    aliases: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel = "medium"
    time_grain: str | None = None
    is_kpi_candidate: bool = False
    aggregation_family: MetricAggregationFamily = "non_aggregatable"
    allowed_aggregations: list[MetricAggregation] = Field(default_factory=list)
    preferred_aggregation: MetricAggregation | None = None
    metric_eligibility: MetricEligibility = "restricted"
    distribution_only: bool = False
    governed_field_id: str | None = None
    governed_object_name: str | None = None
    phi_classification: str | None = None
    coverage_tier: str | None = None
    curation_priority: str | None = None


class KPIRegistryCandidate(StrictModel):
    title: str = "KPIRegistryCandidate"
    name: str
    description: str
    formula_hint: str
    source_fields: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel = "medium"


class DerivedMetricDefinition(StrictModel):
    metric_id: str
    title: str
    description: str
    formula_kind: DerivedMetricFormulaKind
    formula_hint: str
    source_fields: list[str] = Field(default_factory=list)
    source_field_map: dict[str, str] = Field(default_factory=dict)
    required_roles: list[str] = Field(default_factory=list)
    supported_domains: list[str] = Field(default_factory=list)
    question_aliases: list[str] = Field(default_factory=list)
    match_values: list[str] = Field(default_factory=list)
    confidence: ConfidenceLevel = "medium"
    unit: str | None = None
    aggregation: str = "average"
    time_field: str | None = None
    ambiguity_notes: list[str] = Field(default_factory=list)
    exclusion_rules: list[str] = Field(default_factory=list)


SemanticBenchmarkPolicyStatus = Literal["available", "needs_input", "unsupported"]


class SemanticBenchmarkPolicy(StrictModel):
    metric_key: str
    metric_label: str
    benchmark_family: str
    status: SemanticBenchmarkPolicyStatus = "unsupported"
    target_hint: str | None = None
    target_value: float | None = None
    lower_bound_value: float | None = None
    upper_bound_value: float | None = None
    rationale: str


class SemanticModel(StrictModel):
    title: str = "SemanticModel"
    session_id: str
    dataset_name: str
    entity_name: str
    grain: str
    dimensions: list[SemanticField] = Field(default_factory=list)
    measures: list[SemanticField] = Field(default_factory=list)
    time_fields: list[SemanticField] = Field(default_factory=list)
    kpi_candidates: list[KPIRegistryCandidate] = Field(default_factory=list)
    derived_metrics: list[DerivedMetricDefinition] = Field(default_factory=list)
    concept_aliases: dict[str, list[str]] = Field(default_factory=dict)
    benchmark_policies: list[SemanticBenchmarkPolicy] = Field(default_factory=list)
    supportability_notes: list[str] = Field(default_factory=list)
    semantic_pack_name: str | None = None
    semantic_pack_applied: bool = False
    semantic_pack_match_count: int = 0
    semantic_pack_objects: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ReportFilterSelection(StrictModel):
    field_name: str
    operator: Literal["equals", "in"] = "equals"
    values: list[str] = Field(default_factory=list)


class VisualChoiceCandidate(StrictModel):
    kind: ReportVisualKind
    reason: str
    confidence: ConfidenceLevel = "medium"
    tier: VisualChoiceTier = "curated"
    validation_rationale: str | None = None
    renderer_family: str | None = None
    supports_chart: bool = False
    supports_table: bool = False


class StoryboardBlock(StrictModel):
    block_id: str
    title: str
    question_answered: str
    metric_kind: MetricKind = "raw"
    metric_id: str | None = None
    formula_hint: str | None = None
    unit: str | None = None
    primary_measure: str | None = None
    comparison_measure: str | None = None
    preferred_aggregation: MetricAggregation | None = None
    grouping_dimension: str | None = None
    time_field: str | None = None
    breakout_dimension: str | None = None
    top_n: int | None = None
    filters: list[ReportFilterSelection] = Field(default_factory=list)
    recommended_visual: ReportVisualKind
    visual_candidates: list[VisualChoiceCandidate] = Field(default_factory=list)
    curated_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    advanced_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    selection_reason: str
    visual_validation_notes: list[str] = Field(default_factory=list)
    status: StoryboardBlockStatus = "draft"


class SuggestedReportQuestion(StrictModel):
    question: str
    why_it_matters: str
    primary_metric_kind: MetricKind = "raw"
    primary_metric_id: str | None = None
    primary_measure: str | None = None
    evidence_fields: list[str] = Field(default_factory=list)
    evidence_metric_id: str | None = None
    grounding_confidence: ConfidenceLevel = "medium"
    uses_derived_metric: bool = False
    suggested_section_intent: str | None = None
    suggested_visual_families: list[str] = Field(default_factory=list)
    reportability_score: float = 0.0
    suggestion_batch_id: str | None = None
    default_decision_summary: str
    default_story_title: str
    default_analysis_type: AnalysisType = "summary"
    default_report_mode: ReportMode = "executive"


class ReportIntent(StrictModel):
    title: str = "ReportIntent"
    session_id: str
    status: ReportContractStatus = "pending"
    raw_prompt: str = ""
    operator_question: str
    decision_summary: str
    story_title: str | None = None
    audience: ReportAudience = "general"
    report_mode: ReportMode = "executive"
    analysis_type: AnalysisType = "summary"
    what_i_heard: list[str] = Field(default_factory=list)
    what_will_be_built: list[str] = Field(default_factory=list)
    what_still_needs_your_answer: list[str] = Field(default_factory=list)
    suggested_questions: list[SuggestedReportQuestion] = Field(default_factory=list)
    resolved_domain: str | None = None
    resolved_entity: str | None = None
    domain_resolution_summary: str | None = None
    domain_resolution_confidence: ConfidenceLevel = "medium"
    domain_resolution_reasons: list[str] = Field(default_factory=list)
    auto_lens_applied: bool = False
    semantic_model_explainer: str | None = None
    quality_notes: list[str] = Field(default_factory=list)
    preferred_strategy_provider: str | None = None
    preferred_strategy_model: str | None = None
    strategy_provider: str | None = None
    strategy_model: str | None = None
    strategy_fallback_reason: str | None = None
    strategy_retry_hint: str | None = None
    strategy_input_tokens: int | None = None
    strategy_output_tokens: int | None = None
    strategy_total_tokens: int | None = None
    strategy_estimated_cost_usd: float | None = None
    generated_at: str = Field(default_factory=utc_now_iso)


class ReportStoryboard(StrictModel):
    title: str = "ReportStoryboard"
    session_id: str
    status: ReportContractStatus = "pending"
    story_title: str
    subtitle: str | None = None
    entity_name: str
    grain: str
    report_mode: ReportMode = "executive"
    blocks: list[StoryboardBlock] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    follow_up_answers: dict[str, str] = Field(default_factory=dict)
    caveats: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ReportContract(StrictModel):
    title: str = "ReportContract"
    session_id: str
    status: ReportContractStatus = "pending"
    raw_prompt: str = ""
    entity_name: str
    grain: str
    safe_fields: list[str] = Field(default_factory=list)
    business_question: str
    decision_summary: str | None = None
    story_title: str | None = None
    audience: ReportAudience = "general"
    report_mode: ReportMode = "executive"
    analysis_type: AnalysisType = "summary"
    recommended_archetype: str
    primary_metric_kind: MetricKind = "raw"
    primary_metric_id: str | None = None
    primary_formula_hint: str | None = None
    primary_metric_unit: str | None = None
    primary_measure: str | None = None
    comparison_measure: str | None = None
    primary_dimension: str | None = None
    primary_time_field: str | None = None
    what_i_heard: list[str] = Field(default_factory=list)
    what_will_be_built: list[str] = Field(default_factory=list)
    what_still_needs_your_answer: list[str] = Field(default_factory=list)
    suggested_questions: list[SuggestedReportQuestion] = Field(default_factory=list)
    resolved_domain: str | None = None
    resolved_entity: str | None = None
    domain_resolution_summary: str | None = None
    domain_resolution_confidence: ConfidenceLevel = "medium"
    domain_resolution_reasons: list[str] = Field(default_factory=list)
    auto_lens_applied: bool = False
    analysis_blocks: list[StoryboardBlock] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    follow_up_answers: dict[str, str] = Field(default_factory=dict)
    caveats: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    preferred_strategy_provider: str | None = None
    preferred_strategy_model: str | None = None
    strategy_provider: str | None = None
    strategy_model: str | None = None
    strategy_fallback_reason: str | None = None
    strategy_retry_hint: str | None = None
    strategy_input_tokens: int | None = None
    strategy_output_tokens: int | None = None
    strategy_total_tokens: int | None = None
    strategy_estimated_cost_usd: float | None = None
    generated_at: str = Field(default_factory=utc_now_iso)


class IntentBrief(StrictModel):
    title: str = "IntentBrief"
    session_id: str
    raw_prompt: str
    audience: ReportAudience = "general"
    tone: Literal["concise", "neutral", "advisory", "detailed"] = "neutral"
    analysis_type: AnalysisType = "summary"
    success_question: str
    constraints: list[str] = Field(default_factory=list)
    follow_up_needed: bool = False
    recommended_archetypes: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class MetricSpec(StrictModel):
    name: str
    metric_key: str | None = None
    description: str
    metric_kind: MetricKind = "raw"
    metric_id: str | None = None
    semantic_group: str | None = None
    source_fields: list[str] = Field(default_factory=list)
    source_field_map: dict[str, str] = Field(default_factory=dict)
    match_values: list[str] = Field(default_factory=list)
    aggregation: MetricAggregation
    formula_kind: DerivedMetricFormulaKind | None = None
    formula: str | None = None
    unit: str | None = None
    exclusion_rules: list[str] = Field(default_factory=list)
    aggregation_reason: str | None = None
    semantic_validity: MetricSemanticValidity = "valid"
    selection_confidence: ConfidenceLevel = "medium"


class VisualSpec(StrictModel):
    title: str
    kind: ReportVisualKind
    section_id: str | None = None
    question_answered: str | None = None
    metric_names: list[str] = Field(default_factory=list)
    dimension_names: list[str] = Field(default_factory=list)
    grouping: str | None = None
    breakout: str | None = None
    sort_rule: str | None = None
    top_n: int | None = None
    filters: list[ReportFilterSelection] = Field(default_factory=list)
    visual_rationale: str | None = None
    visual_candidates: list[VisualChoiceCandidate] = Field(default_factory=list)
    curated_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    advanced_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    selected_visual: ReportVisualKind | None = None
    series_key: str | None = None
    size_key: str | None = None
    color_key: str | None = None
    target_key: str | None = None
    lower_bound_key: str | None = None
    upper_bound_key: str | None = None
    stack_mode: str | None = None
    orientation: str | None = None
    time_grain: str | None = None
    sort_key: str | None = None
    visual_selection_reason: str | None = None
    validation_status: VisualValidationStatus = "validated"
    validation_notes: list[str] = Field(default_factory=list)
    renderer_family: str | None = None
    supports_chart: bool = False
    supports_table: bool = False
    is_selected: bool = False
    notes: list[str] = Field(default_factory=list)
    context_note: str | None = None
    limit: int = 8


class SectionSpec(StrictModel):
    section_id: str
    section_type: str = "analysis"
    surface: SectionSurface = "report"
    title: str
    objective: str
    question_answered: str | None = None
    why_this_section_exists: str | None = None
    audience_fit: ReportMode = "executive"
    relevance_score: float = 0.0
    question_match_score: float = 0.0
    relevance_reason: str | None = None
    semantic_group: str | None = None
    selected_visual: ReportVisualKind | None = None
    visual_candidates: list[VisualChoiceCandidate] = Field(default_factory=list)
    curated_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    advanced_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    visual_selection_reason: str | None = None
    metrics: list[MetricSpec] = Field(default_factory=list)
    visuals: list[VisualSpec] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class ReportPlan(StrictModel):
    title: str = "ReportPlan"
    session_id: str
    archetype: str
    audience_mode: Literal["executive", "analyst"] = "executive"
    report_mode: ReportMode = "executive"
    story_title: str | None = None
    story_subtitle: str | None = None
    primary_metric_kind: MetricKind = "raw"
    primary_metric_id: str | None = None
    primary_formula_hint: str | None = None
    primary_metric_unit: str | None = None
    primary_measure: str | None = None
    comparison_measure: str | None = None
    primary_dimension: str | None = None
    primary_time_field: str | None = None
    fallback_reason: str | None = None
    sections: list[SectionSpec] = Field(default_factory=list)
    narrative_goals: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ComputedMetric(StrictModel):
    name: str
    metric_key: str | None = None
    value: float | None = None
    unit: str | None = None
    context: str | None = None
    metric_kind: MetricKind = "raw"
    metric_id: str | None = None
    semantic_group: str | None = None
    formula_kind: DerivedMetricFormulaKind | None = None
    formula: str | None = None
    source_fields: list[str] = Field(default_factory=list)
    aggregation: MetricAggregation | None = None
    grain_note: str | None = None
    valid_row_count: int | None = None
    excluded_row_count: int | None = None
    aggregation_reason: str | None = None
    semantic_validity: MetricSemanticValidity = "valid"
    selection_confidence: ConfidenceLevel = "medium"


class ComputedVisualData(StrictModel):
    title: str
    kind: ReportVisualKind
    section_id: str | None = None
    question_answered: str | None = None
    visual_rationale: str | None = None
    context_note: str | None = None
    grain_note: str | None = None
    x_key: str | None = None
    y_keys: list[str] = Field(default_factory=list)
    series_key: str | None = None
    size_key: str | None = None
    color_key: str | None = None
    target_key: str | None = None
    lower_bound_key: str | None = None
    upper_bound_key: str | None = None
    stack_mode: str | None = None
    orientation: str | None = None
    time_grain: str | None = None
    sort_key: str | None = None
    top_n: int | None = None
    visual_selection_reason: str | None = None
    validation_status: VisualValidationStatus = "validated"
    validation_notes: list[str] = Field(default_factory=list)
    visual_candidates: list[VisualChoiceCandidate] = Field(default_factory=list)
    curated_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    advanced_validated_visuals: list[VisualChoiceCandidate] = Field(default_factory=list)
    renderer_family: str | None = None
    supports_chart: bool = False
    supports_table: bool = False
    is_selected: bool = False
    rows: list[dict[str, Any]] = Field(default_factory=list)


ReportSectionMetricShape = Literal[
    "scalar",
    "ranked",
    "multi_series",
    "trend",
    "distribution",
    "composition",
    "relationship",
    "process",
    "table",
    "unknown",
]
ReportSectionCapabilityAvailability = Literal["available", "needs_input", "unsupported"]
ThresholdPolicySource = Literal["computed_visual", "semantic_policy", "user_input", "none"]


class SectionActionCapabilities(StrictModel):
    metric_shape: ReportSectionMetricShape = "unknown"
    current_visual_kind: ReportVisualKind | None = None
    current_visual_family: str | None = None
    supported_visual_families: list[str] = Field(default_factory=list)
    supports_cosmetic_visual_swap: bool = False
    benchmark_status: ReportSectionCapabilityAvailability = "unsupported"
    threshold_policy_source: ThresholdPolicySource = "none"
    traffic_light_status: ReportSectionCapabilityAvailability = "unsupported"
    capability_notes: list[str] = Field(default_factory=list)


class ComputedSectionData(StrictModel):
    section_id: str
    title: str
    section_type: str = "analysis"
    question_answered: str | None = None
    why_this_section_exists: str | None = None
    audience_fit: ReportMode = "executive"
    relevance_score: float = 0.0
    question_match_score: float = 0.0
    relevance_reason: str | None = None
    semantic_group: str | None = None
    metrics: list[ComputedMetric] = Field(default_factory=list)
    visuals: list[ComputedVisualData] = Field(default_factory=list)
    primary_value: float | None = None
    primary_unit: str | None = None
    top_segment_label: str | None = None
    top_segment_value: float | None = None
    trend_direction: TrendDirection = "unknown"
    notable_comparisons: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)
    key_facts: list[str] = Field(default_factory=list)
    narrative: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    evidence_rows: list[dict[str, Any]] = Field(default_factory=list)
    action_capabilities: SectionActionCapabilities = Field(default_factory=SectionActionCapabilities)


class ComputedReportData(StrictModel):
    title: str = "ComputedReportData"
    session_id: str
    report_mode: ReportMode = "executive"
    metrics: list[ComputedMetric] = Field(default_factory=list)
    visuals: list[ComputedVisualData] = Field(default_factory=list)
    sections: list[ComputedSectionData] = Field(default_factory=list)
    narrative_summary: list[str] = Field(default_factory=list)
    formula_notes: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class RenderedBlock(StrictModel):
    kind: str
    title: str
    body: dict[str, Any] = Field(default_factory=dict)


class ExportArtifact(StrictModel):
    title: str = "ExportArtifact"
    format: ExportFormat
    file_path: str
    file_name: str
    mime_type: str
    size_bytes: int | None = None
    created_at: str = Field(default_factory=utc_now_iso)


class RefinementRecord(StrictModel):
    title: str = "RefinementRecord"
    instruction: str
    scope: RefinementScope = "full_report"
    recomputed: bool = False
    updated_prompt: str | None = None
    result_summary: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class ReportBriefSection(StrictModel):
    section_id: str
    title: str
    section_type: str = "analysis"
    question_answered: str | None = None
    why_this_section_exists: str | None = None
    audience_fit: ReportMode = "executive"
    relevance_score: float = 0.0
    relevance_reason: str | None = None
    visual_strategy: str | None = None
    metric_focus: list[str] = Field(default_factory=list)
    narrative_goal: str | None = None
    what_the_data_says: str | None = None
    what_it_suggests: str | None = None
    why_it_matters_now: str | None = None
    narrative_paragraphs: list[str] = Field(default_factory=list)
    insight_claims: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)


class ReportBrief(StrictModel):
    title: str = "ReportBrief"
    session_id: str
    report_mode: ReportMode = "executive"
    executive_thesis: str | None = None
    audience_summary: str | None = None
    executive_summary: list[str] = Field(default_factory=list)
    implications: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    watchouts: list[str] = Field(default_factory=list)
    operational_summary: list[str] = Field(default_factory=list)
    bottlenecks: list[str] = Field(default_factory=list)
    key_changes: list[str] = Field(default_factory=list)
    intervention_guidance: list[str] = Field(default_factory=list)
    analyst_findings: list[str] = Field(default_factory=list)
    driver_hypotheses: list[str] = Field(default_factory=list)
    next_questions: list[str] = Field(default_factory=list)
    sections: list[ReportBriefSection] = Field(default_factory=list)
    quality_notes: list[str] = Field(default_factory=list)
    reviewer_pass_applied: bool = False
    reviewer_focus: list[str] = Field(default_factory=list)
    reviewer_summary: list[str] = Field(default_factory=list)
    preferred_strategy_provider: str | None = None
    preferred_strategy_model: str | None = None
    strategy_provider: str | None = None
    strategy_model: str | None = None
    strategy_fallback_reason: str | None = None
    strategy_retry_hint: str | None = None
    strategy_retry_attempts: int | None = None
    strategy_input_tokens: int | None = None
    strategy_output_tokens: int | None = None
    strategy_total_tokens: int | None = None
    strategy_estimated_cost_usd: float | None = None
    generated_at: str = Field(default_factory=utc_now_iso)


class ReportGenerationRun(StrictModel):
    title: str = "ReportGenerationRun"
    session_id: str
    status: ReportGenerationRunStatus = "idle"
    current_stage: ReportGenerationStage | None = None
    detail: list[str] = Field(default_factory=list)
    started_at: str | None = None
    completed_at: str | None = None
    auto_revised: bool = False
    issues: list[str] = Field(default_factory=list)
    preferred_provider: str | None = None
    preferred_model: str | None = None
    effective_provider: str | None = None
    effective_model: str | None = None
    fallback_reason: str | None = None
    retry_hint: str | None = None
    retry_attempts: int = 0
    runtime_event: str | None = None
    last_progress_at: str | None = None
    last_stage_change_at: str | None = None
    last_runtime_event_at: str | None = None
    active_operation: str | None = None
    attempt_number: int = 0
    attempt_started_at: str | None = None
    attempt_deadline_at: str | None = None
    generation_token: str | None = None
    recovery_count: int = 0
    stale_reason: str | None = None
    watchdog_status: ReportGenerationWatchdogStatus = "healthy"


class ReportStatusSnapshot(StrictModel):
    session: SessionState
    run_state: RunState | None = None
    report_generation_run: ReportGenerationRun | None = None


class ModuleAiUsageSummary(StrictModel):
    module_key: AiModuleKey
    provider: str | None = None
    model: str | None = None
    request_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float | None = None
    usage_available: bool = False
    notes: list[str] = Field(default_factory=list)


class AiRuntimeMetadata(StrictModel):
    title: str = "AiRuntimeMetadata"
    launcher_selection: str | None = None
    selection_source: str | None = None
    desired_module_provider_map: dict[str, str] = Field(default_factory=dict)
    desired_module_model_map: dict[str, str] = Field(default_factory=dict)
    module_provider_map: dict[str, str] = Field(default_factory=dict)
    module_model_map: dict[str, str] = Field(default_factory=dict)
    module_fallback_reason_map: dict[str, str] = Field(default_factory=dict)
    module_fallback_confirmed_map: dict[str, bool] = Field(default_factory=dict)
    module_retry_hint_map: dict[str, str] = Field(default_factory=dict)
    actual_usage_by_module: list[ModuleAiUsageSummary] = Field(default_factory=list)
    actual_estimated_cost: float | None = None
    cost_notes: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=utc_now_iso)


class ReportQualityCheckItem(StrictModel):
    check_id: str
    verdict: QualityCheckVerdict = "pass"
    title: str
    summary: str
    detail: str | None = None
    section_id: str | None = None
    fix_suggestion: str | None = None
    auto_fixable: bool = False
    fix_scope: str | None = None


class ReportQualityCheck(StrictModel):
    title: str = "ReportQualityCheck"
    session_id: str
    verdict: QualityCheckVerdict = "warn"
    score: float = 0.0
    checks: list[ReportQualityCheckItem] = Field(default_factory=list)
    auto_fixes_applied: list[str] = Field(default_factory=list)
    repair_scopes_applied: list[str] = Field(default_factory=list)
    reviewer_pass_applied: bool = False
    reviewer_summary: list[str] = Field(default_factory=list)
    open_issues: list[str] = Field(default_factory=list)
    grounding_notes: list[str] = Field(default_factory=list)
    export_blocked: bool = False
    generated_at: str = Field(default_factory=utc_now_iso)


class RenderedReport(StrictModel):
    title: str = "RenderedReport"
    session_id: str
    report_mode: ReportMode = "executive"
    archetype: str | None = None
    template_variant: str | None = None
    title_text: str
    subtitle: str | None = None
    blocks: list[RenderedBlock] = Field(default_factory=list)
    revision_count: int = 0
    export_ready: bool = False
    export_artifacts: list[ExportArtifact] = Field(default_factory=list)


class AuditMethodologySummary(StrictModel):
    title: str = "AuditMethodologySummary"
    session_id: str
    raw_dataset_path: str | None = None
    cleaned_dataset_path: str | None = None
    lineage_summary: list[str] = Field(default_factory=list)
    profile_highlights: list[str] = Field(default_factory=list)
    resolved_domain: str | None = None
    resolved_entity: str | None = None
    domain_resolution_summary: str | None = None
    domain_resolution_reasons: list[str] = Field(default_factory=list)
    repair_summary: list[str] = Field(default_factory=list)
    excluded_fields: list[str] = Field(default_factory=list)
    semantic_confidence_notes: list[str] = Field(default_factory=list)
    intent_summary: list[str] = Field(default_factory=list)
    report_contract_summary: list[str] = Field(default_factory=list)
    report_storyboard_summary: list[str] = Field(default_factory=list)
    report_plan_summary: list[str] = Field(default_factory=list)
    refinement_summary: list[str] = Field(default_factory=list)
    refinement_history: list[str] = Field(default_factory=list)
    export_summary: list[str] = Field(default_factory=list)
    evaluation_summary: list[str] = Field(default_factory=list)
    metric_definitions: list[str] = Field(default_factory=list)
    formula_drilldown: list[str] = Field(default_factory=list)
    render_highlights: list[str] = Field(default_factory=list)
    deterministic_boundary: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)
    report_qc_summary: list[str] = Field(default_factory=list)
    qc_auto_fix_summary: list[str] = Field(default_factory=list)
    launcher_selection: str | None = None
    selection_source: str | None = None
    desired_module_provider_map: dict[str, str] = Field(default_factory=dict)
    desired_module_model_map: dict[str, str] = Field(default_factory=dict)
    module_provider_map: dict[str, str] = Field(default_factory=dict)
    module_model_map: dict[str, str] = Field(default_factory=dict)
    module_fallback_reason_map: dict[str, str] = Field(default_factory=dict)
    module_fallback_confirmed_map: dict[str, bool] = Field(default_factory=dict)
    module_retry_hint_map: dict[str, str] = Field(default_factory=dict)
    actual_usage_by_module: list[ModuleAiUsageSummary] = Field(default_factory=list)
    actual_estimated_cost: float | None = None
    cost_notes: list[str] = Field(default_factory=list)
    semantic_pack_summary: list[str] = Field(default_factory=list)
    semantic_pack_validation_summary: list[str] = Field(default_factory=list)


class EvaluationOutcome(StrictModel):
    case_id: str
    passed: bool
    notes: list[str] = Field(default_factory=list)


class EvaluationResults(StrictModel):
    title: str = "EvaluationResults"
    suite_name: str
    generated_at: str = Field(default_factory=utc_now_iso)
    outcomes: list[EvaluationOutcome] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)


class TaskRoutingRule(StrictModel):
    task_name: str
    provider_order: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ProviderConfig(StrictModel):
    title: str = "ProviderConfig"
    provider_name: str
    enabled: bool = False
    endpoint: str | None = None
    models: list[str] = Field(default_factory=list)


class ProviderCapability(StrictModel):
    provider_name: str
    model_name: str
    supported_tasks: list[str] = Field(default_factory=list)
    passes_admission: bool = False


class ModelCapabilityManifest(StrictModel):
    title: str = "ModelCapabilityManifest"
    generated_at: str = Field(default_factory=utc_now_iso)
    providers: list[ProviderCapability] = Field(default_factory=list)
    routing_rules: list[TaskRoutingRule] = Field(default_factory=list)


class VisualLintRule(StrictModel):
    rule_id: str
    applies_to: list[str] = Field(default_factory=list)
    description: str
    threshold: str
    severity: SeverityLevel = "warning"


class ReportTemplateDefinition(StrictModel):
    name: str
    audience_mode: Literal["executive", "analyst"] = "executive"
    objective: str
    preferred_visuals: list[str] = Field(default_factory=list)
    required_sections: list[str] = Field(default_factory=list)
    lint_rule_ids: list[str] = Field(default_factory=list)


class DemoDatasetInfo(StrictModel):
    dataset_id: str
    title: str
    description: str
    acceptable_report_archetypes: list[str] = Field(default_factory=list)
    primary_file: str = "data.csv"


class Module1ReadinessSummary(StrictModel):
    dataset_name: str | None = None
    selected_sheet: str | None = None
    resolved_domain: str | None = None
    resolved_entity: str | None = None
    row_count: int | None = None
    column_count: int | None = None
    readiness_status: ReadinessStatus = "needs_review"
    conclusion: str
    key_risks: list[str] = Field(default_factory=list)
    promising_signals: list[str] = Field(default_factory=list)


class Module2RepairSummary(StrictModel):
    auto_apply_count: int = 0
    review_required_count: int = 0
    approved_count: int = 0
    deferred_count: int = 0
    working_layer_ready: bool = False
    modeling_readiness_status: ReadinessStatus = "needs_review"
    next_action: str
    what_executes_now: list[str] = Field(default_factory=list)
    residual_risks: list[str] = Field(default_factory=list)
    check_taxonomy: list[str] = Field(default_factory=list)


class ReportFollowUpEvidence(StrictModel):
    label: str
    detail: str | None = None
    source_type: ReportFollowUpEvidenceSource
    source_ref: str | None = None


class ReportFollowUpSuggestion(StrictModel):
    action: ReportFollowUpPromotionAction
    label: str
    prompt: str | None = None


class ReportFollowUpEditTarget(StrictModel):
    block_id: str | None = None
    block_ordinal: int | None = None
    block_title: str | None = None
    metric_id: str | None = None
    field_name: str | None = None


class ReportFollowUpEditChoice(StrictModel):
    choice_id: str
    label: str
    detail: str | None = None
    tier: VisualChoiceTier | None = None
    validation_rationale: str | None = None
    apply_route: ReportFollowUpApplyRoute | None = None
    requires_regeneration: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


class ReportFollowUpEditProposal(StrictModel):
    intent: ReportFollowUpEditIntent
    state: ReportFollowUpEditState = "ready"
    summary: str
    rationale: str
    apply_route: ReportFollowUpApplyRoute | None = None
    requires_regeneration: bool = False
    targets: list[ReportFollowUpEditTarget] = Field(default_factory=list)
    current_state_summary: list[str] = Field(default_factory=list)
    preview_summary: list[str] = Field(default_factory=list)
    unchanged_summary: list[str] = Field(default_factory=list)
    blocked_request_reason: str | None = None
    choices: list[ReportFollowUpEditChoice] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class ReportFollowUpTurn(StrictModel):
    turn_id: str
    question: str
    answer: str
    outcome: ReportFollowUpOutcome
    source_classification: ReportFollowUpSourceClassification
    intent_lane: ReportFollowUpIntentLane
    scope: ReportFollowUpScope
    persistence: ReportFollowUpPersistence = "answer_only"
    truth_source: ReportFollowUpTruthSource
    why_this_path: str
    material_change_level: ReportFollowUpMaterialChangeLevel = "none"
    report_change_consequence: ReportFollowUpConsequence = "no_report_change"
    evidence: list[ReportFollowUpEvidence] = Field(default_factory=list)
    used_dataset_query: bool = False
    suggested_actions: list[ReportFollowUpSuggestion] = Field(default_factory=list)
    edit_proposal: ReportFollowUpEditProposal | None = None
    provider: str | None = None
    model: str | None = None
    provider_note: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    estimated_cost_usd: float | None = None
    applied_at: str | None = None
    applied_via: ReportFollowUpApplyRoute | None = None
    applied_summary: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class SessionState(StrictModel):
    session_id: str
    stage: str
    created_at: str
    updated_at: str
    dataset_name: str | None = None
    upload_name: str | None = None
    preferred_domain: DomainPreference = "auto"
    domain_locked_by_user: bool = False
    selected_sheet: str | None = None
    supporting_sheets: list[str] = Field(default_factory=list)
    raw_upload_available: bool = False
    cleaned_dataset_available: bool = False
    semantic_pack_name: str | None = None
    semantic_pack_available: bool = False


class SessionSnapshot(StrictModel):
    session: SessionState
    ingestion_preview: IngestionPreview | None = None
    semantic_pack: SemanticPack | None = None
    run_state: RunState | None = None
    readiness_summary: Module1ReadinessSummary | None = None
    profile: DatasetProfile | None = None
    repair_plan: DataQualityRepairPlan | None = None
    cleaned_dataset: CleanedDatasetVersion | None = None
    transformation_log: list[TransformationLogEntry] = Field(default_factory=list)
    repair_execution_receipt: RepairExecutionReceipt | None = None
    working_layer_summary: WorkingLayerSummary | None = None
    working_layer_preview: WorkingLayerPreview | None = None
    repair_summary: Module2RepairSummary | None = None
    residual_risk_summary: ResidualRiskSummary | None = None
    modeling_readiness: ReadinessDecision | None = None
    semantic_model: SemanticModel | None = None
    report_intent: ReportIntent | None = None
    report_storyboard: ReportStoryboard | None = None
    report_contract: ReportContract | None = None
    intent_brief: IntentBrief | None = None
    report_plan: ReportPlan | None = None
    report_brief: ReportBrief | None = None
    report_generation_run: ReportGenerationRun | None = None
    report_quality_check: ReportQualityCheck | None = None
    ai_runtime: AiRuntimeMetadata | None = None
    computed_report_data: ComputedReportData | None = None
    rendered_report: RenderedReport | None = None
    refinement_history: list[RefinementRecord] = Field(default_factory=list)
    report_follow_up_thread: list[ReportFollowUpTurn] = Field(default_factory=list)
    evaluation_results: EvaluationResults | None = None
    methodology: AuditMethodologySummary | None = None


class RepairApprovalRequest(StrictModel):
    action_decisions: list[RepairActionDecision] = Field(default_factory=list)


class AnalysisContextRequest(StrictModel):
    preferred_domain: DomainPreference | None = None
    selected_sheet: str | None = None
    domain_locked_by_user: bool | None = None


class IntentRequest(StrictModel):
    prompt: str = Field(min_length=5)


class ReportContractDraftRequest(StrictModel):
    prompt: str = Field(min_length=5)
    follow_up_answers: dict[str, str] = Field(default_factory=dict)


class ReportIntentDraftRequest(StrictModel):
    prompt: str = Field(min_length=5)
    follow_up_answers: dict[str, str] = Field(default_factory=dict)


class ReportSuggestionsRequest(StrictModel):
    prompt: str | None = None
    excluded_questions: list[str] = Field(default_factory=list)
    prior_batch_id: str | None = None
    desired_count: int = Field(default=4, ge=3, le=4)


class ReportContractConfirmRequest(StrictModel):
    business_question: str | None = Field(default=None, min_length=5)
    audience: ReportAudience | None = None
    analysis_type: AnalysisType | None = None
    recommended_archetype: str | None = None
    primary_measure: str | None = None
    comparison_measure: str | None = None
    primary_dimension: str | None = None
    primary_time_field: str | None = None
    follow_up_answers: dict[str, str] = Field(default_factory=dict)
    caveats: list[str] = Field(default_factory=list)


class ReportStoryboardConfirmRequest(StrictModel):
    operator_question: str | None = Field(default=None, min_length=5)
    decision_summary: str | None = None
    story_title: str | None = None
    subtitle: str | None = None
    audience: ReportAudience | None = None
    report_mode: ReportMode | None = None
    analysis_type: AnalysisType | None = None
    primary_metric_kind: MetricKind | None = None
    primary_metric_id: str | None = None
    primary_formula_hint: str | None = None
    primary_metric_unit: str | None = None
    follow_up_answers: dict[str, str] = Field(default_factory=dict)
    caveats: list[str] = Field(default_factory=list)
    blocks: list[StoryboardBlock] = Field(default_factory=list)


class ReportStoryboardUpdateRequest(StrictModel):
    decision_summary: str | None = None
    story_title: str | None = None
    subtitle: str | None = None
    report_mode: ReportMode | None = None
    blocks: list[StoryboardBlock] = Field(default_factory=list)


class RefinementRequest(StrictModel):
    instruction: str = Field(min_length=4)
    scope: RefinementScope = "full_report"


class ReportFollowUpRequest(StrictModel):
    question: str = Field(min_length=4)


class ReportFollowUpApplyRequest(StrictModel):
    choice_id: str | None = None


class ReportFollowUpResponse(StrictModel):
    latest_turn: ReportFollowUpTurn | None = None
    thread: list[ReportFollowUpTurn] = Field(default_factory=list)
    starter_prompts: list[str] = Field(default_factory=list)
