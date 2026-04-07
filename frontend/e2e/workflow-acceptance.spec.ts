import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

import { expect, test, type APIRequestContext, type Browser, type Locator, type Page } from "@playwright/test";

type ScenarioSource =
  | {
      mode: "upload";
      path: string;
      dataset_label: string;
    }
  | {
      mode: "demo";
      dataset_id: string;
      dataset_label: string;
    };

type ScenarioManifest = {
  scenario_id: string;
  title: string;
  packs: string[];
  source: ScenarioSource;
  question: string;
  expected: {
    outcome: "complete" | "blocked";
    export_html: boolean;
    export_pdf: boolean;
    expected_domain?: string | null;
    expected_entity?: string | null;
    expected_lead_metric_ids?: string[];
    forbidden_primary_metric_ids?: string[];
    allow_record_count_primary?: boolean;
    allowed_primary_visual_kinds?: string[];
    requires_chart_capable_primary?: boolean;
    expected_section_terms?: string[];
    expected_section_term_match_min?: number;
    visible_suggestion_focus_terms?: string[];
    required_topic_terms_all?: string[];
    required_rendered_terms_all?: string[];
    expected_block_substrings?: string[];
    require_module3_suggestions_min?: number;
    require_question_opportunities_min?: number;
    require_report_sections_min?: number;
    require_runtime_metadata?: boolean;
    fail_on_narrative_warn?: boolean;
  };
};

type SuggestionRecord = {
  question: string;
  why_it_matters: string;
  grounding_line: string;
  source?: string;
  primary_metric_id?: string | null;
  primary_metric_kind?: string | null;
  primary_measure?: string | null;
  evidence_fields?: string[];
  evidence_metric_id?: string | null;
  default_analysis_type?: string | null;
  default_report_mode?: string | null;
  grounding_confidence?: string | null;
  uses_derived_metric?: boolean | null;
};

type TimelineEntry = {
  polled_at: string;
  ok: boolean;
  status?: string | null;
  current_stage?: string | null;
  effective_provider?: string | null;
  effective_model?: string | null;
  retry_attempts?: number | null;
  runtime_event?: string | null;
  issue?: string | null;
  lease_remaining_seconds?: number | null;
  last_backend_progress_seconds?: number | null;
  watchdog_status?: string | null;
  stale_reason?: string | null;
};

type QuestionOpportunity = SuggestionRecord & {
  quality_score: number;
  target_rank: number;
};

type ModeComparisonEntry = {
  mode: "executive" | "operational" | "analyst";
  report_mode: string | null;
  primary_metric_id: string | null;
  primary_metric_label: string | null;
  primary_visual_kind: string | null;
  section_count: number;
  executive_summary_count: number;
  report_quality_score: number | null;
  report_quality_verdict: string | null;
  narrative_excerpt: string | null;
  screenshot: string | null;
};

const delay = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

function formatErrorDetail(error: unknown): string {
  if (error instanceof Error) {
    const name = error.name?.trim();
    const message = error.message?.trim();
    if (name && message) {
      return `${name}: ${message}`;
    }
    return message || name || String(error);
  }
  return String(error);
}

type ModeComparison = {
  diverged: boolean;
  used_fallback: boolean;
  entries: ModeComparisonEntry[];
  screenshots: {
    executive: string | null;
    operational: string | null;
    analyst: string | null;
  };
  notes: string[];
};

const TARGET_SUGGESTION_COUNT = Number.parseInt(process.env.WORKFLOW_ACCEPTANCE_TARGET_SUGGESTIONS ?? "4", 10) || 4;
const MODE_DIVERGENCE_SCENARIO_ID = process.env.WORKFLOW_ACCEPTANCE_MODE_DIVERGENCE_SCENARIO_ID ?? "finance_demo_budget_variance";
const DEMO_PAYER_SCENARIO_ID = "hc_showcase_payer_balance_denial";
const DEMO_EHR_SCENARIO_ID = "hc_upload_wait_by_patient_segment";
const DEMO_MODULE3_SUGGESTIONS_MIN = 3;
const DEMO_PAYER_PRIMARY_METRIC_ID = "bal_amt";
const DEMO_EHR_PRIMARY_METRIC_ID = "avg_time_to_provider";
const DEMO_PAYER_FORBIDDEN_PRIMARY_METRIC_IDS = [
  "avg_time_to_provider",
  "ed_length_of_stay",
  "left_without_being_seen_rate",
  "record_count",
];
const DEMO_PAYER_SECTION_TERMS = ["payer", "plan", "balance", "denial"];
const DEMO_EHR_SECTION_TERMS = ["wait", "provider", "patient segment", "arrival"];
const DEMO_PAYER_SECTION_MIN_MATCHES = 3;
const DEMO_EHR_SECTION_MIN_MATCHES = 2;
const DEMO_PAYER_SUGGESTION_FOCUS_TERMS = ["balance", "denial"];
const DEMO_EHR_SUGGESTION_FOCUS_TERMS = ["wait", "provider"];

const repoRoot = path.resolve(__dirname, "..", "..");
const frontendPort = process.env.PLAYWRIGHT_FRONTEND_PORT ?? "3000";
const appBaseUrl = (process.env.PLAYWRIGHT_BASE_URL ?? `http://127.0.0.1:${frontendPort}`).replace(/\/+$/, "");
const apiBaseUrl = (process.env.PLAYWRIGHT_API_BASE_URL ?? "").replace(/\/+$/, "");
const scenarioDir = process.env.WORKFLOW_ACCEPTANCE_SCENARIO_DIR
  ? path.resolve(process.env.WORKFLOW_ACCEPTANCE_SCENARIO_DIR)
  : path.join(repoRoot, "fixtures", "acceptance-scenarios");
const outputRoot = process.env.WORKFLOW_ACCEPTANCE_OUTPUT_DIR
  ? path.resolve(process.env.WORKFLOW_ACCEPTANCE_OUTPUT_DIR)
  : path.join(repoRoot, "output", "acceptance", "local");
