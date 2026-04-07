"use client";

import { FormEvent, useMemo, useState } from "react";
import { CheckCircle2, MessageSquareMore, RotateCcw, SearchCheck, Sparkles, Wand2 } from "lucide-react";

import type { ReportFollowUpTurn } from "@/lib/types";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";

type ReportFollowUpPanelProps = {
  thread: ReportFollowUpTurn[];
  starterPrompts: string[];
  isBusy: boolean;
  hasReport: boolean;
  onSubmit: (question: string) => Promise<void>;
  onApplyChange: (turnId: string, choiceId?: string) => Promise<void>;
  onPromoteToRevision: (prompt: string) => Promise<void>;
  onPromoteToNewSection?: (prompt: string) => void;
  onPromoteToNewQuestion: (prompt: string) => void;
  onOpenAdjust: () => void;
};

const OUTCOME_LABELS: Record<ReportFollowUpTurn["outcome"], string> = {
  answered_from_report: "Answered from report",
  answered_from_dataset: "Answered from dataset",
  actionable_report_edit: "Actionable report edit",
  requires_report_revision: "Needs report revision",
  unsupported: "Unsupported",
};
const LANE_LABELS: Record<ReportFollowUpTurn["intent_lane"], string> = {
  explain: "Explain",
  analyze: "Analyze",
  edit_presentation: "Presentation edit",
  edit_analysis: "Analysis edit",
  unsupported: "Unsupported",
};
const SOURCE_LABELS: Record<ReportFollowUpTurn["truth_source"], string> = {
  rendered_report: "Rendered report",
  computed_report: "Computed report",
  methodology: "Methodology",
  bounded_dataset_query: "Bounded dataset query",
  semantic_model: "Semantic model",
  unsupported: "Unsupported",
};
const CONSEQUENCE_LABELS: Record<NonNullable<ReportFollowUpTurn["report_change_consequence"]>, string> = {
  no_report_change: "No report change",
  proposal_only: "Proposal only",
  will_regenerate: "Will regenerate",
  needs_new_report: "Needs a new report",
};

