import path from "node:path";

import { expect, test, type Page, type Route } from "@playwright/test";

function captureHydrationConsoleErrors(page: Page): string[] {
  const messages: string[] = [];
  page.on("console", (message) => {
    if (message.type() !== "error") {
      return;
    }
    const text = message.text();
    if (/hydration|hydrated but some attributes|didn't match the client properties/i.test(text)) {
      messages.push(text);
    }
  });
  return messages;
}

async function seedPersistedSession(page: Page, sessionId: string): Promise<void> {
  await page.addInitScript(
    ({ key, value }) => {
      window.localStorage.setItem(key, value);
    },
    {
      key: "ai-first-report-builder-session",
      value: JSON.stringify({
        state: {
          sessionId,
          intentPrompt: "",
          intentBrief: null,
          reportContract: null,
          repairDecisions: {},
        },
        version: 0,
      }),
    },
  );
}

async function openReferenceDatasetDisclosure(page: Page): Promise<void> {
  const disclosure = page.locator("details").filter({ hasText: "Use a reference dataset" }).first();
  if ((await disclosure.getAttribute("open")) === null) {
    await disclosure.locator("summary").click();
  }
}

async function openOptionalDemoDatasets(page: Page): Promise<void> {
  const disclosure = page
    .locator("details")
    .filter({ hasText: /Optional demo datasets/i })
    .first();
  if ((await disclosure.getAttribute("open")) === null) {
    await disclosure.locator("summary").click();
  }
}

async function resolveReviewDecisions(page: Page, decision: "apply" | "defer" = "apply"): Promise<number> {
  const reviewPageButton = page.getByTestId("repair-page-review_decisions");
  if (!(await reviewPageButton.isVisible())) {
    return 0;
  }

  await reviewPageButton.click();
  await expect(page.getByText("Review decisions", { exact: true })).toBeVisible();
  const buttons = page.locator(
    decision === "apply" ? '[data-testid^="repair-decision-apply-"]' : '[data-testid^="repair-decision-defer-"]',
  );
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
  const repairStepButton = page.getByRole("button", { name: /Module 2\s+Fix/i });
  if (await repairStepButton.isVisible()) {
    await repairStepButton.click();
  }

  await expect(page.getByText("Review the repair strategy")).toBeVisible();
  await resolveReviewDecisions(page, decision);

  await page.getByTestId("repair-page-build").click();
  const buildWorkingLayerButton = page.getByTestId("build-working-layer");
  if (!(await buildWorkingLayerButton.isEnabled())) {
    const reviewPageButton = page.getByTestId("repair-page-review_decisions");
    if (await reviewPageButton.isVisible()) {
      await reviewPageButton.click();
      await resolveReviewDecisions(page, decision);
      await page.getByTestId("repair-page-build").click();
    }
  }
  await expect(buildWorkingLayerButton).toBeEnabled({ timeout: 15_000 });

  const repairApprovalResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/repair-approval") &&
      response.request().method() === "POST",
  );
  await buildWorkingLayerButton.click();
  const repairApprovalResponse = await repairApprovalResponsePromise;
  expect(repairApprovalResponse.ok()).toBeTruthy();

  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  await expect(page.getByText("Cleaned dataset preview", { exact: true })).toBeVisible();
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
}

async function loadDemoDatasetAndReachRepair(page: Page, datasetId: string): Promise<void> {
  await openOptionalDemoDatasets(page);
  const loadButton = page.getByTestId(`load-demo-${datasetId}`);
  await expect(loadButton).toBeVisible();

  const demoResponsePromise = page
    .waitForResponse(
      (response) =>
        response.url().includes("/api/sessions/") &&
        response.url().includes(`/load-demo/${datasetId}`) &&
        response.request().method() === "POST",
      { timeout: 15_000 },
    )
    .catch(() => null);

  await loadButton.click();

  const demoResponse = await demoResponsePromise;
  let demoResponseError: string | null = null;
  if (demoResponse && !demoResponse.ok()) {
    demoResponseError = `Demo load failed with ${demoResponse.status()} ${demoResponse.statusText()}: ${await demoResponse.text()}`;
  }

  try {
    await expect(page.getByText("Review the repair strategy")).toBeVisible({ timeout: 30_000 });
  } catch (error) {
    if (demoResponseError) {
      throw new Error(demoResponseError);
    }
    throw error;
  }
}

function defaultAnswerForFollowUp(question: string): string {
  const normalized = question.toLowerCase();
  if (normalized.includes("headline metric") || normalized.includes("main headline metric") || normalized.includes("measure")) {
    return "actual_hours";
  }
  if (normalized.includes("group") || normalized.includes("segment") || normalized.includes("dimension")) {
    return "queue";
  }
  if (normalized.includes("time field") || normalized.includes("date field")) {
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

async function readCurrentSessionId(page: Page): Promise<string | null> {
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

async function confirmReportContractViaApi(page: Page): Promise<void> {
  const sessionId = await readCurrentSessionId(page);
  expect(sessionId).toBeTruthy();

  const prompt = await page.getByTestId("contract-question-prompt").inputValue();
  const draftResponse = await page.request.post(`/api-proxy/api/sessions/${sessionId}/report-contract/draft`, {
    data: {
      prompt,
      follow_up_answers: {},
    },
  });
  if (!draftResponse.ok()) {
    throw new Error(
      `Report contract draft failed with ${draftResponse.status()} ${draftResponse.statusText()}: ${await draftResponse.text()}`,
    );
  }

  let draftSnapshot = (await draftResponse.json()) as Record<string, unknown>;
  let reportContract = asRecord(draftSnapshot.report_contract) ?? {};
  let draftStatus = typeof reportContract.status === "string" ? reportContract.status : null;
  const draftDeadline = Date.now() + 90_000;
  while ((!reportContract || draftStatus === "drafting") && Date.now() < draftDeadline) {
    await page.waitForTimeout(1_000);
    const snapshotResponse = await page.request.get(`/api-proxy/api/sessions/${sessionId}`);
    if (!snapshotResponse.ok()) {
      continue;
    }
    draftSnapshot = (await snapshotResponse.json()) as Record<string, unknown>;
    reportContract = asRecord(draftSnapshot.report_contract) ?? {};
    draftStatus = typeof reportContract.status === "string" ? reportContract.status : null;
  }
  expect(reportContract).toBeTruthy();
  expect(draftStatus).not.toBe("drafting");

  const analysisBlocks = asObjectArray(reportContract.analysis_blocks);
  const primaryBlock = asRecord(analysisBlocks[0]) ?? {};
  const followUpQuestions = Array.isArray(reportContract.follow_up_questions)
    ? reportContract.follow_up_questions.filter((question): question is string => typeof question === "string" && question.trim().length > 0)
    : [];
  const followUpAnswers = Object.fromEntries(
    followUpQuestions.map((question) => [question, defaultAnswerForFollowUp(question)]),
  );
  const derivedPrimaryMeasure =
    followUpQuestions.some((question) => /main headline metric|headline metric/i.test(question))
      ? defaultAnswerForFollowUp("main headline metric")
      : typeof reportContract.primary_measure === "string" && reportContract.primary_measure
        ? reportContract.primary_measure
        : typeof primaryBlock.primary_measure === "string" && primaryBlock.primary_measure
          ? primaryBlock.primary_measure
          : null;

  const confirmResponse = await page.request.post(`/api-proxy/api/sessions/${sessionId}/report-contract/confirm`, {
    data: {
      business_question:
        typeof reportContract.raw_prompt === "string"
          ? reportContract.raw_prompt
          : typeof reportContract.business_question === "string"
            ? reportContract.business_question
            : undefined,
      audience: typeof reportContract.audience === "string" ? reportContract.audience : undefined,
      analysis_type: typeof reportContract.analysis_type === "string" ? reportContract.analysis_type : undefined,
      recommended_archetype:
        typeof reportContract.recommended_archetype === "string" ? reportContract.recommended_archetype : undefined,
      primary_measure: derivedPrimaryMeasure,
      comparison_measure:
        typeof reportContract.comparison_measure === "string" && reportContract.comparison_measure
          ? reportContract.comparison_measure
          : typeof primaryBlock.comparison_measure === "string" && primaryBlock.comparison_measure
            ? primaryBlock.comparison_measure
            : null,
      primary_dimension:
        typeof reportContract.primary_dimension === "string" && reportContract.primary_dimension
          ? reportContract.primary_dimension
          : typeof primaryBlock.grouping_dimension === "string" && primaryBlock.grouping_dimension
            ? primaryBlock.grouping_dimension
            : null,
      primary_time_field:
        typeof reportContract.primary_time_field === "string" && reportContract.primary_time_field
          ? reportContract.primary_time_field
          : typeof primaryBlock.time_field === "string" && primaryBlock.time_field
            ? primaryBlock.time_field
            : null,
      follow_up_answers: followUpAnswers,
      caveats: Array.isArray(reportContract.caveats) ? reportContract.caveats : [],
    },
  });
  if (!confirmResponse.ok()) {
    throw new Error(
      `Report contract confirmation failed with ${confirmResponse.status()} ${confirmResponse.statusText()}: ${await confirmResponse.text()}`,
    );
  }

  await page.reload();
  await page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine/i }).click();
  await expect(page.getByTestId("generate-report")).toBeVisible({ timeout: 30_000 });
}

async function generateDemoReport(page: Page): Promise<Record<string, unknown>> {
  await page.goto("/");
  await loadDemoDatasetAndReachRepair(page, "messy_operations");

  await buildWorkingLayer(page, "defer");
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
  await expect(page.getByTestId("working-layer-continue")).toBeEnabled();
  await page.getByTestId("working-layer-continue").click();

  await expect(page.getByRole("heading", { name: "Define the report" })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("What I heard", { exact: true })).toBeVisible();
  await expect(page.getByText("What will be built", { exact: true })).toBeVisible();
  await expect(page.getByTestId("contract-question-prompt")).toBeVisible();
  await confirmReportContractViaApi(page);

  const reportResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-generate") &&
      response.request().method() === "POST",
  );
  await page.getByTestId("generate-report").click();
  const reportResponse = await reportResponsePromise;
  expect(reportResponse.ok()).toBeTruthy();
  const reportStartPayload = (await reportResponse.json()) as Record<string, unknown>;
  const sessionRecord = asRecord(reportStartPayload.session);
  const sessionId = typeof sessionRecord?.session_id === "string" ? sessionRecord.session_id : null;
  expect(sessionId).toBeTruthy();
  const settledSnapshot = await waitForReportGenerationToSettle(page, sessionId as string);
  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });
  return settledSnapshot;
}

async function waitForReportGenerationToSettle(
  page: Page,
  sessionId: string,
  timeoutMs = 180_000,
): Promise<Record<string, unknown>> {
  const deadline = Date.now() + timeoutMs;
  let lastSnapshot: Record<string, unknown> | null = null;
  let lastHttpError: string | null = null;

  while (Date.now() < deadline) {
    const sessionResponse = await page.request.get(`/api-proxy/api/sessions/${sessionId}`);
    if (!sessionResponse.ok()) {
      lastHttpError = `${sessionResponse.status()} ${sessionResponse.statusText()}`;
      await page.waitForTimeout(1_000);
      continue;
    }
    lastHttpError = null;
    lastSnapshot = (await sessionResponse.json()) as Record<string, unknown>;
    const run = asRecord(lastSnapshot.report_generation_run);
    const runStatus = typeof run?.status === "string" ? run.status : null;
    const renderedReport = asRecord(lastSnapshot.rendered_report);
    const runState = asRecord(lastSnapshot.run_state);
    const lastError = typeof runState?.last_error === "string" ? runState.last_error : null;

    if (runStatus === "blocked") {
      throw new Error(`Report generation blocked during E2E flow: ${lastError ?? "unknown error"}`);
    }

    if (renderedReport && (!runStatus || runStatus !== "running")) {
      return lastSnapshot;
    }

    await page.waitForTimeout(1_000);
  }

  const run = asRecord(lastSnapshot?.report_generation_run);
  const stage = typeof run?.current_stage === "string" ? run.current_stage : "unknown";
  const status = typeof run?.status === "string" ? run.status : "unknown";
  throw new Error(
    `Timed out waiting for report generation to settle. Last status: ${status}. Last stage: ${stage}. Last session poll error: ${lastHttpError ?? "none"}.`,
  );
}