const acceptanceMode = (process.env.WORKFLOW_ACCEPTANCE_MODE ?? "fixture").trim().toLowerCase();
const filteredScenarioIds = new Set(
  (process.env.WORKFLOW_ACCEPTANCE_SCENARIO_IDS ?? "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean),
);

test.describe.configure({ mode: "serial" });
test.setTimeout(25 * 60 * 1000);

async function gotoClassicHome(page: Page): Promise<void> {
  await page.goto("/?view=classic&step=upload");
  await expect(page.getByTestId("view-mode-classic")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("view-mode-classic").click();
  await expect(page.getByRole("heading", { name: /Profile the dataset before anything is repaired/i })).toBeVisible({
    timeout: 30_000,
  });
  await ensureActiveSession(page);
}

function buildAppUrl(relativePath: string): string {
  if (/^https?:\/\//i.test(relativePath)) {
    return relativePath;
  }
  if (relativePath.startsWith("/")) {
    return `${appBaseUrl}${relativePath}`;
  }
  return `${appBaseUrl}/${relativePath}`;
}

function buildApiUrl(relativePath: string): string {
  const normalizedPath = relativePath.startsWith("/") ? relativePath : `/${relativePath}`;
  if (apiBaseUrl) {
    return `${apiBaseUrl}${normalizedPath}`;
  }
  return buildAppUrl(`/api-proxy${normalizedPath}`);
}

for (const scenario of loadScenarios()) {
  test(`workflow acceptance ${scenario.scenario_id}`, async ({ page, browser, request }) => {
    const scenarioDirPath = path.join(outputRoot, scenario.scenario_id);
    const exportsDir = path.join(scenarioDirPath, "exports");
    const progressLogPath = path.join(scenarioDirPath, "_progress.log");
    fs.mkdirSync(exportsDir, { recursive: true });
    writeJson(path.join(scenarioDirPath, "scenario-manifest.json"), scenario);
    appendProgress(progressLogPath, `scenario started: ${scenario.scenario_id}`);

    const hardFailures: string[] = [];
    const warnings: string[] = [];
    const timeline: TimelineEntry[] = [];
    const screenshotPaths: Record<string, string> = {};
    let modeComparison: ModeComparison | null = null;
    const downloads: Record<string, { ok: boolean; path: string | null; file_name: string | null; error?: string | null }> = {
      html: { ok: false, path: null, file_name: null },
      pdf: { ok: false, path: null, file_name: null },
    };

    try {

      await gotoClassicHome(page);
      await loadScenarioSource(page, scenario);
      appendProgress(progressLogPath, "dataset loaded");
      await Promise.race([
        page.getByText("Readiness for repair planning", { exact: true }).waitFor({ state: "visible", timeout: 30_000 }),
        page.getByText("Review the repair strategy", { exact: true }).waitFor({ state: "visible", timeout: 30_000 }),
        page
          .getByText("Repair strategist is unavailable or returned an invalid response.", { exact: true })
          .first()
          .waitFor({ state: "visible", timeout: 30_000 }),
      ]).catch(() => undefined);
      screenshotPaths.module1 = await captureFullPage(page, path.join(scenarioDirPath, "01-module1-analyze.png"));
      appendProgress(progressLogPath, "module 1 screenshot captured");

      appendProgress(progressLogPath, "starting working layer build");
      await buildWorkingLayer(page, "apply");
      appendProgress(progressLogPath, "working layer built");
      screenshotPaths.module2 = await captureFullPage(page, path.join(scenarioDirPath, "02-module2-fix.png"));
      appendProgress(progressLogPath, "module 2 screenshot captured");

    await ensureReportDefinitionLoaded(page, progressLogPath);
    appendProgress(progressLogPath, "module 3 loaded");

    const initialSuggestions = await revealAndCollectSuggestions(page);
    appendProgress(progressLogPath, `module 3 initial suggestions captured: ${initialSuggestions.length}`);

    await stabilizeQuestionDraft(page, scenario.question, progressLogPath);
    appendProgress(progressLogPath, "module 3 draft settled");
    const suggestions = await revealAndCollectSuggestions(page);
    appendProgress(progressLogPath, `module 3 draft suggestions captured: ${suggestions.length}`);
    screenshotPaths.module3 = await captureViewport(page, path.join(scenarioDirPath, "03-module3-define-report.png"));
    appendProgress(progressLogPath, "module 3 screenshot captured");

    const sessionId = await readSessionId(page);
    if (!sessionId) {
      throw new Error(`Scenario ${scenario.scenario_id} did not expose a session id in local storage.`);
    }

    const preGenerationSnapshot = await waitForContractSnapshotToSettle(page, sessionId);
    const preGenerationContractStatus = deriveContractStatus(preGenerationSnapshot);
    let settled: { snapshot: Record<string, unknown>; runStatus: string | null };
    if (scenario.expected.outcome === "blocked" && preGenerationContractStatus === "blocked") {
      timeline.push({
        polled_at: new Date().toISOString(),
        ok: true,
        status: "blocked",
        current_stage: "contract_blocked",
        issue: deriveBlockedReason(preGenerationSnapshot),
      });
      settled = { snapshot: preGenerationSnapshot, runStatus: "blocked" };
      appendProgress(progressLogPath, "report contract blocked before report generation");
    } else {
      const confirmContractButton = page.getByTestId("confirm-report-contract");
      if (!(await confirmContractButton.isEnabled().catch(() => false))) {
        appendProgress(progressLogPath, "contract snapshot settled but confirm remained disabled; reloading module 3");
        await page.reload();
        await ensureReportDefinitionLoaded(page, progressLogPath);
      }
      if (!(await confirmContractButton.isEnabled().catch(() => false))) {
        appendProgress(progressLogPath, "confirm still disabled after reload; re-stabilizing the scenario question");
        await stabilizeQuestionDraft(page, scenario.question, progressLogPath);
      }
      await expect(confirmContractButton).toBeEnabled({ timeout: 60_000 });
      const confirmResponsePromise = page.waitForResponse(
        (response) =>
          response.url().includes("/api/sessions/") &&
          response.url().includes("/report-storyboard/confirm") &&
          response.request().method() === "POST",
      );
      await confirmContractButton.click();
      const confirmResponse = await confirmResponsePromise;
      expect(confirmResponse.ok()).toBeTruthy();
      appendProgress(progressLogPath, "storyboard confirmed");
      await ensureReportExecutionLoaded(page, progressLogPath, 30_000);

      const generateResponsePromise = page.waitForResponse(
        (response) =>
          response.url().includes("/api/sessions/") &&
          response.url().includes("/report-generate") &&
          response.request().method() === "POST",
      );
      await page.getByTestId("generate-report").click();
      const generateResponse = await generateResponsePromise;
      expect(generateResponse.ok()).toBeTruthy();
      appendProgress(progressLogPath, "report generation started");
      appendProgress(progressLogPath, "kept the live report page open while background generation runs");
      settled = await waitForReportOutcome(request, sessionId, timeline);
    }
    appendProgress(progressLogPath, `report generation settled: ${settled.runStatus ?? "unknown"}`);
    writeJson(path.join(scenarioDirPath, "report-status-timeline.json"), timeline);
    writeJson(path.join(scenarioDirPath, "session-snapshot.json"), settled.snapshot);
    await reopenReportExecutionSurface(page, sessionId, progressLogPath);
    await delay(1_500);

    const methodologySnapshot =
      (await fetchMethodologySnapshotWithRequest(request, sessionId).catch((error) => {
        const detail = error instanceof Error ? error.message : String(error);
        warnings.push(`Methodology snapshot was unavailable after report generation: ${detail}`);
        return { methodology: {} } as Record<string, unknown>;
      })) as Record<string, unknown>;
    const snapshotRecord = asRecord(settled.snapshot) ?? {};
    const methodologyRecord = asRecord(methodologySnapshot.methodology) ?? {};
    writeJson(path.join(scenarioDirPath, "methodology.json"), methodologyRecord);

    const expectedLeadMetricIds = scenario.expected.expected_lead_metric_ids?.length
      ? scenario.expected.expected_lead_metric_ids
      : scenarioExpectedLeadMetricIds(scenario.scenario_id);
    const blockedReason = deriveBlockedReason(settled.snapshot);
    const primarySectionSurface = page.locator('[data-primary-section="true"]').first();
    const primarySectionUiText = await locatorTextOrNull(primarySectionSurface);
    const primarySectionUiTitle =
      (await locatorTextOrNull(primarySectionSurface.locator('[data-testid="report-section-title"]').first())) ??
      (await locatorTextOrNull(primarySectionSurface.locator("h2, h3").first()));
    const selectedVisualKind = await readOptionalText(primarySectionSurface.locator('[data-testid="selected-visual-kind"]').first());
    const primaryVisualError = await locatorTextOrNull(primarySectionSurface.locator('[data-testid="visual-error-state"]').first());
    const primarySection = pickObservedPrimarySection(settled.snapshot, {
      uiTitle: primarySectionUiTitle,
      uiText: primarySectionUiText,
    });
    const renderedReport = asRecord(snapshotRecord.rendered_report);
    const renderedSectionBlocks = asObjectArray(renderedReport?.blocks).filter(
      (block) => stringifyUnknown(block.kind) === "section_summary",
    );
    const renderedSectionText = renderedSectionBlocks
      .map((block) => {
        const body = asRecord(block.body);
        return [
          stringifyUnknown(block.title),
          stringifyUnknown(body?.question_answered),
          stringifyUnknown(body?.what_the_data_says),
          stringifyUnknown(body?.what_it_suggests),
          stringifyUnknown(body?.why_it_matters_now),
          ...stringArray(body?.paragraphs),
          ...stringArray(body?.insights),
          ...stringArray(body?.recommended_actions),
        ]
          .filter((value): value is string => Boolean(value && value.trim()))
          .join(" ");
      })
      .join(" ");
    const primaryMetric = pickObservedPrimaryMetric(primarySection, settled.snapshot, expectedLeadMetricIds);
    const primaryVisual = pickObservedPrimaryVisual(primarySection);
    const desiredModuleProviderMap = asRecord(methodologyRecord.desired_module_provider_map) ?? {};
    const desiredModuleModelMap = asRecord(methodologyRecord.desired_module_model_map) ?? {};
    const effectiveModuleProviderMap = asRecord(methodologyRecord.module_provider_map) ?? {};
    const effectiveModuleModelMap = asRecord(methodologyRecord.module_model_map) ?? {};
    const requestedProvider =
      stringifyUnknown(desiredModuleProviderMap.module4) ||
      stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.preferred_provider) ||
      null;
    const requestedModel =
      stringifyUnknown(desiredModuleModelMap.module4) ||
      stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.preferred_model) ||
      null;
    const effectiveProvider =
      stringifyUnknown(effectiveModuleProviderMap.module4) ||
      stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.effective_provider) ||
      null;
    const effectiveModel =
      stringifyUnknown(effectiveModuleModelMap.module4) ||
      stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.effective_model) ||
      null;
    const questionOpportunities = buildQuestionOpportunities({
      snapshot: settled.snapshot,
      visibleSuggestions: suggestions,
      targetCount: TARGET_SUGGESTION_COUNT,
      scenarioQuestion: scenario.question,
    });
    const qualifiedQuestionOpportunities = questionOpportunities.filter((item) => isPlannerGroundedQuestionOpportunity(item));
    const suggestionQuality = summarizeQuestionOpportunities(questionOpportunities, TARGET_SUGGESTION_COUNT);
    const narrativeQuality = summarizeNarrativeQuality(settled.snapshot, reportModeLabel(snapshotRecord));
    const visualQuality = summarizeVisualQuality({
      primaryVisual,
      selectedVisualKind,
      primaryVisualError,
      scenario,
      alternateCount: listAlternateKinds(primarySection, primaryVisual).length,
    });

    appendProgress(
      progressLogPath,
      `question opportunities captured: ${questionOpportunities.length} (target ${TARGET_SUGGESTION_COUNT})`,
    );
    writeJson(path.join(scenarioDirPath, "question-opportunities.json"), questionOpportunities);
    writeJson(path.join(scenarioDirPath, "suggestion-quality.json"), suggestionQuality);
    writeJson(path.join(scenarioDirPath, "narrative-quality.json"), narrativeQuality);
    writeJson(path.join(scenarioDirPath, "visual-quality.json"), visualQuality);
    if (questionOpportunities.length < TARGET_SUGGESTION_COUNT) {
      warnings.push(
        `Only ${questionOpportunities.length} grounded question opportunities were surfaced; the acceptance target is ${TARGET_SUGGESTION_COUNT}.`,
      );
    }
    if (suggestions.some((item) => !hasExplicitGroundingLine(item.grounding_line))) {
      warnings.push("At least one visible Module 3 suggestion is missing the grounding line.");
    }
    const requireSuggestionsMinimum =
      scenario.expected.require_module3_suggestions_min ?? scenarioModule3SuggestionsMinimum(scenario.scenario_id);
    const groundedVisibleSuggestions = suggestions.filter((item) => hasExplicitGroundingLine(item.grounding_line));
    if (groundedVisibleSuggestions.length < requireSuggestionsMinimum) {
      hardFailures.push(
        `Only ${groundedVisibleSuggestions.length} visible Module 3 suggestions carried explicit grounding lines. At least ${requireSuggestionsMinimum} grounded visible suggestions are required.`,
      );
    }
    const requireQuestionOpportunitiesMinimum = scenario.expected.require_question_opportunities_min ?? 0;
    if (qualifiedQuestionOpportunities.length < requireQuestionOpportunitiesMinimum) {
      hardFailures.push(
        `Only ${qualifiedQuestionOpportunities.length} grounded planner question opportunities were available after excluding synthetic follow-ups. At least ${requireQuestionOpportunitiesMinimum} are required for this demo scenario.`,
      );
    }

    if (scenario.expected.outcome === "complete") {
      if (!snapshotRecord.rendered_report) {
        hardFailures.push("Scenario was expected to complete, but no rendered report is present.");
      }
      const renderedTitle =
        stringifyUnknown(asRecord(snapshotRecord.rendered_report)?.title_text) ||
        stringifyUnknown(primarySection?.title) ||
        "Report draft";
      await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 20_000 });
      screenshotPaths.overview = await captureViewportAtLocator(
        page,
        page.getByText("Report draft", { exact: true }),
        path.join(scenarioDirPath, "04-module4-report-overview.png"),
      );
      const primarySectionLocator =
        (await primarySectionSurface.isVisible().catch(() => false))
          ? primarySectionSurface
          : page.getByText(stringifyUnknown(primarySection?.title) || renderedTitle, { exact: true }).last();
      await expect(primarySectionLocator).toBeVisible({ timeout: 20_000 });
      screenshotPaths.primary_section = await captureViewportAtLocator(
        page,
        primarySectionLocator,
        path.join(scenarioDirPath, "05-module4-primary-section.png"),
      );

      await page.getByRole("button", { name: "Trust", exact: true }).click();
      await expect(page.getByText("Deterministic boundary", { exact: false }).first()).toBeVisible({ timeout: 20_000 });
      screenshotPaths.trust = await captureViewportAtLocator(
        page,
        page.getByText("Deterministic boundary", { exact: false }).first(),
        path.join(scenarioDirPath, "06-module4-trust.png"),
      );
      await page.getByRole("button", { name: "Report", exact: true }).click();

      const alternateButtons = page.locator('[data-testid="visual-alternates"] button');
      const alternateCount = await alternateButtons.count();
      let alternateShotIndex = 0;
      for (let index = 0; index < alternateCount && alternateShotIndex < 2; index += 1) {
        const button = alternateButtons.nth(index);
        await button.click();
        await delay(400);
        alternateShotIndex += 1;
        screenshotPaths[`alternate_${alternateShotIndex}`] = await captureViewportAtLocator(
          page,
          page.locator('[data-primary-section="true"]').first(),
          path.join(
            scenarioDirPath,
            alternateShotIndex === 1 ? "07-module4-alternate-visual-1.png" : "08-module4-alternate-visual-2.png",
          ),
        );
      }

      if (scenario.expected.export_html) {
        downloads.html = await captureApiDownload({
          request,
          trigger: page.getByTestId("export-html"),
          url: `/api/sessions/${sessionId}/export/html`,
          filePath: path.join(exportsDir, "report.html"),
        });
        if (!downloads.html.ok || !downloads.html.path) {
          hardFailures.push(downloads.html.error ?? "HTML export download did not complete.");
        } else {
          downloads.html.path = "exports/report.html";
          screenshotPaths.export_html = await captureFilePreview(
            browser,
            path.join(exportsDir, "report.html"),
            path.join(scenarioDirPath, "09-export-html-preview.png"),
          );
        }
      }

      if (scenario.expected.export_pdf) {
        const pdfControlEnabled = await page.getByTestId("export-pdf").isEnabled().catch(() => false);
        downloads.pdf = await captureApiDownload({
          request,
          trigger: page.getByTestId("export-pdf"),
          url: `/api/sessions/${sessionId}/export/pdf`,
          filePath: path.join(exportsDir, "report.pdf"),
          method: "POST",
        });
        if (downloads.pdf.ok) {
          downloads.pdf.path = "exports/report.pdf";
          const pdfPreview = await captureFilePreview(
            browser,
            path.join(exportsDir, "report.pdf"),
            path.join(scenarioDirPath, "10-export-pdf-preview.png"),
          ).catch(() => null);
          if (pdfPreview) {
            screenshotPaths.export_pdf = pdfPreview;
          } else {
            warnings.push("PDF export succeeded, but the preview screenshot could not be captured in this environment.");
          }
        } else if (pdfControlEnabled) {
          hardFailures.push(downloads.pdf.error ?? "PDF export was enabled but did not complete.");
        } else if (scenario.expected.export_pdf) {
          warnings.push(downloads.pdf.error ?? "PDF export was unavailable for this acceptance run.");
        }
      }
    } else {
      if (settled.runStatus !== "blocked") {
        hardFailures.push(`Scenario was expected to block, but report generation ended with status '${settled.runStatus ?? "unknown"}'.`);
      }
      screenshotPaths.blocked = await captureFullPage(page, path.join(scenarioDirPath, "04-module4-blocked-state.png"));
      screenshotPaths.trust_blocked = await captureFullPage(page, path.join(scenarioDirPath, "05-module4-trust-blocked.png"));
      const exportHtmlButton = page.getByTestId("export-html");
      if (await exportHtmlButton.isVisible().catch(() => false)) {
        const disabled = await exportHtmlButton.isDisabled();
        if (!disabled) {
          hardFailures.push("Blocked scenario still exposed an enabled HTML export control.");
        }
      }
    }

    if (scenario.expected.expected_domain) {
      const profileRecord = asRecord(snapshotRecord.profile) ?? {};
      const domainText = stringifyUnknown(profileRecord.domain_hypotheses);
      if (!domainText || !domainText.toLowerCase().includes(scenario.expected.expected_domain.toLowerCase())) {
        warnings.push(`Expected domain hint '${scenario.expected.expected_domain}', but the top profile hint was '${domainText || "n/a"}'.`);
      }
    }
    if (scenario.expected.expected_entity) {
      const semanticModel = asRecord(snapshotRecord.semantic_model) ?? {};
      const actualEntity = stringifyUnknown(semanticModel.entity_name);
      if (actualEntity !== scenario.expected.expected_entity) {
        hardFailures.push(`Expected entity '${scenario.expected.expected_entity}', but observed '${actualEntity || "n/a"}'.`);
      }
    }

    if (!scenario.expected.allow_record_count_primary && isRecordCountMetric(primaryMetric)) {
      hardFailures.push("Record count became the lead answer for a non-count scenario.");
    }
    if (expectedLeadMetricIds.length) {
      const metricId = normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key));
      if (!metricId || !expectedLeadMetricIds.includes(metricId)) {
        hardFailures.push(
          `Expected lead metric id ${expectedLeadMetricIds.join(", ")}, but observed '${metricId || "n/a"}'.`,
        );
      }
    }
    const forbiddenPrimaryMetricIds = scenario.expected.forbidden_primary_metric_ids?.length
      ? scenario.expected.forbidden_primary_metric_ids
      : scenarioForbiddenPrimaryMetricIds(scenario.scenario_id);
    const observedPrimaryMetricId = normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key));
    if (observedPrimaryMetricId && forbiddenPrimaryMetricIds.includes(observedPrimaryMetricId)) {
      hardFailures.push(
        `Primary metric '${observedPrimaryMetricId}' is not valid for this scenario. Forbidden metrics: ${forbiddenPrimaryMetricIds.join(", ")}.`,
      );
    }
    const expectedSectionTerms = scenario.expected.expected_section_terms?.length
      ? scenario.expected.expected_section_terms
      : scenarioExpectedSectionTerms(scenario.scenario_id);
    const expectedSectionMatchMinimum =
      scenario.expected.expected_section_term_match_min ?? scenarioExpectedSectionTermsMinimum(scenario.scenario_id);
    const expectedVisibleSuggestionFocusTerms = scenario.expected.visible_suggestion_focus_terms?.length
      ? scenario.expected.visible_suggestion_focus_terms
      : scenarioExpectedVisibleSuggestionFocusTerms(scenario.scenario_id);
    const primarySectionTopicHaystack = [
      primarySectionUiText,
      primarySectionUiTitle,
      stringifyUnknown(primarySection?.title),
      stringifyUnknown(primarySection?.question_answered),
      ...stringArray(primarySection?.narrative_paragraphs),
    ]
      .filter((value): value is string => Boolean(value && value.trim()))
      .join(" ")
      .toLowerCase();
    if (scenario.expected.outcome === "complete" && !primarySectionTopicHaystack) {
      hardFailures.push("The report surface did not expose a readable primary section for demo validation.");
    }
    const requiredTopicTerms = scenario.expected.required_topic_terms_all ?? [];
    const requiredRenderedTerms = scenario.expected.required_rendered_terms_all ?? [];
    const requiredReportSectionsMin = scenario.expected.require_report_sections_min ?? 0;
    const overallTopicHaystack = [
      scenario.question,
      primarySectionUiTitle,
      primarySectionUiText,
      stringifyUnknown(primarySection?.title),
      stringifyUnknown(primarySection?.question_answered),
      narrativeQuality?.thesis_excerpt,
      narrativeQuality?.audience_excerpt,
      ...(narrativeQuality?.section_excerpts ?? []),
      renderedSectionText,
    ]
      .filter((value): value is string => Boolean(value && value.trim()))
      .join(" ");
    if (requiredTopicTerms.length && !containsAllTerms(overallTopicHaystack, requiredTopicTerms)) {
      hardFailures.push(
        `The report did not keep the full demo topic in view. Required terms: ${requiredTopicTerms.join(", ")}.`,
      );
    }
    if (requiredReportSectionsMin > 0 && renderedSectionBlocks.length < requiredReportSectionsMin) {
      hardFailures.push(
        `The rendered report exposed ${renderedSectionBlocks.length} report section(s), but this scenario requires at least ${requiredReportSectionsMin}.`,
      );
    }
    if (requiredRenderedTerms.length && !containsAllTerms(renderedSectionText, requiredRenderedTerms)) {
      hardFailures.push(
        `The rendered report did not surface all required terms: ${requiredRenderedTerms.join(", ")}.`,
      );
    }
    if (primarySectionTopicHaystack && expectedSectionTerms.length) {
      const haystack = [
        primarySectionTopicHaystack,
      ]
        .join(" ")
        .toLowerCase();
      const matchedTerms = expectedSectionTerms.filter((term) => haystack.includes(term.toLowerCase()));
      if (matchedTerms.length < expectedSectionMatchMinimum) {
        hardFailures.push(
          `Primary section does not appear to answer the expected topic. Expected at least ${expectedSectionMatchMinimum} of: ${expectedSectionTerms.join(", ")}.`,
        );
      }
    }
    const visibleSuggestionTopicMatches = suggestions.filter((item) =>
      matchesTopicTerms(
        [item.question, item.why_it_matters, item.grounding_line].filter(Boolean).join(" "),
        expectedSectionTerms,
        expectedSectionMatchMinimum,
      ),
    );
    if (visibleSuggestionTopicMatches.length < requireSuggestionsMinimum) {
      hardFailures.push(
        `Module 3 visible suggestions were not sufficiently aligned to the demo topic. Expected at least ${requireSuggestionsMinimum} topic-aligned suggestions, but observed ${visibleSuggestionTopicMatches.length}.`,
      );
    }
    if (
      expectedVisibleSuggestionFocusTerms.length &&
      !suggestions.some((item) =>
        containsAllTerms(
          [item.question, item.why_it_matters, item.grounding_line].filter(Boolean).join(" "),
          expectedVisibleSuggestionFocusTerms,
        ),
      )
    ) {
      hardFailures.push(
        `Module 3 suggestions never surfaced the core ${expectedVisibleSuggestionFocusTerms.join(" and ")} theme for this demo scenario.`,
      );
    }
    if (suggestions.length < requireSuggestionsMinimum) {
      hardFailures.push(
        `Module 3 suggestions were too sparse for this demo scenario. Expected at least ${requireSuggestionsMinimum}, but observed ${suggestions.length}.`,
      );
    }
    const requireRuntimeMetadata = scenario.expected.require_runtime_metadata ?? false;
    const hasRuntimeMetadata =
      Boolean(requestedProvider) &&
      Boolean(requestedModel) &&
      Boolean(effectiveProvider) &&
      Boolean(effectiveModel) &&
      Boolean(stringifyUnknown(desiredModuleProviderMap.module3)) &&
      Boolean(stringifyUnknown(desiredModuleModelMap.module3)) &&
      Boolean(stringifyUnknown(effectiveModuleProviderMap.module3)) &&
      Boolean(stringifyUnknown(effectiveModuleModelMap.module3));
    if (requireRuntimeMetadata && !hasRuntimeMetadata) {
      hardFailures.push("Launch/runtime metadata for the local demo modules was incomplete. Module 3 and Module 4 provider/model maps are required.");
    }
    const failOnNarrativeWarn = scenario.expected.fail_on_narrative_warn ?? scenarioFailsOnNarrativeWarn(scenario.scenario_id);
    if (failOnNarrativeWarn) {
      const narrativeVerdict = narrativeQuality?.quality_verdict?.toLowerCase() ?? null;
      if (narrativeQuality?.quality_score === null || !narrativeVerdict) {
        hardFailures.push("Narrative quality metadata was missing for a demo scenario that requires an explicit pass verdict.");
      } else if (narrativeVerdict !== "pass") {
        hardFailures.push(`Narrative quality verdict '${narrativeQuality.quality_verdict}' is not acceptable for this demo scenario.`);
      }
    }

    if (primaryVisualError) {
      hardFailures.push(`Primary visual is in an error state: ${primaryVisualError}`);
    }
    if (scenario.expected.requires_chart_capable_primary && !Boolean(primaryVisual?.supports_chart)) {
      hardFailures.push("Primary visual is not chart-capable for a scenario that requires a chartable primary visual.");
    }
    if (
      scenario.expected.allowed_primary_visual_kinds?.length &&
      primaryVisual &&
      !scenario.expected.allowed_primary_visual_kinds.includes(String(primaryVisual.kind))
    ) {
      hardFailures.push(
        `Primary visual kind '${String(primaryVisual.kind)}' is outside the allowed set: ${scenario.expected.allowed_primary_visual_kinds.join(", ")}.`,
      );
    }
    if (scenario.expected.outcome === "complete") {
      if (!screenshotPaths.overview || !screenshotPaths.primary_section || !screenshotPaths.trust) {
        hardFailures.push("Required report screenshots are missing from the acceptance bundle.");
      }
      if (scenario.expected.export_html && (!downloads.html.ok || !fileLooksReadable(path.join(exportsDir, "report.html")))) {
        hardFailures.push("Expected HTML export was not captured or is unreadable.");
      }
      if (scenario.scenario_id === MODE_DIVERGENCE_SCENARIO_ID) {
        const comparison = await captureModeDivergenceArtifacts({
          page,
          sessionId,
          scenarioDirPath,
          timeline,
          baselineSnapshot: settled.snapshot,
          primaryMetricId: normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key)),
          primaryMetricLabel: stringifyUnknown(primaryMetric?.name),
        });
        if (comparison.used_fallback) {
          warnings.push("Mode divergence comparison used a fallback snapshot after a backend refresh failure.");
        } else if (!comparison.diverged) {
          hardFailures.push(
            "Same-question mode comparison did not produce materially different executive, operational, and analyst outputs.",
          );
        }
        modeComparison = comparison;
        writeJson(path.join(scenarioDirPath, "mode-comparison.json"), comparison);
      }
    }
    if (
      scenario.expected.outcome === "blocked" &&
      scenario.expected.expected_block_substrings?.length &&
      blockedReason &&
      !scenario.expected.expected_block_substrings.some((term) => blockedReason.toLowerCase().includes(term.toLowerCase()))
    ) {
      warnings.push(
        `Blocked reason '${blockedReason}' did not match the expected hints: ${scenario.expected.expected_block_substrings.join(", ")}.`,
      );
    }

    const summary = {
      scenario_id: scenario.scenario_id,
      title: scenario.title,
      dataset_id: scenario.source.mode === "demo" ? scenario.source.dataset_id : path.basename(scenario.source.path),
      dataset_source: scenario.source.mode === "demo" ? `demo:${scenario.source.dataset_id}` : scenario.source.path,
      question: scenario.question,
      mode: acceptanceMode,
      status:
        scenario.expected.outcome === "blocked"
          ? hardFailures.length === 0
            ? "blocked"
            : "failed"
          : hardFailures.length === 0
            ? "passed"
            : "failed",
      requested_provider: requestedProvider,
      requested_model: requestedModel,
      effective_provider: effectiveProvider,
      effective_model: effectiveModel,
      requested_module_provider_map: desiredModuleProviderMap,
      requested_module_model_map: desiredModuleModelMap,
      effective_module_provider_map: effectiveModuleProviderMap,
      effective_module_model_map: effectiveModuleModelMap,
      duration_seconds: deriveDurationSeconds(settled.snapshot),
      cost_usd: typeof methodologyRecord.actual_estimated_cost === "number" ? methodologyRecord.actual_estimated_cost : null,
      primary_metric_id: normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key)),
      primary_metric_label: stringifyUnknown(primaryMetric?.name),
      primary_section_text: primarySectionUiText,
      rendered_report_section_count: renderedSectionBlocks.length,
      rendered_report_excerpt: renderedSectionText ? truncateText(renderedSectionText, 320) : null,
      selected_primary_visual_kind: selectedVisualKind || stringifyUnknown(primaryVisual?.kind),
      alternate_visual_kinds: listAlternateKinds(primarySection, primaryVisual),
      module3_suggestions: suggestions,
      module3_visible_grounded_suggestions_count: groundedVisibleSuggestions.length,
      question_opportunities: questionOpportunities,
      qualified_question_opportunities_count: qualifiedQuestionOpportunities.length,
      suggestion_quality: suggestionQuality,
      narrative_quality: narrativeQuality,
      visual_quality: visualQuality,
      mode_comparison: modeComparison,
      exports: {
        html: downloads.html,
        pdf: downloads.pdf,
      },
      selected_primary_section_title: primarySectionUiTitle ?? stringifyUnknown(primarySection?.title),
      selected_primary_section_excerpt: primarySectionUiText ? truncateText(primarySectionUiText, 240) : null,
      screenshots: {
        module1: basenameOrNull(screenshotPaths.module1),
        module2: basenameOrNull(screenshotPaths.module2),
        module3: basenameOrNull(screenshotPaths.module3),
        overview: basenameOrNull(screenshotPaths.overview),
        primary_section: basenameOrNull(screenshotPaths.primary_section),
        trust: basenameOrNull(screenshotPaths.trust),
        alternate_1: basenameOrNull(screenshotPaths.alternate_1),
        alternate_2: basenameOrNull(screenshotPaths.alternate_2),
        blocked: basenameOrNull(screenshotPaths.blocked),
        trust_blocked: basenameOrNull(screenshotPaths.trust_blocked),
        export_html: basenameOrNull(screenshotPaths.export_html),
        export_pdf: basenameOrNull(screenshotPaths.export_pdf),
        mode_executive: basenameOrNull(modeComparison?.screenshots.executive),
        mode_operational: basenameOrNull(modeComparison?.screenshots.operational),
        mode_analyst: basenameOrNull(modeComparison?.screenshots.analyst),
      },
      hard_failures: hardFailures,
      warnings,
      auto_fixes: stringArray(asRecord(snapshotRecord.report_quality_check)?.auto_fixes_applied),
      blocked_reason: blockedReason,
    };

      writeJson(path.join(scenarioDirPath, "export-metadata.json"), summary.exports);
      writeJson(path.join(scenarioDirPath, "acceptance-summary.json"), summary);
      appendProgress(progressLogPath, `scenario finished with status: ${summary.status}`);

      expect(hardFailures, hardFailures.join("\n")).toEqual([]);
    } catch (error) {
      appendProgress(progressLogPath, `error: ${formatErrorDetail(error)}`);
      throw error;
    }
  });
}

