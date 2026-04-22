"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { startTransition, useCallback, useEffect, useEffectEvent, useMemo, useRef, useState } from "react";

import {
  applyReportFollowUpChange,
  adjustReport,
  approveRepairs,
  confirmReportStoryboard,
  createSession,
  draftReportIntent,
  downloadWorkingLayer,
  exportReportHtml,
  exportReportPdf,
  fetchDemoDatasets,
  fetchReportFollowUp,
  fetchReportStatus,
  fetchSession,
  fetchWorkingLayerPreview,
  loadDemoDataset,
  refineReport,
  requestReportSuggestions,
  requestMethodology,
  requestProfile,
  requestRepairPlan,
  requestSemanticModel,
  rerunReportQc,
  runEvaluation,
  startReportGeneration,
  submitReportFollowUp,
  updateAnalysisContext,
  updateReportStoryboard,
  uploadDataset,
  uploadSemanticPack,
} from "@/lib/api";
import { useReportStore } from "@/lib/store";
import type {
  AiRuntimeMetadata,
  AppViewMode,
  DemoDatasetInfo,
  ModuleIssue,
  RepairAction,
  RepairActionDecision,
  ReportGenerationMonitor,
  ReportStatusSnapshot,
  RefinementScope,
  SessionSnapshot,
  SuggestedReportQuestion,
  WorkingLayerPreview,
} from "@/lib/types";

import { GuidedIntentStep } from "./guided-intent-step";
import { GuidedRepairStep } from "./guided-repair-step";
import { GuidedReportStep } from "./guided-report-step";
import { GuidedUploadStep } from "./guided-upload-step";
import { IntentStep, type ReportContractConfirmPayload } from "./intent-step";
import { ReferenceDrawer } from "./reference-drawer";
import { RepairStep } from "./repair-step";
import { ReportStep } from "./report-step";
import { UploadStep } from "./upload-step";
import { ViewModeToggle } from "./view-mode-toggle";

const FALLBACK_DEMO_DATASETS: DemoDatasetInfo[] = [
  {
    dataset_id: "messy_operations",
    title: "Messy operations incident log",
    description:
      "Fixture-backed operations dataset with duplicates, nulls, and time-based incident trends for the guided report flow.",
    acceptable_report_archetypes: [
      "Operational Monitoring View",
      "Diagnostic / Outlier Report",
      "Trend Analysis",
    ],
    primary_file: "data.csv",
  },
];

function asRecord(value: unknown): Record<string, unknown> | null {
  return value && typeof value === "object" ? (value as Record<string, unknown>) : null;
}

function normalizeText(value: string): string {
  return value
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim();
}

const MODULE_ORDER: WorkflowStep[] = ["upload", "repair", "contract", "report"];
const MODULE_META: Record<
  "upload" | "repair" | "contract" | "report",
  { label: string; eyebrow: string; description: string }
> = {
  upload: {
    label: "Analyze",
    eyebrow: "Module 1",
    description: "Choose the analysis lens, confirm the dataset sheet, and diagnose the upload before anything is repaired.",
  },
  repair: {
    label: "Fix",
    eyebrow: "Module 2",
    description: "Approve reviewable cleanup actions that create the working layer.",
  },
  contract: {
    label: "Define Report",
    eyebrow: "Module 3",
    description: "Draft and confirm the report contract that Module 4 will use.",
  },
  report: {
    label: "Plan / Report / Refine",
    eyebrow: "Module 4",
    description: "Generate the report, refine it safely, and inspect export and trust details.",
  },
};

type ShellTone = "neutral" | "accent" | "warning";

type ShellChip = {
  label: string;
  tone?: ShellTone;
};

type RepairDecisionState = Record<string, RepairActionDecision>;

function actionUsesModelingStatus(action: RepairAction): boolean {
  return action.decision_mode === "modeling_status";
}

function repairDecisionDefaults(snapshot: SessionSnapshot | null): RepairDecisionState {
  const defaults: RepairDecisionState = {};
  for (const action of snapshot?.repair_plan?.actions ?? []) {
    if (!action.requires_review) {
      defaults[action.action_id] = actionUsesModelingStatus(action)
        ? { action_id: action.action_id, modeling_status: action.recommended_modeling_status ?? "restricted" }
        : { action_id: action.action_id, decision: "apply" };
    }
  }
  for (const entry of snapshot?.repair_execution_receipt?.entries ?? []) {
    const matchingAction = (snapshot?.repair_plan?.actions ?? []).find((action) => action.action_id === entry.action_id);
    if (matchingAction && actionUsesModelingStatus(matchingAction)) {
      defaults[entry.action_id] = {
        action_id: entry.action_id,
        modeling_status:
          entry.modeling_status ??
          (entry.operator_decision === "safe" || entry.operator_decision === "restricted" || entry.operator_decision === "excluded"
            ? entry.operator_decision
            : matchingAction.recommended_modeling_status ?? "restricted"),
      };
      continue;
    }
    defaults[entry.action_id] = {
      action_id: entry.action_id,
      decision: entry.operator_decision === "defer" ? "defer" : "apply",
    };
  }
  return defaults;
}

function buildRepairApprovalPayload(
  snapshot: SessionSnapshot | null,
  repairDecisions: RepairDecisionState,
): RepairActionDecision[] {
  return (snapshot?.repair_plan?.actions ?? [])
    .filter((action) => action.requires_review || repairDecisions[action.action_id]?.decision === "defer")
    .map((action) => {
      const currentDecision = repairDecisions[action.action_id];
      if (actionUsesModelingStatus(action)) {
        return {
          action_id: action.action_id,
          modeling_status: currentDecision?.modeling_status ?? action.recommended_modeling_status ?? "restricted",
        };
      }
      return {
        action_id: action.action_id,
        decision: currentDecision?.decision ?? "apply",
      };
    });
}

type BusyState =
  | "bootstrapping"
  | "uploading"
  | "uploading_semantic_pack"
  | "loading_demo"
  | "updating_analysis_context"
  | "recovering_profile"
  | "recovering_repair_plan"
  | "refreshing_repair_proof"
  | "approving_repairs"
  | "loading_working_layer_preview"
  | "downloading_working_layer"
  | "building_semantic_model"
  | "building_report_contract"
  | "confirming_report_contract"
  | "generating_report"
  | "adjusting_report"
  | "refining_report"
  | "asking_report_follow_up"
  | "rerunning_report_qc"
  | "exporting_html"
  | "exporting_pdf"
  | "running_evaluation"
  | null;

type WorkflowStep = "upload" | "repair" | "contract" | "report";
type ReportGenerationPollOutcome = {
  snapshot: SessionSnapshot;
  backgroundWatchRequired: boolean;
};

type RuntimeModuleKey = "module2" | "module3" | "module4";
type LaunchRuntimeRow = {
  moduleKey: RuntimeModuleKey;
  label: string;
  requested: string;
  effective: string;
  fallbackReason: string | null;
  fallbackConfirmed: boolean;
};

const MUTATING_NAVIGATION_STATES: BusyState[] = [
  "uploading",
  "uploading_semantic_pack",
  "loading_demo",
  "updating_analysis_context",
  "recovering_profile",
  "recovering_repair_plan",
  "approving_repairs",
  "building_semantic_model",
  "building_report_contract",
  "confirming_report_contract",
  "generating_report",
  "adjusting_report",
  "refining_report",
  "rerunning_report_qc",
  "running_evaluation",
];

const REPORT_CONTRACT_POLL_ATTEMPTS = 180;
const REPORT_CONTRACT_POLL_INTERVAL_MS = 1000;
const REPORT_GENERATION_INTERACTIVE_POLL_ATTEMPTS = 60;
const REPORT_GENERATION_INTERACTIVE_POLL_INTERVAL_MS = 1000;
const REPORT_GENERATION_BACKGROUND_POLL_INTERVAL_MS = 3000;

function hasCompleteRepairArtifacts(snapshot: SessionSnapshot | null): boolean {
  return Boolean(
    snapshot?.repair_plan &&
      snapshot?.cleaned_dataset &&
      snapshot?.repair_execution_receipt &&
      snapshot?.working_layer_summary &&
      snapshot?.modeling_readiness,
  );
}

function hasAnyRepairArtifacts(snapshot: SessionSnapshot | null): boolean {
  return Boolean(
    snapshot?.repair_plan ||
      snapshot?.cleaned_dataset ||
      snapshot?.repair_execution_receipt ||
      snapshot?.working_layer_summary ||
      snapshot?.modeling_readiness,
  );
}

function resetDownstreamReportState(snapshot: SessionSnapshot): SessionSnapshot {
  return {
    ...snapshot,
    semantic_model: null,
    report_intent: null,
    report_storyboard: null,
    intent_brief: null,
    report_contract: null,
    report_plan: null,
    report_brief: null,
    report_generation_run: null,
    report_quality_check: null,
    report_follow_up_thread: [],
    rendered_report: null,
  };
}

function isNavigationLocked(busyState: BusyState): boolean {
  return MUTATING_NAVIGATION_STATES.includes(busyState);
}

function currentStep(snapshot: SessionSnapshot | null, moduleIssue: ModuleIssue | null): WorkflowStep {
  if (moduleIssue?.scope === "upload") {
    return "upload";
  }

  if (!snapshot?.profile) {
    return "upload";
  }

  if (moduleIssue?.scope === "repair" && !hasCompleteRepairArtifacts(snapshot)) {
    return "repair";
  }

  if (!hasCompleteRepairArtifacts(snapshot)) {
    return "repair";
  }

  if (!snapshot.report_contract || snapshot.report_contract.status !== "confirmed") {
    return "contract";
  }

  return "report";
}

function canFocusWorkflowStepForSnapshot(
  target: WorkflowStep,
  snapshot: SessionSnapshot | null,
  moduleIssue: ModuleIssue | null,
  holdRepairFocus: boolean,
  repairExitConfirmed = true,
): boolean {
  if (target === "upload") {
    return true;
  }
  if (target === "repair") {
    return Boolean(snapshot?.profile) || hasAnyRepairArtifacts(snapshot) || moduleIssue?.scope === "repair";
  }
  if (target === "contract") {
    return hasCompleteRepairArtifacts(snapshot) && !holdRepairFocus && repairExitConfirmed;
  }
  return snapshot?.report_contract?.status === "confirmed" && !holdRepairFocus;
}

function deriveModuleIssueFromSnapshot(snapshot: SessionSnapshot | null): ModuleIssue | null {
  const runState = snapshot?.run_state;
  if (!snapshot || !runState) {
    return null;
  }

  if (runState.module === "upload" && runState.status === "blocked") {
    return {
      scope: "upload",
      kind: "profile_failed",
      message: runState.last_error ?? "Profile could not complete for the selected workbook sheet.",
      retry_label: "Retry profile",
      retry_hint:
        runState.retry_hint ?? "Try a different sheet or analysis lens, then retry profiling.",
      details: runState.detail ?? [],
    };
  }

  if (
    runState.module === "repair" &&
    runState.repair_strategy_status === "blocked" &&
    !snapshot.repair_plan
  ) {
    return {
      scope: "repair",
      kind: "strategist_unavailable",
      message: runState.last_error ?? "Repair strategist is unavailable or returned an invalid response.",
      retry_label: "Retry repair strategist",
      retry_hint:
        runState.retry_hint ?? "Check the strategist provider environment, then retry from the Repair step.",
      details: runState.detail ?? [],
    };
  }

  if ((runState.module as string) === "contract" && runState.report_contract_status === "blocked") {
    return {
      scope: "contract",
      kind: "contract_draft_blocked",
      message: runState.last_error ?? "Report-contract drafting is blocked.",
      retry_label: "Retry contract draft",
      retry_hint: runState.retry_hint ?? "Retry the Module 3 planner after the provider is available.",
      details: runState.detail ?? [],
    };
  }

  if ((runState.module as string) === "report" && runState.status === "blocked") {
    return {
      scope: "report",
      kind: "report_generation_blocked",
      message: runState.last_error ?? "Report generation is blocked.",
      retry_label: "Retry report generation",
      retry_hint:
        runState.retry_hint ?? "Adjust the storyboard or metric choices, then retry report generation.",
      details: runState.detail ?? [],
    };
  }

  return null;
}

function uploadName(snapshot: SessionSnapshot | null): string | null {
  return snapshot?.session.upload_name ?? snapshot?.profile?.dataset_name ?? null;
}

function semanticPackName(snapshot: SessionSnapshot | null): string | null {
  return snapshot?.session.semantic_pack_name ?? snapshot?.semantic_pack?.workbook_name ?? null;
}

function semanticPackAttachedIssue(snapshot: SessionSnapshot): ModuleIssue {
  const workbookName = semanticPackName(snapshot) ?? "Semantic workbook";
  return {
    scope: "upload",
    kind: "semantic_pack_attached",
    message: `${workbookName} was attached as metadata, not profiled as the source dataset.`,
    retry_label: "Choose dataset",
    retry_hint: "Load or upload the source dataset next. The semantic workbook will stay attached to ground business labels, governed KPIs, and report interpretation.",
    details: [
      "Raw dataset is still empty for this session.",
      "Semantic workbooks are sidecars and should not replace the dataset upload.",
    ],
  };
}

function uploadFailedIssue(message: string): ModuleIssue {
  return {
    scope: "upload",
    kind: "upload_failed",
    message: "Upload could not be completed.",
    retry_label: "Choose another file",
    retry_hint: message,
    details: ["Supported source datasets are CSV and XLSX workbooks."],
  };
}

function defaultPromptForDemo(datasetId: string): string {
  const promptMap: Record<string, string> = {
    hc_showcase_payer_balance_denial: "Which payer-plan combinations are driving the largest balance and denial burden?",
    hc_upload_wait_by_patient_segment: "Which patient segments are experiencing the longest ED waits?",
    messy_operations: "How is open incident count trending this week, where is SLA breach risk highest, and which queue needs the most attention?",
    finance_variance: "Summarize actual spend versus budget and forecast for an executive review.",
    clean_sales: "Summarize the strongest regions and the current sales trend for leadership.",
    broken_schema: "Diagnose the data quality risks and the safest usable metrics in this dataset.",
  };
  return promptMap[datasetId] ?? "";
}

function defaultPromptForSnapshot(snapshot: SessionSnapshot | null): string {
  const safeFields = new Set(snapshot?.working_layer_summary?.modeling_safe_fields ?? []);
  const extractFamily = snapshot?.profile?.extract_family?.toLowerCase() ?? "";
  const preferredDomain = snapshot?.session.preferred_domain?.toLowerCase() ?? "";

  if ((preferredDomain === "healthcare" || extractFamily.includes("encounter")) && safeFields.size > 0) {
    if (safeFields.has("bal_amt") && safeFields.has("payor") && safeFields.has("admit_dttm")) {
      return "Show encounter volume, financial exposure, and payer mix trends for leadership review.";
    }
    return "Show encounter volume, major operational trends, and the most important segment differences for leadership review.";
  }

  if ((safeFields.has("created_at") || safeFields.has("event_date") || safeFields.has("timestamp")) && safeFields.size > 0) {
    return "Show the most important trends, drivers, and segment differences for leadership review.";
  }

  if (safeFields.size > 0) {
    return "Summarize the main metrics, important differences, and decision-relevant trends for leadership review.";
  }

  return "";
}

