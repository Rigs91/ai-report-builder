"use client";

import { useMemo, useState } from "react";
import { BrainCircuit, CheckCircle2, Lightbulb, RefreshCcw, Sparkles, Target, WandSparkles } from "lucide-react";

import { sentenceCase } from "@/lib/format";
import type { ReportMode, SuggestedReportQuestion } from "@/lib/types";

import type { ReportContractConfirmPayload, ReportContractStepProps } from "./intent-step";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

type AudienceOption = "executive" | "operator" | "analyst" | "general";
type AnalysisTypeOption = "summary" | "trend" | "comparison" | "diagnostic" | "monitoring";
type ContractMetricMeta = {
  primary_metric_kind?: string | null;
  primary_metric_id?: string | null;
  primary_formula_hint?: string | null;
  primary_metric_unit?: string | null;
};

const REPORT_MODE_OPTIONS: Array<{ value: ReportMode; label: string; impact: string }> = [
  { value: "executive", label: "Executive", impact: "Decision-grade takeaways, implications, and watchouts first." },
  { value: "operational", label: "Operational", impact: "Status, bottlenecks, and interventions stay in focus." },
  { value: "analyst", label: "Analyst", impact: "Evidence density, caveats, and follow-up questions stay visible." },
];

function suggestionPriority(suggestion: SuggestedReportQuestion): number {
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

function collectSuggestedQuestions(
  reportIntent: ReportContractStepProps["reportIntent"],
  reportContract: ReportContractStepProps["reportContract"],
): SuggestedReportQuestion[] {
  const candidates = [
    ...(((reportIntent as Record<string, unknown> | null | undefined)?.question_opportunities as SuggestedReportQuestion[] | undefined) ?? []),
    ...(((reportContract as Record<string, unknown> | null | undefined)?.question_opportunities as SuggestedReportQuestion[] | undefined) ?? []),
    ...(reportIntent?.suggested_questions ?? []),
    ...(reportContract?.suggested_questions ?? []),
  ];
  const deduped = new Map<string, { suggestion: SuggestedReportQuestion; priority: number }>();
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
}

export function GuidedIntentStep({
  semanticModel,
  reportIntent,
  reportStoryboard,
  reportContract,
  moduleIssue,
  prompt,
  isQuestionStale = false,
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
  const contractStatus = reportContract?.status ?? reportStoryboard?.status ?? reportIntent?.status ?? "pending";
  const typedReportContract = reportContract as (typeof reportContract & ContractMetricMeta) | null;
  const operatorQuestion = reportIntent?.operator_question ?? reportContract?.business_question ?? prompt;
  const fallbackStoryTitle =
    reportStoryboard?.story_title ??
    reportContract?.story_title ??
    reportIntent?.decision_summary ??
    reportContract?.decision_summary ??
    operatorQuestion;
  const suggestedQuestions = useMemo(
    () => collectSuggestedQuestions(reportIntent, reportContract),
    [reportContract, reportIntent],
  );
  const [decisionSummary, setDecisionSummary] = useState(reportIntent?.decision_summary ?? reportContract?.decision_summary ?? "");
  const [storyTitle, setStoryTitle] = useState(fallbackStoryTitle);
  const [subtitle, setSubtitle] = useState(reportStoryboard?.subtitle ?? "");
  const [audience] = useState<AudienceOption>(reportIntent?.audience ?? reportContract?.audience ?? "general");
  const [reportMode, setReportMode] = useState<ReportMode>(reportStoryboard?.report_mode ?? reportContract?.report_mode ?? "executive");
  const [analysisType] = useState<AnalysisTypeOption>(reportIntent?.analysis_type ?? reportContract?.analysis_type ?? "summary");
  const [followUpAnswers, setFollowUpAnswers] = useState<Record<string, string>>(
    reportStoryboard?.follow_up_answers ?? reportContract?.follow_up_answers ?? {},
  );

  const blocks = reportStoryboard?.blocks ?? reportContract?.analysis_blocks ?? [];
  const followUpQuestions = reportStoryboard?.follow_up_questions ?? reportContract?.follow_up_questions ?? [];
  const unansweredFollowUps = followUpQuestions.filter((question) => !(followUpAnswers[question] ?? "").trim());
  const isPreparing = isBuildingSemanticModel || isBuildingReportContract;
  const hasDraft = blocks.length > 0 && contractStatus !== "drafting";
  const hasConfirmed = contractStatus === "confirmed";
  const resolvedStoryTitle = storyTitle.trim() || fallbackStoryTitle;
  const modeImpact = REPORT_MODE_OPTIONS.find((option) => option.value === reportMode)?.impact ?? "Mode not selected.";
  const confirmBlockers = buildConfirmBlockers({
    hasDraft,
    hasConfirmed,
    isPreparing,
    isConfirmingReportContract,
    isQuestionStale,
    operatorQuestion,
    storyTitle: resolvedStoryTitle,
    contractStatus,
    unansweredFollowUps,
  });
  const primaryActionLabel = hasConfirmed
    ? "Continue to Module 4"
    : isQuestionStale
      ? "Refresh draft"
      : hasDraft
        ? "Confirm storyboard"
        : "Generate draft";
  const primaryMetricId = typedReportContract?.primary_metric_id ?? blocks[0]?.metric_id ?? null;
  const supportSummary = reportIntent?.semantic_model_explainer ?? null;

  async function handlePrimaryAction() {
    if (hasConfirmed) {
      await onContinue?.();
      return;
    }
    if (isQuestionStale || !hasDraft) {
      await onRegenerateDraft();
      return;
    }
    await handleConfirm();
  }

  async function handleConfirm() {
    const payload: ReportContractConfirmPayload = {
      operator_question: operatorQuestion.trim(),
      decision_summary: decisionSummary.trim() || operatorQuestion.trim(),
      story_title: resolvedStoryTitle.trim(),
      subtitle: subtitle.trim() || null,
      audience,
      report_mode: reportMode,
      analysis_type: analysisType,
      primary_metric_kind: typedReportContract?.primary_metric_kind ?? blocks[0]?.metric_kind ?? null,
      primary_metric_id: typedReportContract?.primary_metric_id ?? blocks[0]?.metric_id ?? null,
      primary_formula_hint: typedReportContract?.primary_formula_hint ?? blocks[0]?.formula_hint ?? null,
      primary_metric_unit: typedReportContract?.primary_metric_unit ?? blocks[0]?.unit ?? null,
      follow_up_answers: Object.fromEntries(
        Object.entries(followUpAnswers).map(([key, value]) => [key, value.trim()]),
      ),
      caveats: reportStoryboard?.caveats ?? reportContract?.caveats ?? [],
      blocks,
    };
    await onConfirmContract(payload);
  }

  function applySuggestion(suggestion: SuggestedReportQuestion) {
    onPromptChange(suggestion.question);
    setDecisionSummary(suggestion.default_decision_summary);
    setStoryTitle(suggestion.default_story_title);
    setReportMode(suggestion.default_report_mode ?? "executive");
  }

  return (
    <Card
      className={`space-y-6 p-7 transition duration-300 ${
        isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""
      }`}
      data-testid="guided-intent-step"
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Module 3</p>
          <div className="space-y-2">
            <h2 className="section-title text-3xl text-foreground">Choose the question, then confirm the storyboard</h2>
            <p className="max-w-3xl text-sm leading-7 text-muted">
              Guided mode keeps Module 3 progressive: choose the question, review the framing, then confirm the report
              Module 4 is allowed to build.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button
            variant="secondary"
            data-testid="guided-regenerate-suggestions"
            disabled={isPreparing}
            onClick={() => void onRegenerateSuggestions()}
          >
            {isPreparing ? "Refreshing..." : "Refresh questions"}
          </Button>
          <Button
            variant="secondary"
            data-testid="guided-reset-from-question"
            disabled={isPreparing || isQuestionStale}
            onClick={() => {
              setDecisionSummary(reportIntent?.decision_summary ?? reportContract?.decision_summary ?? "");
              setStoryTitle(fallbackStoryTitle);
              setSubtitle(reportStoryboard?.subtitle ?? "");
              setReportMode(reportStoryboard?.report_mode ?? reportContract?.report_mode ?? "executive");
              setFollowUpAnswers(reportStoryboard?.follow_up_answers ?? reportContract?.follow_up_answers ?? {});
              onResetFromQuestion?.();
            }}
          >
            Reset from draft
          </Button>
        </div>
      </div>

      {(isPreparing || isConfirmingReportContract) ? (
        <div className="rounded-[22px] border border-accent/30 bg-accent-soft/30 px-4 py-3">
          <div className="flex items-start gap-3">
            <RefreshCcw className="mt-1 h-4 w-4 animate-spin text-accent" />
            <div className="space-y-1">
              <p className="text-sm font-semibold text-foreground">
                {isConfirmingReportContract ? "Confirming storyboard" : "Refreshing the draft"}
              </p>
              <p className="text-sm leading-6 text-muted">
                {reportContractPollMessage ?? "The planner is rebuilding the report intent from the cleaned working layer."}
              </p>
            </div>
          </div>
        </div>
      ) : null}

      {moduleIssue ? (
        <div className="rounded-[22px] border border-warning/30 bg-warning-soft/35 px-4 py-4 text-sm leading-6 text-muted">
          <p className="font-semibold text-foreground">{moduleIssue.message}</p>
          {moduleIssue.retry_hint ? <p className="mt-1">{moduleIssue.retry_hint}</p> : null}
        </div>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[1.06fr_0.94fr]">
        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5">
          <div className="flex items-center gap-2">
            <Target className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">1. Choose the question</p>
            <InfoHint
              label="Choose the question"
              detail="Questions are planner-generated and grounded to the semantic model. Pick one or write your own."
            />
          </div>
          {suggestedQuestions.length > 0 ? (
            <div className="grid gap-3">
              {suggestedQuestions.map((suggestion) => (
                <button
                  key={suggestion.question}
                  type="button"
                  className="rounded-[20px] border border-line bg-surface p-4 text-left transition hover:border-accent/40 hover:bg-accent-soft/20"
                  data-testid={`guided-suggested-question-${normalizeText(suggestion.question)}`}
                  onClick={() => applySuggestion(suggestion)}
                >
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                    <div className="space-y-2">
                      <p className="text-sm font-semibold text-foreground">{suggestion.question}</p>
                      <p className="text-sm leading-6 text-muted">{suggestion.why_it_matters}</p>
                      <p className="text-xs leading-5 text-muted">{buildSuggestionGroundingLine(suggestion)}</p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Badge tone="accent">{sentenceCase(suggestion.default_report_mode ?? "executive")}</Badge>
                      <Badge tone="neutral">{sentenceCase(suggestion.default_analysis_type ?? "summary")}</Badge>
                    </div>
                  </div>
                </button>
              ))}
            </div>
          ) : (
            <div className="rounded-[20px] border border-dashed border-line-strong bg-surface px-5 py-6 text-sm leading-7 text-muted">
              No grounded questions are available yet. Refresh the question batch or write your own.
            </div>
          )}
          <label className="block space-y-2">
            <span className="text-sm font-medium text-foreground">Question</span>
            <textarea
              data-testid="guided-contract-question-prompt"
              value={prompt}
              onChange={(event) => onPromptChange(event.target.value)}
              className="min-h-28 w-full rounded-[18px] border border-line bg-surface px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
            />
          </label>
        </section>

        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5" data-testid="guided-contract-summary">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">2. Review the framing</p>
          </div>
          <div className="grid gap-3">
            <label className="block space-y-2">
              <span className="text-sm font-medium text-foreground">Decision summary</span>
              <textarea
                value={decisionSummary}
                onChange={(event) => setDecisionSummary(event.target.value)}
                className="min-h-24 w-full rounded-[18px] border border-line bg-surface px-4 py-3 text-sm leading-7 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
            <label className="block space-y-2">
              <span className="text-sm font-medium text-foreground">Story title</span>
              <input
                value={storyTitle}
                onChange={(event) => setStoryTitle(event.target.value)}
                className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
            <label className="block space-y-2">
              <span className="text-sm font-medium text-foreground">Subtitle</span>
              <input
                value={subtitle}
                onChange={(event) => setSubtitle(event.target.value)}
                className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
              />
            </label>
            <label className="block space-y-2">
              <span className="text-sm font-medium text-foreground">Report style</span>
              <select
                data-testid="guided-contract-report-mode"
                value={reportMode}
                onChange={(event) => setReportMode(event.target.value as ReportMode)}
                className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
              >
                {REPORT_MODE_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <div className="rounded-[20px] border border-line bg-surface px-4 py-3">
              <p className="text-xs uppercase tracking-[0.16em] text-muted">Mode impact</p>
              <p className="mt-2 text-sm leading-6 text-foreground">{modeImpact}</p>
            </div>
          </div>
          {blocks.length > 0 ? (
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-accent" />
                <p className="text-sm font-semibold text-foreground">3. Confirm the storyboard</p>
              </div>
              <div className="space-y-2">
                {blocks.map((block) => (
                  <div key={block.block_id} className="rounded-[18px] bg-surface px-3 py-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-semibold text-foreground">{block.title}</p>
                      <Badge tone="neutral">{sentenceCase(block.recommended_visual ?? "standard_table")}</Badge>
                    </div>
                    <p className="mt-2 text-sm leading-6 text-muted">{block.question_answered}</p>
                  </div>
                ))}
              </div>
            </div>
          ) : null}
        </section>
      </div>

      {followUpQuestions.length > 0 ? (
        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5">
          <div className="flex items-center gap-2">
            <WandSparkles className="h-4 w-4 text-warning" />
            <p className="text-sm font-semibold text-foreground">Answers still needed</p>
          </div>
          <div className="grid gap-3">
            {followUpQuestions.map((question) => (
              <label key={question} className="block space-y-2">
                <span className="text-sm font-medium text-foreground">{question}</span>
                <input
                  value={followUpAnswers[question] ?? ""}
                  onChange={(event) =>
                    setFollowUpAnswers((current) => ({
                      ...current,
                      [question]: event.target.value,
                    }))
                  }
                  className="w-full rounded-[16px] border border-line bg-white px-3 py-2 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
                />
              </label>
            ))}
          </div>
        </section>
      ) : null}

      <details className="rounded-[24px] border border-line bg-white/60 p-5" data-testid="guided-why-supported">
        <summary className="cursor-pointer list-none">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <BrainCircuit className="h-4 w-4 text-accent" />
              <p className="text-sm font-semibold text-foreground">Why this is supported</p>
            </div>
            <span className="text-xs uppercase tracking-[0.16em] text-muted">Details</span>
          </div>
        </summary>
        <div className="mt-4 grid gap-4 lg:grid-cols-2">
          <GuidedList
            title="Semantic context"
            items={[
              semanticModel ? `Entity: ${sentenceCase(semanticModel.entity_name)}` : "Entity pending",
              semanticModel ? `Grain: ${sentenceCase(semanticModel.grain)}` : "Grain pending",
              semanticModel ? `Measures: ${semanticModel.measures?.length ?? 0}` : "Measures pending",
              supportSummary ?? "Semantic support summary is not available yet.",
            ]}
          />
          <GuidedList
            title="Planner cues"
            items={[
              `Primary metric: ${primaryMetricId ?? "Not selected yet"}`,
              `Analysis type: ${sentenceCase(analysisType)}`,
              `Audience: ${sentenceCase(audience)}`,
              ...(reportIntent?.what_will_be_built ?? reportContract?.what_will_be_built ?? []).slice(0, 2),
            ]}
          />
        </div>
      </details>

      <div className="grid gap-4 xl:grid-cols-[1.02fr_0.98fr]">
        <GuidedList title="Important now" items={confirmBlockers.length > 0 ? confirmBlockers : ["Draft is ready for confirmation."]} />
        <GuidedList
          title="What changes in Classic"
          items={[
            "Classic exposes audience, analysis type, block-level visuals, and caveat editing in one dense workspace.",
            "Guided keeps the primary question, framing, and confirmation path up front.",
          ]}
        />
      </div>

      <div className="flex flex-wrap gap-3">
        <Button
          data-testid="guided-contract-primary"
          onClick={() => void handlePrimaryAction()}
          disabled={isPreparing || isConfirmingReportContract || (!hasConfirmed && confirmBlockers.length > 0 && !isQuestionStale && hasDraft)}
        >
          {isConfirmingReportContract || isPreparing ? "Working..." : primaryActionLabel}
        </Button>
        <Button
          data-testid="guided-regenerate-draft"
          variant="secondary"
          disabled={isPreparing || !prompt.trim()}
          onClick={() => void onRegenerateDraft()}
        >
          {isPreparing ? "Refreshing..." : "Regenerate draft"}
        </Button>
      </div>
    </Card>
  );
}

function buildConfirmBlockers({
  hasDraft,
  hasConfirmed,
  isPreparing,
  isConfirmingReportContract,
  isQuestionStale,
  operatorQuestion,
  storyTitle,
  contractStatus,
  unansweredFollowUps,
}: {
  hasDraft: boolean;
  hasConfirmed: boolean;
  isPreparing: boolean;
  isConfirmingReportContract: boolean;
  isQuestionStale: boolean;
  operatorQuestion: string;
  storyTitle: string;
  contractStatus: string;
  unansweredFollowUps: string[];
}) {
  if (hasConfirmed) {
    return [];
  }
  const blockers: string[] = [];
  if (isPreparing || isConfirmingReportContract) {
    blockers.push("The planner is still refreshing the draft.");
  }
  if (!operatorQuestion.trim()) {
    blockers.push("A clear business question is required.");
  }
  if (isQuestionStale) {
    blockers.push("The question changed. Refresh the draft before confirming.");
  }
  if (!hasDraft) {
    blockers.push("A storyboard draft has not been generated yet.");
  }
  if (!storyTitle.trim()) {
    blockers.push("The report needs a story title before confirmation.");
  }
  if (contractStatus === "blocked") {
    blockers.push("The current draft is blocked and needs to be regenerated.");
  }
  if (unansweredFollowUps.length > 0) {
    blockers.push(`${unansweredFollowUps.length} follow-up answer${unansweredFollowUps.length === 1 ? "" : "s"} still need input.`);
  }
  return blockers;
}

function buildSuggestionGroundingLine(suggestion: SuggestedReportQuestion) {
  const evidenceFields = suggestion.evidence_fields?.length ? suggestion.evidence_fields.join(", ") : "fields not recorded";
  const metric = suggestion.evidence_metric_id ?? (suggestion.uses_derived_metric ? "derived KPI" : "direct field mapping");
  return `Why this is valid: ${metric} backed by ${evidenceFields}.`;
}

function normalizeText(value: string) {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
}

function GuidedList({ title, items }: { title: string; items: string[] }) {
  return (
    <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4">
      <div className="flex items-center gap-2">
        <Lightbulb className="h-4 w-4 text-accent" />
        <p className="text-sm font-semibold text-foreground">{title}</p>
      </div>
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