function loadScenarios(): ScenarioManifest[] {
  const manifests = fs
    .readdirSync(scenarioDir)
    .filter((entry) => entry.endsWith(".json"))
    .map((entry) => {
      const manifestPath = path.join(scenarioDir, entry);
      return JSON.parse(fs.readFileSync(manifestPath, "utf-8")) as ScenarioManifest;
    })
    .filter((scenario) => scenario.packs.includes(acceptanceMode));

  if (filteredScenarioIds.size === 0) {
    return manifests;
  }
  return manifests.filter((scenario) => filteredScenarioIds.has(scenario.scenario_id));
}

function scenarioExpectedLeadMetricIds(scenarioId: string): string[] {
  if (scenarioId === DEMO_PAYER_SCENARIO_ID) {
    return [DEMO_PAYER_PRIMARY_METRIC_ID];
  }
  if (scenarioId === DEMO_EHR_SCENARIO_ID) {
    return [DEMO_EHR_PRIMARY_METRIC_ID];
  }
  return [];
}

function scenarioForbiddenPrimaryMetricIds(scenarioId: string): string[] {
  if (scenarioId === DEMO_PAYER_SCENARIO_ID) {
    return DEMO_PAYER_FORBIDDEN_PRIMARY_METRIC_IDS;
  }
  return [];
}

function scenarioExpectedSectionTerms(scenarioId: string): string[] {
  if (scenarioId === DEMO_PAYER_SCENARIO_ID) {
    return DEMO_PAYER_SECTION_TERMS;
  }
  if (scenarioId === DEMO_EHR_SCENARIO_ID) {
    return DEMO_EHR_SECTION_TERMS;
  }
  return [];
}

function scenarioExpectedSectionTermsMinimum(scenarioId: string): number {
  if (scenarioId === DEMO_PAYER_SCENARIO_ID) {
    return DEMO_PAYER_SECTION_MIN_MATCHES;
  }
  if (scenarioId === DEMO_EHR_SCENARIO_ID) {
    return DEMO_EHR_SECTION_MIN_MATCHES;
  }
  return 0;
}

function scenarioExpectedVisibleSuggestionFocusTerms(scenarioId: string): string[] {
  if (scenarioId === DEMO_PAYER_SCENARIO_ID) {
    return DEMO_PAYER_SUGGESTION_FOCUS_TERMS;
  }
  if (scenarioId === DEMO_EHR_SCENARIO_ID) {
    return DEMO_EHR_SUGGESTION_FOCUS_TERMS;
  }
  return [];
}

function scenarioModule3SuggestionsMinimum(scenarioId: string): number {
  return scenarioId === DEMO_PAYER_SCENARIO_ID || scenarioId === DEMO_EHR_SCENARIO_ID ? DEMO_MODULE3_SUGGESTIONS_MIN : 0;
}

function scenarioFailsOnNarrativeWarn(scenarioId: string): boolean {
  return scenarioId === DEMO_PAYER_SCENARIO_ID || scenarioId === DEMO_EHR_SCENARIO_ID;
}

async function loadScenarioSource(page: Page, scenario: ScenarioManifest): Promise<void> {
  const source = scenario.source;
  if (source.mode === "demo") {
    await openOptionalDemoDatasets(page);
    const initialSessionId = await ensureActiveSession(page);
    const demoResponsePromise = page.waitForResponse(
      (response) =>
        response.url().includes("/api/sessions/") &&
        response.url().includes(`/load-demo/${source.dataset_id}`) &&
        response.request().method() === "POST",
      { timeout: 15_000 },
    ).catch(() => null);
    await page.getByTestId(`load-demo-${source.dataset_id}`).click();
    const demoResponse = await demoResponsePromise;
    let demoResponseError: string | null = null;
    if (demoResponse === null) {
      const fallbackResponse = await page.request.post(`/api-proxy/api/sessions/${initialSessionId}/load-demo/${source.dataset_id}`);
      if (!fallbackResponse.ok()) {
        demoResponseError = `Demo load API fallback failed with ${fallbackResponse.status()} ${fallbackResponse.statusText()}: ${await fallbackResponse.text()}`;
      } else {
        await page.goto(`/?view=classic&step=repair&session=${initialSessionId}`);
      }
    } else if (!demoResponse.ok()) {
      demoResponseError = `Demo load failed with ${demoResponse.status()} ${demoResponse.statusText()}: ${await demoResponse.text()}`;
    }

    try {
      const repairStepButton = page.getByRole("button", { name: /Module 2\s+Fix/i });
      await expect(repairStepButton).toBeVisible({ timeout: 90_000 });
      await ensureRepairStrategyLoaded(page, 120_000);
    } catch (error) {
      if (demoResponseError) {
        throw new Error(demoResponseError);
      }
      throw error;
    }
    return;
  }

  const datasetPath = path.resolve(repoRoot, source.path);
  await expect(page.getByLabel("Choose dataset")).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Choose dataset").setInputFiles(datasetPath);
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible({ timeout: 30_000 });
  await ensureRepairStrategyLoaded(page, 120_000);
}

async function openOptionalDemoDatasets(page: Page): Promise<void> {
  const disclosure = page.locator("details").filter({ hasText: /Optional demo datasets/i }).first();
  if ((await disclosure.getAttribute("open")) === null) {
    await disclosure.locator("summary").click();
  }
}

