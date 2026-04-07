"use client";

import type { ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { flexRender, getCoreRowModel, type ColumnDef, useReactTable } from "@tanstack/react-table";
import {
  AlertTriangle,
  BarChart3,
  Eye,
  FileDown,
  FileText,
  RefreshCcw,
  Scale,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  TableProperties,
} from "lucide-react";

import { formatFileSize, sentenceCase } from "@/lib/format";
import type {
  ComputedReportData,
  ModuleIssue,
  ReportGenerationMonitor,
  RefinementScope,
  SessionSnapshot,
  StoryboardBlock,
} from "@/lib/types";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";
import { ReportVisualSurface } from "./report-visual-surface";
import { ReportFollowUpPanel } from "./report-follow-up-panel";

type RecordRow = Record<string, unknown>;
type ReportView = "report" | "adjust" | "ask" | "trust";
type ReportMode = "executive" | "operational" | "analyst";
type StoryboardAggregation = NonNullable<StoryboardBlock["preferred_aggregation"]>;
type RecommendedVisual = StoryboardBlock["recommended_visual"];
type ReportPlanLike = NonNullable<SessionSnapshot["report_plan"]> & {
  primary_metric_kind?: string | null;
  primary_metric_id?: string | null;
  primary_formula_hint?: string | null;
  primary_metric_unit?: string | null;
};
type ModeProfile = {
  title: string;
  description: string;
  emphasis: string;
  summaryLabel: string;
  sectionLabel: string;
  metricLimit: number;
};
type ComputedMetricLike = {
  name?: string;
  metric_key?: string | null;
  semantic_group?: string | null;
  value: unknown;
  unit?: string | null;
  context?: string | null;
  formula?: string | null;
  formula_kind?: string | null;
  metric_kind?: string | null;
  metric_id?: string | null;
  valid_row_count?: number | null;
  excluded_row_count?: number | null;
  source_fields?: string[] | null;
  aggregation?: string | null;
  aggregation_reason?: string | null;
  semantic_validity?: string | null;
  selection_confidence?: number | null;
};

const VISUAL_OPTIONS: RecommendedVisual[] = [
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
];
const AGGREGATION_OPTIONS: StoryboardAggregation[] = ["count", "sum", "average", "median", "share"];
const MODE_PROFILES: Record<ReportMode, ModeProfile> = {
  executive: {
    title: "Executive lens",
    description: "Lead with the decision thesis, the few takeaways that matter most, and the actions that should change behavior now.",
    emphasis: "Decision-grade, concise, and focused on what matters at the top of the org.",
    summaryLabel: "Executive summary",
    sectionLabel: "Decision sequence",
    metricLimit: 4,
  },
  operational: {
    title: "Operational lens",
    description: "Surface process friction, bottlenecks, service impacts, and the next intervention the team should make.",
    emphasis: "More process detail and near-term actionability than the executive view.",
    summaryLabel: "Operational readout",
    sectionLabel: "Operational sequence",
    metricLimit: 5,
  },
  analyst: {
    title: "Analyst lens",
    description: "Keep the evidence dense, show driver hypotheses, caveats, and the next analytical questions the data raises.",
    emphasis: "Higher evidence density and more diagnostic context than the other modes.",
    summaryLabel: "Analyst readout",
    sectionLabel: "Evidence sequence",
    metricLimit: 6,
  },
};

function metricIdentity(metric: ComputedMetricLike, index: number) {
  return metric.metric_key ?? metric.semantic_group ?? metric.metric_id ?? `${metric.name ?? "metric"}-${index}`;
}

function dedupeHeroMetrics(metrics: ComputedMetricLike[], limit: number) {
  const seen = new Set<string>();
  const deduped: ComputedMetricLike[] = [];
  metrics.forEach((metric, index) => {
    const key = metricIdentity(metric, index);
    if (seen.has(key)) {
      return;
    }
    seen.add(key);
    deduped.push(metric);
  });
  return deduped.slice(0, limit);
}

function buildModeSummaryItems(reportBrief: SessionSnapshot["report_brief"] | null, reportMode: ReportMode) {
  const sections = reportBrief?.sections ?? [];
  if (sections.length === 0) {
    return [];
  }

  if (reportMode === "executive") {
    return Array.from(
      new Set([
        ...(reportBrief?.executive_thesis ? [reportBrief.executive_thesis] : []),
        ...(reportBrief?.audience_summary ? [reportBrief.audience_summary] : []),
        ...(reportBrief?.executive_summary ?? []),
      ]),
    ).slice(0, 4);
  }

  const prioritizedSections = sections
    .filter((section) => section.audience_fit === reportMode)
    .sort((left, right) => (right.relevance_score ?? 0) - (left.relevance_score ?? 0));
  const sourceSections = prioritizedSections.length > 0 ? prioritizedSections : sections;
  const narrativeItems = sourceSections.flatMap((section) => [
    section.narrative_goal,
    section.relevance_reason ? `Why it matters: ${section.relevance_reason}` : null,
    section.question_answered ? `Answers: ${section.question_answered}` : null,
    section.visual_strategy ? `Visual strategy: ${section.visual_strategy}` : null,
    ...(section.insight_claims ?? []),
  ]);

  return Array.from(new Set(narrativeItems.filter((item): item is string => Boolean(item)))).slice(0, 4);
}

function dedupeVisualKinds(kinds: Array<string | null | undefined>, current?: string | null) {
  const normalizedCurrent = String(current ?? "").trim();
  const ordered: string[] = [];
  kinds.forEach((kind) => {
    const normalized = String(kind ?? "").trim();
    if (!normalized || normalized === normalizedCurrent || ordered.includes(normalized)) {
      return;
    }
    ordered.push(normalized);
  });
  return ordered;
}

function buildDraftStoryboardBlock(prompt: string, blocks: StoryboardBlock[]): StoryboardBlock {
  const seed = blocks[blocks.length - 1] ?? blocks[0] ?? null;
  const nextOrdinal = blocks.length + 1;
  const normalizedPrompt = prompt.replace(/\s+/g, " ").trim();
  const compactTitle = normalizedPrompt
    .replace(/^promote to new section[:\s-]*/i, "")
    .replace(/^add (?:a|another|new)\s+section[:\s-]*/i, "")
    .trim();
  const title = compactTitle ? sentenceCase(compactTitle.slice(0, 72)) : `Follow-up section ${nextOrdinal}`;
  return {
    block_id: `follow-up-section-${Date.now()}-${nextOrdinal}`,
    title,
    question_answered: normalizedPrompt || `What should Section ${nextOrdinal} answer?`,
    metric_kind: seed?.metric_kind ?? "raw",
    metric_id: seed?.metric_id ?? null,
    formula_hint: seed?.formula_hint ?? null,
    unit: seed?.unit ?? null,
    primary_measure: seed?.primary_measure ?? "record_count",
    comparison_measure: seed?.comparison_measure ?? null,
    preferred_aggregation: seed?.preferred_aggregation ?? undefined,
    grouping_dimension: seed?.grouping_dimension ?? null,
    time_field: seed?.time_field ?? null,
    breakout_dimension: seed?.breakout_dimension ?? null,
    top_n: seed?.top_n ?? 5,
    filters: [],
    recommended_visual: seed?.recommended_visual ?? "bar_chart",
    visual_candidates: seed?.visual_candidates ?? [],
    curated_validated_visuals: seed?.curated_validated_visuals ?? [],
    advanced_validated_visuals: seed?.advanced_validated_visuals ?? [],
    selection_reason: `Seeded from Ask / Explore: ${normalizedPrompt || `new section ${nextOrdinal}`}`,
    visual_validation_notes: ["Review the metric, grouping, and visual before applying this drafted section."],
    status: "draft",
  };
}

export interface ReportStepProps {
  snapshot?: SessionSnapshot | null;
  isBusy: boolean;
  busyState: string | null;
  isActive: boolean;
  preferredView?: ReportView;
  moduleIssue?: ModuleIssue | null;
  reportGenerationMessage?: string | null;
  reportGenerationMonitor?: ReportGenerationMonitor | null;
  onGenerateReport: (payload?: { report_mode?: ReportMode }) => Promise<void>;
  onRefineReport: (instruction: string, scope: RefinementScope) => Promise<void>;
  onUpdateStoryboard: (payload: { story_title?: string; subtitle?: string | null; report_mode?: ReportMode; blocks?: StoryboardBlock[] }) => Promise<void>;
  onExportHtml: () => Promise<void>;
  onExportPdf: () => Promise<void>;
  onRunEvaluation: () => Promise<void>;
  onRerunReportQc: () => Promise<void>;
  followUpStarterPrompts?: string[];
  isFollowUpBusy?: boolean;
  onSubmitReportFollowUp?: (question: string) => Promise<void>;
  onApplyReportFollowUpChange?: (turnId: string, choiceId?: string) => Promise<void>;
  onPromoteFollowUpToRevision?: (prompt: string) => Promise<void>;
  onPromoteFollowUpToNewSection?: (prompt: string) => void;
  onPromoteFollowUpToNewQuestion?: (prompt: string) => void;
  onOpenClassicAdjustments?: () => void;
  pendingFollowUpSectionPrompt?: string | null;
  onConsumePendingFollowUpSection?: () => void;
}

export function ReportStep(props: ReportStepProps) {
  const editorKey = [
    props.snapshot?.report_storyboard?.generated_at ?? "storyboard",
    props.snapshot?.report_plan?.generated_at ?? "plan",
    props.snapshot?.rendered_report?.revision_count ?? 0,
    props.snapshot?.report_generation_run?.started_at ?? "no-run",
  ].join(":");
  return <ReportStepBody key={editorKey} {...props} />;
}

function ReportStepBody({
  snapshot,
  isBusy,
  busyState,
  isActive,
  preferredView,
  moduleIssue,
  reportGenerationMessage,
  reportGenerationMonitor,
  onGenerateReport,
  onRefineReport,
  onUpdateStoryboard,
  onExportHtml,
  onExportPdf,
  onRunEvaluation,
  onRerunReportQc,
  followUpStarterPrompts = [],
  isFollowUpBusy = false,
  onSubmitReportFollowUp,
  onApplyReportFollowUpChange,
  onPromoteFollowUpToRevision,
  onPromoteFollowUpToNewSection,
  onPromoteFollowUpToNewQuestion,
  onOpenClassicAdjustments,
  pendingFollowUpSectionPrompt,
  onConsumePendingFollowUpSection,
}: ReportStepProps) {
  const reportPlan = snapshot?.report_plan ?? null;
  const computedReport = snapshot?.computed_report_data ?? null;
  const renderedReport = snapshot?.rendered_report ?? null;
  const reportContract = snapshot?.report_contract ?? null;
  const reportStoryboard = snapshot?.report_storyboard ?? null;
  const reportBrief = snapshot?.report_brief ?? null;
  const reportQualityCheck = snapshot?.report_quality_check ?? null;
  const reportGenerationRun = snapshot?.report_generation_run ?? null;
  const methodology = snapshot?.methodology ?? null;
  const exportArtifacts = renderedReport?.export_artifacts ?? [];
  const hasReport = Boolean(reportPlan && computedReport && renderedReport);
  const reportIssue = moduleIssue?.scope === "report" ? moduleIssue : null;
  const canShowTrustCanvas = Boolean(
    reportQualityCheck || methodology || exportArtifacts.length > 0 || reportIssue || reportGenerationRun,
  );
  const canGenerate = Boolean(snapshot?.cleaned_dataset && reportContract?.status === "confirmed");
  const isGenerating =
    busyState === "generating_report" ||
    busyState === "adjusting_report" ||
    reportGenerationRun?.status === "running";
  const isExporting = busyState === "exporting_html" || busyState === "exporting_pdf";
  const exportBlocked = Boolean(reportQualityCheck?.export_blocked || (hasReport && !renderedReport?.export_ready));
  const [activeView, setActiveView] = useState<ReportView>(preferredView ?? "report");
  const [instruction, setInstruction] = useState("Tighten the wording for leadership and keep the evidence concise.");
  const [scope, setScope] = useState<RefinementScope>("summary");
  const [storyTitle, setStoryTitle] = useState(reportStoryboard?.story_title ?? reportPlan?.story_title ?? "");
  const [storySubtitle, setStorySubtitle] = useState(reportStoryboard?.subtitle ?? reportPlan?.story_subtitle ?? "");
  const [reportMode, setReportMode] = useState<ReportMode>(
    ((reportStoryboard?.report_mode as ReportMode | undefined) ?? (reportPlan?.report_mode as ReportMode | undefined) ?? "executive"),
  );
  const [draftBlocks, setDraftBlocks] = useState<StoryboardBlock[]>(reportStoryboard?.blocks ?? []);
  const [openEvidenceSections, setOpenEvidenceSections] = useState<Record<string, boolean>>({});
  const [pendingSectionNotice, setPendingSectionNotice] = useState<string | null>(null);
  const lastConsumedSectionPrompt = useRef<string | null>(null);

  const measures = snapshot?.semantic_model?.measures?.map((field) => field.name) ?? [];
  const dimensions = snapshot?.semantic_model?.dimensions?.map((field) => field.name) ?? [];
  const timeFields = snapshot?.semantic_model?.time_fields?.map((field) => field.name) ?? [];

  const visibleView = reportIssue && !hasReport ? "trust" : activeView;

  useEffect(() => {
    const trimmed = pendingFollowUpSectionPrompt?.trim();
    if (!trimmed || lastConsumedSectionPrompt.current === trimmed) {
      return;
    }
    lastConsumedSectionPrompt.current = trimmed;
    queueMicrotask(() => {
      setDraftBlocks((current) => [...current, buildDraftStoryboardBlock(trimmed, current)]);
      setPendingSectionNotice("Added a draft section from Ask / Explore. Review the new section before applying structural changes.");
      setActiveView("adjust");
      onConsumePendingFollowUpSection?.();
    });
  }, [onConsumePendingFollowUpSection, pendingFollowUpSectionPrompt]);

  return (
    <Card className={`space-y-6 p-7 transition duration-300 ${isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""}`}>
      <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Step 4</p>
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <h2 className="section-title text-3xl text-foreground">Build the report</h2>
              <InfoHint
                label="Build report"
                detail="Module 4 turns the confirmed storyboard into a deterministic report draft. The AI frames the story and critiques the draft, but formulas, field eligibility, and computed values stay in code."
              />
            </div>
            <p className="max-w-4xl text-sm leading-7 text-muted">
              The report view should read like a finished draft, the adjust view should let you correct structure
              safely, and the trust view should explain exactly why the report is safe to use.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <div className="min-w-[220px]">
            <FieldArea label="Report mode" info="Executive keeps the report concise, operational keeps more delivery detail, and analyst keeps denser supporting analysis.">
              <select
                value={reportMode}
                onChange={(event) => setReportMode(event.target.value as ReportMode)}
                className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
              >
                <option value="executive">Executive</option>
                <option value="operational">Operational</option>
                <option value="analyst">Analyst</option>
              </select>
            </FieldArea>
          </div>
          <Button data-testid="generate-report" onClick={() => void onGenerateReport({ report_mode: reportMode })} disabled={!canGenerate || isBusy}>
            {isGenerating ? "Generating..." : hasReport ? "Regenerate report" : "Generate report"}
          </Button>
          <Button
            data-testid="export-html"
            variant="secondary"
            onClick={() => void onExportHtml()}
            disabled={!hasReport || isExporting || exportBlocked}
          >
            {busyState === "exporting_html" ? "Exporting HTML..." : "Export HTML"}
          </Button>
          <Button
            data-testid="export-pdf"
            variant="secondary"
            onClick={() => void onExportPdf()}
            disabled={!hasReport || isExporting || exportBlocked}
          >
            {busyState === "exporting_pdf" ? "Exporting PDF..." : "Export PDF"}
          </Button>
        </div>
      </div>

      {!reportContract ? (
        <EmptyState title="Confirm the report definition first" copy="Module 4 is locked until Module 3 produces a confirmed storyboard." />
      ) : reportContract.status !== "confirmed" ? (
        <EmptyState title="Storyboard confirmation is required" copy="The draft exists, but report generation stays locked until the storyboard is confirmed." />
      ) : (
        <>
          {reportIssue ? (
            <IssueCard
              title={reportIssue.message}
              hint={reportIssue.retry_hint ?? "Adjust the report definition and retry generation."}
              details={reportIssue.details ?? []}
            />
          ) : null}

          {isGenerating ? (
            <GenerationBanner
              run={reportGenerationRun}
              message={reportGenerationMessage}
              monitor={reportGenerationMonitor}
              exportBlocked={exportBlocked}
            />
          ) : null}

          {!hasReport && !canShowTrustCanvas ? (
            <EmptyState
              title="Report ready to compile"
              copy="The storyboard is confirmed. Generate the report to compile the deterministic plan, compute the section data, render the report draft, and attach the QC verdict."
            />
          ) : (
            <>
              <div className="flex flex-wrap gap-2">
                <TabButton
                  active={visibleView === "report"}
                  onClick={() => setActiveView("report")}
                  label="Report"
                  detail="Read the report draft the way an operator would consume it."
                  testId="report-view-report"
                />
                <TabButton
                  active={visibleView === "adjust"}
                  onClick={() => setActiveView("adjust")}
                  label="Adjust"
                  detail="Use structured controls when the report logic or wording needs correction."
                  testId="report-view-adjust"
                />
                <TabButton
                  active={visibleView === "ask"}
                  onClick={() => setActiveView("ask")}
                  label="Ask / Explore"
                  detail="Ask grounded follow-up questions from the current report or a bounded dataset query."
                  testId="report-view-follow-up"
                />
                <TabButton
                  active={visibleView === "trust"}
                  onClick={() => setActiveView("trust")}
                  label="Trust"
                  detail="Inspect QC, formulas, caveats, and evidence without crowding the report surface."
                  testId="report-view-trust"
                />
              </div>

              {visibleView === "report"
                ? hasReport
                  ? (
                    <ReportSurface
                      reportPlan={reportPlan}
                      computedReport={computedReport}
                      renderedReport={renderedReport}
                      reportBrief={reportBrief}
                      reportQualityCheck={reportQualityCheck}
                      reportMode={reportMode}
                      openEvidenceSections={openEvidenceSections}
                      onToggleEvidence={(sectionId) =>
                        setOpenEvidenceSections((current) => ({
                          ...current,
                          [sectionId]: !current[sectionId],
                        }))
                      }
                    />
                  )
                  : (
                    <EmptyState
                      title="No completed report draft is available"
                      copy="Trust and QC details are still available while the report is blocked or incomplete."
                    />
                  )
                : null}

              {visibleView === "adjust" ? (
                <div className="space-y-4">
                  {pendingSectionNotice ? (
                    <div className="rounded-[20px] border border-line bg-surface px-4 py-4 text-sm leading-6 text-muted">
                      {pendingSectionNotice}
                    </div>
                  ) : null}
                  <div className="grid gap-4 xl:grid-cols-[1.04fr_0.96fr]">
                    <StructureEditor
                      storyTitle={storyTitle}
                      storySubtitle={storySubtitle}
                      blocks={draftBlocks}
                      measures={measures}
                      dimensions={dimensions}
                      timeFields={timeFields}
                      isBusy={isBusy}
                      onStoryTitleChange={setStoryTitle}
                      onStorySubtitleChange={setStorySubtitle}
                      onBlocksChange={setDraftBlocks}
                      onAddBlock={() => {
                        setDraftBlocks((current) => [...current, buildDraftStoryboardBlock("Add a new section.", current)]);
                        setPendingSectionNotice("Added a draft section. Review the new section before applying structural changes.");
                      }}
                      onApply={async () =>
                        onUpdateStoryboard({
                          story_title: storyTitle,
                          subtitle: storySubtitle || null,
                          report_mode: reportMode,
                          blocks: draftBlocks,
                        })
                      }
                    />
                    <WordingControls
                      instruction={instruction}
                      scope={scope}
                      isBusy={isBusy}
                      onInstructionChange={setInstruction}
                      onScopeChange={setScope}
                      onRefine={async () => onRefineReport(instruction.trim(), scope)}
                      onRunEvaluation={onRunEvaluation}
                    />
                  </div>
                  <ReportBlueprint reportPlan={reportPlan} reportStoryboard={reportStoryboard} />
                </div>
              ) : null}

              {visibleView === "ask" ? (
                <ReportFollowUpPanel
                  thread={snapshot?.report_follow_up_thread ?? []}
                  starterPrompts={followUpStarterPrompts}
                  isBusy={isFollowUpBusy}
                  hasReport={hasReport}
                  onSubmit={async (question) => onSubmitReportFollowUp?.(question)}
                  onApplyChange={async (turnId, choiceId) => onApplyReportFollowUpChange?.(turnId, choiceId)}
                  onPromoteToRevision={async (prompt) => onPromoteFollowUpToRevision?.(prompt)}
                  onPromoteToNewSection={(prompt) => onPromoteFollowUpToNewSection?.(prompt)}
                  onPromoteToNewQuestion={(prompt) => onPromoteFollowUpToNewQuestion?.(prompt)}
                  onOpenAdjust={() => onOpenClassicAdjustments?.()}
                />
              ) : null}

              {visibleView === "trust" && canShowTrustCanvas ? (
                <TrustCanvas
                  snapshot={snapshot}
                  reportQualityCheck={reportQualityCheck}
                  exportArtifacts={exportArtifacts}
                  methodology={methodology}
                  onRerunReportQc={onRerunReportQc}
                  isBusy={isBusy}
                />
              ) : null}
            </>
          )}
        </>
      )}
    </Card>
  );
}

function TabButton({
  active,
  onClick,
  label,
  detail,
  testId,
}: {
  active: boolean;
  onClick: () => void;
  label: string;
  detail: string;
  testId?: string;
}) {
  return (
    <div className="inline-flex items-center gap-2">
      <button
        type="button"
        data-testid={testId}
        onClick={onClick}
        className={`rounded-full px-4 py-2 text-sm font-semibold transition ${
          active ? "bg-accent text-white shadow-[0_12px_28px_rgba(30,106,100,0.24)]" : "bg-white/80 text-foreground"
        }`}
      >
        {label}
      </button>
      <InfoHint label={label} detail={detail} />
    </div>
  );
}

export function IssueCard({ title, hint, details }: { title: string; hint: string; details: string[] }) {
  return (
    <div className="rounded-[24px] border border-amber-200 bg-amber-50 px-5 py-4">
      <div className="flex items-start gap-3">
        <AlertTriangle className="mt-0.5 h-5 w-5 text-amber-700" />
        <div className="space-y-2">
          <p className="text-sm font-semibold text-amber-900">{title}</p>
          <p className="text-sm leading-7 text-amber-900/80">{hint}</p>
          {details.length > 0 ? (
            <ul className="space-y-1 text-sm leading-6 text-amber-900/75">
              {details.slice(0, 4).map((detail, index) => (
                <li key={`${index}-${detail}`}>{detail}</li>
              ))}
            </ul>
          ) : null}
        </div>
      </div>
    </div>
  );
}

export function GenerationBanner({
  run,
  message,
  monitor,
  exportBlocked,
}: {
  run: SessionSnapshot["report_generation_run"] | null | undefined;
  message: string | null | undefined;
  monitor: ReportGenerationMonitor | null | undefined;
  exportBlocked: boolean;
}) {
  const stages = [
    "interpreting_storyboard",
    "compiling_plan",
    "computing_metrics",
    "drafting_report_brief",
    "rendering_report",
    "running_qc",
    "repairing_plan",
    "auto_revising",
    "complete",
    "blocked",
  ];
  const startedAtMs = (monitor?.startedAt ?? run?.started_at) ? new Date((monitor?.startedAt ?? run?.started_at) as string).getTime() : null;
  const lastProgressAtMs = run?.last_progress_at ? new Date(run.last_progress_at).getTime() : null;
  const attemptDeadlineMs = run?.attempt_deadline_at ? new Date(run.attempt_deadline_at).getTime() : null;
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!startedAtMs) {
      return;
    }
    const intervalId = window.setInterval(() => setNowMs(Date.now()), 1000);
    return () => window.clearInterval(intervalId);
  }, [startedAtMs]);

  const elapsedSeconds = startedAtMs ? Math.max(0, Math.round((nowMs - startedAtMs) / 1000)) : null;
  const refreshAgeSeconds =
    monitor?.lastSuccessfulRefreshAt != null
      ? Math.max(0, Math.round((nowMs - monitor.lastSuccessfulRefreshAt) / 1000))
      : null;
  const progressAgeSeconds =
    lastProgressAtMs != null
      ? Math.max(0, Math.round((nowMs - lastProgressAtMs) / 1000))
      : null;
  const attemptRemainingSeconds =
    attemptDeadlineMs != null
      ? Math.max(0, Math.round((attemptDeadlineMs - nowMs) / 1000))
      : null;
  const recoveredViaFallback =
    Boolean(run?.effective_provider && run?.preferred_provider && run.effective_provider !== run.preferred_provider);
  const providerLabel =
    run?.effective_provider && run?.effective_model
      ? `${sentenceCase(run.effective_provider)} ${run.effective_model}`
      : run?.effective_provider
        ? sentenceCase(run.effective_provider)
        : null;
  const runtimeNote =
    run?.runtime_event ??
    (recoveredViaFallback
      ? `Recovered via ${sentenceCase(run?.effective_provider ?? "backup")} ${run?.effective_model ?? ""}`.trim()
      : null);
  const refreshNote =
    monitor?.refreshState === "degraded"
      ? "Session refresh is delayed, but the background job is still being watched."
      : refreshAgeSeconds !== null
        ? `Last refreshed ${refreshAgeSeconds}s ago.`
        : null;

  return (
    <div className="rounded-[24px] border border-line bg-white/70 p-5">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">AI report generation is running</p>
            <InfoHint
              label="Report generation"
              detail="The AI is turning the confirmed storyboard into a draft report, then deterministic compute and QC verify the numbers and structure."
            />
          </div>
          <p className="text-sm leading-7 text-muted">
            {message ?? run?.detail?.[0] ?? "Preparing the draft report and running semantic QC."}
          </p>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs uppercase tracking-[0.14em] text-muted">
            {elapsedSeconds !== null ? <p>Elapsed {elapsedSeconds}s</p> : null}
            {providerLabel ? <p>{providerLabel}</p> : null}
            {run?.attempt_number ? <p>Attempt {run.attempt_number}</p> : null}
            {attemptRemainingSeconds !== null && run?.watchdog_status !== "blocked" ? <p>Lease {attemptRemainingSeconds}s left</p> : null}
            {progressAgeSeconds !== null ? <p>Last backend progress {progressAgeSeconds}s ago</p> : null}
            {refreshNote ? <p>{refreshNote}</p> : null}
          </div>
          {run?.stale_reason ? <p className="text-xs leading-6 text-amber-700">{run.stale_reason}</p> : null}
          {runtimeNote ? <p className="text-xs leading-6 text-muted">{runtimeNote}</p> : null}
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge tone={exportBlocked ? "warning" : "neutral"}>
            {run?.current_stage ? sentenceCase(run.current_stage) : "Running"}
          </Badge>
          {monitor?.mode === "background" ? <Badge tone="accent">Background watch</Badge> : null}
          {monitor?.refreshState === "degraded" ? <Badge tone="warning">Refresh delayed</Badge> : null}
          {run?.watchdog_status === "lease_active" ? <Badge tone="neutral">Lease active</Badge> : null}
          {run?.watchdog_status === "recovering" ? <Badge tone="warning">Recovering</Badge> : null}
          {run?.watchdog_status === "blocked" ? <Badge tone="warning">Watchdog blocked</Badge> : null}
          {recoveredViaFallback ? (
            <Badge tone="warning">
              {`Recovered via ${sentenceCase(run?.effective_provider ?? "backup")}`}
            </Badge>
          ) : null}
        </div>
      </div>
      <div className="mt-4 grid gap-2 md:grid-cols-3 xl:grid-cols-7">
        {stages.map((stage) => {
          const isCurrent = run?.current_stage === stage;
          const isDone =
            run?.current_stage === "complete" ||
            (run?.current_stage != null && stages.indexOf(stage) < stages.indexOf(run.current_stage));
          return (
            <div
              key={stage}
              className={`rounded-[18px] border px-3 py-3 text-xs uppercase tracking-[0.14em] ${
                isCurrent
                  ? "border-accent bg-accent/10 text-accent"
                  : isDone
                    ? "border-emerald-200 bg-emerald-50 text-emerald-700"
                    : "border-line bg-surface text-muted"
              }`}
            >
              {sentenceCase(stage)}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ReportBlueprint({ reportPlan, reportStoryboard }: { reportPlan: SessionSnapshot["report_plan"] | null; reportStoryboard: SessionSnapshot["report_storyboard"] | null }) {
  const sections = reportPlan?.sections ?? [];
  const typedPlan = reportPlan as ReportPlanLike | null;
  return (
    <div className="rounded-[24px] border border-line bg-white/60 p-5">
      <div className="flex items-center gap-2">
        <p className="text-sm font-semibold text-foreground">Report blueprint</p>
        <InfoHint label="Report blueprint" detail="This is the section-by-section plan the renderer will compile. Each section should answer one storyboard question with an appropriate metric, visual, and rationale." />
      </div>
      <p className="mt-2 text-sm leading-6 text-muted">{reportStoryboard?.story_title ?? reportPlan?.story_title ?? "Report title pending"}</p>
      {typedPlan?.primary_metric_id ? (
        <div className="mt-4 rounded-[20px] border border-line bg-surface p-4 text-sm leading-6 text-muted">
          <p className="font-semibold text-foreground">Primary metric</p>
          <p className="mt-1">Kind: {typedPlan.primary_metric_kind ?? "Not specified"} · ID: {typedPlan.primary_metric_id}</p>
          {typedPlan.primary_formula_hint ? <p className="mt-1">Formula: {typedPlan.primary_formula_hint}</p> : null}
          {typedPlan.primary_metric_unit ? <p className="mt-1">Unit: {typedPlan.primary_metric_unit}</p> : null}
        </div>
      ) : null}
      <div className="mt-4 grid gap-3 lg:grid-cols-3">
        {sections.length > 0 ? sections.map((section) => (
          <div key={section.section_id} className="rounded-[20px] border border-line bg-surface p-4">
            {section.metrics?.[0] ? (
              (() => {
                const primaryMetric = section.metrics[0] as unknown as ComputedMetricLike;
                return (
              <div className="mb-3 rounded-[16px] border border-line bg-white/75 px-3 py-2 text-xs leading-5 text-muted">
                <p className="font-semibold text-foreground">{primaryMetric.name}</p>
                <p className="mt-1">Kind: {primaryMetric.metric_kind ?? "derived"} · ID: {primaryMetric.metric_id ?? primaryMetric.name ?? "n/a"}</p>
                {primaryMetric.formula_kind || primaryMetric.formula ? <p className="mt-1">Formula: {primaryMetric.formula_kind ?? primaryMetric.formula}</p> : null}
                {primaryMetric.source_fields?.length ? <p className="mt-1">Sources: {primaryMetric.source_fields.join(", ")}</p> : null}
                {primaryMetric.unit ? <p className="mt-1">Unit: {primaryMetric.unit}</p> : null}
              </div>
                );
              })()
            ) : null}
            <div className="flex items-center gap-2">
              <Badge tone="accent">{section.section_type}</Badge>
              <span className="text-xs uppercase tracking-[0.16em] text-muted">{section.visuals?.[0]?.kind ?? "table"}</span>
            </div>
            <p className="mt-3 text-sm font-semibold text-foreground">{section.title}</p>
            <p className="mt-2 text-sm leading-6 text-muted">{section.question_answered ?? section.objective}</p>
            <p className="mt-2 text-xs leading-5 text-muted">{section.visuals?.[0]?.visual_rationale ?? "Visual rationale pending."}</p>
          </div>
        )) : <div className="rounded-[20px] border border-dashed border-line-strong bg-surface p-5 text-sm text-muted lg:col-span-3">No report sections are available yet.</div>}
      </div>
    </div>
  );
}

function StructureEditor({
  storyTitle,
  storySubtitle,
  blocks,
  measures,
  dimensions,
  timeFields,
  isBusy,
  onStoryTitleChange,
  onStorySubtitleChange,
  onBlocksChange,
  onAddBlock,
  onApply,
}: {
  storyTitle: string;
  storySubtitle: string;
  blocks: StoryboardBlock[];
  measures: string[];
  dimensions: string[];
  timeFields: string[];
  isBusy: boolean;
  onStoryTitleChange: (value: string) => void;
  onStorySubtitleChange: (value: string) => void;
  onBlocksChange: (blocks: StoryboardBlock[]) => void;
  onAddBlock: () => void;
  onApply: () => Promise<void>;
}) {
  return (
    <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <SlidersHorizontal className="h-4 w-4 text-accent" />
          <p className="text-sm font-semibold text-foreground">Structured report adjustments</p>
          <InfoHint label="Structured adjustments" detail="Use these controls when the report structure is wrong. This edits the storyboard, then recompiles the report deterministically." />
        </div>
        <Button variant="secondary" onClick={onAddBlock} disabled={isBusy} data-testid="add-structural-section">
          Add draft section
        </Button>
      </div>
      <FieldArea label="Report title" info="This updates the hero title of the report."><input value={storyTitle} onChange={(event) => onStoryTitleChange(event.target.value)} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
      <FieldArea label="Report subtitle" info="Use this to clarify scope, audience, or time horizon."><input value={storySubtitle} onChange={(event) => onStorySubtitleChange(event.target.value)} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
      <div className="space-y-3">
        {blocks.map((block, index) => (
          <div key={block.block_id} className="rounded-[20px] border border-line bg-surface p-4">
            <div className="flex items-center gap-2"><p className="text-sm font-semibold text-foreground">{block.title}</p><Badge tone="neutral">{block.recommended_visual}</Badge></div>
            {(() => {
              const curatedKinds = dedupeVisualKinds(
                [
                  ...(block.curated_validated_visuals?.map((candidate) => candidate.kind) ?? []),
                  ...(block.visual_candidates?.map((candidate) => candidate.kind) ?? []),
                ],
                block.recommended_visual,
              );
              const advancedKinds = dedupeVisualKinds(
                block.advanced_validated_visuals?.map((candidate) => candidate.kind) ?? [],
                block.recommended_visual,
              );
              if (curatedKinds.length === 0 && advancedKinds.length === 0) {
                return null;
              }
              return (
                <div className="mt-3 space-y-2">
                  {curatedKinds.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs uppercase tracking-[0.14em] text-muted">Curated</span>
                      {curatedKinds.slice(0, 6).map((kind) => (
                        <Badge key={`${block.block_id}-curated-${kind}`} tone="neutral">{sentenceCase(kind)}</Badge>
                      ))}
                    </div>
                  ) : null}
                  {advancedKinds.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs uppercase tracking-[0.14em] text-muted">Advanced</span>
                      {advancedKinds.slice(0, 8).map((kind) => (
                        <Badge key={`${block.block_id}-advanced-${kind}`} tone="accent">{sentenceCase(kind)}</Badge>
                      ))}
                    </div>
                  ) : null}
                </div>
              );
            })()}
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <FieldArea label="Section title" info="Update the section title without changing the metric logic."><input value={block.title} onChange={(event) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, title: event.target.value } : item))} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
              <FieldArea label="Question answered" info="This should describe the answer this section gives the user."><input value={block.question_answered} onChange={(event) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, question_answered: event.target.value } : item))} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
              <SelectField label="Visual type" value={block.recommended_visual} options={VISUAL_OPTIONS} onChange={(value) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, recommended_visual: value as RecommendedVisual } : item))} />
              <SelectField label="Primary measure" value={block.primary_measure ?? "record_count"} options={["record_count", ...measures]} onChange={(value) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, primary_measure: value } : item))} />
              <SelectField
                label="Aggregation"
                value={block.preferred_aggregation ?? ""}
                options={AGGREGATION_OPTIONS}
                onChange={(value) =>
                  onBlocksChange(
                    blocks.map((item, itemIndex) =>
                      itemIndex === index
                        ? {
                            ...item,
                            preferred_aggregation: (value || undefined) as StoryboardBlock["preferred_aggregation"],
                          }
                        : item,
                    ),
                  )
                }
                allowEmpty
              />
              <SelectField label="Grouping dimension" value={block.grouping_dimension ?? ""} options={dimensions} onChange={(value) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, grouping_dimension: value || null } : item))} allowEmpty />
              <SelectField label="Breakout dimension" value={block.breakout_dimension ?? ""} options={dimensions} onChange={(value) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, breakout_dimension: value || null } : item))} allowEmpty />
              <SelectField label="Time field" value={block.time_field ?? ""} options={timeFields} onChange={(value) => onBlocksChange(blocks.map((item, itemIndex) => itemIndex === index ? { ...item, time_field: value || null } : item))} allowEmpty />
              <FieldArea label="Top N" info="Use this when the section should rank a limited number of categories.">
                <input
                  type="number"
                  min={1}
                  max={25}
                  value={block.top_n ?? ""}
                  onChange={(event) =>
                    onBlocksChange(
                      blocks.map((item, itemIndex) =>
                        itemIndex === index
                          ? {
                              ...item,
                              top_n: event.target.value ? Number(event.target.value) : null,
                            }
                          : item,
                      ),
                    )
                  }
                  className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
                />
              </FieldArea>
            </div>
          </div>
        ))}
      </div>
      <Button onClick={() => void onApply()} disabled={isBusy || !storyTitle.trim() || blocks.length === 0}>
        {isBusy ? "Applying..." : "Apply structural changes"}
      </Button>
    </div>
  );
}

