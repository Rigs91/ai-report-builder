"use client";

import type { ReactNode } from "react";
import { BookOpenText, Database, ShieldCheck, WandSparkles } from "lucide-react";

import { formatDateTime, formatFileSize, sentenceCase } from "@/lib/format";
import type { ReportContract, SessionSnapshot } from "@/lib/types";

import { Badge } from "./ui/badge";
import { Card } from "./ui/card";

interface MethodologyPanelProps {
  snapshot?: SessionSnapshot | null;
  reportContract?: ReportContract | null;
  activeModule?: "upload" | "repair" | "intent" | "contract" | "report";
}

export function MethodologyPanel({
  snapshot,
  reportContract,
  activeModule = "report",
}: MethodologyPanelProps) {
  const methodology = snapshot?.methodology;
  const profile = snapshot?.profile;
  const repairPlan = snapshot?.repair_plan;
  const repairReceipt = snapshot?.repair_execution_receipt;
  const workingLayerSummary = snapshot?.working_layer_summary;
  const residualRiskSummary = snapshot?.residual_risk_summary;
  const modelingReadiness = snapshot?.modeling_readiness;
  const effectiveReportContract = (snapshot?.report_contract ?? reportContract ?? null) as ReportContract | null;
  const reportPlan = snapshot?.report_plan;
  const computedReport = snapshot?.computed_report_data;
  const renderedReport = snapshot?.rendered_report;
  const refinementHistory = snapshot?.refinement_history ?? [];
  const evaluationResults = snapshot?.evaluation_results;
  const exportArtifacts = renderedReport?.export_artifacts ?? [];

  const reportPlanItems = reportPlan
    ? [
        `Archetype selected: ${sentenceCase(reportPlan.archetype ?? "executive_summary")}. Audience mode: ${sentenceCase(reportPlan.audience_mode ?? "executive")}.`,
        `${reportPlan.sections?.length ?? 0} planned sections with ${
          reportPlan.sections?.flatMap((section) => section.metrics ?? []).length ?? 0
        } explicit metric definitions.`,
        ...(reportPlan.assumptions?.slice(0, 1).map((assumption) => `Planning assumption: ${assumption}`) ?? []),
      ]
    : [];

  const reportOutputItems =
    renderedReport || computedReport
      ? [
          `${computedReport?.metrics?.length ?? 0} KPI metrics and ${computedReport?.visuals?.length ?? 0} chart/table payloads computed for the report surface.`,
          `Rendered title: ${renderedReport?.title_text ?? "Pending title"}.`,
          `Template variant: ${sentenceCase(renderedReport?.template_variant ?? "pending template")}.`,
          `Revision count: ${renderedReport?.revision_count ?? 0}.`,
          renderedReport?.export_ready
            ? "The rendered report is currently marked export-ready."
            : "The rendered report still needs an export run before it can be marked export-ready.",
        ]
      : [];

  const lineageItems = dedupe([
    ...(methodology?.lineage_summary ?? []),
    snapshot?.session.raw_upload_available
      ? "Raw upload remains preserved in immutable storage."
      : "Raw upload not yet available.",
    snapshot?.session.cleaned_dataset_available
      ? "Cleaned working layer exists separately from the raw upload."
      : "Cleaned working layer is still pending approval.",
    ...(methodology?.raw_dataset_path ? [`Raw dataset path: ${methodology.raw_dataset_path}.`] : []),
    ...(methodology?.cleaned_dataset_path ? [`Cleaned dataset path: ${methodology.cleaned_dataset_path}.`] : []),
    ...(methodology?.excluded_fields?.length
      ? [`Excluded fields: ${methodology.excluded_fields.join(", ")}.`]
      : []),
    ...(snapshot?.transformation_log?.length
      ? [`${snapshot.transformation_log.length} transformation log entries were recorded for this session.`]
      : []),
  ]);

  const refinementItems = dedupe([
    ...(methodology?.refinement_summary ?? []),
    ...(methodology?.refinement_history ?? []),
    ...refinementHistory.map(
      (entry) =>
        `${formatDateTime(entry.created_at)} | ${
          entry.recomputed ? "Recomputed" : "Wording only"
        } ${sentenceCase(entry.scope ?? "summary")}: ${entry.instruction}`,
    ),
  ]);

  const exportItems = dedupe([
    ...(methodology?.export_summary ?? []),
    ...exportArtifacts.map(
      (artifact) =>
        `${artifact.file_name ?? "Pending export"} | ${(artifact.format ?? "html").toUpperCase()} | ${formatFileSize(artifact.size_bytes)} | ${formatDateTime(artifact.created_at)}`,
    ),
  ]);

  const evaluationItems = dedupe([
    ...(methodology?.evaluation_summary ?? []),
    ...(evaluationResults?.summary ?? []),
    ...(evaluationResults?.outcomes?.map(
      (outcome) =>
        `${outcome.case_id}: ${outcome.passed ? "Passed" : "Needs review"}${
          outcome.notes?.[0] ? ` | ${outcome.notes[0]}` : ""
        }`,
    ) ?? []),
  ]);

  const formulaItems = dedupe([
    ...(methodology?.formula_drilldown ?? []),
    ...(methodology?.metric_definitions ?? []),
    ...(computedReport?.metrics?.map((metric) => {
      const parts = [
        metric.formula ? `Formula: ${metric.formula}` : "Formula: direct metric value",
        metric.aggregation ? `Aggregation: ${metric.aggregation}` : null,
        metric.source_fields?.length ? `Source fields: ${metric.source_fields.join(", ")}` : null,
        metric.grain_note ? `Grain: ${metric.grain_note}` : null,
      ].filter((value): value is string => Boolean(value));
      return `${metric.name} | ${parts.join(" | ")}`;
    }) ?? []),
  ]);

  const analyzeCompactItems = dedupe([
    ...(methodology?.profile_highlights ?? []),
    ...(profile
      ? [
          `${profile.row_count} rows and ${profile.column_count} columns detected.`,
          `Lens: ${sentenceCase(profile.preferred_domain ?? "auto")}.`,
          `Extract family: ${sentenceCase((profile.extract_family ?? "unknown").replace(/_/g, " "))}.`,
          `Row meaning: ${profile.row_meaning}.`,
          ...(profile.ingestion_audit?.selected_sheet ? [`Selected sheet: ${profile.ingestion_audit.selected_sheet}.`] : []),
          ...(profile.ingestion_audit?.supporting_sheets?.length ? [`Supporting sheets: ${profile.ingestion_audit.supporting_sheets.join(", ")}.`] : []),
          `Readiness: ${sentenceCase(profile.readiness_decision?.status ?? "needs_review")}.`,
          `${profile.quality_findings?.length ?? profile.issues?.length ?? 0} profiling findings surfaced.`,
        ]
      : []),
  ]);

  const repairCompactItems = dedupe([
    ...(repairPlan?.summary ?? []),
    ...(repairReceipt?.summary ?? []),
  ]);

  const workingLayerItems = dedupe([
    ...(workingLayerSummary?.summary ?? []),
    ...(modelingReadiness?.reasons ?? []),
    snapshot?.cleaned_dataset
      ? `Working layer path: ${snapshot.cleaned_dataset.cleaned_path}.`
      : "Working layer is still pending approval.",
  ]);

  const residualItems = dedupe([
    ...(residualRiskSummary?.summary ?? []),
    ...((residualRiskSummary?.items ?? []).map((item) => `${item.title}: ${item.description}`)),
  ]);

  const contractItems = dedupe([
    effectiveReportContract?.business_question ? `Business question: ${effectiveReportContract.business_question}` : "",
    effectiveReportContract?.audience ? `Audience: ${sentenceCase(effectiveReportContract.audience)}.` : "",
    effectiveReportContract?.analysis_type
      ? `Analysis type: ${sentenceCase(effectiveReportContract.analysis_type)}.`
      : "",
    effectiveReportContract?.recommended_archetype
      ? `Archetype: ${effectiveReportContract.recommended_archetype}.`
      : "",
    effectiveReportContract?.primary_measure ? `Primary measure: ${effectiveReportContract.primary_measure}` : "",
    effectiveReportContract?.primary_dimension ? `Primary dimension: ${effectiveReportContract.primary_dimension}` : "",
    effectiveReportContract?.primary_time_field ? `Primary time field: ${effectiveReportContract.primary_time_field}` : "",
    ...(effectiveReportContract?.follow_up_questions?.slice(0, 2).map((question: string) => `Follow-up: ${question}`) ?? []),
    ...(effectiveReportContract?.quality_notes?.slice(0, 2).map((note: string) => `Quality note: ${note}`) ?? []),
  ]);

  if (activeModule === "upload") {
    return (
      <Card className="space-y-5 p-6 xl:sticky xl:top-6">
        <div className="space-y-3">
          <p className="eyebrow">Analyze context</p>
          <div className="space-y-2">
            <h2 className="section-title text-2xl text-foreground">Step-scoped trust view</h2>
            <p className="text-sm leading-7 text-muted">
              This panel only shows what matters for dataset analysis right now: ingest quality, readiness, and the repair handoff.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone="accent">{sentenceCase(snapshot?.session.stage ?? "ready_for_upload")}</Badge>
            <Badge tone="neutral">{snapshot?.session.upload_name ?? "No upload yet"}</Badge>
          </div>
        </div>

        <PanelSection
          title="Profile highlights"
          icon={<Database className="h-4 w-4 text-accent" />}
          items={analyzeCompactItems}
          emptyLabel="Upload a dataset to surface structural highlights."
        />

        <PanelSection
          title="Repair handoff"
          icon={<WandSparkles className="h-4 w-4 text-warning" />}
          items={[
            ...(profile?.repair_handoff?.safe_recommendations?.slice(0, 3).map((item) => item.description) ?? []),
            ...(profile?.repair_handoff?.review_required?.slice(0, 2).map((item) => item.description) ?? []),
          ]}
          emptyLabel="Repair recommendations will appear here after profiling runs."
        />

        <PanelSection
          title="Deterministic boundary"
          icon={<ShieldCheck className="h-4 w-4 text-accent" />}
          items={[
            "Profiling diagnoses the upload but does not mutate the raw data.",
            "Low-confidence findings stay reviewable before the repair step.",
            "The raw upload remains preserved separately from the later working layer.",
          ]}
        />
      </Card>
    );
  }

  if (activeModule === "repair") {
    return (
      <Card className="space-y-5 p-6 xl:sticky xl:top-6">
        <div className="space-y-3">
          <p className="eyebrow">Fix context</p>
          <div className="space-y-2">
            <h2 className="section-title text-2xl text-foreground">Proof-first trust view</h2>
            <p className="text-sm leading-7 text-muted">
              This panel stays scoped to the repair module so users can review strategy, proof, residual risk, and the working-layer handoff without report-stage noise.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone={repairReceipt ? "accent" : "neutral"}>
              {repairReceipt ? "Proof ready" : "Awaiting approval"}
            </Badge>
            <Badge tone={snapshot?.cleaned_dataset ? "accent" : "warning"}>
              {snapshot?.cleaned_dataset ? "Working layer exists" : "Working layer pending"}
            </Badge>
          </div>
        </div>

        <PanelSection
          title="Repair strategy"
          icon={<WandSparkles className="h-4 w-4 text-warning" />}
          items={repairCompactItems}
          emptyLabel="Repair strategy notes will appear here after the repair plan is generated."
        />

        <PanelSection
          title="Working layer"
          icon={<Database className="h-4 w-4 text-accent" />}
          items={workingLayerItems}
          emptyLabel="Working-layer notes will appear here after approval."
        />

        <PanelSection
          title="Residual risk"
          icon={<ShieldCheck className="h-4 w-4 text-danger" />}
          items={residualItems}
          emptyLabel="Residual risk notes will appear here after execution."
        />

        <PanelSection
          title="Deterministic boundary"
          icon={<ShieldCheck className="h-4 w-4 text-accent" />}
          items={[
            "The AI suggests repairs, but deterministic code previews and applies them.",
            "Execution proof comes from receipts and row-level change counts, not generated prose.",
            "Module 3 inherits the working-layer summary and residual-risk artifacts directly.",
          ]}
        />
      </Card>
    );
  }

  if (activeModule === "contract") {
    return (
      <Card className="space-y-5 p-6 xl:sticky xl:top-6">
        <div className="space-y-3">
          <p className="eyebrow">Contract context</p>
          <div className="space-y-2">
            <h2 className="section-title text-2xl text-foreground">Report-contract trust view</h2>
            <p className="text-sm leading-7 text-muted">
              This panel stays scoped to the contract module so the semantic preview, contract constraints, and planning
              handoff remain visible without report-stage noise.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone={effectiveReportContract ? "accent" : "neutral"}>
              {effectiveReportContract ? "Contract ready" : "Awaiting contract"}
            </Badge>
            <Badge tone={snapshot?.semantic_model ? "accent" : "warning"}>
              {snapshot?.semantic_model ? "Semantic model ready" : "Semantic model pending"}
            </Badge>
          </div>
        </div>

        <PanelSection
          title="Contract summary"
          icon={<BookOpenText className="h-4 w-4 text-accent" />}
          items={contractItems}
          emptyLabel="Build the report contract to surface the planning summary."
        />

        <PanelSection
          title="Deterministic boundary"
          icon={<ShieldCheck className="h-4 w-4 text-accent" />}
          items={[
            "The report contract locks the planning scope before generation begins.",
            "The contract can be refreshed without inventing charts or metrics by hand.",
            "Module 4 remains renderer-owned and deterministic.",
          ]}
        />
      </Card>
    );
  }

  return (
    <Card className="space-y-5 p-6 xl:sticky xl:top-6">
      <div className="space-y-3">
        <p className="eyebrow">Methodology and audit</p>
        <div className="space-y-2">
          <h2 className="section-title text-2xl text-foreground">Trust rail</h2>
          <p className="text-sm leading-7 text-muted">
            This panel keeps the deterministic boundary visible so operators can see what changed,
            what was inferred, and what still needs judgment.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge tone="accent">{sentenceCase(snapshot?.session.stage ?? "ready_for_upload")}</Badge>
          <Badge tone="neutral">
            {snapshot?.session.raw_upload_available ? "Raw preserved" : "No raw upload yet"}
          </Badge>
          <Badge tone={snapshot?.session.cleaned_dataset_available ? "accent" : "warning"}>
            {snapshot?.session.cleaned_dataset_available ? "Cleaned working layer ready" : "Cleaned layer pending"}
          </Badge>
        </div>
      </div>

      <PanelSection
        title="Lineage"
        icon={<Database className="h-4 w-4 text-accent" />}
        items={lineageItems}
        emptyLabel="Lineage notes will appear here as the session advances."
      />

      <PanelSection
        title="Profile highlights"
        icon={<Database className="h-4 w-4 text-accent" />}
        items={
          methodology?.profile_highlights ??
          (profile
            ? [
                `${profile.row_count} rows and ${profile.column_count} columns detected.`,
                `Quality score currently ${Math.round((profile.quality_score ?? 0) * 100)} percent.`,
                `${profile.issues?.length ?? 0} structural issues surfaced during profiling.`,
              ]
            : [])
        }
        emptyLabel="Upload a dataset to surface structural highlights."
      />

      <PanelSection
        title="Repair lineage"
        icon={<WandSparkles className="h-4 w-4 text-warning" />}
        items={methodology?.repair_summary ?? repairPlan?.summary ?? []}
        emptyLabel="Approved repairs and transformation notes will appear here."
      />

      <PanelSection
        title="Deterministic boundary"
        icon={<ShieldCheck className="h-4 w-4 text-accent" />}
        items={
          methodology?.deterministic_boundary ?? [
            "Numeric calculations remain deterministic and code-driven.",
            "The UI only exposes reviewable repair actions before semantic inference.",
            "Raw uploads are preserved separately from cleaned working snapshots.",
          ]
        }
      />

      <PanelSection
        title="Report plan"
        icon={<BookOpenText className="h-4 w-4 text-accent" />}
        items={reportPlanItems}
        emptyLabel="The report plan appears after the report contract is converted into a fixed archetype and section structure."
      />

      <PanelSection
        title="Report output"
        icon={<Database className="h-4 w-4 text-warning" />}
        items={reportOutputItems}
        emptyLabel="Computed metrics, rendered blocks, and report caveats will appear here after generation."
      />

      <PanelSection
        title="Refinement history"
        icon={<WandSparkles className="h-4 w-4 text-accent" />}
        items={refinementItems}
        emptyLabel="Refinement requests and recompute decisions will appear here after the first revision."
      />

      <PanelSection
        title="Export metadata"
        icon={<BookOpenText className="h-4 w-4 text-warning" />}
        items={exportItems}
        emptyLabel="Export metadata will appear here after HTML or PDF generation."
      />

      <PanelSection
        title="Evaluation"
        icon={<ShieldCheck className="h-4 w-4 text-accent" />}
        items={evaluationItems}
        emptyLabel="Evaluation results will appear here after running the report checks."
      />

      <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4">
        <div className="flex items-center gap-2">
          <BookOpenText className="h-4 w-4 text-foreground" />
          <p className="text-sm font-semibold text-foreground">Contract snapshot</p>
        </div>
        {effectiveReportContract ? (
          <div className="space-y-3">
            <p className="text-sm leading-6 text-muted">{effectiveReportContract.business_question}</p>
            <div className="flex flex-wrap gap-2">
              <Badge tone="accent">{sentenceCase(effectiveReportContract.audience ?? "general")}</Badge>
              <Badge tone="neutral">{sentenceCase(effectiveReportContract.analysis_type ?? "summary")}</Badge>
              <Badge tone={effectiveReportContract.status === "confirmed" ? "accent" : "warning"}>
                {sentenceCase(effectiveReportContract.status ?? "draft")}
              </Badge>
              {effectiveReportContract.recommended_archetype ? (
                <Badge tone="neutral">{effectiveReportContract.recommended_archetype}</Badge>
              ) : null}
            </div>
            <div className="grid gap-2 md:grid-cols-2">
              <Badge tone="neutral">{effectiveReportContract.primary_measure ?? "No primary measure"}</Badge>
              <Badge tone="neutral">{effectiveReportContract.primary_dimension ?? "No primary dimension"}</Badge>
              <Badge tone="neutral">{effectiveReportContract.primary_time_field ?? "No time field"}</Badge>
              <Badge tone="neutral">{effectiveReportContract.comparison_measure ?? "No comparison measure"}</Badge>
            </div>
          </div>
        ) : (
          <p className="text-sm leading-6 text-muted">
            The report contract summary will appear after the reporting goal is captured.
          </p>
        )}
      </div>

      <PanelSection
        title="Formula drilldown"
        icon={<BookOpenText className="h-4 w-4 text-accent" />}
        items={formulaItems}
        emptyLabel="Formula-level drilldown will appear after report computation."
      />

      <PanelSection
        title="Caveats"
        icon={<ShieldCheck className="h-4 w-4 text-danger" />}
        items={methodology?.caveats ?? []}
        emptyLabel="Any remaining caveats will be collected here as the flow progresses."
      />
    </Card>
  );
}

function PanelSection({
  title,
  icon,
  items,
  emptyLabel,
}: {
  title: string;
  icon: ReactNode;
  items: string[];
  emptyLabel?: string;
}) {
  return (
    <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4">
      <div className="flex items-center gap-2">
        {icon}
        <p className="text-sm font-semibold text-foreground">{title}</p>
      </div>
      <div className="space-y-2">
        {(items.length > 0 ? items : [emptyLabel ?? "No items yet."]).map((item) => (
          <div key={item} className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">
            {item}
          </div>
        ))}
      </div>
    </div>
  );
}

function dedupe(items: string[]) {
  return Array.from(new Set(items.filter((item): item is string => item.trim().length > 0)));
}