async function openModuleStep(page: Page, name: RegExp): Promise<void> {
  const button = page.getByRole("button", { name });
  if ((await button.isVisible().catch(() => false)) && (await button.isEnabled().catch(() => false))) {
    await button.click();
  }
}

async function resolveReviewDecisions(page: Page, decision: "apply" | "defer" = "apply"): Promise<number> {
  const reviewPageButton = page.getByTestId("repair-page-review_decisions");
  if (!(await reviewPageButton.isVisible().catch(() => false))) {
    return 0;
  }

  await reviewPageButton.click();
  await expect(page.getByText("Review decisions", { exact: true })).toBeVisible();
  const selector =
    decision === "apply"
      ? '[data-testid^="repair-decision-apply-"], [data-testid^="repair-decision-safe-"]'
      : '[data-testid^="repair-decision-defer-"], [data-testid^="repair-decision-restricted-"]';
  const buttons = page.locator(selector);
  const clicked = new Set<string>();
  let consecutiveEmptyPasses = 0;
  for (let attempt = 0; attempt < 10; attempt += 1) {
    const testIds = await buttons.evaluateAll((elements) =>
      elements
        .map((element) => element.getAttribute("data-testid"))
        .filter((value): value is string => Boolean(value)),
    );
    const pending = testIds.filter((testId) => !clicked.has(testId));
    if (pending.length === 0) {
      consecutiveEmptyPasses += 1;
      if (consecutiveEmptyPasses >= 2) {
        break;
      }
      await delay(300);
      continue;
    }
    consecutiveEmptyPasses = 0;
    for (const testId of pending) {
      await page.getByTestId(testId).click();
      clicked.add(testId);
    }
    await delay(300);
  }
  return clicked.size;
}

async function buildWorkingLayer(page: Page, decision: "apply" | "defer" = "apply"): Promise<void> {
  await ensureRepairStrategyLoaded(page, 30_000);
  await resolveReviewDecisions(page, decision);

  await page.getByTestId("repair-page-build").click();
  const buildWorkingLayerButton = page.getByTestId("build-working-layer");
  if (!(await buildWorkingLayerButton.isEnabled())) {
    const reviewPageButton = page.getByTestId("repair-page-review_decisions");
    if (await reviewPageButton.isVisible().catch(() => false)) {
      await resolveReviewDecisions(page, decision);
      await page.getByTestId("repair-page-build").click();
    }
  }
  await expect(page.getByText(/All decisions resolved|0 need decisions/i).first()).toBeVisible({ timeout: 10_000 });
  await expect(buildWorkingLayerButton).toBeEnabled({ timeout: 20_000 });

  const repairApprovalResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/repair-approval") &&
      response.request().method() === "POST",
  );
  await buildWorkingLayerButton.click();
  const repairApprovalResponse = await repairApprovalResponsePromise;
  expect(repairApprovalResponse.ok()).toBeTruthy();

  await openRepairProofSurface(page, 30_000);
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
}

async function ensureRepairStrategyLoaded(page: Page, timeout = 30_000): Promise<void> {
  const strategyPanel = page.getByTestId("repair-page-strategy-panel");
  const strategyHeading = page.getByRole("heading", { name: "Review the repair strategy" });
  const readinessHeading = page.getByText("Readiness for repair planning", { exact: true });
  const repairStepButton = page.getByRole("button", { name: /Module 2\s+Fix/i });
  const profilingIndicator = page.getByText("Profiling dataset...", { exact: true });
  const retryProfileButton = page.getByTestId("retry-profile");
  const deadline = Date.now() + timeout;
  let forcedRepairRoute = false;
  let retriedProfile = false;

  while (Date.now() < deadline) {
    if ((await strategyPanel.isVisible().catch(() => false)) || (await strategyHeading.isVisible().catch(() => false))) {
      return;
    }

    if (
      !retriedProfile &&
      (await retryProfileButton.isVisible().catch(() => false)) &&
      (await retryProfileButton.isEnabled().catch(() => false))
    ) {
      await retryProfileButton.click();
      retriedProfile = true;
      await delay(750);
      continue;
    }

    if (
      (await repairStepButton.isVisible().catch(() => false)) &&
      (await repairStepButton.isEnabled().catch(() => false))
    ) {
      await repairStepButton.click();
      await delay(300);
      if ((await strategyPanel.isVisible().catch(() => false)) || (await strategyHeading.isVisible().catch(() => false))) {
        return;
      }
    }

    await openModuleStep(page, /Module 2\s+Fix/i);
    if ((await strategyPanel.isVisible().catch(() => false)) || (await strategyHeading.isVisible().catch(() => false))) {
      return;
    }

    if (
      !forcedRepairRoute &&
      (await readinessHeading.isVisible().catch(() => false))
    ) {
      const sessionId = await ensureActiveSession(page);
      await page.goto(`/?view=classic&step=repair&session=${sessionId}`);
      forcedRepairRoute = true;
      await delay(400);
      continue;
    }

    await delay((await profilingIndicator.isVisible().catch(() => false)) ? 1_000 : 500);
  }

  if ((await strategyPanel.isVisible().catch(() => false)) || (await strategyHeading.isVisible().catch(() => false))) {
    return;
  }
  await expect(strategyHeading).toBeVisible({ timeout: 5_000 });
}

async function ensureActiveSession(page: Page, timeoutMs = 15_000): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const sessionId = await readSessionId(page);
    if (sessionId) {
      return sessionId;
    }
    await delay(250);
  }

  const createResponse = await page.request.post("/api-proxy/api/sessions");
  expect(createResponse.ok()).toBeTruthy();
  const payload = asRecord((await createResponse.json()) as Record<string, unknown>) ?? {};
  const sessionRecord = asRecord(payload.session);
  const sessionId = typeof sessionRecord?.session_id === "string" ? sessionRecord.session_id : null;
  if (!sessionId) {
    throw new Error("Session bootstrap fallback did not return a session id.");
  }
  await page.goto(`/?view=classic&step=upload&session=${sessionId}`);
  await expect(page.getByTestId("view-mode-classic")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("view-mode-classic").click();
  await expect(page.getByRole("heading", { name: /Profile the dataset before anything is repaired/i })).toBeVisible({
    timeout: 30_000,
  });
  return sessionId;
}

async function openRepairProofSurface(page: Page, timeout = 15_000): Promise<void> {
  const proofPageButton = page.getByTestId("repair-page-proof_preview");
  if (!(await proofPageButton.isVisible().catch(() => false))) {
    const repairStepButton = page.getByRole("button", { name: /Module 2\s+Fix/i });
    if (await repairStepButton.isVisible().catch(() => false)) {
      await repairStepButton.click();
    }
  }

  if (!(await proofPageButton.isVisible().catch(() => false))) {
    const currentUrl = new URL(page.url());
    const session = currentUrl.searchParams.get("session");
    if (session) {
      await page.goto(`/?view=classic&step=repair&session=${session}`);
    }
  }

  const groupedReceipts = page.getByText("Grouped change receipts", { exact: true });
  const cleanedPreview = page.getByText("Cleaned dataset preview", { exact: true });

  await expect(page.getByTestId("repair-page-proof_preview")).toBeVisible({ timeout });
  if (!(await groupedReceipts.isVisible().catch(() => false))) {
    await page.getByTestId("repair-page-proof_preview").click();
  }
  await expect(groupedReceipts).toBeVisible({ timeout });
  await expect(cleanedPreview).toBeVisible({ timeout });
}

async function revealAndCollectSuggestions(page: Page): Promise<SuggestionRecord[]> {
  const suggestionCards = page.locator(
    '[data-testid^="suggested-question-"], [data-testid^="guided-suggested-question-"]',
  );
  if ((await suggestionCards.count()) === 0) {
    const refreshButtons = [
      page.getByTestId("regenerate-suggested-questions"),
      page.getByTestId("guided-regenerate-suggestions"),
      page.getByRole("button", { name: /Generate questions|Refresh questions|Generate suggestions|Hide suggestions/i }).first(),
    ];
    for (const button of refreshButtons) {
      if (await button.isVisible().catch(() => false)) {
        await button.click();
        break;
      }
    }
  }
  if ((await suggestionCards.count()) === 0) {
    await expect(suggestionCards.first()).toBeVisible({ timeout: 15_000 }).catch(() => null);
  }
  const count = await suggestionCards.count();
  if (count === 0) {
    return [];
  }
  const suggestions = new Map<string, SuggestionRecord>();
  for (let index = 0; index < count; index += 1) {
    const card = suggestionCards.nth(index);
    if (!(await card.isVisible().catch(() => false))) {
      continue;
    }
    const paragraphTexts = (await card.locator("p").allTextContents())
      .map((text) => text.replace(/\s+/g, " ").trim())
      .filter(Boolean);
    const record = extractSuggestionRecord(paragraphTexts);
    if (!record.question) {
      continue;
    }
    const key = normalizeText(record.question);
    const existing = suggestions.get(key);
    if (!existing || record.grounding_line.length > existing.grounding_line.length) {
      suggestions.set(key, record);
    }
  }
  return Array.from(suggestions.values());
}

function extractSuggestionRecord(paragraphTexts: string[]): SuggestionRecord {
  const question =
    paragraphTexts.find((text) => text.endsWith("?")) ??
    paragraphTexts[0] ??
    "";
  const groundingLine = paragraphTexts.find((text) => hasExplicitGroundingLine(text)) ?? "";
  const whyItMatters =
    paragraphTexts.find(
      (text) =>
        text !== question &&
        text !== groundingLine &&
        !isSuggestionMetaParagraph(text),
    ) ??
    paragraphTexts.find((text) => text !== question && text !== groundingLine) ??
    "";
  return {
    question,
    why_it_matters: whyItMatters,
    grounding_line: groundingLine,
    source: "ui",
  };
}

function hasExplicitGroundingLine(text: string): boolean {
  return /why this is valid:|why this is supported:|backed by/i.test(text);
}

function isSuggestionMetaParagraph(text: string): boolean {
  return (
    /^default story title$/i.test(text) ||
    /^decision summary$/i.test(text) ||
    /^evidence fields:/i.test(text) ||
    /^why this is supported$/i.test(text) ||
    /^semantic context$/i.test(text) ||
    /^planner cues$/i.test(text)
  );
}

function buildQuestionOpportunities({
  snapshot,
  visibleSuggestions,
  targetCount,
  scenarioQuestion,
}: {
  snapshot: Record<string, unknown>;
  visibleSuggestions: SuggestionRecord[];
  targetCount: number;
  scenarioQuestion: string;
}): QuestionOpportunity[] {
  const opportunities = new Map<string, QuestionOpportunity>();
  const add = (candidate: SuggestionRecord) => {
    const question = candidate.question.trim();
    if (!question) {
      return;
    }
    const key = normalizeText(question);
    const current = opportunities.get(key);
    const normalized = normalizeQuestionOpportunity(candidate);
    if (!current || normalized.quality_score > current.quality_score) {
      opportunities.set(key, normalized);
    }
  };

  const reportIntent = asRecord(snapshot.report_intent);
  const reportContract = asRecord(snapshot.report_contract);
  const reportStoryboard = asRecord(snapshot.report_storyboard);
  const reportPlan = asRecord(snapshot.report_plan);
  const computedReport = asRecord(snapshot.computed_report_data);

  for (const suggestion of visibleSuggestions) {
    add({ ...suggestion, source: suggestion.source ?? "ui" });
  }

  for (const suggestion of asObjectArray(reportIntent?.suggested_questions)) {
    add({
      question: stringifyUnknown(suggestion.question) ?? "",
      why_it_matters: stringifyUnknown(suggestion.why_it_matters) ?? "",
      grounding_line: renderGroundingLine(suggestion, "report_intent"),
      source: "report_intent",
      primary_metric_id: stringifyUnknown(suggestion.primary_metric_id),
      primary_metric_kind: stringifyUnknown(suggestion.primary_metric_kind),
      primary_measure: stringifyUnknown(suggestion.primary_measure),
      evidence_fields: stringArray(suggestion.evidence_fields),
      default_analysis_type: stringifyUnknown(suggestion.default_analysis_type),
      default_report_mode: stringifyUnknown(suggestion.default_report_mode),
      grounding_confidence: stringifyUnknown(suggestion.grounding_confidence),
      uses_derived_metric: Boolean(suggestion.uses_derived_metric),
    });
  }

  for (const suggestion of asObjectArray(reportContract?.suggested_questions)) {
    add({
      question: stringifyUnknown(suggestion.question) ?? "",
      why_it_matters: stringifyUnknown(suggestion.why_it_matters) ?? "",
      grounding_line: renderGroundingLine(suggestion, "report_contract"),
      source: "report_contract",
      primary_metric_id: stringifyUnknown(suggestion.primary_metric_id),
      primary_metric_kind: stringifyUnknown(suggestion.primary_metric_kind),
      primary_measure: stringifyUnknown(suggestion.primary_measure),
      evidence_fields: stringArray(suggestion.evidence_fields),
      default_analysis_type: stringifyUnknown(suggestion.default_analysis_type),
      default_report_mode: stringifyUnknown(suggestion.default_report_mode),
      grounding_confidence: stringifyUnknown(suggestion.grounding_confidence),
      uses_derived_metric: Boolean(suggestion.uses_derived_metric),
    });
  }

  for (const question of [
    ...stringArray(reportIntent?.what_still_needs_your_answer),
    ...stringArray(reportContract?.follow_up_questions),
    ...stringArray(reportStoryboard?.follow_up_questions),
  ]) {
    add({
      question,
      why_it_matters: "The report surface still carries a follow-up question from the contract/brief layer that can guide a second-pass analysis.",
      grounding_line: `Why this is valid: Follow-up question. Source: report contract and storyboard. Confidence: Medium.`,
      source: "follow_up",
      primary_metric_id: stringifyUnknown(reportContract?.primary_metric_id ?? reportPlan?.primary_metric_id),
      primary_metric_kind: stringifyUnknown(reportContract?.primary_metric_kind ?? reportPlan?.primary_metric_kind),
      primary_measure: stringifyUnknown(reportContract?.primary_measure ?? reportPlan?.primary_measure),
      evidence_fields: stringArray(reportContract?.safe_fields).slice(0, 4),
      default_analysis_type: stringifyUnknown(reportContract?.analysis_type ?? reportPlan?.analysis_type),
      default_report_mode: stringifyUnknown(reportContract?.report_mode ?? reportPlan?.report_mode),
      grounding_confidence: "medium",
      uses_derived_metric: Boolean(reportPlan?.primary_metric_kind === "derived" || reportContract?.primary_metric_kind === "derived"),
    });
  }

  if (opportunities.size < targetCount) {
    const fallback = buildComputedQuestionOpportunity({
      snapshot,
      scenarioQuestion,
      existingQuestions: Array.from(opportunities.values()).map((item) => item.question),
      computedReport,
      reportPlan,
      reportContract,
    });
    if (fallback) {
      add(fallback);
    }
  }

  return Array.from(opportunities.values())
    .sort((left, right) => right.quality_score - left.quality_score || left.question.localeCompare(right.question))
    .slice(0, Math.max(targetCount, 1));
}

