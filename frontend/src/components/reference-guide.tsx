"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { fetchSession } from "@/lib/api";
import { useReportStore } from "@/lib/store";
import type { AppViewMode, SessionSnapshot } from "@/lib/types";
import {
  module2Checks,
  reportModeDifferences,
  technicalReferenceNotes,
  templateDefinitions,
  visualLintRules,
  workflowGuideSections,
} from "@/lib/reference";

type WorkflowStep = "upload" | "repair" | "contract" | "report";

function hasCompleteRepairArtifacts(snapshot: SessionSnapshot | null) {
  return Boolean(
    snapshot?.repair_plan &&
      snapshot?.cleaned_dataset &&
      snapshot?.repair_execution_receipt &&
      snapshot?.working_layer_summary &&
      snapshot?.modeling_readiness,
  );
}

function deriveCurrentStep(snapshot: SessionSnapshot | null): WorkflowStep {
  if (!snapshot?.profile) {
    return "upload";
  }
  if (!hasCompleteRepairArtifacts(snapshot)) {
    return "repair";
  }
  if (snapshot.report_contract?.status !== "confirmed") {
    return "contract";
  }
  return "report";
}

function datasetName(snapshot: SessionSnapshot | null) {
  return (
    snapshot?.session.dataset_name ??
    snapshot?.profile?.dataset_name ??
    snapshot?.session.upload_name ??
    snapshot?.profile?.ingestion_audit?.selected_sheet ??
    "No dataset in session"
  );
}

function buildReturnHref(params: URLSearchParams, viewMode: AppViewMode, step: WorkflowStep, sessionId: string | null) {
  const explicitReturn = params.get("return");
  if (explicitReturn && explicitReturn.startsWith("/")) {
    return explicitReturn;
  }
  const nextParams = new URLSearchParams();
  nextParams.set("view", viewMode);
  nextParams.set("step", step);
  if (sessionId) {
    nextParams.set("session", sessionId);
  }
  return `/?${nextParams.toString()}`;
}

function changeViewHref(params: URLSearchParams, nextView: AppViewMode) {
  const next = new URLSearchParams(params.toString());
  next.set("view", nextView);
  return `/reference?${next.toString()}`;
}

function currentSectionHref(params: URLSearchParams, anchor: string) {
  const next = new URLSearchParams(params.toString());
  next.set("anchor", anchor);
  return `/reference?${next.toString()}#${anchor}`;
}

