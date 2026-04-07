"use client";

import { useMemo, useState } from "react";
import { BrainCircuit, CheckCircle2, Lightbulb, RefreshCcw, Sparkles, Target, WandSparkles } from "lucide-react";

import { sentenceCase } from "@/lib/format";
import type {
  ModuleIssue,
  ReportContract,
  ReportIntent,
  ReportMode,
  ReportStoryboard,
  SemanticModel,
  SuggestedReportQuestion,
  StoryboardBlock,
} from "@/lib/types";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

type AudienceOption = "executive" | "operator" | "analyst" | "general";
type AnalysisTypeOption = "summary" | "trend" | "comparison" | "diagnostic" | "monitoring";
type RecommendedVisual = StoryboardBlock["recommended_visual"];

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
const AUDIENCE_OPTIONS: Array<{ value: AudienceOption; label: string; impact: string }> = [
  { value: "executive", label: "Executive", impact: "Compresses the story into high-signal headlines and clearer KPI framing." },
  { value: "operator", label: "Operator", impact: "Keeps more process detail and action-oriented evidence in view." },
  { value: "analyst", label: "Analyst", impact: "Keeps deeper evidence and more diagnostic detail visible." },
  { value: "general", label: "General", impact: "Balances clarity and detail without specializing the tone." },
];
const ANALYSIS_OPTIONS: Array<{ value: AnalysisTypeOption; label: string; impact: string }> = [
  { value: "summary", label: "Summary", impact: "Optimizes for concise overview and headline metrics." },
  { value: "trend", label: "Trend", impact: "Optimizes for changes over time." },
  { value: "comparison", label: "Comparison", impact: "Optimizes for segment-vs-segment differences." },
  { value: "diagnostic", label: "Diagnostic", impact: "Optimizes for root cause and drilldown." },
  { value: "monitoring", label: "Monitoring", impact: "Optimizes for operational watch views and recurring checks." },
];
const REPORT_MODE_OPTIONS: Array<{ value: ReportMode; label: string; impact: string }> = [
  { value: "executive", label: "Executive", impact: "Focuses on decision-grade takeaways, implications, and watchouts with a tighter section budget." },
  { value: "operational", label: "Operational", impact: "Focuses on status, bottlenecks, interventions, and what needs attention now." },
  { value: "analyst", label: "Analyst", impact: "Focuses on richer evidence, driver interpretation, caveats, and next analytical questions." },
];

type DerivedMetricEvidenceCandidate = {
  title?: string | null;
  name?: string | null;
  description?: string | null;
  metric_kind?: string | null;
  metric_id?: string | null;
  formula_kind?: string | null;
  formula_hint?: string | null;
  source_fields?: string[] | null;
  confidence?: string | null;
  unit?: string | null;
  valid_row_count?: number | null;
  excluded_row_count?: number | null;
  aggregation?: string | null;
};

type KPIRegistryCandidate = NonNullable<SemanticModel["kpi_candidates"]>[number] | DerivedMetricEvidenceCandidate;
type KpiEvidenceCandidate = KPIRegistryCandidate;
type SuggestedQuestionCandidate = SuggestedReportQuestion;

function suggestionPriority(suggestion: SuggestedQuestionCandidate): number {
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
}

export interface ReportContractConfirmPayload {
  operator_question?: string;
  decision_summary?: string;
  story_title?: string;
  subtitle?: string | null;
  audience?: AudienceOption;
  report_mode?: ReportMode;
  analysis_type?: AnalysisTypeOption;
  primary_metric_kind?: string | null;
  primary_metric_id?: string | null;
  primary_formula_hint?: string | null;
  primary_metric_unit?: string | null;
  follow_up_answers?: Record<string, string>;
  caveats?: string[];
  blocks?: StoryboardBlock[];
}

export interface ReportContractStepProps {
  semanticModel?: SemanticModel | null;
  reportIntent?: ReportIntent | null;
  reportStoryboard?: ReportStoryboard | null;
  reportContract?: ReportContract | null;
  moduleIssue?: ModuleIssue | null;
  prompt: string;
  isQuestionStale?: boolean;
  isBuildingSemanticModel: boolean;
  isBuildingReportContract: boolean;
  isConfirmingReportContract?: boolean;
  reportContractPollMessage?: string | null;
  isActive: boolean;
  onPromptChange: (prompt: string) => void;
  onRegenerateDraft: () => Promise<void>;
  onRegenerateSuggestions: () => Promise<void>;
  onConfirmContract: (payload: ReportContractConfirmPayload) => Promise<void>;
  onContinue?: () => void;
  onResetFromQuestion?: () => void;
}

type ContractMetricMeta = {
  primary_metric_kind?: string | null;
  primary_metric_id?: string | null;
  primary_formula_hint?: string | null;
  primary_metric_unit?: string | null;
};

export function ReportContractStep(props: ReportContractStepProps) {
  return <ReportContractEditor {...props} />;
}

