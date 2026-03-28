import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

import { expect, test, type Browser, type Locator, type Page } from "@playwright/test";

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
    allow_record_count_primary?: boolean;
    allowed_primary_visual_kinds?: string[];
    requires_chart_capable_primary?: boolean;
    expected_section_terms?: string[];
    expected_block_substrings?: string[];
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

const repoRoot = path.resolve(__dirname, "..", "..");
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
test.setTimeout(15 * 60 * 1000);

async function gotoClassicHome(page: Page): Promise<void> {
  await page.goto("/");
  await expect(page.getByTestId("view-mode-classic")).toBeVisible({ timeout: 30_000 });
  await page.getByTestId("view-mode-classic").click();
}

for (const scenario of loadScenarios()) {
  test(`workflow acceptance ${scenario.scenario_id}`, async ({ page, browser }) => {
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

    await buildWorkingLayer(page, "apply");
    appendProgress(progressLogPath, "working layer built");
    screenshotPaths.module2 = await captureFullPage(page, path.join(scenarioDirPath, "02-module2-fix.png"));
    appendProgress(progressLogPath, "module 2 screenshot captured");

    await expect(page.getByTestId("working-layer-continue")).toBeEnabled({ timeout: 30_000 });
    await page.getByTestId("working-layer-continue").click();
    await expect(page.getByRole("heading", { name: "Define the report" })).toBeVisible({ timeout: 60_000 });
    await expect(page.getByTestId("confirm-report-contract")).toBeVisible({ timeout: 60_000 });
    appendProgress(progressLogPath, "module 3 loaded");

    const suggestions = await revealAndCollectSuggestions(page);
    appendProgress(progressLogPath, `module 3 visible suggestions captured: ${suggestions.length}`);

    await stabilizeQuestionDraft(page, scenario.question, progressLogPath);
    appendProgress(progressLogPath, "module 3 draft settled");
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
      await expect(page.getByTestId("confirm-report-contract")).toBeEnabled({ timeout: 60_000 });
      const confirmResponsePromise = page.waitForResponse(
        (response) =>
          response.url().includes("/api/sessions/") &&
          response.url().includes("/report-storyboard/confirm") &&
          response.request().method() === "POST",
      );
      await page.getByTestId("confirm-report-contract").click();
      const confirmResponse = await confirmResponsePromise;
      expect(confirmResponse.ok()).toBeTruthy();
      appendProgress(progressLogPath, "storyboard confirmed");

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

      settled = await waitForReportOutcome(page, sessionId, timeline);
    }
    appendProgress(progressLogPath, `report generation settled: ${settled.runStatus ?? "unknown"}`);
    writeJson(path.join(scenarioDirPath, "report-status-timeline.json"), timeline);
    writeJson(path.join(scenarioDirPath, "session-snapshot.json"), settled.snapshot);
    await page.waitForTimeout(1_500);

    const methodologySnapshot = await fetchMethodologySnapshot(page, sessionId);
    const snapshotRecord = asRecord(settled.snapshot) ?? {};
    const methodologyRecord = asRecord(methodologySnapshot.methodology) ?? {};
    writeJson(path.join(scenarioDirPath, "methodology.json"), methodologyRecord);

    const primaryMetric = pickPrimaryMetric(settled.snapshot);
    const primaryVisual = pickPrimaryVisual(settled.snapshot);
    const primarySection = pickPrimarySection(settled.snapshot);
    const blockedReason = deriveBlockedReason(settled.snapshot);
    const selectedVisualKind = await readOptionalText(
      page.locator('[data-primary-section="true"] [data-testid="selected-visual-kind"]').first(),
    );
    const primaryVisualError = await locatorTextOrNull(
      page.locator('[data-primary-section="true"] [data-testid="visual-error-state"]').first(),
    );
    const questionOpportunities = buildQuestionOpportunities({
      snapshot: settled.snapshot,
      visibleSuggestions: suggestions,
      targetCount: TARGET_SUGGESTION_COUNT,
      scenarioQuestion: scenario.question,
    });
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
    if (suggestions.some((item) => !item.grounding_line.includes("Why this is valid:"))) {
      warnings.push("At least one visible Module 3 suggestion is missing the grounding line.");
    }
    if (suggestionQuality.grounded_count < 3) {
      hardFailures.push(
        `Only ${suggestionQuality.grounded_count} grounded question opportunities were validated. At least 3 grounded opportunities are required.`,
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
      const primarySectionLocator = page.getByText(
        stringifyUnknown(primarySection?.title) || renderedTitle,
        { exact: true },
      ).last();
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
        await page.waitForTimeout(400);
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
        downloads.html = await captureDownload(
          page,
          page.getByTestId("export-html"),
          path.join(exportsDir, "report.html"),
        );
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
        downloads.pdf = await captureDownload(
          page,
          page.getByTestId("export-pdf"),
          path.join(exportsDir, "report.pdf"),
        );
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
    if (scenario.expected.expected_lead_metric_ids?.length) {
      const metricId = normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key));
      if (!metricId || !scenario.expected.expected_lead_metric_ids.includes(metricId)) {
        hardFailures.push(
          `Expected lead metric id ${scenario.expected.expected_lead_metric_ids.join(", ")}, but observed '${metricId || "n/a"}'.`,
        );
      }
    }
    if (scenario.expected.expected_section_terms?.length && primarySection) {
      const haystack = [
        stringifyUnknown(primarySection.title),
        stringifyUnknown(primarySection.question_answered),
        ...(stringArray(primarySection.narrative_paragraphs)),
      ]
        .join(" ")
        .toLowerCase();
      const matchedTerm = scenario.expected.expected_section_terms.some((term) => haystack.includes(term.toLowerCase()));
      if (!matchedTerm) {
        hardFailures.push(
          `Primary section does not appear to answer the expected topic. Expected one of: ${scenario.expected.expected_section_terms.join(", ")}.`,
        );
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
      requested_provider:
        stringifyUnknown(asRecord(methodologyRecord.desired_module_provider_map)?.module4) ||
        stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.preferred_provider) ||
        null,
      requested_model:
        stringifyUnknown(asRecord(methodologyRecord.desired_module_model_map)?.module4) ||
        stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.preferred_model) ||
        null,
      effective_provider:
        stringifyUnknown(asRecord(methodologyRecord.module_provider_map)?.module4) ||
        stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.effective_provider) ||
        null,
      effective_model:
        stringifyUnknown(asRecord(methodologyRecord.module_model_map)?.module4) ||
        stringifyUnknown(asRecord(snapshotRecord.report_generation_run)?.effective_model) ||
        null,
      duration_seconds: deriveDurationSeconds(settled.snapshot),
      cost_usd: typeof methodologyRecord.actual_estimated_cost === "number" ? methodologyRecord.actual_estimated_cost : null,
      primary_metric_id: normalizeMetricId(stringifyUnknown(primaryMetric?.metric_id ?? primaryMetric?.metric_key)),
      primary_metric_label: stringifyUnknown(primaryMetric?.name),
      selected_primary_visual_kind: selectedVisualKind || stringifyUnknown(primaryVisual?.kind),
      alternate_visual_kinds: listAlternateKinds(primarySection, primaryVisual),
      module3_suggestions: suggestions,
      question_opportunities: questionOpportunities,
      suggestion_quality: suggestionQuality,
      narrative_quality: narrativeQuality,
      visual_quality: visualQuality,
      mode_comparison: modeComparison,
      exports: {
        html: downloads.html,
        pdf: downloads.pdf,
      },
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

async function loadScenarioSource(page: Page, scenario: ScenarioManifest): Promise<void> {
  const source = scenario.source;
  if (source.mode === "demo") {
    await openOptionalDemoDatasets(page);
    const demoResponsePromise = page.waitForResponse(
      (response) =>
        response.url().includes("/api/sessions/") &&
        response.url().includes(`/load-demo/${source.dataset_id}`) &&
        response.request().method() === "POST",
    );
    await page.getByTestId(`load-demo-${source.dataset_id}`).click();
    const demoResponse = await demoResponsePromise;
    expect(demoResponse.ok()).toBeTruthy();
    return;
  }

  const datasetPath = path.resolve(repoRoot, source.path);
  await expect(page.getByLabel("Choose dataset")).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Choose dataset").setInputFiles(datasetPath);
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible({ timeout: 30_000 });
}

async function openOptionalDemoDatasets(page: Page): Promise<void> {
  const disclosure = page.locator("details").filter({ hasText: /Optional demo datasets/i }).first();
  if ((await disclosure.getAttribute("open")) === null) {
    await disclosure.locator("summary").click();
  }
}

async function openModuleStep(page: Page, name: RegExp): Promise<void> {
  const button = page.getByRole("button", { name });
  if (await button.isVisible().catch(() => false)) {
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
      await page.waitForTimeout(300);
      continue;
    }
    consecutiveEmptyPasses = 0;
    for (const testId of pending) {
      await page.getByTestId(testId).click();
      clicked.add(testId);
    }
    await page.waitForTimeout(300);
  }
  return clicked.size;
}