export function ReferenceGuide() {
  const searchParams = useSearchParams();
  const storeSessionId = useReportStore((state) => state.sessionId);
  const storeSnapshot = useReportStore((state) => state.snapshot);
  const [hydrated, setHydrated] = useState(() => useReportStore.persist.hasHydrated());
  const [resolvedSnapshot, setResolvedSnapshot] = useState<SessionSnapshot | null>(storeSnapshot);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    const persistApi = useReportStore.persist;
    const finishHydration = () => setHydrated(true);
    const unsubscribe = persistApi.onFinishHydration(finishHydration);
    return unsubscribe;
  }, []);

  const sessionParam = searchParams.get("session");
  const requestedView = searchParams.get("view");
  const viewMode: AppViewMode = requestedView === "classic" ? "classic" : "guided";
  const requestedStep = searchParams.get("step");
  const embedded = searchParams.get("embedded") === "1";
  const anchor = searchParams.get("anchor");
  const effectiveSessionId = sessionParam ?? storeSessionId ?? null;

  useEffect(() => {
    if (!hydrated) {
      return;
    }
    let cancelled = false;

    async function hydrateReference() {
      if (storeSnapshot && (!sessionParam || storeSnapshot.session.session_id === sessionParam)) {
        setResolvedSnapshot(storeSnapshot);
        setLoadError(null);
        return;
      }
      if (!effectiveSessionId) {
        setResolvedSnapshot(storeSnapshot ?? null);
        setLoadError(null);
        return;
      }
      try {
        const snapshot = await fetchSession(effectiveSessionId);
        if (!cancelled) {
          setResolvedSnapshot(snapshot);
          setLoadError(null);
        }
      } catch (error) {
        if (!cancelled) {
          setResolvedSnapshot(storeSnapshot ?? null);
          setLoadError(error instanceof Error ? error.message : "Reference could not refresh session context.");
        }
      }
    }

    void hydrateReference();
    return () => {
      cancelled = true;
    };
  }, [effectiveSessionId, hydrated, sessionParam, storeSnapshot]);

  useEffect(() => {
    if (!anchor) {
      return;
    }
    const target = document.getElementById(anchor);
    if (target) {
      target.scrollIntoView({ behavior: embedded ? "auto" : "smooth", block: "start" });
    }
  }, [anchor, embedded, resolvedSnapshot]);

  const workflowStep: WorkflowStep =
    requestedStep === "upload" || requestedStep === "repair" || requestedStep === "contract" || requestedStep === "report"
      ? requestedStep
      : deriveCurrentStep(resolvedSnapshot);
  const returnHref = buildReturnHref(new URLSearchParams(searchParams.toString()), viewMode, workflowStep, effectiveSessionId);
  const sectionIds = ["current-session", ...workflowGuideSections.map((section) => section.id), "report-mode-differences", "deep-reference"];

  return (
    <main className={`min-h-screen px-5 ${embedded ? "py-5" : "py-8"} lg:px-8`}>
      <div className={`mx-auto ${embedded ? "max-w-none" : "max-w-7xl"} space-y-6`}>
        <section className="rounded-[28px] border border-line bg-white/80 px-6 py-6 shadow-[0_18px_40px_rgba(15,23,42,0.06)]">
          <div className="flex flex-col gap-4 xl:flex-row xl:items-start xl:justify-between">
            <div className="space-y-2">
              <p className="eyebrow">Guide + Reference</p>
              <h1 className="section-title text-3xl text-foreground">Workflow guidance for the current dataset and report flow</h1>
              <p className="max-w-4xl text-sm leading-7 text-muted">
                This page is tied to the active workflow. It explains the current dataset context, the purpose of each
                module, the report-mode differences, and the technical rules that keep the builder honest.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                href={returnHref}
                className="rounded-full border border-line bg-white px-4 py-2 text-sm font-semibold text-stone-700 transition hover:border-line-strong"
                data-testid="reference-return-to-workflow"
              >
                {`Back to ${workflowStep === "upload" ? "Module 1" : workflowStep === "repair" ? "Module 2" : workflowStep === "contract" ? "Module 3" : "Module 4"}`}
              </Link>
              <Link
                href={changeViewHref(new URLSearchParams(searchParams.toString()), "guided")}
                className={`rounded-full px-4 py-2 text-sm font-semibold transition ${
                  viewMode === "guided" ? "bg-accent text-white" : "border border-line bg-white text-stone-700 hover:border-line-strong"
                }`}
              >
                Guided notes
              </Link>
              <Link
                href={changeViewHref(new URLSearchParams(searchParams.toString()), "classic")}
                className={`rounded-full px-4 py-2 text-sm font-semibold transition ${
                  viewMode === "classic" ? "bg-accent text-white" : "border border-line bg-white text-stone-700 hover:border-line-strong"
                }`}
              >
                Classic detail
              </Link>
            </div>
          </div>
        </section>

        <div className="grid gap-6 xl:grid-cols-[260px_minmax(0,1fr)]">
          <aside className="xl:sticky xl:top-6 xl:self-start">
            <nav className="rounded-[24px] border border-line bg-white/75 p-4">
              <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">Jump to</p>
              <div className="mt-3 flex flex-wrap gap-2 xl:flex-col">
                {sectionIds.map((sectionId) => (
                  <Link
                    key={sectionId}
                    href={currentSectionHref(new URLSearchParams(searchParams.toString()), sectionId)}
                    className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-stone-700 transition hover:border-line-strong"
                  >
                    {humanizeSection(sectionId)}
                  </Link>
                ))}
              </div>
            </nav>
          </aside>

          <div className="space-y-6">
            <section id="current-session" className="rounded-[28px] border border-line bg-white/80 p-6">
              <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                <div className="space-y-2">
                  <p className="eyebrow">Current session</p>
                  <h2 className="section-title text-2xl text-foreground">What this workflow is currently using</h2>
                  <p className="text-sm leading-7 text-muted">
                    This summary is pulled from the active session when one is available.
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  <span className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-stone-700">
                    {`View: ${viewMode === "guided" ? "Guided" : "Classic"}`}
                  </span>
                  <span className="rounded-full border border-line bg-surface px-3 py-1.5 text-sm text-stone-700">
                    {`Current module: ${humanizeSection(workflowStep)}`}
                  </span>
                </div>
              </div>
              <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-4">
                <ReferenceStat label="Dataset" value={datasetName(resolvedSnapshot)} />
                <ReferenceStat label="Selected sheet" value={resolvedSnapshot?.session.selected_sheet ?? resolvedSnapshot?.profile?.ingestion_audit?.selected_sheet ?? "Not selected"} />
                <ReferenceStat label="Domain lens" value={resolvedSnapshot?.session.preferred_domain ?? "auto"} />
                <ReferenceStat label="Grain" value={resolvedSnapshot?.semantic_model?.grain ?? resolvedSnapshot?.profile?.row_meaning ?? "Pending"} />
                <ReferenceStat label="Readiness" value={resolvedSnapshot?.modeling_readiness?.status ?? resolvedSnapshot?.profile?.readiness_decision?.status ?? "Pending"} />
                <ReferenceStat label="Question" value={resolvedSnapshot?.report_contract?.raw_prompt ?? resolvedSnapshot?.report_intent?.operator_question ?? "Not defined"} />
                <ReferenceStat label="Story title" value={resolvedSnapshot?.report_storyboard?.story_title ?? "Not defined"} />
                <ReferenceStat label="Report mode" value={resolvedSnapshot?.report_storyboard?.report_mode ?? resolvedSnapshot?.report_contract?.report_mode ?? "Not selected"} />
              </div>
              {loadError ? (
                <div className="mt-4 rounded-[20px] border border-warning/30 bg-warning-soft/35 px-4 py-3 text-sm leading-6 text-muted">
                  {`Session context could not be refreshed live: ${loadError}`}
                </div>
              ) : null}
              {!resolvedSnapshot ? (
                <div className="mt-4 rounded-[20px] border border-dashed border-line-strong bg-surface px-4 py-4 text-sm leading-6 text-muted">
                  No active session context is available. The guide still explains the workflow, but the dataset and report
                  summary cards are generic until a session is loaded.
                </div>
              ) : null}
            </section>

            {workflowGuideSections.map((section) => (
              <section key={section.id} id={section.id} className="rounded-[28px] border border-line bg-white/80 p-6">
                <div className="space-y-2">
                  <p className="eyebrow">{section.eyebrow}</p>
                  <h2 className="section-title text-2xl text-foreground">{section.title}</h2>
                  <p className="text-sm leading-7 text-muted">{section.summary}</p>
                  <div className="rounded-[20px] border border-line bg-surface px-4 py-3 text-sm leading-6 text-muted">
                    {viewMode === "guided" ? section.guidedSummary : section.classicSummary}
                  </div>
                </div>
                <div className="mt-5 grid gap-4 xl:grid-cols-2">
                  <ReferenceBucket title="Important" items={section.important} />
                  <ReferenceBucket title="Should know" items={section.shouldKnow} />
                  <ReferenceBucket title="Nice to know" items={section.niceToKnow} />
                  <ReferenceBucket title="Tips" items={section.tips} />
                </div>
                {section.id === "module2-fix" ? (
                  <div id="module2-checks" className="mt-5 space-y-4">
                    <div className="space-y-2">
                      <p className="text-sm font-semibold text-foreground">Module 2 checks and quality taxonomy</p>
                      <p className="text-sm leading-6 text-muted">
                        These are the checks the repair step uses to explain why a field or fix is safe, restricted, deferred, or excluded.
                      </p>
                    </div>
                    <div className="grid gap-3 md:grid-cols-2">
                      {module2Checks.map((check) => (
                        <article key={check.id} className="rounded-[22px] border border-line bg-surface p-4">
                          <p className="text-sm font-semibold text-foreground">{check.title}</p>
                          <p className="mt-2 text-sm leading-6 text-muted">{check.description}</p>
                          <p className="mt-2 text-xs uppercase tracking-[0.16em] text-stone-600">{check.whyItMatters}</p>
                        </article>
                      ))}
                    </div>
                  </div>
                ) : null}
                {section.id === "module3-define-report" ? (
                  <div id="report-builder-reference" className="mt-5 grid gap-3 md:grid-cols-2">
                    {[
                      ["Generated questions", "LLM-proposed questions grounded in the cleaned dataset and semantic model."],
                      ["Operator question", "The source-of-truth ask that owns the draft."],
                      ["Decision summary", "The concise takeaway the report should help the user make."],
                      ["Story title", "The main Module 4 title."],
                      ["Subtitle", "Scope, time horizon, or framing detail."],
                      ["Audience", "How much detail and framing the report should expose."],
                      ["Analysis type", "Whether the report is primarily summary, trend, comparison, diagnostic, or monitoring."],
                      ["Report mode", "Whether the report is executive, operational, or analyst in final structure."],
                      ["Confirmation gate", "The final validation that unlocks Module 4."],
                    ].map(([title, body]) => (
                      <article key={title} className="rounded-[22px] border border-line bg-surface p-4">
                        <p className="text-sm font-semibold text-foreground">{title}</p>
                        <p className="mt-2 text-sm leading-6 text-muted">{body}</p>
                      </article>
                    ))}
                  </div>
                ) : null}
              </section>
            ))}

            <section id="report-mode-differences" className="rounded-[28px] border border-line bg-white/80 p-6">
              <p className="eyebrow">Report builder modes</p>
              <h2 className="section-title text-2xl text-foreground">Executive vs operational vs analyst</h2>
              <p className="mt-2 text-sm leading-7 text-muted">
                Report mode should change more than wording. It should change density, section budget, and the kind of answer the report prioritizes.
              </p>
              <div className="mt-5 grid gap-4 md:grid-cols-3">
                {reportModeDifferences.map((mode) => (
                  <article key={mode.mode} className="rounded-[24px] border border-line bg-surface p-5">
                    <p className="text-sm font-semibold text-foreground">{humanizeSection(mode.mode)}</p>
                    <div className="mt-3 space-y-2 text-sm leading-6 text-muted">
                      <p><span className="font-semibold text-foreground">Best for:</span> {mode.bestFor}</p>
                      <p><span className="font-semibold text-foreground">Focus:</span> {mode.defaultFocus}</p>
                      <p><span className="font-semibold text-foreground">Evidence:</span> {mode.evidenceDensity}</p>
                      <p><span className="font-semibold text-foreground">Shape:</span> {mode.sectionShape}</p>
                    </div>
                  </article>
                ))}
              </div>
            </section>

            <section id="deep-reference" className="rounded-[28px] border border-line bg-white/80 p-6">
              <p className="eyebrow">Deep reference</p>
              <h2 className="section-title text-2xl text-foreground">Archetypes, lint rules, and technical reminders</h2>
              <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                {templateDefinitions.map((template) => (
                  <article key={template.name} className="rounded-[24px] border border-line bg-surface p-5">
                    <p className="text-xs uppercase tracking-[0.16em] text-muted">{template.audience_mode}</p>
                    <h3 className="mt-2 text-lg font-semibold text-foreground">{template.name}</h3>
                    <p className="mt-3 text-sm leading-6 text-muted">{template.objective}</p>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {(template.preferred_visuals ?? []).map((visual) => (
                        <span key={visual} className="rounded-full border border-line bg-white px-3 py-1 text-xs text-stone-700">
                          {visual}
                        </span>
                      ))}
                    </div>
                  </article>
                ))}
              </div>
              <div className="mt-5 grid gap-3 md:grid-cols-2">
                {visualLintRules.map((rule) => (
                  <article key={rule.rule_id} className="rounded-[20px] border border-line bg-surface px-4 py-3 text-sm leading-6 text-muted">
                    <p className="font-semibold text-foreground">{rule.rule_id}</p>
                    <p className="mt-1">{rule.description}</p>
                    <p className="mt-2 text-xs uppercase tracking-[0.16em] text-stone-600">{rule.threshold}</p>
                  </article>
                ))}
              </div>
              <div className="mt-5 grid gap-2">
                {technicalReferenceNotes.map((note) => (
                  <div key={note} className="rounded-[18px] bg-surface px-3 py-2 text-sm leading-6 text-muted">
                    {note}
                  </div>
                ))}
              </div>
            </section>
          </div>
        </div>
      </div>
    </main>
  );
}

function ReferenceStat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[20px] border border-line bg-surface px-4 py-3">
      <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
      <p className="mt-2 text-sm font-semibold text-foreground">{value}</p>
    </div>
  );
}

function ReferenceBucket({ title, items }: { title: string; items: string[] }) {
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

function humanizeSection(value: string) {
  return value
    .replace(/[-_]/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}