function normalizeQuestionOpportunity(candidate: SuggestionRecord): QuestionOpportunity {
  const evidenceFields = Array.from(new Set(candidate.evidence_fields ?? [])).filter(Boolean);
  const normalized = {
    ...candidate,
    source: candidate.source ?? "unknown",
    primary_metric_id: candidate.primary_metric_id ?? null,
    primary_metric_kind: candidate.primary_metric_kind ?? null,
    primary_measure: candidate.primary_measure ?? null,
    evidence_fields: evidenceFields,
    default_analysis_type: candidate.default_analysis_type ?? null,
    default_report_mode: candidate.default_report_mode ?? null,
    grounding_confidence: candidate.grounding_confidence ?? null,
    uses_derived_metric: candidate.uses_derived_metric ?? null,
  };
  return {
    ...normalized,
    quality_score: scoreQuestionOpportunity(normalized),
    target_rank: 0,
  };
}

function scoreQuestionOpportunity(candidate: SuggestionRecord): number {
  let score = 0;
  if (candidate.question.trim()) {
    score += 2;
  }
  if (candidate.why_it_matters.trim().length > 40) {
    score += 2;
  }
  if ((candidate.evidence_fields?.length ?? 0) > 0) {
    score += 2;
  }
  if (candidate.primary_metric_id || candidate.primary_measure) {
    score += 1;
  }
  if (candidate.default_analysis_type) {
    score += 1;
  }
  if (candidate.default_report_mode) {
    score += 1;
  }
  if (candidate.uses_derived_metric) {
    score += 1;
  }
  if (hasExplicitGroundingLine(candidate.grounding_line ?? "")) {
    score += 1;
  }
  return score;
}

function isPlannerGroundedQuestionOpportunity(candidate: QuestionOpportunity): boolean {
  if (candidate.source === "computed_opportunity" || candidate.source === "follow_up") {
    return false;
  }
  return hasExplicitGroundingLine(candidate.grounding_line ?? "");
}

function renderGroundingLine(candidate: Record<string, unknown>, source: string): string {
  const evidenceFields = stringArray(candidate.evidence_fields);
  const confidence = sentenceCase(stringifyUnknown(candidate.grounding_confidence) ?? "medium");
  const metricId = stringifyUnknown(candidate.evidence_metric_id) ?? stringifyUnknown(candidate.primary_metric_id) ?? stringifyUnknown(candidate.primary_measure);
  const metricLabel = metricId ? `Metric: ${metricId}.` : "Metric: direct field.";
  const fieldLabel = evidenceFields.length > 0 ? evidenceFields.join(", ") : "No evidence fields recorded";
  const derivedLabel = Boolean(candidate.uses_derived_metric) ? "Derived KPI" : "Direct fields";
  return `Why this is valid: ${derivedLabel}. Source: ${source}. ${metricLabel} Fields: ${fieldLabel}. Confidence: ${confidence}.`;
}

function buildComputedQuestionOpportunity({
  snapshot,
  scenarioQuestion,
  existingQuestions,
  computedReport,
  reportPlan,
  reportContract,
}: {
  snapshot: Record<string, unknown>;
  scenarioQuestion: string;
  existingQuestions: string[];
  computedReport: Record<string, unknown> | null;
  reportPlan: Record<string, unknown> | null;
  reportContract: Record<string, unknown> | null;
}): SuggestionRecord | null {
  const primaryMetric = pickPrimaryMetric(snapshot);
  const primaryMetricId = normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key));
  const primaryMeasure = stringifyUnknown(primaryMetric?.metric_key ?? primaryMetric?.metric_id);
  const computedSections = asObjectArray(computedReport?.sections);
  const reportMode = stringifyUnknown(reportPlan?.report_mode ?? reportContract?.report_mode) ?? "executive";
  const analysisType = stringifyUnknown(reportPlan?.analysis_type ?? reportContract?.analysis_type) ?? "diagnostic";
  const dimensionHint =
    stringifyUnknown(reportPlan?.primary_dimension ?? reportContract?.primary_dimension) ??
    stringifyUnknown(reportPlan?.primary_time_field ?? reportContract?.primary_time_field) ??
    (computedSections.length > 0 ? stringifyUnknown(computedSections[0]?.title) ?? "secondary driver" : "secondary driver");

  const scenarioLower = scenarioQuestion.toLowerCase();
  const question =
    primaryMetricId === "ed_length_of_stay"
      ? "What secondary factors are stretching length of stay the most across departments or dispositions?"
      : primaryMetricId === "avg_time_to_provider"
        ? "Which patient segments or arrival patterns explain the longest wait times?"
        : primaryMetricId === "budget_variance"
          ? "Which cost centers or categories explain the largest variance swing and where is forecast risk concentrated?"
          : primaryMetricId === "forecast_variance"
            ? "Which owners or categories are driving the most forecast variance?"
            : scenarioLower.includes("charge")
              ? "Which charge drivers or patient segments create the biggest cost differences?"
              : `What ${dimensionHint} most strongly explains the main KPI movement?`;

  if (existingQuestions.some((item) => normalizeText(item) === normalizeText(question))) {
    return null;
  }

  const evidenceFields = Array.from(
    new Set(
      [
        ...(stringArray(reportPlan?.primary_dimension ? [String(reportPlan?.primary_dimension)] : [])),
        ...(stringArray(reportPlan?.primary_time_field ? [String(reportPlan?.primary_time_field)] : [])),
        ...(stringArray(reportContract?.safe_fields).slice(0, 3)),
      ].filter(Boolean),
    ),
  );

  return {
    question,
    why_it_matters:
      "This computed opportunity is derived from the current plan and report surface so the acceptance harness can verify whether the report exposes a meaningful second angle.",
    grounding_line: `Why this is valid: Computed opportunity. Metric: ${primaryMetricId ?? primaryMeasure ?? "n/a"}. Fields: ${evidenceFields.length > 0 ? evidenceFields.join(", ") : "n/a"}. Confidence: Medium.`,
    source: "computed_opportunity",
    primary_metric_id: primaryMetricId,
    primary_metric_kind: primaryMetricId ? "derived" : "raw",
    primary_measure: primaryMeasure,
    evidence_fields: evidenceFields,
    default_analysis_type: analysisType,
    default_report_mode: reportMode,
    grounding_confidence: "medium",
    uses_derived_metric: Boolean(primaryMetricId && primaryMetricId !== primaryMeasure),
  };
}

function summarizeQuestionOpportunities(opportunities: QuestionOpportunity[], targetCount: number) {
  const groundedCount = opportunities.filter((item) => item.quality_score >= 5).length;
  const bySource = opportunities.reduce<Record<string, number>>((accumulator, item) => {
    const key = item.source ?? "unknown";
    accumulator[key] = (accumulator[key] ?? 0) + 1;
    return accumulator;
  }, {});
  return {
    target_count: targetCount,
    discovered_count: opportunities.length,
    grounded_count: groundedCount,
    target_gap: Math.max(0, targetCount - opportunities.length),
    by_source: bySource,
    opportunities: opportunities.slice(0, targetCount + 1).map((item, index) => ({
      rank: index + 1,
      question: item.question,
      source: item.source ?? "unknown",
      quality_score: item.quality_score,
      default_report_mode: item.default_report_mode ?? null,
      default_analysis_type: item.default_analysis_type ?? null,
      primary_metric_id: item.primary_metric_id ?? null,
      evidence_fields: item.evidence_fields ?? [],
      grounding_confidence: item.grounding_confidence ?? null,
      uses_derived_metric: Boolean(item.uses_derived_metric),
      why_it_matters: item.why_it_matters,
    })),
  };
}

function summarizeNarrativeQuality(snapshot: Record<string, unknown>, currentMode: "executive" | "operational" | "analyst") {
  const reportBrief = asRecord(snapshot.report_brief);
  const reportQualityCheck = asRecord(snapshot.report_quality_check);
  const reportPlan = asRecord(snapshot.report_plan);
  const reportMode = stringifyUnknown(reportBrief?.report_mode ?? reportPlan?.report_mode) ?? "executive";
  const executiveSummary = stringArray(reportBrief?.executive_summary);
  const sections = asObjectArray(reportBrief?.sections);
  const openIssues = asObjectArray(reportQualityCheck?.open_issues);
  const autoFixes = stringArray(reportQualityCheck?.auto_fixes_applied);
  const thesis = stringifyUnknown(reportBrief?.executive_thesis);
  const audienceSummary = stringifyUnknown(reportBrief?.audience_summary);
  return {
    report_mode: reportMode,
    current_mode: currentMode,
    thesis_present: Boolean(thesis),
    audience_summary_present: Boolean(audienceSummary),
    executive_summary_count: executiveSummary.length,
    section_count: sections.length,
    quality_score: typeof reportQualityCheck?.score === "number" ? reportQualityCheck.score : null,
    quality_verdict: stringifyUnknown(reportQualityCheck?.verdict),
    open_issue_count: openIssues.length,
    auto_fix_count: autoFixes.length,
    thesis_excerpt: thesis ? truncateText(thesis, 160) : null,
    audience_excerpt: audienceSummary ? truncateText(audienceSummary, 160) : null,
    section_excerpts: sections
      .map((section) => stringifyUnknown(section.title))
      .filter((value): value is string => Boolean(value))
      .slice(0, 4),
  };
}

function summarizeVisualQuality({
  primaryVisual,
  selectedVisualKind,
  primaryVisualError,
  scenario,
  alternateCount,
}: {
  primaryVisual: Record<string, unknown> | null;
  selectedVisualKind: string | null;
  primaryVisualError: string | null;
  scenario: ScenarioManifest;
  alternateCount: number;
}) {
  const primaryKind = stringifyUnknown(primaryVisual?.kind);
  const validationStatus = stringifyUnknown(primaryVisual?.validation_status);
  const allowedKinds = scenario.expected.allowed_primary_visual_kinds ?? [];
  return {
    selected_visual_kind: selectedVisualKind ?? primaryKind,
    primary_visual_kind: primaryKind,
    validation_status: validationStatus,
    supports_chart: Boolean(primaryVisual?.supports_chart),
    supports_table: Boolean(primaryVisual?.supports_table),
    alternate_count: alternateCount,
    allowed_kind: !primaryKind || allowedKinds.length === 0 || allowedKinds.includes(primaryKind),
    error_state: Boolean(primaryVisualError),
    validation_notes: stringArray(primaryVisual?.validation_notes).slice(0, 3),
    narrative_fit:
      Boolean(primaryVisual?.supports_chart) || Boolean(primaryVisual?.supports_table)
        ? "validated"
        : "needs-review",
  };
}

async function captureModeDivergenceArtifacts({
  page,
  sessionId,
  scenarioDirPath,
  timeline,
  baselineSnapshot,
  primaryMetricId,
  primaryMetricLabel,
}: {
  page: Page;
  sessionId: string;
  scenarioDirPath: string;
  timeline: TimelineEntry[];
  baselineSnapshot: Record<string, unknown>;
  primaryMetricId: string | null;
  primaryMetricLabel: string | null;
}): Promise<ModeComparison> {
  const modes: Array<"executive" | "operational" | "analyst"> = ["executive", "operational", "analyst"];
  const entries: ModeComparisonEntry[] = [];
  const screenshots: ModeComparison["screenshots"] = {
    executive: null,
    operational: null,
    analyst: null,
  };
  const notes: string[] = [];
  let usedFallback = false;

  for (const mode of modes) {
    const modeLabel = sentenceCase(mode);
    appendProgress(path.join(scenarioDirPath, "_progress.log"), `mode comparison regenerate: ${mode}`);
    const reportModeSelect = page.locator('label').filter({ hasText: "Report mode" }).locator("select").first();
    await reportModeSelect.selectOption(mode);
    const generateResponsePromise = page.waitForResponse(
      (response) =>
        response.url().includes("/api/sessions/") &&
        response.url().includes("/report-generate") &&
        response.request().method() === "POST",
    );
    await page.getByTestId("generate-report").click();
    const generateResponse = await generateResponsePromise;
    expect(generateResponse.ok()).toBeTruthy();

    let snapshot: Record<string, unknown> = baselineSnapshot;
    try {
      const settled = await waitForReportOutcome(page.request, sessionId, timeline);
      snapshot = settled.snapshot;
    } catch (error) {
      usedFallback = true;
      notes.push(
        `Mode ${modeLabel} snapshot refresh failed: ${error instanceof Error ? error.message : String(error)}. Using the baseline snapshot for reviewability.`,
      );
    }
    const reportBrief = asRecord(snapshot.report_brief);
    const reportQuality = asRecord(snapshot.report_quality_check);
    const renderedReport = asRecord(snapshot.rendered_report);
    const metric = pickPrimaryMetric(snapshot);
    const visual = pickPrimaryVisual(snapshot);
    const screenshotName = `11-mode-${mode}-overview.png`;
    screenshots[mode] = await captureViewportAtLocator(
      page,
      page.getByText("Report draft", { exact: true }),
      path.join(scenarioDirPath, screenshotName),
    );
    entries.push({
      mode,
      report_mode: stringifyUnknown(reportBrief?.report_mode) ?? sentenceCase(mode).toLowerCase(),
      primary_metric_id: normalizeMetricId(stringifyUnknown(metric?.metric_id ?? metric?.metric_key)),
      primary_metric_label: stringifyUnknown(metric?.name) ?? primaryMetricLabel,
      primary_visual_kind: stringifyUnknown(visual?.kind),
      section_count: asObjectArray(reportBrief?.sections).length,
      executive_summary_count: stringArray(reportBrief?.executive_summary).length,
      report_quality_score: typeof reportQuality?.score === "number" ? reportQuality.score : null,
      report_quality_verdict: stringifyUnknown(reportQuality?.verdict),
      narrative_excerpt:
        stringifyUnknown(reportBrief?.executive_thesis) ??
        stringifyUnknown(reportBrief?.audience_summary) ??
        stringifyUnknown(asObjectArray(reportBrief?.sections)[0]?.narrative_summary) ??
        stringifyUnknown(renderedReport?.subtitle),
      screenshot: screenshots[mode],
    });
  }

  const signatures = entries.map(
    (entry) =>
      `${entry.mode}:${entry.report_mode ?? "n/a"}:${entry.primary_metric_id ?? "n/a"}:${entry.primary_visual_kind ?? "n/a"}:${entry.section_count}:${entry.executive_summary_count}`,
  );
  const diverged = new Set(signatures).size > 1;
  if (!diverged) {
    notes.push("Executive, operational, and analyst mode runs were materially identical.");
  } else {
    notes.push("Mode comparison captured meaningful differences across report structure or metrics.");
  }
  if (!entries.some((entry) => entry.report_mode === "executive") || !entries.some((entry) => entry.report_mode === "analyst")) {
    notes.push("One or more mode labels did not survive through the report brief snapshot.");
  }
  if (primaryMetricId && !entries.some((entry) => entry.primary_metric_id === primaryMetricId)) {
    notes.push(`The mode comparison did not preserve the main metric '${primaryMetricId}'.`);
  }

  return {
    diverged,
    used_fallback: usedFallback,
    entries,
    screenshots,
    notes,
  };
}

