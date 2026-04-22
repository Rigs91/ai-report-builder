"use client";

import type { ChangeEvent } from "react";
import { useMemo } from "react";
import { AlertTriangle, Database, FileSpreadsheet, Layers3, ShieldCheck, Sparkles } from "lucide-react";

import { formatNumber, sentenceCase } from "@/lib/format";

import { SemanticWorkbookStatusCard, type UploadStepProps } from "./upload-step";
import { Badge } from "./ui/badge";
import { Button } from "./ui/button";
import { Card } from "./ui/card";
import { InfoHint } from "./ui/info-hint";

const DATASET_INPUT_ID = "guided-module1-dataset-input";
const SEMANTIC_PACK_INPUT_ID = "guided-module1-semantic-pack-input";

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
    detail: "Recommended default. Lets the profiler infer the best domain lens from workbook structure and field names.",
    recommended: true,
  },
];

const PORTFOLIO_DEMO_IDS = new Set(["hc_showcase_payer_balance_denial", "hc_upload_wait_by_patient_segment"]);

function demoBadgeLabel(datasetId: string): string {
  return PORTFOLIO_DEMO_IDS.has(datasetId) ? "Portfolio demo" : "Reference";
}

function summarizeList(values: string[] | undefined, emptyLabel: string, limit = 4): string {
  const cleaned = (values ?? []).filter(Boolean).slice(0, limit);
  return cleaned.length > 0 ? cleaned.join(", ") : emptyLabel;
}