test("profile module supports focused page navigation and evidence inspection", async ({ page }) => {
  const hydrationErrors = captureHydrationConsoleErrors(page);
  await page.goto("/");

  await openReferenceDatasetDisclosure(page);
  await expect(page.getByRole("button", { name: /Healthcare \(Recommended\)/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Auto-detect/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Finance/i })).toHaveCount(0);

  await loadDemoDatasetAndReachRepair(page, "messy_operations");

  await page.getByRole("button", { name: /Module 1 Analyze/i }).click();
  await expect(page.getByTestId("profile-page-fields")).toBeVisible({ timeout: 10_000 });

  await page.getByTestId("profile-page-fields").click();
  await expect(page.getByText("Field understanding")).toBeVisible();
  await page.locator("button").filter({ hasText: /^Candidate Key$/ }).first().click();
  await expect(page.getByText("ticket_id", { exact: true })).toBeVisible();
  await page.getByText("Inspect evidence").first().click();
  await expect(page.getByText("Type candidates", { exact: true })).toBeVisible();

  await page.getByTestId("profile-page-risks").click();
  await expect(page.getByText("Risk and quality findings")).toBeVisible();

  await page.getByTestId("profile-page-handoff").click();
  await expect(page.getByTestId("repair-handoff-title")).toBeVisible();
  await expect(page.getByTestId("continue-to-repair-inline")).toBeEnabled();
  expect(hydrationErrors).toEqual([]);
});

test("repair module uses guided review/build/proof/download flow and hides the repair rail", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  let currentSnapshot: Record<string, unknown> = structuredClone(snapshots.repairPlan);
  let capturedApprovalPayload: Record<string, unknown> | null = null;
  let capturedContractConfirmPayload: Record<string, unknown> | null = null;
  const previewQueries: string[] = [];

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    onApproveRepairs: (payload) => {
      capturedApprovalPayload = payload;
      currentSnapshot = structuredClone(snapshots.completeRepair);
      return currentSnapshot;
    },
    onReportContractConfirm: (payload) => {
      capturedContractConfirmPayload = payload;
      const draftedSnapshot = buildDraftContractSnapshot(buildSemanticSnapshot(currentSnapshot), {
        prompt: "Track open incidents, SLA risk, and queue-level pressure for operations review.",
        followUpAnswers: asRecord(payload.follow_up_answers) ?? {},
      });
      const reportContract = asRecord(draftedSnapshot.report_contract) ?? {};
      const reportIntent = asRecord(draftedSnapshot.report_intent) ?? {};
      const reportStoryboard = asRecord(draftedSnapshot.report_storyboard) ?? {};
      const intentBrief = asRecord(draftedSnapshot.intent_brief) ?? {};
      const storyboardBlocks = asObjectArray(payload.blocks).length > 0
        ? asObjectArray(payload.blocks)
        : asObjectArray(reportStoryboard.blocks);
      const primaryBlock = asRecord(storyboardBlocks[0]) ?? {};
      currentSnapshot = buildConfirmedContractSnapshot({
        ...draftedSnapshot,
        report_contract: {
          ...reportContract,
          business_question: payload.operator_question ?? reportContract.business_question,
          decision_summary: payload.decision_summary ?? reportContract.decision_summary,
          audience: payload.audience ?? reportContract.audience,
          analysis_type: payload.analysis_type ?? reportContract.analysis_type,
          primary_measure: payload.primary_measure ?? primaryBlock.primary_measure ?? reportContract.primary_measure,
          comparison_measure: payload.comparison_measure ?? primaryBlock.comparison_measure ?? reportContract.comparison_measure,
          primary_dimension: payload.primary_dimension ?? primaryBlock.grouping_dimension ?? reportContract.primary_dimension,
          primary_time_field: payload.primary_time_field ?? primaryBlock.time_field ?? reportContract.primary_time_field,
          analysis_blocks: storyboardBlocks,
          follow_up_answers: asRecord(payload.follow_up_answers) ?? reportContract.follow_up_answers,
          caveats: Array.isArray(payload.caveats) ? payload.caveats : reportContract.caveats,
        },
        report_intent: {
          ...reportIntent,
          operator_question: payload.operator_question ?? reportIntent.operator_question,
          decision_summary: payload.decision_summary ?? reportIntent.decision_summary,
          audience: payload.audience ?? reportIntent.audience,
          analysis_type: payload.analysis_type ?? reportIntent.analysis_type,
          what_still_needs_your_answer: [],
        },
        report_storyboard: {
          ...reportStoryboard,
          story_title: payload.story_title ?? reportStoryboard.story_title,
          subtitle: payload.subtitle ?? reportStoryboard.subtitle,
          blocks: storyboardBlocks,
          follow_up_answers: asRecord(payload.follow_up_answers) ?? reportStoryboard.follow_up_answers,
          caveats: Array.isArray(payload.caveats) ? payload.caveats : reportStoryboard.caveats,
        },
        intent_brief: {
          ...intentBrief,
          business_question: payload.operator_question ?? intentBrief.business_question,
          audience: payload.audience ?? intentBrief.audience,
          analysis_type: payload.analysis_type ?? intentBrief.analysis_type,
          follow_up_answers: asRecord(payload.follow_up_answers) ?? intentBrief.follow_up_answers,
          caveats: Array.isArray(payload.caveats) ? payload.caveats : intentBrief.caveats,
        },
      });
      return currentSnapshot;
    },
    onWorkingLayerPreview: (requestUrl) => {
      previewQueries.push(requestUrl.search);
      const preview = structuredClone(asRecord(asRecord(currentSnapshot)?.working_layer_preview) ?? {});
      const mode = requestUrl.searchParams.get("mode") === "changed_only" ? "changed_only" : "all";
      const actionId = requestUrl.searchParams.get("action_id");
      const fieldName = requestUrl.searchParams.get("field_name");
      let rows = Array.isArray(preview.rows) ? preview.rows : [];
      if (mode === "changed_only") {
        rows = rows.filter((row) => {
          const rowRecord = asRecord(row) ?? {};
          return Boolean(rowRecord.changed);
        });
      }
      if (actionId) {
        rows = rows.filter((row) => {
          const rowRecord = asRecord(row) ?? {};
          const actionIds = (rowRecord.action_ids as string[] | undefined) ?? [];
          return actionIds.includes(actionId);
        });
      }
      if (fieldName) {
        rows = rows.filter((row) => {
          const rowRecord = asRecord(row) ?? {};
          const changedFields = (rowRecord.changed_fields as string[] | undefined) ?? [];
          return changedFields.includes(fieldName);
        });
      }
      preview.mode = mode;
      preview.active_action_id = actionId;
      preview.active_field_name = fieldName;
      preview.rows = rows;
      preview.sample_size = rows.length;
      preview.empty_reason =
        rows.length === 0
          ? actionId || fieldName
            ? "No sampled changed rows match the current preview focus."
            : mode === "changed_only"
              ? "Changed-only mode is active, but no sampled rows are currently in view."
              : "No sampled rows are currently in view."
          : null;
      preview.action_filters = [{ key: "normalize_phone", label: "Normalize phone formatting", count: 2 }];
      preview.field_filters = [
        { key: "phone", label: "phone", count: 2 },
        { key: "payor", label: "payor", count: 2 },
        { key: "guar_typ", label: "guar_typ", count: 1 },
      ];
      if (fieldName === "payor") {
        preview.visible_columns = ["payor", "ticket_id", "phone", "plan_name", "guar_typ"];
      }
      return preview;
    },
  });

  await page.goto("/");
  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await expect(page.getByText("Review the repair strategy")).toBeVisible();
  await expect(page.getByText("Shape the report contract")).toHaveCount(0);
  await expect(page.getByText("Build the report contract")).toHaveCount(0);
  await expect(page.getByText("Methodology and audit")).toHaveCount(0);
  await expect(page.getByText("Trust rail")).toHaveCount(0);
  await expect(page.getByText("Step-scoped trust view")).toHaveCount(0);
  await expect(page.getByTestId("repair-page-proof_preview")).toHaveCount(0);
  await expect(page.getByTestId("repair-page-working_layer")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();
  await expect(
    page.getByText(/Module 2 preferred ollama phi4:14b, but used openai gpt-5\.4-mini for this run\./i).first(),
  ).toBeVisible();

  await page.getByTestId("repair-page-review_decisions").click();
  await expect(page.getByText("Review decisions", { exact: true })).toBeVisible();

  await page.getByTestId("repair-page-build").click();
  await expect(page.getByText(/Resolve 1 remaining review decision before building\./i)).toBeVisible();
  await expect(page.getByTestId("build-working-layer")).toBeDisabled();

  await page.getByTestId("repair-page-review_decisions").click();
  await page.getByTestId("repair-decision-defer-normalize_plan_name").click();
  await page.getByTestId("repair-page-build").click();
  await expect(page.getByTestId("build-working-layer")).toBeEnabled();

  const repairApprovalResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/repair-approval") &&
      response.request().method() === "POST",
  );
  await page.getByTestId("build-working-layer").click();
  const repairApprovalResponse = await repairApprovalResponsePromise;
  expect(repairApprovalResponse.ok()).toBeTruthy();
  expect(capturedApprovalPayload).toEqual({
    action_decisions: [{ action_id: "normalize_plan_name", decision: "defer" }],
  });

  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  await expect(page.getByText("Cleaned dataset preview", { exact: true })).toBeVisible();
  await expect(page.getByTestId("receipt-group-search")).toBeVisible();
  await expect(page.getByTestId("receipt-group-status-filter")).toBeVisible();
  await expect(page.getByTestId("receipt-group-row-field-phone")).toBeVisible();
  await expect(page.getByTestId("working-layer-search")).toBeVisible();
  await expect(page.getByTestId("working-layer-action-filter")).toBeVisible();
  await expect(page.getByTestId("working-layer-field-filter")).toBeVisible();
  await expect(page.getByTestId("working-layer-row-0")).toBeVisible();
  await expect(page.getByText(/Downloaded CSV files write nulls as blank cells\./)).toBeVisible();
  await expect(page.getByText("Null", { exact: true }).first()).toBeVisible();

  await page.getByTestId("receipt-group-row-field-phone").click();
  await expect(page.getByText("Receipt detail", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /Show affected sampled rows/i })).toBeVisible();

  await page.getByRole("button", { name: /Close receipt detail drawer/i }).click();
  await expect(page.getByTestId("working-layer-row-0")).toBeVisible();

  await page.getByTestId("receipt-group-row-field-plan-name").click();
  await expect(page.getByText("Receipt detail", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /Show affected sampled rows/i })).toBeDisabled();
  await expect(page.getByText("This receipt group did not produce sampled row changes")).toBeVisible();
  await expect(page.getByTestId("working-layer-row-0")).toBeVisible();

  const previewResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/working-layer/preview") &&
      response.request().method() === "GET",
  );
  await page.getByTestId("working-layer-changed-only").click();
  const previewResponse = await previewResponsePromise;
  expect(previewResponse.ok()).toBeTruthy();
  expect(previewQueries.some((query) => query.includes("mode=changed_only"))).toBeTruthy();

  const payorPreviewResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/working-layer/preview") &&
      response.url().includes("field_name=payor") &&
      response.request().method() === "GET",
  );
  await page.getByTestId("working-layer-field-filter").selectOption("payor");
  const payorPreviewResponse = await payorPreviewResponsePromise;
  expect(payorPreviewResponse.ok()).toBeTruthy();
  await expect(page.getByRole("columnheader", { name: "payor" })).toBeVisible();
  expect(previewQueries.some((query) => query.includes("field_name=payor"))).toBeTruthy();
  await expect(page.getByText(/Scope: Changed rows only \| Focused on payor\./)).toBeVisible();

  await page.getByTestId("working-layer-search").fill("definitely-no-matching-row");
  await expect(page.getByText("No sampled rows are currently in view")).toBeVisible();
  await expect(page.getByTestId("show-all-sampled-rows")).toBeVisible();

  const recoveryPreviewResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/working-layer/preview") &&
      response.request().method() === "GET",
  );
  await page.getByRole("button", { name: /Show all sampled rows/i }).click();
  const recoveryPreviewResponse = await recoveryPreviewResponsePromise;
  expect(recoveryPreviewResponse.ok()).toBeTruthy();
  await expect(page.getByTestId("working-layer-row-0")).toBeVisible();

  const closeReceiptDrawer = page.getByRole("button", { name: /Close receipt detail drawer/i });
  if (await closeReceiptDrawer.isVisible()) {
    await closeReceiptDrawer.click();
  }
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
  await expect(page.getByText(/Downloaded CSV files write nulls as blank cells\./)).toBeVisible();
  await expect(page.getByTestId("continue-to-report")).toBeEnabled();
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();

  await page.getByRole("button", { name: /Module 1 Analyze/i }).click();
  await expect(page.getByLabel("Choose dataset")).toBeVisible();
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();

  const downloadResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/working-layer/download") &&
      response.request().method() === "GET",
  );
  await page.getByTestId("download-working-layer").click();
  const downloadResponse = await downloadResponsePromise;
  expect(downloadResponse.ok()).toBeTruthy();

  await page.getByTestId("continue-to-report").click();
  await expect(page.getByRole("heading", { name: "Define the report" })).toBeVisible();
  await expect(page.getByTestId("confirm-report-contract")).toBeVisible();
  await expect(page.getByText("Context", { exact: true })).toBeVisible();
  await expect(page.getByTestId("contract-question-prompt")).toBeVisible();
  await expect(page.getByText("What I heard", { exact: true })).toBeVisible();
  await expect(page.getByText("What will be built", { exact: true })).toBeVisible();
  await expect(page.getByText("Quality notes", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /Build semantic model/i })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Build report contract/i })).toHaveCount(0);

  const advancedEvidence = page.getByTestId("contract-advanced-evidence");
  await expect(advancedEvidence).toBeVisible();
  await expect(advancedEvidence).not.toHaveAttribute("open", "");

  await page.getByTestId("contract-question-prompt").fill(
    "Track open incidents, SLA risk, and queue-level pressure for operations review.",
  );
  const regenerateDraftResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-intent/draft") &&
      response.request().method() === "POST" &&
      response.ok(),
  );
  await page.getByTestId("regenerate-report-contract").click();
  await regenerateDraftResponsePromise;
  await expect(page.getByTestId("storyboard-decision-summary")).toBeVisible();
  const advancedStoryboardControls = page.getByTestId("storyboard-advanced-controls");
  await expect(advancedStoryboardControls).toBeVisible();
  await expect(advancedStoryboardControls).not.toHaveAttribute("open", "");
  await advancedStoryboardControls.locator("summary").click();
  await expect(advancedStoryboardControls).toHaveAttribute("open", "");
  await expect(page.getByTestId("storyboard-block-ops-backlog")).toBeVisible();

  await page.getByTestId("storyboard-decision-summary").fill("Which queue is driving backlog growth and breach risk?");
  await page.getByTestId("storyboard-decision-summary").blur();
  await page.getByTestId("storyboard-title").fill("Queue risk and backlog watch");
  await page.getByTestId("storyboard-subtitle").fill("Current backlog with weekly trend context.");
  await page.getByTestId("contract-audience").selectOption("operator");
  await page.getByTestId("contract-analysis-type").selectOption("monitoring");
  await page.getByTestId("storyboard-primary-measure-ops-backlog").selectOption("open_incidents");
  await page.getByTestId("storyboard-comparison-measure-ops-backlog").selectOption("breach_rate");
  await page.getByTestId("storyboard-grouping-dimension-ops-backlog").selectOption("queue");
  await page.getByTestId("storyboard-time-field-ops-backlog").selectOption("opened_at");
  await page.getByTestId("storyboard-visual-ops-backlog").selectOption("line_chart");
  const followUpAnswer = page
    .locator("label")
    .filter({ hasText: /^Should the report focus on the current backlog or the weekly trend\?$/ })
    .locator("input, textarea")
    .first();
  await followUpAnswer.fill("Focus on current backlog with the weekly trend as context.");
  await followUpAnswer.blur();
  await page.getByTestId("contract-caveats").fill("Deferred plan-name cleanup remains outside scope.");
  await page.getByTestId("contract-caveats").blur();
  await expect(page.getByTestId("storyboard-decision-summary")).toHaveValue(
    "Which queue is driving backlog growth and breach risk?",
  );
  await expect(page.getByTestId("storyboard-title")).toHaveValue("Queue risk and backlog watch");
  await expect(page.getByTestId("storyboard-subtitle")).toHaveValue("Current backlog with weekly trend context.");
  await expect(followUpAnswer).toHaveValue(
    "Focus on current backlog with the weekly trend as context.",
  );
  await expect(page.getByTestId("contract-caveats")).toHaveValue("Deferred plan-name cleanup remains outside scope.");

  const confirmContractResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-storyboard/confirm") &&
      response.request().method() === "POST" &&
      response.ok(),
  );
  await page.getByTestId("confirm-report-contract").click();
  await confirmContractResponsePromise;
  expect(capturedContractConfirmPayload).toMatchObject({
    analysis_type: "monitoring",
    audience: "operator",
    decision_summary: "Which queue is driving backlog growth and breach risk?",
    story_title: "Queue risk and backlog watch",
  });
  const confirmedPayload = asRecord(capturedContractConfirmPayload) ?? {};
  expect(Array.isArray(confirmedPayload.blocks)).toBeTruthy();
  expect(asObjectArray(confirmedPayload.blocks)[0]).toMatchObject({
    comparison_measure: "breach_rate",
    grouping_dimension: "queue",
    primary_measure: "open_incidents",
    recommended_visual: "line_chart",
    time_field: "opened_at",
  });
  await expect(page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine/i })).toBeEnabled();
});

