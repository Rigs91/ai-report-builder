import type { ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  Download,
  Eye,
  FileCheck2,
  Layers3,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  WandSparkles,
  X,
} from "lucide-react";

import { formatNumber, formatPercent, sentenceCase } from "@/lib/format";
import type {
  CleanedDatasetVersion,
  DataQualityRepairPlan,
  Module2RepairSummary,
  ModuleIssue,
  ReadinessDecision,
  RepairAction,
  RepairActionDecision,
  RepairExecutionReceipt,
  RepairExecutionReceiptEntry,
  ResidualRiskSummary,
  WorkingLayerPreview,
  WorkingLayerPreviewRow,
  WorkingLayerSummary,
} from "@/lib/types";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

type RepairPage = "strategy" | "review_decisions" | "build" | "proof_preview" | "working_layer";
type RepairDecision = RepairActionDecision;

export interface RepairStepProps {
  repairPlan?: DataQualityRepairPlan | null;
  cleanedDataset?: CleanedDatasetVersion | null;
  repairExecutionReceipt?: RepairExecutionReceipt | null;
  workingLayerSummary?: WorkingLayerSummary | null;
  workingLayerPreview?: WorkingLayerPreview | null;
  repairSummary?: Module2RepairSummary | null;
  residualRiskSummary?: ResidualRiskSummary | null;
  modelingReadiness?: ReadinessDecision | null;
  moduleIssue?: ModuleIssue | null;
  repairDecisions: Record<string, RepairDecision>;
  isBusy: boolean;
  isActive: boolean;
  preferredPage?: RepairPage;
  onSetRepairDecision: (actionId: string, decision: RepairDecision) => void;
  onApprove: () => Promise<void>;
  onLoadWorkingLayerPreview?: (filters: {
    mode?: "all" | "changed_only";
    actionId?: string | null;
    fieldName?: string | null;
  }) => Promise<void>;
  onDownloadWorkingLayer?: () => Promise<void>;
  onRetryRepairPlan?: () => Promise<void>;
  onRefreshProof?: () => Promise<void>;
  canContinueToContract?: boolean;
  onContinue?: () => void;
  onOpenProofExplorer?: () => void;
}

const PRE_BUILD_PAGES: Array<{ id: RepairPage; label: string }> = [
  { id: "strategy", label: "Strategy" },
  { id: "review_decisions", label: "Review Decisions" },
  { id: "build", label: "Build Working Layer" },
];

const POST_BUILD_PAGES: Array<{ id: RepairPage; label: string }> = [
  { id: "proof_preview", label: "Proof and Preview" },
  { id: "working_layer", label: "Working Layer and Download" },
];

const RECEIPT_GROUP_PAGE_SIZE = 12;

type ReceiptStatusFilter = "all" | "applied" | "deferred" | "failed" | "skipped";

type ReceiptGroup = {
  key: string;
  keySlug: string;
  label: string;
  fieldName: string | null;
  kind: string | null;
  entries: RepairExecutionReceiptEntry[];
  actionIds: string[];
  affectedFields: string[];
  rowsChanged: number;
  statusCounts: Record<ReceiptStatusFilter, number>;
  impactSummary: string;
};

type ResidualRiskItem = NonNullable<ResidualRiskSummary["items"]>[number];

function usesModelingStatus(action: RepairAction): boolean {
  return action.decision_mode === "modeling_status";
}

function repairDecisionResolved(action: RepairAction, decision: RepairDecision | undefined): boolean {
  if (!decision) {
    return false;
  }
  return usesModelingStatus(action) ? Boolean(decision.modeling_status) : Boolean(decision.decision);
}

function repairDecisionLabel(action: RepairAction, decision: RepairDecision | undefined): string {
  if (!decision) {
    return "Needs decision";
  }
  if (usesModelingStatus(action)) {
    return sentenceCase(decision.modeling_status ?? "Needs decision");
  }
  return sentenceCase(decision.decision ?? "Needs decision");
}

function repairDecisionTone(action: RepairAction, decision: RepairDecision | undefined): "accent" | "warning" | "neutral" {
  if (!decision) {
    return "neutral";
  }
  if (usesModelingStatus(action)) {
    return decision.modeling_status === "safe" ? "accent" : "warning";
  }
  return decision.decision === "apply" ? "accent" : decision.decision === "defer" ? "warning" : "neutral";
}

function repairDecisionApplies(action: RepairAction, decision: RepairDecision | undefined): boolean {
  if (!decision) {
    return false;
  }
  return usesModelingStatus(action) ? Boolean(decision.modeling_status) : decision.decision === "apply";
}

function repairDecisionDeferred(action: RepairAction, decision: RepairDecision | undefined): boolean {
  if (!decision || usesModelingStatus(action)) {
    return false;
  }
  return decision.decision === "defer";
}

