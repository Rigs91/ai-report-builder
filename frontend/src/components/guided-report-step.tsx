"use client";

import { useMemo, useState } from "react";
import { Download, FileDown, ShieldCheck, Sparkles } from "lucide-react";

import { sentenceCase } from "@/lib/format";

import type { ReportStepProps } from "./report-step";
import { EmptyState, GenerationBanner, IssueCard, ReportSurface, TrustCanvas } from "./report-step";
import { ReportFollowUpPanel } from "./report-follow-up-panel";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

type GuidedReportView = "report" | "ask" | "trust";

export function GuidedReportStep({
  snapshot,
  isBusy,
  busyState,
  isActive,
  moduleIssue,
  reportGenerationMessage,
  reportGenerationMonitor,
  onGenerateReport,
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
}: ReportStepProps) {
  const [activeView, setActiveView] = useState<GuidedReportView>("report");
  const [openEvidenceSections, setOpenEvidenceSections] = useState<Record<string, boolean>>({});
  const reportPlan = snapshot?.report_plan ?? null;
  const computedReport = snapshot?.computed_report_data ?? null;
  const renderedReport = snapshot?.rendered_report ?? null;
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
  const canGenerate = Boolean(snapshot?.cleaned_dataset && snapshot?.report_contract?.status === "confirmed");
  const isGenerating =
    busyState === "generating_report" ||
    busyState === "adjusting_report" ||
    reportGenerationRun?.status === "running";
  const exportBlocked = Boolean(reportQualityCheck?.export_blocked || (hasReport && !renderedReport?.export_ready));
  const reportMode =
    snapshot?.report_storyboard?.report_mode ?? snapshot?.report_plan?.report_mode ?? snapshot?.report_contract?.report_mode ?? "executive";
  const summaryLines = useMemo(() => {
    const lines = [
      ...(reportBrief?.executive_summary ?? []),
      ...(reportBrief?.sections ?? []).flatMap((section) => [
        section.what_the_data_says,
        section.what_it_suggests,
        section.why_it_matters_now,
        ...(section.insight_claims ?? []),
      ]),
    ];
    return Array.from(new Set(lines.filter(Boolean))).slice(0, 4);
  }, [reportBrief?.executive_summary, reportBrief?.sections]);
  const visibleView = reportIssue && !hasReport ? "trust" : activeView;

  return (
    <Card
      className={`space-y-6 p-7 transition duration-300 ${
        isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""
      }`}
      data-testid="guided-report-step"
    >
      <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Module 4</p>
          <div className="space-y-2">
            <h2 className="section-title text-3xl text-foreground">Generate the report, then review the answer</h2>
            <p className="max-w-3xl text-sm leading-7 text-muted">
              Guided mode makes the report itself primary. Trust, exports, and deeper adjustment remain available
              without crowding the answer surface.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone="accent">{sentenceCase(reportMode)}</Badge>
            <Badge tone={hasReport ? "accent" : "neutral"}>
              {hasReport ? "Report available" : snapshot?.report_contract?.status === "confirmed" ? "Ready to generate" : "Waiting on Module 3"}
            </Badge>
            {renderedReport?.export_ready ? <Badge tone="accent">Export ready</Badge> : null}
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <Button data-testid="guided-generate-report" onClick={() => void onGenerateReport()} disabled={!canGenerate || isBusy}>
            {isGenerating ? "Generating..." : hasReport ? "Regenerate report" : "Generate report"}
          </Button>
          <details className="relative">
            <summary
              className={`list-none rounded-full border px-4 py-2 text-sm font-semibold transition ${
                hasReport && !exportBlocked ? "cursor-pointer border-line bg-white text-foreground" : "cursor-not-allowed border-line bg-surface text-muted"
              }`}
            >
              <span className="inline-flex items-center gap-2">
                <FileDown className="h-4 w-4" />
                Export
              </span>
            </summary>
            {hasReport && !exportBlocked ? (
              <div className="absolute right-0 z-20 mt-2 w-56 rounded-[20px] border border-line bg-white p-2 shadow-[0_18px_40px_rgba(15,23,42,0.12)]">
                <button
                  type="button"
                  className="flex w-full items-center justify-between rounded-[14px] px-3 py-2 text-left text-sm text-foreground transition hover:bg-surface"
                  onClick={() => void onExportHtml()}
                  data-testid="guided-export-html"
                >
                  HTML
                  <Download className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  className="flex w-full items-center justify-between rounded-[14px] px-3 py-2 text-left text-sm text-foreground transition hover:bg-surface"
                  onClick={() => void onExportPdf()}
                  data-testid="guided-export-pdf"
                >
                  PDF
                  <Download className="h-4 w-4" />
                </button>
              </div>
            ) : null}
          </details>
        </div>
      </div>

      {reportIssue ? (
        <IssueCard
          title={reportIssue.message}
          hint={reportIssue.retry_hint ?? "Review trust details, then retry generation when the blocker is resolved."}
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

      {!snapshot?.report_contract ? (
        <EmptyState title="Confirm the report definition first" copy="Module 4 unlocks after Module 3 confirms the storyboard." />
      ) : snapshot.report_contract.status !== "confirmed" ? (
        <EmptyState title="Storyboard confirmation is required" copy="The report can only be generated after Module 3 confirms the build contract." />
      ) : !hasReport && !canShowTrustCanvas ? (
        <EmptyState title="Report ready to compile" copy="Generate the report to compile the plan, compute the evidence, render the draft, and attach the QC verdict." />
      ) : (
        <>
          <div className="grid gap-4 lg:grid-cols-[1.04fr_0.96fr]">
            <section className="space-y-3 rounded-[24px] border border-line bg-white/60 p-5">
              <div className="flex items-center gap-2">
                <Sparkles className="h-4 w-4 text-accent" />
                <p className="text-sm font-semibold text-foreground">What the data says</p>
              </div>
              <p className="text-sm leading-7 text-muted">
                {renderedReport?.subtitle ?? reportPlan?.story_subtitle ?? "The rendered report subtitle is not available yet."}
              </p>
              <div className="space-y-2">
                {(summaryLines.length > 0 ? summaryLines : ["The report narrative summary is not available yet."]).map((line) => (
                  <div key={line} className="rounded-[18px] bg-surface px-3 py-2 text-sm leading-6 text-muted">
                    {line}
                  </div>
                ))}
              </div>
            </section>
            <section className="space-y-3 rounded-[24px] border border-line bg-white/60 p-5">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-accent" />
                <p className="text-sm font-semibold text-foreground">What to do next</p>
                <InfoHint
                  label="What to do next"
                  detail="Guided mode keeps actionability and trust visible. Switch to the trust view for quality details or to Classic for structural refinements."
                />
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  variant={activeView === "report" ? "primary" : "secondary"}
                  onClick={() => setActiveView("report")}
                  data-testid="guided-report-view-report"
                >
                  Report
                </Button>
                {canShowTrustCanvas ? (
                  <Button
                    variant={activeView === "trust" ? "primary" : "secondary"}
                    onClick={() => setActiveView("trust")}
                    data-testid="guided-report-view-trust"
                  >
                    Trust
                  </Button>
                ) : null}
                <Button
                  variant={activeView === "ask" ? "primary" : "secondary"}
                  onClick={() => setActiveView("ask")}
                  data-testid="guided-report-view-follow-up"
                >
                  Ask / Explore
                </Button>
                <Button variant="secondary" onClick={() => void onRunEvaluation()} disabled={isBusy}>
                  Run eval
                </Button>
                <Button variant="secondary" onClick={() => void onRerunReportQc()} disabled={isBusy}>
                  Re-run QC
                </Button>
              </div>
              <div className="rounded-[18px] bg-surface px-3 py-3 text-sm leading-6 text-muted">
                Guided mode keeps the answer primary. Use Ask / Explore for grounded follow-up questions, and switch to
                Classic when the report structure itself needs to be edited directly.
              </div>
              {onOpenClassicAdjustments ? (
                <Button
                  variant="secondary"
                  onClick={() => onOpenClassicAdjustments()}
                  data-testid="guided-open-classic-adjustments"
                >
                  Open Classic adjustments
                </Button>
              ) : null}
            </section>
          </div>

          {visibleView === "report" ? (
            hasReport ? (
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
            ) : (
              <EmptyState title="No completed report draft is available" copy="Trust and QC details are still available while the report is blocked or incomplete." />
            )
          ) : visibleView === "ask" ? (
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
          ) : canShowTrustCanvas ? (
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
    </Card>
  );
}