test("demo dataset flow generates a report and keeps methodology visible", async ({ page }) => {
  test.setTimeout(120_000);
  const initialSnapshot = await generateDemoReport(page);
  const reportBrief = asRecord(initialSnapshot.report_brief);
  const reportQuality = asRecord(initialSnapshot.report_quality_check);
  expect(stringifyUnknown(reportBrief?.report_mode)).toBeTruthy();
  expect(stringArray(reportBrief?.executive_summary).length).toBeGreaterThan(0);
  expect(asObjectArray(reportBrief?.sections).length).toBeGreaterThan(0);
  expect(stringifyUnknown(reportQuality?.verdict)).not.toBe("fail");

  await expect(page.getByText("Report draft", { exact: true })).toBeVisible();
  await expect(page.getByText(/Visual rendering failed|Visual renderer unavailable/i)).toHaveCount(0);
  const hasChartSurface = await page
    .locator(".report-chart-shell canvas, .report-chart-shell svg")
    .first()
    .isVisible()
    .catch(() => false);
  const hasKpiSurface = await page.getByText(/^Actual\s+\d+/).first().isVisible().catch(() => false);
  const hasTableSurface = await page.getByRole("columnheader").first().isVisible().catch(() => false);
  expect(hasChartSurface || hasKpiSurface || hasTableSurface).toBeTruthy();
  await expect(page.getByRole("button", { name: /View evidence/i }).first()).toBeVisible();
  await expect(page.getByText("Evidence rows", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Trust", exact: true }).click();
  await expect(page.getByText("Deterministic boundary", { exact: true })).toBeVisible();
  await expect(page.getByText("Formula drilldown", { exact: true })).toBeVisible();
});

test("same question diverges across executive, operational, and analyst report modes", async () => {
  const snapshots = buildMockSnapshots();
  const baseSnapshot = structuredClone(snapshots.completeRepair);
  const modes: Array<"executive" | "operational" | "analyst"> = ["executive", "operational", "analyst"];
  const observedModes = modes.map((mode, index) => buildModeVariant(baseSnapshot, mode, index));

  expect(new Set(observedModes.map((item) => item.report_mode)).size).toBeGreaterThanOrEqual(2);
  expect(new Set(observedModes.map((item) => `${item.section_count}:${item.primary_visual_kind}`)).size).toBeGreaterThanOrEqual(2);
  expect(new Set(observedModes.map((item) => item.thesis_excerpt)).size).toBeGreaterThanOrEqual(2);
  expect(observedModes.every((item) => item.quality_verdict !== "fail")).toBeTruthy();
});

test("report step supports refinement, export, and evaluation", async ({ page }) => {
  test.setTimeout(120_000);
  const initialSnapshot = await generateDemoReport(page);
  await installCompletionRoutes(page, initialSnapshot);
  await page.getByRole("button", { name: "Adjust", exact: true }).click();
  await expect(page.getByTestId("refinement-scope")).toBeVisible();

  const refineResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/refine") &&
      response.request().method() === "POST",
  );
  await page.getByTestId("refinement-scope").selectOption("summary");
  await page.getByTestId("refinement-instruction").fill("Tighten the summary for executives and emphasize SLA risk.");
  await page.getByTestId("submit-refinement").click();
  const refineResponse = await refineResponsePromise;
  expect(refineResponse.ok()).toBeTruthy();

  await expect(page.getByText("Tighten the summary for executives and emphasize SLA risk.").first()).toBeVisible();

  const htmlExportResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/export/html") &&
      response.request().method() === "GET",
  );
  await page.getByTestId("export-html").click();
  const htmlExportResponse = await htmlExportResponsePromise;
  expect(htmlExportResponse.ok()).toBeTruthy();
  expect(htmlExportResponse.headers()["content-type"]).toContain("text/html");

  await page.getByRole("button", { name: "Trust", exact: true }).click();
  await expect(page.getByText("Allowed", { exact: true })).toBeVisible();
  await expect(page.getByText(/HTML .*session-report\.html/i).first()).toBeVisible();

  const pdfExportResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/export/pdf") &&
      response.request().method() === "POST",
  );
  await page.getByTestId("export-pdf").click();
  const pdfExportResponse = await pdfExportResponsePromise;
  expect(pdfExportResponse.ok()).toBeTruthy();
  expect(pdfExportResponse.headers()["content-type"]).toContain("application/pdf");

  await expect(page.getByText(/PDF .*session-report\.pdf/i).first()).toBeVisible();

  await page.getByRole("button", { name: "Adjust", exact: true }).click();
  await expect(page.getByTestId("run-evaluation")).toBeVisible();
  const evaluationResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/evaluate") &&
      response.request().method() === "POST",
  );
  await page.getByTestId("run-evaluation").click();
  const evaluationResponse = await evaluationResponsePromise;
  expect(evaluationResponse.ok()).toBeTruthy();

  await page.getByRole("button", { name: "Report", exact: true }).click();
  await expect(page.locator("p").filter({ hasText: /^Executive summary$/ }).first()).toBeVisible();
  await expect(page.getByText("Why this section exists", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Exports and caveats", { exact: true })).toHaveCount(0);
});