export function ReportFollowUpPanel({
  thread,
  starterPrompts,
  isBusy,
  hasReport,
  onSubmit,
  onApplyChange,
  onPromoteToRevision,
  onPromoteToNewSection,
  onPromoteToNewQuestion,
  onOpenAdjust,
}: ReportFollowUpPanelProps) {
  const [question, setQuestion] = useState("");
  const latestTurn = thread.length > 0 ? thread[thread.length - 1] : null;
  const promptChips = useMemo(() => starterPrompts.filter(Boolean).slice(0, 4), [starterPrompts]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = question.trim();
    if (!trimmed) {
      return;
    }
    await onSubmit(trimmed);
    setQuestion("");
  }

  return (
    <Card className="space-y-4 rounded-[24px] border border-line bg-white/80 p-5" data-testid="report-follow-up-panel">
      <div className="space-y-2">
        <div className="flex items-center gap-2">
          <MessageSquareMore className="h-4 w-4 text-accent" />
          <p className="text-sm font-semibold text-foreground">Ask / Explore</p>
        </div>
        <p className="text-sm leading-6 text-muted">
          This beta answers from the current report, methodology, safe semantic context, or a bounded query over the
          cleaned working layer. Structured changes stay review-first and require explicit apply.
        </p>
      </div>

      {!hasReport ? (
        <div className="rounded-[20px] border border-dashed border-line-strong bg-surface px-4 py-4 text-sm leading-6 text-muted">
          Generate the report to unlock grounded follow-up questions and safe report edit proposals.
        </div>
      ) : (
        <>
          {promptChips.length > 0 ? (
            <div className="flex flex-wrap gap-2">
              {promptChips.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="rounded-full border border-line bg-surface px-3 py-1.5 text-left text-sm text-foreground transition hover:border-line-strong"
                  onClick={() => setQuestion(prompt)}
                  data-testid={`follow-up-starter-${slugify(prompt)}`}
                >
                  {prompt}
                </button>
              ))}
            </div>
          ) : null}

          <form className="space-y-3" onSubmit={(event) => void handleSubmit(event)}>
            <label className="block space-y-2">
              <span className="text-sm font-medium text-foreground">Ask a follow-up question or propose a report edit</span>
              <textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="Ask for a clarification, or request a change like “change the visual for section 1” or “add a 4th part to the storyboard.”"
                className="min-h-28 w-full rounded-[18px] border border-line bg-white px-4 py-3 text-sm leading-6 text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
                data-testid="report-follow-up-input"
              />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={isBusy || !question.trim()} data-testid="submit-report-follow-up">
                {isBusy ? "Working..." : "Ask"}
              </Button>
              {question.trim() ? (
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() => setQuestion("")}
                  disabled={isBusy}
                  data-testid="reset-report-follow-up"
                >
                  Reset
                  <RotateCcw className="ml-2 h-4 w-4" />
                </Button>
              ) : null}
            </div>
          </form>

          {thread.length > 0 ? (
            <div className="space-y-3" data-testid="report-follow-up-thread">
              {thread.map((turn) => {
                const evidence = turn.evidence ?? [];
                const suggestedActions = turn.suggested_actions ?? [];
                const proposal = turn.edit_proposal ?? null;
                const consequence = turn.report_change_consequence ?? "no_report_change";
                const materialChangeLevel = turn.material_change_level ?? "none";
                const hasWarningTone =
                  turn.outcome === "unsupported"
                  || turn.outcome === "requires_report_revision"
                  || proposal?.state === "blocked";
                return (
                  <article key={turn.turn_id} className="space-y-3 rounded-[20px] border border-line bg-surface p-4">
                    <div className="space-y-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={turn.intent_lane === "unsupported" ? "warning" : "neutral"}>{LANE_LABELS[turn.intent_lane]}</Badge>
                        <Badge tone="neutral">{SOURCE_LABELS[turn.truth_source]}</Badge>
                        <Badge tone={consequence === "needs_new_report" ? "warning" : "neutral"}>
                          {CONSEQUENCE_LABELS[consequence]}
                        </Badge>
                        {materialChangeLevel !== "none" ? (
                          <Badge tone="neutral">{sentenceCase(materialChangeLevel)}</Badge>
                        ) : null}
                        <Badge tone={hasWarningTone ? "warning" : "accent"}>{OUTCOME_LABELS[turn.outcome]}</Badge>
                        {turn.provider ? <Badge tone="neutral">{turn.provider}</Badge> : null}
                        {turn.applied_at ? (
                          <Badge tone="accent">
                            <CheckCircle2 className="mr-1 h-3.5 w-3.5" />
                            Applied
                          </Badge>
                        ) : null}
                      </div>
                      <p className="text-sm font-semibold text-foreground">{turn.question}</p>
                      <div className="rounded-[16px] bg-white/80 px-3 py-3 text-sm leading-7 text-muted">
                        {turn.answer}
                      </div>
                      {turn.why_this_path ? (
                        <p className="text-xs leading-5 text-muted" data-testid={`follow-up-why-${turn.turn_id}`}>
                          Why this path: {turn.why_this_path}
                        </p>
                      ) : null}
                      {turn.provider_note ? (
                        <div className="rounded-[16px] border border-amber-300/70 bg-amber-50 px-3 py-3 text-sm leading-6 text-amber-900">
                          {turn.provider_note}
                        </div>
                      ) : null}
                    </div>

                    {proposal ? (
                      <div className="rounded-[18px] border border-line bg-white/85 p-4" data-testid={`follow-up-edit-proposal-${turn.turn_id}`}>
                        {!turn.applied_at ? (
                          <div className="mb-3 rounded-[16px] border border-dashed border-line bg-surface px-3 py-3 text-sm leading-6 text-muted">
                            The report is unchanged until you apply this proposal. Ask / Explore stages the edit first,
                            then regeneration happens only after
                            {" "}
                            <span className="font-semibold text-foreground">Apply change</span>
                            .
                          </div>
                        ) : null}
                        <div className="flex flex-wrap items-center gap-2">
                          <Wand2 className="h-4 w-4 text-accent" />
                          <p className="text-sm font-semibold text-foreground">{proposal.summary}</p>
                          <Badge tone={proposal.state === "blocked" ? "warning" : proposal.state === "needs_input" ? "neutral" : "accent"}>
                            {sentenceCase(proposal.state ?? "pending")}
                          </Badge>
                        </div>
                        <p className="mt-2 text-sm leading-6 text-muted">{proposal.rationale}</p>

                        {proposal.blocked_request_reason ? (
                          <div className="mt-3 rounded-[16px] border border-amber-300/70 bg-amber-50 px-3 py-3 text-sm leading-6 text-amber-900">
                            {proposal.blocked_request_reason}
                          </div>
                        ) : null}

                        {proposal.targets && proposal.targets.length > 0 ? (
                          <div className="mt-3 flex flex-wrap gap-2">
                            {proposal.targets.map((target, index) => (
                              <Badge key={`${turn.turn_id}-target-${index}`} tone="neutral">
                                {target.block_ordinal ? `Section ${target.block_ordinal}` : "Targeted block"}
                                {target.block_title ? `: ${target.block_title}` : ""}
                              </Badge>
                            ))}
                          </div>
                        ) : null}

                        {proposal.current_state_summary && proposal.current_state_summary.length > 0 ? (
                          <div className="mt-3 rounded-[16px] border border-line bg-surface px-3 py-3">
                            <p className="text-xs uppercase tracking-[0.16em] text-muted">Current state</p>
                            <div className="mt-2 space-y-1">
                              {proposal.current_state_summary.map((item, index) => (
                                <p key={`${turn.turn_id}-current-${index}`} className="text-sm leading-6 text-foreground">
                                  {item}
                                </p>
                              ))}
                            </div>
                          </div>
                        ) : null}

                        {proposal.preview_summary && proposal.preview_summary.length > 0 ? (
                          <div className="mt-3 space-y-1">
                            {proposal.preview_summary.map((item, index) => (
                              <p key={`${turn.turn_id}-preview-${index}`} className="text-sm leading-6 text-foreground">
                                {item}
                              </p>
                            ))}
                          </div>
                        ) : null}

                        {proposal.unchanged_summary && proposal.unchanged_summary.length > 0 ? (
                          <div className="mt-3 rounded-[16px] border border-line bg-surface px-3 py-3">
                            <p className="text-xs uppercase tracking-[0.16em] text-muted">Unchanged</p>
                            <div className="mt-2 space-y-1">
                              {proposal.unchanged_summary.map((item, index) => (
                                <p key={`${turn.turn_id}-unchanged-${index}`} className="text-sm leading-6 text-muted">
                                  {item}
                                </p>
                              ))}
                            </div>
                          </div>
                        ) : null}

                        {proposal.choices && proposal.choices.length > 0 ? (
                          <div className="mt-3 grid gap-3 md:grid-cols-2">
                            {proposal.choices.map((choice) => (
                              <div key={choice.choice_id} className="rounded-[16px] border border-line bg-surface px-3 py-3">
                                <div className="flex flex-wrap items-center gap-2">
                                  <p className="text-sm font-semibold text-foreground">{choice.label}</p>
                                  {choice.tier ? (
                                    <Badge tone={choice.tier === "advanced" ? "accent" : "neutral"}>
                                      {choice.tier === "advanced" ? "Advanced" : "Curated"}
                                    </Badge>
                                  ) : null}
                                </div>
                                {choice.detail ? (
                                  <p className="mt-2 text-sm leading-6 text-muted">{choice.detail}</p>
                                ) : null}
                                {choice.validation_rationale ? (
                                  <p className="mt-2 text-xs leading-5 text-muted">{choice.validation_rationale}</p>
                                ) : null}
                                <div className="mt-3">
                                  <Button
                                    key={choice.choice_id}
                                    variant="secondary"
                                    onClick={() => void onApplyChange(turn.turn_id, choice.choice_id)}
                                    disabled={isBusy || Boolean(turn.applied_at)}
                                    data-testid={`follow-up-choice-${turn.turn_id}-${slugify(choice.choice_id)}`}
                                  >
                                    {choice.label}
                                  </Button>
                                </div>
                              </div>
                            ))}
                          </div>
                        ) : null}

                        <div className="mt-3 flex flex-wrap gap-2">
                          {proposal.state === "ready" && !turn.applied_at ? (
                            <Button
                              onClick={() => void onApplyChange(turn.turn_id)}
                              disabled={isBusy}
                              data-testid={`apply-follow-up-change-${turn.turn_id}`}
                            >
                              Apply change
                            </Button>
                          ) : null}
                          <Button
                            variant="secondary"
                            onClick={onOpenAdjust}
                            disabled={isBusy}
                            data-testid={`open-adjust-from-follow-up-${turn.turn_id}`}
                          >
                            Open in Adjust
                          </Button>
                        </div>

                        {turn.applied_summary && turn.applied_summary.length > 0 ? (
                          <div className="mt-3 rounded-[16px] border border-line bg-surface px-3 py-3 text-sm leading-6 text-muted">
                            {turn.applied_summary.map((item, index) => (
                              <p key={`${turn.turn_id}-applied-${index}`}>{item}</p>
                            ))}
                          </div>
                        ) : null}
                      </div>
                    ) : null}

                    {evidence.length > 0 ? (
                      <div className="space-y-2">
                        <div className="flex items-center gap-2 text-xs uppercase tracking-[0.16em] text-muted">
                          <SearchCheck className="h-3.5 w-3.5" />
                          Evidence
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {evidence.map((item, index) => (
                            <div
                              key={`${turn.turn_id}-${index}-${item.label}`}
                              className="rounded-full border border-line bg-white px-3 py-1.5 text-xs text-stone-700"
                            >
                              {item.label}
                            </div>
                          ))}
                        </div>
                      </div>
                    ) : null}

                    {suggestedActions.length > 0 ? (
                      <div className="flex flex-wrap gap-2">
                        {suggestedActions.map((action) =>
                          action.action === "new_section" ? (
                            <Button
                              key={`${turn.turn_id}-${action.action}-${action.label}`}
                              variant="secondary"
                              onClick={() => {
                                if (onPromoteToNewSection) {
                                  onPromoteToNewSection(action.prompt ?? turn.question);
                                  return;
                                }
                                onOpenAdjust();
                              }}
                              data-testid={`promote-follow-up-${slugify(action.action)}-${turn.turn_id}`}
                            >
                              {action.label}
                            </Button>
                          ) : action.action === "report_revision" ? (
                            <Button
                              key={`${turn.turn_id}-${action.action}-${action.label}`}
                              variant="secondary"
                              onClick={() => void onPromoteToRevision(action.prompt ?? turn.question)}
                              data-testid={`promote-follow-up-${slugify(action.action)}-${turn.turn_id}`}
                            >
                              {action.label}
                            </Button>
                          ) : (
                            <Button
                              key={`${turn.turn_id}-${action.action}-${action.label}`}
                              variant="secondary"
                              onClick={() => onPromoteToNewQuestion(action.prompt ?? turn.question)}
                              data-testid={`promote-follow-up-question-${turn.turn_id}`}
                            >
                              {action.label}
                            </Button>
                          ),
                        )}
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>
          ) : (
            <div className="rounded-[20px] border border-line bg-surface px-4 py-4 text-sm leading-6 text-muted">
              <div className="flex items-center gap-2 text-foreground">
                <Sparkles className="h-4 w-4 text-accent" />
                <span className="font-semibold">No follow-up thread yet</span>
              </div>
              <p className="mt-2">
                Use this for grounded clarifications and review-first report changes. Ask can suggest edits, but it will
                not silently rewrite the report.
              </p>
            </div>
          )}

          {latestTurn && latestTurn.report_change_consequence === "no_report_change" && latestTurn.intent_lane === "analyze" ? (
            <div className="rounded-[18px] border border-line bg-white/70 px-3 py-3 text-sm leading-6 text-muted">
              The latest turn was answered from a bounded query over the cleaned working layer. It does not change the
              saved report.
            </div>
          ) : null}
        </>
      )}
    </Card>
  );
}

function sentenceCase(value: string) {
  if (!value) {
    return value;
  }
  return value.slice(0, 1).toUpperCase() + value.slice(1).replace(/_/g, " ");
}

function slugify(value: string) {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
}
