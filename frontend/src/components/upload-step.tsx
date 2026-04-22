"use client";

import type { ChangeEvent, ReactNode } from "react";
import { useDeferredValue, useState } from "react";
import {
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  Database,
  FileSpreadsheet,
  Layers3,
  Search,
  ShieldCheck,
  ShieldAlert,
  Sparkles,
  WandSparkles,
} from "lucide-react";

import { formatNumber, formatPercent, sentenceCase } from "@/lib/format";
import type {
  DatasetProfile,
  DemoDatasetInfo,
  IngestionPreview,
  Module1ReadinessSummary,
  ModuleIssue,
  RunState,
  SessionSnapshot,
} from "@/lib/types";

import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

type ProfilePage = "overview" | "fields" | "risks" | "handoff";
type FieldFilter = "all" | "risky" | "ambiguous" | "measure" | "time" | "candidate_key";

export interface UploadStepProps {
  profile?: DatasetProfile | null;
  ingestionPreview?: IngestionPreview | null;
  runState?: RunState | null;
  readinessSummary?: Module1ReadinessSummary | null;
  moduleIssue?: ModuleIssue | null;
  isBusy: boolean;
  uploadName?: string | null;
  isActive: boolean;
  preferredDomain?: string;
  selectedSheet?: string | null;
  supportingSheets?: string[];
  semanticPack?: SessionSnapshot["semantic_pack"] | null;
  semanticPackName?: string | null;
  demoDatasets: DemoDatasetInfo[];
  isLoadingDemo: boolean;
  isUploadingSemanticPack?: boolean;
  onFileSelected: (file: File) => Promise<void>;
  onSemanticPackSelected?: (file: File) => Promise<void>;
  onLoadDemo: (datasetId: string) => Promise<void>;
  onUpdateAnalysisContext?: (payload: { preferredDomain?: string; selectedSheet?: string | null }) => Promise<void>;
  onRetryProfile?: () => Promise<void>;
  onContinue?: () => void;
}

const PROFILE_PAGES: Array<{ id: ProfilePage; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "fields", label: "Fields" },
  { id: "risks", label: "Risks" },
  { id: "handoff", label: "Repair handoff" },
];

const DATASET_INPUT_ID = "module1-dataset-input";
const SEMANTIC_PACK_INPUT_ID = "module1-semantic-pack-input";

const DOMAIN_CHOICES: Array<{
  id: string;
  label: string;
  detail: string;
  recommended?: boolean;
}> = [
  {
    id: "healthcare",
    label: "Healthcare",
    detail: "Demo-optimized lens for encounter, clinical, and revenue-cycle extracts.",
  },
  {
    id: "auto",
    label: "Auto-detect",
    detail: "Recommended default. Lets the profiler infer the domain from the workbook structure and field names.",
    recommended: true,
  },
];

const PORTFOLIO_DEMO_IDS = new Set(["hc_showcase_payer_balance_denial", "hc_upload_wait_by_patient_segment"]);

function moduleIssueMessage(issue: ModuleIssue | null): string | null {
  if (!issue) {
    return null;
  }

  return issue.retry_hint ? `${issue.message} ${issue.retry_hint}` : issue.message;
}