test("report generation resumes in background after reload and survives session refresh hiccups", async ({ page }) => {
  test.setTimeout(45_000);
  const snapshots = buildMockSnapshots();
  const baseConfirmed = buildConfirmedContractSnapshot(
    buildDraftContractSnapshot(buildSemanticSnapshot(structuredClone(snapshots.completeRepair))),
  );
  const sessionRecord = asRecord(baseConfirmed.session) ?? {};
  const runStateRecord = asRecord(baseConfirmed.run_state) ?? {};
  const startedAt = new Date(Date.now() - 5_000).toISOString();

  const runningSnapshot: Record<string, unknown> = {
    ...baseConfirmed,
    session: {
      ...sessionRecord,
      session_id: "session-background",
      stage: "report_generating",
    },
    report_generation_run: {
      status: "running",
      started_at: startedAt,
      current_stage: "drafting_report_brief",
      detail: ["OpenAI retrying after a transient report-writer failure."],
      preferred_provider: "openai",
      preferred_model: "gpt-5.4-mini",
      effective_provider: "openai",
      effective_model: "gpt-5.4-mini",
      retry_attempts: 1,
      retry_hint: "The report writer is retrying transient runtime failures before backup failover.",
      runtime_event: "OpenAI retrying after a transient report-writer failure.",
      last_progress_at: startedAt,
      last_stage_change_at: startedAt,
      last_runtime_event_at: startedAt,
      active_operation: "drafting_report_brief_openai",
      attempt_number: 1,
      attempt_started_at: startedAt,
      attempt_deadline_at: new Date(Date.now() + 120_000).toISOString(),
      generation_token: "token-running",
      recovery_count: 0,
      watchdog_status: "lease_active",
    },
    run_state: {
      ...runStateRecord,
      module: "report",
      status: "running",
      progress_phase: "Drafting report brief",
      detail: ["Report generation is still running in the background."],
      retry_hint: "Stay on this session while the background job continues.",
    },
    report_plan: null,
    computed_report_data: null,
    report_brief: null,
    report_quality_check: null,
    rendered_report: null,
  };

  const recoveredSnapshot: Record<string, unknown> = {
    ...runningSnapshot,
    report_generation_run: {
      ...(asRecord(runningSnapshot.report_generation_run) ?? {}),
      current_stage: "rendering_report",
      effective_provider: "ollama",
      effective_model: "phi4:14b",
      retry_attempts: 3,
      fallback_reason: "OpenAI retries were exhausted and Ollama backup recovered the report writer.",
      runtime_event: "Recovered via Ollama backup after OpenAI retries were exhausted.",
      last_progress_at: new Date(Date.now() - 2_000).toISOString(),
      active_operation: "drafting_report_brief_ollama",
      attempt_number: 1,
      attempt_started_at: new Date(Date.now() - 2_000).toISOString(),
      attempt_deadline_at: new Date(Date.now() + 120_000).toISOString(),
      generation_token: "token-running",
      watchdog_status: "lease_active",
    },
    run_state: {
      ...(asRecord(runningSnapshot.run_state) ?? {}),
      progress_phase: "Rendering report",
      detail: ["Recovered via Ollama backup after transient OpenAI report-writer failures."],
    },
  };

  const completedSnapshot: Record<string, unknown> = {
    ...recoveredSnapshot,
    report_generation_run: {
      ...(asRecord(recoveredSnapshot.report_generation_run) ?? {}),
      status: "complete",
      current_stage: "complete",
      detail: ["Report generation completed after fallback recovery."],
      runtime_event: "Recovered via Ollama backup after OpenAI retries were exhausted.",
      last_progress_at: new Date().toISOString(),
      active_operation: "complete",
      attempt_number: 0,
      attempt_started_at: null,
      attempt_deadline_at: null,
      watchdog_status: "healthy",
    },
    run_state: {
      ...(asRecord(recoveredSnapshot.run_state) ?? {}),
      status: "complete",
      progress_phase: "Report generation complete",
      detail: ["Report generation completed after fallback recovery."],
    },
    report_plan: {
      generated_at: "2026-03-26T07:00:00Z",
      archetype: "Operational Monitoring View",
      report_mode: "executive",
      story_title: "Recovered report",
      story_subtitle: "Background watch completed without a manual refresh.",
      narrative_goals: [],
      assumptions: [],
      sections: [],
    },
    computed_report_data: {
      metrics: [],
      visuals: [],
      sections: [],
      narrative_summary: [],
      formula_notes: [],
      caveats: [],
    },
    report_brief: {
      executive_thesis: "The report completed after automatic provider recovery.",
      audience_summary: "Background watch stayed attached while runtime recovery moved the writer to Ollama.",
      executive_summary: ["OpenAI retries were exhausted, then Ollama completed the draft in the background."],
      sections: [],
      strategy_provider: "ollama",
      strategy_model: "phi4:14b",
      strategy_retry_hint: "Recovered via Ollama backup after transient OpenAI errors.",
      strategy_retry_attempts: 3,
    },
    report_quality_check: {
      verdict: "warn",
      score: 0.86,
      summary: ["Automatic runtime failover completed and the report draft rendered."],
      issues: [],
      auto_fixes_applied: [],
      export_blocked: false,
    },
    rendered_report: {
      title_text: "Recovered report",
      subtitle: "Background watch completed without a manual refresh.",
      archetype: "Operational Monitoring View",
      export_ready: true,
      revision_count: 1,
      blocks: [],
      export_artifacts: [],
    },
    methodology: {
      provider_summary: ["Preferred provider: OpenAI gpt-5.4-mini.", "Effective provider: Ollama phi4:14b."],
      runtime_summary: ["Recovered via Ollama backup after OpenAI retries were exhausted."],
    },
  };

  let sessionFetchCount = 0;

  await seedPersistedSession(page, "session-background");
  await page.route(/\/api\/reference\/demo-datasets$/, async (route) => {
    await json(route, { datasets: [] });
  });
  await page.route(/\/api\/sessions\/session-background\/methodology$/, async (route) => {
    await json(route, completedSnapshot);
  });
  await page.route(/\/api\/sessions\/session-background\/report-status$/, async (route) => {
    sessionFetchCount += 1;
    if (sessionFetchCount === 3 || sessionFetchCount === 4) {
      await route.fulfill({
        status: 500,
        headers: {
          "content-type": "application/json",
          "access-control-allow-origin": "*",
        },
        body: JSON.stringify({ detail: "Recovered invalid report-generation stage from storage." }),
      });
      return;
    }
    if (sessionFetchCount === 5 || sessionFetchCount === 6) {
      await json(route, {
        session: completedSnapshot.session,
        run_state: recoveredSnapshot.run_state,
        report_generation_run: recoveredSnapshot.report_generation_run,
      });
      return;
    }
    if (sessionFetchCount >= 7) {
      await json(route, {
        session: completedSnapshot.session,
        run_state: completedSnapshot.run_state,
        report_generation_run: completedSnapshot.report_generation_run,
      });
      return;
    }
    await json(route, {
      session: runningSnapshot.session,
      run_state: runningSnapshot.run_state,
      report_generation_run: runningSnapshot.report_generation_run,
    });
  });
  await page.route(/\/api\/sessions\/session-background$/, async (route) => {
    await json(route, runningSnapshot);
  });

  await page.goto("/");
  await page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine/i }).click();
  await expect(page.getByText("AI report generation is running")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Background watch", { exact: true })).toBeVisible();
  await expect(page.getByText("Repairing Plan", { exact: true })).toBeVisible();

  const elapsedLocator = page.getByText(/^Elapsed \d+s$/).first();
  await expect(elapsedLocator).toBeVisible();
  await expect(
    page.getByText("Still generating. Session refresh is delayed: Recovered invalid report-generation stage from storage."),
  ).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Refresh delayed", { exact: true })).toBeVisible();

  const elapsedWhileDegraded = await elapsedLocator.textContent();
  await page.waitForTimeout(1_500);
  expect(await elapsedLocator.textContent()).not.toBe(elapsedWhileDegraded);

  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("heading", { name: "Recovered report" })).toBeVisible();
  await expect(page.getByText("Background watch completed without a manual refresh.")).toBeVisible();
});