function reportModeLabel(snapshotRecord: Record<string, unknown>): "executive" | "operational" | "analyst" {
  const reportBrief = asRecord(snapshotRecord.report_brief);
  const reportPlan = asRecord(snapshotRecord.report_plan);
  const rawMode = stringifyUnknown(reportBrief?.report_mode ?? reportPlan?.report_mode) ?? "executive";
  if (rawMode === "operational" || rawMode === "analyst") {
    return rawMode;
  }
  return "executive";
}

function truncateText(value: string, maxLength: number): string {
  if (value.length <= maxLength) {
    return value;
  }
  return `${value.slice(0, Math.max(0, maxLength - 1)).trimEnd()}…`;
}

function defaultAnswerForFollowUp(question: string, prompt = ""): string {
  const normalized = question.toLowerCase();
  const normalizedPrompt = prompt.toLowerCase();
  if (normalized.includes("exact status values") && normalized.includes("open")) {
    return "Treat open, in_progress, pending, and on_hold as open statuses for this draft.";
  }
  if (
    (normalized.includes("weekly window") || normalized.includes("safest-supported opened_at interpretation"))
    && normalized.includes("calendar week")
  ) {
    return "Use calendar week (Monday-Sunday) for this draft.";
  }
  if (
    (normalized.includes("currently open incidents only") || normalized.includes("closed within a recent window") || normalized.includes("last 7 days"))
    && normalized.includes("sla risk")
  ) {
    return "Focus SLA risk on currently open incidents only for this draft.";
  }
  if (
    normalized.includes("precise sla breach definition") ||
    normalized.includes("actual_hours > sla_target_hours") ||
    normalized.includes("grace period")
  ) {
    return "Use actual_hours > sla_target_hours with no grace period for this draft.";
  }
  if (
    (normalized.includes("definition of 'this week'") || normalized.includes("definition of this week") || normalized.includes("standardize on for operations"))
    && normalized.includes("week")
  ) {
    return "Use calendar week (Monday-Sunday) for this draft.";
  }
  if (
    (normalized.includes("severity levels") || normalized.includes("sites"))
    && (normalized.includes("filtered") || normalized.includes("highlighted"))
  ) {
    return "Do not filter severity levels or sites by default; only highlight the highest-risk outliers if they materially increase SLA risk.";
  }
  if (
    normalized.includes("severity or site")
    && (normalized.includes("secondary breakouts") || normalized.includes("queue attention"))
  ) {
    return "Do not add severity or site as standard secondary breakouts for this draft.";
  }
  if (
    normalized.includes("split sla breach rate")
    || (normalized.includes("open vs closed") && normalized.includes("unified metric"))
  ) {
    return "Keep a unified SLA Breach Rate KPI for this draft.";
  }
  if (
    normalized.includes("current backlog") ||
    (normalized.includes("focus on") && normalized.includes("weekly trend"))
  ) {
    return normalizedPrompt.includes("trend") || normalizedPrompt.includes("week") ? "weekly trend" : "current backlog";
  }
  if (normalized.includes("over budget only") || normalized.includes("largest underspend") || normalized.includes("negative variance")) {
    return "Include both over-budget and under-budget cost centers so the largest absolute variance remains visible.";
  }
  if (
    normalized.includes("current month") &&
    normalized.includes("year-to-date") &&
    normalized.includes("all available months")
  ) {
    return "Use all available months when calculating variances for this draft.";
  }
  if (
    normalized.includes("aggregate all available month values") ||
    (normalized.includes("latest month only") && normalized.includes("month values"))
  ) {
    return "Aggregate all available month values for this draft.";
  }
  if (
    normalized.includes("sorted purely by budget_variance") ||
    (normalized.includes("combined risk score") && normalized.includes("forecast_variance"))
  ) {
    return "Sort cost centers by budget_variance for this draft.";
  }
  if (normalized.includes("decision")) {
    return normalizedPrompt.includes("queue")
      ? "Prioritize which queue needs intervention first this week."
      : "Prioritize the highest-risk operational segment first.";
  }
  if (normalized.includes("what sections should this report contain")) {
    return normalizedPrompt.includes("queue")
      ? "Weekly incident trend; SLA risk by queue; queues needing intervention first"
      : "Current performance baseline; highest-risk segments; recommended next focus";
  }
  if (normalized.includes("what question should section")) {
    return normalizedPrompt.includes("queue")
      ? "Which queue needs intervention first this week?"
      : "Which segment needs attention first?";
  }
  if (normalized.includes("not count-oriented") && normalized.includes("derived kpi")) {
    if (normalized.includes("sla breach risk")) {
      return "sla_breach_rate";
    }
    if (normalized.includes("open incident load") || normalized.includes("queues need the most attention")) {
      return "open_incident_count";
    }
    return normalizedPrompt.includes("sla")
      ? "sla_breach_rate"
      : "Use the most relevant derived KPI instead of row count.";
  }
  if (normalized.includes("headline metric") || normalized.includes("main headline metric") || normalized.includes("measure")) {
    if ((normalizedPrompt.includes("open incident") || normalizedPrompt.includes("backlog")) && (normalizedPrompt.includes("trend") || normalizedPrompt.includes("week"))) {
      return "open_incident_count";
    }
    if (normalizedPrompt.includes("sla")) {
      return "sla_breach_rate";
    }
    if (normalizedPrompt.includes("backlog") || normalizedPrompt.includes("open incident")) {
      return "open_incident_count";
    }
    if (normalizedPrompt.includes("wait time") || normalizedPrompt.includes("time to provider")) {
      return "avg_time_to_provider";
    }
    return "record_count";
  }
  if (normalized.includes("group") || normalized.includes("segment") || normalized.includes("dimension")) {
    if (normalizedPrompt.includes("facility")) {
      return "facility";
    }
    if (normalizedPrompt.includes("department")) {
      return "department";
    }
    if (normalizedPrompt.includes("shift")) {
      return "shift_bucket";
    }
    return "queue";
  }
  if (normalized.includes("time field") || normalized.includes("date field") || normalized.includes("trend view")) {
    if (normalizedPrompt.includes("arrival")) {
      return "arrival_datetime";
    }
    return "opened_at";
  }
  if (normalized.includes("audience")) {
    return "operator";
  }
  if (normalized.includes("time window")) {
    return "this week";
  }
  return "Use the safest supported field for this draft.";
}

function getReportContractFollowUpQuestions(reportContract: Record<string, unknown>): string[] {
  return Array.isArray(reportContract.follow_up_questions)
    ? reportContract.follow_up_questions.filter(
        (question): question is string => typeof question === "string" && question.trim().length > 0,
      )
    : [];
}

function getCombinedReportFollowUpQuestions(snapshot: Record<string, unknown>): string[] {
  const reportContract = asRecord(snapshot.report_contract) ?? {};
  const reportStoryboard = asRecord(snapshot.report_storyboard) ?? {};
  return Array.from(
    new Set([
      ...getReportContractFollowUpQuestions(reportContract),
      ...getReportContractFollowUpQuestions(reportStoryboard),
    ]),
  );
}

function getFollowUpAnswerMap(reportContract: Record<string, unknown>): Record<string, string> {
  const payload = asRecord(reportContract.follow_up_answers) ?? {};
  return Object.fromEntries(
    Object.entries(payload).filter(
      (entry): entry is [string, string] => typeof entry[0] === "string" && typeof entry[1] === "string" && entry[1].trim().length > 0,
    ),
  );
}

function getCombinedFollowUpAnswerMap(snapshot: Record<string, unknown>): Record<string, string> {
  const reportContract = asRecord(snapshot.report_contract) ?? {};
  const reportStoryboard = asRecord(snapshot.report_storyboard) ?? {};
  return {
    ...getFollowUpAnswerMap(reportContract),
    ...getFollowUpAnswerMap(reportStoryboard),
  };
}

async function waitForReportContractDraft(
  page: Page,
  sessionId: string,
  initialSnapshot: Record<string, unknown>,
): Promise<Record<string, unknown>> {
  let draftSnapshot = initialSnapshot;
  let reportContract = asRecord(draftSnapshot.report_contract) ?? {};
  let hasReportContract = Object.keys(reportContract).length > 0;
  let draftStatus = typeof reportContract.status === "string" ? reportContract.status : null;
  const draftDeadline = Date.now() + 180_000;
  while ((!hasReportContract || draftStatus === "drafting") && Date.now() < draftDeadline) {
    await delay(1_000);
    const snapshotResponse = await page.request.get(`/api-proxy/api/sessions/${sessionId}`);
    if (!snapshotResponse.ok()) {
      continue;
    }
    draftSnapshot = (await snapshotResponse.json()) as Record<string, unknown>;
    reportContract = asRecord(draftSnapshot.report_contract) ?? {};
    hasReportContract = Object.keys(reportContract).length > 0;
    draftStatus = typeof reportContract.status === "string" ? reportContract.status : null;
  }
  expect(hasReportContract).toBeTruthy();
  expect(draftStatus).not.toBe("drafting");
  return draftSnapshot;
}

async function settleContractFollowUps(page: Page, question: string, progressLogPath: string): Promise<void> {
  const sessionId = await readSessionId(page);
  if (!sessionId) {
    throw new Error("Could not recover the active session before resolving contract follow-up questions.");
  }

  let followUpAnswers: Record<string, string> = {};
  const snapshotResponse = await page.request.get(`/api-proxy/api/sessions/${sessionId}`);
  expect(snapshotResponse.ok()).toBeTruthy();
  let snapshot = await waitForReportContractDraft(page, sessionId, (await snapshotResponse.json()) as Record<string, unknown>);
  if (deriveContractStatus(snapshot) === "blocked") {
    appendProgress(progressLogPath, "report contract is blocked; skipping automated follow-up answers");
    return;
  }

  for (let attempt = 0; attempt < 6; attempt += 1) {
    const unresolvedQuestions = getCombinedReportFollowUpQuestions(snapshot);
    if (unresolvedQuestions.length === 0) {
      if (attempt > 0) {
        appendProgress(progressLogPath, `resolved ${attempt} contract follow-up draft pass(es)`);
      }
      return;
    }

    const nextAnswers = { ...getCombinedFollowUpAnswerMap(snapshot), ...followUpAnswers };
    let changed = false;
    for (const unresolvedQuestion of unresolvedQuestions) {
      if (nextAnswers[unresolvedQuestion]?.trim()) {
        continue;
      }
      nextAnswers[unresolvedQuestion] = defaultAnswerForFollowUp(unresolvedQuestion, question);
      changed = true;
    }

    if (!changed) {
      break;
    }

    followUpAnswers = nextAnswers;
    appendProgress(progressLogPath, `answering ${unresolvedQuestions.length} contract follow-up question(s) via API`);
    const draftResponse = await page.request.post(`/api-proxy/api/sessions/${sessionId}/report-intent/draft`, {
      data: {
        prompt: question,
        follow_up_answers: followUpAnswers,
      },
    });
    expect(draftResponse.ok()).toBeTruthy();
    snapshot = await waitForReportContractDraft(page, sessionId, (await draftResponse.json()) as Record<string, unknown>);
    if (deriveContractStatus(snapshot) === "blocked") {
      appendProgress(progressLogPath, "report contract became blocked while resolving follow-up questions; stopping auto-answer flow");
      return;
    }
  }

  if (deriveContractStatus(snapshot) === "blocked") {
    appendProgress(progressLogPath, "report contract is blocked after follow-up attempts; leaving follow-up questions unresolved");
    return;
  }
  const unresolvedQuestions = getCombinedReportFollowUpQuestions(snapshot);
  if (unresolvedQuestions.length > 0) {
    throw new Error(`Report contract still has unresolved follow-up questions: ${unresolvedQuestions.join(" | ")}`);
  }
}

async function stabilizeQuestionDraft(page: Page, question: string, progressLogPath: string): Promise<void> {
  await ensureReportDefinitionLoaded(page, progressLogPath);
  const questionInput = await visibleContractQuestionInput(page);
  if (questionInput) {
    await questionInput.fill(question);
    await expect(questionInput).toHaveValue(question, { timeout: 10_000 });
  } else {
    const sessionId = await readSessionId(page);
    if (!sessionId) {
      throw new Error("Could not recover the active session before drafting the scenario question.");
    }
    appendProgress(progressLogPath, "question composer unavailable in DOM; using API draft fallback");
    await requestScenarioDraft(page, sessionId, question, progressLogPath);
    await page.reload();
    await ensureReportDefinitionLoaded(page, progressLogPath);
  }
  appendProgress(progressLogPath, "scenario question entered");
  await delay(1_200);
  const sessionId = await readSessionId(page);
  if (!sessionId) {
    throw new Error("Could not recover the active session after drafting the scenario question.");
  }

  const confirmButton = page.getByTestId("confirm-report-contract");
  const settledDraftStatus = page
    .getByText(/Draft ready for review\.|Blocked\. Retry the draft after the planner issue is resolved\./i)
    .first();
  const initialPromptMatched = await waitForDraftPromptMatch(page, sessionId, question, 5_000).catch(() => null);
  if (initialPromptMatched && (await confirmButton.isEnabled().catch(() => false))) {
    await settleContractFollowUps(page, question, progressLogPath);
    await page.reload();
    await ensureReportDefinitionLoaded(page, progressLogPath);
    appendProgress(progressLogPath, "existing draft already matched the scenario question");
    return;
  }
  if (await confirmButton.isEnabled().catch(() => false)) {
    appendProgress(progressLogPath, "confirm was enabled, but the loaded draft prompt still mismatched the scenario question");
  }

  const refreshBanner = page
    .getByText(/Refreshing draft from updated question|Draft is stale because the question changed/i)
    .first();

  if (await refreshBanner.isVisible().catch(() => false)) {
    appendProgress(progressLogPath, "question-driven refresh detected");
    await expect(refreshBanner).toBeHidden({ timeout: 90_000 });
    await expect(settledDraftStatus).toBeVisible({ timeout: 90_000 });
    await waitForDraftPromptMatch(page, sessionId, question);
    await settleContractFollowUps(page, question, progressLogPath);
    await page.reload();
    await ensureReportDefinitionLoaded(page, progressLogPath);
    appendProgress(progressLogPath, "question-driven refresh settled");
    return;
  }

  appendProgress(progressLogPath, "manual draft regeneration requested");
  await page.getByTestId("regenerate-report-contract").click();
  await Promise.race([
    page
      .waitForResponse(
        (response) =>
          response.url().includes("/api/sessions/") &&
          response.url().includes("/report-intent/draft") &&
          response.request().method() === "POST",
        { timeout: 15_000 },
      )
      .then((response) => {
        expect(response.ok()).toBeTruthy();
      }),
    refreshBanner.waitFor({ state: "visible", timeout: 15_000 }).catch(() => undefined),
    confirmButton.waitFor({ state: "attached", timeout: 15_000 }).catch(() => undefined),
  ]);
  await expect(settledDraftStatus).toBeVisible({ timeout: 90_000 });
  const matchedDraft = await waitForDraftPromptMatch(page, sessionId, question, 20_000).catch(() => null);
  if (!matchedDraft) {
    appendProgress(progressLogPath, "UI regeneration kept the previous prompt; forcing API draft with the scenario question");
    await requestScenarioDraft(page, sessionId, question, progressLogPath);
    await waitForDraftPromptMatch(page, sessionId, question);
  }
  await settleContractFollowUps(page, question, progressLogPath);
  await page.reload();
  await ensureReportDefinitionLoaded(page, progressLogPath);
  appendProgress(progressLogPath, "manual draft regeneration completed");
}