function mergeSnapshots(
  incoming: SessionSnapshot,
  fallback: SessionSnapshot | null,
  overrides: Partial<SessionSnapshot> = {},
): SessionSnapshot {
  const mergedRenderedReport =
    incoming.rendered_report != null || fallback?.rendered_report != null
      ? {
          ...(fallback?.rendered_report ?? {}),
          ...(incoming.rendered_report ?? {}),
          blocks: incoming.rendered_report?.blocks ?? fallback?.rendered_report?.blocks,
          export_artifacts:
            incoming.rendered_report?.export_artifacts ?? fallback?.rendered_report?.export_artifacts ?? [],
          available_exports:
            incoming.rendered_report?.available_exports ?? fallback?.rendered_report?.available_exports,
        }
      : null;

  const mergedMethodology =
    incoming.methodology != null || fallback?.methodology != null
      ? {
          ...(fallback?.methodology ?? {}),
          ...(incoming.methodology ?? {}),
          profile_highlights: incoming.methodology?.profile_highlights ?? fallback?.methodology?.profile_highlights ?? [],
          repair_summary: incoming.methodology?.repair_summary ?? fallback?.methodology?.repair_summary ?? [],
          excluded_fields: incoming.methodology?.excluded_fields ?? fallback?.methodology?.excluded_fields ?? [],
          semantic_confidence_notes:
            incoming.methodology?.semantic_confidence_notes ?? fallback?.methodology?.semantic_confidence_notes ?? [],
          intent_summary: incoming.methodology?.intent_summary ?? fallback?.methodology?.intent_summary ?? [],
          report_contract_summary:
            incoming.methodology?.report_contract_summary ?? fallback?.methodology?.report_contract_summary ?? [],
          report_storyboard_summary:
            incoming.methodology?.report_storyboard_summary ?? fallback?.methodology?.report_storyboard_summary ?? [],
          report_plan_summary:
            incoming.methodology?.report_plan_summary ?? fallback?.methodology?.report_plan_summary ?? [],
          metric_definitions:
            incoming.methodology?.metric_definitions ?? fallback?.methodology?.metric_definitions ?? [],
          render_highlights: incoming.methodology?.render_highlights ?? fallback?.methodology?.render_highlights ?? [],
          deterministic_boundary:
            incoming.methodology?.deterministic_boundary ?? fallback?.methodology?.deterministic_boundary ?? [],
          caveats: incoming.methodology?.caveats ?? fallback?.methodology?.caveats ?? [],
          lineage_summary:
            incoming.methodology?.lineage_summary ?? fallback?.methodology?.lineage_summary ?? [],
          refinement_summary:
            incoming.methodology?.refinement_summary ?? fallback?.methodology?.refinement_summary ?? [],
          refinement_history:
            incoming.methodology?.refinement_history ?? fallback?.methodology?.refinement_history ?? [],
          export_summary: incoming.methodology?.export_summary ?? fallback?.methodology?.export_summary ?? [],
          evaluation_summary:
            incoming.methodology?.evaluation_summary ?? fallback?.methodology?.evaluation_summary ?? [],
          formula_drilldown:
            incoming.methodology?.formula_drilldown ?? fallback?.methodology?.formula_drilldown ?? [],
          report_qc_summary:
            incoming.methodology?.report_qc_summary ?? fallback?.methodology?.report_qc_summary ?? [],
          semantic_pack_summary:
            incoming.methodology?.semantic_pack_summary ?? fallback?.methodology?.semantic_pack_summary ?? [],
          semantic_pack_validation_summary:
            incoming.methodology?.semantic_pack_validation_summary ??
            fallback?.methodology?.semantic_pack_validation_summary ??
            [],
        }
      : null;

  return {
    ...(fallback ?? {}),
    ...incoming,
    session: incoming.session,
    profile: incoming.profile ?? fallback?.profile ?? null,
    repair_plan: incoming.repair_plan ?? fallback?.repair_plan ?? null,
    cleaned_dataset:
      incoming.cleaned_dataset != null || fallback?.cleaned_dataset != null
        ? {
            ...(fallback?.cleaned_dataset ?? {}),
            ...(incoming.cleaned_dataset ?? {}),
          }
        : null,
    transformation_log: incoming.transformation_log ?? fallback?.transformation_log ?? [],
    repair_execution_receipt:
      incoming.repair_execution_receipt != null || fallback?.repair_execution_receipt != null
        ? {
            ...(fallback?.repair_execution_receipt ?? {}),
            ...(incoming.repair_execution_receipt ?? {}),
            approved_action_ids:
              incoming.repair_execution_receipt?.approved_action_ids ??
              fallback?.repair_execution_receipt?.approved_action_ids ??
              [],
            applied_action_ids:
              incoming.repair_execution_receipt?.applied_action_ids ??
              fallback?.repair_execution_receipt?.applied_action_ids ??
              [],
            skipped_action_ids:
              incoming.repair_execution_receipt?.skipped_action_ids ??
              fallback?.repair_execution_receipt?.skipped_action_ids ??
              [],
            summary:
              incoming.repair_execution_receipt?.summary ??
              fallback?.repair_execution_receipt?.summary ??
              [],
            entries:
              incoming.repair_execution_receipt?.entries ??
              fallback?.repair_execution_receipt?.entries ??
              [],
          }
        : null,
    working_layer_summary:
      incoming.working_layer_summary != null || fallback?.working_layer_summary != null
        ? {
            ...(fallback?.working_layer_summary ?? {}),
            ...(incoming.working_layer_summary ?? {}),
            schema_diff:
              incoming.working_layer_summary?.schema_diff ??
              fallback?.working_layer_summary?.schema_diff ??
              [],
            protected_fields:
              incoming.working_layer_summary?.protected_fields ??
              fallback?.working_layer_summary?.protected_fields ??
              [],
            excluded_fields:
              incoming.working_layer_summary?.excluded_fields ??
              fallback?.working_layer_summary?.excluded_fields ??
              [],
            modeling_safe_fields:
              incoming.working_layer_summary?.modeling_safe_fields ??
              fallback?.working_layer_summary?.modeling_safe_fields ??
              [],
            restricted_fields:
              incoming.working_layer_summary?.restricted_fields ??
              fallback?.working_layer_summary?.restricted_fields ??
              [],
            fields:
              incoming.working_layer_summary?.fields ??
              fallback?.working_layer_summary?.fields ??
              [],
            summary:
              incoming.working_layer_summary?.summary ??
              fallback?.working_layer_summary?.summary ??
              [],
          }
        : null,
    working_layer_preview:
      incoming.working_layer_preview != null || fallback?.working_layer_preview != null
        ? {
            ...(fallback?.working_layer_preview ?? {}),
            ...(incoming.working_layer_preview ?? {}),
            visible_columns:
              incoming.working_layer_preview?.visible_columns ??
              fallback?.working_layer_preview?.visible_columns ??
              [],
            rows:
              incoming.working_layer_preview?.rows ??
              fallback?.working_layer_preview?.rows ??
              [],
            action_filters:
              incoming.working_layer_preview?.action_filters ??
              fallback?.working_layer_preview?.action_filters ??
              [],
            field_filters:
              incoming.working_layer_preview?.field_filters ??
              fallback?.working_layer_preview?.field_filters ??
              [],
            deferred_action_ids:
              incoming.working_layer_preview?.deferred_action_ids ??
              fallback?.working_layer_preview?.deferred_action_ids ??
              [],
            deferred_summary:
              incoming.working_layer_preview?.deferred_summary ??
              fallback?.working_layer_preview?.deferred_summary ??
              [],
          }
        : null,
    residual_risk_summary:
      incoming.residual_risk_summary != null || fallback?.residual_risk_summary != null
        ? {
            ...(fallback?.residual_risk_summary ?? {}),
            ...(incoming.residual_risk_summary ?? {}),
            summary:
              incoming.residual_risk_summary?.summary ??
              fallback?.residual_risk_summary?.summary ??
              [],
            items:
              incoming.residual_risk_summary?.items ??
              fallback?.residual_risk_summary?.items ??
              [],
          }
        : null,
    modeling_readiness:
      incoming.modeling_readiness ?? fallback?.modeling_readiness ?? null,
    semantic_pack: incoming.semantic_pack ?? fallback?.semantic_pack ?? null,
    semantic_model: incoming.semantic_model ?? fallback?.semantic_model ?? null,
    report_intent: incoming.report_intent ?? fallback?.report_intent ?? null,
    report_storyboard:
      incoming.report_storyboard != null || fallback?.report_storyboard != null
        ? {
            ...(fallback?.report_storyboard ?? {}),
            ...(incoming.report_storyboard ?? {}),
            blocks: incoming.report_storyboard?.blocks ?? fallback?.report_storyboard?.blocks ?? [],
            follow_up_questions:
              incoming.report_storyboard?.follow_up_questions ?? fallback?.report_storyboard?.follow_up_questions ?? [],
            follow_up_answers:
              incoming.report_storyboard?.follow_up_answers ?? fallback?.report_storyboard?.follow_up_answers ?? {},
            caveats: incoming.report_storyboard?.caveats ?? fallback?.report_storyboard?.caveats ?? [],
            quality_notes: incoming.report_storyboard?.quality_notes ?? fallback?.report_storyboard?.quality_notes ?? [],
          }
        : null,
    intent_brief: incoming.intent_brief ?? fallback?.intent_brief ?? null,
    report_contract: incoming.report_contract ?? fallback?.report_contract ?? null,
    report_brief: incoming.report_brief ?? fallback?.report_brief ?? null,
    report_generation_run: incoming.report_generation_run ?? fallback?.report_generation_run ?? null,
    report_quality_check: incoming.report_quality_check ?? fallback?.report_quality_check ?? null,
    methodology: mergedMethodology,
    report_plan:
      incoming.report_plan != null || fallback?.report_plan != null
        ? {
            ...(fallback?.report_plan ?? {}),
            ...(incoming.report_plan ?? {}),
            sections: incoming.report_plan?.sections ?? fallback?.report_plan?.sections,
            story_title: incoming.report_plan?.story_title ?? fallback?.report_plan?.story_title ?? null,
            story_subtitle: incoming.report_plan?.story_subtitle ?? fallback?.report_plan?.story_subtitle ?? null,
            narrative_goals: incoming.report_plan?.narrative_goals ?? fallback?.report_plan?.narrative_goals ?? [],
            assumptions: incoming.report_plan?.assumptions ?? fallback?.report_plan?.assumptions ?? [],
          }
        : null,
    computed_report_data:
      incoming.computed_report_data != null || fallback?.computed_report_data != null
        ? {
            ...(fallback?.computed_report_data ?? {}),
            ...(incoming.computed_report_data ?? {}),
            metrics: incoming.computed_report_data?.metrics ?? fallback?.computed_report_data?.metrics ?? [],
            visuals: incoming.computed_report_data?.visuals ?? fallback?.computed_report_data?.visuals ?? [],
            sections: incoming.computed_report_data?.sections ?? fallback?.computed_report_data?.sections ?? [],
            narrative_summary:
              incoming.computed_report_data?.narrative_summary ??
              fallback?.computed_report_data?.narrative_summary ??
              [],
            formula_notes:
              incoming.computed_report_data?.formula_notes ?? fallback?.computed_report_data?.formula_notes ?? [],
            caveats: incoming.computed_report_data?.caveats ?? fallback?.computed_report_data?.caveats ?? [],
          }
        : null,
    rendered_report: mergedRenderedReport,
    refinement_history: incoming.refinement_history ?? fallback?.refinement_history ?? [],
    evaluation_results:
      incoming.evaluation_results != null || fallback?.evaluation_results != null
        ? {
            ...(fallback?.evaluation_results ?? {}),
            ...(incoming.evaluation_results ?? {}),
            outcomes: incoming.evaluation_results?.outcomes ?? fallback?.evaluation_results?.outcomes ?? [],
            summary: incoming.evaluation_results?.summary ?? fallback?.evaluation_results?.summary ?? [],
          }
        : null,
    ...overrides,
  } as SessionSnapshot;
}

function mergeReportStatusIntoSnapshot(
  status: ReportStatusSnapshot,
  fallback: SessionSnapshot | null,
): SessionSnapshot {
  return mergeSnapshots(
    {
      ...(fallback ?? {}),
      session: status.session,
      run_state: status.run_state ?? null,
      report_generation_run: status.report_generation_run ?? null,
    } as SessionSnapshot,
    fallback,
  );
}

function collectGuidedSuggestions(...sources: Array<Record<string, unknown> | null | undefined>): SuggestedReportQuestion[] {
  const suggestions: SuggestedReportQuestion[] = [];
  const priorityForSuggestion = (suggestion: SuggestedReportQuestion): number => {
    const suggestionRecord = suggestion as unknown as Record<string, unknown>;
    const source = String(suggestionRecord.source ?? "").trim().toLowerCase();
    const groundingLine = String(suggestionRecord.grounding_line ?? "").trim().toLowerCase();
    const qualityScore = Number(suggestionRecord.quality_score ?? 0);
    const evidenceFields = Array.isArray(suggestionRecord.evidence_fields)
      ? (suggestionRecord.evidence_fields as unknown[])
      : [];
    let score = 0;
    if (source && source !== "ui") {
      score += 20;
    }
    if (source === "report_intent" || source === "report_contract") {
      score += 10;
    }
    if (groundingLine && groundingLine !== "default story title") {
      score += 5;
    }
    if (suggestion.primary_metric_id || String(suggestionRecord.primary_measure ?? "").trim()) {
      score += 4;
    }
    score += Math.min(10, Number.isFinite(qualityScore) ? qualityScore : 0);
    score += Math.min(5, evidenceFields.length);
    return score;
  };
  for (const source of sources) {
    const opportunitySuggestions = source?.question_opportunities;
    if (Array.isArray(opportunitySuggestions)) {
      suggestions.push(...(opportunitySuggestions as SuggestedReportQuestion[]));
    }
    const primarySuggestions = source?.suggested_questions;
    if (Array.isArray(primarySuggestions)) {
      suggestions.push(...(primarySuggestions as SuggestedReportQuestion[]));
    }
  }
  const deduped = new Map<string, { suggestion: SuggestedReportQuestion; priority: number }>();
  for (const suggestion of suggestions) {
    const question = suggestion?.question?.trim?.() ?? "";
    if (!question) {
      continue;
    }
    const key = normalizeText(question);
    const priority = priorityForSuggestion(suggestion);
    const existing = deduped.get(key);
    if (!existing || priority > existing.priority) {
      deduped.set(key, { suggestion, priority });
    }
  }
  return Array.from(deduped.values())
    .sort((left, right) => {
      if (right.priority !== left.priority) {
        return right.priority - left.priority;
      }
      return left.suggestion.question.localeCompare(right.suggestion.question);
    })
    .map((entry) => entry.suggestion);
}