test("report generation shows lease recovery instead of spinning forever", async ({ page }) => {
  test.setTimeout(45_000);
  const snapshots = buildMockSnapshots();
  const baseConfirmed = buildConfirmedContractSnapshot(
    buildDraftContractSnapshot(buildSemanticSnapshot(structuredClone(snapshots.completeRepair))),
  );
  const sessionRecord = asRecord(baseConfirmed.session) ?? {};
  const runStateRecord = asRecord(baseConfirmed.run_state) ?? {};
  const staleStartedAt = new Date(Date.now() - 360_000).toISOString();
  const leaseExpiredAt = new Date(Date.now() - 15_000).toISOString();
  const recoveryStartedAt = new Date(Date.now() - 2_000).toISOString();

  const runningSnapshot: Record<string, unknown> = {
    ...baseConfirmed,
    session: {
      ...sessionRecord,
      session_id: "session-lease-recovery",
      stage: "report_generating",
    },
    report_generation_run: {
      status: "running",
      started_at: staleStartedAt,
      current_stage: "drafting_report_brief",
      detail: ["OpenAI attempt 1 started."],
      preferred_provider: "openai",
      preferred_model: "gpt-5.4-mini",
      effective_provider: "openai",
      effective_model: "gpt-5.4-mini",
      runtime_event: "OpenAI attempt 1 started.",
      active_operation: "drafting_report_brief_openai",
      attempt_number: 1,
      attempt_started_at: staleStartedAt,
      attempt_deadline_at: leaseExpiredAt,
      generation_token: "stale-token",
      recovery_count: 0,
      watchdog_status: "lease_active",
      stale_reason: null,
      last_progress_at: staleStartedAt,
      last_stage_change_at: staleStartedAt,
      last_runtime_event_at: staleStartedAt,
    },
    run_state: {
      ...runStateRecord,
      module: "report",
      status: "running",
      progress_phase: "Drafting report brief",
      detail: ["Waiting on the OpenAI writer attempt."],
    },
  };

  const recoveringStatus = {
    session: runningSnapshot.session,
    run_state: {
      ...(asRecord(runningSnapshot.run_state) ?? {}),
      progress_phase: "Recovering report generation",
      detail: ["Recovering the report from the last durable checkpoint."],
    },
    report_generation_run: {
      ...(asRecord(runningSnapshot.report_generation_run) ?? {}),
      runtime_event: "Attempt exceeded lease, recovering from checkpoint.",
      active_operation: "recovering_from_checkpoint",
      attempt_number: 0,
      attempt_started_at: null,
      attempt_deadline_at: null,
      generation_token: "recovery-token",
      recovery_count: 1,
      watchdog_status: "recovering",
      stale_reason: "OpenAI attempt exceeded lease.",
      last_progress_at: recoveryStartedAt,
      last_runtime_event_at: recoveryStartedAt,
    },
  };

  const completedSnapshot: Record<string, unknown> = {
    ...runningSnapshot,
    report_generation_run: {
      ...(asRecord(recoveringStatus.report_generation_run) ?? {}),
      status: "complete",
      current_stage: "complete",
      runtime_event: "Recovered through the Ollama backup path after a temporary OpenAI outage.",
      effective_provider: "ollama",
      effective_model: "phi4:14b",
      watchdog_status: "healthy",
      active_operation: "complete",
      stale_reason: "OpenAI attempt exceeded lease.",
      last_progress_at: new Date().toISOString(),
    },
    run_state: {
      ...(asRecord(recoveringStatus.run_state) ?? {}),
      status: "complete",
      progress_phase: "Report generation complete",
      detail: ["Recovered report generation completed."],
    },
    report_plan: {
      generated_at: "2026-03-26T07:00:00Z",
      archetype: "Operational Monitoring View",
      report_mode: "analyst",
      story_title: "Lease recovery report",
      story_subtitle: "Recovered after a stale OpenAI attempt.",
      narrative_goals: [],
      assumptions: [],
      sections: [],
    },
    computed_report_data: {
      metrics: [],
      visuals: [],
      sections: [],
      narrative_summary: [],
      formula_notes: [],
      caveats: [],
    },
    report_brief: {
      executive_thesis: "The stalled OpenAI attempt was replaced by a recovered draft.",
      audience_summary: "The watchdog recovered from a stale writer attempt.",
      executive_summary: ["Lease recovery prevented an endless report-generation spinner."],
      sections: [],
      strategy_provider: "ollama",
      strategy_model: "phi4:14b",
      strategy_retry_hint: "Recovered from checkpoint after a stale OpenAI attempt.",
      strategy_retry_attempts: 1,
    },
    report_quality_check: {
      verdict: "warn",
      score: 0.83,
      summary: ["Watchdog recovery completed the draft after a stale writer attempt."],
      issues: [],
      auto_fixes_applied: [],
      export_blocked: false,
    },
    rendered_report: {
      title_text: "Lease recovery report",
      subtitle: "Recovered after a stale OpenAI attempt.",
      archetype: "Operational Monitoring View",
      export_ready: true,
      revision_count: 1,
      blocks: [],
      export_artifacts: [],
    },
    methodology: {
      provider_summary: ["Preferred provider: OpenAI gpt-5.4-mini.", "Effective provider: Ollama phi4:14b."],
      runtime_summary: ["Recovered from checkpoint after a stale OpenAI attempt."],
    },
  };

  let reportStatusCalls = 0;

  await seedPersistedSession(page, "session-lease-recovery");
  await page.route(/\/api\/reference\/demo-datasets$/, async (route) => {
    await json(route, { datasets: [] });
  });
  await page.route(/\/api\/sessions\/session-lease-recovery\/methodology$/, async (route) => {
    await json(route, completedSnapshot);
  });
  await page.route(/\/api\/sessions\/session-lease-recovery\/report-status$/, async (route) => {
    reportStatusCalls += 1;
    if (reportStatusCalls <= 4) {
      await json(route, recoveringStatus);
      return;
    }
    await json(route, {
      session: completedSnapshot.session,
      run_state: completedSnapshot.run_state,
      report_generation_run: completedSnapshot.report_generation_run,
    });
  });
  await page.route(/\/api\/sessions\/session-lease-recovery$/, async (route) => {
    await json(route, runningSnapshot);
  });

  await page.goto("/");
  await page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine/i }).click();
  await expect(page.getByText("AI report generation is running")).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Recovering", { exact: true })).toBeVisible({ timeout: 10_000 });
  await expect(page.getByText("Attempt exceeded lease, recovering from checkpoint.").first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Lease recovery report" })).toBeVisible({ timeout: 15_000 });
});

test("upload flow still supports custom CSV files", async ({ page }) => {
  const hydrationErrors = captureHydrationConsoleErrors(page);
  const dataset = path.resolve(
    __dirname,
    "..",
    "..",
    "fixtures",
    "golden-datasets",
    "messy_operations",
    "data.csv",
  );

  await page.goto("/");
  await page.getByLabel("Choose dataset").setInputFiles(dataset);
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible({ timeout: 30_000 });
  await Promise.race([
    page.getByText("Review the repair strategy", { exact: true }).waitFor({ state: "visible", timeout: 30_000 }),
    page
      .getByText("Repair strategist is unavailable or returned an invalid response.", { exact: true })
      .first()
      .waitFor({ state: "visible", timeout: 30_000 }),
  ]);
  await page.getByRole("button", { name: /Module 1 Analyze/i }).click();
  await expect(page.getByText("data.csv", { exact: true }).first()).toBeVisible();
  expect(hydrationErrors).toEqual([]);
});

test("xlsx upload recovers from profile failure and retries with workbook context", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  let shouldFailProfile = true;
  let currentSnapshot: Record<string, unknown> = structuredClone(snapshots.upload);

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => {
      currentSnapshot = structuredClone(snapshots.profile);
      return currentSnapshot;
    },
    onRepairPlanSuccess: () => {
      currentSnapshot = structuredClone(snapshots.repairPlan);
      return currentSnapshot;
    },
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    profileFailure: () => shouldFailProfile,
  });

  await page.goto("/");
  await openReferenceDatasetDisclosure(page);
  await expect(page.getByRole("button", { name: /Healthcare \(Recommended\)/i })).toBeVisible();

  await page.getByLabel("Choose dataset").setInputFiles({
    name: "synthetic_ehr_extract_5000_rows.xlsx",
    mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: Buffer.from("fake workbook bytes"),
  });

  await expect(page.getByText("Recovery ready")).toBeVisible();
  await expect(page.getByRole("button", { name: "EHR_Extract" }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "README" }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Data_Dictionary" }).first()).toBeVisible();
  await expect(page.getByTestId("retry-profile")).toBeVisible();

  shouldFailProfile = false;
  await page.getByTestId("retry-profile").click();
  await expect(page.getByTestId("repair-page-strategy")).toBeVisible();
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible();
});

test("repair strategist blocked flow exposes module-local retry state", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  let currentSnapshot: Record<string, unknown> = structuredClone(snapshots.upload);
  let shouldFailRepairPlan = true;

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => {
      currentSnapshot = structuredClone(snapshots.profile);
      return currentSnapshot;
    },
    onRepairPlanSuccess: () => {
      currentSnapshot = structuredClone(snapshots.repairPlan);
      return currentSnapshot;
    },
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    repairPlanFailure: () => shouldFailRepairPlan,
  });

  await page.goto("/");
  const repairPlanFailureResponse = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/repair-plan") &&
      response.request().method() === "POST" &&
      response.status() === 400,
  );
  await page.getByLabel("Choose dataset").setInputFiles({
    name: "strategist-blocked.xlsx",
    mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: Buffer.from("fake workbook bytes"),
  });
  await repairPlanFailureResponse;

  const retryRepairStrategist = page
    .locator('[data-testid="retry-repair-strategist"], [data-testid="retry-repair-strategist-banner"]')
    .first();
  await expect(
    page.getByText("Repair strategist is unavailable or returned an invalid response.", { exact: true }).first(),
  ).toBeVisible();
  await expect(page.getByText("Internal Server Error")).toHaveCount(0);
  await expect(retryRepairStrategist).toBeVisible();

  shouldFailRepairPlan = false;
  await retryRepairStrategist.click();
  await expect(page.getByTestId("repair-page-strategy")).toBeVisible();
});

test("cold start restores the prior session but lands on Module 1 without hydration warnings", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.completeRepair);
  const hydrationErrors = captureHydrationConsoleErrors(page);

  await seedPersistedSession(page, "session-upload");
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
  });

  await page.goto("/");

  await expect(page.getByLabel("Choose dataset")).toBeVisible();
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toHaveCount(0);

  await page.waitForTimeout(250);
  await expect(page.getByLabel("Choose dataset")).toBeVisible();

  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  expect(hydrationErrors).toEqual([]);
});

test("reload with partial module 2 proof keeps module 3 locked", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.partialProof);

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
  });

  await page.goto("/");
  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await page.getByTestId("repair-page-proof_preview").click();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByText("Readiness reasons", { exact: true })).toBeVisible();
  await expect(page.getByTestId("continue-to-report")).toBeDisabled();
  await expect(page.getByTestId("build-working-layer-sticky")).toBeVisible();
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();
});

test("working-layer residual risks render duplicate low-confidence notes without React key warnings", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.completeRepair);
  const residualRiskSummary = asRecord(currentSnapshot.residual_risk_summary);
  if (!residualRiskSummary) {
    throw new Error("Expected residual risk summary in mocked repair snapshot.");
  }

  residualRiskSummary.summary = ["Low-confidence repair notes remain reviewable after the working-layer build."];
  residualRiskSummary.items = [
    {
      code: "low_confidence_repair",
      severity: "warning",
      title: "Low-confidence repair note",
      description: "First uncertain repair note for payer cleanup.",
      affected_fields: ["payor"],
    },
    {
      code: "low_confidence_repair",
      severity: "warning",
      title: "Low-confidence repair note",
      description: "Second uncertain repair note for chief complaint cleanup.",
      affected_fields: ["chief_complaint"],
    },
  ];

  const duplicateKeyErrors: string[] = [];
  page.on("console", (message) => {
    if (message.type() !== "error") {
      return;
    }
    const text = message.text();
    if (/Encountered two children with the same key/i.test(text)) {
      duplicateKeyErrors.push(text);
    }
  });

  await seedPersistedSession(page, "session-upload");
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
  });

  await page.goto("/");
  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await page.getByTestId("repair-page-working_layer").click();

  await expect(page.getByText("Residual risk review", { exact: true })).toBeVisible();
  await expect(page.getByText("Low-confidence repair note: First uncertain repair note for payer cleanup.")).toBeVisible();
  await expect(page.getByText("Low-confidence repair note: Second uncertain repair note for chief complaint cleanup.")).toBeVisible();
  await expect(page.getByText("First uncertain repair note for payer cleanup.", { exact: true })).toBeVisible();
  await expect(page.getByText("Second uncertain repair note for chief complaint cleanup.", { exact: true })).toBeVisible();
  expect(duplicateKeyErrors).toEqual([]);
});