function WordingControls({
  instruction,
  scope,
  isBusy,
  onInstructionChange,
  onScopeChange,
  onRefine,
  onRunEvaluation,
}: {
  instruction: string;
  scope: RefinementScope;
  isBusy: boolean;
  onInstructionChange: (value: string) => void;
  onScopeChange: (value: RefinementScope) => void;
  onRefine: () => Promise<void>;
  onRunEvaluation: () => Promise<void>;
}) {
  return (
    <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5">
      <div className="flex items-center gap-2">
        <RefreshCcw className="h-4 w-4 text-accent" />
        <p className="text-sm font-semibold text-foreground">Wording and trust controls</p>
        <InfoHint label="Wording controls" detail="Use this when the report structure is right but the wording, summary, or caveat phrasing needs improvement." />
      </div>
      <FieldArea label="Refinement scope" info="Keep this to wording-oriented scopes. Structural changes should use the storyboard controls.">
        <select data-testid="refinement-scope" value={scope} onChange={(event) => onScopeChange(event.target.value as RefinementScope)} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20">
          <option value="summary">Summary</option>
          <option value="title">Title</option>
          <option value="caveats">Caveats</option>
        </select>
      </FieldArea>
      <FieldArea label="Refinement instruction" info="Describe the wording or emphasis change you want without changing the analytical structure.">
        <textarea data-testid="refinement-instruction" value={instruction} onChange={(event) => onInstructionChange(event.target.value)} className="min-h-[120px] w-full rounded-[18px] border border-line bg-white px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" />
      </FieldArea>
      <div className="flex flex-wrap gap-3">
        <Button data-testid="submit-refinement" onClick={() => void onRefine()} disabled={isBusy || instruction.trim().length < 5}>
          {isBusy ? "Refining..." : "Apply wording refinement"}
        </Button>
        <Button data-testid="run-evaluation" variant="secondary" onClick={() => void onRunEvaluation()} disabled={isBusy}>
          Run eval
        </Button>
      </div>
    </div>
  );
}

