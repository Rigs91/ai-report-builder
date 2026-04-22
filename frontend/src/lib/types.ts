import type {
  AuditMethodologySummary,
  CleanedDatasetVersion,
  ComputedReportData as SharedComputedReportData,
  DataQualityRepairPlan as SharedDataQualityRepairPlan,
  DatasetProfile,
  DemoDatasetInfo as SharedDemoDatasetInfo,
  EvaluationResults as SharedEvaluationResults,
  IngestionPreview as SharedIngestionPreview,
  IntentBrief,
  KPIRegistryCandidate,
  Module1ReadinessSummary as SharedModule1ReadinessSummary,
  Module2RepairSummary as SharedModule2RepairSummary,
  ReportBrief as SharedReportBrief,
  ReportIntent as SharedReportIntent,
  ReportFollowUpResponse as SharedReportFollowUpResponse,
  ReportFollowUpTurn as SharedReportFollowUpTurn,
  ReportGenerationRun as SharedReportGenerationRun,
  ReportStatusSnapshot as SharedReportStatusSnapshot,
  ReportQualityCheck as SharedReportQualityCheck,
  RenderedReport as SharedRenderedReport,
  ReportStoryboard as SharedReportStoryboard,
  ReportPlan as SharedReportPlan,
  ReportTemplateDefinition as TemplateDefinition,
  RunState as SharedRunState,
  SemanticModel,
  SessionSnapshot as SharedSessionSnapshot,
  SessionState,
  TransformationLogEntry,
  VisualLintRule,
} from "../../../packages/contracts/src";

export type {
  AuditMethodologySummary,
  CleanedDatasetVersion,
  DatasetProfile,
  IntentBrief,
  KPIRegistryCandidate,
  SemanticModel,
  SessionState,
  TransformationLogEntry,
  VisualLintRule,
  TemplateDefinition,
};

export type ConfidenceLevel = "low" | "medium" | "high";
export type RefinementScope = "full_report" | "summary" | "title" | "caveats";
export type ModuleIssueScope = "upload" | "repair" | "contract" | "report";
export type ReportMode = "executive" | "operational" | "analyst";
export type AppViewMode = "classic" | "guided";
export type ModuleIssueKind =
  | "profile_failed"
  | "upload_failed"
  | "semantic_pack_attached"
  | "strategist_unavailable"
  | "repair_approval_failed"
  | "partial_proof"
  | "contract_draft_blocked"
  | "contract_confirm_failed"
  | "report_generation_blocked";
export type RepairStrategyStatus = "pending" | "ready" | "needs_retry" | "blocked";
export type RunStateStatus = "idle" | "running" | "blocked" | "needs_retry" | "complete";

export type IngestionPreview = SharedIngestionPreview;
export type RunState = SharedRunState & {
  progress_phase?: string | null;
  report_contract_status?: "pending" | "drafting" | "draft" | "needs_input" | "confirmed" | "blocked" | null;
};
export type RepairActionDecision = {
  action_id: string;
  decision?: "apply" | "defer" | null;
  modeling_status?: "safe" | "restricted" | "excluded" | null;
};

export interface ReportGenerationMonitor {
  mode: "interactive" | "background";
  refreshState: "healthy" | "degraded";
  startedAt?: string | null;
  lastSuccessfulRefreshAt?: number | null;
  errorSummary?: string | null;
  consecutiveErrorCount?: number | null;
}

export interface ModuleIssue {
  scope: ModuleIssueScope;
  kind: ModuleIssueKind;
  message: string;
  retry_label: string;
  retry_hint?: string | null;
  details?: string[];
}

export interface RefinementRecord {
  instruction: string;
  scope: RefinementScope;
  recomputed: boolean;
  updated_prompt?: string | null;
  result_summary?: string[];
  created_at: string;
}

export interface ExportArtifact {
  format: "html" | "pdf";
  file_path: string;
  file_name: string;
  mime_type: string;
  size_bytes?: number | null;
  created_at: string;
}