async function installCompletionRoutes(page: Page, initialSnapshot: Record<string, unknown>) {
  let mockedSnapshot = structuredClone(initialSnapshot);
  const initialReportQualityCheck = asRecord(mockedSnapshot.report_quality_check);
  const initialRenderedReport = asRecord(mockedSnapshot.rendered_report);

  if (initialReportQualityCheck || initialRenderedReport) {
    mockedSnapshot = {
      ...mockedSnapshot,
      report_quality_check: initialReportQualityCheck
        ? {
            ...initialReportQualityCheck,
            verdict: initialReportQualityCheck.verdict === "fail" ? "warn" : initialReportQualityCheck.verdict,
            export_blocked: false,
          }
        : mockedSnapshot.report_quality_check,
      rendered_report: initialRenderedReport
        ? {
            ...initialRenderedReport,
            export_ready: true,
          }
        : mockedSnapshot.rendered_report,
    };
  }

  await page.route(/\/api\/sessions\/[^/]+\/refine$/, async (route) => {
    const payload = JSON.parse(route.request().postData() ?? "{}") as {
      instruction?: string;
      scope?: string;
    };
    const instruction = payload.instruction ?? "Tighten the summary for executives and emphasize SLA risk.";
    const renderedReport = asRecord(mockedSnapshot.rendered_report);
    const reportQualityCheck = asRecord(mockedSnapshot.report_quality_check);
    const exportBlocked = Boolean(reportQualityCheck?.export_blocked);
    const refinementHistory = asObjectArray(mockedSnapshot.refinement_history);
    const blocks = asObjectArray(renderedReport?.blocks).map((block) => ({ ...block }));
    const summaryBlock = blocks.find((block) => block.kind === "summary" || block.kind === "section_summary");
    const summaryBody = asRecord(summaryBlock?.body);

    if (summaryBody) {
      summaryBody.paragraphs = [
        instruction,
        "The renderer kept the computed KPI values intact while shifting the written emphasis for the selected scope.",
      ];
    }

    mockedSnapshot = {
      ...mockedSnapshot,
      rendered_report: {
        ...(renderedReport ?? {}),
        revision_count: Number(renderedReport?.revision_count ?? 0) + 1,
        export_ready: !exportBlocked,
        export_artifacts: [],
        blocks,
      },
      refinement_history: [
        ...refinementHistory,
        {
          instruction,
          scope: payload.scope ?? "summary",
          recomputed: false,
          result_summary: ["Summary emphasis updated without changing deterministic metrics."],
          created_at: "2026-03-15T11:00:00Z",
        },
      ],
      methodology: buildMethodologySnapshot({
        snapshot: mockedSnapshot,
        refinementInstruction: instruction,
        exportArtifacts: [],
        evaluationSummary: [],
        evaluationOutcomes: [],
      }),
    };

    await json(route, mockedSnapshot);
  });

  await page.route(/\/api\/sessions\/[^/]+\/export\/html$/, async (route) => {
    const exportArtifacts = [
      ...asObjectArray(asRecord(mockedSnapshot.rendered_report)?.export_artifacts),
      {
        format: "html",
        file_path: "output/html/session-report.html",
        file_name: "session-report.html",
        mime_type: "text/html",
        size_bytes: 18240,
        created_at: "2026-03-15T11:05:00Z",
      },
    ];

    mockedSnapshot = {
      ...mockedSnapshot,
      rendered_report: {
        ...(asRecord(mockedSnapshot.rendered_report) ?? {}),
        export_ready: true,
        export_artifacts: exportArtifacts,
      },
      methodology: buildMethodologySnapshot({
        snapshot: mockedSnapshot,
        refinementInstruction: latestRefinementInstruction(mockedSnapshot),
        exportArtifacts,
        evaluationSummary: stringArray(asRecord(mockedSnapshot.evaluation_results)?.summary),
        evaluationOutcomes: asObjectArray(asRecord(mockedSnapshot.evaluation_results)?.outcomes),
      }),
    };

    await route.fulfill({
      status: 200,
      headers: {
        "content-type": "text/html",
        "content-disposition": 'attachment; filename="session-report.html"',
      },
      body: "<html><body><h1>Session report</h1></body></html>",
    });
  });

  await page.route(/\/api\/sessions\/[^/]+\/export\/pdf$/, async (route) => {
    const exportArtifacts = [
      ...asObjectArray(asRecord(mockedSnapshot.rendered_report)?.export_artifacts),
      {
        format: "pdf",
        file_path: "output/pdf/session-report.pdf",
        file_name: "session-report.pdf",
        mime_type: "application/pdf",
        size_bytes: 52344,
        created_at: "2026-03-15T11:06:00Z",
      },
    ];

    mockedSnapshot = {
      ...mockedSnapshot,
      rendered_report: {
        ...(asRecord(mockedSnapshot.rendered_report) ?? {}),
        export_ready: true,
        export_artifacts: exportArtifacts,
      },
      methodology: buildMethodologySnapshot({
        snapshot: mockedSnapshot,
        refinementInstruction: latestRefinementInstruction(mockedSnapshot),
        exportArtifacts,
        evaluationSummary: stringArray(asRecord(mockedSnapshot.evaluation_results)?.summary),
        evaluationOutcomes: asObjectArray(asRecord(mockedSnapshot.evaluation_results)?.outcomes),
      }),
    };

    await route.fulfill({
      status: 200,
      headers: {
        "content-type": "application/pdf",
        "content-disposition": 'attachment; filename="session-report.pdf"',
      },
      body: Buffer.from("%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF"),
    });
  });

  await page.route(/\/api\/sessions\/[^/]+\/evaluate$/, async (route) => {
    const outcomes = [
      {
        case_id: "render-archetype",
        passed: true,
        notes: ["Operational Monitoring View rendered with the expected chart and evidence table."],
      },
      {
        case_id: "export-ready",
        passed: true,
        notes: ["HTML and PDF export artifacts were recorded on the rendered report."],
      },
    ];
    const summary = ["Validation pack passed for planning, rendering, and export readiness."];

    mockedSnapshot = {
      ...mockedSnapshot,
      evaluation_results: {
        suite_name: "golden-dataset-checks",
        generated_at: "2026-03-15T11:07:00Z",
        outcomes,
        summary,
      },
      methodology: buildMethodologySnapshot({
        snapshot: mockedSnapshot,
        refinementInstruction: latestRefinementInstruction(mockedSnapshot),
        exportArtifacts: asObjectArray(asRecord(mockedSnapshot.rendered_report)?.export_artifacts),
        evaluationSummary: summary,
        evaluationOutcomes: outcomes,
      }),
    };

    await json(route, mockedSnapshot);
  });

  await page.route(/\/api\/sessions\/[^/]+\/methodology$/, async (route) => {
    await json(route, mockedSnapshot);
  });
}