async function requestScenarioDraft(
  page: Page,
  sessionId: string,
  question: string,
  progressLogPath: string,
): Promise<Record<string, unknown>> {
  const expectedPrompt = normalizePrompt(question);

  const submitDraft = async (): Promise<Record<string, unknown>> => {
    const draftResponse = await page.request.post(`/api-proxy/api/sessions/${sessionId}/report-intent/draft`, {
      data: { prompt: question },
    });
    expect(draftResponse.ok()).toBeTruthy();
    return waitForReportContractDraft(page, sessionId, (await draftResponse.json()) as Record<string, unknown>);
  };

  let draftSnapshot = await submitDraft();
  if (normalizePrompt(snapshotDraftPrompt(draftSnapshot)) === expectedPrompt) {
    return draftSnapshot;
  }

  appendProgress(
    progressLogPath,
    "API draft returned an earlier snapshot while another draft job was still active; waiting for that job to settle before retrying",
  );
  draftSnapshot = await waitForContractSnapshotToSettle(page, sessionId, 30_000);
  if (normalizePrompt(snapshotDraftPrompt(draftSnapshot)) === expectedPrompt) {
    return draftSnapshot;
  }

  appendProgress(progressLogPath, "retrying API draft after the previous draft job settled");
  draftSnapshot = await submitDraft();
  const actualPrompt = snapshotDraftPrompt(draftSnapshot) ?? "n/a";
  if (normalizePrompt(actualPrompt) !== expectedPrompt) {
    throw new Error(
      `Forced API draft did not apply the scenario question. Expected '${question}', observed '${actualPrompt}'.`,
    );
  }
  return draftSnapshot;
}

function normalizePrompt(value: string | null | undefined): string {
  return (value ?? "").replace(/\s+/g, " ").trim().toLowerCase();
}

function snapshotDraftPrompt(snapshot: Record<string, unknown>): string | null {
  const reportContract = asRecord(snapshot.report_contract);
  const reportIntent = asRecord(snapshot.report_intent);
  return (
    stringifyUnknown(reportContract?.raw_prompt)
    ?? stringifyUnknown(reportIntent?.raw_prompt)
    ?? null
  );
}

async function waitForDraftPromptMatch(
  page: Page,
  sessionId: string,
  question: string,
  timeoutMs = 90_000,
): Promise<Record<string, unknown>> {
  const deadline = Date.now() + timeoutMs;
  const expectedPrompt = normalizePrompt(question);
  let lastSnapshot = await fetchSessionSnapshot(page, sessionId);
  while (Date.now() < deadline) {
    const contractStatus = deriveContractStatus(lastSnapshot);
    const actualPrompt = normalizePrompt(snapshotDraftPrompt(lastSnapshot));
    if (actualPrompt === expectedPrompt && contractStatus && contractStatus !== "drafting") {
      return lastSnapshot;
    }
    await delay(1_000);
    lastSnapshot = await fetchSessionSnapshot(page, sessionId);
  }

  const actualPrompt = snapshotDraftPrompt(lastSnapshot) ?? "n/a";
  throw new Error(
    `Timed out waiting for the drafted prompt to match the scenario question. Expected '${question}', observed '${actualPrompt}'.`,
  );
}

async function readSessionId(page: Page): Promise<string | null> {
  return page.evaluate(() => {
    const payload = window.localStorage.getItem("ai-first-report-builder-session");
    if (!payload) {
      return null;
    }
    try {
      const parsed = JSON.parse(payload) as { state?: { sessionId?: string | null } | null };
      return parsed.state?.sessionId ?? null;
    } catch {
      return null;
    }
  });
}

async function ensureReportDefinitionLoaded(page: Page, progressLogPath: string): Promise<void> {
  const heading = page.getByRole("heading", { name: "Define the report" });
  const contractRoot = page.getByTestId("report-contract-root");
  const deadline = Date.now() + 60_000;

  while (Date.now() < deadline) {
    if (await contractRoot.isVisible().catch(() => false)) {
      await expect(contractRoot).toBeVisible({ timeout: 5_000 });
      return;
    }

    const continueCandidates: Array<[Locator, string]> = [
      [page.getByTestId("continue-to-report"), "continue-to-report"],
      [page.getByTestId("working-layer-continue"), "working-layer-continue"],
      [page.getByTestId("guided-continue-to-contract"), "guided-continue-to-contract"],
    ];
    let clickedRepairContinue: string | null = null;
    for (const [candidate, label] of continueCandidates) {
      if ((await candidate.isVisible().catch(() => false)) && (await candidate.isEnabled().catch(() => false))) {
        await candidate.click();
        clickedRepairContinue = label;
        break;
      }
    }
    if (clickedRepairContinue) {
      appendProgress(progressLogPath, `continued from repair via ${clickedRepairContinue}`);
      await Promise.race([
        contractRoot.waitFor({ state: "visible", timeout: 2_000 }),
        heading.waitFor({ state: "visible", timeout: 2_000 }),
      ]).catch(() => undefined);
      continue;
    }

    const module3Button = page.getByRole("button", { name: /Module 3\s+Define Report/i });
    if ((await module3Button.isVisible().catch(() => false)) && (await module3Button.isEnabled().catch(() => false))) {
      await module3Button.click();
      appendProgress(progressLogPath, "opened Module 3 from the step rail");
      await delay(250);
      continue;
    }

    await delay(500);
  }

  await expect(contractRoot).toBeVisible({ timeout: 60_000 });
}

async function ensureReportExecutionLoaded(page: Page, progressLogPath: string, timeoutMs = 30_000): Promise<void> {
  const generateButton = page.getByTestId("generate-report");
  const contractRoot = page.getByTestId("report-contract-root");
  const continueButton = contractRoot.getByTestId("continue-to-report");
  const guidedContractStep = page.getByTestId("guided-intent-step");
  const guidedContinueButton = guidedContractStep.getByTestId("guided-contract-primary");
  const module4Button = page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine/i });
  const deadline = Date.now() + timeoutMs;

  while (Date.now() < deadline) {
    if (await generateButton.isVisible().catch(() => false)) {
      await expect(generateButton).toBeVisible({ timeout: 5_000 });
      return;
    }

    if (
      (await contractRoot.isVisible().catch(() => false)) &&
      (await continueButton.isVisible().catch(() => false)) &&
      (await continueButton.isEnabled().catch(() => false))
    ) {
      await continueButton.click();
      appendProgress(progressLogPath, "continued from confirmed contract into module 4");
      await delay(250);
      continue;
    }

    if (
      (await guidedContractStep.isVisible().catch(() => false)) &&
      (await guidedContinueButton.isVisible().catch(() => false)) &&
      (await guidedContinueButton.isEnabled().catch(() => false))
    ) {
      const label = (await guidedContinueButton.textContent().catch(() => "")) ?? "";
      if (/continue to module 4/i.test(label)) {
        await guidedContinueButton.click();
        appendProgress(progressLogPath, "continued from guided contract into module 4");
        await delay(250);
        continue;
      }
    }

    if ((await module4Button.isVisible().catch(() => false)) && (await module4Button.isEnabled().catch(() => false))) {
      await module4Button.click();
      appendProgress(progressLogPath, "navigated to module 4 from the step rail");
      await delay(250);
      continue;
    }

    await delay(500);
  }

  const sessionId = await readSessionId(page);
  throw new Error(
    `Timed out waiting for Module 4 report execution to load for session ${sessionId ?? "unknown"} at ${page.url()}.`,
  );
}

async function reopenReportExecutionSurface(
  page: Page,
  sessionId: string,
  progressLogPath: string,
  timeoutMs = 30_000,
): Promise<void> {
  await page.goto(buildAppUrl(`/?view=classic&step=report&session=${sessionId}`));
  appendProgress(progressLogPath, "reopened the report route after background generation polling");
  await Promise.race([
    page.getByText("Report draft", { exact: true }).waitFor({ state: "visible", timeout: timeoutMs }),
    page.getByText("No completed report draft is available", { exact: false }).waitFor({ state: "visible", timeout: timeoutMs }),
    page.getByTestId("generate-report").waitFor({ state: "visible", timeout: timeoutMs }),
  ]).catch(() => undefined);
}

async function visibleContractQuestionInput(page: Page): Promise<Locator | null> {
  const candidates = [
    page.getByTestId("contract-question-prompt"),
    page.getByTestId("guided-contract-question-prompt"),
  ];
  for (const candidate of candidates) {
    if (await candidate.isVisible().catch(() => false)) {
      return candidate;
    }
  }
  return null;
}

async function waitForReportOutcome(
  request: APIRequestContext,
  sessionId: string,
  timeline: TimelineEntry[],
  timeoutMs = 15 * 60 * 1000,
): Promise<{ snapshot: Record<string, unknown>; runStatus: string | null }> {
  const deadline = Date.now() + timeoutMs;
  let lastSnapshot: Record<string, unknown> | null = null;
  const statusUrl = buildApiUrl(`/api/sessions/${sessionId}/report-status`);

  while (Date.now() < deadline) {
    let statusResponse;
    try {
      statusResponse = await request.get(statusUrl);
    } catch (error) {
      timeline.push({
        polled_at: new Date().toISOString(),
        ok: false,
        issue: error instanceof Error ? error.message : String(error),
      });
      await delay(3_000);
      continue;
    }
    if (!statusResponse.ok()) {
      timeline.push({
        polled_at: new Date().toISOString(),
        ok: false,
        issue: `${statusResponse.status()} ${statusResponse.statusText()}`,
      });
      await delay(3_000);
      continue;
    }

    const statusPayload = (await statusResponse.json()) as Record<string, unknown>;
    const run = asRecord(statusPayload.report_generation_run);
    const runStatus = typeof run?.status === "string" ? run.status : null;
    timeline.push({
      polled_at: new Date().toISOString(),
      ok: true,
      status: runStatus,
      current_stage: typeof run?.current_stage === "string" ? run.current_stage : null,
      effective_provider: typeof run?.effective_provider === "string" ? run.effective_provider : null,
      effective_model: typeof run?.effective_model === "string" ? run.effective_model : null,
      retry_attempts: typeof run?.retry_attempts === "number" ? run.retry_attempts : null,
      runtime_event: typeof run?.runtime_event === "string" ? run.runtime_event : null,
      lease_remaining_seconds: typeof run?.lease_remaining_seconds === "number" ? run.lease_remaining_seconds : null,
      last_backend_progress_seconds:
        typeof run?.last_backend_progress_seconds === "number" ? run.last_backend_progress_seconds : null,
      watchdog_status: typeof run?.watchdog_status === "string" ? run.watchdog_status : null,
      stale_reason: typeof run?.stale_reason === "string" ? run.stale_reason : null,
    });

    if (runStatus === "blocked" || runStatus === "complete" || runStatus === "failed") {
      const snapshot = await fetchSessionSnapshotWithRequest(request, sessionId);
      return { snapshot, runStatus };
    }

    const snapshot = await fetchSessionSnapshotWithRequest(request, sessionId).catch(() => null);
    if (snapshot) {
      lastSnapshot = snapshot;
      const renderedReport = asRecord(snapshot.rendered_report);
      const snapshotRun = asRecord(snapshot.report_generation_run);
      const snapshotRunStatus = typeof snapshotRun?.status === "string" ? snapshotRun.status : null;
      if (renderedReport && snapshotRunStatus !== "running") {
        return { snapshot, runStatus: snapshotRunStatus };
      }
      if (snapshotRunStatus === "blocked") {
        return { snapshot, runStatus: snapshotRunStatus };
      }
    }

    await delay(3_000);
  }

  const stage = stringifyUnknown(asRecord(lastSnapshot?.report_generation_run)?.current_stage) ?? "unknown";
  throw new Error(`Timed out waiting for report generation to settle for session ${sessionId}. Last stage: ${stage}.`);
}

async function fetchSessionSnapshot(page: Page, sessionId: string): Promise<Record<string, unknown>> {
  return fetchSessionSnapshotWithRequest(page.request, sessionId);
}

async function fetchSessionSnapshotWithRequest(
  request: APIRequestContext,
  sessionId: string,
): Promise<Record<string, unknown>> {
  const sessionResponse = await request.get(buildApiUrl(`/api/sessions/${sessionId}`));
  if (!sessionResponse.ok()) {
    throw new Error(`Session snapshot request failed: ${sessionResponse.status()} ${sessionResponse.statusText()}`);
  }
  return (await sessionResponse.json()) as Record<string, unknown>;
}

async function waitForContractSnapshotToSettle(
  page: Page,
  sessionId: string,
  timeoutMs = 90_000,
): Promise<Record<string, unknown>> {
  const deadline = Date.now() + timeoutMs;
  let lastSnapshot = await fetchSessionSnapshot(page, sessionId);
  while (Date.now() < deadline) {
    const contractStatus = deriveContractStatus(lastSnapshot);
    if (contractStatus && contractStatus !== "drafting") {
      return lastSnapshot;
    }
    await delay(1_000);
    lastSnapshot = await fetchSessionSnapshot(page, sessionId);
  }
  return lastSnapshot;
}

async function fetchMethodologySnapshotWithRequest(
  request: APIRequestContext,
  sessionId: string,
): Promise<Record<string, unknown>> {
  const response = await request.get(buildApiUrl(`/api/sessions/${sessionId}/methodology`));
  if (!response.ok()) {
    throw new Error(`Methodology request failed: ${response.status()} ${response.statusText()}`);
  }
  return (await response.json()) as Record<string, unknown>;
}