export type ReportPlan = SharedReportPlan & {
  report_mode?: ReportMode | null;
};
export type Module1ReadinessSummary = SharedModule1ReadinessSummary;
export type Module2RepairSummary = SharedModule2RepairSummary;
export type ComputedReportData = SharedComputedReportData;
export type EvaluationResults = SharedEvaluationResults;
export type ReportIntent = SharedReportIntent;
export type ReportStoryboard = SharedReportStoryboard & {
  report_mode?: ReportMode | null;
};
export type ReportFollowUpTurn = SharedReportFollowUpTurn;
export type ReportFollowUpResponse = SharedReportFollowUpResponse;
export type ReportBrief = SharedReportBrief;
export type ReportGenerationRun = SharedReportGenerationRun;
export type ReportStatusSnapshot = SharedReportStatusSnapshot;
export type ReportQualityCheck = SharedReportQualityCheck;
export type RepairExecutionReceipt = NonNullable<SharedSessionSnapshot["repair_execution_receipt"]>;
export type WorkingLayerSummary = NonNullable<SharedSessionSnapshot["working_layer_summary"]>;
export type WorkingLayerPreview = NonNullable<SharedSessionSnapshot["working_layer_preview"]>;
export type WorkingLayerPreviewRow = NonNullable<WorkingLayerPreview["rows"]>[number];
export type ResidualRiskSummary = NonNullable<SharedSessionSnapshot["residual_risk_summary"]>;
export type ReadinessDecision = NonNullable<SharedSessionSnapshot["modeling_readiness"]>;
export type AiRuntimeMetadata = NonNullable<SharedSessionSnapshot["ai_runtime"]>;
export type DataQualityRepairPlan = SharedDataQualityRepairPlan;
export type RepairAction = NonNullable<DataQualityRepairPlan["actions"]>[number];
export type RepairExecutionReceiptEntry = NonNullable<RepairExecutionReceipt["entries"]>[number];
export type ComputedMetric = NonNullable<ComputedReportData["metrics"]>[number];
export type ComputedVisualData = NonNullable<ComputedReportData["visuals"]>[number];
export type EvaluationOutcome = NonNullable<EvaluationResults["outcomes"]>[number];
export type ReportContract = NonNullable<SharedSessionSnapshot["report_contract"]>;
export type SuggestedReportQuestions = NonNullable<ReportContract["suggested_questions"]>;
export type SuggestedReportQuestion = SuggestedReportQuestions[number];
export type StoryboardBlock = NonNullable<ReportStoryboard["blocks"]>[number];
export type RenderedBlock = NonNullable<SharedRenderedReport["blocks"]>[number] & {
  body?: Record<string, unknown> | null;
};
export type RenderedReport = SharedRenderedReport & {
  template_variant?: string | null;
  revision_count?: number;
  export_artifacts?: ExportArtifact[];
  available_exports?: Array<"html" | "pdf">;
  blocks?: RenderedBlock[];
};
export type AuditSummary = AuditMethodologySummary & {
  lineage_summary?: string[];
  refinement_summary?: string[];
  refinement_history?: string[];
  export_summary?: string[];
  evaluation_summary?: string[];
  formula_drilldown?: string[];
  report_qc_summary?: string[];
};
export type DemoDatasetInfo = SharedDemoDatasetInfo & {
  recommended_prompt?: string;
  tags?: string[];
  dataset_name?: string;
  slug?: string;
};

type SessionSnapshotOverrides =
  | "ingestion_preview"
  | "run_state"
  | "working_layer_preview"
  | "report_intent"
  | "report_storyboard"
  | "report_brief"
  | "report_generation_run"
  | "report_quality_check"
  | "report_plan"
  | "report_contract"
  | "computed_report_data"
  | "rendered_report"
  | "methodology"
  | "refinement_history"
  | "evaluation_results";

export type SessionSnapshot = Omit<SharedSessionSnapshot, SessionSnapshotOverrides> & {
  ingestion_preview?: IngestionPreview | null;
  run_state?: RunState | null;
  working_layer_preview?: WorkingLayerPreview | null;
  report_intent?: ReportIntent | null;
  report_storyboard?: ReportStoryboard | null;
  report_brief?: ReportBrief | null;
  report_generation_run?: ReportGenerationRun | null;
  report_quality_check?: ReportQualityCheck | null;
  report_plan?: ReportPlan | null;
  report_contract?: ReportContract | null;
  computed_report_data?: ComputedReportData | null;
  rendered_report?: RenderedReport | null;
  methodology?: AuditSummary | null;
  refinement_history?: RefinementRecord[];
  evaluation_results?: EvaluationResults | null;
};