async function installMockWorkflowRoutes(
  page: Page,
  {
    currentSnapshot,
    onCreateSession,
    onFetchSession,
    onProfileSuccess,
    onRepairPlanSuccess,
    onApproveRepairs,
    onReportContractConfirm,
    onWorkingLayerPreview,
    profileFailure,
    repairPlanFailure,
  }: {
    currentSnapshot: () => Record<string, unknown>;
    onCreateSession: () => Record<string, unknown>;
    onFetchSession: () => Record<string, unknown>;
    onProfileSuccess: () => Record<string, unknown>;
    onRepairPlanSuccess: () => Record<string, unknown>;
    onApproveRepairs?: (payload: Record<string, unknown>) => Record<string, unknown>;
    onReportContractConfirm?: (payload: Record<string, unknown>) => Record<string, unknown>;
    onWorkingLayerPreview?: (requestUrl: URL) => Record<string, unknown>;
    profileFailure?: () => boolean;
    repairPlanFailure?: () => boolean;
  },
) {
  let snapshotOverride: Record<string, unknown> | null = null;
  const activeSnapshot = () => snapshotOverride ?? currentSnapshot();

  await page.route(/\/api\/reference\/demo-datasets$/, async (route) => {
    await json(route, { datasets: [] });
  });

  await page.route(/\/api\/sessions$/, async (route) => {
    snapshotOverride = onCreateSession();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+$/, async (route) => {
    const nextSnapshot = onFetchSession();
    snapshotOverride = {
      ...activeSnapshot(),
      ...nextSnapshot,
    };
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/upload$/, async (route) => {
    snapshotOverride = activeSnapshot();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/profile$/, async (route) => {
    if (profileFailure?.()) {
      await route.fulfill({
        status: 400,
        headers: { "content-type": "application/json", "access-control-allow-origin": "*" },
        body: JSON.stringify({ detail: "Workbook parse failed on the selected sheet. Retry with a different sheet." }),
      });
      return;
    }

    snapshotOverride = onProfileSuccess();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/repair-plan$/, async (route) => {
    if (repairPlanFailure?.()) {
      await route.fulfill({
        status: 400,
        headers: { "content-type": "application/json", "access-control-allow-origin": "*" },
        body: JSON.stringify({ detail: "Repair strategist unavailable." }),
      });
      return;
    }

    snapshotOverride = onRepairPlanSuccess();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/repair-approval$/, async (route) => {
    const payload = JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>;
    snapshotOverride = onApproveRepairs ? onApproveRepairs(payload) : activeSnapshot();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/semantic-model$/, async (route) => {
    snapshotOverride = buildSemanticSnapshot(activeSnapshot());
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/report-intent\/draft$/, async (route) => {
    const payload = JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>;
    const prompt = typeof payload.prompt === "string" ? payload.prompt : "";
    const followUpAnswers = asRecord(payload.follow_up_answers) ?? {};
    snapshotOverride = buildDraftContractSnapshot(buildSemanticSnapshot(activeSnapshot()), {
      prompt,
      followUpAnswers,
    });
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/report-storyboard\/confirm$/, async (route) => {
    const payload = JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>;
    snapshotOverride = onReportContractConfirm
      ? onReportContractConfirm(payload)
      : buildConfirmedContractSnapshot(buildDraftContractSnapshot(buildSemanticSnapshot(activeSnapshot())));
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/working-layer\/preview(?:\?.*)?$/, async (route) => {
    const requestUrl = new URL(route.request().url());
    await json(
      route,
      onWorkingLayerPreview ? onWorkingLayerPreview(requestUrl) : (asRecord(activeSnapshot().working_layer_preview) ?? {}),
    );
  });

  await page.route(/\/api\/sessions\/[^/]+\/working-layer\/download$/, async (route) => {
    await route.fulfill({
      status: 200,
      headers: {
        "content-type": "text/csv",
        "content-disposition": 'attachment; filename="working-layer.csv"',
        "access-control-allow-origin": "*",
      },
      body: "ticket_id,phone,plan_name\nINC-001,5551234567,COMMERCIAL PRIME\nINC-002,5559872222,COMMERCIAL PRIME\n",
    });
  });
}

function buildMockSnapshots() {
  const upload = {
    session: {
      session_id: "session-upload",
      stage: "uploaded",
      preferred_domain: "healthcare",
      domain_locked_by_user: true,
      selected_sheet: "EHR_Extract",
      supporting_sheets: ["README", "Data_Dictionary"],
      raw_upload_available: true,
      cleaned_dataset_available: false,
    },
    ingestion_preview: {
      file_type: "xlsx",
      selected_sheet: "EHR_Extract",
      suggested_data_sheet: "EHR_Extract",
      supporting_sheets: ["README", "Data_Dictionary"],
      available_sheets: [
        { name: "README", role: "metadata", score: 0.12 },
        { name: "EHR_Extract", role: "data", score: 0.98, recommended: true },
        { name: "Data_Dictionary", role: "supporting", score: 0.25 },
      ],
      sheet_selection_confidence: "high",
      parse_warnings: ["Workbook contains supporting metadata sheets.", "Preview selected the EHR_Extract data sheet."],
      profileable: true,
      blocked: false,
    },
    run_state: {
      module: "upload",
      status: "needs_retry",
      retry_hint: "Select the EHR_Extract sheet before retrying profile.",
      detail: ["Workbook parse context is available."],
    },
  };

  const profile = {
    ...upload,
    session: {
      ...upload.session,
      stage: "profiled",
      cleaned_dataset_available: false,
    },
    profile: {
      dataset_name: "synthetic_ehr_extract_5000_rows.xlsx",
      row_count: 5000,
      column_count: 55,
      preferred_domain: "healthcare",
      extract_family: "encounter_adt",
      row_meaning: "one row per encounter",
      domain_hypothesis_labels: ["healthcare", "encounter-centric", "clinical-revenue-cycle"],
      ingestion_audit: {
        file_type: "xlsx",
        selected_sheet: "EHR_Extract",
        suggested_data_sheet: "EHR_Extract",
        supporting_sheets: ["README", "Data_Dictionary"],
        available_sheets: upload.ingestion_preview?.available_sheets,
        header_confidence: "high",
        detected_table_shape: "single_table",
      },
      readiness_decision: {
        status: "ready_with_caveats",
        reasons: ["The workbook looks like an encounter-centric healthcare extract."],
      },
      dataset_summary: {
        candidate_measures: ["a1c_pct", "heart_rate", "length_of_stay_days"],
        candidate_time_fields: ["admit_datetime", "discharge_datetime", "dob"],
        candidate_keys: ["encounter_id", "patient_id"],
        top_opportunities: ["Repair formatting drift before modeling."],
        null_burden: { null_cell_ratio: 0.18 },
      },
      confidence_summary: {
        inferred_hypotheses: ["The README and dictionary support the data-sheet choice."],
        observed_facts: ["55 columns across 5,000 rows were detected."],
      },
      quality_findings: [{ title: "Phone formatting drift" }, { title: "Excel serial dates" }],
      issues: [{ title: "Sparse DRG fields" }],
      repair_handoff: {
        safe_recommendations: [{ description: "Normalize phone formatting." }],
        review_required: [{ description: "Review plan-name normalization." }],
      },
      operator_brief: ["This workbook should be repaired as a healthcare extract."],
      field_profiles: [
        {
          name: "encounter_id",
          normalized_name: "encounter_id",
          confidence: "high",
          semantic_role: "candidate_key",
          null_ratio: 0,
        },
        {
          name: "admit_datetime",
          normalized_name: "admit_datetime",
          confidence: "high",
          semantic_role: "time",
          null_ratio: 0.01,
        },
        {
          name: "payer",
          normalized_name: "payer",
          confidence: "medium",
          semantic_role: "dimension",
          null_ratio: 0.02,
        },
      ],
      fields: [],
      canonical_fields: [],
      confidence: "high",
      profile_generated_at: "2026-03-23T12:00:00Z",
      generated_at: "2026-03-23T12:00:00Z",
    },
  };

  const repairAction = {
    action_id: "normalize_phone",
    kind: "phone_normalization",
    description: "Normalize phone formatting",
    rationale: "Standardizes phone numbers for downstream contact and dedupe logic.",
    target_field: "phone",
    requires_review: false,
    confidence: "high",
    preview_before_examples: ["(555) 123-4567", "555.987.2222"],
    preview_after_examples: ["5551234567", "5559872222"],
    preview_rows_affected: 1400,
    preview_rows_unchanged: 3600,
    preview_parse_success_before: 0.72,
    preview_parse_success_after: 0.99,
    preview_mapping_summary: [{ from_value: "(555) 123-4567", to_value: "5551234567", count: 600 }],
    residual_invalid_estimate: 12,
    downstream_impact: "Improves matching and working-layer consistency.",
    recommended: true,
  };

  const reviewAction = {
    action_id: "normalize_plan_name",
    kind: "categorical_standardization",
    description: "Normalize plan-name variants",
    rationale: "Aligns payer plan labels without changing high-sensitivity coverage logic automatically.",
    target_field: "plan_name",
    requires_review: true,
    confidence: "medium",
    preview_before_examples: ["Commercial prime", "COMMERCIAL-PRIME"],
    preview_after_examples: ["COMMERCIAL PRIME", "COMMERCIAL PRIME"],
    preview_rows_affected: 860,
    preview_rows_unchanged: 4140,
    preview_parse_success_before: 0.65,
    preview_parse_success_after: 0.96,
    preview_mapping_summary: [{ from_value: "Commercial prime", to_value: "COMMERCIAL PRIME", count: 520 }],
    residual_invalid_estimate: 48,
    downstream_impact: "Improves cohort grouping, but the operator should confirm the canonical plan labels.",
    recommended: false,
  };

  const repairPlan = {
    ...profile,
    repair_plan: {
      generated_at: "2026-03-23T12:05:00Z",
      strategy_status: "ready",
      strategy_provider: "openai",
      strategy_model: "gpt-5.4-mini",
      preferred_strategy_provider: "ollama",
      preferred_strategy_model: "phi4:14b",
      strategy_fallback_reason: "Ollama model 'phi4:14b' is not installed. Available models: []",
      strategy_retry_hint:
        "OpenAI handled this run. Install phi4:14b in Ollama or run scripts/setup-openai.ps1 to make OpenAI the saved default.",
      strategy_summary: [
        "Module 2 preferred ollama phi4:14b, but used openai gpt-5.4-mini for this run.",
        "Normalize the encounter extract and keep coded fields protected.",
      ],
      repair_themes: ["date normalization", "phone normalization"],
      summary: ["Selected repairs will create a trustworthy working layer."],
      warnings: ["Review plan-name normalization before approving."],
      low_confidence_notes: ["Plan names remain intentionally reviewable."],
      quality_score_before: 0.61,
      quality_score_after_estimate: 0.9,
      actions: [repairAction, reviewAction],
    },
  };

  const completeRepair = {
    ...repairPlan,
    session: {
      ...profile.session,
      stage: "repair_approved",
      cleaned_dataset_available: true,
    },
    cleaned_dataset: {
      version_id: "working-layer-v1",
      cleaned_path: "output/cleaned/working-layer.csv",
      row_count: 5000,
      column_count: 55,
      readiness: "ready",
    },
    repair_execution_receipt: {
      generated_at: "2026-03-23T12:10:00Z",
      approved_action_ids: ["normalize_phone"],
      applied_action_ids: ["normalize_phone"],
      deferred_action_ids: ["normalize_plan_name"],
      skipped_action_ids: [],
      total_rows: 5000,
      summary: ["The working layer was created successfully.", "Plan-name normalization was deferred into residual risk."],
      entries: [
        {
          action_id: "normalize_phone",
          kind: "phone_normalization",
          description: "Normalize phone formatting",
          status: "applied",
          requires_review: false,
          operator_decision: "apply",
          approved: true,
          field_name: "phone",
          rows_changed: 1400,
          rows_unchanged: 3600,
          before_examples: ["(555) 123-4567"],
          after_examples: ["5551234567"],
          parse_success_before: 0.72,
          parse_success_after: 0.99,
          residual_invalid_count: 12,
          final_working_type: "string",
          downstream_impact: "Improves matching and working-layer consistency.",
          mapping_summary: [{ from_value: "(555) 123-4567", to_value: "5551234567", count: 600 }],
        },
        {
          action_id: "normalize_plan_name",
          kind: "categorical_standardization",
          description: "Normalize plan-name variants",
          status: "deferred",
          requires_review: true,
          operator_decision: "defer",
          approved: false,
          field_name: "plan_name",
          rows_changed: 0,
          rows_unchanged: 5000,
          before_examples: ["Commercial prime"],
          after_examples: ["COMMERCIAL PRIME"],
          parse_success_before: 0.65,
          parse_success_after: 0.96,
          residual_invalid_count: 48,
          final_working_type: "string",
          downstream_impact: "Plan-name drift remains visible until a later operator decision.",
          mapping_summary: [{ from_value: "Commercial prime", to_value: "COMMERCIAL PRIME", count: 520 }],
        },
      ],
    },
    working_layer_summary: {
      version_id: "working-layer-v1",
      row_count: 5000,
      column_count: 55,
      summary: ["The working layer is ready for semantic modeling.", "Deferred plan-name variants remain flagged for review."],
      schema_diff: ["phone normalized", "date parsing stabilized"],
      protected_fields: ["encounter_id", "patient_id"],
      excluded_fields: ["raw_phone_extension"],
      modeling_safe_fields: ["admit_datetime", "discharge_datetime", "length_of_stay_days"],
      restricted_fields: ["drg_code"],
      fields: [],
    },
    working_layer_preview: {
      title: "Cleaned dataset preview",
      session_id: "session-upload",
      cleaned_dataset_version_id: "working-layer-v1",
      row_count: 5000,
      changed_row_count: 2,
      sample_size: 3,
      truncated: true,
      null_export_behavior: "blank_csv",
      sample_strategy: "Changed rows are sampled first, followed by unchanged context rows.",
      mode: "all",
      active_action_id: null,
      active_field_name: null,
      empty_reason: null,
      visible_columns: ["ticket_id", "phone", "plan_name", "guar_typ"],
      rows: [
        {
          row_index: 0,
          changed: true,
          changed_fields: ["phone", "payor", "guar_typ"],
          action_ids: ["normalize_phone"],
          values: {
            ticket_id: "INC-001",
            phone: "5551234567",
            plan_name: "COMMERCIAL PRIME",
            payor: "Blue Cross",
            st: "CA",
            guar_typ: null,
          },
        },
        {
          row_index: 1,
          changed: true,
          changed_fields: ["phone", "payor"],
          action_ids: ["normalize_phone"],
          values: {
            ticket_id: "INC-002",
            phone: "5559872222",
            plan_name: "COMMERCIAL PRIME",
            payor: "UnitedHealthcare",
            st: "FL",
            guar_typ: "Self",
          },
        },
        {
          row_index: 2,
          changed: false,
          changed_fields: [],
          action_ids: [],
          values: {
            ticket_id: "INC-003",
            phone: "5554441111",
            plan_name: "Self Pay",
            payor: "Kaiser Permanente",
            st: "OR",
            guar_typ: "Spouse",
          },
        },
      ],
      action_filters: [
        { key: "normalize_phone", label: "Normalize phone formatting", count: 2 },
      ],
      field_filters: [
        { key: "phone", label: "phone", count: 2 },
        { key: "payor", label: "payor", count: 2 },
        { key: "guar_typ", label: "guar_typ", count: 1 },
      ],
      deferred_action_ids: ["normalize_plan_name"],
      deferred_summary: ["Plan-name normalization is deferred and remains visible in residual risk."],
      generated_at: "2026-03-23T12:10:30Z",
    },
    residual_risk_summary: {
      summary: ["Review-required plan-name normalization still needs human approval."],
      items: [
        {
          code: "plan_name_drift",
          title: "Plan name drift",
          description: "Payer labels are still intentionally reviewable.",
          severity: "warning",
          affected_fields: ["plan_name"],
        },
      ],
    },
    modeling_readiness: {
      status: "ready_with_caveats",
      reasons: ["The proof package is complete and the working layer is ready for Module 3 with caveats."],
    },
  };

  const partialProof = {
    ...repairPlan,
    session: {
      ...profile.session,
      stage: "repair_approved",
      cleaned_dataset_available: true,
    },
    cleaned_dataset: completeRepair.cleaned_dataset,
    repair_execution_receipt: {
      ...completeRepair.repair_execution_receipt,
      summary: ["Execution finished, but the proof package is incomplete."],
    },
    working_layer_preview: completeRepair.working_layer_preview,
    residual_risk_summary: completeRepair.residual_risk_summary,
    run_state: {
      module: "repair",
      status: "needs_retry",
      retry_hint: "Refresh the proof package before moving to Module 3.",
      detail: ["Proof is missing the working layer summary and readiness decision."],
    },
  };

  return {
    upload,
    profile,
    repairPlan,
    completeRepair,
    partialProof,
  };
}

function buildSemanticSnapshot(snapshot: Record<string, unknown>): Record<string, unknown> {
  return {
    ...snapshot,
    semantic_model: {
      entity_name: "incident_operations",
      grain: "one row per incident",
      measures: [
        { name: "open_incidents", description: "Open incident count" },
        { name: "breach_rate", description: "Share of incidents breaching SLA" },
      ],
      dimensions: [
        { name: "queue", description: "Assigned support queue" },
        { name: "severity", description: "Incident severity" },
      ],
      time_fields: [{ name: "opened_at", description: "Incident open timestamp" }],
      kpi_candidates: [
        { name: "Open incidents", description: "Count of currently open incidents" },
        { name: "SLA breach rate", description: "Share of incidents breaching the SLA target" },
      ],
      assumptions: ["Incident rows are safe to summarize by queue and over time."],
      warnings: ["Deferred plan-name cleanup remains outside the working-layer contract."],
      generated_at: "2026-03-25T06:45:00Z",
    },
  };
}

function buildDraftContractSnapshot(
  snapshot: Record<string, unknown>,
  options?: {
    prompt?: string;
    followUpAnswers?: Record<string, unknown>;
  },
): Record<string, unknown> {
  const prompt =
    options?.prompt?.trim() ||
    "Track open incidents, SLA risk, and queue-level pressure for operations review.";
  const followUpQuestion = "Should the report focus on the current backlog or the weekly trend?";
  const storyboardBlocks = [
    {
      block_id: "ops-backlog",
      title: "Queue backlog and SLA watch",
      question_answered: "Which queue is carrying the highest backlog and SLA pressure?",
      primary_measure: "open_incidents",
      comparison_measure: "breach_rate",
      grouping_dimension: "queue",
      time_field: "opened_at",
      recommended_visual: "line_chart",
      selection_reason: "Operational queue pressure should be monitored over time with a direct backlog and breach view.",
      status: "draft",
    },
  ];
  const followUpAnswers = {
    [followUpQuestion]: String(options?.followUpAnswers?.[followUpQuestion] ?? ""),
  };

  return {
    ...snapshot,
    report_intent: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      raw_prompt: prompt,
      operator_question: prompt,
      decision_summary: "Which queue is driving backlog growth and breach risk?",
      audience: "operator",
      analysis_type: "monitoring",
      what_i_heard: [
        "Track open incidents and breach risk by queue.",
        "Keep the focus on current operational pressure rather than a generic summary.",
      ],
      what_will_be_built: [
        "A queue-level backlog and SLA section with evidence.",
      ],
      what_still_needs_your_answer: [followUpQuestion],
      semantic_model_explainer:
        "The semantic model interprets the cleaned working layer so Module 4 only counts, groups, and trends safe fields.",
      quality_notes: [
        "Drafted from working-layer-safe fields only.",
        "Queue and time were selected because the prompt is operational.",
      ],
      strategy_provider: "ollama",
      strategy_model: "phi4:14b",
    },
    report_storyboard: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      story_title: "Queue risk and backlog watch",
      subtitle: "Current backlog with weekly trend context.",
      entity_name: "incident_operations",
      grain: "one row per incident",
      blocks: storyboardBlocks,
      follow_up_questions: [followUpQuestion],
      follow_up_answers: followUpAnswers,
      caveats: ["Deferred plan-name cleanup remains outside the reporting scope."],
      quality_notes: [
        "Drafted from working-layer-safe fields only.",
        "Queue and time were selected because the prompt is operational.",
      ],
    },
    report_contract: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      entity_name: "incident_operations",
      grain: "one row per incident",
      safe_fields: ["queue", "opened_at", "open_incidents", "breach_rate", "severity"],
      business_question: "Where is incident backlog growing, and which queue carries the highest SLA risk?",
      decision_summary: "Which queue is driving backlog growth and breach risk?",
      audience: "operator",
      analysis_type: "monitoring",
      recommended_archetype: "Operational Monitoring View",
      primary_measure: "open_incidents",
      comparison_measure: "breach_rate",
      primary_dimension: "queue",
      primary_time_field: "opened_at",
      what_i_heard: [
        "Track open incidents and breach risk by queue.",
        "Keep the focus on current operational pressure rather than a generic summary.",
      ],
      what_will_be_built: ["A queue-level backlog and SLA section with evidence."],
      what_still_needs_your_answer: [followUpQuestion],
      analysis_blocks: storyboardBlocks,
      follow_up_questions: [followUpQuestion],
      follow_up_answers: followUpAnswers,
      caveats: ["Deferred plan-name cleanup remains outside the reporting scope."],
      strategy_provider: "ollama",
      strategy_model: "phi4:14b",
      quality_notes: ["Drafted from working-layer-safe fields only.", "Queue and time were selected because the prompt is operational."],
      raw_prompt: prompt,
    },
    intent_brief: {
      business_question: "Where is incident backlog growing, and which queue carries the highest SLA risk?",
      audience: "operator",
      analysis_type: "monitoring",
      narrative_direction: "Highlight backlog and SLA risk by queue over time.",
      success_criteria: ["Surface the highest-risk queue.", "Show whether backlog is stabilizing or growing."],
      caveats: ["Deferred plan-name cleanup remains outside scope."],
      follow_up_questions: [followUpQuestion],
      follow_up_answers: {
        [followUpQuestion]: String(options?.followUpAnswers?.[followUpQuestion] ?? ""),
      },
      prompt,
    },
    run_state: {
      module: "intent",
      status: "complete",
      progress_phase: "Drafting report contract",
      report_contract_status: "draft",
      detail: ["Module 3 drafted a report contract from semantic candidates and the working layer."],
    },
  };
}

function buildConfirmedContractSnapshot(snapshot: Record<string, unknown>): Record<string, unknown> {
  const reportContract = asRecord(snapshot.report_contract) ?? {};
  const reportIntent = asRecord(snapshot.report_intent) ?? {};
  const reportStoryboard = asRecord(snapshot.report_storyboard) ?? {};
  const intentBrief = asRecord(snapshot.intent_brief) ?? {};

  return {
    ...snapshot,
    report_intent: {
      ...reportIntent,
      status: "confirmed",
      generated_at: (reportIntent.generated_at as string | undefined) ?? "2026-03-25T06:51:00Z",
      what_still_needs_your_answer: [],
    },
    report_storyboard: {
      ...reportStoryboard,
      status: "confirmed",
      generated_at: (reportStoryboard.generated_at as string | undefined) ?? "2026-03-25T06:51:00Z",
      follow_up_questions: [],
    },
    report_contract: {
      ...reportContract,
      status: "confirmed",
      generated_at: (reportContract.generated_at as string | undefined) ?? "2026-03-25T06:51:00Z",
      what_still_needs_your_answer: [],
    },
    intent_brief: {
      ...intentBrief,
      prompt:
        typeof reportContract.raw_prompt === "string"
          ? reportContract.raw_prompt
          : typeof intentBrief.prompt === "string"
            ? intentBrief.prompt
            : "",
    },
    run_state: {
      module: "contract",
      status: "complete",
      progress_phase: "Storyboard confirmed",
      report_contract_status: "confirmed",
      detail: ["The report storyboard is confirmed and Module 4 is unlocked."],
    },
  };
}

function buildMethodologySnapshot({
  snapshot,
  refinementInstruction,
  exportArtifacts,
  evaluationSummary,
  evaluationOutcomes,
}: {
  snapshot: Record<string, unknown>;
  refinementInstruction: string | null;
  exportArtifacts: Record<string, unknown>[];
  evaluationSummary: string[];
  evaluationOutcomes: Record<string, unknown>[];
}) {
  const computedReport = asRecord(snapshot.computed_report_data);

  return {
    ...(asRecord(snapshot.methodology) ?? {}),
    refinement_summary: refinementInstruction ? ["1 scoped refinement request recorded."] : [],
    refinement_history: refinementInstruction
      ? [`Mar 15, 11:00 AM | Wording only Summary: ${refinementInstruction}`]
      : [],
    export_summary: exportArtifacts.map(
      (artifact) =>
        `${String(asRecord(artifact)?.file_name ?? "artifact")} recorded as ${String(asRecord(artifact)?.format ?? "file").toUpperCase()}.`,
    ),
    evaluation_summary: [
      ...evaluationSummary,
      ...evaluationOutcomes.map(
        (outcome) => `${String(outcome.case_id ?? "case")}: ${outcome.passed ? "Passed" : "Needs review"}.`,
      ),
    ],
    formula_drilldown:
      computedReport != null
        ? [
            "Open incidents = SUM(open_incidents) grouped by day.",
            "SLA breach rate = AVG(breach_rate) grouped by queue and day.",
          ]
        : [],
  };
}

function latestRefinementInstruction(snapshot: Record<string, unknown>): string | null {
  const refinementHistory = asObjectArray(snapshot.refinement_history);
  const latestEntry = refinementHistory.at(-1);
  return typeof latestEntry?.instruction === "string" ? latestEntry.instruction : null;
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

function stringArray(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }

  return value.filter((item): item is string => typeof item === "string");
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

function sentenceCase(value: string): string {
  if (!value) {
    return value;
  }
  return value.slice(0, 1).toUpperCase() + value.slice(1);
}

function buildModeVariant(
  baseSnapshot: Record<string, unknown>,
  mode: "executive" | "operational" | "analyst",
  index: number,
): {
  mode: "executive" | "operational" | "analyst";
  report_mode: string | null;
  section_count: number;
  executive_summary_count: number;
  primary_visual_kind: string | null;
  quality_verdict: string | null;
  thesis_excerpt: string | null;
} {
  const snapshot = structuredClone(baseSnapshot);
  const reportBrief = asRecord(snapshot.report_brief);
  const renderedReport = asRecord(snapshot.rendered_report);
  const reportQuality = asRecord(snapshot.report_quality_check);
  const seedSection = asObjectArray(reportBrief?.sections)[0] ?? null;
  const sectionCount = index + 1;
  const primaryVisualKind = mode === "executive" ? "line_chart" : mode === "operational" ? "grouped_bar_chart" : "heatmap_table";

  if (reportBrief) {
    reportBrief.report_mode = mode;
    reportBrief.executive_thesis =
      mode === "executive"
        ? "Executive thesis: the report compresses the main KPI into a decision-grade takeaway."
        : mode === "operational"
          ? "Operational thesis: the report emphasizes current bottlenecks and execution pressure."
          : "Analyst thesis: the report expands the evidence path, caveats, and driver hypotheses.";
    reportBrief.audience_summary =
      mode === "executive"
        ? "A concise leadership summary prioritizing the main decision signal."
        : mode === "operational"
          ? "An operations-oriented summary with explicit bottleneck context."
          : "A denser analytical summary that preserves caveats and deeper evidence.";
    reportBrief.executive_summary = Array.from({ length: sectionCount }, (_, itemIndex) =>
      `${sentenceCase(mode)} insight ${itemIndex + 1}: ${mode === "executive" ? "decision-grade headline" : mode === "operational" ? "current operational pressure" : "deeper evidence and caveats"}.`,
    );
    reportBrief.sections = Array.from({ length: sectionCount }, (_, itemIndex) => ({
      ...(seedSection ?? {}),
      title: `${sentenceCase(mode)} focus ${itemIndex + 1}`,
      narrative_summary:
        mode === "executive"
          ? "The executive version stays concise and decision-led."
          : mode === "operational"
            ? "The operational version includes process bottlenecks and near-term actions."
            : "The analyst version expands hypotheses and supporting evidence.",
    }));
  }

  if (renderedReport) {
    renderedReport.report_mode = mode;
    renderedReport.template_variant = `${mode}-variant`;
    renderedReport.archetype =
      mode === "executive"
        ? "Executive Summary"
        : mode === "operational"
          ? "Operational Monitoring View"
          : "Analyst Deep Dive";
  }

  if (reportQuality) {
    reportQuality.verdict = "warn";
    reportQuality.score = mode === "executive" ? 0.91 : mode === "operational" ? 0.84 : 0.88;
    reportQuality.open_issues = [];
    reportQuality.auto_fixes_applied = [];
  }

  return {
    mode,
    report_mode: mode,
    section_count: sectionCount,
    executive_summary_count: sectionCount,
    primary_visual_kind: primaryVisualKind,
    quality_verdict: stringifyUnknown(reportQuality?.verdict),
    thesis_excerpt:
      mode === "executive"
        ? "Executive thesis: the report compresses the main KPI into a decision-grade takeaway."
        : mode === "operational"
          ? "Operational thesis: the report emphasizes current bottlenecks and execution pressure."
          : "Analyst thesis: the report expands the evidence path, caveats, and driver hypotheses.",
  };
}

async function json(route: Route, body: unknown) {
  await route.fulfill({
    status: 200,
    headers: {
      "content-type": "application/json",
      "access-control-allow-origin": "*",
    },
    body: JSON.stringify(body),
  });
}
