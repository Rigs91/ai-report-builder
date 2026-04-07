"use client";

import { ArrowRight, Download, Eye, ShieldAlert, ShieldCheck, Sparkles, WandSparkles } from "lucide-react";

import { formatNumber } from "@/lib/format";
import type { RepairAction, RepairActionDecision } from "@/lib/types";

import type { RepairStepProps } from "./repair-step";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

function usesModelingStatus(action: RepairAction) {
  return action.decision_mode === "modeling_status";
}

function decisionResolved(action: RepairAction, decision: RepairActionDecision | undefined) {
  if (!decision) {
    return false;
  }
  return usesModelingStatus(action) ? Boolean(decision.modeling_status) : Boolean(decision.decision);
}

function decisionApplies(action: RepairAction, decision: RepairActionDecision | undefined) {
  if (!decision) {
    return false;
  }
  return usesModelingStatus(action) ? decision.modeling_status === "safe" : decision.decision === "apply";
}

function decisionDeferred(action: RepairAction, decision: RepairActionDecision | undefined) {
  if (!decision || usesModelingStatus(action)) {
    return false;
  }
  return decision.decision === "defer";
}

export function GuidedRepairStep({
  repairPlan,
  cleanedDataset,
  repairExecutionReceipt,
  workingLayerSummary,
  repairSummary,
  residualRiskSummary,
  modelingReadiness,
  moduleIssue,
  repairDecisions,
  isBusy,
  isActive,
  onSetRepairDecision,
  onApprove,
  onDownloadWorkingLayer,
  onRetryRepairPlan,
  onRefreshProof,
  canContinueToContract = false,
  onContinue,
  onOpenProofExplorer,
}: RepairStepProps) {
  const actions: RepairAction[] = repairPlan?.actions ?? [];
  const reviewActions = actions.filter((action) => action.requires_review);
  const safeActions = actions.filter((action) => !action.requires_review);
  const unresolvedReviewActions = reviewActions.filter((action) => !decisionResolved(action, repairDecisions[action.action_id]));
  const appliedReviewActions = reviewActions.filter((action) => decisionApplies(action, repairDecisions[action.action_id]));
  const deferredReviewActions = reviewActions.filter((action) => decisionDeferred(action, repairDecisions[action.action_id]));
  const buildDisabled = unresolvedReviewActions.length > 0 || safeActions.length + appliedReviewActions.length === 0;
  const hasWorkingLayer = Boolean(cleanedDataset && repairExecutionReceipt && workingLayerSummary && modelingReadiness);
  const residualItems = (residualRiskSummary?.items ?? []).slice(0, 4);
  const effectiveReadinessItems = repairSummary?.residual_risks?.length
    ? repairSummary.residual_risks
    : modelingReadiness?.reasons ?? ["Readiness reasons will appear after the working layer is built."];
  const effectiveResidualItems =
    repairSummary?.residual_risks?.length
      ? repairSummary.residual_risks
      : residualItems.length > 0
        ? residualItems.map((item) => `${item.title}: ${item.description}`)
        : ["No major residual risk has been recorded yet."];

  return (
    <Card
      className={`space-y-6 p-7 transition duration-300 ${
        isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""
      }`}
      data-testid="guided-repair-step"
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Module 2</p>
          <div className="space-y-2">
            <h2 className="section-title text-3xl text-foreground">Review repair decisions and build the working layer</h2>
            <p className="max-w-3xl text-sm leading-7 text-muted">
              Guided mode reduces Module 2 to one question: what should be applied now so Module 3 inherits a safe,
              reviewable working layer.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          {!hasWorkingLayer ? (
            <Button
              data-testid="guided-build-working-layer"
              disabled={isBusy || buildDisabled}
              onClick={() => void onApprove()}
            >
              {isBusy ? "Building working layer..." : "Build working layer"}
            </Button>
          ) : (
            <Button
              data-testid="guided-continue-to-contract"
              disabled={!canContinueToContract || !onContinue}
              onClick={() => void onContinue?.()}
            >
              Continue to Module 3
            </Button>
          )}
        </div>
      </div>

      {moduleIssue ? (
        <div className="rounded-[24px] border border-warning/30 bg-warning-soft/35 px-4 py-4 text-sm leading-6 text-muted">
          <div className="flex items-start gap-3">
            <ShieldAlert className="mt-1 h-4 w-4 text-warning" />
            <div className="space-y-2">
              <p className="font-semibold text-foreground">{moduleIssue.message}</p>
              {moduleIssue.retry_hint ? <p>{moduleIssue.retry_hint}</p> : null}
              {moduleIssue.kind === "strategist_unavailable" && onRetryRepairPlan ? (
                <Button variant="secondary" data-testid="guided-retry-repair" onClick={() => void onRetryRepairPlan()}>
                  {moduleIssue.retry_label}
                </Button>
              ) : null}
              {moduleIssue.kind === "partial_proof" && onRefreshProof ? (
                <Button
                  variant="secondary"
                  data-testid="guided-refresh-repair-proof"
                  onClick={() => void onRefreshProof()}
                >
                  Refresh proof
                </Button>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <GuidedMetric label="Auto-apply" value={safeActions.length} helper="Deterministic repairs that do not need operator review." />
        <GuidedMetric label="Needs decision" value={unresolvedReviewActions.length} helper="Review-required fixes still waiting on a choice." />
        <GuidedMetric label="Approved" value={appliedReviewActions.length} helper="Review-required actions currently approved for build." />
        <GuidedMetric label="Deferred" value={deferredReviewActions.length} helper="Actions that stay visible as residual risk." />
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.05fr_0.95fr]">
        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">Recommended fixes</p>
            <InfoHint
              label="Recommended fixes"
              detail="These are the operator choices that affect whether fields stay usable in Module 3 and how much residual risk carries forward."
            />
          </div>
          {!repairPlan ? (
            <div className="rounded-[22px] border border-dashed border-line-strong bg-surface px-5 py-6 text-sm leading-7 text-muted">
              The repair strategy appears after Module 1 finishes profiling the selected sheet.
            </div>
          ) : reviewActions.length === 0 ? (
            <div className="rounded-[22px] border border-line bg-surface px-5 py-6 text-sm leading-7 text-muted">
              No review-required fixes were generated for this dataset. The working layer can be built immediately.
            </div>
          ) : (
            <div className="space-y-3">
              {reviewActions.map((action) => {
                const currentDecision = repairDecisions[action.action_id];
                return (
                  <div key={action.action_id} className="rounded-[20px] border border-line bg-surface p-4">
                    <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                      <div className="space-y-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-sm font-semibold text-foreground">{action.description}</p>
                          <Badge tone={decisionResolved(action, currentDecision) ? "accent" : "warning"}>
                            {decisionResolved(action, currentDecision) ? "Decision recorded" : "Needs decision"}
                          </Badge>
                        </div>
                        <p className="text-sm leading-6 text-muted">{action.rationale}</p>
                        <div className="flex flex-wrap gap-2">
                          {action.target_field ? <Badge tone="neutral">{`Field: ${action.target_field}`}</Badge> : null}
                          {(action.preview_rows_affected ?? 0) > 0 ? (
                            <Badge tone="neutral">{`${formatNumber(action.preview_rows_affected ?? 0)} rows affected`}</Badge>
                          ) : null}
                        </div>
                      </div>
                      <div className="flex flex-wrap gap-2">
                        {usesModelingStatus(action) ? (
                          <>
                            <Button
                              variant={currentDecision?.modeling_status === "safe" ? "primary" : "secondary"}
                              onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, modeling_status: "safe" })}
                              data-testid={`guided-repair-safe-${action.action_id}`}
                            >
                              Keep reportable
                            </Button>
                            <Button
                              variant={currentDecision?.modeling_status === "restricted" ? "primary" : "secondary"}
                              onClick={() =>
                                onSetRepairDecision(action.action_id, { action_id: action.action_id, modeling_status: "restricted" })
                              }
                              data-testid={`guided-repair-restricted-${action.action_id}`}
                            >
                              Restrict
                            </Button>
                            <Button
                              variant={currentDecision?.modeling_status === "excluded" ? "primary" : "secondary"}
                              onClick={() =>
                                onSetRepairDecision(action.action_id, { action_id: action.action_id, modeling_status: "excluded" })
                              }
                              data-testid={`guided-repair-excluded-${action.action_id}`}
                            >
                              Exclude
                            </Button>
                          </>
                        ) : (
                          <>
                            <Button
                              variant={currentDecision?.decision === "apply" ? "primary" : "secondary"}
                              onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, decision: "apply" })}
                              data-testid={`guided-repair-apply-${action.action_id}`}
                            >
                              Apply
                            </Button>
                            <Button
                              variant={currentDecision?.decision === "defer" ? "primary" : "secondary"}
                              onClick={() => onSetRepairDecision(action.action_id, { action_id: action.action_id, decision: "defer" })}
                              data-testid={`guided-repair-defer-${action.action_id}`}
                            >
                              Defer
                            </Button>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5" data-testid="guided-repair-summary">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">Outcome summary</p>
            <InfoHint
              label="Outcome summary"
              detail="This is the quick read on what will be applied now, what stays deferred, and whether Module 3 is unlocked."
            />
          </div>
          <GuidedList
            title="What executes now"
            items={
              repairSummary?.what_executes_now?.length
                ? repairSummary.what_executes_now
                : [
                    `${safeActions.length} safe repair${safeActions.length === 1 ? "" : "s"} auto-apply.`,
                    `${appliedReviewActions.length} reviewed repair${appliedReviewActions.length === 1 ? "" : "s"} are approved.`,
                    `${deferredReviewActions.length} deferred repair${deferredReviewActions.length === 1 ? "" : "s"} remain visible as residual risk.`,
                  ]
            }
          />
          <GuidedList
            title="Readiness"
            items={effectiveReadinessItems}
          />
          <GuidedList
            title="Residual risk"
            items={effectiveResidualItems}
          />
          {hasWorkingLayer ? (
            <div className="rounded-[22px] border border-line bg-surface p-4">
              <div className="flex flex-col gap-3">
                <div className="flex flex-wrap gap-2">
                  <Badge tone="accent">Working layer ready</Badge>
                  <Badge tone="neutral">{`Rows: ${formatNumber(workingLayerSummary?.row_count ?? cleanedDataset?.row_count ?? 0)}`}</Badge>
                  <Badge tone="neutral">{`Columns: ${formatNumber(workingLayerSummary?.column_count ?? cleanedDataset?.column_count ?? 0)}`}</Badge>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button variant="secondary" data-testid="guided-download-working-layer" onClick={() => void onDownloadWorkingLayer?.()}>
                    Download CSV
                    <Download className="ml-2 h-4 w-4" />
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => onOpenProofExplorer?.()}
                    disabled={!onOpenProofExplorer}
                    data-testid="guided-open-proof-explorer"
                  >
                    Open Classic proof explorer
                    <Eye className="ml-2 h-4 w-4" />
                  </Button>
                  <Button
                    data-testid="guided-continue-to-contract-footer"
                    disabled={!canContinueToContract || !onContinue}
                    onClick={() => void onContinue?.()}
                  >
                    Continue to Module 3
                    <ArrowRight className="ml-2 h-4 w-4" />
                  </Button>
                </div>
              </div>
            </div>
          ) : (
            <div className="rounded-[22px] border border-line bg-surface p-4">
              <div className="flex items-center gap-2">
                <WandSparkles className="h-4 w-4 text-accent" />
                <p className="text-sm font-semibold text-foreground">Primary action</p>
              </div>
              <p className="mt-2 text-sm leading-6 text-muted">
                Record any remaining decisions, then build the working layer once.
              </p>
              <div className="mt-4">
                <Button
                  data-testid="guided-build-working-layer-footer"
                  disabled={isBusy || buildDisabled}
                  onClick={() => void onApprove()}
                >
                  {isBusy ? "Building working layer..." : "Build working layer"}
                </Button>
              </div>
            </div>
          )}
        </section>
      </div>
    </Card>
  );
}

function GuidedMetric({ label, value, helper }: { label: string; value: number; helper: string }) {
  return (
    <div className="rounded-[20px] border border-line bg-white/60 px-4 py-4">
      <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
      <p className="mt-2 text-2xl font-semibold text-foreground">{formatNumber(value)}</p>
      <p className="mt-2 text-sm leading-6 text-muted">{helper}</p>
    </div>
  );
}

function GuidedList({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4">
      <p className="text-sm font-semibold text-foreground">{title}</p>
      <div className="space-y-2">
        {items.map((item) => (
          <div key={item} className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">
            {item}
          </div>
        ))}
      </div>
    </div>
  );
}