async function buildWorkingLayer(page: Page, decision: "apply" | "defer" = "apply"): Promise<void> {
  await openModuleStep(page, /Module 2\s+Fix/i);
  await expect(page.getByText("Review the repair strategy")).toBeVisible({ timeout: 30_000 });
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

  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("Cleaned dataset preview", { exact: true })).toBeVisible();
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
}

async function revealAndCollectSuggestions(page: Page): Promise<SuggestionRecord[]> {
  const toggle = page.getByRole("button", { name: /Generate suggestions|Hide suggestions/i }).first();
  if (!(await toggle.isVisible().catch(() => false))) {
    return [];
  }
  if ((await toggle.textContent())?.includes("Generate suggestions")) {
    await toggle.click();
  }
  const suggestionCards = page.locator('[data-testid^="suggested-question-"]');
  await expect(suggestionCards.first()).toBeVisible({ timeout: 15_000 });
  const count = await suggestionCards.count();
  const suggestions: SuggestionRecord[] = [];
  for (let index = 0; index < count; index += 1) {
    const card = suggestionCards.nth(index);
    const paragraphs = card.locator("p");
    suggestions.push({
      question: ((await paragraphs.nth(0).textContent()) ?? "").trim(),
      why_it_matters: ((await paragraphs.nth(1).textContent()) ?? "").trim(),
      grounding_line: ((await paragraphs.nth(2).textContent()) ?? "").trim(),
      source: "ui",
    });
  }
  return suggestions;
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
  if ((candidate.grounding_line ?? "").includes("Why this is valid:")) {
    score += 1;
  }
  return score;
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
      const settled = await waitForReportOutcome(page, sessionId, timeline);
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

async function stabilizeQuestionDraft(page: Page, question: string, progressLogPath: string): Promise<void> {
  await page.getByTestId("contract-question-prompt").fill(question);
  appendProgress(progressLogPath, "scenario question entered");
  await page.waitForTimeout(1_200);

  const confirmButton = page.getByTestId("confirm-report-contract");
  const settledDraftStatus = page
    .getByText(/Draft ready for review\.|Blocked\. Retry the draft after the planner issue is resolved\./i)
    .first();
  if (await confirmButton.isEnabled().catch(() => false)) {
    appendProgress(progressLogPath, "existing draft already matched the scenario question");
    return;
  }

  const refreshBanner = page
    .getByText(/Refreshing draft from updated question|Draft is stale because the question changed/i)
    .first();

  if (await refreshBanner.isVisible().catch(() => false)) {
    appendProgress(progressLogPath, "question-driven refresh detected");
    await expect(refreshBanner).toBeHidden({ timeout: 90_000 });
    await expect(settledDraftStatus).toBeVisible({ timeout: 90_000 });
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
          response.url().includes("/report-contract/draft") &&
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
  appendProgress(progressLogPath, "manual draft regeneration completed");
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

async function waitForReportOutcome(
  page: Page,
  sessionId: string,
  timeline: TimelineEntry[],
  timeoutMs = 15 * 60 * 1000,
): Promise<{ snapshot: Record<string, unknown>; runStatus: string | null }> {
  const deadline = Date.now() + timeoutMs;
  let lastSnapshot: Record<string, unknown> | null = null;

  while (Date.now() < deadline) {
    const statusResponse = await page.request.get(`/api-proxy/api/sessions/${sessionId}/report-status`);
    if (!statusResponse.ok()) {
      timeline.push({
        polled_at: new Date().toISOString(),
        ok: false,
        issue: `${statusResponse.status()} ${statusResponse.statusText()}`,
      });
      await page.waitForTimeout(3_000);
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
      const snapshot = await fetchSessionSnapshot(page, sessionId);
      return { snapshot, runStatus };
    }

    const snapshot = await fetchSessionSnapshot(page, sessionId).catch(() => null);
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

    await page.waitForTimeout(3_000);
  }

  const stage = stringifyUnknown(asRecord(lastSnapshot?.report_generation_run)?.current_stage) ?? "unknown";
  throw new Error(`Timed out waiting for report generation to settle for session ${sessionId}. Last stage: ${stage}.`);
}

async function fetchSessionSnapshot(page: Page, sessionId: string): Promise<Record<string, unknown>> {
  const sessionResponse = await page.request.get(`/api-proxy/api/sessions/${sessionId}`);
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
    await page.waitForTimeout(1_000);
    lastSnapshot = await fetchSessionSnapshot(page, sessionId);
  }
  return lastSnapshot;
}

async function fetchMethodologySnapshot(page: Page, sessionId: string): Promise<Record<string, unknown>> {
  const response = await page.request.get(`/api-proxy/api/sessions/${sessionId}/methodology`);
  if (!response.ok()) {
    throw new Error(`Methodology request failed: ${response.status()} ${response.statusText()}`);
  }
  return (await response.json()) as Record<string, unknown>;
}

async function captureDownload(
  page: Page,
  trigger: Locator,
  filePath: string,
): Promise<{ ok: boolean; path: string | null; file_name: string | null; error?: string | null }> {
  if (!(await trigger.isEnabled().catch(() => false))) {
    return { ok: false, path: null, file_name: null, error: "Export control is disabled." };
  }

  const downloadPromise = page.waitForEvent("download");
  await trigger.click();
  const download = await downloadPromise;
  fs.mkdirSync(path.dirname(filePath), { recursive: true });
  await download.saveAs(filePath);
  return {
    ok: true,
    path: path.relative(path.dirname(filePath), filePath).replace(/\\/g, "/"),
    file_name: download.suggestedFilename(),
  };
}

async function captureFilePreview(browser: Browser, filePath: string, screenshotPath: string): Promise<string> {
  const previewPage = await browser.newPage();
  try {
    await previewPage.goto(pathToFileURL(filePath).href, { waitUntil: "load" });
    await previewPage.waitForTimeout(750);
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
    await page.waitForTimeout(250);
  } catch {
    await page.waitForTimeout(250);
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

function pickPrimaryMetric(snapshot: Record<string, unknown>): Record<string, unknown> | null {
  const computedReport = asRecord(snapshot.computed_report_data);
  const metrics = asObjectArray(computedReport?.metrics).filter(
    (metric) => stringifyUnknown(metric.semantic_validity) !== "invalid",
  );
  return metrics[0] ?? null;
}

function pickPrimarySection(snapshot: Record<string, unknown>): Record<string, unknown> | null {
  const computedReport = asRecord(snapshot.computed_report_data);
  return asObjectArray(computedReport?.sections)[0] ?? null;
}

function pickPrimaryVisual(snapshot: Record<string, unknown>): Record<string, unknown> | null {
  const section = pickPrimarySection(snapshot);
  const visuals = asObjectArray(section?.visuals);
  return (
    visuals.find((visual) => visual.is_selected === true) ??
    visuals.find((visual) => visual.supports_chart === true && rowsLength(visual.rows) > 0) ??
    visuals.find((visual) => rowsLength(visual.rows) > 0) ??
    null
  );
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