export function GuidedUploadStep({
  profile,
  ingestionPreview,
  runState,
  readinessSummary,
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
  const readinessStatus = readinessSummary?.readiness_status ?? profile?.readiness_decision?.status ?? "needs_review";
  const canContinue = Boolean(profile && readinessStatus !== "blocked" && onContinue && !isUploadingSemanticPack);
  const selectedSheetName =
    readinessSummary?.selected_sheet ?? selectedSheet ?? profile?.ingestion_audit?.selected_sheet ?? ingestionPreview?.selected_sheet ?? null;
  const suggestedSheetName =
    profile?.ingestion_audit?.suggested_data_sheet ?? ingestionPreview?.suggested_data_sheet ?? selectedSheetName ?? "Not available yet";
  const availableSheets = profile?.ingestion_audit?.available_sheets ?? ingestionPreview?.available_sheets ?? [];
  const effectiveSupportingSheets =
    profile?.ingestion_audit?.supporting_sheets ?? ingestionPreview?.supporting_sheets ?? supportingSheets;
  const topFindings =
    readinessSummary?.key_risks?.slice(0, 3) ??
    (profile?.quality_findings ?? profile?.issues ?? []).slice(0, 3).map((finding) => finding.description ?? finding.title ?? sentenceCase(finding.code ?? "issue"));
  const topOpportunities = readinessSummary?.promising_signals?.slice(0, 3) ?? (profile?.dataset_summary?.top_opportunities ?? []).slice(0, 3);
  const readinessReasons = readinessSummary?.key_risks?.slice(0, 3) ?? (profile?.readiness_decision?.reasons ?? []).slice(0, 3);
  const demoOptions = useMemo(() => demoDatasets.slice(0, 4), [demoDatasets]);
  const semanticWorkbookName = semanticPackName ?? semanticPack?.workbook_name ?? null;
  const uploadControlsDisabled = isBusy || isLoadingDemo || isUploadingSemanticPack;
  const canRetryProfile = moduleIssue?.kind === "profile_failed" && onRetryProfile;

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

  return (
    <Card
      className={`space-y-6 p-7 transition duration-300 ${
        isActive ? "border-accent/60 shadow-[0_28px_60px_rgba(30,106,100,0.14)]" : ""
      }`}
      data-testid="guided-upload-step"
    >
      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="space-y-3">
          <p className="eyebrow">Module 1</p>
          <div className="space-y-2">
            <h2 className="section-title text-3xl text-foreground">Set up the dataset and check readiness</h2>
            <p className="max-w-3xl text-sm leading-7 text-muted">
              Guided mode keeps this to two decisions: what dataset to analyze, and whether the selected sheet is safe
              to send into repair planning.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <label
            htmlFor={DATASET_INPUT_ID}
            className="inline-flex cursor-pointer items-center justify-center rounded-full bg-accent px-5 py-3 text-sm font-semibold text-white shadow-[0_12px_28px_rgba(30,106,100,0.24)] transition hover:bg-[#185952]"
            data-testid="guided-choose-dataset"
          >
            {isBusy ? "Profiling dataset..." : profile ? "Replace dataset" : "Choose dataset"}
          </label>
          <label
            htmlFor={SEMANTIC_PACK_INPUT_ID}
            className="inline-flex cursor-pointer items-center justify-center rounded-full border border-line-strong bg-white px-5 py-3 text-sm font-semibold text-foreground transition hover:border-accent hover:text-accent"
            data-testid="guided-attach-semantic-workbook"
          >
            {isUploadingSemanticPack
              ? "Attaching semantic workbook..."
              : semanticWorkbookName
                ? "Replace semantic workbook"
                : "Attach semantic workbook"}
          </label>
          {canContinue ? (
            <Button data-testid="guided-continue-to-repair" onClick={() => void onContinue?.()}>
              Continue to Module 2
            </Button>
          ) : null}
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

      {moduleIssue ? (
        <div className="rounded-[24px] border border-warning/30 bg-warning-soft/35 px-4 py-4 text-sm leading-6 text-muted">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-1 h-4 w-4 text-warning" />
            <div className="space-y-2">
              <p className="font-semibold text-foreground">{moduleIssue.message}</p>
              {moduleIssue.retry_hint ? <p>{moduleIssue.retry_hint}</p> : null}
              {canRetryProfile ? (
                <Button
                  variant="secondary"
                  data-testid="guided-retry-profile"
                  disabled={uploadControlsDisabled}
                  onClick={() => void onRetryProfile()}
                >
                  {moduleIssue.retry_label}
                </Button>
              ) : null}
              {moduleIssue.details?.length ? (
                <div className="space-y-1">
                  {moduleIssue.details.slice(0, 3).map((detail) => (
                    <p key={detail} className="text-xs leading-5 text-muted">
                      {detail}
                    </p>
                  ))}
                </div>
              ) : null}
            </div>
          </div>
        </div>
      ) : null}

      <div className="grid gap-4 xl:grid-cols-[1.05fr_0.95fr]">
        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">Setup</p>
            <InfoHint
              label="Setup"
              detail="Choose the domain lens and the dataset source. Workbooks can then confirm the main sheet without changing the raw file."
            />
          </div>
          <div className="grid gap-3 md:grid-cols-2">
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
                    {active ? <Badge tone="accent">Active</Badge> : null}
                  </div>
                  <p className="mt-2 text-sm leading-6 text-muted">{choice.detail}</p>
                </button>
              );
            })}
          </div>

          <div className="rounded-[22px] border border-line bg-surface p-4">
            <div className="flex items-center gap-2">
              <FileSpreadsheet className="h-4 w-4 text-accent" />
              <p className="text-sm font-semibold text-foreground">Dataset source</p>
            </div>
            <p className="mt-2 text-sm leading-6 text-muted">{uploadName ?? "No dataset loaded yet."}</p>
            <div className="mt-4 grid gap-3">
              {demoOptions.map((demo) => (
                <button
                  key={demo.dataset_id}
                  type="button"
                  className="rounded-[18px] border border-line bg-white px-4 py-3 text-left transition hover:border-accent/40 hover:bg-accent-soft/20"
                  disabled={uploadControlsDisabled}
                  onClick={() => void onLoadDemo(demo.dataset_id)}
                  data-testid={`guided-load-demo-${demo.dataset_id}`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <p className="text-sm font-semibold text-foreground">{demo.title}</p>
                      <p className="mt-1 text-sm leading-6 text-muted">{demo.description}</p>
                    </div>
                    <Badge tone={PORTFOLIO_DEMO_IDS.has(demo.dataset_id) ? "accent" : "neutral"}>
                      {demoBadgeLabel(demo.dataset_id)}
                    </Badge>
                  </div>
                </button>
              ))}
            </div>
          </div>

          <SemanticWorkbookStatusCard
            semanticPack={semanticPack}
            semanticPackName={semanticWorkbookName}
            isUploadingSemanticPack={isUploadingSemanticPack}
          />
        </section>

        <section className="space-y-4 rounded-[24px] border border-line bg-white/60 p-5" data-testid="guided-readiness-panel">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-accent" />
            <p className="text-sm font-semibold text-foreground">Readiness</p>
            <InfoHint
              label="Readiness"
              detail="This is the fast read on which sheet will be used, what risks were found, and whether Module 2 is safe to start."
            />
          </div>
          {profile ? (
            <>
              <div className="grid gap-3 md:grid-cols-2">
                <GuidedStat label="Selected sheet" value={selectedSheetName ?? "Pending"} helper={`Suggested: ${suggestedSheetName}`} />
                <GuidedStat
                  label="Readiness"
                  value={sentenceCase(readinessStatus)}
                  helper={runState?.status ? `Run state: ${sentenceCase(runState.status)}` : "Profile completed."}
                />
                <GuidedStat
                  label="Rows"
                  value={formatNumber(readinessSummary?.row_count ?? profile.row_count)}
                  helper="Approximate row count in the selected working sheet."
                />
                <GuidedStat
                  label="Fields"
                  value={formatNumber(readinessSummary?.column_count ?? profile.column_count ?? profile.field_profiles?.length ?? 0)}
                  helper="Columns identified during profiling."
                />
              </div>

              <div className="rounded-[22px] border border-line bg-surface p-4" data-testid="guided-module1-outcome-summary">
                <div className="flex items-center gap-2">
                  <Layers3 className="h-4 w-4 text-accent" />
                  <p className="text-sm font-semibold text-foreground">What Module 1 learned</p>
                </div>
                <div className="mt-3 grid gap-3 md:grid-cols-2">
                  <GuidedFact label="Row meaning" value={profile.row_meaning ?? "Not resolved yet"} />
                  <GuidedFact label="Extract family" value={sentenceCase(profile.extract_family ?? "pending")} />
                  <GuidedFact
                    label="Candidate measures"
                    value={summarizeList(profile.candidate_measures, "No measures selected yet")}
                  />
                  <GuidedFact
                    label="Candidate dimensions"
                    value={summarizeList(profile.candidate_dimensions, "No dimensions selected yet")}
                  />
                  <GuidedFact
                    label="Time fields"
                    value={summarizeList(profile.candidate_time_fields, "No time fields selected yet")}
                  />
                  <GuidedFact
                    label="Protected fields"
                    value={summarizeList(profile.protected_fields, "No protected fields identified")}
                  />
                </div>
              </div>

              <div className="grid gap-4 lg:grid-cols-2">
                <GuidedList
                  title="Important now"
                  items={topFindings}
                  emptyLabel="No major profile findings were surfaced."
                />
                <GuidedList
                  title="Why this dataset is promising"
                  items={topOpportunities}
                  emptyLabel="No top opportunities were recorded yet."
                />
              </div>

              <GuidedList
                title="Continue gate"
                items={readinessReasons}
                emptyLabel="No additional readiness explanation was recorded."
              />

              <div className="flex flex-wrap gap-2">
                <Badge tone="neutral">{`Supporting sheets: ${effectiveSupportingSheets.length}`}</Badge>
                <Badge tone="neutral">{`Workbook sheets: ${availableSheets.length}`}</Badge>
                <Badge tone={canContinue ? "accent" : "warning"}>
                  {canContinue ? "Module 2 unlocked" : "Needs review before Module 2"}
                </Badge>
              </div>
            </>
          ) : (
            <div className="rounded-[22px] border border-dashed border-line-strong bg-surface px-5 py-6 text-sm leading-7 text-muted">
              Load a dataset to see the recommended sheet, top risks, and the handoff into Module 2.
            </div>
          )}
        </section>
      </div>

      {profile ? (
        <div className="rounded-[22px] border border-line bg-white/60 p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <Layers3 className="h-4 w-4 text-accent" />
                <p className="text-sm font-semibold text-foreground">Next step</p>
              </div>
              <p className="text-sm leading-6 text-muted">
                Guided mode keeps the handoff simple: move into repairs when the selected sheet and top risks are clear.
              </p>
            </div>
            {canContinue ? (
              <Button data-testid="guided-continue-to-repair-footer" onClick={() => void onContinue?.()}>
                Continue to Module 2
              </Button>
            ) : (
              <Badge tone="warning">Resolve readiness blockers first</Badge>
            )}
          </div>
        </div>
      ) : null}
    </Card>
  );
}