export function ReportSurface({
  reportPlan,
  computedReport,
  renderedReport,
  reportBrief,
  reportQualityCheck,
  reportMode,
  openEvidenceSections,
  onToggleEvidence,
}: {
  reportPlan: SessionSnapshot["report_plan"] | null;
  computedReport: ComputedReportData | null;
  renderedReport: SessionSnapshot["rendered_report"] | null;
  reportBrief: SessionSnapshot["report_brief"] | null;
  reportQualityCheck: SessionSnapshot["report_quality_check"] | null;
  reportMode: ReportMode;
  openEvidenceSections: Record<string, boolean>;
  onToggleEvidence: (sectionId: string) => void;
}) {
  const planSections = reportPlan?.sections ?? [];
  const reportSectionIds = new Set(
    planSections.filter((section) => (section as { surface?: string | null }).surface !== "trust").map((section) => section.section_id),
  );
  const sections = (computedReport?.sections ?? []).filter((section) => reportSectionIds.has(section.section_id));
  const briefSections = new Map((reportBrief?.sections ?? []).map((section) => [section.section_id, section]));
  const displayedReportMode = (reportBrief?.report_mode as ReportMode | undefined) ?? reportMode;
  const modeProfile = MODE_PROFILES[displayedReportMode];
  const modeMismatch = Boolean(reportBrief?.report_mode && reportBrief.report_mode !== reportMode);
  const metrics = dedupeHeroMetrics(
    ((computedReport?.metrics ?? []) as ComputedMetricLike[])
      .filter((metric) => metric.semantic_validity !== "invalid"),
    modeProfile.metricLimit,
  );
  const summaryItems = buildModeSummaryItems(reportBrief, displayedReportMode);
  const summaryHeading = modeProfile.summaryLabel;
  const summaryLead = modeProfile.emphasis;
  const sectionHeading = modeProfile.sectionLabel;

  return (
    <div className="space-y-6" data-testid="report-draft-root">
      <div className="rounded-[28px] border border-line bg-white/70 p-6" data-testid="report-draft-overview">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="space-y-3">
            <p className="eyebrow">Report draft</p>
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="section-title mt-2 text-4xl text-foreground">{renderedReport?.title_text ?? reportPlan?.story_title ?? "Generated report"}</h3>
              <QcBadge reportQualityCheck={reportQualityCheck} />
            </div>
            <p className="mt-3 max-w-3xl text-sm leading-7 text-muted">{renderedReport?.subtitle ?? reportPlan?.story_subtitle ?? "Renderer-owned report preview."}</p>
            <div className="grid gap-3 lg:grid-cols-[1.08fr_0.92fr]">
              <div className="rounded-[22px] border border-line bg-surface px-4 py-4" data-testid="report-mode-lens">
                <div className="flex items-start justify-between gap-3">
                  <div className="space-y-1">
                    <p className="text-xs uppercase tracking-[0.16em] text-muted">Mode lens</p>
                    <p className="text-sm font-semibold text-foreground">{modeProfile.title}</p>
                  </div>
                  <div className="flex flex-wrap justify-end gap-2">
                    <Badge tone="accent">{sentenceCase(displayedReportMode)}</Badge>
                    {modeMismatch ? <Badge tone="warning">{`Requested ${sentenceCase(reportMode)}`}</Badge> : null}
                  </div>
                </div>
                <p className="mt-2 text-sm leading-7 text-muted">{modeProfile.description}</p>
                <div className="mt-3 flex flex-wrap gap-2">
                  <Badge tone="neutral">{modeProfile.summaryLabel}</Badge>
                  <Badge tone="neutral">{modeProfile.sectionLabel}</Badge>
                </div>
              </div>
              <div className="rounded-[22px] border border-line bg-white px-4 py-4">
                <div className="mb-2 flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-accent" />
                  <p className="text-sm font-semibold text-foreground">{summaryHeading}</p>
                </div>
                <p className="text-xs uppercase tracking-[0.14em] text-muted">{summaryLead}</p>
                <div className="mt-3 space-y-2">
                  {summaryItems.length > 0 ? summaryItems.map((item, index) => <p key={`${index}-${item}`} className="text-sm leading-7 text-foreground">{item}</p>) : (
                    <p className="text-sm leading-7 text-muted">Mode-specific narrative is not available yet for this report.</p>
                  )}
                </div>
              </div>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone="accent">{reportPlan?.archetype ?? renderedReport?.archetype ?? "Report"}</Badge>
            <Badge tone="neutral">{`Rendered ${sentenceCase(displayedReportMode)}`}</Badge>
            <Badge tone={renderedReport?.export_ready ? "accent" : "warning"}>{renderedReport?.export_ready ? "Export ready" : "QC review required"}</Badge>
          </div>
        </div>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {metrics.length > 0 ? metrics.map((metric, index) => (
          <div key={metricIdentity(metric, index)} className="rounded-[24px] border border-line bg-white/60 p-4">
            <p className="text-xs uppercase tracking-[0.16em] text-muted">{metric.name}</p>
            <p className="mt-3 text-2xl font-semibold text-foreground">{formatMetricValue(normalizeMetricValue(metric.value), metric.unit)}</p>
            <p className="mt-2 text-sm leading-6 text-muted">{metric.context ?? "Computed from the cleaned working layer."}</p>
            <div className="mt-3 space-y-1 text-xs leading-5 text-muted">
              {metric.aggregation ? <p>Aggregation: {sentenceCase(metric.aggregation)}</p> : null}
              {metric.valid_row_count !== undefined || metric.excluded_row_count !== undefined ? <p>Rows used: {metric.valid_row_count ?? "n/a"} - Rows excluded: {metric.excluded_row_count ?? "n/a"}</p> : null}
            </div>
          </div>
        )) : (
          <div className="rounded-[24px] border border-dashed border-line bg-white/40 p-4 text-sm leading-6 text-muted">
            No semantically valid hero metrics are available for this draft. Adjust the storyboard or rerun report generation.
          </div>
        )}
      </div>

      <div className="space-y-4">
        {sections.map((section, index) => {
          const briefSection = briefSections.get(section.section_id);
          const sectionVisuals = section.visuals ?? [];
          const sectionMetrics = (section.metrics ?? []) as ComputedMetricLike[];
          const primaryVisual =
            sectionVisuals.find((visual) => visual.is_selected)
            ?? sectionVisuals.find((visual) => visual.supports_chart && (visual.rows?.length ?? 0) > 0)
            ?? sectionVisuals.find((visual) => !String(visual.kind).includes("table") && (visual.rows?.length ?? 0) > 0)
            ?? sectionVisuals.find((visual) => (visual.rows?.length ?? 0) > 0)
            ?? null;
          const tableVisual = sectionVisuals.find((visual) => visual.kind.includes("table") && (visual.rows?.length ?? 0) > 0) ?? null;
          const evidenceRows = (tableVisual?.rows ?? section.evidence_rows ?? []) as RecordRow[];
          const sectionNarrative = briefSection?.narrative_paragraphs ?? [];
          const sectionInsights = briefSection?.insight_claims ?? [];
          return (
            <div
              key={section.section_id}
              className="rounded-[24px] border border-line bg-white/60 p-5"
              data-testid={`report-section-${section.section_id}`}
              data-primary-section={index === 0 ? "true" : "false"}
            >
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div className="space-y-3">
                  <div className="flex items-center gap-2">
                    <Badge tone="neutral">{`Section ${index + 1}`}</Badge>
                    <p className="text-lg font-semibold text-foreground">{section.title}</p>
                    <Badge tone="neutral">{section.section_type}</Badge>
                  </div>
                  <p className="text-sm leading-6 text-muted">{section.question_answered ?? "Section question pending."}</p>
                  <div className="flex flex-wrap gap-2">
                    <Badge tone={section.section_type?.includes("trend") ? "accent" : "neutral"}>
                      {briefSection?.audience_fit ? sentenceCase(briefSection.audience_fit) : sectionHeading}
                    </Badge>
                    {briefSection?.relevance_score != null ? <Badge tone="neutral">{`Relevance ${briefSection.relevance_score.toFixed(2)}`}</Badge> : null}
                    {briefSection?.metric_focus?.length ? <Badge tone="neutral">{`${briefSection.metric_focus.length} metric focus${briefSection.metric_focus.length === 1 ? "" : "es"}`}</Badge> : null}
                  </div>
                  <div className="rounded-[18px] border border-line bg-surface px-4 py-3">
                    <div className="flex items-center gap-2">
                      <ShieldCheck className="h-4 w-4 text-accent" />
                      <p className="text-sm font-semibold text-foreground">Why this section exists</p>
                    </div>
                    <p className="mt-2 text-sm leading-7 text-muted">{briefSection?.why_this_section_exists ?? section.why_this_section_exists ?? "This section exists because the confirmed storyboard said the report should answer this question."}</p>
                  </div>
                  {sectionNarrative.length > 0 ? sectionNarrative.map((item, index) => (
                    <p key={`${section.section_id}-paragraph-${index}`} className="text-sm leading-7 text-foreground">{item}</p>
                  )) : (
                    <p className="text-sm leading-7 text-muted">Narrative is unavailable for this section. Rerun report generation or QC before using this draft operationally.</p>
                  )}
                  {sectionInsights.length > 0 ? (
                    <ul className="space-y-1 text-sm leading-6 text-muted">
                      {sectionInsights.map((item, index) => <li key={`${section.section_id}-insight-${index}`}>{item}</li>)}
                    </ul>
                  ) : null}
                </div>
                <div className="flex flex-wrap gap-2">
                  {sectionMetrics.map((metric, index) => (
                    <Badge key={`${section.section_id}-${metricIdentity(metric, index)}`} tone="accent">{`${metric.name ?? "Metric"}: ${formatMetricValue(normalizeMetricValue(metric.value), metric.unit)}`}</Badge>
                  ))}
                </div>
              </div>
              <div className="mt-4 rounded-[22px] border border-line bg-surface p-4" data-testid={`report-section-visual-${section.section_id}`}>
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <BarChart3 className="h-4 w-4 text-accent" />
                    <p className="text-sm font-semibold text-foreground">{primaryVisual?.title ?? "Section visual"}</p>
                    {primaryVisual?.visual_rationale ? <InfoHint label="Visual rationale" detail={primaryVisual.visual_rationale} /> : null}
                  </div>
                  <Button type="button" variant="secondary" onClick={() => onToggleEvidence(section.section_id)} disabled={evidenceRows.length === 0}>
                    <Eye className="mr-2 h-4 w-4" />
                    {openEvidenceSections[section.section_id] ? "Hide evidence" : "View evidence"}
                  </Button>
                </div>
                {primaryVisual ? (
                  <ReportVisualSurface visuals={sectionVisuals} />
                ) : (
                  <p className="text-sm leading-7 text-muted">This section currently falls back to narrative because a chart-safe payload is not available.</p>
                )}
              </div>
              {openEvidenceSections[section.section_id] ? (
                <div className="mt-4 rounded-[22px] border border-line bg-white/80 p-4">
                  <div className="mb-3 flex items-center gap-2">
                    <TableProperties className="h-4 w-4 text-accent" />
                    <p className="text-sm font-semibold text-foreground">Evidence rows</p>
                  </div>
                  {evidenceRows.length > 0 ? <EvidenceTable rows={evidenceRows.slice(0, 12)} /> : <p className="text-sm leading-7 text-muted">Evidence rows are not available for this section yet.</p>}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function QcBadge({ reportQualityCheck }: { reportQualityCheck: SessionSnapshot["report_quality_check"] | null | undefined }) {
  if (!reportQualityCheck) {
    return <Badge tone="warning">QC pending</Badge>;
  }
  if (reportQualityCheck.verdict === "pass") {
    return <Badge tone="accent">QC pass</Badge>;
  }
  if (reportQualityCheck.verdict === "warn") {
    return <Badge tone="warning">QC warning</Badge>;
  }
  return <Badge tone="warning">QC blocked</Badge>;
}

export function TrustCanvas({
  snapshot,
  reportQualityCheck,
  exportArtifacts,
  methodology,
  onRerunReportQc,
  isBusy,
}: {
  snapshot: SessionSnapshot | null | undefined;
  reportQualityCheck: SessionSnapshot["report_quality_check"] | null | undefined;
  exportArtifacts: NonNullable<NonNullable<SessionSnapshot["rendered_report"]>["export_artifacts"]>;
  methodology: SessionSnapshot["methodology"] | null | undefined;
  onRerunReportQc: () => Promise<void>;
  isBusy: boolean;
}) {
  const computedSections = snapshot?.computed_report_data?.sections ?? [];
  const caveats = Array.from(new Set([...(snapshot?.computed_report_data?.caveats ?? []), ...(methodology?.caveats ?? [])]));
  const followUpChangeNotes = (snapshot?.report_follow_up_thread ?? [])
    .filter((turn) => Boolean(turn.applied_at))
    .map((turn) => {
      const appliedVia = turn.applied_via ? sentenceCase(turn.applied_via.replace(/_/g, " ")) : "Applied";
      const appliedSummary = turn.applied_summary?.[0] ?? turn.edit_proposal?.summary ?? turn.question;
      return `${appliedVia}: ${appliedSummary}`;
    });
  const runtimeModuleItems = (["module2", "module3", "module4"] as const).flatMap((moduleKey) => {
    const effectiveProvider = methodology?.module_provider_map?.[moduleKey];
    if (!effectiveProvider) {
      return [];
    }
    const label = sentenceCase(moduleKey.replace(/_/g, " "));
    const effectiveModel = methodology?.module_model_map?.[moduleKey] ?? "default";
    const requestedProvider = methodology?.desired_module_provider_map?.[moduleKey] ?? effectiveProvider;
    const requestedModel = methodology?.desired_module_model_map?.[moduleKey] ?? effectiveModel;
    const items = [
      `${label}: effective ${effectiveProvider} / ${effectiveModel}`,
    ];
    if (`${requestedProvider} / ${requestedModel}` !== `${effectiveProvider} / ${effectiveModel}`) {
      items.push(`${label}: requested ${requestedProvider} / ${requestedModel}`);
    }
    const fallbackReason = methodology?.module_fallback_reason_map?.[moduleKey];
    if (fallbackReason) {
      items.push(`${label}: ${fallbackReason}`);
    }
    const retryHint = methodology?.module_retry_hint_map?.[moduleKey];
    if (retryHint) {
      items.push(`${label}: ${retryHint}`);
    }
    return items;
  });
  const runtimeItems = [
    ...(methodology?.launcher_selection ? [`Launcher preset: ${sentenceCase(methodology.launcher_selection.replace(/_/g, " "))}`] : []),
    ...runtimeModuleItems,
    ...(methodology?.selection_source ? [`Selection source: ${methodology.selection_source}`] : []),
  ];
  const usageItems = (methodology?.actual_usage_by_module ?? []).map((item) => {
    const usageSummary = item.usage_available
      ? `${item.input_tokens} input / ${item.output_tokens} output / ${item.total_tokens} total tokens`
      : "Usage not returned by the provider for this module yet.";
    const costSummary = item.estimated_cost_usd != null ? `Estimated cost $${item.estimated_cost_usd.toFixed(4)}` : "Estimated cost unavailable for this model.";
    return `${sentenceCase(item.module_key.replace(/_/g, " "))}: ${item.provider ?? "unknown"} / ${item.model ?? "default"} - ${usageSummary} - ${costSummary}`;
  });
  const semanticPackItems = [
    ...(snapshot?.session.semantic_pack_name ? [`Attached workbook: ${snapshot.session.semantic_pack_name}`] : []),
    ...(methodology?.semantic_pack_summary ?? []),
  ];
  const semanticPackValidationItems = methodology?.semantic_pack_validation_summary ?? [];

  return (
    <div className="space-y-4" data-testid="trust-canvas">
      <div className="grid gap-4 xl:grid-cols-[1.2fr_0.8fr]">
        <div className="rounded-[24px] border border-line bg-white/60 p-5">
          <div className="mb-4 flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div className="space-y-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-accent" />
                <p className="text-sm font-semibold text-foreground">Report QC verdict</p>
              </div>
              <p className="text-sm leading-7 text-muted">Use this before exporting or trusting the report draft.</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <QcBadge reportQualityCheck={reportQualityCheck} />
              <Button variant="secondary" onClick={() => void onRerunReportQc()} disabled={isBusy || !snapshot?.report_plan}>
                {isBusy ? "Refreshing..." : "Rerun QC"}
              </Button>
            </div>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <TrustMetricCard title="QC score" value={reportQualityCheck ? `${Math.round((reportQualityCheck.score ?? 0) * 100)}%` : "Pending"} detail="Higher means the draft passed more semantic and grounding checks." />
            <TrustMetricCard title="Export state" value={reportQualityCheck?.export_blocked ? "Blocked" : "Allowed"} detail="Export blocks only when QC fails, not when it merely warns." />
            <TrustMetricCard title="Auto fixes" value={reportQualityCheck?.auto_fixes_applied?.length ? `${reportQualityCheck.auto_fixes_applied.length}` : "0"} detail="This is how many automatic repair passes were applied before the draft was finalized." />
            <TrustMetricCard title="Launcher preset" value={methodology?.launcher_selection ? sentenceCase(methodology.launcher_selection.replace(/_/g, " ")) : "Direct run"} detail="This is the run-scoped AI selection that launched the workflow." />
            <TrustMetricCard title="Workflow AI cost" value={methodology?.actual_estimated_cost != null ? `$${methodology.actual_estimated_cost.toFixed(4)}` : "Unavailable"} detail="OpenAI usage is rolled up from module calls that returned provider usage metadata." />
          </div>
          {reportQualityCheck?.auto_fixes_applied?.length ? (
            <div className="mt-4 rounded-[18px] border border-line bg-surface px-4 py-4">
              <p className="text-sm font-semibold text-foreground">Automatic fixes applied</p>
              <div className="mt-2 space-y-2">
                {reportQualityCheck.auto_fixes_applied.map((item, index) => (
                  <p key={`auto-fix-${index}`} className="text-sm leading-7 text-muted">{item}</p>
                ))}
              </div>
            </div>
          ) : null}
          <div className="mt-4 space-y-3">
            {(reportQualityCheck?.checks ?? []).map((check) => (
              <div key={check.check_id} className="rounded-[18px] border border-line bg-surface px-4 py-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={check.verdict === "pass" ? "accent" : "warning"}>{sentenceCase(check.verdict ?? "warn")}</Badge>
                  {check.auto_fixable ? <Badge tone="neutral">Auto-fixable</Badge> : null}
                  <p className="text-sm font-semibold text-foreground">{check.title}</p>
                </div>
                <p className="mt-2 text-sm leading-7 text-muted">{check.summary}</p>
                {check.detail ? <p className="mt-2 text-sm leading-7 text-foreground">{check.detail}</p> : null}
                {check.fix_suggestion ? <p className="mt-2 text-sm leading-7 text-muted">Next action: {check.fix_suggestion}</p> : null}
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-4">
          <InfoCard title="AI runtime" icon={<Sparkles className="h-4 w-4 text-accent" />} items={runtimeItems} emptyLabel="Launcher AI selection metadata is not available yet." />
          <InfoCard title="Usage and cost" icon={<FileText className="h-4 w-4 text-accent" />} items={[...(usageItems.length > 0 ? usageItems : []), ...(methodology?.cost_notes ?? [])]} emptyLabel="Usage and cost details are not available yet." />
          <InfoCard
            title="Semantic workbook"
            icon={<ShieldCheck className="h-4 w-4 text-accent" />}
            items={semanticPackItems}
            emptyLabel="No semantic workbook metadata was applied to this session."
          />
          <InfoCard
            title="Semantic workbook checks"
            icon={<AlertTriangle className="h-4 w-4 text-warning" />}
            items={semanticPackValidationItems}
            emptyLabel="No semantic workbook validation findings were recorded."
          />
          <InfoCard title="Deterministic boundary" icon={<Scale className="h-4 w-4 text-warning" />} items={methodology?.deterministic_boundary ?? []} emptyLabel="Deterministic boundary notes are not available yet." />
          <InfoCard title="Formula drilldown" icon={<TableProperties className="h-4 w-4 text-accent" />} items={methodology?.formula_drilldown ?? []} emptyLabel="Formula notes are not available yet." />
          <InfoCard
            title="Exports and caveats"
            icon={<FileDown className="h-4 w-4 text-accent" />}
            items={[
              ...exportArtifacts.map((artifact) => `${artifact.format.toUpperCase()} - ${artifact.file_name} - ${formatFileSize(artifact.size_bytes)}`),
              ...followUpChangeNotes,
              ...caveats,
              ...(methodology?.report_qc_summary ?? []),
            ]}
            emptyLabel="No export or caveat metadata is available yet."
          />
        </div>
      </div>

      <div className="rounded-[24px] border border-line bg-white/60 p-5">
        <div className="mb-4 flex items-center gap-2">
          <TableProperties className="h-4 w-4 text-accent" />
          <p className="text-sm font-semibold text-foreground">Evidence appendix</p>
        </div>
        <div className="space-y-4">
          {computedSections.map((section) => (
            <div key={section.section_id} className="rounded-[20px] border border-line bg-surface p-4">
              <p className="text-sm font-semibold text-foreground">{section.title}</p>
              <p className="mt-1 text-sm leading-6 text-muted">{section.question_answered ?? "Section question pending."}</p>
              <div className="mt-3">
                {section.evidence_rows?.length ? <EvidenceTable rows={(section.evidence_rows as RecordRow[]).slice(0, 10)} /> : <p className="text-sm leading-7 text-muted">Evidence rows are not available for this section.</p>}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function TrustMetricCard({ title, value, detail }: { title: string; value: string; detail: string }) {
  return (
    <div className="rounded-[20px] border border-line bg-surface p-4">
      <p className="text-xs uppercase tracking-[0.14em] text-muted">{title}</p>
      <p className="mt-2 text-2xl font-semibold text-foreground">{value}</p>
      <p className="mt-2 text-sm leading-6 text-muted">{detail}</p>
    </div>
  );
}

function EvidenceTable({ rows }: { rows: RecordRow[] }) {
  const columns = useMemo<ColumnDef<RecordRow>[]>(() => Object.keys(rows[0] ?? {}).map((key) => ({ accessorKey: key, header: formatKey(key), cell: ({ getValue }) => formatCellValue(getValue()) })), [rows]);
  // eslint-disable-next-line react-hooks/incompatible-library
  const table = useReactTable({ data: rows, columns, getCoreRowModel: getCoreRowModel() });

  return (
    <div className="overflow-x-auto rounded-[22px] border border-line bg-white">
      <table className="min-w-full text-left text-sm">
        <thead className="bg-surface text-xs uppercase tracking-[0.16em] text-muted">
          {table.getHeaderGroups().map((headerGroup) => (
            <tr key={headerGroup.id}>
              {headerGroup.headers.map((header) => (
                <th key={header.id} className="px-4 py-3 font-medium">{header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}</th>
              ))}
            </tr>
          ))}
        </thead>
        <tbody>
          {table.getRowModel().rows.map((row) => (
            <tr key={row.id} className="border-t border-line/70 align-top">
              {row.getVisibleCells().map((cell) => (
                <td key={cell.id} className="px-4 py-3 text-muted">{flexRender(cell.column.columnDef.cell, cell.getContext())}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function FieldArea({ label, info, children }: { label: string; info: string; children: ReactNode }) {
  return <label className="block space-y-2"><span className="flex items-center gap-2 text-sm font-medium text-foreground">{label}<InfoHint label={label} detail={info} /></span>{children}</label>;
}

function SelectField({ label, value, options, onChange, allowEmpty = false }: { label: string; value: string; options: string[]; onChange: (value: string) => void; allowEmpty?: boolean }) {
  return <FieldArea label={label} info={`Adjust ${label.toLowerCase()} for this section.`}><select value={value} onChange={(event) => onChange(event.target.value)} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20">{allowEmpty ? <option value="">Not selected</option> : null}{options.map((option) => <option key={option} value={option}>{sentenceCase(option)}</option>)}</select></FieldArea>;
}

function InfoCard({ title, icon, items, emptyLabel }: { title: string; icon: ReactNode; items: string[]; emptyLabel: string }) {
  return (
    <div className="rounded-[24px] border border-line bg-white/60 p-5">
      <div className="mb-4 flex items-center gap-2">{icon}<p className="text-sm font-semibold text-foreground">{title}</p></div>
      <div className="space-y-3">{(items.length > 0 ? items : [emptyLabel]).map((item, index) => <p key={`${title}-${index}`} className="text-sm leading-7 text-muted">{item}</p>)}</div>
    </div>
  );
}

export function EmptyState({ title, copy }: { title: string; copy: string }) {
  return <div className="rounded-[22px] border border-dashed border-line-strong bg-surface px-5 py-6"><div className="flex items-center gap-2 text-foreground"><FileText className="h-5 w-5 text-accent" /><p className="text-sm font-semibold">{title}</p></div><p className="mt-3 text-sm leading-7 text-muted">{copy}</p></div>;
}

function normalizeMetricValue(value: unknown): number | null {
  if (typeof value === "number") {
    return value;
  }
  if (typeof value === "string" && value.trim()) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function formatMetricValue(value: number | null | undefined, unit: string | null | undefined) {
  if (value == null || Number.isNaN(value)) {
    return "N/A";
  }
  if (unit === "%" || /percent/i.test(unit ?? "")) {
    return `${value.toFixed(Math.abs(value) >= 100 ? 0 : 1)}%`;
  }
  if (unit === "$" || /currency|usd|dollar/i.test(unit ?? "")) {
    return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2 }).format(value);
  }
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: Math.abs(value) >= 1000 ? 1 : 2 }).format(value);
}

function formatCellValue(value: unknown) {
  if (value == null) {
    return "N/A";
  }
  if (typeof value === "number") {
    return new Intl.NumberFormat("en-US", { maximumFractionDigits: Math.abs(value) >= 100 ? 0 : 2 }).format(value);
  }
  return String(value);
}

function formatKey(value: string) {
  return value.replace(/_/g, " ").replace(/\s+/g, " ").trim().replace(/\b\w/g, (match) => match.toUpperCase());
}