function triggerDownload(blob: Blob, fileName: string) {
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = fileName;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

function formatElapsedSeconds(totalSeconds: number) {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return `${minutes}:${seconds.toString().padStart(2, "0")}`;
}

function summarizeReportStatusRefreshError(error: unknown) {
  const rawMessage = error instanceof Error ? error.message : "Unable to refresh session state right now.";
  const compact = rawMessage.replace(/\s+/g, " ").trim();
  if (!compact) {
    return "Unable to refresh session state right now.";
  }
  return compact.length > 160 ? `${compact.slice(0, 157)}...` : compact;
}

function buildReportGenerationStatusMessage(
  snapshot: SessionSnapshot,
  monitor: Pick<ReportGenerationMonitor, "mode" | "refreshState" | "errorSummary">,
) {
  if (monitor.refreshState === "degraded") {
    return monitor.errorSummary
      ? `Still generating. Session refresh is delayed: ${monitor.errorSummary}`
      : "Still generating. Unable to refresh session state right now.";
  }

  if (snapshot.report_generation_run?.watchdog_status === "recovering") {
    return snapshot.report_generation_run.runtime_event ?? "Attempt exceeded lease. Recovering from checkpoint.";
  }
  if (snapshot.report_generation_run?.watchdog_status === "blocked") {
    return snapshot.report_generation_run.stale_reason ?? snapshot.report_generation_run.runtime_event ?? "Report generation was blocked.";
  }

  const phase =
    snapshot.report_generation_run?.current_stage ??
    snapshot.run_state?.progress_phase ??
    (snapshot.report_generation_run?.status === "running" ? "running_report_generation" : "refreshing_report_state");
  const label = humanizeToken(phase);
  return monitor.mode === "background" ? `${label}. Running in the background.` : `${label}.`;
}

function formatRuntimeSelection(provider: string | null | undefined, model: string | null | undefined): string {
  if (!provider && !model) {
    return "Unavailable";
  }
  if (!provider) {
    return model ?? "Unavailable";
  }
  if (!model) {
    return humanizeToken(provider);
  }
  return `${humanizeToken(provider)} / ${model}`;
}

function buildLaunchRuntimeRows(runtime: AiRuntimeMetadata | null | undefined): LaunchRuntimeRow[] {
  if (!runtime) {
    return [];
  }

  return (["module2", "module3", "module4"] as const)
    .map((moduleKey) => {
      const requestedProvider = runtime.desired_module_provider_map?.[moduleKey] ?? runtime.module_provider_map?.[moduleKey] ?? null;
      const requestedModel = runtime.desired_module_model_map?.[moduleKey] ?? runtime.module_model_map?.[moduleKey] ?? null;
      const effectiveProvider = runtime.module_provider_map?.[moduleKey] ?? null;
      const effectiveModel = runtime.module_model_map?.[moduleKey] ?? null;
      const fallbackReason = runtime.module_fallback_reason_map?.[moduleKey] ?? null;
      const fallbackConfirmed = Boolean(runtime.module_fallback_confirmed_map?.[moduleKey]);
      if (!requestedProvider && !requestedModel && !effectiveProvider && !effectiveModel && !fallbackReason) {
        return null;
      }
      return {
        moduleKey,
        label: moduleKey === "module2" ? "Module 2" : moduleKey === "module3" ? "Module 3" : "Module 4",
        requested: formatRuntimeSelection(requestedProvider, requestedModel),
        effective: formatRuntimeSelection(effectiveProvider, effectiveModel),
        fallbackReason,
        fallbackConfirmed,
      };
    })
    .filter((row): row is LaunchRuntimeRow => row !== null);
}

export function ReportBuilderShell() {
  const {
    appViewMode,
    workflowStep,
    sessionId,
    snapshot,
    intentBrief,
    reportContract,
    intentPrompt,
    repairDecisions,
    error,
    setAppViewMode,
    setWorkflowStep,
    setSessionId,
    setSnapshot,
    setIntentBrief,
    setReportContract,
    setIntentPrompt,
    setRepairDecisions,
    setError,
  } = useReportStore();
  const pathname = usePathname();
  const [locationSearch, setLocationSearch] = useState(() => (typeof window === "undefined" ? "" : window.location.search));
  const [storeHydrated, setStoreHydrated] = useState(() => useReportStore.persist.hasHydrated());
  const [busyState, setBusyState] = useState<BusyState>("bootstrapping");
  const [demoDatasets, setDemoDatasets] = useState<DemoDatasetInfo[]>(FALLBACK_DEMO_DATASETS);
  const [focusedStep, setFocusedStep] = useState<WorkflowStep>(workflowStep);
  const [referenceOpen, setReferenceOpen] = useState(false);
  const [holdRepairFocus, setHoldRepairFocus] = useState(false);
  const [repairExitConfirmed, setRepairExitConfirmed] = useState(true);
  const [classicRepairPage, setClassicRepairPage] = useState<"strategy" | "review_decisions" | "build" | "proof_preview" | "working_layer" | undefined>(undefined);
  const [classicReportView, setClassicReportView] = useState<"report" | "adjust" | "ask" | "trust" | undefined>(undefined);
  const [moduleIssue, setModuleIssue] = useState<ModuleIssue | null>(null);
  const [suppressContractIssueDisplay, setSuppressContractIssueDisplay] = useState(false);
  const [workingLayerPreview, setWorkingLayerPreview] = useState<WorkingLayerPreview | null>(null);
  const [reportContractPollMessage, setReportContractPollMessage] = useState<string | null>(null);
  const [reportGenerationPollMessage, setReportGenerationPollMessage] = useState<string | null>(null);
  const [reportGenerationMonitor, setReportGenerationMonitor] = useState<ReportGenerationMonitor | null>(null);
  const [followUpStarterPrompts, setFollowUpStarterPrompts] = useState<string[]>([]);
  const [pendingFollowUpSectionPrompt, setPendingFollowUpSectionPrompt] = useState<string | null>(null);
  const lastWorkflowStep = useRef<WorkflowStep>("upload");
  const manualFocusVersion = useRef(0);
  const suppressAutoAdvance = useRef(false);
  const autoSemanticKickoffKey = useRef<string | null>(null);
  const autoContractKickoffKey = useRef<string | null>(null);
  const autoSuggestionKickoffKey = useRef<string | null>(null);
  const pendingViewModeSync = useRef<AppViewMode | null>(null);
  const pendingStepSync = useRef<WorkflowStep | null>(null);
  const queuedStepFocus = useRef<WorkflowStep | null>(null);
  const requestedStepRef = useRef<WorkflowStep | null>(null);
  const lastBootstrapRequestKey = useRef<string | null>(null);
  const lastBootstrapResolvedSessionId = useRef<string | null>(null);
  const reportGenerationWatchToken = useRef(0);
  const latestIntentBriefRef = useRef(intentBrief);

  const effectiveIntentBrief = intentBrief ?? snapshot?.intent_brief ?? null;
  const effectiveReportContract = reportContract ?? snapshot?.report_contract ?? null;
  const currentReportQuestion = effectiveReportContract?.raw_prompt?.trim() ?? effectiveIntentBrief?.raw_prompt?.trim() ?? "";
  const isQuestionStale = Boolean(intentPrompt.trim() && currentReportQuestion && intentPrompt.trim() !== currentReportQuestion);
  const effectiveSnapshot = useMemo(
    () =>
      snapshot
        ? ({
            ...snapshot,
            intent_brief: snapshot.intent_brief ?? effectiveIntentBrief,
            report_contract: snapshot.report_contract ?? effectiveReportContract ?? null,
          } as SessionSnapshot)
        : snapshot,
    [effectiveIntentBrief, effectiveReportContract, snapshot],
  );
  const hasResolvedContractIssue =
    moduleIssue?.scope === "contract"
    && (
      effectiveSnapshot?.report_contract?.status === "confirmed"
      || (
        effectiveSnapshot?.run_state?.report_contract_status != null
        && effectiveSnapshot.run_state.report_contract_status !== "blocked"
      )
    );
  const displayModuleIssue =
    hasResolvedContractIssue || (suppressContractIssueDisplay && moduleIssue?.scope === "contract") ? null : moduleIssue;

  useEffect(() => {
    latestIntentBriefRef.current = intentBrief;
  }, [intentBrief]);

  const snapshotHasCompleteRepairArtifacts = hasCompleteRepairArtifacts(snapshot);
  const snapshotHasContractProgress = Boolean(
    snapshot?.semantic_model || snapshot?.report_contract || snapshot?.report_storyboard || snapshot?.rendered_report,
  );
  const requiresRepairExitAcknowledgement = Boolean(
    snapshotHasCompleteRepairArtifacts && !snapshotHasContractProgress,
  );
  const repairExitPending = requiresRepairExitAcknowledgement && !repairExitConfirmed;
  const lockContractNavigationFromRepair = Boolean(
    (focusedStep === "repair" || repairExitPending || holdRepairFocus)
      && snapshot?.session.stage === "repair_approved"
      && !snapshotHasContractProgress
  );
  const step =
    (holdRepairFocus || repairExitPending || lockContractNavigationFromRepair) && hasAnyRepairArtifacts(effectiveSnapshot)
      ? "repair"
      : currentStep(effectiveSnapshot, moduleIssue);
  const repairUnlocked = Boolean(effectiveSnapshot?.profile);
  const canContinueToContract = snapshotHasCompleteRepairArtifacts;
  const contractUnlocked =
    canContinueToContract
    && repairExitConfirmed
    && !holdRepairFocus
    && !lockContractNavigationFromRepair;
  const reportUnlocked = effectiveSnapshot?.report_contract?.status === "confirmed";
  const contractUiStoryboard =
    effectiveReportContract?.status === "confirmed"
      ? effectiveSnapshot?.report_storyboard ?? null
      : null;
  const currentLocationParams = useMemo(
    () => new URLSearchParams(locationSearch.startsWith("?") ? locationSearch.slice(1) : locationSearch),
    [locationSearch],
  );
  const requestedSessionParam = currentLocationParams.get("session");
  const requestedViewParam = currentLocationParams.get("view");
  const requestedStepParam = currentLocationParams.get("step");
  const currentViewMode: AppViewMode = appViewMode ?? "guided";

  useEffect(() => {
    if (!storeHydrated) {
      return;
    }
    if (requiresRepairExitAcknowledgement) {
      const contractAccessConfirmed =
        repairExitConfirmed
        && (
          (requestedStepParam === "contract" && contractUnlocked)
          || (focusedStep === "contract" && contractUnlocked)
        );
      if (contractAccessConfirmed) {
        return;
      }
      if (repairExitConfirmed) {
        setRepairExitConfirmed(false);
      }
    }
  }, [contractUnlocked, focusedStep, repairExitConfirmed, requestedStepParam, requiresRepairExitAcknowledgement, storeHydrated]);
  const workflowHref = useMemo(() => {
    const params = new URLSearchParams();
    params.set("view", currentViewMode);
    params.set("step", focusedStep);
    if (sessionId) {
      params.set("session", sessionId);
    }
    return `/?${params.toString()}`;
  }, [currentViewMode, focusedStep, sessionId]);
  const referenceHref = useMemo(() => {
    const params = new URLSearchParams();
    params.set("view", currentViewMode);
    params.set("step", focusedStep);
    if (sessionId) {
      params.set("session", sessionId);
    }
    params.set("return", workflowHref);
    return `/reference?${params.toString()}`;
  }, [currentViewMode, focusedStep, sessionId, workflowHref]);

  useEffect(() => {
    if (busyState !== "bootstrapping") {
      return;
    }
    requestedStepRef.current =
      requestedStepParam === "upload" ||
      requestedStepParam === "repair" ||
      requestedStepParam === "contract" ||
      requestedStepParam === "report"
        ? requestedStepParam
        : null;
  }, [busyState, requestedStepParam]);

  useEffect(() => {
    if (!storeHydrated || busyState !== "bootstrapping") {
      return;
    }
    if (requestedStepRef.current) {
      return;
    }
    if (workflowStep !== focusedStep) {
      setFocusedStep(workflowStep);
    }
  }, [busyState, focusedStep, storeHydrated, workflowStep]);

  useEffect(() => {
    if (!storeHydrated || busyState === "bootstrapping") {
      return;
    }
    if (workflowStep !== focusedStep) {
      setWorkflowStep(focusedStep);
    }
  }, [busyState, focusedStep, setWorkflowStep, storeHydrated, workflowStep]);

  useEffect(() => {
    const persistApi = useReportStore.persist;
    const finishHydration = () => setStoreHydrated(true);
    const unsubscribe = persistApi.onFinishHydration(finishHydration);

    if (persistApi.hasHydrated()) {
      setStoreHydrated(true);
    } else {
      void persistApi.rehydrate();
    }

    return unsubscribe;
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }
    const syncLocationSearch = () => setLocationSearch(window.location.search);
    syncLocationSearch();
    window.addEventListener("popstate", syncLocationSearch);
    return () => {
      window.removeEventListener("popstate", syncLocationSearch);
    };
  }, []);

  useEffect(() => {
    if (!storeHydrated) {
      return;
    }
    if (requestedViewParam === "classic" || requestedViewParam === "guided") {
      if (pendingViewModeSync.current) {
        if (requestedViewParam === pendingViewModeSync.current) {
          pendingViewModeSync.current = null;
        }
        return;
      }
      if (requestedViewParam !== currentViewMode) {
        setAppViewMode(requestedViewParam);
      }
    }
  }, [currentViewMode, requestedViewParam, setAppViewMode, storeHydrated]);

  const handleViewModeChange = useCallback(
    (value: AppViewMode) => {
      pendingViewModeSync.current = value;
      setAppViewMode(value);
    },
    [setAppViewMode],
  );

  useEffect(() => {
    if (!storeHydrated) {
      return;
    }

    const bootstrapSessionId = requestedSessionParam ?? sessionId ?? null;
    const bootstrapRequestKey = requestedSessionParam
      ? `url:${requestedSessionParam}`
      : bootstrapSessionId
        ? `stored:${bootstrapSessionId}`
        : "new";
    if (lastBootstrapRequestKey.current === bootstrapRequestKey) {
      return;
    }
    if (bootstrapSessionId && lastBootstrapResolvedSessionId.current === bootstrapSessionId) {
      lastBootstrapRequestKey.current = bootstrapRequestKey;
      return;
    }

    let cancelled = false;
    lastBootstrapRequestKey.current = bootstrapRequestKey;

    async function bootstrap() {
      setBusyState("bootstrapping");
      try {
        const current = bootstrapSessionId ? await fetchSession(bootstrapSessionId) : await createSession();
        if (cancelled) {
          return;
        }

        lastBootstrapResolvedSessionId.current = current.session.session_id;
        const bootIssue = deriveModuleIssueFromSnapshot(current);
        const bootRepairHold = Boolean(
          hasCompleteRepairArtifacts(current) && !current.semantic_model && !current.report_contract && !current.report_storyboard,
        );
        lastWorkflowStep.current = currentStep(current, bootIssue);
        const requestedBootStep = requestedStepRef.current;
        const bootstrapToHome = requestedBootStep === null;
        const nextFocusedStep =
          requestedBootStep && canFocusWorkflowStepForSnapshot(requestedBootStep, current, bootIssue, bootRepairHold, !bootRepairHold)
            ? requestedBootStep
            : bootstrapToHome
              ? "upload"
              : lastWorkflowStep.current;
        requestedStepRef.current = null;
        suppressAutoAdvance.current = false;

        startTransition(() => {
          setSessionId(current.session.session_id);
          setSnapshot(current);
          setIntentBrief(current.intent_brief ?? null);
          setReportContract(current.report_contract ?? null);
          setIntentPrompt(current.report_contract?.raw_prompt ?? current.intent_brief?.raw_prompt ?? "");
          setRepairDecisions(repairDecisionDefaults(current));
          setWorkingLayerPreview(current.working_layer_preview ?? null);
          setHoldRepairFocus(bootRepairHold);
          setRepairExitConfirmed(!bootRepairHold);
          setFocusedStep(nextFocusedStep);
          setModuleIssue(bootIssue);
          setError(null);
        });
      } catch {
        if (cancelled) {
          return;
        }

        const fresh = await createSession();
        if (cancelled) {
          return;
        }

        lastBootstrapResolvedSessionId.current = fresh.session.session_id;
        lastWorkflowStep.current = "upload";
        requestedStepRef.current = null;
        suppressAutoAdvance.current = false;

        startTransition(() => {
          setSessionId(fresh.session.session_id);
          setSnapshot(fresh);
          setIntentBrief(null);
          setReportContract(null);
          setIntentPrompt("");
          setRepairDecisions(repairDecisionDefaults(fresh));
          setWorkingLayerPreview(fresh.working_layer_preview ?? null);
          setFocusedStep(lastWorkflowStep.current);
          setHoldRepairFocus(false);
          setModuleIssue(null);
          setError(null);
        });
      } finally {
        if (!cancelled) {
          setBusyState(null);
        }
      }
    }

    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [
    requestedSessionParam,
    storeHydrated,
    sessionId,
    setError,
    setIntentBrief,
    setReportContract,
    setIntentPrompt,
    setRepairDecisions,
    setSessionId,
    setSnapshot,
  ]);

  useEffect(() => {
    if (!storeHydrated) {
      return;
    }

    let cancelled = false;

    async function loadReferenceData() {
      try {
        const demos = await fetchDemoDatasets();
        if (cancelled) {
          return;
        }

        startTransition(() => {
          setDemoDatasets(demos.length > 0 ? demos : FALLBACK_DEMO_DATASETS);
        });
      } catch {
        if (!cancelled) {
          startTransition(() => {
            setDemoDatasets(FALLBACK_DEMO_DATASETS);
          });
        }
      }
    }

    void loadReferenceData();
    return () => {
      cancelled = true;
    };
  }, [storeHydrated]);

  const stopReportGenerationWatch = useCallback(() => {
    reportGenerationWatchToken.current += 1;
    setReportGenerationMonitor(null);
    setReportGenerationPollMessage(null);
  }, []);

  const runTask = useCallback(async (action: Exclude<BusyState, "bootstrapping" | null>, task: () => Promise<void>) => {
    setBusyState(action);
    try {
      await task();
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Something went wrong.");
    } finally {
      setBusyState(null);
      setReportContractPollMessage(null);
      setReportGenerationPollMessage(null);
    }
  }, [setError]);

  async function ensureActiveSessionId(): Promise<string> {
    if (sessionId) {
      try {
        await fetchSession(sessionId);
        return sessionId;
      } catch {
        // fall through to create a new session
      }
    }

    const fresh = await createSession();
    startTransition(() => {
      setSessionId(fresh.session.session_id);
      setSnapshot(fresh);
      setIntentBrief(fresh.intent_brief ?? null);
      setReportContract(fresh.report_contract ?? null);
      setIntentPrompt(fresh.report_contract?.raw_prompt ?? fresh.intent_brief?.raw_prompt ?? "");
      setRepairDecisions(repairDecisionDefaults(fresh));
      setWorkingLayerPreview(fresh.working_layer_preview ?? null);
      setHoldRepairFocus(false);
      setModuleIssue(null);
    });
    return fresh.session.session_id;
  }

  const syncLocationToWorkflowStep = useCallback(
    (target: WorkflowStep) => {
      if (typeof window === "undefined") {
        return;
      }
      const params = new URLSearchParams(window.location.search);
      params.set("view", currentViewMode);
      params.set("step", target);
      if (sessionId) {
        params.set("session", sessionId);
      }
      const query = params.toString();
      window.history.replaceState(null, "", query ? `${pathname}?${query}` : pathname);
      setLocationSearch(query ? `?${query}` : "");
    },
    [currentViewMode, pathname, sessionId],
  );

  const applyManualStepFocus = useCallback(
    (target: WorkflowStep) => {
      queuedStepFocus.current = null;
      manualFocusVersion.current += 1;
      pendingStepSync.current = target;
      syncLocationToWorkflowStep(target);
      suppressAutoAdvance.current = MODULE_ORDER.indexOf(target) < MODULE_ORDER.indexOf(step);
      setWorkflowStep(target);
      setFocusedStep(target);
    },
    [setWorkflowStep, step, syncLocationToWorkflowStep],
  );

  function focusStepManually(target: WorkflowStep) {
    if (isNavigationLocked(busyState)) {
      queuedStepFocus.current = target;
      return;
    }
    applyManualStepFocus(target);
  }

  useEffect(() => {
    if (!storeHydrated || busyState !== null) {
      return;
    }
    const queuedTarget = queuedStepFocus.current;
    if (!queuedTarget) {
      return;
    }
    if (!canFocusWorkflowStepForSnapshot(queuedTarget, effectiveSnapshot, moduleIssue, holdRepairFocus, repairExitConfirmed)) {
      return;
    }
    applyManualStepFocus(queuedTarget);
  }, [applyManualStepFocus, busyState, effectiveSnapshot, holdRepairFocus, moduleIssue, repairExitConfirmed, storeHydrated]);

  async function buildProfileAndRepairPlan(
    activeSessionId: string,
    fallbackSnapshot: SessionSnapshot,
  ): Promise<SessionSnapshot> {
    const profiled = await requestProfile(activeSessionId);
    let hydrated = profiled;
    if (!profiled.repair_plan) {
      hydrated = await requestRepairPlan(activeSessionId);
    }
    return mergeSnapshots(hydrated, fallbackSnapshot);
  }

  function focusTargetForSemanticPack(nextSnapshot: SessionSnapshot): WorkflowStep {
    if (hasCompleteRepairArtifacts(nextSnapshot)) {
      return "contract";
    }
    if (nextSnapshot.profile) {
      return "repair";
    }
    return "upload";
  }

  async function handleUpload(file: File) {
    setBusyState("uploading");
    try {
      const focusVersion = manualFocusVersion.current;
      suppressAutoAdvance.current = false;
      const activeSessionId = await ensureActiveSessionId();
      const uploaded = await uploadDataset(activeSessionId, file);
      const mergedUpload = mergeSnapshots(uploaded, effectiveSnapshot);

      if (uploaded.session.stage === "semantic_pack_uploaded") {
        const issue = semanticPackAttachedIssue(mergedUpload);
        startTransition(() => {
          setSnapshot(mergedUpload);
          setIntentBrief(mergedUpload.intent_brief ?? null);
          setReportContract(mergedUpload.report_contract ?? null);
          setIntentPrompt(mergedUpload.report_contract?.raw_prompt ?? mergedUpload.intent_brief?.raw_prompt ?? "");
          setRepairDecisions(repairDecisionDefaults(mergedUpload));
          setWorkingLayerPreview(mergedUpload.working_layer_preview ?? null);
          setHoldRepairFocus(false);
          setModuleIssue(issue);
          if (manualFocusVersion.current === focusVersion) {
            setFocusedStep("upload");
          }
          setError(null);
        });
        return;
      }

      startTransition(() => {
        setSnapshot(mergedUpload);
        setIntentBrief(mergedUpload.intent_brief ?? null);
        setReportContract(mergedUpload.report_contract ?? null);
        setIntentPrompt(mergedUpload.report_contract?.raw_prompt ?? mergedUpload.intent_brief?.raw_prompt ?? "");
        setRepairDecisions(repairDecisionDefaults(mergedUpload));
        setWorkingLayerPreview(mergedUpload.working_layer_preview ?? null);
        setHoldRepairFocus(false);
        setModuleIssue(null);
        setError(null);
      });

      try {
        const profiled = await requestProfile(activeSessionId);
        try {
          let hydrated = profiled;
          if (!profiled.repair_plan) {
            hydrated = await requestRepairPlan(activeSessionId);
          }

          const merged = mergeSnapshots(hydrated, uploaded);
          startTransition(() => {
            setSnapshot(merged);
            setIntentBrief(null);
            setReportContract(null);
            setIntentPrompt("");
            setRepairDecisions(repairDecisionDefaults(merged));
            setWorkingLayerPreview(merged.working_layer_preview ?? null);
            setHoldRepairFocus(false);
            setModuleIssue(null);
            if (manualFocusVersion.current === focusVersion) {
              setFocusedStep("repair");
            }
            setError(null);
          });
        } catch {
          const refetched = await fetchSession(activeSessionId).catch(() => profiled);
          const reconciled = mergeSnapshots(refetched, uploaded);
          const issue =
            deriveModuleIssueFromSnapshot(reconciled) ?? {
              scope: "repair" as const,
              kind: "strategist_unavailable" as const,
              message: "Repair strategist is unavailable or returned an invalid response.",
              retry_label: "Retry repair strategist",
              retry_hint: "Check the strategist provider environment, then retry from the Repair step.",
              details: [
                ...(refetched.run_state?.detail ?? []),
                refetched.run_state?.retry_hint ?? "",
              ].filter(Boolean),
            };
          startTransition(() => {
            setSnapshot(reconciled);
            setIntentBrief(null);
            setReportContract(null);
            setIntentPrompt("");
            setRepairDecisions(repairDecisionDefaults(reconciled));
            setWorkingLayerPreview(reconciled.working_layer_preview ?? null);
            setHoldRepairFocus(true);
            setFocusedStep("repair");
            setModuleIssue(issue);
            setError(issue.message);
          });
        }
      } catch (profileError) {
        const refetched = await fetchSession(activeSessionId).catch(() => uploaded);
        const message =
          profileError instanceof Error ? profileError.message : "Profile could not complete.";
        const issue: ModuleIssue = {
          scope: "upload",
          kind: "profile_failed",
          message: "Profile could not complete for the selected workbook sheet.",
          retry_label: "Retry profile",
          retry_hint: "Try a different sheet or analysis lens, then retry profiling.",
          details: [
            ...(refetched.ingestion_preview?.parse_warnings ?? []),
            refetched.run_state?.retry_hint ?? "",
          ].filter(Boolean),
        };

        startTransition(() => {
          setSnapshot(mergeSnapshots(refetched, uploaded));
          setIntentBrief(null);
          setReportContract(null);
          setIntentPrompt("");
          setRepairDecisions(repairDecisionDefaults(refetched));
          setWorkingLayerPreview(refetched.working_layer_preview ?? null);
          setHoldRepairFocus(false);
          setFocusedStep("upload");
          setModuleIssue(issue);
          setError(message);
        });
      }
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Upload could not be completed.";
      const issue = uploadFailedIssue(message);
      startTransition(() => {
        setModuleIssue(issue);
        setFocusedStep("upload");
        setError(message);
      });
    } finally {
      setBusyState(null);
    }
  }

  async function handleSemanticPackUpload(file: File) {
    setBusyState("uploading_semantic_pack");
    try {
      const focusVersion = manualFocusVersion.current;
      suppressAutoAdvance.current = false;
      const activeSessionId = await ensureActiveSessionId();
      const uploaded = await uploadSemanticPack(activeSessionId, file);
      const mergedUpload = mergeSnapshots(uploaded, effectiveSnapshot);

      startTransition(() => {
        setSnapshot(mergedUpload);
        setIntentBrief(mergedUpload.intent_brief ?? null);
        setReportContract(mergedUpload.report_contract ?? null);
        setIntentPrompt(mergedUpload.report_contract?.raw_prompt ?? mergedUpload.intent_brief?.raw_prompt ?? "");
        setRepairDecisions(repairDecisionDefaults(mergedUpload));
        setWorkingLayerPreview(mergedUpload.working_layer_preview ?? null);
        setHoldRepairFocus(false);
        setModuleIssue(null);
        if (manualFocusVersion.current === focusVersion) {
          setFocusedStep(focusTargetForSemanticPack(mergedUpload));
        }
        setError(null);
      });
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Semantic workbook upload could not be completed.";
      startTransition(() => {
        setError(message);
      });
    } finally {
      setBusyState(null);
    }
  }

  async function handleUpdateAnalysisContext(payload: {
    preferredDomain?: string;
    selectedSheet?: string | null;
  }) {
    await runTask("updating_analysis_context", async () => {
      const activeSessionId = await ensureActiveSessionId();
      const nextSnapshot = await updateAnalysisContext(activeSessionId, {
        preferred_domain: payload.preferredDomain,
        selected_sheet: payload.selectedSheet,
        domain_locked_by_user: payload.preferredDomain != null,
      });
      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setRepairDecisions(repairDecisionDefaults(nextSnapshot));
        setWorkingLayerPreview(nextSnapshot.working_layer_preview ?? null);
        setHoldRepairFocus(false);
      });
    });
  }

  async function handleRetryProfile() {
    if (!sessionId) {
      return;
    }

    setBusyState("recovering_profile");
    try {
      const focusVersion = manualFocusVersion.current;
      suppressAutoAdvance.current = false;
      const current = effectiveSnapshot ?? (await fetchSession(sessionId));
      const hydrated = await buildProfileAndRepairPlan(sessionId, current);
      startTransition(() => {
        setSnapshot(hydrated);
        setIntentBrief(null);
        setReportContract(null);
        setIntentPrompt("");
        setRepairDecisions(repairDecisionDefaults(hydrated));
        setWorkingLayerPreview(hydrated.working_layer_preview ?? null);
        setHoldRepairFocus(false);
        if (manualFocusVersion.current === focusVersion) {
          setFocusedStep("repair");
        }
        setModuleIssue(null);
        setError(null);
      });
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Profile retry could not complete.";
      const refetched = await fetchSession(sessionId).catch(() => effectiveSnapshot);
      startTransition(() => {
        if (refetched) {
          setSnapshot(mergeSnapshots(refetched, effectiveSnapshot));
          setRepairDecisions(repairDecisionDefaults(refetched));
          setWorkingLayerPreview(refetched.working_layer_preview ?? null);
        }
        setModuleIssue({
          scope: "upload",
          kind: "profile_failed",
          message: "Profile could not complete after retry.",
          retry_label: "Retry profile",
          retry_hint: "Try a different sheet or analysis lens before retrying again.",
          details: [
            ...(refetched?.ingestion_preview?.parse_warnings ?? []),
            refetched?.run_state?.retry_hint ?? "",
          ].filter(Boolean),
        });
        setFocusedStep("upload");
        setHoldRepairFocus(false);
        setError(message);
      });
    } finally {
      setBusyState(null);
    }
  }

  async function handleRetryRepairPlan() {
    if (!sessionId) {
      return;
    }

    setBusyState("recovering_repair_plan");
    try {
      suppressAutoAdvance.current = false;
      const refreshed = await requestRepairPlan(sessionId);
      const reconciled = await fetchSession(sessionId).catch(() => refreshed);
      const nextSnapshot = mergeSnapshots(reconciled, mergeSnapshots(refreshed, effectiveSnapshot));
      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setModuleIssue(null);
        setHoldRepairFocus(true);
        setFocusedStep("repair");
        setError(null);
      });
    } catch {
      const refetched = await fetchSession(sessionId).catch(() => effectiveSnapshot);
      const reconciled = refetched ? mergeSnapshots(refetched, effectiveSnapshot) : effectiveSnapshot;
      const issue =
        deriveModuleIssueFromSnapshot(reconciled) ?? {
          scope: "repair" as const,
          kind: "strategist_unavailable" as const,
          message: "Repair strategist is still unavailable.",
          retry_label: "Retry repair strategist",
          retry_hint: "Confirm the strategist provider configuration, then retry.",
          details: [
            ...(refetched?.run_state?.detail ?? []),
            refetched?.run_state?.retry_hint ?? "",
          ].filter(Boolean),
        };
      startTransition(() => {
        if (reconciled) {
          setSnapshot(reconciled);
        }
        setModuleIssue(issue);
        setFocusedStep("repair");
        setHoldRepairFocus(true);
        setError(issue.message);
      });
    } finally {
      setBusyState(null);
    }
  }

  async function handleRefreshRepairProof() {
    if (!sessionId) {
      return;
    }

    setBusyState("refreshing_repair_proof");
    try {
      const refreshed = await fetchSession(sessionId);
      const nextSnapshot = mergeSnapshots(refreshed, effectiveSnapshot);
      const complete = hasCompleteRepairArtifacts(nextSnapshot);
      const issue: ModuleIssue | null = complete
        ? null
        : {
            scope: "repair",
            kind: "partial_proof",
            message: "The working layer was created, but the proof package is still incomplete.",
            retry_label: "Refresh proof",
            retry_hint: "Refresh the latest session state to reconcile the proof package before advancing.",
            details: [
              ...(nextSnapshot.repair_execution_receipt?.summary ?? []),
              ...(nextSnapshot.residual_risk_summary?.summary ?? []),
              ...(nextSnapshot.run_state?.detail ?? []),
            ].filter(Boolean),
          };

      suppressAutoAdvance.current = true;
      pendingStepSync.current = "repair";
      lastWorkflowStep.current = "repair";
      setWorkflowStep("repair");
      setFocusedStep("repair");
      setHoldRepairFocus(true);

      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setRepairDecisions(repairDecisionDefaults(nextSnapshot));
        setWorkingLayerPreview(nextSnapshot.working_layer_preview ?? null);
        setModuleIssue(issue);
        setError(complete ? null : "Repair proof is incomplete.");
      });
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Repair proof could not be refreshed.";
      const refetched = await fetchSession(sessionId).catch(() => effectiveSnapshot);
      const reconciled = refetched ? mergeSnapshots(refetched, effectiveSnapshot) : effectiveSnapshot;

      startTransition(() => {
        if (reconciled) {
          setSnapshot(reconciled);
          setIntentBrief(reconciled.intent_brief ?? null);
          setReportContract(reconciled.report_contract ?? null);
          setRepairDecisions(repairDecisionDefaults(reconciled));
          setWorkingLayerPreview(reconciled.working_layer_preview ?? null);
        }
        setFocusedStep("repair");
        setHoldRepairFocus(true);
        setModuleIssue({
          scope: "repair",
          kind: "partial_proof",
          message: "Repair proof could not be refreshed.",
          retry_label: "Refresh proof",
          retry_hint: "Refresh the session again after the proof package finishes reconciling.",
          details: [
            ...(reconciled?.repair_execution_receipt?.summary ?? []),
            ...(reconciled?.residual_risk_summary?.summary ?? []),
            ...(reconciled?.run_state?.detail ?? []),
          ].filter(Boolean),
        });
        setError(message);
      });
    } finally {
      setBusyState(null);
    }
  }

  async function handleLoadDemo(datasetId: string) {
    const selectedDemo = demoDatasets.find((demo) => demo.dataset_id === datasetId);

    setBusyState("loading_demo");
    try {
      const focusVersion = manualFocusVersion.current;
      suppressAutoAdvance.current = false;
      const activeSessionId = await ensureActiveSessionId();
      const uploaded = await loadDemoDataset(activeSessionId, datasetId);
      startTransition(() => {
        setSnapshot(uploaded);
        setIntentBrief(uploaded.intent_brief ?? null);
        setReportContract(uploaded.report_contract ?? null);
        setIntentPrompt(
          defaultPromptForDemo(selectedDemo?.dataset_id ?? datasetId) ||
            uploaded.report_contract?.raw_prompt ||
            uploaded.intent_brief?.raw_prompt ||
            "",
        );
        setRepairDecisions(repairDecisionDefaults(uploaded));
        setWorkingLayerPreview(uploaded.working_layer_preview ?? null);
        setHoldRepairFocus(false);
        setModuleIssue(null);
        setError(null);
      });

      try {
        const hydrated = await buildProfileAndRepairPlan(activeSessionId, uploaded);
        const nextSnapshot: SessionSnapshot = {
          ...hydrated,
          semantic_model: null,
          intent_brief: hydrated.intent_brief ?? null,
          methodology: hydrated.methodology ?? null,
          report_plan: null,
          computed_report_data: null,
          rendered_report: null,
          refinement_history: [],
          evaluation_results: null,
        };

        startTransition(() => {
          setSnapshot(nextSnapshot);
          setIntentBrief(nextSnapshot.intent_brief ?? null);
          setReportContract(nextSnapshot.report_contract ?? null);
          setIntentPrompt(
            defaultPromptForDemo(selectedDemo?.dataset_id ?? datasetId) ||
              nextSnapshot.report_contract?.raw_prompt ||
              nextSnapshot.intent_brief?.raw_prompt ||
              "",
          );
          setRepairDecisions(repairDecisionDefaults(nextSnapshot));
          setWorkingLayerPreview(nextSnapshot.working_layer_preview ?? null);
          setHoldRepairFocus(false);
          setModuleIssue(null);
          if (manualFocusVersion.current === focusVersion) {
            setFocusedStep("repair");
          }
          setError(null);
        });
      } catch {
        const refetched = await fetchSession(activeSessionId).catch(() => uploaded);
        const reconciled = mergeSnapshots(refetched, uploaded);
        const issue =
          deriveModuleIssueFromSnapshot(reconciled) ?? {
            scope: "repair" as const,
            kind: "strategist_unavailable" as const,
            message: "Repair strategist is unavailable or returned an invalid response.",
            retry_label: "Retry repair strategist",
            retry_hint: "Check the strategist provider environment, then retry from the Repair step.",
            details: [
              ...(refetched.run_state?.detail ?? []),
              refetched.run_state?.retry_hint ?? "",
            ].filter(Boolean),
          };
        startTransition(() => {
          setSnapshot(reconciled);
          setIntentBrief(null);
          setReportContract(null);
          setIntentPrompt("");
          setRepairDecisions(repairDecisionDefaults(reconciled));
          setWorkingLayerPreview(reconciled.working_layer_preview ?? null);
          setHoldRepairFocus(true);
          setFocusedStep("repair");
          setModuleIssue(issue);
          setError(issue.message);
        });
      }
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Demo load could not be completed.";
      startTransition(() => {
        setError(message);
      });
    } finally {
      setBusyState(null);
    }
  }

  async function handleApproveRepairs() {
    if (!sessionId) {
      return;
    }

    setBusyState("approving_repairs");
    try {
      const approved = await approveRepairs(
        sessionId,
        buildRepairApprovalPayload(effectiveSnapshot, repairDecisions),
      );
      const refetched = await fetchSession(sessionId).catch(() => approved);
      const nextSnapshot = resetDownstreamReportState(
        mergeSnapshots(refetched, mergeSnapshots(approved, effectiveSnapshot)),
      );
      const complete = hasCompleteRepairArtifacts(nextSnapshot);
      const issue: ModuleIssue | null = complete
        ? null
        : {
            scope: "repair",
            kind: "partial_proof",
            message: "The working layer was created, but the proof package is incomplete.",
            retry_label: "Retry approval",
            retry_hint: "Refresh the session and retry approval to reconcile the proof state.",
            details: [
              ...(nextSnapshot.repair_execution_receipt?.summary ?? []),
              ...(nextSnapshot.residual_risk_summary?.summary ?? []),
              ...(nextSnapshot.run_state?.detail ?? []),
            ].filter(Boolean),
          };

      suppressAutoAdvance.current = true;
      pendingStepSync.current = "repair";
      lastWorkflowStep.current = "repair";
      setWorkflowStep("repair");
      setFocusedStep("repair");
      setHoldRepairFocus(true);
      setRepairExitConfirmed(false);

      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setIntentPrompt(nextSnapshot.report_contract?.raw_prompt ?? nextSnapshot.intent_brief?.raw_prompt ?? "");
        setRepairDecisions(repairDecisionDefaults(nextSnapshot));
        setWorkingLayerPreview(nextSnapshot.working_layer_preview ?? null);
        setModuleIssue(issue);
        setError(complete ? null : "Repair proof is incomplete.");
      });
    } catch (caught) {
      const message = caught instanceof Error ? caught.message : "Repair approval could not complete.";
      const refetched = await fetchSession(sessionId).catch(() => null);
      const baseSnapshot = refetched ?? effectiveSnapshot;
      if (!baseSnapshot) {
        throw new Error("Repair approval could not reconcile the session state.");
      }
      const reconciled = resetDownstreamReportState(mergeSnapshots(baseSnapshot, effectiveSnapshot));
      const issue: ModuleIssue = {
        scope: "repair",
        kind: "repair_approval_failed",
        message: "Repair approval failed, but the latest backend state was refetched.",
        retry_label: "Retry approval",
        retry_hint: "Review the selected repairs and retry the working-layer build.",
        details: [
          ...(reconciled.repair_execution_receipt?.summary ?? []),
          ...(reconciled.residual_risk_summary?.summary ?? []),
          ...(refetched?.run_state?.detail ?? []),
          refetched?.run_state?.retry_hint ?? "",
        ].filter(Boolean),
      };

      suppressAutoAdvance.current = true;
      pendingStepSync.current = "repair";
      lastWorkflowStep.current = "repair";
      setWorkflowStep("repair");
      setFocusedStep("repair");
      setHoldRepairFocus(true);
      setRepairExitConfirmed(false);

      startTransition(() => {
        setSnapshot(reconciled);
        setIntentBrief(reconciled.intent_brief ?? null);
        setReportContract(reconciled.report_contract ?? null);
        setIntentPrompt(reconciled.report_contract?.raw_prompt ?? reconciled.intent_brief?.raw_prompt ?? "");
        setRepairDecisions(repairDecisionDefaults(reconciled));
        setWorkingLayerPreview(reconciled.working_layer_preview ?? null);
        setModuleIssue(issue);
        setError(message);
      });
    } finally {
      setBusyState(null);
    }
  }

  function handleContinueToContract() {
    setRepairExitConfirmed(true);
    setHoldRepairFocus(false);
    focusStepManually("contract");
  }

  async function handleBuildSemanticModel() {
    if (!sessionId) {
      return;
    }

    await runTask("building_semantic_model", async () => {
      suppressAutoAdvance.current = false;
      const modeled = await requestSemanticModel(sessionId);
      startTransition(() => {
        setSnapshot(mergeSnapshots(modeled, effectiveSnapshot));
      });
    });
  }

  async function pollForReportContract(
    activeSessionId: string,
    baselineSnapshot: SessionSnapshot,
  ): Promise<SessionSnapshot> {
    const startedAt = Date.now();
    let latestSnapshot = baselineSnapshot;
    for (let attempt = 0; attempt < REPORT_CONTRACT_POLL_ATTEMPTS; attempt += 1) {
      const refreshed = await fetchSession(activeSessionId).catch(() => null);
      if (refreshed) {
        latestSnapshot = mergeSnapshots(refreshed, latestSnapshot);
        const elapsedSeconds = Math.max(1, Math.floor((Date.now() - startedAt) / 1000));
        const phase =
          refreshed.run_state?.progress_phase ??
          (refreshed.report_contract?.status === "drafting" ? "Drafting report contract" : "Refreshing contract state");
        const timingNote =
          elapsedSeconds >= 30
            ? `Elapsed ${formatElapsedSeconds(elapsedSeconds)}. Local models can take up to about 3 minutes.`
            : `Elapsed ${formatElapsedSeconds(elapsedSeconds)}.`;
        setReportContractPollMessage(`${phase}. ${timingNote}`);
        if (latestSnapshot.report_contract && latestSnapshot.report_contract.status !== "drafting") {
          break;
        }
      }

      if (attempt < REPORT_CONTRACT_POLL_ATTEMPTS - 1) {
        await new Promise((resolve) => window.setTimeout(resolve, REPORT_CONTRACT_POLL_INTERVAL_MS));
      }
    }

    if (latestSnapshot.report_contract?.status === "drafting") {
      throw new Error(
        "Report-contract drafting exceeded the interactive wait window. Refresh the session if the draft does not appear.",
      );
    }

    return latestSnapshot;
  }

  async function pollForReportGeneration(
    activeSessionId: string,
    baselineSnapshot: SessionSnapshot,
  ): Promise<ReportGenerationPollOutcome> {
    const startedAtIso = baselineSnapshot.report_generation_run?.started_at ?? null;
    let latestSnapshot = baselineSnapshot;
    let lastSuccessfulRefreshAt = Date.now();
    let consecutiveErrorCount = 0;
    let errorSummary: string | null = null;
    setReportGenerationMonitor({
      mode: "interactive",
      refreshState: "healthy",
      startedAt: startedAtIso,
      lastSuccessfulRefreshAt,
      errorSummary: null,
      consecutiveErrorCount: 0,
    });
    setReportGenerationPollMessage(
      buildReportGenerationStatusMessage(latestSnapshot, {
        mode: "interactive",
        refreshState: "healthy",
        errorSummary: null,
      }),
    );

    for (let attempt = 0; attempt < REPORT_GENERATION_INTERACTIVE_POLL_ATTEMPTS; attempt += 1) {
      const refreshed = await fetchReportStatus(activeSessionId).catch((error: unknown) => {
        errorSummary = summarizeReportStatusRefreshError(error);
        return null;
      });
      if (refreshed) {
        latestSnapshot = mergeReportStatusIntoSnapshot(refreshed, latestSnapshot);
        lastSuccessfulRefreshAt = Date.now();
        consecutiveErrorCount = 0;
        errorSummary = null;
        const nextIssue = deriveModuleIssueFromSnapshot(latestSnapshot);
        startTransition(() => {
          setSnapshot(latestSnapshot);
          setModuleIssue(nextIssue);
        });
        setReportGenerationMonitor({
          mode: "interactive",
          refreshState: "healthy",
          startedAt: refreshed.report_generation_run?.started_at ?? startedAtIso,
          lastSuccessfulRefreshAt,
          errorSummary: null,
          consecutiveErrorCount: 0,
        });
        setReportGenerationPollMessage(
          buildReportGenerationStatusMessage(latestSnapshot, {
            mode: "interactive",
            refreshState: "healthy",
            errorSummary: null,
          }),
        );
        if (latestSnapshot.report_generation_run && latestSnapshot.report_generation_run.status !== "running") {
          break;
        }
      } else {
        consecutiveErrorCount += 1;
        setReportGenerationMonitor({
          mode: "interactive",
          refreshState: "degraded",
          startedAt: latestSnapshot.report_generation_run?.started_at ?? startedAtIso,
          lastSuccessfulRefreshAt,
          errorSummary,
          consecutiveErrorCount,
        });
        setReportGenerationPollMessage(
          buildReportGenerationStatusMessage(latestSnapshot, {
            mode: "interactive",
            refreshState: "degraded",
            errorSummary,
          }),
        );
      }

      if (attempt < REPORT_GENERATION_INTERACTIVE_POLL_ATTEMPTS - 1) {
        await new Promise((resolve) => window.setTimeout(resolve, REPORT_GENERATION_INTERACTIVE_POLL_INTERVAL_MS));
      }
    }

    if (latestSnapshot.report_generation_run?.status === "running") {
      setReportGenerationMonitor({
        mode: "background",
        refreshState: "healthy",
        startedAt: latestSnapshot.report_generation_run?.started_at ?? startedAtIso,
        lastSuccessfulRefreshAt,
        errorSummary: null,
        consecutiveErrorCount: 0,
      });
      setReportGenerationPollMessage(
        buildReportGenerationStatusMessage(latestSnapshot, {
          mode: "background",
          refreshState: "healthy",
          errorSummary: null,
        }),
      );
      return { snapshot: latestSnapshot, backgroundWatchRequired: true };
    }

    return { snapshot: latestSnapshot, backgroundWatchRequired: false };
  }

  const watchReportGenerationInBackground = useCallback(async (activeSessionId: string, baselineSnapshot: SessionSnapshot) => {
    const watchToken = ++reportGenerationWatchToken.current;
    let latestSnapshot = baselineSnapshot;
    let lastSuccessfulRefreshAt = Date.now();
    let consecutiveErrorCount = 0;
    let errorSummary: string | null = null;

    setReportGenerationMonitor({
      mode: "background",
      refreshState: "healthy",
      startedAt: baselineSnapshot.report_generation_run?.started_at ?? null,
      lastSuccessfulRefreshAt,
      errorSummary: null,
      consecutiveErrorCount: 0,
    });
    setReportGenerationPollMessage(
      buildReportGenerationStatusMessage(latestSnapshot, {
        mode: "background",
        refreshState: "healthy",
        errorSummary: null,
      }),
    );

    while (reportGenerationWatchToken.current === watchToken) {
      const refreshed = await fetchReportStatus(activeSessionId).catch((error: unknown) => {
        errorSummary = summarizeReportStatusRefreshError(error);
        return null;
      });
      if (refreshed) {
        latestSnapshot = mergeReportStatusIntoSnapshot(refreshed, latestSnapshot);
        lastSuccessfulRefreshAt = Date.now();
        consecutiveErrorCount = 0;
        errorSummary = null;
        const nextIssue = deriveModuleIssueFromSnapshot(latestSnapshot);
        startTransition(() => {
          setSnapshot(latestSnapshot);
          setModuleIssue(nextIssue);
        });
        setReportGenerationMonitor({
          mode: "background",
          refreshState: "healthy",
          startedAt: latestSnapshot.report_generation_run?.started_at ?? baselineSnapshot.report_generation_run?.started_at ?? null,
          lastSuccessfulRefreshAt,
          errorSummary: null,
          consecutiveErrorCount: 0,
        });
        setReportGenerationPollMessage(
          buildReportGenerationStatusMessage(latestSnapshot, {
            mode: "background",
            refreshState: "healthy",
            errorSummary: null,
          }),
        );

        if (latestSnapshot.report_generation_run && latestSnapshot.report_generation_run.status !== "running") {
          reportGenerationWatchToken.current += 1;
          const hydrated = await requestMethodology(activeSessionId).catch(() => fetchSession(activeSessionId));
          const nextSnapshot = mergeSnapshots(hydrated, latestSnapshot);
          const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);
          startTransition(() => {
            setSnapshot(nextSnapshot);
            setIntentBrief(nextSnapshot.intent_brief ?? latestIntentBriefRef.current ?? null);
            setReportContract(nextSnapshot.report_contract ?? null);
            setModuleIssue(nextIssue);
          });
          setReportGenerationMonitor(null);
          setReportGenerationPollMessage(null);
          if (nextIssue?.scope === "report") {
            setError(nextIssue.message);
          } else {
            setError(null);
          }
          return;
        }
      } else {
        consecutiveErrorCount += 1;
        setReportGenerationMonitor({
          mode: "background",
          refreshState: "degraded",
          startedAt: latestSnapshot.report_generation_run?.started_at ?? baselineSnapshot.report_generation_run?.started_at ?? null,
          lastSuccessfulRefreshAt,
          errorSummary,
          consecutiveErrorCount,
        });
        setReportGenerationPollMessage(
          buildReportGenerationStatusMessage(latestSnapshot, {
            mode: "background",
            refreshState: "degraded",
            errorSummary,
          }),
        );
      }

      await new Promise((resolve) => window.setTimeout(resolve, REPORT_GENERATION_BACKGROUND_POLL_INTERVAL_MS));
    }
  }, [setError, setIntentBrief, setModuleIssue, setReportContract, setSnapshot]);

  const queueQuestionDrivenReportContractRefresh = useEffectEvent(async () => {
    if (!storeHydrated || !sessionId || focusedStep !== "contract" || !contractUnlocked || holdRepairFocus) {
      return;
    }
    if (busyState !== null) {
      return;
    }
    const contractDraftBlocked =
      moduleIssue?.scope === "contract"
      || effectiveReportContract?.status === "blocked"
      || effectiveSnapshot?.run_state?.report_contract_status === "blocked";
    if (contractDraftBlocked) {
      return;
    }

    const promptToUse = intentPrompt.trim() || effectiveReportContract?.raw_prompt?.trim() || defaultPromptForSnapshot(effectiveSnapshot);
    if (!intentPrompt.trim() && promptToUse) {
      startTransition(() => {
        setIntentPrompt(promptToUse);
      });
      return;
    }

    if (!effectiveSnapshot?.semantic_model) {
      const semanticKey = `${sessionId}:${effectiveSnapshot?.cleaned_dataset?.version_id ?? effectiveSnapshot?.session.stage ?? "working-layer"}`;
      if (autoSemanticKickoffKey.current === semanticKey) {
        return;
      }
      autoSemanticKickoffKey.current = semanticKey;
      await handleBuildSemanticModel();
      return;
    }

    const currentContractPrompt = effectiveReportContract?.raw_prompt?.trim() ?? "";
    const promptIsStale = Boolean(promptToUse && currentContractPrompt && promptToUse !== currentContractPrompt);
    if (effectiveReportContract?.status === "blocked") {
      return;
    }
    if (effectiveReportContract && !promptIsStale) {
      return;
    }

    const contractKey = `${sessionId}:${effectiveSnapshot.semantic_model.generated_at}:${promptToUse}`;
    if (autoContractKickoffKey.current === contractKey) {
      return;
    }

    autoContractKickoffKey.current = contractKey;
    await handleBuildReportContract("question");
  });

  async function handleBuildReportContract(trigger: "manual" | "question" = "manual") {
    if (!sessionId || !intentPrompt.trim()) {
      return;
    }

    if (trigger === "manual") {
      setSuppressContractIssueDisplay(true);
      setModuleIssue(null);
    }

    await runTask("building_report_contract", async () => {
      suppressAutoAdvance.current = false;
      setReportContractPollMessage(
        trigger === "question"
          ? "Refreshing draft from updated question..."
          : "Requesting the report intent and storyboard from the backend...",
      );
      const startedSnapshot = await draftReportIntent(sessionId, { prompt: intentPrompt.trim() });
      const baselineSnapshot = mergeSnapshots(startedSnapshot, effectiveSnapshot);
      const baselineIssue = deriveModuleIssueFromSnapshot(baselineSnapshot);

      startTransition(() => {
        setIntentBrief(baselineSnapshot.intent_brief ?? null);
        setReportContract(baselineSnapshot.report_contract ?? null);
        setSnapshot(baselineSnapshot);
        setModuleIssue(baselineIssue);
        setSuppressContractIssueDisplay(false);
      });

      const settledSnapshot =
        baselineSnapshot.report_contract?.status === "drafting"
          ? await pollForReportContract(sessionId, baselineSnapshot)
          : baselineSnapshot;
      const hydrated = await requestMethodology(sessionId).catch(() => settledSnapshot);
      const nextSnapshot = mergeSnapshots(hydrated, settledSnapshot);
      const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);

      startTransition(() => {
        setIntentBrief(nextSnapshot.intent_brief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setSnapshot(nextSnapshot);
        setModuleIssue(nextIssue);
        setSuppressContractIssueDisplay(false);
        setReportContractPollMessage(null);
      });
    });
  }

  const handleGenerateReportSuggestions = useCallback(async (trigger: "manual" | "auto" = "manual") => {
    if (!sessionId) {
      return;
    }

    const promptToUse =
      intentPrompt.trim()
      || effectiveReportContract?.raw_prompt?.trim()
      || defaultPromptForSnapshot(effectiveSnapshot)
      || undefined;
    const currentSuggestions = collectGuidedSuggestions(
      asRecord(effectiveSnapshot?.report_intent),
      asRecord(effectiveReportContract),
    );

    await runTask("building_report_contract", async () => {
      suppressAutoAdvance.current = false;
      setReportContractPollMessage(
        trigger === "auto"
          ? "Generating grounded questions from the semantic model..."
          : "Refreshing grounded questions...",
      );
      const refreshed = await requestReportSuggestions(sessionId, {
        prompt: promptToUse,
        excluded_questions: trigger === "manual" ? currentSuggestions.map((item) => item.question) : [],
        prior_batch_id: currentSuggestions[0]?.suggestion_batch_id ?? null,
        desired_count: trigger === "auto" ? 3 : 4,
      });
      const hydrated = await requestMethodology(sessionId).catch(() => refreshed);
      const nextSnapshot = mergeSnapshots(hydrated, mergeSnapshots(refreshed, effectiveSnapshot));
      const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);
      startTransition(() => {
        setIntentBrief(nextSnapshot.intent_brief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setSnapshot(nextSnapshot);
        setModuleIssue(nextIssue);
        if (!intentPrompt.trim() && nextSnapshot.report_contract?.raw_prompt?.trim()) {
          setIntentPrompt(nextSnapshot.report_contract.raw_prompt.trim());
        }
        setReportContractPollMessage(null);
      });
    });
  }, [
    effectiveReportContract,
    effectiveSnapshot,
    intentPrompt,
    runTask,
    sessionId,
    setIntentBrief,
    setIntentPrompt,
    setReportContract,
    setSnapshot,
  ]);

  async function handleConfirmReportContract(payload: ReportContractConfirmPayload = {}) {
    if (!sessionId) {
      return;
    }

    const activeSessionId = sessionId;
    let confirmedSnapshot: SessionSnapshot | null = null;

    await runTask("confirming_report_contract", async () => {
      try {
        const confirmed = await confirmReportStoryboard(activeSessionId, payload);
        const nextSnapshot = mergeSnapshots(confirmed, effectiveSnapshot);
        const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);
        confirmedSnapshot = nextSnapshot;

        startTransition(() => {
          setIntentBrief(nextSnapshot.intent_brief ?? latestIntentBriefRef.current ?? null);
          setReportContract(nextSnapshot.report_contract ?? null);
          setSnapshot(nextSnapshot);
          setModuleIssue(nextIssue);
        });
      } catch (caught) {
        const message =
          caught instanceof Error ? caught.message : "The report contract could not be confirmed.";
        startTransition(() => {
          setModuleIssue({
            scope: "contract",
            kind: "contract_confirm_failed",
            message,
            retry_label: "Review contract edits",
            retry_hint: "Adjust the report question, field choices, or archetype, then confirm again.",
            details: [],
          });
        });
        throw caught;
      }
    });

    if (!confirmedSnapshot) {
      return;
    }

    void requestMethodology(activeSessionId)
      .then((hydrated) => {
        const currentState = useReportStore.getState();
        if (currentState.sessionId !== activeSessionId) {
          return;
        }

        const fallbackSnapshot =
          currentState.snapshot?.session?.session_id === activeSessionId
            ? currentState.snapshot
            : confirmedSnapshot;
        const nextSnapshot = mergeSnapshots(hydrated, fallbackSnapshot);
        const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);

        startTransition(() => {
          setIntentBrief(nextSnapshot.intent_brief ?? latestIntentBriefRef.current ?? null);
          setReportContract(nextSnapshot.report_contract ?? null);
          setSnapshot(nextSnapshot);
          setModuleIssue(nextIssue);
        });
      })
      .catch(() => {
        // Keep the confirmed contract state if methodology hydration lags or fails.
      });
  }

  async function handleUpdateReportStoryboard(payload: {
    story_title?: string;
    subtitle?: string | null;
    report_mode?: string;
    blocks?: NonNullable<SessionSnapshot["report_storyboard"]>["blocks"];
  }) {
    if (!sessionId) {
      return;
    }

    stopReportGenerationWatch();
    setBusyState("adjusting_report");
    setError(null);
    let handedOffToBackground = false;
    try {
      const adjusted = await adjustReport(sessionId, payload);
      const baselineSnapshot = mergeSnapshots(adjusted, effectiveSnapshot);
      const settled = await pollForReportGeneration(sessionId, baselineSnapshot);
      const settledSnapshot = settled.snapshot;
      if (settled.backgroundWatchRequired) {
        handedOffToBackground = true;
        const nextIssue = deriveModuleIssueFromSnapshot(settledSnapshot);
        startTransition(() => {
          setSnapshot(settledSnapshot);
          setIntentBrief(settledSnapshot.intent_brief ?? intentBrief ?? null);
          setReportContract(settledSnapshot.report_contract ?? null);
          setModuleIssue(nextIssue);
        });
        setBusyState(null);
        void watchReportGenerationInBackground(sessionId, settledSnapshot);
        return;
      }
      const hydrated = await requestMethodology(sessionId).catch(() => settledSnapshot);
      const nextSnapshot = mergeSnapshots(hydrated, settledSnapshot);
      const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);
      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? intentBrief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setModuleIssue(nextIssue);
      });
      setError(null);
    } catch (caught) {
      setReportGenerationMonitor(null);
      setReportGenerationPollMessage(null);
      setError(caught instanceof Error ? caught.message : "Something went wrong.");
    } finally {
      if (!handedOffToBackground) {
        setBusyState(null);
        setReportContractPollMessage(null);
        setReportGenerationPollMessage(null);
      }
    }
  }

  async function handleSubmitReportFollowUp(question: string) {
    if (!sessionId) {
      return;
    }

    await runTask("asking_report_follow_up", async () => {
      const response = await submitReportFollowUp(sessionId, { question });
      const thread = response.thread ?? [];
      setFollowUpStarterPrompts(response.starter_prompts ?? []);
      const nextSnapshot = effectiveSnapshot
        ? ({
            ...effectiveSnapshot,
            report_follow_up_thread: thread,
          } as SessionSnapshot)
        : null;
      startTransition(() => {
        if (nextSnapshot) {
          setSnapshot(nextSnapshot);
        }
      });
    });
  }

  async function handleApplyReportFollowUpChange(turnId: string, choiceId?: string) {
    if (!sessionId) {
      return;
    }

    stopReportGenerationWatch();
    setBusyState("adjusting_report");
    setError(null);
    let handedOffToBackground = false;
    try {
      const applied = await applyReportFollowUpChange(sessionId, turnId, {
        choice_id: choiceId ?? null,
      });
      const baselineSnapshot = mergeSnapshots(applied, effectiveSnapshot);
      if (baselineSnapshot.report_generation_run?.status === "running") {
        const settled = await pollForReportGeneration(sessionId, baselineSnapshot);
        const settledSnapshot = settled.snapshot;
        if (settled.backgroundWatchRequired) {
          handedOffToBackground = true;
          const nextIssue = deriveModuleIssueFromSnapshot(settledSnapshot);
          startTransition(() => {
            setSnapshot(settledSnapshot);
            setIntentBrief(settledSnapshot.intent_brief ?? intentBrief ?? null);
            setReportContract(settledSnapshot.report_contract ?? null);
            setModuleIssue(nextIssue);
          });
          setBusyState(null);
          void watchReportGenerationInBackground(sessionId, settledSnapshot);
          return;
        }
        const hydrated = await requestMethodology(sessionId).catch(() => settledSnapshot);
        const nextSnapshot = mergeSnapshots(hydrated, settledSnapshot);
        const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);
        startTransition(() => {
          setSnapshot(nextSnapshot);
          setIntentBrief(nextSnapshot.intent_brief ?? intentBrief ?? null);
          setReportContract(nextSnapshot.report_contract ?? null);
          setModuleIssue(nextIssue);
        });
        return;
      }

      const hydrated = await requestMethodology(sessionId).catch(() => applied);
      const nextSnapshot = mergeSnapshots(hydrated, baselineSnapshot);
      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? intentBrief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
      });
    } catch (caught) {
      setReportGenerationMonitor(null);
      setReportGenerationPollMessage(null);
      setError(caught instanceof Error ? caught.message : "Something went wrong.");
    } finally {
      if (!handedOffToBackground) {
        setBusyState(null);
        setReportGenerationPollMessage(null);
      }
    }
  }

  async function handlePromoteFollowUpToRevision(prompt: string) {
    if (!prompt.trim()) {
      return;
    }
    await handleRefineReport(prompt.trim(), "full_report");
  }

  function handlePromoteFollowUpToNewQuestion(prompt: string) {
    const trimmed = prompt.trim();
    if (!trimmed) {
      return;
    }
    const stagedReportContract = effectiveReportContract
      ? {
          ...effectiveReportContract,
          raw_prompt: trimmed,
        }
      : null;
    const stagedSnapshot = effectiveSnapshot
      ? {
          ...effectiveSnapshot,
          report_contract: effectiveSnapshot.report_contract
            ? {
                ...effectiveSnapshot.report_contract,
                raw_prompt: trimmed,
              }
            : effectiveSnapshot.report_contract,
        }
      : null;
    startTransition(() => {
      setIntentPrompt(trimmed);
      if (stagedReportContract) {
        setReportContract(stagedReportContract);
      }
      if (stagedSnapshot) {
        setSnapshot(stagedSnapshot);
      }
      setWorkflowStep("contract");
      setError(null);
    });
    setFocusedStep("contract");
    setHoldRepairFocus(false);
    setReferenceOpen(false);
  }

  function handlePromoteFollowUpToNewSection(prompt: string) {
    const trimmed = prompt.trim();
    if (!trimmed) {
      return;
    }
    setPendingFollowUpSectionPrompt(trimmed);
    setReferenceOpen(false);
    handleOpenClassicAdjustments();
  }

  function handleOpenClassicProofExplorer() {
    setClassicRepairPage("proof_preview");
    handleViewModeChange("classic");
    focusStepManually("repair");
  }

  function handleOpenClassicAdjustments() {
    setClassicReportView("adjust");
    handleViewModeChange("classic");
    focusStepManually("report");
  }

  useEffect(() => {
    autoSemanticKickoffKey.current = null;
    autoContractKickoffKey.current = null;
    autoSuggestionKickoffKey.current = null;
  }, [sessionId, effectiveSnapshot?.cleaned_dataset?.version_id]);

  useEffect(() => {
    if (!storeHydrated || !sessionId || focusedStep !== "contract" || !contractUnlocked || holdRepairFocus) {
      return;
    }
    if (busyState !== null) {
      return;
    }
    if (!effectiveSnapshot?.semantic_model) {
      return;
    }
    const visibleSuggestions = collectGuidedSuggestions(
      asRecord(effectiveSnapshot?.report_intent),
      asRecord(effectiveReportContract),
    );
    if (visibleSuggestions.length >= 3) {
      return;
    }
    const promptToUse =
      intentPrompt.trim()
      || effectiveReportContract?.raw_prompt?.trim()
      || defaultPromptForSnapshot(effectiveSnapshot)
      || "Suggest the strongest grounded report questions this dataset can answer.";
    const suggestionKey = `${sessionId}:${effectiveSnapshot.semantic_model.generated_at}:${promptToUse}`;
    if (autoSuggestionKickoffKey.current === suggestionKey) {
      return;
    }
    autoSuggestionKickoffKey.current = suggestionKey;
    void handleGenerateReportSuggestions("auto");
  }, [
    busyState,
    contractUnlocked,
    effectiveReportContract,
    effectiveSnapshot,
    focusedStep,
    handleGenerateReportSuggestions,
    holdRepairFocus,
    intentPrompt,
    sessionId,
    storeHydrated,
  ]);

  useEffect(() => {
    return () => {
      reportGenerationWatchToken.current += 1;
    };
  }, [sessionId]);

  useEffect(() => {
    if (!storeHydrated || !sessionId) {
      return;
    }

    const reportGenerationRun = effectiveSnapshot?.report_generation_run;
    if (reportGenerationRun?.status === "running") {
      if (busyState === "generating_report" || reportGenerationMonitor) {
        return;
      }
      void watchReportGenerationInBackground(sessionId, effectiveSnapshot as SessionSnapshot);
      return;
    }

    if (reportGenerationMonitor) {
      stopReportGenerationWatch();
    }
  }, [
    busyState,
    effectiveSnapshot,
    reportGenerationMonitor,
    sessionId,
    stopReportGenerationWatch,
    storeHydrated,
    watchReportGenerationInBackground,
  ]);

  useEffect(() => {
    if (!storeHydrated || !sessionId) {
      return;
    }
    if (effectiveSnapshot?.report_contract?.status !== "confirmed") {
      setFollowUpStarterPrompts([]);
      return;
    }

    let cancelled = false;
    void fetchReportFollowUp(sessionId)
      .then((response) => {
        const thread = response.thread ?? [];
        if (cancelled) {
          return;
        }
        setFollowUpStarterPrompts(response.starter_prompts ?? []);
        const currentThreadSignature = JSON.stringify(effectiveSnapshot?.report_follow_up_thread ?? []);
        const nextThreadSignature = JSON.stringify(thread);
        if (nextThreadSignature !== currentThreadSignature && effectiveSnapshot) {
          startTransition(() => {
            setSnapshot({
              ...effectiveSnapshot,
              report_follow_up_thread: thread,
            });
          });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setFollowUpStarterPrompts([]);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [
    effectiveSnapshot,
    effectiveSnapshot?.rendered_report?.revision_count,
    effectiveSnapshot?.report_contract?.status,
    effectiveSnapshot?.report_follow_up_thread,
    sessionId,
    setSnapshot,
    storeHydrated,
  ]);

  useEffect(() => {
    if (!storeHydrated || !sessionId || focusedStep !== "contract" || !contractUnlocked || holdRepairFocus || busyState !== null) {
      return;
    }

    const timer = window.setTimeout(() => {
      void queueQuestionDrivenReportContractRefresh();
    }, 650);
    return () => window.clearTimeout(timer);
  }, [
    busyState,
    contractUnlocked,
    focusedStep,
    holdRepairFocus,
    intentPrompt,
    sessionId,
    storeHydrated,
  ]);

  async function handleGenerateReport(payload?: { report_mode?: string }) {
    if (!sessionId) {
      return;
    }

    stopReportGenerationWatch();
    setBusyState("generating_report");
    setError(null);
    try {
      setReportGenerationPollMessage("Starting AI report generation...");
      let baselineSnapshot = effectiveSnapshot;
      const requestedReportMode = payload?.report_mode;
      const currentReportMode = effectiveSnapshot?.report_storyboard?.report_mode ?? "executive";
      if (requestedReportMode && requestedReportMode !== currentReportMode) {
        const updated = await updateReportStoryboard(sessionId, { report_mode: requestedReportMode });
        baselineSnapshot = mergeSnapshots(updated, baselineSnapshot);
      }
      const started = await startReportGeneration(sessionId);
      baselineSnapshot = mergeSnapshots(started, baselineSnapshot);
      const settled = await pollForReportGeneration(sessionId, baselineSnapshot);
      const settledSnapshot = settled.snapshot;
      if (settled.backgroundWatchRequired) {
        const nextIssue = deriveModuleIssueFromSnapshot(settledSnapshot);
        startTransition(() => {
          setSnapshot(settledSnapshot);
          setIntentBrief(settledSnapshot.intent_brief ?? intentBrief ?? null);
          setReportContract(settledSnapshot.report_contract ?? null);
          setModuleIssue(nextIssue);
        });
        setBusyState(null);
        void watchReportGenerationInBackground(sessionId, settledSnapshot);
        return;
      }
      const hydrated = await requestMethodology(sessionId).catch(() => settledSnapshot);
      const nextSnapshot = mergeSnapshots(hydrated, settledSnapshot);
      const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);

      startTransition(() => {
        setSnapshot(nextSnapshot);
        setIntentBrief(nextSnapshot.intent_brief ?? intentBrief ?? null);
        setReportContract(nextSnapshot.report_contract ?? null);
        setModuleIssue(nextIssue);
      });
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Something went wrong.");
      setReportGenerationMonitor(null);
      setReportGenerationPollMessage(null);
    } finally {
      setBusyState(null);
    }
  }

  async function handleRefineReport(instruction: string, scope: RefinementScope) {
    if (!sessionId) {
      return;
    }

    await runTask("refining_report", async () => {
      const refined = await refineReport(sessionId, instruction, scope);
      const hydrated = await requestMethodology(sessionId).catch(() => refined);
      startTransition(() => {
        setSnapshot(mergeSnapshots(hydrated, mergeSnapshots(refined, effectiveSnapshot)));
      });
    });
  }

  async function handleRerunReportQc() {
    if (!sessionId) {
      return;
    }

    await runTask("rerunning_report_qc", async () => {
      const reran = await rerunReportQc(sessionId);
      const hydrated = await requestMethodology(sessionId).catch(() => reran);
      const nextSnapshot = mergeSnapshots(hydrated, mergeSnapshots(reran, effectiveSnapshot));
      const nextIssue = deriveModuleIssueFromSnapshot(nextSnapshot);
      startTransition(() => {
        setSnapshot(nextSnapshot);
        setModuleIssue(nextIssue);
      });
    });
  }

  async function handleExportHtml() {
    if (!sessionId) {
      return;
    }

    await runTask("exporting_html", async () => {
      const artifact = await exportReportHtml(sessionId);
      triggerDownload(artifact.blob, artifact.fileName);
      const hydrated = await requestMethodology(sessionId).catch(() => fetchSession(sessionId));
      startTransition(() => {
        setSnapshot(mergeSnapshots(hydrated, effectiveSnapshot));
      });
    });
  }

  async function handleExportPdf() {
    if (!sessionId) {
      return;
    }

    await runTask("exporting_pdf", async () => {
      const artifact = await exportReportPdf(sessionId);
      triggerDownload(artifact.blob, artifact.fileName);
      const hydrated = await requestMethodology(sessionId).catch(() => fetchSession(sessionId));
      startTransition(() => {
        setSnapshot(mergeSnapshots(hydrated, effectiveSnapshot));
      });
    });
  }

  async function handleRunEvaluation() {
    if (!sessionId) {
      return;
    }

    await runTask("running_evaluation", async () => {
      const evaluated = await runEvaluation(sessionId);
      const hydrated = await requestMethodology(sessionId).catch(() => evaluated);
      startTransition(() => {
        setSnapshot(mergeSnapshots(hydrated, mergeSnapshots(evaluated, effectiveSnapshot)));
      });
    });
  }

  async function handleDownloadWorkingLayer() {
    if (!sessionId) {
      return;
    }

    await runTask("downloading_working_layer", async () => {
      const artifact = await downloadWorkingLayer(sessionId);
      triggerDownload(artifact.blob, artifact.fileName);
    });
  }

  async function handleLoadWorkingLayerPreview(filters: {
    mode?: "all" | "changed_only";
    actionId?: string | null;
    fieldName?: string | null;
  }) {
    if (!sessionId) {
      return;
    }

    await runTask("loading_working_layer_preview", async () => {
      const preview = await fetchWorkingLayerPreview(sessionId, {
        mode: filters.mode,
        action_id: filters.actionId ?? undefined,
        field_name: filters.fieldName ?? undefined,
      });
      startTransition(() => {
        setWorkingLayerPreview(preview);
      });
    });
  }

  function setRepairDecision(actionId: string, decision: RepairActionDecision) {
    setRepairDecisions((current) => ({
      ...current,
      [actionId]: decision,
    }));
  }

  const canFocusStep = useCallback(
    (target: WorkflowStep) => {
      if (isNavigationLocked(busyState)) {
        return target === focusedStep;
      }
      if (target === "upload") {
        return true;
      }
      if (target === "repair") {
        return Boolean(effectiveSnapshot?.profile) || hasAnyRepairArtifacts(effectiveSnapshot) || moduleIssue?.scope === "repair";
      }
      if (target === "contract") {
        return contractUnlocked;
      }
      return reportUnlocked && !holdRepairFocus;
    },
    [busyState, contractUnlocked, effectiveSnapshot, focusedStep, holdRepairFocus, moduleIssue?.scope, reportUnlocked],
  );

  useEffect(() => {
    if (!storeHydrated || busyState === "bootstrapping") {
      return;
    }
    const hasPendingExternalViewRequest =
      (requestedViewParam === "classic" || requestedViewParam === "guided") &&
      requestedViewParam !== currentViewMode &&
      !pendingViewModeSync.current;
    const hasPendingBootstrapStepRequest = requestedStepRef.current !== null && requestedStepRef.current !== focusedStep;
    if (hasPendingExternalViewRequest || hasPendingBootstrapStepRequest) {
      return;
    }
    const params = new URLSearchParams(locationSearch.startsWith("?") ? locationSearch.slice(1) : locationSearch);
    let changed = false;
    let stepChanged = false;
    if (params.get("view") !== currentViewMode) {
      params.set("view", currentViewMode);
      changed = true;
    }
    if (params.get("step") !== focusedStep) {
      params.set("step", focusedStep);
      changed = true;
      stepChanged = true;
    }
    if (sessionId) {
      if (params.get("session") !== sessionId) {
        params.set("session", sessionId);
        changed = true;
      }
    } else if (params.has("session")) {
      params.delete("session");
      changed = true;
    }
    if (!changed) {
      return;
    }
    if (stepChanged) {
      pendingStepSync.current = focusedStep;
    }
    const query = params.toString();
    window.history.replaceState(null, "", query ? `${pathname}?${query}` : pathname);
    setLocationSearch(query ? `?${query}` : "");
  }, [busyState, currentViewMode, focusedStep, locationSearch, pathname, requestedViewParam, sessionId, storeHydrated]);

  useEffect(() => {
    if (!storeHydrated) {
      return;
    }
    if (pendingStepSync.current) {
      if (requestedStepParam === pendingStepSync.current) {
        pendingStepSync.current = null;
      }
      return;
    }
    if (requestedStepParam === "contract" && contractUnlocked) {
      if (holdRepairFocus) {
        setHoldRepairFocus(false);
      }
      if (focusedStep !== "contract") {
        setFocusedStep("contract");
      }
      return;
    }
    if (
      requestedStepParam === "upload" ||
      requestedStepParam === "repair" ||
      requestedStepParam === "contract" ||
      requestedStepParam === "report"
    ) {
      if (
        requestedStepParam !== focusedStep &&
        canFocusWorkflowStepForSnapshot(
          requestedStepParam,
          effectiveSnapshot,
          moduleIssue,
          holdRepairFocus,
          repairExitConfirmed,
        )
      ) {
        setFocusedStep(requestedStepParam);
      }
    }
  }, [contractUnlocked, effectiveSnapshot, focusedStep, holdRepairFocus, moduleIssue, repairExitConfirmed, requestedStepParam, storeHydrated]);

  useEffect(() => {
    if (busyState === "bootstrapping") {
      return;
    }
    const tryingToMovePastRepairHold =
      holdRepairFocus &&
      effectiveSnapshot?.repair_execution_receipt &&
      (MODULE_ORDER.indexOf(focusedStep) > MODULE_ORDER.indexOf("repair") ||
        MODULE_ORDER.indexOf(step) > MODULE_ORDER.indexOf("repair"));

    if (tryingToMovePastRepairHold) {
      if (requestedStepParam === "contract" && contractUnlocked) {
        setHoldRepairFocus(false);
        return;
      }
      setFocusedStep("repair");
      lastWorkflowStep.current = "repair";
      return;
    }
    const previousWorkflowIndex = MODULE_ORDER.indexOf(lastWorkflowStep.current);
    const focusedUnlocked =
      focusedStep === "upload"
        ? true
        : focusedStep === "repair"
          ? repairUnlocked
          : focusedStep === "contract"
            ? contractUnlocked
            : reportUnlocked;
    const currentWorkflowIndex = MODULE_ORDER.indexOf(step);
    if (!focusedUnlocked || (!suppressAutoAdvance.current && currentWorkflowIndex > previousWorkflowIndex)) {
      setFocusedStep(step);
    }
    lastWorkflowStep.current = step;
  }, [
    busyState,
    effectiveSnapshot,
    effectiveSnapshot?.repair_execution_receipt,
      focusedStep,
      holdRepairFocus,
      moduleIssue,
      requestedStepParam,
      repairUnlocked,
      reportUnlocked,
      contractUnlocked,
      step,
    ]);

  useEffect(() => {
    setWorkingLayerPreview(effectiveSnapshot?.working_layer_preview ?? null);
  }, [
    effectiveSnapshot?.cleaned_dataset?.version_id,
    effectiveSnapshot?.working_layer_preview,
    effectiveSnapshot?.working_layer_preview?.generated_at,
  ]);

  if (!storeHydrated) {
    return (
      <main className="min-h-screen">
        <div className="mx-auto flex min-h-screen w-full max-w-[1480px] items-center justify-center px-5 py-6 lg:px-8">
          <div className="w-full max-w-3xl rounded-[28px] border border-line bg-white/85 p-8 shadow-[0_28px_60px_rgba(30,106,100,0.08)]">
            <p className="eyebrow">AI Report Builder</p>
            <h1 className="section-title mt-2 text-3xl text-foreground">Restoring the local session</h1>
            <p className="mt-3 max-w-2xl text-sm leading-7 text-muted">
              Loading the saved session pointer before bootstrapping the interactive workflow.
            </p>
          </div>
        </div>
      </main>
    );
  }

  return (
    <main className="min-h-screen">
      <div className="mx-auto w-full max-w-[1480px] px-5 py-6 lg:px-8">
        <div className="space-y-6">
          <SessionHeader
            appViewMode={currentViewMode}
            datasetName={uploadName(effectiveSnapshot) ?? "No dataset loaded"}
            currentStage={effectiveSnapshot?.session.stage ?? "bootstrapping"}
            moduleMeta={MODULE_META[focusedStep]}
            title={shellHeaderTitle(focusedStep, effectiveSnapshot)}
            subtitle={shellHeaderSubtitle(focusedStep, effectiveSnapshot)}
            chips={buildShellHeaderChips(focusedStep, effectiveSnapshot, effectiveReportContract)}
            referenceHref={referenceHref}
            onOpenReference={() => setReferenceOpen(true)}
            onViewModeChange={handleViewModeChange}
          />
          <LaunchRuntimeBanner runtime={effectiveSnapshot?.ai_runtime ?? null} />

          {error ? (
            <div className="rounded-[24px] bg-rose-50 px-4 py-3 text-sm text-rose-900">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                <p>{error}</p>
                <div className="flex flex-wrap gap-2">
                  {!moduleIssue && error.toLowerCase().includes("profile") ? (
                    <button
                      type="button"
                      data-testid="retry-profile"
                      className="rounded-full bg-rose-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-rose-800"
                      onClick={() => void handleRetryProfile()}
                    >
                      Retry profile
                    </button>
                  ) : null}
                  {!moduleIssue && error.toLowerCase().includes("strategist") ? (
                    <button
                      type="button"
                      data-testid="retry-repair-strategist"
                      className="rounded-full bg-rose-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-rose-800"
                      onClick={() => void handleRetryRepairPlan()}
                    >
                      Retry repair strategist
                    </button>
                  ) : null}
                </div>
              </div>
            </div>
          ) : null}
          {displayModuleIssue ? (
            <div className="rounded-[24px] border border-warning/30 bg-warning-soft/35 px-4 py-3 text-sm text-stone-800">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                <div className="space-y-1">
                  <p className="font-semibold text-stone-900">{displayModuleIssue.message}</p>
                  {displayModuleIssue.retry_hint ? <p className="text-sm text-stone-700">{displayModuleIssue.retry_hint}</p> : null}
                </div>
                <div className="flex flex-wrap gap-2">
                  {displayModuleIssue.scope === "upload" && handleRetryProfile ? (
                    <button
                      type="button"
                      data-testid="retry-profile-banner"
                      className="rounded-full bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-800"
                      onClick={() => void handleRetryProfile()}
                    >
                      {displayModuleIssue.retry_label}
                    </button>
                  ) : null}
                  {displayModuleIssue.scope === "repair" && displayModuleIssue.kind === "strategist_unavailable" ? (
                    <button
                      type="button"
                      data-testid="retry-repair-strategist-banner"
                      className="rounded-full bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-800"
                      onClick={() => void handleRetryRepairPlan()}
                    >
                      {displayModuleIssue.retry_label}
                    </button>
                  ) : null}
                  {displayModuleIssue.scope === "repair" && displayModuleIssue.kind === "partial_proof" ? (
                    <button
                      type="button"
                      data-testid="refresh-repair-proof-banner"
                      className="rounded-full bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-800"
                      onClick={() => void handleRefreshRepairProof()}
                    >
                      Refresh proof
                    </button>
                  ) : null}
                  {displayModuleIssue.scope === "repair" && displayModuleIssue.kind === "repair_approval_failed" ? (
                    <button
                      type="button"
                      data-testid="retry-repair-approval-banner"
                      className="rounded-full bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-800"
                      onClick={() => void handleApproveRepairs()}
                    >
                      {displayModuleIssue.retry_label}
                    </button>
                  ) : null}
                  {displayModuleIssue.scope === "contract" && displayModuleIssue.kind === "contract_draft_blocked" ? (
                    <button
                      type="button"
                      data-testid="retry-report-contract-banner"
                      className="rounded-full bg-stone-900 px-4 py-2 text-sm font-semibold text-white transition hover:bg-stone-800"
                      onClick={() => void handleBuildReportContract("manual")}
                    >
                      {displayModuleIssue.retry_label}
                    </button>
                  ) : null}
                </div>
              </div>
            </div>
          ) : null}

          {currentViewMode === "classic" ? (
            <>
              <SlimModuleStepper
                currentStep={focusedStep}
                resolvedStep={step}
                canFocusStep={canFocusStep}
                onFocusStep={focusStepManually}
              />

              <StepTrustStrip
                label={`${MODULE_META[focusedStep].label} trust strip`}
                summary={buildTrustStripSummary(focusedStep, effectiveSnapshot, effectiveReportContract)}
                items={buildTrustStripItems(focusedStep, effectiveSnapshot, effectiveReportContract)}
              />
            </>
          ) : (
            <>
              <GuidedModuleRail
                currentStep={focusedStep}
                resolvedStep={step}
                canFocusStep={canFocusStep}
                onFocusStep={focusStepManually}
              />
              <GuidedCurrentStepSummary
                step={focusedStep}
                snapshot={effectiveSnapshot}
                moduleIssue={displayModuleIssue}
                reportContract={effectiveReportContract}
              />
            </>
          )}

          {focusedStep === "upload" ? (
                currentViewMode === "classic" ? (
              <UploadStep
                key={`${effectiveSnapshot?.profile?.generated_at ?? "empty"}:${uploadName(effectiveSnapshot) ?? "no-upload"}:${semanticPackName(effectiveSnapshot) ?? "no-semantic-pack"}`}
                profile={effectiveSnapshot?.profile ?? null}
                ingestionPreview={effectiveSnapshot?.ingestion_preview ?? null}
                runState={effectiveSnapshot?.run_state ?? null}
                readinessSummary={effectiveSnapshot?.readiness_summary ?? null}
                moduleIssue={moduleIssue?.scope === "upload" ? moduleIssue : null}
                isBusy={
                  busyState === "bootstrapping" ||
                  busyState === "uploading" ||
                  busyState === "updating_analysis_context"
                }
                uploadName={uploadName(effectiveSnapshot)}
                isActive={step === "upload"}
                preferredDomain={effectiveSnapshot?.session.preferred_domain ?? "auto"}
                selectedSheet={effectiveSnapshot?.session.selected_sheet ?? effectiveSnapshot?.profile?.ingestion_audit?.selected_sheet ?? null}
                supportingSheets={effectiveSnapshot?.session.supporting_sheets ?? []}
                semanticPack={effectiveSnapshot?.semantic_pack ?? null}
                semanticPackName={semanticPackName(effectiveSnapshot)}
                demoDatasets={demoDatasets}
                isLoadingDemo={busyState === "loading_demo"}
                isUploadingSemanticPack={busyState === "uploading_semantic_pack"}
                onFileSelected={handleUpload}
                onSemanticPackSelected={handleSemanticPackUpload}
                onLoadDemo={handleLoadDemo}
                onUpdateAnalysisContext={handleUpdateAnalysisContext}
                onRetryProfile={handleRetryProfile}
                onContinue={() => focusStepManually("repair")}
              />
            ) : (
              <GuidedUploadStep
                key={`${effectiveSnapshot?.profile?.generated_at ?? "empty"}:${uploadName(effectiveSnapshot) ?? "no-upload"}:${semanticPackName(effectiveSnapshot) ?? "no-semantic-pack"}:guided`}
                profile={effectiveSnapshot?.profile ?? null}
                ingestionPreview={effectiveSnapshot?.ingestion_preview ?? null}
                runState={effectiveSnapshot?.run_state ?? null}
                readinessSummary={effectiveSnapshot?.readiness_summary ?? null}
                moduleIssue={moduleIssue?.scope === "upload" ? moduleIssue : null}
                isBusy={
                  busyState === "bootstrapping" ||
                  busyState === "uploading" ||
                  busyState === "updating_analysis_context"
                }
                uploadName={uploadName(effectiveSnapshot)}
                isActive={step === "upload"}
                preferredDomain={effectiveSnapshot?.session.preferred_domain ?? "auto"}
                selectedSheet={effectiveSnapshot?.session.selected_sheet ?? effectiveSnapshot?.profile?.ingestion_audit?.selected_sheet ?? null}
                supportingSheets={effectiveSnapshot?.session.supporting_sheets ?? []}
                semanticPack={effectiveSnapshot?.semantic_pack ?? null}
                semanticPackName={semanticPackName(effectiveSnapshot)}
                demoDatasets={demoDatasets}
                isLoadingDemo={busyState === "loading_demo"}
                isUploadingSemanticPack={busyState === "uploading_semantic_pack"}
                onFileSelected={handleUpload}
                onSemanticPackSelected={handleSemanticPackUpload}
                onLoadDemo={handleLoadDemo}
                onUpdateAnalysisContext={handleUpdateAnalysisContext}
                onRetryProfile={handleRetryProfile}
                onContinue={() => focusStepManually("repair")}
              />
            )
          ) : null}
          {focusedStep === "repair" ? (
            currentViewMode === "classic" ? (
              <RepairStep
                key={`${effectiveSnapshot?.repair_plan?.generated_at ?? "repair-plan"}:${effectiveSnapshot?.cleaned_dataset?.version_id ?? "no-working-layer"}:${effectiveSnapshot?.repair_execution_receipt?.generated_at ?? "no-receipt"}:${classicRepairPage ?? "auto"}`}
                repairPlan={effectiveSnapshot?.repair_plan ?? null}
                cleanedDataset={effectiveSnapshot?.cleaned_dataset ?? null}
                repairExecutionReceipt={effectiveSnapshot?.repair_execution_receipt ?? null}
                workingLayerSummary={effectiveSnapshot?.working_layer_summary ?? null}
                workingLayerPreview={workingLayerPreview ?? effectiveSnapshot?.working_layer_preview ?? null}
                repairSummary={effectiveSnapshot?.repair_summary ?? null}
                residualRiskSummary={effectiveSnapshot?.residual_risk_summary ?? null}
                modelingReadiness={effectiveSnapshot?.modeling_readiness ?? null}
                moduleIssue={moduleIssue?.scope === "repair" ? moduleIssue : null}
                repairDecisions={repairDecisions}
                isBusy={
                  busyState === "approving_repairs" ||
                  busyState === "loading_working_layer_preview" ||
                  busyState === "downloading_working_layer"
                }
                isActive={step === "repair" || holdRepairFocus}
                preferredPage={classicRepairPage}
                onSetRepairDecision={setRepairDecision}
                onApprove={handleApproveRepairs}
                onLoadWorkingLayerPreview={handleLoadWorkingLayerPreview}
                  onDownloadWorkingLayer={handleDownloadWorkingLayer}
                  onRetryRepairPlan={handleRetryRepairPlan}
                  onRefreshProof={handleRefreshRepairProof}
                  canContinueToContract={canContinueToContract}
                  onContinue={handleContinueToContract}
                  onOpenProofExplorer={handleOpenClassicProofExplorer}
                />
            ) : (
              <GuidedRepairStep
                key={`${effectiveSnapshot?.repair_plan?.generated_at ?? "repair-plan"}:${effectiveSnapshot?.cleaned_dataset?.version_id ?? "no-working-layer"}:${effectiveSnapshot?.repair_execution_receipt?.generated_at ?? "no-receipt"}:guided`}
                repairPlan={effectiveSnapshot?.repair_plan ?? null}
                cleanedDataset={effectiveSnapshot?.cleaned_dataset ?? null}
                repairExecutionReceipt={effectiveSnapshot?.repair_execution_receipt ?? null}
                workingLayerSummary={effectiveSnapshot?.working_layer_summary ?? null}
                workingLayerPreview={workingLayerPreview ?? effectiveSnapshot?.working_layer_preview ?? null}
                repairSummary={effectiveSnapshot?.repair_summary ?? null}
                residualRiskSummary={effectiveSnapshot?.residual_risk_summary ?? null}
                modelingReadiness={effectiveSnapshot?.modeling_readiness ?? null}
                moduleIssue={moduleIssue?.scope === "repair" ? moduleIssue : null}
                repairDecisions={repairDecisions}
                isBusy={
                  busyState === "approving_repairs" ||
                  busyState === "loading_working_layer_preview" ||
                  busyState === "downloading_working_layer"
                }
                isActive={step === "repair" || holdRepairFocus}
                onSetRepairDecision={setRepairDecision}
                onApprove={handleApproveRepairs}
                onLoadWorkingLayerPreview={handleLoadWorkingLayerPreview}
                  onDownloadWorkingLayer={handleDownloadWorkingLayer}
                  onRetryRepairPlan={handleRetryRepairPlan}
                  onRefreshProof={handleRefreshRepairProof}
                  canContinueToContract={canContinueToContract}
                  onContinue={handleContinueToContract}
                  onOpenProofExplorer={handleOpenClassicProofExplorer}
                />
            )
          ) : null}
          {focusedStep === "contract" ? (
            currentViewMode === "classic" ? (
              <IntentStep
                semanticModel={effectiveSnapshot?.semantic_model ?? null}
                reportIntent={effectiveSnapshot?.report_intent ?? null}
                reportStoryboard={contractUiStoryboard}
                reportContract={effectiveReportContract}
                moduleIssue={displayModuleIssue?.scope === "contract" ? displayModuleIssue : null}
                prompt={intentPrompt}
                isQuestionStale={isQuestionStale}
                isBuildingSemanticModel={busyState === "building_semantic_model"}
                isBuildingReportContract={busyState === "building_report_contract"}
                isConfirmingReportContract={busyState === "confirming_report_contract"}
                reportContractPollMessage={reportContractPollMessage}
                isActive={step === "contract"}
                onPromptChange={setIntentPrompt}
                onRegenerateDraft={handleBuildReportContract}
                onRegenerateSuggestions={handleGenerateReportSuggestions}
                onConfirmContract={handleConfirmReportContract}
                onContinue={() => focusStepManually("report")}
              />
            ) : (
              <GuidedIntentStep
                key={`${effectiveSnapshot?.report_storyboard?.generated_at ?? effectiveSnapshot?.report_contract?.generated_at ?? "contract"}:guided`}
                semanticModel={effectiveSnapshot?.semantic_model ?? null}
                reportIntent={effectiveSnapshot?.report_intent ?? null}
                reportStoryboard={contractUiStoryboard}
                reportContract={effectiveReportContract}
                moduleIssue={displayModuleIssue?.scope === "contract" ? displayModuleIssue : null}
                prompt={intentPrompt}
                isQuestionStale={isQuestionStale}
                isBuildingSemanticModel={busyState === "building_semantic_model"}
                isBuildingReportContract={busyState === "building_report_contract"}
                isConfirmingReportContract={busyState === "confirming_report_contract"}
                reportContractPollMessage={reportContractPollMessage}
                isActive={step === "contract"}
                onPromptChange={setIntentPrompt}
                onRegenerateDraft={handleBuildReportContract}
                onRegenerateSuggestions={handleGenerateReportSuggestions}
                onConfirmContract={handleConfirmReportContract}
                onContinue={() => focusStepManually("report")}
              />
            )
          ) : null}
            {focusedStep === "report" ? (
              currentViewMode === "classic" ? (
                <ReportStep
                  key={`${effectiveSnapshot?.rendered_report?.revision_count ?? 0}:${effectiveSnapshot?.report_generation_run?.started_at ?? "no-run"}:${classicReportView ?? "report"}:classic`}
                  snapshot={effectiveSnapshot}
                  isBusy={
                    busyState === "generating_report" ||
                    busyState === "adjusting_report" ||
                    busyState === "refining_report" ||
                    busyState === "rerunning_report_qc" ||
                    busyState === "exporting_html" ||
                    busyState === "exporting_pdf" ||
                    busyState === "running_evaluation"
                  }
                  busyState={busyState}
                  isActive={step === "report"}
                  preferredView={classicReportView}
                  moduleIssue={displayModuleIssue?.scope === "report" ? displayModuleIssue : null}
                  reportGenerationMessage={reportGenerationPollMessage}
                  reportGenerationMonitor={reportGenerationMonitor}
                  onGenerateReport={handleGenerateReport}
                  onRefineReport={handleRefineReport}
                  onUpdateStoryboard={handleUpdateReportStoryboard}
                  onExportHtml={handleExportHtml}
                  onExportPdf={handleExportPdf}
                  onRunEvaluation={handleRunEvaluation}
                  onRerunReportQc={handleRerunReportQc}
                  followUpStarterPrompts={followUpStarterPrompts}
                  isFollowUpBusy={
                    busyState === "asking_report_follow_up"
                    || busyState === "adjusting_report"
                    || busyState === "refining_report"
                  }
                  onSubmitReportFollowUp={handleSubmitReportFollowUp}
                  onApplyReportFollowUpChange={handleApplyReportFollowUpChange}
                  onPromoteFollowUpToRevision={handlePromoteFollowUpToRevision}
                  onPromoteFollowUpToNewSection={handlePromoteFollowUpToNewSection}
                  onPromoteFollowUpToNewQuestion={handlePromoteFollowUpToNewQuestion}
                  onOpenClassicAdjustments={handleOpenClassicAdjustments}
                  pendingFollowUpSectionPrompt={pendingFollowUpSectionPrompt}
                  onConsumePendingFollowUpSection={() => setPendingFollowUpSectionPrompt(null)}
                />
              ) : (
                <GuidedReportStep
                  key={`${effectiveSnapshot?.rendered_report?.revision_count ?? 0}:${effectiveSnapshot?.report_generation_run?.started_at ?? "no-run"}:guided`}
                  snapshot={effectiveSnapshot}
                  isBusy={
                    busyState === "generating_report" ||
                    busyState === "adjusting_report" ||
                    busyState === "refining_report" ||
                    busyState === "rerunning_report_qc" ||
                    busyState === "exporting_html" ||
                    busyState === "exporting_pdf" ||
                    busyState === "running_evaluation"
                  }
                  busyState={busyState}
                  isActive={step === "report"}
                  moduleIssue={displayModuleIssue?.scope === "report" ? displayModuleIssue : null}
                  reportGenerationMessage={reportGenerationPollMessage}
                  reportGenerationMonitor={reportGenerationMonitor}
                  onGenerateReport={handleGenerateReport}
                  onRefineReport={handleRefineReport}
                  onUpdateStoryboard={handleUpdateReportStoryboard}
                  onExportHtml={handleExportHtml}
                  onExportPdf={handleExportPdf}
                  onRunEvaluation={handleRunEvaluation}
                  onRerunReportQc={handleRerunReportQc}
                  followUpStarterPrompts={followUpStarterPrompts}
                  isFollowUpBusy={
                    busyState === "asking_report_follow_up"
                    || busyState === "adjusting_report"
                    || busyState === "refining_report"
                  }
                  onSubmitReportFollowUp={handleSubmitReportFollowUp}
                  onApplyReportFollowUpChange={handleApplyReportFollowUpChange}
                  onPromoteFollowUpToRevision={handlePromoteFollowUpToRevision}
                  onPromoteFollowUpToNewSection={handlePromoteFollowUpToNewSection}
                  onPromoteFollowUpToNewQuestion={handlePromoteFollowUpToNewQuestion}
                  onOpenClassicAdjustments={handleOpenClassicAdjustments}
                  pendingFollowUpSectionPrompt={pendingFollowUpSectionPrompt}
                  onConsumePendingFollowUpSection={() => setPendingFollowUpSectionPrompt(null)}
                />
              )
            ) : null}
        </div>
      </div>
      <ReferenceDrawer
        open={referenceOpen}
        onClose={() => setReferenceOpen(false)}
        src={`${referenceHref}&embedded=1`}
        workflowHref={workflowHref}
      />
    </main>
  );
}

function BadgeForStage({ currentStage }: { currentStage: string }) {
  return (
    <span className="pointer-events-none rounded-full border border-line bg-white/75 px-4 py-2 text-sm font-semibold text-stone-700">
      Stage: {humanizeToken(currentStage)}
    </span>
  );
}

function SessionHeader({
  appViewMode,
  datasetName,
  currentStage,
  moduleMeta,
  title,
  subtitle,
  chips,
  referenceHref,
  onOpenReference,
  onViewModeChange,
}: {
  appViewMode: AppViewMode;
  datasetName: string;
  currentStage: string;
  moduleMeta: { label: string; eyebrow: string };
  title: string;
  subtitle: string;
  chips: ShellChip[];
  referenceHref: string;
  onOpenReference: () => void;
  onViewModeChange: (value: AppViewMode) => void;
}) {
  return (
    <section className="rounded-[28px] border border-line bg-white/80 px-5 py-5 shadow-[0_18px_40px_rgba(15,23,42,0.06)]">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <p className="text-xs font-semibold uppercase tracking-[0.18em] text-muted">
            {moduleMeta.eyebrow} · {moduleMeta.label}
          </p>
          <div className="flex flex-wrap items-center gap-2 text-sm text-muted">
            <span className="rounded-full border border-line bg-surface px-3 py-1 font-medium text-foreground">
              {datasetName}
            </span>
          </div>
          <h1 className="text-[2rem] font-semibold tracking-[-0.03em] text-foreground lg:text-[2.35rem]">{title}</h1>
          <p className="max-w-4xl text-sm leading-6 text-muted">{subtitle}</p>
        </div>
        <div className="flex flex-col gap-3 lg:max-w-[640px] lg:items-end">
          <div className="flex flex-wrap items-center gap-2 lg:justify-end">
            <div className="relative z-20 shrink-0">
              <ViewModeToggle value={appViewMode} onChange={onViewModeChange} />
            </div>
            <button
              type="button"
              data-testid="open-reference-drawer"
              onClick={onOpenReference}
              className="rounded-full border border-stone-300 bg-white px-4 py-2 text-sm font-semibold text-stone-700 transition hover:border-stone-400"
            >
              Reference
            </button>
            <Link
              href={referenceHref}
              data-testid="open-reference-page"
              className="rounded-full border border-line bg-surface px-4 py-2 text-sm font-semibold text-stone-700 transition hover:border-line-strong"
            >
              Full reference
            </Link>
          </div>
          <div className="flex flex-wrap items-center gap-2 lg:justify-end">
            <BadgeForStage currentStage={currentStage} />
            {chips.map((chip) => (
              <StatusChip key={chip.label} label={chip.label} tone={chip.tone} />
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

function LaunchRuntimeBanner({ runtime }: { runtime: AiRuntimeMetadata | null }) {
  const rows = buildLaunchRuntimeRows(runtime);
  if (!runtime || (rows.length === 0 && !runtime.launcher_selection)) {
    return null;
  }

  const requestedPreset = runtime.launcher_selection ? humanizeToken(runtime.launcher_selection) : "Manual launch";
  return (
    <section
      className="rounded-[24px] border border-line bg-white/78 p-4 shadow-[0_12px_28px_rgba(15,23,42,0.05)]"
      data-testid="launch-runtime-banner"
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2 xl:flex-row xl:items-center xl:justify-between">
          <div className="space-y-1">
            <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">Launch runtime</p>
            <p className="text-sm font-semibold text-foreground">Requested preset: {requestedPreset}</p>
            <p className="text-sm leading-6 text-muted">
              Effective providers are locked for this launch. OpenAI-selected modules only switch to Ollama when that fallback was confirmed before startup.
            </p>
          </div>
          {runtime.selection_source ? (
            <span className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-stone-700">
              Source: {humanizeToken(runtime.selection_source)}
            </span>
          ) : null}
        </div>
        {rows.length > 0 ? (
          <div className="grid gap-3 xl:grid-cols-3">
            {rows.map((row) => (
              <div key={row.moduleKey} className="rounded-[18px] border border-line bg-white/85 px-4 py-3">
                <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">{row.label}</p>
                <p className="mt-2 text-sm text-stone-700">
                  <span className="font-semibold text-foreground">Requested:</span> {row.requested}
                </p>
                <p className="mt-1 text-sm text-stone-700">
                  <span className="font-semibold text-foreground">Effective:</span> {row.effective}
                </p>
                {row.fallbackConfirmed ? (
                  <p className="mt-2 text-xs font-semibold uppercase tracking-[0.14em] text-accent">
                    Fallback confirmed for this launch
                  </p>
                ) : null}
                {row.fallbackReason ? <p className="mt-2 text-xs leading-5 text-stone-700">{row.fallbackReason}</p> : null}
              </div>
            ))}
          </div>
        ) : null}
      </div>
    </section>
  );
}

function SlimModuleStepper({
  currentStep,
  resolvedStep,
  canFocusStep,
  onFocusStep,
}: {
  currentStep: WorkflowStep;
  resolvedStep: WorkflowStep;
  canFocusStep: (step: WorkflowStep) => boolean;
  onFocusStep: (step: WorkflowStep) => void;
}) {
  return (
    <section className="rounded-[24px] border border-line bg-white/75 p-3">
      <div className="grid gap-2 md:grid-cols-4">
        {MODULE_ORDER.map((moduleId, index) => {
          const meta = MODULE_META[moduleId];
          const unlocked = canFocusStep(moduleId);
          const active = currentStep === moduleId;
          const completed = MODULE_ORDER.indexOf(resolvedStep) > index;

          return (
            <button
              key={moduleId}
              type="button"
              disabled={!unlocked}
              onClick={() => onFocusStep(moduleId)}
              className={`rounded-[18px] border px-4 py-3 text-left transition ${
                active
                  ? "border-accent bg-accent-soft/55 text-foreground shadow-[0_10px_24px_rgba(30,106,100,0.10)]"
                  : completed
                    ? "border-line-strong bg-white/85 text-foreground"
                    : "border-line bg-white/70 text-foreground"
              } ${!unlocked ? "cursor-not-allowed opacity-55" : "hover:border-line-strong"}`}
            >
              <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">{meta.eyebrow}</p>
              <div className="mt-1 flex items-center justify-between gap-3">
                <p className="text-sm font-semibold">
                  {meta.eyebrow} {meta.label}
                </p>
                <span className="text-xs text-muted">{completed ? "Done" : active ? "Open" : unlocked ? "Ready" : "Locked"}</span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}

function StepTrustStrip({ label, summary, items }: { label: string; summary: string; items: string[] }) {
  return (
    <section className="rounded-[22px] border border-line bg-white/70 px-4 py-3">
      <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div className="space-y-1">
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">{label}</p>
          <p className="text-sm leading-6 text-muted">{summary}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {items.map((item) => (
            <span key={item} className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-stone-700">
              {item}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}

function GuidedModuleRail({
  currentStep,
  resolvedStep,
  canFocusStep,
  onFocusStep,
}: {
  currentStep: WorkflowStep;
  resolvedStep: WorkflowStep;
  canFocusStep: (step: WorkflowStep) => boolean;
  onFocusStep: (step: WorkflowStep) => void;
}) {
  return (
    <section className="rounded-[24px] border border-line bg-white/75 p-3">
      <div className="grid gap-2 md:grid-cols-4">
        {MODULE_ORDER.map((moduleId, index) => {
          const meta = MODULE_META[moduleId];
          const unlocked = canFocusStep(moduleId);
          const active = currentStep === moduleId;
          const completed = MODULE_ORDER.indexOf(resolvedStep) > index;
          return (
            <button
              key={moduleId}
              type="button"
              disabled={!unlocked}
              onClick={() => onFocusStep(moduleId)}
              className={`rounded-[18px] border px-4 py-3 text-left transition ${
                active
                  ? "border-accent bg-accent-soft/55 text-foreground shadow-[0_10px_24px_rgba(30,106,100,0.10)]"
                  : "border-line bg-white/80 text-foreground hover:border-line-strong"
              } ${!unlocked ? "cursor-not-allowed opacity-55" : ""}`}
              data-testid={`guided-rail-${moduleId}`}
            >
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">{meta.eyebrow}</p>
                  <p className="mt-1 text-sm font-semibold">{meta.label}</p>
                </div>
                <span className="text-xs text-muted">{completed ? "Done" : active ? "Now" : unlocked ? "Ready" : "Locked"}</span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}

function GuidedCurrentStepSummary({
  step,
  snapshot,
  moduleIssue,
  reportContract,
}: {
  step: WorkflowStep;
  snapshot: SessionSnapshot | null;
  moduleIssue: ModuleIssue | null;
  reportContract: SessionSnapshot["report_contract"] | null;
}) {
  const items =
    step === "upload"
      ? [
          snapshot?.profile ? `Selected sheet: ${snapshot.profile.ingestion_audit?.selected_sheet ?? "Pending"}` : "Choose a dataset to begin profiling.",
          snapshot?.profile ? `Readiness: ${humanizeToken(snapshot.profile.readiness_decision?.status ?? "needs_review")}` : "No dataset profile is available yet.",
        ]
      : step === "repair"
        ? [
            snapshot?.repair_plan ? `${snapshot.repair_plan.actions?.length ?? 0} repair actions are in scope.` : "Repair strategy is pending.",
            snapshot?.modeling_readiness ? `Readiness: ${humanizeToken(snapshot.modeling_readiness.status)}` : "Working-layer readiness is not available yet.",
          ]
        : step === "contract"
          ? [
              reportContract?.raw_prompt ? `Current question: ${reportContract.raw_prompt}` : "Choose or write the operator question.",
              reportContract?.status ? `Draft status: ${humanizeToken(reportContract.status)}` : "Storyboard draft has not started yet.",
            ]
          : [
              snapshot?.rendered_report ? `Report title: ${snapshot.rendered_report.title_text}` : "Generate the report after Module 3 confirmation.",
              snapshot?.report_quality_check?.verdict ? `QC: ${humanizeToken(snapshot.report_quality_check.verdict)}` : "QC verdict will appear after generation.",
            ];

  return (
    <section className="rounded-[24px] border border-line bg-white/75 p-4" data-testid="guided-current-step-summary">
      <div className="flex flex-col gap-3 xl:flex-row xl:items-center xl:justify-between">
        <div className="space-y-1">
          <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">Current step</p>
          <p className="text-sm font-semibold text-foreground">{MODULE_META[step].description}</p>
          {moduleIssue ? <p className="text-sm leading-6 text-warning">{moduleIssue.message}</p> : null}
        </div>
        <div className="flex flex-wrap gap-2">
          {items.map((item) => (
            <span key={item} className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-stone-700">
              {item}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}

function StatusChip({ label, tone = "neutral" }: { label: string; tone?: ShellTone }) {
  const toneClass =
    tone === "accent"
      ? "border-accent/20 bg-accent-soft/55 text-accent"
      : tone === "warning"
        ? "border-warning/30 bg-warning-soft/45 text-stone-900"
        : "border-line bg-white text-stone-700";
  return <span className={`pointer-events-none rounded-full border px-3 py-1.5 text-sm font-medium ${toneClass}`}>{label}</span>;
}

function shellHeaderTitle(step: WorkflowStep, snapshot: SessionSnapshot | null): string {
  if (step === "upload") {
    return snapshot?.profile ? "Review the dataset before repair" : "Start with the dataset";
  }
  if (step === "repair") {
    return snapshot?.repair_execution_receipt ? "Inspect the working layer before modeling" : "Build the working layer";
  }
  if (step === "contract") {
    return snapshot?.report_contract
      ? snapshot.report_contract.status === "confirmed"
        ? "Review the confirmed report contract"
        : "Review the drafted report contract"
      : snapshot?.semantic_model
        ? "Draft the report contract"
        : "Prepare the report contract";
  }
  return snapshot?.rendered_report ? "Review the report and its evidence" : "Generate the report safely";
}

function shellHeaderSubtitle(step: WorkflowStep, snapshot: SessionSnapshot | null): string {
  if (step === "upload") {
    return "Confirm the lens, sheet, grain, and repair readiness before any working-layer changes are proposed.";
  }
  if (step === "repair") {
    return snapshot?.repair_execution_receipt
      ? "Review grouped changes, inspect changed rows, and download the cleaned CSV Module 3 will inherit."
      : "Resolve review-required repairs, then build the cleaned dataset that becomes the working layer.";
  }
  if (step === "contract") {
    return snapshot?.report_contract
      ? snapshot.report_contract.status === "confirmed"
        ? "The confirmed contract now gates Module 4. Review the scope before the report planner runs."
        : "The draft contract is ready for review and confirmation before Module 4 can run."
      : "Turn the cleaned working layer into a validated report contract before planning begins.";
  }
  return "Generate, refine, export, and evaluate a renderer-owned report while keeping the deterministic boundary explicit.";
}

function buildShellHeaderChips(
  step: WorkflowStep,
  snapshot: SessionSnapshot | null,
  reportContract: SessionSnapshot["report_contract"] | null,
): ShellChip[] {
  if (step === "upload") {
    return [
      {
        label: `Lens: ${humanizeToken(snapshot?.session.preferred_domain ?? "auto")}`,
      },
      {
        label: snapshot?.session.semantic_pack_available ? "Semantic workbook attached" : "Semantic workbook optional",
        tone: snapshot?.session.semantic_pack_available ? "accent" : "neutral",
      },
      {
        label: `Repair readiness: ${humanizeToken(snapshot?.profile?.readiness_decision?.status ?? "pending")}`,
        tone: snapshot?.profile?.readiness_decision?.status === "ready" ? "accent" : "warning",
      },
    ];
  }
  if (step === "repair") {
    return [
      {
        label: snapshot?.repair_execution_receipt ? "Working layer created" : "Build pending",
        tone: snapshot?.repair_execution_receipt ? "accent" : "warning",
      },
      {
        label: `${snapshot?.repair_execution_receipt?.deferred_action_ids?.length ?? 0} deferred`,
        tone: (snapshot?.repair_execution_receipt?.deferred_action_ids?.length ?? 0) > 0 ? "warning" : "neutral",
      },
      {
        label: `Readiness: ${humanizeToken(snapshot?.modeling_readiness?.status ?? "pending")}`,
        tone: snapshot?.modeling_readiness?.status?.startsWith("ready") ? "accent" : "warning",
      },
    ];
  }
  if (step === "contract") {
    const contractReady = reportContract?.status === "confirmed";
    return [
      {
        label: snapshot?.working_layer_summary ? "Working layer ready" : "Working layer pending",
        tone: snapshot?.working_layer_summary ? "accent" : "warning",
      },
      {
        label: contractReady ? "Report contract confirmed" : reportContract ? "Report contract drafted" : "Report contract drafting",
        tone: contractReady ? "accent" : reportContract ? "neutral" : "warning",
      },
      {
        label: reportContract?.audience ? `Audience: ${humanizeToken(reportContract.audience)}` : "Audience pending",
      },
      {
        label: reportContract?.analysis_type ? `Analysis: ${humanizeToken(reportContract.analysis_type)}` : "Analysis pending",
      },
    ];
  }
  return [
    {
      label:
        snapshot?.rendered_report
          ? "Report generated"
          : reportContract?.status === "confirmed"
            ? "Contract locked"
            : "Report pending",
      tone:
        snapshot?.rendered_report
          ? "accent"
          : reportContract?.status === "confirmed"
            ? "accent"
            : "warning",
    },
    {
      label: `${snapshot?.rendered_report?.export_artifacts?.length ?? 0} export artifact${
        (snapshot?.rendered_report?.export_artifacts?.length ?? 0) === 1 ? "" : "s"
      }`,
    },
  ];
}

function buildTrustStripSummary(
  step: WorkflowStep,
  snapshot: SessionSnapshot | null,
  reportContract: SessionSnapshot["report_contract"] | null,
): string {
  if (step === "upload") {
    return "The raw upload stays untouched. This step confirms what the dataset is, and an optional semantic workbook can add governed business meaning without replacing the dataset.";
  }
  if (step === "repair") {
    return "Module 2 decides what changes are applied now, what is deferred, and whether the resulting working layer is safe enough to pass into Module 3.";
  }
  if (step === "contract") {
    return reportContract
      ? reportContract.status === "confirmed"
        ? "The confirmed contract now defines the report outcome, audience, and scope that Module 4 will execute."
        : "The draft contract is editable. Tighten the question, fields, and archetype before unlocking Module 4."
      : "This step should define the report outcome clearly enough that Module 4 can generate it without re-inferring intent.";
  }
  return reportContract
    ? reportContract.status === "confirmed"
      ? "The report layer should remain renderer-owned, evidence-backed, and bounded by deterministic computation."
      : "Report generation stays locked until the contract is confirmed."
    : "Report generation stays locked until the report contract is confirmed.";
}

function buildTrustStripItems(
  step: WorkflowStep,
  snapshot: SessionSnapshot | null,
  reportContract: SessionSnapshot["report_contract"] | null,
): string[] {
  if (step === "upload") {
    return [
      `Extract: ${humanizeToken(snapshot?.profile?.extract_family ?? "pending")}`,
      `Row meaning: ${snapshot?.profile?.row_meaning ?? "pending"}`,
      `Selected sheet: ${snapshot?.session.selected_sheet ?? snapshot?.profile?.ingestion_audit?.selected_sheet ?? "pending"}`,
      `Support sheets: ${(snapshot?.session.supporting_sheets ?? []).length || 0}`,
      `Semantic workbook: ${semanticPackName(snapshot) ?? "none"}`,
    ];
  }
  if (step === "repair") {
    return [
      `Protected fields: ${
        snapshot?.working_layer_summary?.protected_fields?.length ??
        snapshot?.profile?.protected_fields?.length ??
        0
      }`,
      `Restricted fields: ${snapshot?.working_layer_summary?.restricted_fields?.length ?? 0}`,
      `Changed sample rows: ${snapshot?.working_layer_preview?.changed_row_count ?? 0}`,
      `Residual items: ${snapshot?.residual_risk_summary?.items?.length ?? 0}`,
    ];
  }
  if (step === "contract") {
    return [
      `Working layer: ${snapshot?.working_layer_summary ? "ready" : "pending"}`,
      `Report contract: ${reportContract ? humanizeToken(reportContract.status) : "pending"}`,
      `Model-safe fields: ${snapshot?.working_layer_summary?.modeling_safe_fields?.length ?? 0}`,
      `Readiness: ${humanizeToken(snapshot?.modeling_readiness?.status ?? "pending")}`,
    ];
  }
  return [
    `Deterministic boundary: ${snapshot?.methodology?.deterministic_boundary?.length ?? 0} note${
      (snapshot?.methodology?.deterministic_boundary?.length ?? 0) === 1 ? "" : "s"
    }`,
    `Export state: ${snapshot?.rendered_report?.export_artifacts?.length ?? 0} artifact${
      (snapshot?.rendered_report?.export_artifacts?.length ?? 0) === 1 ? "" : "s"
    }`,
    `Evaluation state: ${snapshot?.evaluation_results?.outcomes?.length ?? 0} outcome${
      (snapshot?.evaluation_results?.outcomes?.length ?? 0) === 1 ? "" : "s"
    }`,
    `Report blocks: ${snapshot?.rendered_report?.blocks?.length ?? 0}`,
  ];
}

function humanizeToken(value: string | null | undefined): string {
  if (!value) {
    return "pending";
  }
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}