function ReportContractEditor({
  semanticModel,
  reportIntent,
  reportStoryboard,
  reportContract,
  moduleIssue,
  prompt,
  isQuestionStale: shellQuestionStale,
  isBuildingSemanticModel,
  isBuildingReportContract,
  isConfirmingReportContract = false,
  reportContractPollMessage,
  isActive,
  onPromptChange,
  onRegenerateDraft,
  onRegenerateSuggestions,
  onConfirmContract,
  onContinue,
  onResetFromQuestion,
}: ReportContractStepProps) {
  const measures = useMemo(() => semanticModel?.measures?.map((field) => field.name) ?? [], [semanticModel?.measures]);
  const dimensions = useMemo(() => semanticModel?.dimensions?.map((field) => field.name) ?? [], [semanticModel?.dimensions]);
  const timeFields = useMemo(() => semanticModel?.time_fields?.map((field) => field.name) ?? [], [semanticModel?.time_fields]);
  const typedReportContract = reportContract as (ReportContract & ContractMetricMeta) | null;
  const typedReportStoryboard = reportStoryboard as (ReportStoryboard & ContractMetricMeta) | null;
  const contractStatus = reportContract?.status ?? reportStoryboard?.status ?? reportIntent?.status ?? "pending";
  const operatorQuestion = reportIntent?.operator_question ?? reportContract?.business_question ?? prompt;
  const currentDraftQuestion = (reportContract?.raw_prompt ?? reportIntent?.raw_prompt ?? "").trim();
  const normalizedPrompt = prompt.trim();
  const isQuestionStale =
    shellQuestionStale ?? (isBuildingReportContract || (Boolean(normalizedPrompt) && Boolean(currentDraftQuestion) && normalizedPrompt !== currentDraftQuestion));
  const domainResolutionSummary =
    (reportIntent as ReportIntent & { domain_resolution_summary?: string | null } | null)?.domain_resolution_summary
    ?? (reportContract as (ReportContract & { domain_resolution_summary?: string | null }) | null)?.domain_resolution_summary
    ?? null;
  const semanticExplainer =
    reportIntent?.semantic_model_explainer ??
    `${domainResolutionSummary ? `${domainResolutionSummary} ` : ""}${
      semanticModel
        ? `For this dataset, the semantic model says each row represents ${sentenceCase(semanticModel.grain)}. It does not change the data. It translates the cleaned working layer into KPIs and visuals, and tells Module 4 which fields are safe to count, group, and trend.`
        : "The semantic model is the system's structured understanding of the cleaned working layer. It does not change the dataset. It translates the cleaned working layer into KPIs and visuals for Module 4."
    }`;
  const fallbackStoryTitle =
    reportStoryboard?.story_title ??
    reportContract?.story_title ??
    reportIntent?.decision_summary ??
    reportContract?.decision_summary ??
    operatorQuestion;

  const [decisionSummary, setDecisionSummary] = useState(reportIntent?.decision_summary ?? reportContract?.decision_summary ?? "");
  const [storyTitle, setStoryTitle] = useState(fallbackStoryTitle);
  const [subtitle, setSubtitle] = useState(reportStoryboard?.subtitle ?? "");
  const [audience, setAudience] = useState<AudienceOption>(reportIntent?.audience ?? reportContract?.audience ?? "general");
  const [reportMode, setReportMode] = useState<ReportMode>(reportStoryboard?.report_mode ?? reportContract?.report_mode ?? "executive");
  const [analysisType, setAnalysisType] = useState<AnalysisTypeOption>(reportIntent?.analysis_type ?? reportContract?.analysis_type ?? "summary");
  const [blocks, setBlocks] = useState<StoryboardBlock[]>(reportStoryboard?.blocks ?? reportContract?.analysis_blocks ?? []);
  const [followUpAnswers, setFollowUpAnswers] = useState<Record<string, string>>(reportStoryboard?.follow_up_answers ?? reportContract?.follow_up_answers ?? {});
  const [caveatsText, setCaveatsText] = useState((reportStoryboard?.caveats ?? reportContract?.caveats ?? []).join("\n"));
  const [decisionSummaryDirty, setDecisionSummaryDirty] = useState(false);
  const [storyTitleDirty, setStoryTitleDirty] = useState(false);
  const [subtitleDirty, setSubtitleDirty] = useState(false);
  const [audienceDirty, setAudienceDirty] = useState(false);
  const [reportModeDirty, setReportModeDirty] = useState(false);
  const [analysisTypeDirty, setAnalysisTypeDirty] = useState(false);
  const [blocksDirty, setBlocksDirty] = useState(false);
  const [followUpAnswersDirty, setFollowUpAnswersDirty] = useState(false);
  const [caveatsDirty, setCaveatsDirty] = useState(false);

  const derivedKpiEvidence = useMemo(() => buildDerivedKpiEvidence(prompt, semanticModel ?? null), [prompt, semanticModel]);
  const effectiveDecisionSummary = decisionSummaryDirty ? decisionSummary : reportIntent?.decision_summary ?? reportContract?.decision_summary ?? "";
  const effectiveStoryTitle = storyTitleDirty ? storyTitle : fallbackStoryTitle;
  const effectiveSubtitle = subtitleDirty ? subtitle : typedReportStoryboard?.subtitle ?? "";
  const effectiveAudience = audienceDirty ? audience : reportIntent?.audience ?? reportContract?.audience ?? "general";
  const effectiveReportMode = reportModeDirty ? reportMode : typedReportStoryboard?.report_mode ?? reportContract?.report_mode ?? "executive";
  const effectiveAnalysisType = analysisTypeDirty ? analysisType : reportIntent?.analysis_type ?? reportContract?.analysis_type ?? "summary";
  const effectiveBlocks = blocksDirty ? blocks : typedReportStoryboard?.blocks ?? reportContract?.analysis_blocks ?? [];
  const effectiveFollowUpAnswers = followUpAnswersDirty ? followUpAnswers : typedReportStoryboard?.follow_up_answers ?? reportContract?.follow_up_answers ?? {};
  const effectiveCaveatsText = caveatsDirty ? caveatsText : (typedReportStoryboard?.caveats ?? reportContract?.caveats ?? []).join("\n");
  const unansweredFollowUps = (reportStoryboard?.follow_up_questions ?? reportContract?.follow_up_questions ?? []).filter(
    (question) => !(effectiveFollowUpAnswers[question] ?? "").trim(),
  );
  const isPreparing = isBuildingSemanticModel || isBuildingReportContract;
  const hasDraft = effectiveBlocks.length > 0 && contractStatus !== "drafting";
  const hasConfirmed = contractStatus === "confirmed";
  const audienceImpact = AUDIENCE_OPTIONS.find((option) => option.value === effectiveAudience)?.impact ?? "Audience not selected.";
  const reportModeImpact = REPORT_MODE_OPTIONS.find((option) => option.value === effectiveReportMode)?.impact ?? "Report mode not selected.";
  const analysisImpact = ANALYSIS_OPTIONS.find((option) => option.value === effectiveAnalysisType)?.impact ?? "Analysis type not selected.";
  const primaryBlock = effectiveBlocks[0] ?? null;
  const primaryMetricKind = typedReportContract?.primary_metric_kind ?? primaryBlock?.metric_kind ?? null;
  const primaryMetricId = typedReportContract?.primary_metric_id ?? primaryBlock?.metric_id ?? null;
  const primaryFormulaHint = typedReportContract?.primary_formula_hint ?? primaryBlock?.formula_hint ?? null;
  const primaryMetricUnit = typedReportContract?.primary_metric_unit ?? primaryBlock?.unit ?? null;
  const preferredPlannerProvider = reportIntent?.preferred_strategy_provider ?? reportContract?.preferred_strategy_provider ?? null;
  const preferredPlannerModel = reportIntent?.preferred_strategy_model ?? reportContract?.preferred_strategy_model ?? null;
  const plannerProvider = reportIntent?.strategy_provider ?? reportContract?.strategy_provider ?? null;
  const plannerModel = reportIntent?.strategy_model ?? reportContract?.strategy_model ?? null;
  const plannerFallbackReason = reportIntent?.strategy_fallback_reason ?? reportContract?.strategy_fallback_reason ?? null;
  const plannerRetryHint = reportIntent?.strategy_retry_hint ?? reportContract?.strategy_retry_hint ?? null;
  const plannerCost = reportIntent?.strategy_estimated_cost_usd ?? reportContract?.strategy_estimated_cost_usd ?? null;
  const suggestedQuestions = useMemo(
    () => {
      const candidates = [
        ...((((reportIntent as Record<string, unknown> | null | undefined)?.question_opportunities as SuggestedQuestionCandidate[] | undefined) ?? [])),
        ...((((reportContract as Record<string, unknown> | null | undefined)?.question_opportunities as SuggestedQuestionCandidate[] | undefined) ?? [])),
        ...(((reportIntent?.suggested_questions as SuggestedQuestionCandidate[] | undefined) ?? [])),
        ...(((reportContract?.suggested_questions as SuggestedQuestionCandidate[] | undefined) ?? [])),
      ];
      const deduped = new Map<string, { suggestion: SuggestedQuestionCandidate; priority: number }>();
      for (const suggestion of candidates) {
        const question = suggestion.question.trim();
        if (!question) {
          continue;
        }
        const key = question.toLowerCase();
        const priority = suggestionPriority(suggestion);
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
        .map((entry) => entry.suggestion)
        .slice(0, 4);
    },
    [reportContract, reportIntent],
  );
  const hasBackendSuggestions = suggestedQuestions.length > 0;
  const confirmDisabled =
    isPreparing ||
    isConfirmingReportContract ||
    isQuestionStale ||
    !hasDraft ||
    !operatorQuestion.trim() ||
    !effectiveStoryTitle.trim() ||
    contractStatus === "blocked" ||
    unansweredFollowUps.length > 0;

  function handleResetFromQuestion() {
    setDecisionSummary(reportIntent?.decision_summary ?? reportContract?.decision_summary ?? "");
    setStoryTitle(fallbackStoryTitle);
    setSubtitle(reportStoryboard?.subtitle ?? "");
    setAudience(reportIntent?.audience ?? reportContract?.audience ?? "general");
    setReportMode(reportStoryboard?.report_mode ?? reportContract?.report_mode ?? "executive");
    setAnalysisType(reportIntent?.analysis_type ?? reportContract?.analysis_type ?? "summary");
    setBlocks(reportStoryboard?.blocks ?? reportContract?.analysis_blocks ?? []);
    setFollowUpAnswers(reportStoryboard?.follow_up_answers ?? reportContract?.follow_up_answers ?? {});
    setCaveatsText((reportStoryboard?.caveats ?? reportContract?.caveats ?? []).join("\n"));
    setDecisionSummaryDirty(false);
    setStoryTitleDirty(false);
    setSubtitleDirty(false);
    setAudienceDirty(false);
    setReportModeDirty(false);
    setAnalysisTypeDirty(false);
    setBlocksDirty(false);
    setFollowUpAnswersDirty(false);
    setCaveatsDirty(false);
    onResetFromQuestion?.();
  }

  async function handleConfirm() {
    await onConfirmContract({
      operator_question: operatorQuestion.trim(),
      decision_summary: effectiveDecisionSummary.trim() || operatorQuestion.trim(),
      story_title: effectiveStoryTitle.trim(),
      subtitle: effectiveSubtitle.trim() || null,
      audience: effectiveAudience,
      report_mode: effectiveReportMode,
      analysis_type: effectiveAnalysisType,
      primary_metric_kind: primaryMetricKind,
      primary_metric_id: primaryMetricId,
      primary_formula_hint: primaryFormulaHint,
      primary_metric_unit: primaryMetricUnit,
      follow_up_answers: Object.fromEntries(Object.entries(effectiveFollowUpAnswers).map(([key, value]) => [key, value.trim()])),
      caveats: effectiveCaveatsText.split(/\r?\n/).map((line) => line.trim()).filter(Boolean),
      blocks: effectiveBlocks,
    });
  }

  function handleSuggestedQuestionSelect(suggestion: SuggestedQuestionCandidate) {
    onPromptChange(suggestion.question);
    setDecisionSummary(suggestion.default_decision_summary);
    setDecisionSummaryDirty(true);
    setStoryTitle(suggestion.default_story_title);
    setStoryTitleDirty(true);
    setAnalysisType(suggestion.default_analysis_type as AnalysisTypeOption);
    setAnalysisTypeDirty(true);
    setReportMode(suggestion.default_report_mode ?? "executive");
    setReportModeDirty(true);
  }

  return (
    <Card
      data-testid="report-contract-root"
      className={`space-y-6 p-7 transition duration-300 ${isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""}`}
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Step 3</p>
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <h2 className="section-title text-3xl text-foreground">Define the report</h2>
              <InfoHint label="Define report" detail="Module 3 turns the cleaned working layer into a report intent and storyboard. It does not change the data. It defines what Module 4 must answer and how the report should be structured." />
            </div>
            <p className="max-w-4xl text-sm leading-7 text-muted">Start with the operator question, review what the system heard, answer any focused follow-ups, then confirm the sections Module 4 should build.</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button data-testid="regenerate-report-contract" onClick={() => void onRegenerateDraft()} disabled={isPreparing || !prompt.trim()} variant="secondary">
            {isPreparing ? "Drafting..." : "Regenerate draft"}
          </Button>
          <Button data-testid="reset-report-contract" onClick={handleResetFromQuestion} disabled={isPreparing || isQuestionStale || (!decisionSummaryDirty && !storyTitleDirty && !subtitleDirty && !audienceDirty && !reportModeDirty && !analysisTypeDirty && !blocksDirty && !followUpAnswersDirty && !caveatsDirty)} variant="secondary">
            Reset from question
          </Button>
        </div>
      </div>

      {isQuestionStale ? (
        <div className="rounded-[22px] border border-warning/30 bg-warning-soft/35 px-4 py-3">
          <div className="flex items-start gap-3">
            <RefreshCcw className="mt-1 h-4 w-4 animate-spin text-warning" />
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <p className="text-sm font-semibold text-foreground">
                  {isBuildingReportContract ? "Refreshing draft from updated question..." : "Draft is stale because the question changed."}
                </p>
                <InfoHint label="Question-first drafting" detail="This question owns the report draft. When it changes, the storyboard refreshes from the latest semantic interpretation of the cleaned working layer." />
              </div>
              <p className="text-sm leading-6 text-muted">{reportContractPollMessage ?? "Module 3 will re-interpret the question, then refresh the decision summary, story title, and storyboard blocks."}</p>
            </div>
          </div>
        </div>
      ) : null}

      {(isPreparing || isConfirmingReportContract) ? (
        <div className="rounded-[22px] border border-accent/30 bg-accent-soft/30 px-4 py-3">
          <div className="flex items-start gap-3">
            <RefreshCcw className="mt-1 h-4 w-4 animate-spin text-accent" />
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <p className="text-sm font-semibold text-foreground">{isConfirmingReportContract ? "Confirming storyboard" : "Drafting report intent and storyboard"}</p>
                <InfoHint label="Long-running planning" detail="The local planning model is interpreting the working layer and validating the storyboard. Local runs can take a while." />
              </div>
              <p className="text-sm leading-6 text-muted">{reportContractPollMessage ?? (isConfirmingReportContract ? "Validating sections, fields, and follow-up answers." : "Reading the working layer and preparing the draft.")}</p>
            </div>
          </div>
        </div>
      ) : null}

      {moduleIssue ? <div className="rounded-[22px] border border-warning/30 bg-warning-soft/35 px-4 py-4 text-sm leading-6 text-muted"><p className="font-semibold text-foreground">{moduleIssue.message}</p>{moduleIssue.retry_hint ? <p className="mt-1">{moduleIssue.retry_hint}</p> : null}</div> : null}

      <div className="grid gap-4 xl:grid-cols-[0.96fr_1.04fr]">
        <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
          <div className="flex items-center gap-2"><p className="text-sm font-semibold text-foreground">Context</p><InfoHint label="Context" detail="The semantic model is the system's structured understanding of the cleaned working layer. It tells Module 4 what is safe to count, group, and trend." /></div>
          <div className="rounded-[20px] border border-line bg-surface px-4 py-3 text-sm leading-6 text-muted">{semanticExplainer}</div>
          {plannerProvider ? (
            <div className="rounded-[20px] border border-line bg-surface px-4 py-3 text-sm leading-6 text-muted">
              <p className="font-semibold text-foreground">Planning runtime</p>
              <p className="mt-1">{`Effective: ${plannerProvider} / ${plannerModel ?? "default model"}`}</p>
              {preferredPlannerProvider ? (
                <p className="mt-1">{`Requested: ${preferredPlannerProvider} / ${preferredPlannerModel ?? "default model"}`}</p>
              ) : null}
              {plannerFallbackReason ? <p className="mt-1">{plannerFallbackReason}</p> : null}
              {plannerRetryHint ? <p className="mt-1">{plannerRetryHint}</p> : null}
              {plannerCost != null ? <p className="mt-1">{`Estimated cost so far: $${plannerCost.toFixed(4)}`}</p> : null}
            </div>
          ) : null}
          <div className="grid gap-3 md:grid-cols-2">
            <MetricCard label="Entity" value={semanticModel ? sentenceCase(semanticModel.entity_name) : "Pending"} />
            <MetricCard label="Grain" value={semanticModel ? sentenceCase(semanticModel.grain) : "Pending"} />
            <MetricCard label="Measures" value={semanticModel ? `${measures.length}` : "Pending"} />
            <MetricCard label="Time fields" value={semanticModel ? `${timeFields.length}` : "Pending"} />
          </div>
          <InfoList
            title="Derived KPI evidence"
            icon={<Sparkles className="h-4 w-4 text-accent" />}
            items={derivedKpiEvidence}
            emptyLabel="No derived KPI candidate matches this question yet."
          />
          <InfoList title="What I heard" icon={<Target className="h-4 w-4 text-accent" />} items={reportIntent?.what_i_heard ?? reportContract?.what_i_heard ?? []} emptyLabel="The planner has not described the ask yet." />
          <InfoList title="What will be built" icon={<Sparkles className="h-4 w-4 text-accent" />} items={reportIntent?.what_will_be_built ?? reportContract?.what_will_be_built ?? []} emptyLabel="The planner has not described the report build yet." />
          <InfoList title="What still needs your answer" icon={<WandSparkles className="h-4 w-4 text-warning" />} items={reportIntent?.what_still_needs_your_answer ?? reportContract?.what_still_needs_your_answer ?? []} emptyLabel="No extra answers are required right now." />
          <details className="rounded-[22px] border border-line bg-surface p-4" data-testid="contract-advanced-evidence">
            <summary className="cursor-pointer list-none">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2"><BrainCircuit className="h-4 w-4 text-accent" /><p className="text-sm font-semibold text-foreground">Advanced evidence</p><InfoHint label="Advanced evidence" detail="These are the semantic clues behind the storyboard. They are useful evidence, but not the main operator workflow." /></div>
                <span className="text-xs uppercase tracking-[0.16em] text-muted">Collapsed by default</span>
              </div>
            </summary>
            <div className="mt-4 grid gap-3 md:grid-cols-2">
              <InfoList title="Measures" icon={<Target className="h-4 w-4 text-accent" />} items={measures} emptyLabel="No measures inferred." />
              <InfoList title="Dimensions" icon={<Target className="h-4 w-4 text-accent" />} items={dimensions} emptyLabel="No dimensions inferred." />
              <InfoList title="Assumptions" icon={<Lightbulb className="h-4 w-4 text-warning" />} items={semanticModel?.assumptions ?? []} emptyLabel="No assumptions recorded." />
              <InfoList title="Warnings" icon={<BrainCircuit className="h-4 w-4 text-warning" />} items={semanticModel?.warnings ?? []} emptyLabel="No semantic warnings were raised." />
            </div>
          </details>
        </div>

        <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
          <div className="rounded-[20px] border border-accent/20 bg-accent-soft/25 px-4 py-3 text-sm leading-6 text-muted">
            The question box is the source of truth. Module 3 translates that ask into KPIs, visuals, and storyboard sections using the cleaned working layer.
          </div>
          <FieldArea label="What do you want the report to answer?" info="This is the main operator question. The storyboard below should break it into concrete answer sections.">
            <div className="mb-3 flex flex-col gap-2 lg:flex-row lg:items-start lg:justify-between">
              <div className="space-y-1">
                <p className="text-xs uppercase tracking-[0.16em] text-muted">Backend-generated questions</p>
                <p className="text-sm leading-6 text-muted">
                  The planner should propose four grounded questions. Pick one, or refresh the batch if the options
                  are not the right fit.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone="neutral">{`${suggestedQuestions.length} question${suggestedQuestions.length === 1 ? "" : "s"}`}</Badge>
                <Button type="button" variant="secondary" onClick={() => void onRegenerateSuggestions()} disabled={isPreparing} data-testid="regenerate-suggested-questions">
                  {isPreparing ? "Refreshing..." : hasBackendSuggestions ? "Refresh questions" : "Generate questions"}
                </Button>
              </div>
            </div>
            {hasBackendSuggestions ? (
              <div className="mb-3 grid gap-3">
                {suggestedQuestions.map((suggestion) => {
                  const reportModeLabel = sentenceCase(suggestion.default_report_mode ?? "executive");
                  const analysisTypeLabel = sentenceCase(suggestion.default_analysis_type ?? "summary");
                  const confidenceLabel = sentenceCase(suggestion.grounding_confidence ?? "medium");
                  const metricLabel = suggestion.evidence_metric_id
                    ? suggestion.evidence_metric_id
                    : suggestion.uses_derived_metric
                      ? "Derived KPI"
                      : "Direct fields";
                  const evidenceFields = suggestion.evidence_fields?.length ? suggestion.evidence_fields.join(", ") : "No evidence fields recorded";
                  return (
                    <button
                      key={suggestion.question}
                      type="button"
                      onClick={() => handleSuggestedQuestionSelect(suggestion)}
                      className="rounded-[18px] border border-line bg-white px-4 py-3 text-left transition hover:border-accent/40 hover:bg-accent-soft/20"
                      data-testid={`suggested-question-${normalizeText(suggestion.question).replace(/\s+/g, "-")}`}
                    >
                      <div className="space-y-3">
                        <div className="flex items-start justify-between gap-3">
                          <div className="space-y-1">
                            <p className="text-sm font-semibold text-foreground">{suggestion.question}</p>
                            <p className="text-sm leading-6 text-muted">{suggestion.why_it_matters}</p>
                          </div>
                          <div className="flex flex-col items-end gap-2">
                            <Badge tone="neutral">{analysisTypeLabel}</Badge>
                            <Badge tone={suggestion.uses_derived_metric ? "accent" : "neutral"}>
                              {suggestion.uses_derived_metric ? "Derived KPI" : "Direct fields"}
                            </Badge>
                          </div>
                        </div>
                        <div className="grid gap-2 md:grid-cols-2">
                          <MiniDetail label="Default story title" value={suggestion.default_story_title} />
                          <MiniDetail label="Decision summary" value={suggestion.default_decision_summary} />
                        </div>
                        <div className="flex flex-wrap gap-2">
                          <Badge tone="accent">{`Mode: ${reportModeLabel}`}</Badge>
                          <Badge tone="neutral">{`Confidence: ${confidenceLabel}`}</Badge>
                          <Badge tone="neutral">{`Evidence: ${metricLabel}`}</Badge>
                        </div>
                        <p className="text-xs leading-5 text-muted">{buildSuggestionGroundingLine(suggestion)}</p>
                        <p className="text-xs leading-5 text-muted">{`Evidence fields: ${evidenceFields}`}</p>
                      </div>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="mb-3 rounded-[18px] border border-dashed border-line bg-white/70 px-4 py-3 text-sm leading-6 text-muted">
                No backend questions have arrived yet. Refresh the batch to ask the planner for grounded suggestions.
              </div>
            )}
            <textarea data-testid="contract-question-prompt" value={prompt} onChange={(event) => onPromptChange(event.target.value)} className="min-h-28 w-full rounded-[18px] border border-line bg-surface px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" />
          </FieldArea>
          <FieldArea label="Decision summary" info="This is the concise summary of what the operator should learn or decide from the report.">
            <textarea data-testid="storyboard-decision-summary" value={effectiveDecisionSummary} onChange={(event) => { setDecisionSummary(event.target.value); setDecisionSummaryDirty(true); }} className="min-h-24 w-full rounded-[18px] border border-line bg-surface px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" />
          </FieldArea>
          <div className="grid gap-3 md:grid-cols-2">
            <FieldArea label="Story title" info="This becomes the main report title in Module 4."><input data-testid="storyboard-title" value={effectiveStoryTitle} onChange={(event) => { setStoryTitle(event.target.value); setStoryTitleDirty(true); }} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
            <FieldArea label="Subtitle" info="Use this to clarify scope or time horizon when needed."><input data-testid="storyboard-subtitle" value={effectiveSubtitle} onChange={(event) => { setSubtitle(event.target.value); setSubtitleDirty(true); }} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
            <SelectField label="Audience" info="Audience changes how much detail Module 4 should expose." value={effectiveAudience} onChange={(value) => { setAudience(value as AudienceOption); setAudienceDirty(true); }} options={AUDIENCE_OPTIONS.map((option) => ({ value: option.value, label: option.label }))} testId="contract-audience" />
            <SelectField label="Report mode" info="Report mode changes the structure and decision lens of the final report." value={effectiveReportMode} onChange={(value) => { setReportMode(value as ReportMode); setReportModeDirty(true); }} options={REPORT_MODE_OPTIONS.map((option) => ({ value: option.value, label: option.label }))} testId="contract-report-mode" />
            <SelectField label="Analysis type" info="Analysis type changes the dominant reasoning mode of the final report." value={effectiveAnalysisType} onChange={(value) => { setAnalysisType(value as AnalysisTypeOption); setAnalysisTypeDirty(true); }} options={ANALYSIS_OPTIONS.map((option) => ({ value: option.value, label: option.label }))} testId="contract-analysis-type" />
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <SimpleCard title="Audience impact" body={audienceImpact} />
            <SimpleCard title="Mode impact" body={reportModeImpact} />
            <SimpleCard title="Analysis impact" body={analysisImpact} />
          </div>

          <details className="space-y-3 rounded-[22px] border border-line bg-surface p-4" data-testid="storyboard-advanced-controls">
            <summary className="cursor-pointer list-none">
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2"><p className="text-sm font-semibold text-foreground">Advanced storyboard controls</p><InfoHint label="Advanced storyboard controls" detail="Use this when the default question-first draft is close, but you need to adjust exact sections, visuals, or caveats before confirmation." /></div>
                <span className="text-xs uppercase tracking-[0.16em] text-muted">Collapsed by default</span>
              </div>
            </summary>
            <div className="mt-4 space-y-3">
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm leading-6 text-muted">Each block answers one part of the report ask. Module 4 will compile one report section per confirmed block.</p>
                <Button
                  variant="secondary"
                  onClick={() => {
                    setBlocks([
                      ...effectiveBlocks,
                      {
                        block_id: `manual-${effectiveBlocks.length + 1}`,
                        title: `Section ${effectiveBlocks.length + 1}`,
                        question_answered: operatorQuestion || "New section",
                        primary_measure: measures[0] ?? "record_count",
                        recommended_visual: "standard_table",
                        selection_reason: "Manual storyboard section added by the operator.",
                        status: "draft",
                      },
                    ]);
                    setBlocksDirty(true);
                  }}
                >
                  Add section
                </Button>
              </div>
              {effectiveBlocks.length > 0 ? effectiveBlocks.map((block, index) => (
                <BlockEditor
                  key={block.block_id}
                  block={block}
                  measures={measures}
                  dimensions={dimensions}
                  timeFields={timeFields}
                  onChange={(patch) => {
                    setBlocks(effectiveBlocks.map((item, itemIndex) => (itemIndex === index ? { ...item, ...patch } : item)));
                    setBlocksDirty(true);
                  }}
                  onRemove={effectiveBlocks.length > 1 ? () => {
                    setBlocks(effectiveBlocks.filter((_, itemIndex) => itemIndex !== index));
                    setBlocksDirty(true);
                  } : undefined}
                />
              )) : <div className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">No storyboard sections exist yet. Regenerate the draft or add a section manually.</div>}

              <FieldArea label="Caveats" info="Caveats stay attached to the report so Module 4 does not overstate certainty or coverage.">
                <textarea data-testid="contract-caveats" value={effectiveCaveatsText} onChange={(event) => { setCaveatsText(event.target.value); setCaveatsDirty(true); }} className="min-h-24 w-full rounded-[18px] border border-line bg-surface px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" />
              </FieldArea>
            </div>
          </details>

          {(reportStoryboard?.follow_up_questions ?? reportContract?.follow_up_questions ?? []).length > 0 ? (
            <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4">
              <div className="flex items-center gap-2"><WandSparkles className="h-4 w-4 text-warning" /><p className="text-sm font-semibold text-foreground">What still needs your answer</p><InfoHint label="Follow-up questions" detail="These answers are required before the storyboard can be confirmed cleanly." /></div>
              {(reportStoryboard?.follow_up_questions ?? reportContract?.follow_up_questions ?? []).map((question) => (
                <FieldArea key={question} label={question} info="Answer this so the storyboard can be confirmed."><input value={effectiveFollowUpAnswers[question] ?? ""} onChange={(event) => { setFollowUpAnswers({ ...effectiveFollowUpAnswers, [question]: event.target.value }); setFollowUpAnswersDirty(true); }} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
              ))}
              {unansweredFollowUps.length > 0 ? <div className="rounded-[20px] border border-warning/30 bg-warning-soft/35 px-4 py-3 text-sm leading-6 text-muted">{`${unansweredFollowUps.length} follow-up question${unansweredFollowUps.length === 1 ? "" : "s"} still need answers before confirmation.`}</div> : null}
            </div>
          ) : null}

          <div className="grid gap-3 md:grid-cols-2">
            <InfoList title="Quality notes" icon={<Lightbulb className="h-4 w-4 text-accent" />} items={reportStoryboard?.quality_notes ?? reportContract?.quality_notes ?? []} emptyLabel="No extra quality notes were recorded." />
            <InfoList
              title="Status"
              icon={<CheckCircle2 className="h-4 w-4 text-accent" />}
              items={[
                hasConfirmed
                  ? "Confirmed. Module 4 is unlocked."
                  : contractStatus === "needs_input"
                    ? "Needs input before the storyboard is safe to confirm."
                    : contractStatus === "blocked"
                      ? "Blocked. Retry the draft after the planner issue is resolved."
                      : isQuestionStale
                        ? "Draft is stale until the updated question is replanned."
                        : "Draft ready for review.",
              ]}
              emptyLabel="Status pending."
            />
          </div>

          <div className="flex flex-wrap gap-3">
            {!hasConfirmed ? <Button data-testid="confirm-report-contract" onClick={() => void handleConfirm()} disabled={confirmDisabled}>{isConfirmingReportContract ? "Confirming..." : "Confirm storyboard"}</Button> : null}
            {hasConfirmed && onContinue ? <Button data-testid="continue-to-report" variant="secondary" onClick={() => void onContinue()}>Continue to report</Button> : null}
          </div>
        </div>
      </div>
    </Card>
  );
}

export const IntentStep = ReportContractStep;

function BlockEditor({ block, measures, dimensions, timeFields, onChange, onRemove }: { block: StoryboardBlock; measures: string[]; dimensions: string[]; timeFields: string[]; onChange: (patch: Partial<StoryboardBlock>) => void; onRemove?: () => void }) {
  return (
    <div className="rounded-[20px] border border-line bg-white/75 p-4" data-testid={`storyboard-block-${block.block_id}`}>
      <div className="flex items-center justify-between gap-3"><div className="flex items-center gap-2"><p className="text-sm font-semibold text-foreground">{block.title || "Storyboard section"}</p><Badge tone={block.status === "confirmed" ? "accent" : block.status === "needs_input" ? "warning" : "neutral"}>{sentenceCase(block.status ?? "draft")}</Badge></div>{onRemove ? <Button variant="secondary" onClick={onRemove}>Remove</Button> : null}</div>
      <div className="mt-4 grid gap-3 md:grid-cols-2">
        <FieldArea label="Section title" info="This becomes the section heading in Module 4."><input value={block.title} onChange={(event) => onChange({ title: event.target.value })} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
        <FieldArea label="Question answered" info="Describe the exact answer this section should deliver."><input value={block.question_answered} onChange={(event) => onChange({ question_answered: event.target.value })} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
        <SelectField label="Primary measure" info="This is the main value the section will count or aggregate." value={block.primary_measure ?? ""} onChange={(value) => onChange({ primary_measure: value || null })} options={uniqueOptions(["record_count", ...measures]).map((value) => ({ value, label: value }))} allowEmpty testId={`storyboard-primary-measure-${block.block_id}`} />
        <SelectField label="Comparison measure" info="Use only when the section needs a second metric." value={block.comparison_measure ?? ""} onChange={(value) => onChange({ comparison_measure: value || null })} options={uniqueOptions(measures).map((value) => ({ value, label: value }))} allowEmpty testId={`storyboard-comparison-measure-${block.block_id}`} />
        <SelectField label="Grouping dimension" info="This is the main grouping or segment field." value={block.grouping_dimension ?? ""} onChange={(value) => onChange({ grouping_dimension: value || null })} options={uniqueOptions(dimensions).map((value) => ({ value, label: value }))} allowEmpty testId={`storyboard-grouping-dimension-${block.block_id}`} />
        <SelectField label="Breakout dimension" info="Use this when the section needs a nested breakdown." value={block.breakout_dimension ?? ""} onChange={(value) => onChange({ breakout_dimension: value || null })} options={uniqueOptions(dimensions).map((value) => ({ value, label: value }))} allowEmpty testId={`storyboard-breakout-dimension-${block.block_id}`} />
        <SelectField label="Time field" info="Choose a time field when the section should show a trend." value={block.time_field ?? ""} onChange={(value) => onChange({ time_field: value || null })} options={uniqueOptions(timeFields).map((value) => ({ value, label: value }))} allowEmpty testId={`storyboard-time-field-${block.block_id}`} />
        <SelectField label="Recommended visual" info="This is the chart or table Module 4 should prefer for this section." value={block.recommended_visual} onChange={(value) => onChange({ recommended_visual: value as RecommendedVisual })} options={VISUAL_OPTIONS.map((value) => ({ value, label: value }))} testId={`storyboard-visual-${block.block_id}`} />
        <FieldArea label="Top N" info="Use Top N only for ranked comparison sections."><input type="number" min={1} max={25} value={block.top_n ?? ""} onChange={(event) => onChange({ top_n: event.target.value ? Number(event.target.value) : null })} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
        <FieldArea label="Selection reason" info="Explain why this section, measure, and visual are the right fit."><textarea value={block.selection_reason} onChange={(event) => onChange({ selection_reason: event.target.value })} className="min-h-24 w-full rounded-[18px] border border-line bg-white px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20" /></FieldArea>
      </div>
    </div>
  );
}

function FieldArea({ label, info, children }: { label: string; info: string; children: React.ReactNode }) {
  return <label className="block space-y-2"><span className="flex items-center gap-2 text-sm font-medium text-foreground">{label}<InfoHint label={label} detail={info} /></span>{children}</label>;
}

function SelectField({ label, info, value, onChange, options, allowEmpty = false, testId }: { label: string; info: string; value: string; onChange: (value: string) => void; options: Array<{ value: string; label: string }>; allowEmpty?: boolean; testId?: string }) {
  return <FieldArea label={label} info={info}><select data-testid={testId} value={value} onChange={(event) => onChange(event.target.value)} className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20">{allowEmpty ? <option value="">Not selected</option> : null}{options.map((option) => <option key={option.value} value={option.value}>{sentenceCase(option.label)}</option>)}</select></FieldArea>;
}

function MetricCard({ label, value }: { label: string; value: string }) {
  return <div className="rounded-[20px] border border-line bg-surface px-4 py-3"><p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p><p className="mt-2 text-xl font-semibold text-foreground">{value}</p></div>;
}

function SimpleCard({ title, body }: { title: string; body: string }) {
  return <div className="rounded-[20px] border border-line bg-surface px-4 py-3"><p className="text-xs uppercase tracking-[0.16em] text-muted">{title}</p><p className="mt-2 text-sm leading-6 text-foreground">{body}</p></div>;
}

function InfoList({ title, icon, items, emptyLabel }: { title: string; icon: React.ReactNode; items: string[]; emptyLabel: string }) {
  return <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4"><div className="flex items-center gap-2">{icon}<p className="text-sm font-semibold text-foreground">{title}</p></div><div className="space-y-2">{(items.length > 0 ? items : [emptyLabel]).map((item) => <div key={item} className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">{item}</div>)}</div></div>;
}

function uniqueOptions(values: Array<string | null | undefined>): string[] {
  return Array.from(new Set(values.map((value) => value?.trim()).filter((value): value is string => Boolean(value))));
}

function candidateMetricKind(candidate: KpiEvidenceCandidate) {
  return "metric_kind" in candidate ? candidate.metric_kind ?? null : null;
}

function candidateMetricId(candidate: KpiEvidenceCandidate) {
  return "metric_id" in candidate ? candidate.metric_id ?? null : null;
}

function candidateFormulaKind(candidate: KpiEvidenceCandidate) {
  return "formula_kind" in candidate ? candidate.formula_kind ?? null : null;
}

function candidateUnit(candidate: KpiEvidenceCandidate) {
  return "unit" in candidate ? candidate.unit ?? null : null;
}

function candidateValidRows(candidate: KpiEvidenceCandidate) {
  return "valid_row_count" in candidate ? candidate.valid_row_count ?? null : null;
}

function candidateExcludedRows(candidate: KpiEvidenceCandidate) {
  return "excluded_row_count" in candidate ? candidate.excluded_row_count ?? null : null;
}

function buildDerivedKpiEvidence(question: string, semanticModel: SemanticModel | null): string[] {
  const typedSemanticModel = semanticModel as (SemanticModel & { derived_metrics?: DerivedMetricEvidenceCandidate[] | null }) | null;
  const derivedCandidates = typedSemanticModel?.derived_metrics ?? [];
  const legacyCandidates = semanticModel?.kpi_candidates ?? [];
  const candidates: KpiEvidenceCandidate[] = [...derivedCandidates, ...legacyCandidates];

  if (candidates.length === 0) {
    return [];
  }

  const ranked = candidates
    .map((candidate) => ({
      candidate,
      score: scoreKpiCandidate(question, candidate),
    }))
    .sort((left, right) => right.score - left.score)
    .slice(0, 3);

  return ranked.map(({ candidate, score }) => {
    const displayName = candidate.title ?? candidate.name ?? candidateMetricId(candidate) ?? "Unnamed KPI";
    const metricKind = candidateMetricKind(candidate) ?? "derived";
    const metricId = candidateMetricId(candidate) ?? candidate.name ?? "n/a";
    const sourceFields = candidate.source_fields?.length ? candidate.source_fields.join(", ") : "No source fields recorded.";
    const formulaHint = candidateFormulaKind(candidate) ?? candidate.formula_hint ?? "No formula hint recorded.";
    const confidence = candidate.confidence ? sentenceCase(candidate.confidence) : "Unknown";
    const unit = candidateUnit(candidate) ? ` | Unit: ${candidateUnit(candidate)}` : "";
    const validRows = candidateValidRows(candidate);
    const excludedRows = candidateExcludedRows(candidate);
    const rowEvidence =
      validRows !== null || excludedRows !== null
        ? ` | Valid rows: ${validRows ?? "n/a"} | Excluded rows: ${excludedRows ?? "n/a"}`
        : "";
    const prefix = score > 0 ? "Matched candidate" : "Candidate";
    return `${prefix}: ${displayName} | Kind: ${metricKind} | ID: ${metricId} | Formula: ${formulaHint} | Sources: ${sourceFields}${unit}${rowEvidence} | Confidence: ${confidence}`;
  });
}

function scoreKpiCandidate(question: string, candidate: KpiEvidenceCandidate) {
  const haystack = normalizeText(
    [
      candidate.title,
      candidate.name,
      candidate.description,
      candidateMetricKind(candidate),
      candidateMetricId(candidate),
      candidateFormulaKind(candidate),
      candidate.formula_hint,
      ...(candidate.source_fields ?? []),
    ]
      .filter(Boolean)
      .join(" "),
  );
  const needles = normalizeText(question)
    .split(" ")
    .map((token) => token.trim())
    .filter((token) => token.length > 2);
  let score = 0;
  for (const needle of needles) {
    if (haystack.includes(needle)) {
      score += 1;
    }
  }
  if (haystack.includes("wait") && (question.toLowerCase().includes("wait") || question.toLowerCase().includes("how long"))) {
    score += 2;
  }
  if (haystack.includes("provider") && question.toLowerCase().includes("provider")) {
    score += 2;
  }
  if (haystack.includes("arrival") && question.toLowerCase().includes("arrival")) {
    score += 2;
  }
  const countLike =
    haystack.includes("record count")
    || haystack.includes("count rows")
    || (candidateMetricId(candidate) ?? "").toLowerCase().includes("record_count");
  const countQuestion = /\b(count|counts|volume|encounters|records|rows)\b/i.test(question);
  if (countLike && !countQuestion) {
    score -= 4;
  }
  return score;
}

function normalizeText(value: string) {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, " ").replace(/\s+/g, " ").trim();
}

function buildSuggestionGroundingLine(suggestion: SuggestedQuestionCandidate) {
  const evidenceFields = suggestion.evidence_fields?.length ? suggestion.evidence_fields.join(", ") : "No evidence fields recorded";
  const metricLabel = suggestion.evidence_metric_id ? `Metric: ${suggestion.evidence_metric_id}` : "Metric: direct field";
  const derivedLabel = suggestion.uses_derived_metric ? "Derived KPI" : "Direct fields";
  return `Why this is valid: ${derivedLabel}. ${metricLabel}. Fields: ${evidenceFields}. Confidence: ${sentenceCase(suggestion.grounding_confidence ?? "medium")}.`;
}

function MiniDetail({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[16px] border border-line bg-white/80 px-3 py-2">
      <p className="text-[11px] uppercase tracking-[0.14em] text-muted">{label}</p>
      <p className="mt-1 text-sm leading-6 text-foreground">{value}</p>
    </div>
  );
}