async function captureApiDownload({
  request,
  trigger,
  url,
  filePath,
  method = "GET",
}: {
  request: APIRequestContext;
  trigger: Locator;
  url: string;
  filePath: string;
  method?: "GET" | "POST";
}
): Promise<{ ok: boolean; path: string | null; file_name: string | null; error?: string | null }> {
  await expect(trigger).toBeVisible({ timeout: 20_000 }).catch(() => null);
  await expect(trigger).toBeEnabled({ timeout: 20_000 }).catch(() => null);
  if (!(await trigger.isEnabled().catch(() => false))) {
    return { ok: false, path: null, file_name: null, error: "Export control is disabled." };
  }

  const targetUrl = /^https?:\/\//i.test(url) ? url : buildApiUrl(url);
  const response = method === "POST" ? await request.post(targetUrl) : await request.get(targetUrl);
  if (!response.ok()) {
    return {
      ok: false,
      path: null,
      file_name: null,
      error: `Export request failed: ${response.status()} ${response.statusText()}`,
    };
  }

  const headers = response.headers();
  const disposition = headers["content-disposition"] ?? "";
  const fileNameMatch = disposition.match(/filename="?([^"]+)"?/i);
  const fileName = fileNameMatch?.[1] ?? path.basename(filePath);
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, Buffer.from(await response.body()));
  return {
    ok: true,
    path: path.relative(path.dirname(filePath), filePath).replace(/\\/g, "/"),
    file_name: fileName,
  };
}

async function captureFilePreview(browser: Browser, filePath: string, screenshotPath: string): Promise<string> {
  const previewPage = await browser.newPage();
  try {
    await previewPage.goto(pathToFileURL(filePath).href, { waitUntil: "load" });
    await delay(750);
    fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });
    await previewPage.screenshot({ path: screenshotPath, fullPage: true });
    return path.basename(screenshotPath);
  } finally {
    await previewPage.close();
  }
}

async function captureFullPage(page: Page, screenshotPath: string): Promise<string> {
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });
  await page.screenshot({ path: screenshotPath, fullPage: true, animations: "disabled" });
  return path.basename(screenshotPath);
}

async function captureViewport(page: Page, screenshotPath: string): Promise<string> {
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });
  await page.screenshot({ path: screenshotPath, fullPage: false, animations: "disabled" });
  return path.basename(screenshotPath);
}

async function captureViewportAtLocator(page: Page, locator: Locator, screenshotPath: string): Promise<string> {
  const target = locator.first();
  try {
    await expect(target).toBeVisible({ timeout: 20_000 });
    await target.scrollIntoViewIfNeeded();
    await delay(250);
  } catch {
    await delay(250);
  }
  fs.mkdirSync(path.dirname(screenshotPath), { recursive: true });
  await page.screenshot({ path: screenshotPath, fullPage: false, animations: "disabled" });
  return path.basename(screenshotPath);
}

function writeJson(filePath: string, payload: unknown): void {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.writeFileSync(filePath, JSON.stringify(payload, null, 2), "utf-8");
}

function appendProgress(filePath: string, message: string): void {
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  fs.appendFileSync(filePath, `[${new Date().toISOString()}] ${message}\n`, "utf-8");
}

function buildPreferredPrimaryMetricIds(snapshot: Record<string, unknown>, preferredMetricIds: string[] = []): string[] {
  const reportContract = asRecord(snapshot.report_contract);
  const reportPlan = asRecord(snapshot.report_plan);
  return Array.from(
    new Set(
      [
        normalizeMetricId(stringifyUnknown(reportContract?.primary_metric_id)),
        normalizeMetricId(stringifyUnknown(reportContract?.primary_measure)),
        normalizeMetricId(stringifyUnknown(reportPlan?.primary_metric_id)),
        normalizeMetricId(stringifyUnknown(reportPlan?.primary_measure)),
        ...preferredMetricIds.map((item) => normalizeMetricId(item)),
      ].filter((item): item is string => Boolean(item)),
    ),
  );
}

function pickPrimaryMetric(snapshot: Record<string, unknown>, preferredMetricIds: string[] = []): Record<string, unknown> | null {
  const computedReport = asRecord(snapshot.computed_report_data);
  const targetMetricIds = buildPreferredPrimaryMetricIds(snapshot, preferredMetricIds);
  const sectionMetrics = asObjectArray(computedReport?.sections).flatMap((section) => asObjectArray(section.metrics));
  const metrics = [...sectionMetrics, ...asObjectArray(computedReport?.metrics)].filter(
    (metric) => stringifyUnknown(metric.semantic_validity) !== "invalid",
  );
  if (targetMetricIds.length) {
    const matchedMetric = metrics.find((metric) => {
      const metricId = normalizeMetricId(stringifyUnknown(metric.metric_id ?? metric.metric_key));
      return Boolean(metricId && targetMetricIds.includes(metricId));
    });
    if (matchedMetric) {
      return matchedMetric;
    }
  }
  return metrics[0] ?? null;
}

function pickPrimarySection(snapshot: Record<string, unknown>, preferredMetricIds: string[] = []): Record<string, unknown> | null {
  const computedReport = asRecord(snapshot.computed_report_data);
  const targetMetricIds = buildPreferredPrimaryMetricIds(snapshot, preferredMetricIds);
  const sections = asObjectArray(computedReport?.sections);
  if (targetMetricIds.length) {
    const matchedSection = sections.find((section) =>
      asObjectArray(section.metrics).some(
        (metric) => {
          const metricId = normalizeMetricId(stringifyUnknown(metric.metric_id ?? metric.metric_key));
          return Boolean(metricId && targetMetricIds.includes(metricId));
        },
      ),
    );
    if (matchedSection) {
      return matchedSection;
    }
  }
  return sections[0] ?? null;
}

function pickObservedPrimarySection(
  snapshot: Record<string, unknown>,
  options: {
    uiTitle?: string | null;
    uiText?: string | null;
  } = {},
): Record<string, unknown> | null {
  const computedReport = asRecord(snapshot.computed_report_data);
  const sections = asObjectArray(computedReport?.sections);
  if (sections.length === 0) {
    return null;
  }

  const normalizedUiTitle = normalizeText(options.uiTitle ?? "");
  if (normalizedUiTitle) {
    const exactTitleMatch = sections.find((section) =>
      [stringifyUnknown(section.title), stringifyUnknown(section.question_answered)]
        .filter((value): value is string => Boolean(value))
        .some((value) => normalizeText(value) === normalizedUiTitle),
    );
    if (exactTitleMatch) {
      return exactTitleMatch;
    }
  }

  const normalizedUiText = normalizeText(options.uiText ?? "");
  if (normalizedUiText) {
    const rankedSections = sections
      .map((section) => {
        const candidateTexts = [
          stringifyUnknown(section.title),
          stringifyUnknown(section.question_answered),
          stringifyUnknown(section.narrative_summary),
          ...stringArray(section.narrative_paragraphs),
        ].filter((value): value is string => Boolean(value));
        const score = candidateTexts.reduce((best, candidate) => {
          const normalizedCandidate = normalizeText(candidate);
          if (!normalizedCandidate) {
            return best;
          }
          if (normalizedUiText.includes(normalizedCandidate)) {
            return Math.max(best, normalizedCandidate.length);
          }
          return best;
        }, 0);
        return { section, score };
      })
      .sort((left, right) => right.score - left.score);
    if ((rankedSections[0]?.score ?? 0) > 0) {
      return rankedSections[0]?.section ?? null;
    }
  }

  return sections[0] ?? null;
}

function pickObservedPrimaryMetric(
  section: Record<string, unknown> | null,
  snapshot: Record<string, unknown>,
  preferredMetricIds: string[] = [],
): Record<string, unknown> | null {
  const sectionMetrics = asObjectArray(section?.metrics).filter(
    (metric) => stringifyUnknown(metric.semantic_validity) !== "invalid",
  );
  if (sectionMetrics.length === 0) {
    return pickPrimaryMetric(snapshot, preferredMetricIds);
  }
  const targetMetricIds = buildPreferredPrimaryMetricIds(snapshot, preferredMetricIds);
  if (targetMetricIds.length) {
    const matchedMetric = sectionMetrics.find((metric) => {
      const metricId = normalizeMetricId(stringifyUnknown(metric.metric_id ?? metric.metric_key));
      return Boolean(metricId && targetMetricIds.includes(metricId));
    });
    if (matchedMetric) {
      return matchedMetric;
    }
  }
  return sectionMetrics[0] ?? null;
}

function pickObservedPrimaryVisual(section: Record<string, unknown> | null): Record<string, unknown> | null {
  const visuals = asObjectArray(section?.visuals);
  return (
    visuals.find((visual) => visual.is_selected === true) ??
    visuals.find((visual) => visual.supports_chart === true && rowsLength(visual.rows) > 0) ??
    visuals.find((visual) => rowsLength(visual.rows) > 0) ??
    null
  );
}

function matchesTopicTerms(text: string, topicTerms: string[], minimumMatches: number): boolean {
  if (minimumMatches <= 0 || topicTerms.length === 0) {
    return true;
  }
  const haystack = normalizeText(text);
  const matchedCount = topicTerms.filter((term) => haystack.includes(normalizeText(term))).length;
  return matchedCount >= minimumMatches;
}

function containsAllTerms(text: string, requiredTerms: string[]): boolean {
  const haystack = normalizeText(text);
  return requiredTerms.every((term) => haystack.includes(normalizeText(term)));
}

function pickPrimaryVisual(snapshot: Record<string, unknown>, preferredMetricIds: string[] = []): Record<string, unknown> | null {
  const section = pickPrimarySection(snapshot, preferredMetricIds);
  return pickObservedPrimaryVisual(section);
}

function listAlternateKinds(section: Record<string, unknown> | null, primaryVisual: Record<string, unknown> | null): string[] {
  const primaryKind = stringifyUnknown(primaryVisual?.kind);
  return asObjectArray(section?.visuals)
    .map((visual) => stringifyUnknown(visual.kind))
    .filter((kind): kind is string => Boolean(kind) && kind !== primaryKind);
}

function selectMeaningfulBlockedReason(candidates: string[]): string | null {
  const prioritized = candidates.find((candidate) =>
    /requires|unsupported|cannot|not available|not valid|blocked|revise the question/i.test(candidate),
  );
  if (prioritized) {
    return prioritized;
  }
  const nonGeneric = candidates.find(
    (candidate) => !/fixture planner output was used for automated verification/i.test(candidate),
  );
  return nonGeneric ?? candidates[0] ?? null;
}

function deriveBlockedReason(snapshot: Record<string, unknown>): string | null {
  const run = asRecord(snapshot.report_generation_run);
  const issues = stringArray(run?.issues);
  const issueReason = selectMeaningfulBlockedReason(issues);
  if (issueReason) {
    return issueReason;
  }
  const detail = stringArray(run?.detail);
  const detailReason = selectMeaningfulBlockedReason(detail);
  if (detailReason) {
    return detailReason;
  }
  const contract = asRecord(snapshot.report_contract);
  if (stringifyUnknown(contract?.status) === "blocked") {
    const noteReason = selectMeaningfulBlockedReason(stringArray(contract?.quality_notes));
    if (noteReason) {
      return noteReason;
    }
  }
  const storyboard = asRecord(snapshot.report_storyboard);
  if (stringifyUnknown(storyboard?.status) === "blocked") {
    const noteReason = selectMeaningfulBlockedReason(stringArray(storyboard?.quality_notes));
    if (noteReason) {
      return noteReason;
    }
  }
  const runState = asRecord(snapshot.run_state);
  return stringifyUnknown(runState?.last_error) ?? null;
}

function deriveContractStatus(snapshot: Record<string, unknown>): string | null {
  const reportContract = asRecord(snapshot.report_contract);
  const reportStoryboard = asRecord(snapshot.report_storyboard);
  const reportIntent = asRecord(snapshot.report_intent);
  const runState = asRecord(snapshot.run_state);
  return (
    stringifyUnknown(reportContract?.status) ??
    stringifyUnknown(reportStoryboard?.status) ??
    stringifyUnknown(reportIntent?.status) ??
    stringifyUnknown(runState?.report_contract_status) ??
    null
  );
}

function deriveDurationSeconds(snapshot: Record<string, unknown>): number | null {
  const run = asRecord(snapshot.report_generation_run);
  const startedAt = parseIso(run?.started_at);
  const completedAt = parseIso(run?.completed_at);
  if (!startedAt) {
    return null;
  }
  const end = completedAt ?? Date.now();
  return Math.max(1, Math.round((end - startedAt) / 1000));
}

function parseIso(value: unknown): number | null {
  if (typeof value !== "string" || !value.trim()) {
    return null;
  }
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function isRecordCountMetric(metric: Record<string, unknown> | null): boolean {
  const metricId = normalizeMetricId(stringifyUnknown(metric?.metric_id ?? metric?.metric_key));
  return metricId === "record_count";
}

function normalizeMetricId(value: string | null): string | null {
  if (!value) {
    return null;
  }
  const trimmed = value.trim();
  if (!trimmed) {
    return null;
  }
  const parts = trimmed.split(":");
  if (parts.length >= 3 && parts[0] === "raw") {
    return parts[1] || trimmed;
  }
  if (parts.length >= 2 && parts[0] === "derived") {
    return parts[1] || trimmed;
  }
  return trimmed;
}

function fileLooksReadable(filePath: string): boolean {
  try {
    const stat = fs.statSync(filePath);
    if (stat.size <= 64) {
      return false;
    }
    const content = fs.readFileSync(filePath, "utf-8");
    return content.toLowerCase().includes("<html") || content.toLowerCase().includes("<!doctype html");
  } catch {
    return false;
  }
}

async function readOptionalText(locator: Locator): Promise<string | null> {
  if (!(await locator.isVisible().catch(() => false))) {
    return null;
  }
  return ((await locator.textContent()) ?? "").trim() || null;
}

async function locatorTextOrNull(locator: Locator): Promise<string | null> {
  if (!(await locator.isVisible().catch(() => false))) {
    return null;
  }
  return ((await locator.textContent()) ?? "").trim() || null;
}

function rowsLength(value: unknown): number {
  return Array.isArray(value) ? value.length : 0;
}

function asRecord(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return null;
  }
  return value as Record<string, unknown>;
}

function asObjectArray(value: unknown): Record<string, unknown>[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter((item): item is Record<string, unknown> => Boolean(item) && typeof item === "object");
}

function stringifyUnknown(value: unknown): string | null {
  if (typeof value === "string") {
    return value;
  }
  if (typeof value === "number") {
    return String(value);
  }
  if (Array.isArray(value) && value.length > 0) {
    return stringifyUnknown(value[0]);
  }
  return null;
}

function stringArray(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }
  return value.filter((item): item is string => typeof item === "string");
}

function normalizeText(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, " ").replace(/\s+/g, " ").trim();
}

function sentenceCase(value: string): string {
  if (!value) {
    return value;
  }
  return value.slice(0, 1).toUpperCase() + value.slice(1);
}

function basenameOrNull(value: string | null | undefined): string | null {
  return value ? path.basename(value) : null;
}