export function UploadStep({
  profile,
  ingestionPreview,
  runState,
  moduleIssue,
  isBusy,
  uploadName,
  isActive,
  preferredDomain = "auto",
  selectedSheet,
  supportingSheets = [],
  semanticPack,
  semanticPackName,
  demoDatasets,
  isLoadingDemo,
  isUploadingSemanticPack = false,
  onFileSelected,
  onSemanticPackSelected,
  onLoadDemo,
  onUpdateAnalysisContext,
  onRetryProfile,
  onContinue,
}: UploadStepProps) {
  const [page, setPage] = useState<ProfilePage>("overview");
  const [demoOpen, setDemoOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [filter, setFilter] = useState<FieldFilter>("all");
  const deferredFieldProfiles = useDeferredValue(profile?.field_profiles ?? profile?.fields ?? []);
  const deferredFindings = useDeferredValue(profile?.quality_findings ?? profile?.issues ?? []);
  const pageIndex = PROFILE_PAGES.findIndex((item) => item.id === page);
  const readinessStatus = profile?.readiness_decision?.status ?? "needs_review";
  const canContinue = Boolean(profile && readinessStatus !== "blocked" && onContinue && !isUploadingSemanticPack);
  const domainLabels = profile?.domain_hypothesis_labels ?? [];
  const availableSheets = profile?.ingestion_audit?.available_sheets ?? ingestionPreview?.available_sheets ?? [];
  const effectiveSupportingSheets =
    profile?.ingestion_audit?.supporting_sheets ?? ingestionPreview?.supporting_sheets ?? supportingSheets;
  const selectedSheetName = selectedSheet ?? profile?.ingestion_audit?.selected_sheet ?? ingestionPreview?.selected_sheet ?? null;
  const suggestedSheetName =
    profile?.ingestion_audit?.suggested_data_sheet ?? ingestionPreview?.suggested_data_sheet ?? selectedSheetName ?? "Not available yet";
  const hasProfileError = moduleIssue?.scope === "upload" && moduleIssue.kind === "profile_failed";
  const semanticWorkbookName = semanticPackName ?? semanticPack?.workbook_name ?? null;
  const uploadControlsDisabled = isBusy || isLoadingDemo || isUploadingSemanticPack;

  function demoButtonLabel(demo: DemoDatasetInfo) {
    if (demo.dataset_id === "hc_showcase_payer_balance_denial") {
      return "Try payer balance demo";
    }
    if (demo.dataset_id === "hc_upload_wait_by_patient_segment") {
      return "Try ED wait-time demo";
    }
    if (demo.dataset_id === "messy_healthcare_utilization") {
      return "Try messy healthcare demo";
    }
    if (demo.dataset_id === "messy_operations") {
      return "Try messy operations demo";
    }
    return `Try ${demo.title}`;
  }

  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }

    await onFileSelected(file);
    event.target.value = "";
  }

  async function handleSemanticPackChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file || !onSemanticPackSelected) {
      return;
    }

    await onSemanticPackSelected(file);
    event.target.value = "";
  }

  const filteredFields = deferredFieldProfiles.filter((field) => {
    const matchesSearch =
      search.trim().length === 0 ||
      field.name.toLowerCase().includes(search.toLowerCase()) ||
      field.normalized_name.toLowerCase().includes(search.toLowerCase());
    if (!matchesSearch) {
      return false;
    }

    if (filter === "risky") {
      return (field.null_ratio ?? 0) >= 0.25 || field.confidence === "low" || (field.warnings?.length ?? 0) > 0;
    }
    if (filter === "ambiguous") {
      return field.confidence === "low";
    }
    if (filter === "measure") {
      return field.semantic_role === "measure";
    }
    if (filter === "time") {
      return field.semantic_role === "time";
    }
    if (filter === "candidate_key") {
      return (profile?.dataset_summary?.candidate_keys ?? []).includes(field.name);
    }
    return true;
  });
  const fieldExplainer =
    "The field cards explain what each column likely means in this dataset, how safe it is to trust for downstream work, and what evidence supports that judgment. Hover the info badges for definitions of protected, candidate key, and cardinality.";

  return (
    <Card
      className={`space-y-6 p-7 transition duration-300 ${
        isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""
      }`}
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Module 1 - Ingest + Analyze</p>
          <div className="space-y-2">
            <h2 className="section-title text-3xl text-foreground">Profile the dataset before anything is repaired</h2>
            <p className="max-w-2xl text-sm leading-7 text-muted">
              This step chooses the analysis lens, selects the right workbook sheet, highlights structural and trust risks,
              and prepares a reviewable repair handoff. It does not silently clean, coerce, or mutate the raw data.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <label
            htmlFor={DATASET_INPUT_ID}
            className="inline-flex cursor-pointer items-center justify-center rounded-full bg-accent px-5 py-3 text-sm font-semibold text-white shadow-[0_12px_28px_rgba(30,106,100,0.24)] transition hover:bg-[#185952]"
          >
            {isBusy ? "Profiling dataset..." : uploadName ? "Replace dataset" : "Choose dataset"}
          </label>
          <label
            htmlFor={SEMANTIC_PACK_INPUT_ID}
            className="inline-flex cursor-pointer items-center justify-center rounded-full border border-line-strong bg-white px-5 py-3 text-sm font-semibold text-foreground transition hover:border-accent hover:text-accent"
          >
            {isUploadingSemanticPack
              ? "Attaching semantic workbook..."
              : semanticWorkbookName
                ? "Replace semantic workbook"
                : "Attach semantic workbook"}
          </label>
        </div>
      </div>

      <input
        id={DATASET_INPUT_ID}
        type="file"
        accept=".csv,.xlsx"
        aria-label="Choose dataset"
        className="sr-only"
        onChange={handleFileChange}
        disabled={uploadControlsDisabled}
      />

      <input
        id={SEMANTIC_PACK_INPUT_ID}
        type="file"
        accept=".xlsx,.xlsm,.xls"
        aria-label="Attach semantic workbook"
        className="sr-only"
        onChange={handleSemanticPackChange}
        disabled={uploadControlsDisabled || !onSemanticPackSelected}
      />

      <div className="rounded-[24px] border border-line bg-white/55 p-4">
        <div className="flex flex-col gap-4">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
                <Database className="h-4 w-4 text-accent" />
                Ingest setup
                <InfoHint
                  label="Ingest setup"
                  detail="Choose the domain lens and, for workbooks, confirm which sheet should be treated as the main table. Supporting sheets can still be used as evidence without changing the raw data."
                />
              </div>
              <p className="mt-2 text-sm leading-7 text-muted">
                Auto-detect is the general default. The healthcare lens is available when you want the demo-optimized
                encounter, clinical, and revenue-cycle interpretation.
              </p>
            </div>
            <Badge tone={preferredDomain === "healthcare" ? "accent" : "neutral"}>
              Lens: {preferredDomain === "healthcare" ? "Healthcare" : "Auto-detect"}
            </Badge>
          </div>

          <details
            open={demoOpen}
            onToggle={(event) => setDemoOpen(event.currentTarget.open)}
            className="rounded-[22px] border border-line bg-surface p-4"
          >
            <summary className="cursor-pointer list-none">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-sm font-semibold text-foreground">Use a reference dataset</p>
                  <p className="mt-1 text-sm leading-6 text-muted">
                    Demo datasets are available as an optional shortcut. Keep this collapsed when you already have a file to upload.
                  </p>
                </div>
                <Badge tone="neutral">{demoOpen ? "Expanded" : "Collapsed"}</Badge>
              </div>
            </summary>
            <div className="mt-4 grid gap-3 md:grid-cols-2 xl:grid-cols-2">
              {DOMAIN_CHOICES.map((choice) => {
                const active = preferredDomain === choice.id;
                return (
                  <button
                    key={choice.id}
                    type="button"
                    disabled={uploadControlsDisabled}
                    onClick={() => void onUpdateAnalysisContext?.({ preferredDomain: choice.id })}
                    className={`rounded-[22px] border p-4 text-left transition ${
                      active
                        ? "border-accent bg-accent-soft/40 shadow-[0_10px_28px_rgba(30,106,100,0.12)]"
                        : "border-line bg-white/80 hover:border-line-strong"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-sm font-semibold text-foreground">
                        {choice.label}
                        {choice.recommended ? " (Recommended)" : ""}
                      </p>
                    </div>
                    <p className="mt-2 text-sm leading-6 text-muted">{choice.detail}</p>
                  </button>
                );
              })}
            </div>
            <div className="mt-3 rounded-[18px] border border-line bg-white/70 px-4 py-3 text-sm leading-6 text-muted">
              Planned packs like Finance and Supply chain are intentionally hidden here until they have end-to-end guided support.
            </div>
          </details>

          <div className="rounded-[22px] border border-line bg-surface p-4">
            <div className="flex items-center gap-2">
              <p className="text-sm font-semibold text-foreground">Workflow glossary</p>
              <InfoHint
                label="Workflow glossary"
                detail="These definitions keep the guided workflow honest. They explain what Module 1 is inferring before any repair or report logic runs."
              />
            </div>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <GlossaryCard
                title="Grain"
                copy="What one row represents in the selected sheet, such as one encounter, one claim, or one transaction."
              />
              <GlossaryCard
                title="Extract family"
                copy="The likely source pattern of the sheet, such as encounter summary, operational backlog, or finance variance extract."
              />
              <GlossaryCard
                title="Protected fields"
                copy="Identifiers or coded reference fields that stay visible for traceability but should not be auto-used as KPIs."
              />
              <GlossaryCard
                title="Modeling safety"
                copy="Whether a field is safe to feed into Module 3 and Module 4 for grouping, trending, or KPI selection."
              />
            </div>
          </div>

          {availableSheets.length > 0 ? (
            <div className="grid gap-4 xl:grid-cols-[1fr_0.92fr]">
              <div className="rounded-[22px] border border-line bg-surface p-4">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-semibold text-foreground">Choose workbook sheet</p>
                  <InfoHint
                    label="Workbook sheet"
                    detail="The profiler scores each sheet and recommends the most table-like one. If the workbook starts on a README or data dictionary, you can override it here."
                  />
                </div>
                <p className="mt-2 text-sm leading-6 text-muted">
                  Recommended sheet: {suggestedSheetName}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {availableSheets.map((sheet) => {
                    const active = selectedSheetName === sheet.name;
                    return (
                      <button
                        key={sheet.name}
                        type="button"
                        disabled={uploadControlsDisabled}
                        onClick={() => void onUpdateAnalysisContext?.({ selectedSheet: sheet.name })}
                        className={`rounded-full border px-4 py-2 text-sm font-semibold transition ${
                          active
                            ? "border-accent bg-accent-soft text-accent"
                            : "border-line bg-white/75 text-muted hover:border-line-strong hover:text-foreground"
                        }`}
                      >
                        {sheet.name}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="rounded-[22px] border border-line bg-surface p-4">
                <div className="flex items-center gap-2">
                  <p className="text-sm font-semibold text-foreground">Supporting sheets</p>
                  <InfoHint
                    label="Supporting sheets"
                    detail="README and data-dictionary tabs can improve confidence by clarifying row meaning, field definitions, and expected usage without changing the raw data."
                  />
                </div>
                <p className="mt-2 text-sm leading-6 text-muted">
                  {effectiveSupportingSheets.length > 0
                    ? "These sheets are being used as evidence alongside the selected data sheet."
                    : "No supporting sheets were detected yet."}
                </p>
                <div className="mt-3 flex flex-wrap gap-2">
                  {effectiveSupportingSheets.length > 0 ? (
                    effectiveSupportingSheets.map((sheet) => (
                      <Badge key={sheet} tone="neutral">
                        {sheet}
                      </Badge>
                    ))
                  ) : (
                    <Badge tone="neutral">None detected</Badge>
                  )}
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </div>

      {!profile && ingestionPreview ? (
        <div className="rounded-[24px] border border-dashed border-line-strong bg-white/45 p-5">
          <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <ShieldAlert className="h-4 w-4 text-warning" />
                <p className="text-sm font-semibold text-foreground">Recovery ready</p>
              </div>
              <p className="text-sm leading-7 text-muted">
                {hasProfileError
                  ? moduleIssue?.message ?? "Profiling could not complete for this workbook."
                  : "The upload was accepted, and the workbook context is available for recovery even before profiling finishes."}
              </p>
              <div className="flex flex-wrap gap-2">
                <Badge tone={ingestionPreview.profileable === false ? "danger" : "accent"}>
                  {ingestionPreview.profileable === false ? "Needs recovery" : "Profileable"}
                </Badge>
                <Badge tone="neutral">{sentenceCase(ingestionPreview.file_type ?? "csv")}</Badge>
                {ingestionPreview.suggested_data_sheet ? (
                  <Badge tone="neutral">Suggested sheet: {ingestionPreview.suggested_data_sheet}</Badge>
                ) : null}
                {ingestionPreview.supporting_sheets?.length ? (
                  <Badge tone="neutral">Supporting sheets detected</Badge>
                ) : null}
                {runState?.status ? <Badge tone="neutral">Run state: {sentenceCase(runState.status)}</Badge> : null}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {onRetryProfile ? (
                <Button data-testid="retry-profile" disabled={uploadControlsDisabled} onClick={() => void onRetryProfile()}>
                  {moduleIssue?.retry_label ?? "Retry profile"}
                </Button>
              ) : null}
            </div>
          </div>
          <div className="mt-4 grid gap-4 xl:grid-cols-2">
            <div className="rounded-[22px] border border-line bg-surface p-4">
              <p className="text-sm font-semibold text-foreground">Sheet recovery</p>
              <p className="mt-2 text-sm leading-6 text-muted">
                Pick the workbook sheet that should be treated as the data table before retrying profile.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {availableSheets.length > 0 ? (
                  availableSheets.map((sheet) => {
                    const active = selectedSheetName === sheet.name;
                    return (
                      <button
                        key={sheet.name}
                        type="button"
                        disabled={uploadControlsDisabled}
                        onClick={() => void onUpdateAnalysisContext?.({ selectedSheet: sheet.name })}
                        className={`rounded-full border px-4 py-2 text-sm font-semibold transition ${
                          active
                            ? "border-accent bg-accent-soft text-accent"
                            : "border-line bg-white/75 text-muted hover:border-line-strong hover:text-foreground"
                        }`}
                      >
                        {sheet.name}
                      </button>
                    );
                  })
                ) : (
                  <Badge tone="neutral">No sheet choices yet</Badge>
                )}
              </div>
            </div>
            <div className="rounded-[22px] border border-line bg-surface p-4">
              <p className="text-sm font-semibold text-foreground">Supporting evidence</p>
              <p className="mt-2 text-sm leading-6 text-muted">
                Supporting sheets can improve confidence without mutating the raw workbook.
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                {effectiveSupportingSheets.length > 0 ? (
                  effectiveSupportingSheets.map((sheet) => (
                    <Badge key={sheet} tone="neutral">
                      {sheet}
                    </Badge>
                  ))
                ) : (
                  <Badge tone="neutral">None detected</Badge>
                )}
              </div>
              <div className="mt-4 text-xs leading-6 text-muted">
                {ingestionPreview.parse_warnings?.length
                  ? ingestionPreview.parse_warnings.join(" ")
                  : "No parsing warnings were recorded yet."}
              </div>
            </div>
          </div>
        </div>
      ) : null}

      <div className="rounded-[24px] border border-line bg-white/55 p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-2">
            <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <FileSpreadsheet className="h-4 w-4 text-accent" />
              Working dataset
            </div>
            <p className="text-sm text-muted">
              {uploadName ?? "No file uploaded yet. The first upload or demo load creates the working session automatically."}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Badge tone={preferredDomain === "healthcare" ? "accent" : "neutral"}>
              {preferredDomain === "healthcare" ? "Healthcare lens" : "Auto-detect lens"}
            </Badge>
            {selectedSheetName ? <Badge tone="neutral">Sheet: {selectedSheetName}</Badge> : null}
            {domainLabels.slice(0, 3).map((hypothesis) => (
              <Badge key={hypothesis} tone="accent">
                {sentenceCase(hypothesis)}
              </Badge>
            ))}
            {!profile && <Badge tone="neutral">CSV or XLSX</Badge>}
          </div>
        </div>
      </div>

      <SemanticWorkbookStatusCard
        semanticPack={semanticPack}
        semanticPackName={semanticWorkbookName}
        isUploadingSemanticPack={isUploadingSemanticPack}
      />

      <details className="rounded-[24px] border border-line bg-white/55 p-4">
        <summary className="cursor-pointer list-none">
          <div className="flex items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <WandSparkles className="h-4 w-4 text-accent" />
              Optional demo datasets
            </div>
            <Badge tone="neutral">Collapsed</Badge>
          </div>
          <p className="mt-2 max-w-2xl text-sm leading-7 text-muted">
            Use the bundled datasets to test the profiling and repair handoff without hunting for files.
          </p>
        </summary>
        <div className="mt-4 grid gap-3 md:grid-cols-2">
          {demoDatasets.length > 0 ? (
            demoDatasets.map((demo) => (
              <div key={demo.dataset_id} className="rounded-[22px] border border-line bg-surface p-4">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <p className="text-sm font-semibold text-foreground">{demo.title}</p>
                    <p className="mt-1 text-sm leading-6 text-muted">{demo.description}</p>
                  </div>
                  <Badge tone={PORTFOLIO_DEMO_IDS.has(demo.dataset_id) ? "accent" : "neutral"}>
                    {PORTFOLIO_DEMO_IDS.has(demo.dataset_id) ? "Portfolio demo" : demo.dataset_id}
                  </Badge>
                </div>
                {(demo.acceptable_report_archetypes ?? []).length > 0 ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {(demo.acceptable_report_archetypes ?? []).slice(0, 3).map((archetype: string) => (
                      <Badge key={`${demo.dataset_id}-${archetype}`} tone="neutral">
                        {archetype}
                      </Badge>
                    ))}
                  </div>
                ) : null}
                <div className="mt-4">
                  <Button
                    data-testid={`load-demo-${demo.dataset_id}`}
                    variant="secondary"
                    disabled={uploadControlsDisabled}
                    onClick={() => void onLoadDemo(demo.dataset_id)}
                  >
                    {isLoadingDemo ? "Loading demo..." : demoButtonLabel(demo)}
                  </Button>
                </div>
              </div>
            ))
          ) : (
            <div className="rounded-[20px] border border-dashed border-line-strong bg-surface p-5 text-sm text-muted md:col-span-2">
              Demo datasets will appear here when the backend reference endpoint is available.
            </div>
          )}
        </div>
      </details>

      {profile ? (
        <>
          <ReadinessBanner profile={profile} />
          <div className="flex flex-wrap gap-2">
            {PROFILE_PAGES.map((item) => (
              <button
                key={item.id}
                type="button"
                data-testid={`profile-page-${item.id}`}
                onClick={() => setPage(item.id)}
                className={`rounded-full border px-4 py-2 text-sm font-semibold transition ${
                  page === item.id
                    ? "border-accent bg-accent-soft text-accent"
                    : "border-line bg-white/70 text-muted hover:border-line-strong hover:text-foreground"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        </>
      ) : (
        <div className="rounded-[24px] border border-dashed border-line-strong bg-white/40 p-6 text-sm leading-7 text-muted">
          {moduleIssue?.scope === "upload"
            ? moduleIssueMessage(moduleIssue) ?? "The profile stage will surface ingest quality, field understanding, top risks, and the exact repair handoff once retry succeeds."
            : "The profile stage will surface ingest quality, field understanding, top risks, and the exact repair handoff once a dataset is uploaded or a demo is loaded."}
        </div>
      )}
      {profile ? (
        <>
          {page === "overview" ? (
            <OverviewPage profile={profile} />
          ) : null}
          {page === "fields" ? (
            <FieldsPage
              profile={profile}
              fieldProfiles={filteredFields}
              fieldExplainer={fieldExplainer}
              filter={filter}
              search={search}
              onFilterChange={setFilter}
              onSearchChange={setSearch}
            />
          ) : null}
          {page === "risks" ? (
            <RisksPage findings={deferredFindings} />
          ) : null}
          {page === "handoff" ? (
            <RepairHandoffPage profile={profile} canContinue={canContinue} onContinue={onContinue} />
          ) : null}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
            <Button
              variant="secondary"
              disabled={pageIndex === 0}
              onClick={() => setPage(PROFILE_PAGES[Math.max(0, pageIndex - 1)]!.id)}
            >
              <ChevronLeft className="h-4 w-4" />
              Previous
            </Button>
            <div className="flex items-center gap-2 text-sm text-muted">
              <span>
                Page {pageIndex + 1} of {PROFILE_PAGES.length}
              </span>
              {page === "handoff" && canContinue ? (
                <Button data-testid="continue-to-repair" onClick={() => void onContinue?.()}>
                  Continue to repair planning
                </Button>
              ) : (
                <Button
                  variant="secondary"
                  disabled={pageIndex === PROFILE_PAGES.length - 1}
                  onClick={() => setPage(PROFILE_PAGES[Math.min(PROFILE_PAGES.length - 1, pageIndex + 1)]!.id)}
                >
                  Next
                  <ChevronRight className="h-4 w-4" />
                </Button>
              )}
            </div>
          </div>
        </>
      ) : null}
    </Card>
  );
}

function GlossaryCard({ title, copy }: { title: string; copy: string }) {
  return (
    <div className="rounded-[18px] border border-line bg-white/80 px-4 py-3">
      <p className="text-sm font-semibold text-foreground">{title}</p>
      <p className="mt-2 text-sm leading-6 text-muted">{copy}</p>
    </div>
  );
}

export function SemanticWorkbookStatusCard({
  semanticPack,
  semanticPackName,
  isUploadingSemanticPack = false,
}: {
  semanticPack?: SessionSnapshot["semantic_pack"] | null;
  semanticPackName?: string | null;
  isUploadingSemanticPack?: boolean;
}) {
  const workbookName = semanticPackName ?? semanticPack?.workbook_name ?? null;
  const summaryItems = semanticPack
    ? [
        `${semanticPack.subject_areas?.length ?? 0} subject areas`,
        `${semanticPack.field_definitions?.length ?? 0} field definitions`,
        `${semanticPack.semantic_objects?.length ?? 0} semantic objects`,
        `${semanticPack.governed_kpis?.length ?? 0} governed KPIs`,
        `${semanticPack.nlq_examples?.length ?? 0} NLQ examples`,
      ]
    : [];
  const validationIssueCount = semanticPack?.validation_issues?.length ?? 0;

  return (
    <div className="rounded-[24px] border border-line bg-white/55 p-4">
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-foreground">
            <ShieldCheck className="h-4 w-4 text-accent" />
            Semantic workbook
          </div>
          <p className="text-sm text-muted">
            {workbookName
              ? `${workbookName} is attached as optional semantic grounding for field meaning, governed KPIs, PHI policy, and example questions.`
              : "Attach an optional semantic workbook to ground business labels, governed KPIs, PHI policy, and Module 3 question interpretation without replacing the dataset."}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Badge tone={workbookName ? "accent" : "neutral"}>{workbookName ? "Attached" : "Optional"}</Badge>
          {semanticPack?.workbook_version ? <Badge tone="neutral">Version: {semanticPack.workbook_version}</Badge> : null}
          {validationIssueCount > 0 ? (
            <Badge tone="warning">{validationIssueCount} validation issue{validationIssueCount === 1 ? "" : "s"}</Badge>
          ) : workbookName ? (
            <Badge tone="accent">Validation clean</Badge>
          ) : null}
          {isUploadingSemanticPack ? <Badge tone="neutral">Uploading</Badge> : null}
        </div>
      </div>
      {summaryItems.length > 0 ? (
        <div className="mt-4 flex flex-wrap gap-2">
          {summaryItems.map((item) => (
            <Badge key={item} tone="neutral">
              {item}
            </Badge>
          ))}
        </div>
      ) : null}
      {validationIssueCount > 0 ? (
        <div className="mt-4 rounded-[18px] border border-warning/30 bg-warning-soft/30 px-4 py-3 text-sm leading-6 text-muted">
          {(semanticPack?.validation_issues ?? []).slice(0, 3).map((issue) => (
            <p key={`${issue.code}-${issue.record_id ?? issue.message}`}>{issue.message}</p>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function ReadinessBanner({ profile }: { profile: DatasetProfile }) {
  const status = profile.readiness_decision?.status ?? "needs_review";
  const extractFamily = profile.extract_family;
  const toneClass =
    status === "ready"
      ? "border-accent/30 bg-accent-soft/35"
      : status === "ready_with_caveats"
        ? "border-warning/30 bg-warning-soft/45"
        : "border-danger/30 bg-danger-soft/40";

  return (
    <div className={`rounded-[24px] border p-5 ${toneClass}`}>
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-foreground" />
            <p className="text-sm font-semibold text-foreground">Readiness for repair planning</p>
          </div>
          <h3 className="section-title text-2xl text-foreground">{sentenceCase(status)}</h3>
          <p className="max-w-2xl text-sm leading-7 text-muted">
            {extractFamily && extractFamily !== "unknown_healthcare_extract"
              ? `This looks like ${extractFamily.replace(/_/g, " ")}. Likely row meaning: ${profile.row_meaning}.`
              : "Profiling is diagnosis-first. The raw upload stays preserved, and the next module only receives reviewable repair recommendations."}
          </p>
          <div className="flex flex-wrap gap-2">
            <Badge tone="accent">{sentenceCase(profile.preferred_domain ?? "auto")}</Badge>
            {profile.ingestion_audit?.selected_sheet ? <Badge tone="neutral">Sheet: {profile.ingestion_audit.selected_sheet}</Badge> : null}
            {(profile.ingestion_audit?.supporting_sheets ?? []).length > 0 ? (
              <Badge tone="neutral">Supporting sheets used</Badge>
            ) : null}
          </div>
        </div>
        <div className="metric-grid min-w-[260px]">
          <MetricCard label="Rows" value={formatNumber(profile.row_count)} icon={<Layers3 className="h-4 w-4" />} />
          <MetricCard label="Columns" value={formatNumber(profile.column_count)} icon={<Database className="h-4 w-4" />} />
          <MetricCard
            label="Null burden"
            value={formatPercent(profile.dataset_summary?.null_burden?.null_cell_ratio ?? 0)}
            info="Null burden measures how much of the dataset is missing or blank. Higher values reduce confidence in grouping, totals, and report design."
            icon={<AlertTriangle className="h-4 w-4" />}
          />
          <MetricCard
            label="Header confidence"
            value={sentenceCase(profile.ingestion_audit?.header_confidence ?? "medium")}
            info="Header confidence reflects how certain the profiler is that the selected row is really a header row. It affects whether field names can be trusted as report labels."
            icon={<Sparkles className="h-4 w-4" />}
          />
        </div>
      </div>
    </div>
  );
}

function OverviewPage({ profile }: { profile: DatasetProfile }) {
  const overviewNotes = [
    ...(profile.readiness_decision?.reasons ?? []),
    ...(profile.dataset_summary?.top_opportunities ?? []),
  ];
  const supportingSheets = profile.ingestion_audit?.supporting_sheets ?? [];
  const operatorBrief = profile.operator_brief ?? [];

  return (
    <div className="grid gap-4 xl:grid-cols-[1.1fr_0.9fr]">
      <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm font-semibold text-foreground">Ingest summary</p>
            <p className="text-xs text-muted">What was ingested and what the parser is confident about.</p>
          </div>
          <Badge tone="neutral">{profile.ingestion_audit?.detected_table_shape ?? "single_table"}</Badge>
        </div>
        <div className="grid gap-3 md:grid-cols-2">
          <SummaryBlock title="Source">
            <p>File type: {sentenceCase(profile.ingestion_audit?.file_type ?? "csv")}</p>
            <p>Selected sheet: {profile.ingestion_audit?.selected_sheet ?? "Not applicable"}</p>
            <p>Suggested sheet: {profile.ingestion_audit?.suggested_data_sheet ?? "Not applicable"}</p>
            <p>Duplicate headers: {profile.ingestion_audit?.duplicate_columns?.length ?? 0}</p>
          </SummaryBlock>
          <SummaryBlock title="Dataset summary">
            <p>Extract family: {sentenceCase(profile.extract_family?.replace(/_/g, " ") ?? "unknown")}</p>
            <p>Row meaning: {sentenceCase(profile.row_meaning ?? "one row per record")}</p>
            <p>Candidate measures: {(profile.dataset_summary?.candidate_measures ?? []).join(", ") || "None yet"}</p>
            <p>Candidate time fields: {(profile.dataset_summary?.candidate_time_fields ?? []).join(", ") || "None yet"}</p>
            <p>Candidate keys: {(profile.dataset_summary?.candidate_keys ?? []).join(", ") || "No stable key yet"}</p>
          </SummaryBlock>
        </div>
        {supportingSheets.length > 0 ? (
          <SummaryBlock title="Supporting evidence">
            <p>Supporting sheets used: {supportingSheets.join(", ")}</p>
            <p>These tabs inform confidence and field meaning without mutating the selected sheet.</p>
          </SummaryBlock>
        ) : null}
        <SummaryBlock title="Why the system believes this">
          {(profile.confidence_summary?.inferred_hypotheses ?? []).map((item) => (
            <p key={item}>{item}</p>
          ))}
        </SummaryBlock>
      </div>
      <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
        <SummaryBlock title="Top blockers and opportunities">
          {(overviewNotes.length > 0 ? overviewNotes : ["No major blockers were identified."]).map((item) => (
            <p key={item}>{item}</p>
          ))}
        </SummaryBlock>
        <SummaryBlock title="Operator brief">
          {(operatorBrief.length > 0 ? operatorBrief : ["Operator brief will appear here after profiling runs."]).map((item) => (
            <p key={item}>{item}</p>
          ))}
        </SummaryBlock>
        <SummaryBlock title="Trust statement">
          <p>Raw upload remains preserved and separate from the cleaned working layer.</p>
          <p>No profiling action mutates the source data.</p>
          <p>Low-confidence inferences stay visible and reviewable before repair approval.</p>
          <p>Protected, candidate key, and other risk tags explain why a field should or should not be normalized now.</p>
        </SummaryBlock>
        <SummaryBlock title="Profile confidence">
          {(profile.confidence_summary?.observed_facts ?? []).map((item) => (
            <p key={item}>{item}</p>
          ))}
        </SummaryBlock>
      </div>
    </div>
  );
}

function FieldsPage({
  profile,
  fieldProfiles,
  fieldExplainer,
  filter,
  search,
  onFilterChange,
  onSearchChange,
}: {
  profile: DatasetProfile;
  fieldProfiles: NonNullable<DatasetProfile["field_profiles"]>;
  fieldExplainer: string;
  filter: FieldFilter;
  search: string;
  onFilterChange: (filter: FieldFilter) => void;
  onSearchChange: (value: string) => void;
}) {
  return (
      <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="space-y-1">
            <div className="flex items-center gap-2">
              <p className="text-sm font-semibold text-foreground">Field understanding</p>
              <InfoHint label="Field understanding" detail={fieldExplainer} />
            </div>
            <p className="text-xs text-muted">Search and filter the per-field diagnosis before repair planning.</p>
          </div>
        <div className="relative w-full max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-3.5 h-4 w-4 text-muted" />
          <input
            value={search}
            onChange={(event) => onSearchChange(event.target.value)}
            placeholder="Search fields"
            className="w-full rounded-full border border-line bg-surface px-10 py-3 text-sm text-foreground outline-none transition focus:border-accent focus:ring-2 focus:ring-accent/20"
          />
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        {(["all", "risky", "ambiguous", "measure", "time", "candidate_key"] as FieldFilter[]).map((item) => (
          <button
            key={item}
            type="button"
            onClick={() => onFilterChange(item)}
            className={`rounded-full border px-3 py-2 text-sm font-semibold transition ${
              filter === item ? "border-accent bg-accent-soft text-accent" : "border-line bg-surface text-muted"
            }`}
          >
            {sentenceCase(item.replace("_", " "))}
          </button>
        ))}
      </div>
      <div className="space-y-3">
        {fieldProfiles.map((field) => {
          const fieldSemantic = profile.field_semantics?.find((item) => item.field_name === field.name);
          const tagSummary = buildFieldTagSummary(field, fieldSemantic, profile);
          return (
            <div key={field.name} className="rounded-[22px] border border-line bg-surface p-4">
              <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
                <div>
                  <p className="text-sm font-semibold text-foreground">{field.name}</p>
                  <p className="mt-1 text-sm leading-6 text-muted">
                    {tagSummary}
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {fieldSemantic?.protected ? (
                      <ConceptBadge
                        label="Protected"
                        tone="warning"
                        detail="Protected fields behave like identifiers, codes, or reference values. They are useful evidence but should not be casually normalized."
                      />
                    ) : null}
                    {(profile.dataset_summary?.candidate_keys ?? []).includes(field.name) ? (
                      <ConceptBadge
                        label="Candidate key"
                        tone="accent"
                        detail="A candidate key may identify a row or entity. That matters for grain, duplicates, and whether the field can safely group a report."
                      />
                    ) : null}
                    <ConceptBadge
                      label={`Cardinality ${formatPercent(field.cardinality_ratio ?? 0)}`}
                      tone="neutral"
                      detail="Cardinality shows how close the field is to one-distinct-value-per-row. Lower values usually group more safely."
                    />
                    <ConceptBadge
                      label={`Confidence ${sentenceCase(field.confidence ?? "medium")}`}
                      tone={field.confidence === "low" ? "warning" : "neutral"}
                      detail="Confidence reflects how certain the profiler is about the field interpretation based on the available evidence."
                    />
                  </div>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Badge
                    tone={field.semantic_role === "measure" ? "accent" : field.confidence === "low" ? "warning" : "neutral"}
                  >
                    {sentenceCase(field.semantic_role ?? "unknown")}
                  </Badge>
                  <Badge tone="neutral">{sentenceCase(field.selected_working_type ?? field.detected_type)}</Badge>
                  {fieldSemantic?.family ? (
                    <Badge tone="neutral">{sentenceCase(fieldSemantic.family.replace(/_/g, " "))}</Badge>
                  ) : null}
                  {fieldSemantic?.protected ? <Badge tone="warning">Protected</Badge> : null}
                  {(profile.dataset_summary?.candidate_keys ?? []).includes(field.name) ? <Badge tone="accent">Candidate key</Badge> : null}
                  <Badge tone={field.confidence === "low" ? "warning" : "neutral"}>
                    Confidence: {sentenceCase(field.confidence ?? "medium")}
                  </Badge>
                </div>
              </div>
              <div className="mt-4 grid gap-3 md:grid-cols-4">
                <MiniStat
                  label="Null burden"
                  value={formatPercent(field.null_ratio ?? 0)}
                  info="Null burden shows how much of this field is missing. High null burden can weaken grouping, totals, and report confidence."
                />
                <MiniStat label="Blanks" value={formatNumber(field.blank_count ?? 0)} />
                <MiniStat label="Unique" value={formatNumber(field.unique_count ?? 0)} />
                <MiniStat
                  label="Cardinality"
                  value={formatPercent(field.cardinality_ratio ?? 0)}
                  info="Cardinality describes how close this field is to one-distinct-value-per-row. Lower values usually mean safer grouping or tagging fields."
                />
              </div>
              <EvidencePanel field={field} />
            </div>
          );
        })}
        {fieldProfiles.length === 0 ? (
          <div className="rounded-[20px] border border-dashed border-line-strong bg-surface p-5 text-sm text-muted">
            No fields match the current search or filter.
          </div>
        ) : null}
      </div>
    </div>
  );
}

function RisksPage({ findings }: { findings: NonNullable<DatasetProfile["quality_findings"]> }) {
  return (
    <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
      <div>
        <div className="flex items-center gap-2">
          <p className="text-sm font-semibold text-foreground">Risk and quality findings</p>
          <InfoHint
            label="Risk and quality findings"
            detail="These findings explain what may distort trust, grouping, or downstream calculations, why it matters, and where the operator should review it next."
          />
        </div>
        <p className="text-xs text-muted">Everything that could distort trust, grouping, or downstream calculations.</p>
      </div>
      <div className="space-y-3">
        {findings.length > 0 ? (
          findings.map((issue) => (
            <div key={`${issue.code}-${issue.field_name ?? "dataset"}`} className="rounded-[22px] border border-line bg-surface p-4">
              <div className="flex items-start gap-3">
                {issue.severity === "error" ? (
                  <ShieldAlert className="mt-0.5 h-4 w-4 text-danger" />
                ) : (
                  <AlertTriangle className="mt-0.5 h-4 w-4 text-warning" />
                )}
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-2">
                    <p className="text-sm font-semibold text-foreground">{issue.title}</p>
                    <span className="inline-flex items-center gap-1.5">
                      <Badge tone={issue.severity === "error" ? "danger" : issue.severity === "warning" ? "warning" : "neutral"}>
                        {sentenceCase(issue.severity ?? "warning")}
                      </Badge>
                      <InfoHint
                        label="Severity"
                        detail="Severity shows how much this issue can distort the cleaned working layer or the next report if it is ignored."
                      />
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <Badge tone={issue.confidence === "low" ? "warning" : "neutral"}>
                        {sentenceCase(issue.confidence ?? "medium")}
                      </Badge>
                      <InfoHint
                        label="Confidence"
                        detail="Confidence shows how certain the profiler is about the issue and its recommended next step."
                      />
                    </span>
                  </div>
                  <p className="text-sm leading-6 text-muted">{issue.description}</p>
                  <div className="flex flex-wrap gap-2">
                    <Badge tone="neutral">{issue.field_name ? `Review ${issue.field_name}` : "Dataset-wide review"}</Badge>
                    <Badge tone="neutral">{issue.recommended_next_action ?? "Review in Module 2"}</Badge>
                  </div>
                  <p className="text-sm font-medium text-foreground">
                    {issue.field_name
                      ? `Open the field or repair handoff to inspect how ${issue.field_name} affects the working layer and what will change if it is approved.`
                      : "Open the repair handoff to see the next operator review surface and the downstream impact if the issue is deferred."}
                  </p>
                  {issue.evidence?.length ? (
                    <details className="rounded-[18px] border border-line bg-white/70 px-3 py-2 text-sm text-muted">
                      <summary className="cursor-pointer font-semibold text-foreground">Inspect evidence</summary>
                      <div className="mt-2 space-y-1">
                        {issue.evidence.map((item) => (
                          <p key={item}>{item}</p>
                        ))}
                      </div>
                    </details>
                  ) : null}
                </div>
              </div>
            </div>
          ))
        ) : (
          <div className="rounded-[20px] border border-dashed border-line-strong bg-surface p-5 text-sm text-muted">
            No major risks were surfaced during profiling.
          </div>
        )}
      </div>
    </div>
  );
}

function RepairHandoffPage({
  profile,
  canContinue,
  onContinue,
}: {
  profile: DatasetProfile;
  canContinue: boolean;
  onContinue?: () => void;
}) {
  const handoff = profile.repair_handoff;

  return (
    <div className="grid gap-4 xl:grid-cols-[1.05fr_0.95fr]">
      <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
        <div>
          <h3
            data-testid="repair-handoff-title"
            className="text-sm font-semibold text-foreground"
          >
            Recommended repairs
          </h3>
          <p className="text-xs text-muted">
            The next module should consume these directly rather than rediscovering them. Each bucket explains what the
            operator should do now and why it belongs in the repair handoff.
          </p>
        </div>
        <HandoffBucket
          title="Safe recommendations"
          tone="accent"
          items={handoff?.safe_recommendations?.map((item) => `${item.description} | ${item.rationale}`) ?? []}
          emptyLabel="No auto-safe recommendations were generated."
        />
        <HandoffBucket
          title="Review-required recommendations"
          tone="warning"
          items={handoff?.review_required?.map((item) => `${item.description} | ${item.rationale}`) ?? []}
          emptyLabel="No review-required recommendations were generated."
        />
      </div>
      <div className="space-y-4 rounded-[24px] border border-line bg-white/60 p-4">
        <HandoffBucket title="Blocked items" tone="danger" items={handoff?.blocked_items ?? []} emptyLabel="No blockers were recorded." />
        <HandoffBucket title="Ambiguous items" tone="warning" items={handoff?.ambiguous_items ?? []} emptyLabel="No ambiguities were recorded." />
        <HandoffBucket
          title="Do not auto-apply"
          tone="neutral"
          items={handoff?.do_not_auto_apply_notes ?? []}
          emptyLabel="No extra caution notes were recorded."
        />
        <div className="rounded-[22px] border border-line bg-surface p-4">
          <p className="text-sm font-semibold text-foreground">Readiness gate</p>
          <p className="mt-2 text-sm leading-6 text-muted">
            {profile.readiness_decision?.status === "blocked"
              ? "This dataset needs additional review before it should advance."
              : "Profiling is complete enough to move into the repair approval step."}
          </p>
          <div className="mt-4">
            <Button data-testid="continue-to-repair-inline" disabled={!canContinue} onClick={() => void onContinue?.()}>
              Continue to repair planning
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}

function SummaryBlock({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="rounded-[22px] border border-line bg-surface p-4 text-sm leading-6 text-muted">
      <p className="mb-2 text-sm font-semibold text-foreground">{title}</p>
      <div className="space-y-1">{children}</div>
    </div>
  );
}

function HandoffBucket({
  title,
  tone,
  items,
  emptyLabel,
}: {
  title: string;
  tone: "accent" | "warning" | "danger" | "neutral";
  items: string[];
  emptyLabel: string;
}) {
  const wrapperTone =
    tone === "accent"
      ? "bg-accent-soft/25"
      : tone === "warning"
        ? "bg-warning-soft/45"
        : tone === "danger"
          ? "bg-danger-soft/35"
          : "bg-surface";

  return (
    <div className={`rounded-[24px] border border-line p-4 ${wrapperTone}`}>
      <p className="text-sm font-semibold text-foreground">{title}</p>
      <div className="mt-3 space-y-2">
        {(items.length > 0 ? items : [emptyLabel]).map((item) => {
          const [headline, detail] = item.split(" | ", 2);
          return (
            <div key={item} className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">
              <p className="font-semibold text-foreground">{headline}</p>
              {detail ? <p className="mt-1">{detail}</p> : null}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function EvidencePanel({ field }: { field: NonNullable<DatasetProfile["field_profiles"]>[number] }) {
  const profileLabels = buildEvidenceLabels(field);
  return (
    <details className="mt-4 rounded-[20px] border border-line bg-white/70 px-4 py-3 text-sm text-muted">
      <summary className="cursor-pointer font-semibold text-foreground">Inspect evidence</summary>
      <p className="mt-2 text-xs leading-6 text-muted">
        These clues support the plain-language summary above. They are useful even when the field is not yet strong enough
        to drive a report decision on its own.
      </p>
      <div className="mt-3 grid gap-3 lg:grid-cols-2">
        <div className="space-y-2">
          <p className="text-xs uppercase tracking-[0.16em] text-muted">Type candidates</p>
          {(field.primitive_type_candidates ?? []).map((candidate) => (
            <div key={candidate.type_name} className="rounded-[16px] bg-surface px-3 py-2">
              <p className="font-medium text-foreground">
                {sentenceCase(candidate.type_name)} | {formatPercent(candidate.parse_success_rate ?? 0)}
              </p>
              <p>{candidate.evidence?.[0] ?? "No evidence note available."}</p>
            </div>
          ))}
        </div>
        <div className="space-y-2">
          <p className="text-xs uppercase tracking-[0.16em] text-muted">Role hypotheses</p>
          {(field.semantic_role_hypotheses ?? []).map((hypothesis) => (
            <div key={hypothesis.role} className="rounded-[16px] bg-surface px-3 py-2">
              <p className="font-medium text-foreground">
                {sentenceCase(hypothesis.role ?? "unknown")} | {sentenceCase(hypothesis.confidence ?? "medium")}
              </p>
              <p>{hypothesis.evidence?.[0] ?? "No evidence note available."}</p>
            </div>
          ))}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {profileLabels.map((label) => (
          <Badge key={label} tone="neutral">
            {label}
          </Badge>
        ))}
      </div>
      {field.warnings?.length ? (
        <div className="mt-3 space-y-1 rounded-[16px] bg-warning-soft/50 px-3 py-2">
          {field.warnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      ) : null}
    </details>
  );
}

function MetricCard({
  label,
  value,
  info,
  icon,
}: {
  label: string;
  value: string;
  info?: string;
  icon: ReactNode;
}) {
  return (
    <div className="rounded-[24px] border border-line bg-white/65 p-4">
      <div className="mb-3 inline-flex rounded-full bg-accent-soft p-2 text-accent">{icon}</div>
      <div className="flex items-center gap-2">
        <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
        {info ? <InfoHint label={label} detail={info} /> : null}
      </div>
      <p className="mt-2 text-2xl font-semibold text-foreground">{value}</p>
    </div>
  );
}

function ConceptBadge({
  label,
  detail,
  tone,
}: {
  label: string;
  detail: string;
  tone: "accent" | "warning" | "neutral";
}) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <Badge tone={tone}>{label}</Badge>
      <InfoHint label={label} detail={detail} />
    </span>
  );
}

function MiniStat({ label, value, info }: { label: string; value: string; info?: string }) {
  return (
    <div className="rounded-[18px] border border-line bg-white/70 px-3 py-2">
      <div className="flex items-center gap-2">
        <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
        {info ? <InfoHint label={label} detail={info} /> : null}
      </div>
      <p className="mt-1 text-sm font-semibold text-foreground">{value}</p>
    </div>
  );
}

function buildFieldTagSummary(
  field: NonNullable<DatasetProfile["field_profiles"]>[number],
  fieldSemantic: NonNullable<DatasetProfile["field_semantics"]>[number] | undefined,
  profile: DatasetProfile,
): string {
  const notes: string[] = [];
  const sampleValues = (field.sample_values ?? []).slice(0, 3).filter(Boolean);

  if (sampleValues.length > 0) {
    notes.push(`Examples: ${sampleValues.join(", ")}`);
  }
  if ((profile.dataset_summary?.candidate_keys ?? []).includes(field.name)) {
    notes.push("Candidate key: may identify a row or entity and should stay stable for downstream grouping.");
  }
  if (fieldSemantic?.protected) {
    notes.push("Protected: reference-like field that should not be casually normalized.");
  }
  if (field.cardinality_ratio !== null && field.cardinality_ratio !== undefined) {
    notes.push(`Cardinality ${formatPercent(field.cardinality_ratio)}`);
  }
  if (notes.length === 0) {
    notes.push("This field is still being interpreted from the working layer and the evidence panel below explains why.");
  }
  return notes.join(" ");
}

function buildEvidenceLabels(field: NonNullable<DatasetProfile["field_profiles"]>[number]): string[] {
  const labels: string[] = [];
  if ((field.sample_values ?? []).length > 0) {
    labels.push("Sample values reviewed");
  }
  if ((field.primitive_type_candidates ?? []).length > 0) {
    labels.push("Primitive type candidates available");
  }
  if ((field.semantic_role_hypotheses ?? []).length > 0) {
    labels.push("Role hypotheses inferred");
  }
  if ((field.warnings ?? []).length > 0) {
    labels.push("Warnings present");
  }
  return labels;
}