export function RepairStep({
  repairPlan,
  cleanedDataset,
  repairExecutionReceipt,
  workingLayerSummary,
  workingLayerPreview,
  residualRiskSummary,
  modelingReadiness,
  moduleIssue,
  repairDecisions,
  isBusy,
  isActive,
  preferredPage,
  onSetRepairDecision,
  onApprove,
  onLoadWorkingLayerPreview,
  onDownloadWorkingLayer,
  onRetryRepairPlan,
  onRefreshProof,
  canContinueToContract = false,
  onContinue,
}: RepairStepProps) {
  const hasCompleteExecutionArtifacts = Boolean(
    cleanedDataset && repairExecutionReceipt && workingLayerSummary && modelingReadiness,
  );
  const hasAnyExecutionArtifacts = Boolean(
    cleanedDataset || repairExecutionReceipt || workingLayerSummary || residualRiskSummary || modelingReadiness,
  );
  const [page, setPage] = useState<RepairPage>(preferredPage ?? (hasAnyExecutionArtifacts ? "proof_preview" : "strategy"));
  const previewArtifactKey = `${workingLayerPreview?.cleaned_dataset_version_id ?? "none"}:${workingLayerPreview?.generated_at ?? "none"}`;
  const [previewUiState, setPreviewUiState] = useState<{
    artifactKey: string;
    previewSearch: string;
    selectedRowIndex: number | null;
    selectedReceiptGroupKey: string | null;
  }>({
    artifactKey: previewArtifactKey,
    previewSearch: "",
    selectedRowIndex: null,
    selectedReceiptGroupKey: null,
  });
  const [receiptSearch, setReceiptSearch] = useState("");
  const [receiptStatusFilter, setReceiptStatusFilter] = useState<ReceiptStatusFilter>("all");
  const [receiptPage, setReceiptPage] = useState(0);

  const actions = repairPlan?.actions ?? [];
  const safeActions = actions.filter((action) => !action.requires_review);
  const reviewActions = actions.filter((action) => action.requires_review);
  const unresolvedReviewActions = reviewActions.filter((action) => !repairDecisionResolved(action, repairDecisions[action.action_id]));
  const reviewApplyActions = reviewActions.filter((action) => repairDecisionApplies(action, repairDecisions[action.action_id]));
  const reviewDeferredActions = reviewActions.filter((action) => repairDecisionDeferred(action, repairDecisions[action.action_id]));
  const groupedActions = groupActions(actions);
  const buildDisabled = unresolvedReviewActions.length > 0 || safeActions.length + reviewApplyActions.length === 0;
  const projectedReadiness =
    modelingReadiness?.status ?? (buildDisabled ? "needs_review" : "ready_with_caveats");
  const availablePages = hasAnyExecutionArtifacts ? [...PRE_BUILD_PAGES, ...POST_BUILD_PAGES] : PRE_BUILD_PAGES;
  const effectivePage =
    hasAnyExecutionArtifacts && !POST_BUILD_PAGES.some((item) => item.id === page) ? "proof_preview" : page;
  const previewColumns = workingLayerPreview?.visible_columns ?? [];
  const previewMode = workingLayerPreview?.mode ?? "all";
  const showChangedOnly = previewMode === "changed_only";
  const activeActionId = workingLayerPreview?.active_action_id ?? null;
  const activeFieldName = workingLayerPreview?.active_field_name ?? null;
  const previewSearch = previewUiState.artifactKey === previewArtifactKey ? previewUiState.previewSearch : "";
  const selectedRowIndex = previewUiState.artifactKey === previewArtifactKey ? previewUiState.selectedRowIndex : null;
  const selectedReceiptGroupKey =
    previewUiState.artifactKey === previewArtifactKey ? previewUiState.selectedReceiptGroupKey : null;
  const previewActionFilters = useMemo(
    () =>
      ((workingLayerPreview?.action_filters ?? []) as Array<{
        key: string;
        label: string;
        count?: number;
      }>),
    [workingLayerPreview?.action_filters],
  );
  const previewFieldFilters = useMemo(
    () =>
      ((workingLayerPreview?.field_filters ?? []) as Array<{
        key: string;
        label: string;
        count?: number;
      }>),
    [workingLayerPreview?.field_filters],
  );
  const previewActionFilterKeys = useMemo(
    () => new Set(previewActionFilters.map((filter) => filter.key)),
    [previewActionFilters],
  );
  const previewFieldFilterKeys = useMemo(
    () => new Set(previewFieldFilters.map((filter) => filter.key)),
    [previewFieldFilters],
  );
  const visibleActionId = activeActionId && previewActionFilterKeys.has(activeActionId) ? activeActionId : null;
  const visibleFieldName = activeFieldName && previewFieldFilterKeys.has(activeFieldName) ? activeFieldName : null;
  const receiptGroups = useMemo(
    () => groupReceiptEntries(repairExecutionReceipt?.entries ?? []),
    [repairExecutionReceipt?.entries],
  );
  const selectedReceiptGroup = receiptGroups.find((group) => group.key === selectedReceiptGroupKey) ?? null;
  const previewActionLabel =
    previewActionFilters.find((filter) => filter.key === visibleActionId)?.label ?? visibleActionId ?? null;
  const previewScopeLabel = describePreviewScope({
    mode: previewMode,
    actionLabel: previewActionLabel,
    fieldName: visibleFieldName,
  });
  const workingLayerExplainer =
    "The working layer is the cleaned dataset Module 3 inherits. It keeps the approved repairs, proof receipt, and residual risk visible so the next step can trust the same cleaned source.";
  const strategistProviderStatus = describeRepairStrategistStatus(repairPlan);

  const previewRows = useMemo(() => {
    const query = previewSearch.trim().toLowerCase();
    const previewArtifactRows = (workingLayerPreview?.rows ?? []) as WorkingLayerPreviewRow[];
    return previewArtifactRows.filter((row: WorkingLayerPreviewRow) => {
      if (!query) {
        return true;
      }
      const haystack = [
        row.row_index,
        ...(row.changed_fields ?? []),
        ...(row.action_ids ?? []),
        ...Object.values(row.values ?? {}),
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [previewSearch, workingLayerPreview?.rows]);
  const previewEmptyReason = previewRows.length
    ? null
    : previewSearch.trim()
      ? "The current search query hides all sampled rows in this preview scope."
      : (workingLayerPreview?.empty_reason ?? "No sampled rows are currently in view.");

  const selectedRow =
    previewRows.find((row: WorkingLayerPreviewRow) => row.row_index === selectedRowIndex) ??
    previewRows.find((row: WorkingLayerPreviewRow) => row.changed) ??
    null;

  const filteredReceiptGroups = useMemo(() => {
    const query = receiptSearch.trim().toLowerCase();
    return receiptGroups.filter((group) => {
      if (receiptStatusFilter !== "all" && group.statusCounts[receiptStatusFilter] === 0) {
        return false;
      }
      if (!query) {
        return true;
      }
      const haystack = [
        group.label,
        group.kind,
        group.fieldName,
        group.impactSummary,
        ...group.actionIds,
        ...group.affectedFields,
        ...group.entries.map((entry) => entry.description),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(query);
    });
  }, [receiptGroups, receiptSearch, receiptStatusFilter]);

  const receiptPageCount = Math.max(1, Math.ceil(filteredReceiptGroups.length / RECEIPT_GROUP_PAGE_SIZE));
  const pagedReceiptGroups = useMemo(() => {
    const pageIndex = Math.min(receiptPage, receiptPageCount - 1);
    const start = pageIndex * RECEIPT_GROUP_PAGE_SIZE;
    return filteredReceiptGroups.slice(start, start + RECEIPT_GROUP_PAGE_SIZE);
  }, [filteredReceiptGroups, receiptPage, receiptPageCount]);

  function updatePreviewUiState(
    patch: Partial<{
      previewSearch: string;
      selectedRowIndex: number | null;
      selectedReceiptGroupKey: string | null;
    }>,
  ) {
    setPreviewUiState((current) => {
      const base =
        current.artifactKey === previewArtifactKey
          ? current
          : {
              artifactKey: previewArtifactKey,
              previewSearch: "",
              selectedRowIndex: null,
              selectedReceiptGroupKey: null,
            };
      return {
        ...base,
        artifactKey: previewArtifactKey,
        ...patch,
      };
    });
  }

  const headerTitle =
    effectivePage === "proof_preview"
      ? "Inspect the working layer before modeling"
      : effectivePage === "working_layer"
        ? "Use the cleaned working layer"
        : effectivePage === "review_decisions"
          ? "Resolve review-required changes"
          : effectivePage === "build"
            ? "Build the cleaned working layer"
            : "Review the repair strategy";
  const headerSubtitle =
    effectivePage === "proof_preview"
      ? "Review grouped receipts, inspect changed rows, and confirm the actual cleaned dataset before Module 3 inherits it. Receipt browsing is separate from preview focus."
      : effectivePage === "working_layer"
        ? "Download the cleaned CSV, confirm readiness, and carry forward only the residual risk you intend to keep visible."
      : effectivePage === "review_decisions"
          ? "Needs review now creates an explicit operator decision path. Transform repairs still use apply or defer. Sparse-field reviews now decide whether the field stays modelable, remains reportable-only, or leaves the working layer."
        : effectivePage === "build"
          ? "This step turns the strategy and review decisions into the working layer, proof package, and modeling handoff."
          : "Start with the grouped repair strategy so the operator outcome is clear before anything changes.";

  async function requestPreview(next: {
    mode?: "all" | "changed_only";
    actionId?: string | null;
    fieldName?: string | null;
  }) {
    if (!onLoadWorkingLayerPreview) {
      return;
    }
    await onLoadWorkingLayerPreview(next);
  }

  useEffect(() => {
    if (!workingLayerPreview || !onLoadWorkingLayerPreview) {
      return;
    }
    const nextActionId = activeActionId && previewActionFilterKeys.has(activeActionId) ? activeActionId : null;
    const nextFieldName = activeFieldName && previewFieldFilterKeys.has(activeFieldName) ? activeFieldName : null;
    if (nextActionId === activeActionId && nextFieldName === activeFieldName) {
      return;
    }
    void onLoadWorkingLayerPreview({
      mode: previewMode,
      actionId: nextActionId,
      fieldName: nextFieldName,
    });
  }, [
    activeActionId,
    activeFieldName,
    onLoadWorkingLayerPreview,
    previewActionFilterKeys,
    previewFieldFilterKeys,
    previewMode,
    workingLayerPreview,
  ]);

  async function focusReceiptGroup(group: ReceiptGroup | null) {
    updatePreviewUiState({ selectedReceiptGroupKey: group?.key ?? null });
  }

  async function clearPreviewFocus() {
    updatePreviewUiState({ selectedReceiptGroupKey: null, selectedRowIndex: null });
    await requestPreview({
      mode: previewMode,
      actionId: null,
      fieldName: null,
    });
  }

  async function showAllSampledRows() {
    updatePreviewUiState({
      previewSearch: "",
      selectedRowIndex: null,
      selectedReceiptGroupKey: null,
    });
    await requestPreview({
      mode: "all",
      actionId: null,
      fieldName: null,
    });
  }

  return (
    <Card
      className={`space-y-6 p-7 transition duration-300 ${
        isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""
      }`}
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <p className="eyebrow">Module 2 - Fix</p>
            <InfoHint label="Working layer" detail={workingLayerExplainer} />
          </div>
          <h2 className="section-title text-[2rem] leading-tight text-foreground">{headerTitle}</h2>
          <p className="max-w-4xl text-sm leading-6 text-muted">{headerSubtitle}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge tone={hasCompleteExecutionArtifacts ? "accent" : "neutral"}>
            {hasCompleteExecutionArtifacts ? "Working layer created" : "Build pending"}
          </Badge>
          <Badge tone={unresolvedReviewActions.length > 0 ? "warning" : "accent"}>
            {unresolvedReviewActions.length > 0 ? `${unresolvedReviewActions.length} need decisions` : "Review resolved"}
          </Badge>
          <Badge tone={reviewDeferredActions.length > 0 ? "warning" : "neutral"}>
            {reviewDeferredActions.length} deferred
          </Badge>
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <CompactMetricChip
          label="Recommended repairs"
          value={formatNumber(safeActions.length)}
          helper="Recommended repairs execute automatically once the build starts."
          icon={<ShieldCheck className="h-4 w-4" />}
        />
        <CompactMetricChip
          label="Needs decision"
          value={formatNumber(unresolvedReviewActions.length)}
          helper="Review-required repairs must be explicitly resolved before the working layer can build."
          icon={<ShieldAlert className="h-4 w-4" />}
        />
        <CompactMetricChip
          label="Applying now"
          value={formatNumber(safeActions.length + reviewApplyActions.length)}
          helper="Repairs that will execute in the current build."
          icon={<WandSparkles className="h-4 w-4" />}
        />
        <CompactMetricChip
          label="Deferred"
          value={formatNumber(reviewDeferredActions.length)}
          helper="Only transform-style reviews can be deferred. Field-usability decisions resolve into safe, restricted, or excluded."
          icon={<Sparkles className="h-4 w-4" />}
        />
        <CompactMetricChip
          label="Readiness"
          value={sentenceCase(projectedReadiness)}
          helper="This is the current working-layer readiness state."
          icon={<Layers3 className="h-4 w-4" />}
        />
      </div>

      {moduleIssue ? (
        <div className="rounded-[24px] border border-warning/30 bg-warning-soft/35 p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="space-y-2">
              <p className="text-sm font-semibold text-foreground">{moduleIssue.message}</p>
              {moduleIssue.retry_hint ? <p className="text-sm leading-6 text-muted">{moduleIssue.retry_hint}</p> : null}
            </div>
            <div className="flex flex-wrap gap-2">
              {moduleIssue.kind === "strategist_unavailable" && onRetryRepairPlan ? (
                <Button data-testid="retry-repair-strategist" onClick={() => void onRetryRepairPlan()} disabled={isBusy}>
                  {moduleIssue.retry_label}
                </Button>
              ) : null}
              {moduleIssue.kind === "partial_proof" && onRefreshProof ? (
                <Button data-testid="refresh-repair-proof" onClick={() => void onRefreshProof()} disabled={isBusy}>
                  Refresh proof
                </Button>
              ) : null}
              {moduleIssue.kind === "repair_approval_failed" ? (
                <Button onClick={() => void onApprove()} disabled={isBusy}>
                  Retry build
                </Button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      {strategistProviderStatus ? (
        <Note tone={strategistProviderStatus.tone}>
          <span className="font-semibold text-foreground">{strategistProviderStatus.message}</span>
          {strategistProviderStatus.detail ? (
            <span className="block mt-1">{strategistProviderStatus.detail}</span>
          ) : null}
        </Note>
      ) : null}

      {repairPlan ? (
        <>
          <div className="flex flex-wrap gap-2">
            {availablePages.map((item) => (
              <button
                key={item.id}
                type="button"
                data-testid={`repair-page-${item.id}`}
                disabled={!hasAnyExecutionArtifacts && POST_BUILD_PAGES.some((pageMeta) => pageMeta.id === item.id)}
                onClick={() => setPage(item.id)}
                className={`rounded-full border px-4 py-2 text-sm font-semibold transition ${
                  effectivePage === item.id
                    ? "border-accent bg-accent-soft text-accent"
                    : "border-line bg-white/70 text-muted hover:border-line-strong hover:text-foreground"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>

          {effectivePage === "strategy" ? (
            <div className="grid gap-4 xl:grid-cols-[1.05fr_0.95fr]" data-testid="repair-page-strategy-panel">
              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <SectionTitle
                  icon={<Sparkles className="h-4 w-4 text-accent" />}
                  title="Strategy"
                  subtitle="What the repair strategist proposes and how it improves the working-layer outcome."
                />
                {(repairPlan.strategy_summary ?? repairPlan.summary ?? []).map((item) => (
                  <Note key={item}>{item}</Note>
                ))}
                <div className="grid gap-3 md:grid-cols-2">
                  {groupedActions.map(([category, items]) => (
                    <div key={category} className="rounded-[22px] border border-line bg-surface p-4">
                      <div className="flex items-center justify-between gap-3">
                        <p className="text-sm font-semibold text-foreground">{sentenceCase(category)}</p>
                        <Badge tone="neutral">{items.length}</Badge>
                      </div>
                      <div className="mt-3 space-y-2">
                        {items.slice(0, 3).map((action) => (
                          <p key={action.action_id} className="text-sm leading-6 text-muted">
                            {action.description}
                          </p>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <Insight
                  title="What the user gets"
                  items={[
                    `${safeActions.length} safe repairs can improve the working layer immediately.`,
                    `${reviewActions.length} repairs need explicit operator review before build.`,
                    "The raw upload stays preserved while the cleaned working layer becomes the downstream source.",
                  ]}
                />
                <Insight
                  title="Why needs review exists"
                  items={[
                    "Transform repairs still use Apply or Defer because they change values or structure.",
                    "Sparse-field missingness reviews now decide whether the field stays modelable, remains reportable-only, or leaves the working layer.",
                    "Readiness reasons will explicitly reflect deferred transforms and restricted or excluded sparse fields.",
                  ]}
                />
                <Insight
                  title="Quality projection"
                  items={[
                    `Current quality score: ${formatPercent(repairPlan.quality_score_before, 0)}.`,
                    `Projected quality after approved repairs: ${formatPercent(repairPlan.quality_score_after_estimate, 0)}.`,
                  ]}
                />
              </div>
            </div>
          ) : null}

          {effectivePage === "review_decisions" ? (
            <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
              <SectionTitle
                icon={<ShieldAlert className="h-4 w-4 text-warning" />}
                title="Review decisions"
                subtitle="Review-required repairs are grouped by field and problem family so large queues stay understandable."
              />
              {reviewActions.length === 0 ? <Note>No review-required repairs were generated for this dataset.</Note> : null}
              <div className="space-y-4">
                {groupActions(reviewActions).map(([groupKey, grouped]) => (
                  <div key={groupKey} className="rounded-[20px] border border-line bg-white/75 p-4">
                    <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                      <div className="space-y-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-sm font-semibold text-foreground">{sentenceCase(groupKey.replace(/_/g, " "))}</p>
                          <Badge tone="warning">{grouped.length} review item{grouped.length === 1 ? "" : "s"}</Badge>
                        </div>
                        <p className="text-sm leading-6 text-muted">
                          {grouped
                            .map((action) => action.description)
                            .slice(0, 2)
                            .join(" ")}
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        <Badge tone="neutral">
                          {grouped.some((action) => action.target_field)
                            ? `Field: ${grouped[0].target_field ?? "mixed"}`
                            : "Dataset-wide"}
                        </Badge>
                      </div>
                    </div>
                    <div className="mt-4 space-y-4">
                      {grouped.map((action) => (
                        <div key={action.action_id} className="rounded-[18px] border border-line bg-surface p-4">
                          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                            <div className="space-y-2">
                              <div className="flex flex-wrap items-center gap-2">
                                <p className="text-sm font-semibold text-foreground">{action.description}</p>
                                <Badge tone="warning">Needs review</Badge>
                                <Badge tone={repairDecisionTone(action, repairDecisions[action.action_id])}>
                                  {repairDecisionLabel(action, repairDecisions[action.action_id])}
                                </Badge>
                              </div>
                              <p className="text-sm leading-6 text-muted">{action.rationale}</p>
                              <div className="flex flex-wrap gap-2">
                                {action.target_field ? <Badge tone="neutral">Field: {action.target_field}</Badge> : null}
                                {(action.preview_rows_affected ?? 0) > 0 ? (
                                  <Badge tone="neutral">{formatNumber(action.preview_rows_affected ?? 0)} rows affected</Badge>
                                ) : null}
                              </div>
                            </div>
                            <div className="flex flex-wrap gap-2">
                              {usesModelingStatus(action) ? (
                                <>
                                  <Button
                                    variant={repairDecisions[action.action_id]?.modeling_status === "safe" ? "primary" : "secondary"}
                                    data-testid={`repair-decision-safe-${action.action_id}`}
                                    onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, modeling_status: "safe" })}
                                  >
                                    Keep reportable
                                  </Button>
                                  <Button
                                    variant={repairDecisions[action.action_id]?.modeling_status === "restricted" ? "primary" : "secondary"}
                                    data-testid={`repair-decision-restricted-${action.action_id}`}
                                    onClick={() =>
                                      onSetRepairDecision(action.action_id, { action_id: action.action_id, modeling_status: "restricted" })
                                    }
                                  >
                                    Restrict from modeling
                                  </Button>
                                  <Button
                                    variant={repairDecisions[action.action_id]?.modeling_status === "excluded" ? "primary" : "secondary"}
                                    data-testid={`repair-decision-excluded-${action.action_id}`}
                                    onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, modeling_status: "excluded" })}
                                  >
                                    Exclude from working layer
                                  </Button>
                                </>
                              ) : (
                                <>
                                  <Button
                                    variant={repairDecisions[action.action_id]?.decision === "apply" ? "primary" : "secondary"}
                                    data-testid={`repair-decision-apply-${action.action_id}`}
                                    onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, decision: "apply" })}
                                  >
                                    Apply
                                  </Button>
                                  <Button
                                    variant={repairDecisions[action.action_id]?.decision === "defer" ? "primary" : "secondary"}
                                    data-testid={`repair-decision-defer-${action.action_id}`}
                                    onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, decision: "defer" })}
                                  >
                                    Defer
                                  </Button>
                                </>
                              )}
                            </div>
                          </div>
                          <div className="mt-4 grid gap-3 md:grid-cols-3">
                            {usesModelingStatus(action) ? (
                              <>
                                <MiniCard
                                  label="Missingness burden"
                                  value={
                                    action.missingness_evidence
                                      ? `${formatPercent(action.missingness_evidence.null_ratio ?? 0, 0)} missing, ${formatNumber(action.missingness_evidence.null_count ?? 0)} null, ${formatNumber(action.missingness_evidence.blank_count ?? 0)} blank`
                                      : "Missingness evidence is not available."
                                  }
                                />
                                <MiniCard
                                  label="Observed values"
                                  value={joinExamples(action.missingness_evidence?.non_null_examples ?? [], "No populated examples were captured yet")}
                                />
                                <MiniCard
                                  label="Downstream effect"
                                  value={
                                    action.missingness_evidence?.downstream_risk ??
                                    action.downstream_impact ??
                                    "This choice controls whether the field remains eligible for modeling and reporting."
                                  }
                                />
                              </>
                            ) : (
                              <>
                                <MiniCard
                                  label="Current state"
                                  value={joinExamples(action.preview_before_examples, "No transformed examples yet")}
                                />
                                <MiniCard
                                  label="Proposed state"
                                  value={joinExamples(action.preview_after_examples, "No transformed examples yet")}
                                />
                                <MiniCard
                                  label="If deferred"
                                  value={
                                    action.downstream_impact ??
                                    "The current values stay untouched and the unresolved issue remains visible as residual risk."
                                  }
                                />
                              </>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
          {effectivePage === "build" ? (
            <div className="grid gap-4 xl:grid-cols-[1.08fr_0.92fr]">
              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <SectionTitle
                  icon={<WandSparkles className="h-4 w-4 text-accent" />}
                  title="Build the working layer"
                  subtitle="This step turns the strategy and decisions into a concrete downstream asset."
                />
                <Note>
                  The working layer is the cleaned dataset Module 3 inherits. It preserves approved repairs, the proof receipt,
                  and the residual risk story so the next module knows exactly what changed.
                </Note>
                <div className="grid gap-3 md:grid-cols-3">
                  <MiniMetric label="Safe repairs" value={safeActions.length} />
                  <MiniMetric label="Approved after review" value={reviewApplyActions.length} />
                  <MiniMetric label="Deferred into residual risk" value={reviewDeferredActions.length} />
                </div>
                {unresolvedReviewActions.length > 0 ? (
                  <Note tone="warning">
                    Resolve {unresolvedReviewActions.length} remaining review decision
                    {unresolvedReviewActions.length === 1 ? "" : "s"} before building.
                  </Note>
                ) : null}
              </div>
              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <Insight
                  title="What will execute"
                  items={[
                    `${safeActions.length} recommended repair${safeActions.length === 1 ? "" : "s"} will auto-apply.`,
                    `${reviewApplyActions.length} review-required decision${reviewApplyActions.length === 1 ? "" : "s"} are currently resolved for build.`,
                    `${reviewDeferredActions.length} transform repair${reviewDeferredActions.length === 1 ? "" : "s"} will remain deferred and visible as residual risk.`,
                  ]}
                />
                <Button data-testid="build-working-layer" disabled={isBusy || buildDisabled} onClick={() => void onApprove()}>
                  {isBusy ? "Building working layer..." : "Build working layer"}
                </Button>
              </div>
            </div>
          ) : null}

          {effectivePage === "proof_preview" ? (
            <div className="space-y-4" data-testid="repair-page-proof-preview">
              <div className="rounded-[24px] border border-line bg-white/60 p-4">
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <SectionTitle
                    icon={<FileCheck2 className="h-4 w-4 text-accent" />}
                    title="Grouped change receipts"
                    subtitle="Group receipts by field first so the operator can scan impact quickly instead of reading every action card."
                  />
                  <div className="flex flex-wrap gap-2">
                    <Badge tone="accent">{formatNumber(repairExecutionReceipt?.applied_action_ids?.length ?? 0)} applied</Badge>
                    <Badge tone={repairExecutionReceipt?.deferred_action_ids?.length ? "warning" : "neutral"}>
                      {formatNumber(repairExecutionReceipt?.deferred_action_ids?.length ?? 0)} deferred
                    </Badge>
                    <Badge tone="neutral">{formatNumber(filteredReceiptGroups.length)} groups</Badge>
                  </div>
                </div>
                <div className="mt-4 grid gap-3 lg:grid-cols-[minmax(0,1fr)_220px]">
                  <label className="rounded-[18px] border border-line bg-surface px-3 py-3">
                    <span className="text-xs uppercase tracking-[0.16em] text-muted">Search grouped receipts</span>
                    <div className="mt-2 flex items-center gap-2 text-sm text-muted">
                      <Search className="h-4 w-4" />
                      <input
                        data-testid="receipt-group-search"
                        value={receiptSearch}
                        onChange={(event) => {
                          setReceiptSearch(event.target.value);
                          setReceiptPage(0);
                        }}
                        placeholder="Search fields, actions, or impact"
                        className="w-full bg-transparent outline-none"
                      />
                    </div>
                  </label>
                  <FilterSelect
                    label="Receipt status"
                    testId="receipt-group-status-filter"
                    value={receiptStatusFilter === "all" ? "" : receiptStatusFilter}
                    options={[
                      { value: "applied", label: "Applied" },
                      { value: "deferred", label: "Deferred" },
                      { value: "failed", label: "Failed" },
                      { value: "skipped", label: "No dataset change" },
                    ]}
                    onChange={(value) => {
                      setReceiptStatusFilter((value || "all") as ReceiptStatusFilter);
                      setReceiptPage(0);
                    }}
                  />
                </div>
                {(repairExecutionReceipt?.summary ?? []).length > 0 ? (
                  <div className="mt-4 grid gap-2">
                    {(repairExecutionReceipt?.summary ?? []).map((item) => (
                      <Note key={item}>{item}</Note>
                    ))}
                  </div>
                ) : null}
                {receiptGroups.length > 0 ? (
                  <div className="mt-4 overflow-hidden rounded-[22px] border border-line bg-surface">
                    <div className="overflow-auto">
                      <table className="min-w-full divide-y divide-line text-sm">
                        <thead className="bg-white/80">
                          <tr>
                            <th className="px-4 py-3 text-left font-semibold text-muted">Receipt group</th>
                            <th className="px-4 py-3 text-left font-semibold text-muted">Status mix</th>
                            <th className="px-4 py-3 text-left font-semibold text-muted">Rows changed</th>
                            <th className="px-4 py-3 text-left font-semibold text-muted">Affected fields</th>
                            <th className="px-4 py-3 text-left font-semibold text-muted">Impact</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-line">
                          {pagedReceiptGroups.map((group) => (
                            <tr
                              key={group.key}
                              data-testid={`receipt-group-row-${group.keySlug}`}
                              className={`cursor-pointer align-top transition ${
                                selectedReceiptGroupKey === group.key ? "bg-accent-soft/45" : "bg-white"
                              }`}
                              onClick={() => void focusReceiptGroup(group)}
                            >
                              <td className="px-4 py-3">
                                <div className="space-y-2">
                                  <p className="font-semibold text-foreground">{group.label}</p>
                                  <p className="text-xs uppercase tracking-[0.14em] text-muted">
                                    {group.entries.length} action{group.entries.length === 1 ? "" : "s"}
                                  </p>
                                </div>
                              </td>
                              <td className="px-4 py-3">
                                <div className="flex flex-wrap gap-2">
                                  {renderStatusCount(group.statusCounts.applied, "applied", "accent")}
                                  {renderStatusCount(group.statusCounts.deferred, "deferred", "warning")}
                                  {renderStatusCount(group.statusCounts.failed, "failed", "danger")}
                                  {renderStatusCount(group.statusCounts.skipped, "no dataset change", "neutral")}
                                </div>
                              </td>
                              <td className="px-4 py-3 font-semibold text-foreground">
                                {formatNumber(group.rowsChanged)}
                              </td>
                              <td className="px-4 py-3">
                                <div className="flex flex-wrap gap-2">
                                  {group.affectedFields.slice(0, 3).map((field) => (
                                    <Badge key={field} tone="neutral">
                                      {field}
                                    </Badge>
                                  ))}
                                  {group.affectedFields.length > 3 ? (
                                    <Badge tone="neutral">+{group.affectedFields.length - 3} more</Badge>
                                  ) : null}
                                </div>
                              </td>
                              <td className="px-4 py-3 text-sm leading-6 text-muted">{group.impactSummary}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                ) : (
                  <div className="mt-4">
                    <Note>Execution receipts will appear here after the working layer is built.</Note>
                  </div>
                )}
                {filteredReceiptGroups.length > RECEIPT_GROUP_PAGE_SIZE ? (
                  <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                    <p className="text-sm text-muted">
                      Page {Math.min(receiptPage + 1, receiptPageCount)} of {receiptPageCount}
                    </p>
                    <div className="flex gap-2">
                      <Button
                        variant="secondary"
                        disabled={receiptPage === 0}
                        onClick={() => setReceiptPage((current) => Math.max(0, current - 1))}
                      >
                        Previous
                      </Button>
                      <Button
                        variant="secondary"
                        disabled={receiptPage >= receiptPageCount - 1}
                        onClick={() => setReceiptPage((current) => Math.min(receiptPageCount - 1, current + 1))}
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>

              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <SectionTitle
                  icon={<Eye className="h-4 w-4 text-accent" />}
                  title="Cleaned dataset preview"
                  subtitle="Inspect a sampled changed-first view of the same cleaned working layer that downloads as CSV."
                />
                <Note>
                  {workingLayerPreview?.sample_strategy ??
                    "Changed rows are sampled first, followed by unchanged context rows."}{" "}
                  {(workingLayerPreview?.null_export_behavior ?? "blank_csv") === "blank_csv"
                    ? "Downloaded CSV files write nulls as blank cells."
                    : null}
                </Note>
                <div className="rounded-[20px] border border-line bg-white/70 px-4 py-3 text-sm leading-6 text-muted">
                  <div className="flex items-center gap-2">
                    <p className="font-semibold text-foreground">Preview scope</p>
                    <InfoHint
                      label="Preview scope"
                      detail="The grid is a sampled evidence view. Browse receipt groups to inspect what changed, but only explicit focus actions should narrow the grid."
                    />
                  </div>
                  <p className="mt-1">
                    {workingLayerPreview?.empty_reason
                      ? "The preview may be empty when the current focus narrows the sample too far."
                      : "The default view should stay on sampled rows unless you explicitly focus it."}
                  </p>
                </div>
                <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_220px_220px]">
                  <label className="rounded-[18px] border border-line bg-surface px-3 py-3">
                    <span className="text-xs uppercase tracking-[0.16em] text-muted">Search sample rows</span>
                    <div className="mt-2 flex items-center gap-2 text-sm text-muted">
                      <Search className="h-4 w-4" />
                      <input
                        data-testid="working-layer-search"
                        value={previewSearch}
                        onChange={(event) => updatePreviewUiState({ previewSearch: event.target.value })}
                        placeholder="Search row values, fields, or action ids"
                        className="w-full bg-transparent outline-none"
                      />
                    </div>
                  </label>
                  <FilterSelect
                    label="Action filter"
                    testId="working-layer-action-filter"
                    value={visibleActionId ?? ""}
                    options={previewActionFilters.map((filter) => ({
                      value: filter.key,
                      label: `${filter.label} (${filter.count ?? 0})`,
                    }))}
                    onChange={async (value) => {
                      const next = value || null;
                      updatePreviewUiState({ selectedReceiptGroupKey: null, selectedRowIndex: null });
                      await requestPreview({
                        mode: previewMode,
                        actionId: next,
                        fieldName: visibleFieldName,
                      });
                    }}
                  />
                  <FilterSelect
                    label="Field filter"
                    testId="working-layer-field-filter"
                    value={visibleFieldName ?? ""}
                    options={previewFieldFilters.map((filter) => ({
                      value: filter.key,
                      label: `${filter.label} (${filter.count ?? 0})`,
                    }))}
                    onChange={async (value) => {
                      const next = value || null;
                      updatePreviewUiState({ selectedReceiptGroupKey: null, selectedRowIndex: null });
                      await requestPreview({
                        mode: previewMode,
                        actionId: visibleActionId,
                        fieldName: next,
                      });
                    }}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <Button
                    variant={showChangedOnly ? "primary" : "secondary"}
                    data-testid="working-layer-changed-only"
                    onClick={() => {
                      const next = !showChangedOnly;
                      void requestPreview({
                        mode: next ? "changed_only" : "all",
                        actionId: visibleActionId,
                        fieldName: visibleFieldName,
                      });
                    }}
                  >
                    {showChangedOnly ? "Showing changed rows only" : "Show changed rows only"}
                  </Button>
                  <Badge tone="neutral">{formatNumber(previewRows.length)} rows visible</Badge>
                  <Badge tone={showChangedOnly || visibleActionId || visibleFieldName ? "accent" : "neutral"}>
                    {previewScopeLabel}
                  </Badge>
                  {selectedReceiptGroupKey && selectedReceiptGroup ? <Badge tone="accent">Inspecting {selectedReceiptGroup.label}</Badge> : null}
                  {(visibleActionId || visibleFieldName) && previewRows.length > 0 ? (
                    <Button variant="secondary" data-testid="clear-preview-focus" onClick={() => void clearPreviewFocus()}>
                      Clear preview focus
                    </Button>
                  ) : null}
                  {workingLayerPreview?.truncated ? <Badge tone="warning">Preview is sampled</Badge> : null}
                </div>
                {previewScopeLabel !== "All sampled rows" ? (
                  <Note>
                    Scope: {previewScopeLabel}. Receipt browsing is separate from preview focus, so only explicit focus actions
                    can narrow the sampled dataset view.
                  </Note>
                ) : null}
                {(workingLayerPreview?.deferred_summary ?? []).map((item: string) => (
                  <Note key={item} tone="warning">
                    {item}
                  </Note>
                ))}
                {workingLayerPreview ? (
                  <>
                    {previewRows.length > 0 ? (
                      <div className="overflow-hidden rounded-[22px] border border-line bg-surface">
                        <div className="overflow-auto">
                          <table className="min-w-full divide-y divide-line text-sm">
                            <thead className="bg-white/70">
                              <tr>
                                <th className="px-3 py-3 text-left font-semibold text-muted">Row</th>
                                <th className="px-3 py-3 text-left font-semibold text-muted">State</th>
                                {previewColumns.map((column: string) => (
                                  <th key={column} className="px-3 py-3 text-left font-semibold text-muted">
                                    {column}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-line">
                              {previewRows.map((row: WorkingLayerPreviewRow) => (
                                <tr
                                  key={row.row_index}
                                  data-testid={`working-layer-row-${row.row_index}`}
                                className={`cursor-pointer ${
                                  selectedRowIndex === row.row_index
                                    ? "bg-accent-soft/45"
                                    : row.changed
                                      ? "bg-white"
                                      : "bg-white/70"
                                }`}
                                  onClick={() => updatePreviewUiState({ selectedRowIndex: row.row_index })}
                                >
                                  <td className="px-3 py-3 text-muted">#{row.row_index + 1}</td>
                                  <td className="px-3 py-3">
                                    <Badge tone={row.changed ? "accent" : "neutral"}>
                                      {row.changed ? "Changed" : "Context"}
                                    </Badge>
                                  </td>
                                  {previewColumns.map((column: string) => (
                                    <td key={`${row.row_index}-${column}`} className="px-3 py-3">
                                      {renderPreviewValue(row.values?.[column])}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ) : (
                      <div className="rounded-[22px] border border-dashed border-line-strong bg-surface px-5 py-6">
                        <p className="text-sm font-semibold text-foreground">No sampled rows are currently in view</p>
                        <p className="mt-2 text-sm leading-6 text-muted">{previewEmptyReason}</p>
                        <div className="mt-4 flex flex-wrap gap-2">
                          {(visibleActionId || visibleFieldName) && (
                            <Button variant="secondary" data-testid="empty-clear-preview-focus" onClick={() => void clearPreviewFocus()}>
                              Clear preview focus
                            </Button>
                          )}
                          <Button variant="secondary" data-testid="show-all-sampled-rows" onClick={() => void showAllSampledRows()}>
                            Show all sampled rows
                          </Button>
                          {previewSearch.trim() ? (
                            <Button
                              variant="secondary"
                              data-testid="clear-preview-search"
                              onClick={() => updatePreviewUiState({ previewSearch: "" })}
                            >
                              Clear search
                            </Button>
                          ) : null}
                        </div>
                      </div>
                    )}
                    <div className="grid gap-4 xl:grid-cols-[0.9fr_1.1fr]">
                      <Insight
                        title="Sample summary"
                        items={[
                          `${formatNumber(workingLayerPreview.changed_row_count ?? 0)} rows in the working layer carry a changed marker.`,
                          `${formatNumber(previewRows.length)} sampled rows are currently in view.`,
                          showChangedOnly
                            ? `Changed-only mode is active.`
                            : "Changed rows are prioritized and unchanged context rows remain for comparison.",
                        ]}
                      />
                      <div className="rounded-[22px] border border-line bg-surface p-4">
                        <p className="text-sm font-semibold text-foreground">Selected row detail</p>
                        {selectedRow ? (
                          <div className="mt-3 space-y-3">
                            <TokenRow label="Affected actions" items={selectedRow.action_ids ?? []} emptyLabel="No action links." />
                            <TokenRow label="Changed fields" items={selectedRow.changed_fields ?? []} emptyLabel="No changed fields." />
                            <Note>
                              This detail view is a quick check on the current sample. Use the receipt drawer to see how the action changed the row.
                            </Note>
                          </div>
                        ) : (
                          <p className="mt-3 text-sm leading-6 text-muted">
                            Click a sampled row to see which repair actions and fields affected it.
                          </p>
                        )}
                      </div>
                    </div>
                  </>
                ) : (
                  <Note>The cleaned dataset preview will appear here after the working layer is built.</Note>
                )}
              </div>

              {selectedReceiptGroupKey && selectedReceiptGroup ? (
                <ReceiptDetailDrawer
                  group={selectedReceiptGroup}
                  onClose={() => updatePreviewUiState({ selectedReceiptGroupKey: null })}
                  onFocusAction={async (entry) => {
                    await requestPreview({
                      mode: previewMode,
                      actionId: entry.action_id,
                      fieldName: entry.field_name ?? null,
                    });
                  }}
                />
              ) : null}
            </div>
          ) : null}

          {effectivePage === "working_layer" ? (
            <div className="grid gap-4 xl:grid-cols-[1.08fr_0.92fr]" data-testid="repair-page-working-layer">
              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <SectionTitle
                  icon={<Layers3 className="h-4 w-4 text-accent" />}
                  title="Working layer created"
                  subtitle="This is the exact cleaned asset that Module 3 will inherit."
                />
                <Note>
                  The working layer is the cleaned dataset Module 3 inherits. It preserves approved repairs, the proof receipt,
                  and the residual risk story so the next module knows exactly what changed.
                </Note>
                <div className="rounded-[22px] border border-line bg-surface p-4">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                    <div className="space-y-2">
                      <p className="text-sm font-semibold text-foreground">Working-layer outcome</p>
                      <p className="text-sm leading-6 text-muted">
                        Download the cleaned CSV or reopen the preview if you want to inspect the same sampled changed rows again.
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Button data-testid="download-working-layer" onClick={() => void onDownloadWorkingLayer?.()}>
                        Download cleaned CSV
                        <Download className="ml-2 h-4 w-4" />
                      </Button>
                      <Button variant="secondary" data-testid="open-proof-preview" onClick={() => setPage("proof_preview")}>
                        Preview cleaned dataset
                      </Button>
                    </div>
                  </div>
                </div>
                <div className="grid gap-3 md:grid-cols-4">
                  <MiniMetric label="Rows" value={workingLayerSummary?.row_count ?? cleanedDataset?.row_count ?? 0} />
                  <MiniMetric label="Columns" value={workingLayerSummary?.column_count ?? cleanedDataset?.column_count ?? 0} />
                  <MiniMetric label="Safe fields" value={workingLayerSummary?.modeling_safe_fields?.length ?? 0} />
                  <MiniMetric label="Restricted" value={workingLayerSummary?.restricted_fields?.length ?? 0} />
                </div>
                {(workingLayerSummary?.summary ?? []).map((item) => (
                  <Note key={item}>{item}</Note>
                ))}
                <Insight
                  title="Export note"
                  items={[
                    "Structural cleanup trims whitespace and converts blank placeholders into explicit nulls.",
                    "Deterministic canonicalization only standardizes exact payer, state, and sex-code aliases.",
                    "Downloaded CSV files write nulls as blank cells.",
                    "Ambiguous or unmapped values remain as-is unless an exact deterministic map exists.",
                  ]}
                />
                <div className="grid gap-3 lg:grid-cols-2">
                  <TokenRow
                    label="Safe for modeling"
                    items={workingLayerSummary?.modeling_safe_fields ?? []}
                    emptyLabel="No fields are currently marked safe for modeling."
                  />
                  <TokenRow
                    label="Restricted or protected"
                    items={workingLayerSummary?.restricted_fields ?? []}
                    emptyLabel="No restricted fields were recorded."
                  />
                  <TokenRow
                    label="Protected fields"
                    items={workingLayerSummary?.protected_fields ?? []}
                    emptyLabel="No protected fields were recorded."
                  />
                  <TokenRow
                    label="Excluded fields"
                    items={workingLayerSummary?.excluded_fields ?? []}
                    emptyLabel="No fields were excluded from the working layer."
                  />
                </div>
              </div>
              <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
                <Insight
                  title="Readiness reasons"
                  items={modelingReadiness?.reasons ?? ["Readiness reasons will appear here after verification."]}
                />
                <Insight
                  title="Residual risk that carries forward"
                  items={residualRiskSummary?.summary ?? ["Residual risk remains empty after the current build."]}
                />
                {(residualRiskSummary?.items ?? []).slice(0, 5).map((item, index) => (
                  <Note
                    key={residualRiskItemKey(item, index)}
                    tone={item.severity === "error" ? "danger" : "warning"}
                  >
                    {item.title}: {item.description}
                  </Note>
                ))}
                {(residualRiskSummary?.items ?? []).length > 0 ? (
                  <div className="rounded-[22px] border border-line bg-white/70 p-4">
                    <div className="flex items-center gap-2">
                      <p className="text-sm font-semibold text-foreground">Residual risk review</p>
                      <InfoHint
                        label="Residual risk review"
                        detail="These items explain what still needs operator attention after the working layer build and where that issue should be reviewed next."
                      />
                    </div>
                    <div className="mt-3 space-y-2">
                      {(residualRiskSummary?.items ?? []).slice(0, 5).map((item, index) => (
                        <div
                          key={residualRiskItemKey(item, index)}
                          className="rounded-[18px] bg-surface px-3 py-3 text-sm leading-6 text-muted"
                        >
                          <p className="font-semibold text-foreground">{item.title}</p>
                          <p className="mt-1">{item.description}</p>
                          {(item.affected_fields ?? []).length > 0 ? (
                            <p className="mt-1 text-xs uppercase tracking-[0.14em] text-muted">
                              Affected fields: {(item.affected_fields ?? []).join(", ")}
                            </p>
                          ) : null}
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
                <div className="rounded-[22px] border border-line bg-surface p-4">
                  <p className="text-sm font-semibold text-foreground">Module 3 gate</p>
                  <p className="mt-2 text-sm leading-6 text-muted">
                    Continue only after the proof, preview, and residual-risk outcomes are explicit.
                  </p>
                  <div className="mt-4">
                      <Button
                        data-testid="continue-to-report"
                        disabled={!hasCompleteExecutionArtifacts || !canContinueToContract || !onContinue}
                        onClick={() => void onContinue?.()}
                      >
                      Continue to report
                      <ArrowRight className="ml-2 h-4 w-4" />
                    </Button>
                  </div>
                </div>
              </div>
            </div>
          ) : null}

          <div className="sticky bottom-3 z-10 rounded-[20px] border border-line-strong bg-white/92 px-4 py-2.5 shadow-[0_16px_30px_rgba(15,23,42,0.10)] backdrop-blur">
            <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Badge tone="accent">{safeActions.length + reviewApplyActions.length} applying now</Badge>
                <Badge tone={reviewDeferredActions.length > 0 ? "warning" : "neutral"}>
                  {reviewDeferredActions.length} deferred
                </Badge>
                <Badge tone={unresolvedReviewActions.length > 0 ? "warning" : "accent"}>
                  {unresolvedReviewActions.length > 0 ? `${unresolvedReviewActions.length} need decisions` : "All decisions resolved"}
                </Badge>
              </div>
              {!hasCompleteExecutionArtifacts ? (
                <Button
                  data-testid="build-working-layer-sticky"
                  disabled={isBusy || buildDisabled}
                  onClick={() => void onApprove()}
                >
                  {isBusy ? "Building..." : "Build working layer"}
                </Button>
              ) : (
                <Button
                  data-testid="working-layer-continue"
                  disabled={!canContinueToContract || !onContinue}
                  onClick={() => void onContinue?.()}
                >
                  Continue to report
                  <ArrowRight className="ml-2 h-4 w-4" />
                </Button>
              )}
            </div>
          </div>
        </>
      ) : (
        <div className="rounded-[24px] border border-dashed border-line-strong bg-white/40 p-6 text-sm leading-7 text-muted">
          The repair step appears after profiling generates a reviewable repair strategy.
        </div>
      )}
    </Card>
  );
}

function CompactMetricChip({
  label,
  value,
  helper,
  icon,
}: {
  label: string;
  value: string;
  helper: string;
  icon: ReactNode;
}) {
  return (
    <div className="inline-flex min-w-[170px] items-center gap-3 rounded-full border border-line bg-white/70 px-4 py-3">
      <span className="inline-flex rounded-full bg-accent-soft p-2 text-accent">{icon}</span>
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <p className="text-[11px] uppercase tracking-[0.16em] text-muted">{label}</p>
          <InfoHint label={label} detail={helper} />
        </div>
        <p className="mt-1 truncate text-sm font-semibold text-foreground">{value}</p>
      </div>
    </div>
  );
}

function ReceiptDetailDrawer({
  group,
  onClose,
  onFocusAction,
}: {
  group: ReceiptGroup;
  onClose: () => void;
  onFocusAction: (entry: RepairExecutionReceiptEntry) => Promise<void>;
}) {
  return (
    <div className="pointer-events-none fixed inset-0 z-40 flex items-end p-4 sm:items-stretch sm:justify-end">
      <div className="pointer-events-auto max-h-[82vh] w-full overflow-hidden rounded-[26px] border border-line-strong bg-white shadow-[0_28px_70px_rgba(15,23,42,0.22)] sm:max-w-[560px]">
        <div className="flex items-start justify-between gap-4 border-b border-line px-4 py-3">
          <div className="space-y-1">
            <p className="text-xs font-semibold uppercase tracking-[0.16em] text-muted">Receipt detail</p>
            <h3 className="text-xl font-semibold text-foreground">{group.label}</h3>
            <p className="text-sm text-muted">{group.impactSummary}</p>
          </div>
          <button
            type="button"
            aria-label="Close receipt detail drawer"
            className="rounded-full border border-line bg-white p-2 text-muted transition hover:text-foreground"
            onClick={onClose}
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="max-h-[calc(82vh-78px)] space-y-3 overflow-auto px-4 py-3 sm:max-h-[calc(100vh-120px)]">
          <div className="grid gap-3 md:grid-cols-3">
            <MiniMetric label="Rows changed" value={group.rowsChanged} />
            <MiniMetric label="Actions" value={group.entries.length} />
            <MiniMetric label="Fields" value={group.affectedFields.length} />
          </div>
          {group.rowsChanged === 0 ? (
            <Note>
              This receipt group did not produce sampled row changes, so the preview cannot be focused on it.
            </Note>
          ) : null}
          <TokenRow
            label="Affected fields"
            items={group.affectedFields}
            emptyLabel="No fields were linked to this receipt group."
          />
          <div className="space-y-3">
            {group.entries.map((entry) => {
              const focusDisabled = !canFocusReceiptEntry(entry);
              const normalizedStatus = normalizeReceiptStatus(entry.status);
              return (
                <div key={entry.action_id} className="rounded-[22px] border border-line bg-surface p-3.5">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <p className="text-sm font-semibold text-foreground">{entry.description}</p>
                        <Badge tone={statusTone(normalizedStatus)}>{receiptStatusLabel(normalizedStatus)}</Badge>
                      </div>
                      <p className="text-sm leading-6 text-muted">
                        {entry.downstream_impact ?? "This receipt affects the working layer and downstream interpretation."}
                      </p>
                      <p className="text-xs uppercase tracking-[0.14em] text-muted">
                        {entry.field_name ? `Field: ${entry.field_name}` : `Action: ${entry.action_id}`}
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button variant="secondary" disabled={focusDisabled} onClick={() => void onFocusAction(entry)}>
                        Show affected sampled rows
                      </Button>
                      {focusDisabled ? (
                        <InfoHint
                          label="Preview unavailable"
                          detail="This receipt did not produce sampled row changes."
                        />
                      ) : null}
                    </div>
                  </div>
                <div className="mt-3 grid gap-3 lg:grid-cols-3">
                  <MiniCard label="Before" value={joinExamples(entry.before_examples, "No examples")} />
                  <MiniCard label="After" value={joinExamples(entry.after_examples, "No examples")} />
                  <MiniCard
                    label="Why it matters"
                    value={entry.downstream_impact ?? "Improves the working layer downstream."}
                  />
                </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}

function SectionTitle({ icon, title, subtitle }: { icon: ReactNode; title: string; subtitle: string }) {
  return (
    <div className="flex items-center gap-2">
      {icon}
      <div>
        <p className="text-sm font-semibold text-foreground">{title}</p>
        <p className="text-xs text-muted">{subtitle}</p>
      </div>
    </div>
  );
}

function Note({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "neutral" | "warning" | "danger";
}) {
  const toneClass =
    tone === "warning"
      ? "border-warning/30 bg-warning-soft/35"
      : tone === "danger"
        ? "border-rose-200 bg-rose-50"
        : "border-line bg-surface";
  return <div className={`rounded-[20px] border px-4 py-3 text-sm leading-6 text-muted ${toneClass}`}>{children}</div>;
}

function Insight({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="rounded-[22px] border border-line bg-surface p-4">
      <p className="text-sm font-semibold text-foreground">{title}</p>
      <div className="mt-3 space-y-2">
        {items.map((item) => (
          <div key={item} className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">
            {item}
          </div>
        ))}
      </div>
    </div>
  );
}

function MiniMetric({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-[20px] border border-line bg-surface px-4 py-3">
      <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
      <p className="mt-2 text-xl font-semibold text-foreground">{formatNumber(value)}</p>
    </div>
  );
}

function MiniCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[18px] border border-line bg-surface px-3 py-3">
      <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
      <p className="mt-2 text-sm leading-6 text-foreground">{value}</p>
    </div>
  );
}

function FilterSelect({
  label,
  testId,
  value,
  options,
  onChange,
}: {
  label: string;
  testId: string;
  value: string;
  options: Array<{ value: string; label: string }>;
  onChange: (value: string) => void;
}) {
  return (
    <label className="rounded-[18px] border border-line bg-surface px-3 py-3 text-sm">
      <span className="text-xs uppercase tracking-[0.16em] text-muted">{label}</span>
      <select
        data-testid={testId}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="mt-2 w-full bg-transparent text-foreground outline-none"
      >
        <option value="">All</option>
        {options.map((option: { value: string; label: string }) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function TokenRow({ label, items, emptyLabel }: { label: string; items: string[]; emptyLabel: string }) {
  const detail =
    label === "Safe for modeling"
      ? "These fields are safe enough to feed into semantic profiling and early report planning."
      : label === "Restricted or protected"
        ? "These fields may be useful evidence, but they are not ideal for direct modeling because they behave like identifiers, codes, or sensitive references."
        : label === "Protected fields"
          ? "Protected fields should be treated as reference-like values that the system should not casually normalize or aggregate."
          : label === "Excluded fields"
            ? "Excluded fields stay out of the working layer because they are not reliable or not appropriate for downstream modeling."
            : null;
  return (
    <div className="rounded-[22px] border border-line bg-surface p-4">
      <div className="flex items-center gap-2">
        <p className="text-sm font-semibold text-foreground">{label}</p>
        {detail ? <InfoHint label={label} detail={detail} /> : null}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {(items.length > 0 ? items : [emptyLabel]).map((item: string) => (
          <Badge key={item} tone={items.length > 0 ? "neutral" : "warning"}>
            {item}
          </Badge>
        ))}
      </div>
    </div>
  );
}

function canFocusReceiptEntry(entry: RepairExecutionReceiptEntry): boolean {
  if ((entry.rows_changed ?? 0) <= 0) {
    return false;
  }
  const normalizedStatus = normalizeReceiptStatus(entry.status);
  return normalizedStatus !== "skipped";
}

function receiptStatusLabel(status: Exclude<ReceiptStatusFilter, "all">): string {
  if (status === "applied") {
    return "Applied";
  }
  if (status === "deferred") {
    return "Deferred";
  }
  if (status === "failed") {
    return "Failed";
  }
  return "No dataset change";
}

function describePreviewScope({
  mode,
  actionLabel,
  fieldName,
}: {
  mode: "all" | "changed_only";
  actionLabel: string | null;
  fieldName: string | null;
}): string {
  const segments: string[] = [];
  if (mode === "changed_only") {
    segments.push("Changed rows only");
  }
  if (fieldName) {
    segments.push(`Focused on ${fieldName}`);
  } else if (actionLabel) {
    segments.push(`Focused on ${actionLabel}`);
  }
  if (segments.length === 0) {
    return "All sampled rows";
  }
  return segments.join(" | ");
}

function renderStatusCount(count: number, label: string, tone: "accent" | "warning" | "danger" | "neutral") {
  if (count === 0) {
    return null;
  }
  return <Badge tone={tone}>{count} {label}</Badge>;
}

function statusTone(status: string | null | undefined): "accent" | "warning" | "danger" | "neutral" {
  if (status === "applied") {
    return "accent";
  }
  if (status === "deferred") {
    return "warning";
  }
  if (status === "failed") {
    return "danger";
  }
  return "neutral";
}

function groupReceiptEntries(entries: RepairExecutionReceiptEntry[]): ReceiptGroup[] {
  const grouped = new Map<string, ReceiptGroup>();

  for (const entry of entries) {
    const keyBase = entry.field_name?.trim() || entry.kind?.trim() || "general";
    const key = entry.field_name ? `field:${entry.field_name}` : `kind:${keyBase}`;
    const nextStatus = normalizeReceiptStatus(entry.status);
    const current = grouped.get(key);

    if (current) {
      current.entries.push(entry);
      current.actionIds = uniqueStrings([...current.actionIds, entry.action_id]);
      current.affectedFields = uniqueStrings([
        ...current.affectedFields,
        ...(entry.field_name ? [entry.field_name] : []),
      ]);
      current.rowsChanged += entry.rows_changed ?? 0;
      current.statusCounts[nextStatus] += 1;
      current.impactSummary = summarizeReceiptGroupImpact(current.entries);
      continue;
    }

    grouped.set(key, {
      key,
      keySlug: toSlug(key),
      label: entry.field_name?.trim() || sentenceCase(entry.kind ?? "general"),
      fieldName: entry.field_name ?? null,
      kind: entry.kind ?? null,
      entries: [entry],
      actionIds: [entry.action_id],
      affectedFields: entry.field_name ? [entry.field_name] : [],
      rowsChanged: entry.rows_changed ?? 0,
      statusCounts: {
        all: 0,
        applied: 0,
        deferred: 0,
        failed: 0,
        skipped: 0,
      },
      impactSummary: summarizeReceiptGroupImpact([entry]),
    });
    const created = grouped.get(key);
    if (created) {
      created.statusCounts[nextStatus] += 1;
    }
  }

  return Array.from(grouped.values()).sort((left, right) => {
    if (right.rowsChanged !== left.rowsChanged) {
      return right.rowsChanged - left.rowsChanged;
    }
    return left.label.localeCompare(right.label);
  });
}

function summarizeReceiptGroupImpact(entries: RepairExecutionReceiptEntry[]): string {
  const explicit = uniqueStrings(
    entries.map((entry) => entry.downstream_impact).filter((item): item is string => Boolean(item)),
  );
  if (explicit.length > 0) {
    return explicit[0];
  }
  const field = entries.find((entry) => entry.field_name)?.field_name;
  if (field) {
    return `${entries.length} receipt action${entries.length === 1 ? "" : "s"} affect ${field}.`;
  }
  return `${entries.length} receipt action${entries.length === 1 ? "" : "s"} are grouped here for review.`;
}

function normalizeReceiptStatus(status: string | null | undefined): Exclude<ReceiptStatusFilter, "all"> {
  if (status === "applied" || status === "deferred" || status === "failed") {
    return status;
  }
  return "skipped";
}

function uniqueStrings(items: string[]): string[] {
  return Array.from(new Set(items.filter(Boolean)));
}

function residualRiskItemKey(item: ResidualRiskItem, index: number): string {
  const parts = [
    item.code?.trim() ?? "",
    item.title?.trim() ?? "",
    item.description?.trim() ?? "",
    (item.affected_fields ?? []).join("|"),
  ].filter(Boolean);
  return parts.length > 0 ? parts.join("::") : `residual-risk-${index}`;
}

function describeRepairStrategistStatus(
  repairPlan: DataQualityRepairPlan | null | undefined,
): { message: string; detail?: string; tone: "warning" | "neutral" } | null {
  if (!repairPlan) {
    return null;
  }

  const preferredProvider = repairPlan.preferred_strategy_provider?.trim();
  const preferredModel = repairPlan.preferred_strategy_model?.trim();
  const effectiveProvider = repairPlan.strategy_provider?.trim();
  const effectiveModel = repairPlan.strategy_model?.trim();
  const fallbackReason = repairPlan.strategy_fallback_reason?.trim();
  const retryHint = repairPlan.strategy_retry_hint?.trim();

  if (!fallbackReason && (!preferredProvider || preferredProvider === effectiveProvider)) {
    return null;
  }

  const preferredLabel = [preferredProvider, preferredModel].filter(Boolean).join(" ");
  const effectiveLabel = [effectiveProvider, effectiveModel].filter(Boolean).join(" ");

  return {
    tone: "warning",
    message:
      preferredLabel && effectiveLabel
        ? `Module 2 preferred ${preferredLabel}, but used ${effectiveLabel} for this run.`
        : "Module 2 used a fallback strategist provider for this run.",
    detail: [fallbackReason, retryHint].filter(Boolean).join(" "),
  };
}

function toSlug(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/(^-|-$)/g, "");
}

function groupActions(actions: RepairAction[]): Array<[string, RepairAction[]]> {
  const grouped = new Map<string, RepairAction[]>();
  for (const action of actions) {
    const key = action.category ?? "field_normalization";
    grouped.set(key, [...(grouped.get(key) ?? []), action]);
  }
  return Array.from(grouped.entries());
}

function joinExamples(items: string[] | undefined, emptyLabel: string): string {
  if (!items || items.length === 0) {
    return emptyLabel;
  }
  return items.join(" | ");
}

function renderPreviewValue(value: unknown): ReactNode {
  if (value == null) {
    return <Badge tone="warning">Null</Badge>;
  }
  if (value === "") {
    return <Badge tone="neutral">Empty</Badge>;
  }
  return typeof value === "string" ? value : String(value);
}