function GuidedStat({ label, value, helper }: { label: string; value: string; helper: string }) {
  return (
    <div className="rounded-[20px] border border-line bg-surface px-4 py-3">
      <p className="text-xs uppercase tracking-[0.16em] text-muted">{label}</p>
      <p className="mt-2 text-lg font-semibold text-foreground">{value}</p>
      <p className="mt-2 text-sm leading-6 text-muted">{helper}</p>
    </div>
  );
}

function GuidedFact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-[18px] bg-white/70 px-3 py-3">
      <p className="text-[11px] uppercase tracking-[0.16em] text-muted">{label}</p>
      <p className="mt-2 text-sm leading-6 text-foreground">{value}</p>
    </div>
  );
}

function GuidedList({ title, items, emptyLabel }: { title: string; items: string[]; emptyLabel: string }) {
  const effectiveItems = items.length > 0 ? items : [emptyLabel];
  return (
    <div className="space-y-3 rounded-[22px] border border-line bg-surface p-4">
      <div className="flex items-center gap-2">
        <Sparkles className="h-4 w-4 text-accent" />
        <p className="text-sm font-semibold text-foreground">{title}</p>
      </div>
      <div className="space-y-2">
        {effectiveItems.map((item) => (
          <div key={item} className="rounded-[18px] bg-white/70 px-3 py-2 text-sm leading-6 text-muted">
            {item}
          </div>
        ))}
      </div>
    </div>
  );
}
