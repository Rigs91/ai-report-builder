import path from "node:path";

import { expect, test, type Locator, type Page, type Route } from "@playwright/test";

const API_BASE_URL = process.env.PLAYWRIGHT_API_BASE_URL ?? "http://127.0.0.1:8000";

const MESSY_OPERATIONS_PROMPT =
  "How is open incident count trending this week, where is SLA breach risk highest, and which queue needs the most attention?";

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

function captureMaximumUpdateDepthErrors(page: Page): string[] {
  const messages: string[] = [];
  const capture = (text: string) => {
    if (/Maximum update depth exceeded/i.test(text)) {
      messages.push(text);
    }
  };
  page.on("console", (message) => {
    if (message.type() === "error") {
      capture(message.text());
    }
  });
  page.on("pageerror", (error) => {
    capture(error.message);
  });
  return messages;
}

function normalizeText(value: string): string {
  return value.toLowerCase().replace(/[^a-z0-9]+/g, " ").replace(/\s+/g, " ").trim();
}

function buildLocalBestQualityRuntime() {
  return {
    launcher_selection: "local_best_quality",
    selection_source: "launcher",
    module_provider_map: {
      module2: "ollama",
      module3: "ollama",
      module4: "ollama",
    },
    module_model_map: {
      module2: "qwen2.5:14b",
      module3: "qwen2.5:14b",
      module4: "qwen2.5:32b",
    },
    desired_module_provider_map: {
      module2: "ollama",
      module3: "ollama",
      module4: "ollama",
    },
    desired_module_model_map: {
      module2: "qwen2.5:14b",
      module3: "qwen2.5:14b",
      module4: "qwen2.5:32b",
    },
  };
}

async function installDemoContractSmokeRoutes(page: Page, currentSnapshot: Record<string, unknown>): Promise<void> {
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onReportIntentDraft: async () => currentSnapshot,
    onReportSuggestions: async () => currentSnapshot,
  });
}

async function seedPersistedSession(
  page: Page,
  sessionId: string,
  stateOverrides: Partial<{
    appViewMode: "classic" | "guided";
    workflowStep: "upload" | "repair" | "contract" | "report";
  }> = {},
): Promise<void> {
  await page.addInitScript(
    ({ key, value }) => {
      window.localStorage.setItem(key, value);
    },
    {
      key: "ai-first-report-builder-session",
      value: JSON.stringify({
        state: {
          ...stateOverrides,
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

async function setViewMode(page: Page, mode: "classic" | "guided"): Promise<void> {
  await page.getByTestId(`view-mode-${mode}`).click();
  await expect(page).toHaveURL(new RegExp(`view=${mode}`));
}

async function switchToClassicIfNeeded(page: Page): Promise<void> {
  const classicToggle = page.getByTestId("view-mode-classic");
  await classicToggle.waitFor({ state: "visible", timeout: 15_000 }).catch(() => undefined);
  if (await classicToggle.isVisible().catch(() => false)) {
    await setViewMode(page, "classic");
    await expect(page.getByTestId("view-mode-classic")).toBeVisible();
  }
}

async function gotoClassicHome(page: Page): Promise<void> {
  await page.goto("/?view=classic&step=upload");
  await switchToClassicIfNeeded(page);
  await expectAnalyzeLanding(page);
  await ensureActiveSession(page);
}

async function expectAnalyzeLanding(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { name: /Profile the dataset before anything is repaired/i })).toBeVisible();
  const chooseDataset = page.getByLabel("Choose dataset");
  if (await chooseDataset.isVisible().catch(() => false)) {
    await expect(chooseDataset).toBeVisible();
    return;
  }
  await expect(page.getByRole("button", { name: /Replace dataset/i })).toBeVisible();
  await expect(page.getByRole("button", { name: /Attach semantic workbook/i })).toBeVisible();
}

async function openReportDefinition(page: Page, timeoutMs = 60_000): Promise<void> {
  const heading = page.getByRole("heading", { name: "Define the report" });
  const contractRoot = page.getByTestId("report-contract-root");
  const deadline = Date.now() + timeoutMs;

  while (Date.now() < deadline) {
    if (await contractRoot.isVisible().catch(() => false)) {
      await expect(contractRoot).toBeVisible({ timeout: 5_000 });
      return;
    }

    const continueCandidates = [
      page.getByTestId("continue-to-report"),
      page.getByTestId("working-layer-continue"),
      page.getByTestId("guided-continue-to-contract"),
    ];
    let clickedRepairContinue = false;
    for (const candidate of continueCandidates) {
      if ((await candidate.isVisible().catch(() => false)) && (await candidate.isEnabled().catch(() => false))) {
        await candidate.click();
        clickedRepairContinue = true;
        break;
      }
    }
    if (clickedRepairContinue) {
      await Promise.race([
        contractRoot.waitFor({ state: "visible", timeout: 2_000 }),
        heading.waitFor({ state: "visible", timeout: 2_000 }),
      ]).catch(() => undefined);
      continue;
    }

    const module3Button = page.getByRole("button", { name: /Module 3\s+Define Report/i });
    if ((await module3Button.isVisible().catch(() => false)) && (await module3Button.isEnabled().catch(() => false))) {
      await module3Button.click();
      await page.waitForTimeout(250);
      continue;
    }

    await page.waitForTimeout(500);
  }

  await expect(contractRoot).toBeVisible({ timeout: 5_000 });
}

async function openReportExecutionStep(page: Page, timeoutMs = 30_000): Promise<void> {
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
      await page.waitForTimeout(250);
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
        await page.waitForTimeout(250);
        continue;
      }
    }

    if ((await module4Button.isVisible().catch(() => false)) && (await module4Button.isEnabled().catch(() => false))) {
      await module4Button.click();
      await page.waitForTimeout(250);
      continue;
    }

    await page.waitForTimeout(500);
  }

  const sessionId = await readCurrentSessionId(page);
  throw new Error(
    `Timed out waiting for Module 4 report execution to load for session ${sessionId ?? "unknown"} at ${page.url()}.`,
  );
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

async function readContractPrompt(page: Page, sessionId: string): Promise<string> {
  const questionInput = await visibleContractQuestionInput(page);
  if (questionInput) {
    return questionInput.inputValue();
  }

  const snapshotResponse = await page.request.get(`${API_BASE_URL}/api/sessions/${sessionId}`);
  if (!snapshotResponse.ok()) {
    throw new Error(
      `Session snapshot fetch failed with ${snapshotResponse.status()} ${snapshotResponse.statusText()}: ${await snapshotResponse.text()}`,
    );
  }
  const snapshot = (await snapshotResponse.json()) as Record<string, unknown>;
  const reportContract = asRecord(snapshot.report_contract) ?? {};
  const reportIntent = asRecord(snapshot.report_intent) ?? {};
  const intentBrief = asRecord(snapshot.intent_brief) ?? {};

  return (
    (typeof reportContract.raw_prompt === "string" && reportContract.raw_prompt) ||
    (typeof reportContract.business_question === "string" && reportContract.business_question) ||
    (typeof reportIntent.operator_question === "string" && reportIntent.operator_question) ||
    (typeof intentBrief.business_question === "string" && intentBrief.business_question) ||
    (typeof intentBrief.raw_prompt === "string" && intentBrief.raw_prompt) ||
    ""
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
  await ensureRepairStrategyLoaded(page);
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

  await openRepairProofSurface(page);
  await page.getByTestId("repair-page-working_layer").click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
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

async function ensureRepairStrategyLoaded(page: Page, timeout = 30_000): Promise<void> {
  const strategyPanel = page.getByTestId("repair-page-strategy-panel");
  const strategyHeading = page.getByRole("heading", { name: "Review the repair strategy" });
  const readinessHeading = page.getByText("Readiness for repair planning", { exact: true });
  const repairStepButton = page.getByRole("button", { name: /Module 2\s+Fix/i });
  const retryProfileButton = page.getByTestId("retry-profile");
  const deadline = Date.now() + timeout;
  let forcedRepairRoute = false;
  let retriedProfile = false;

  while (Date.now() < deadline) {
    if ((await strategyPanel.isVisible().catch(() => false)) || (await strategyHeading.isVisible().catch(() => false))) {
      await expect(strategyHeading).toBeVisible({ timeout: 5_000 });
      return;
    }

    if (
      !retriedProfile &&
      (await retryProfileButton.isVisible().catch(() => false)) &&
      (await retryProfileButton.isEnabled().catch(() => false))
    ) {
      await retryProfileButton.click();
      retriedProfile = true;
      await page.waitForTimeout(750);
      continue;
    }

    if (
      (await repairStepButton.isVisible().catch(() => false)) &&
      (await repairStepButton.isEnabled().catch(() => false))
    ) {
      await repairStepButton.click();
      await page.waitForTimeout(400);
      continue;
    }

    if (
      !forcedRepairRoute &&
      (await readinessHeading.isVisible().catch(() => false))
    ) {
      const sessionId = await ensureActiveSession(page);
      await page.goto(`/?view=classic&step=repair&session=${sessionId}`);
      forcedRepairRoute = true;
      await page.waitForTimeout(400);
      continue;
    }

    await page.waitForTimeout(500);
  }

  await expect(strategyHeading).toBeVisible({ timeout: 5_000 });
}

async function ensureActiveSession(page: Page, timeoutMs = 15_000): Promise<string> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const sessionId = await readCurrentSessionId(page);
    if (sessionId) {
      return sessionId;
    }
    await page.waitForTimeout(250);
  }

  const createResponse = await page.request.post(`${API_BASE_URL}/api/sessions`);
  if (!createResponse.ok()) {
    throw new Error(
      `Session bootstrap fallback failed with ${createResponse.status()} ${createResponse.statusText()}: ${await createResponse.text()}`,
    );
  }
  const payload = asRecord((await createResponse.json()) as Record<string, unknown>) ?? {};
  const sessionRecord = asRecord(payload.session);
  const sessionId = typeof sessionRecord?.session_id === "string" ? sessionRecord.session_id : null;
  if (!sessionId) {
    throw new Error("Session bootstrap fallback did not return a session id.");
  }
  await page.goto(`/?view=classic&step=upload&session=${sessionId}`);
  await switchToClassicIfNeeded(page);
  await expectAnalyzeLanding(page);
  return sessionId;
}

async function loadDemoDatasetAndReachRepair(page: Page, datasetId: string): Promise<void> {
  await gotoClassicHome(page);
  await openOptionalDemoDatasets(page);
  const loadButton = page.getByTestId(`load-demo-${datasetId}`);
  await expect(loadButton).toBeVisible();
  const initialSessionId = await ensureActiveSession(page);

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
  if (demoResponse === null) {
    const fallbackResponse = await page.request.post(`${API_BASE_URL}/api/sessions/${initialSessionId}/load-demo/${datasetId}`);
    if (!fallbackResponse.ok()) {
      demoResponseError = `Demo load API fallback failed with ${fallbackResponse.status()} ${fallbackResponse.statusText()}: ${await fallbackResponse.text()}`;
    }
  } else if (!demoResponse.ok()) {
    demoResponseError = `Demo load failed with ${demoResponse.status()} ${demoResponse.statusText()}: ${await demoResponse.text()}`;
  }

  try {
    await ensureRepairStrategyLoaded(page, 30_000);
  } catch (error) {
    if (demoResponseError) {
      throw new Error(demoResponseError);
    }
    throw error;
  }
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

function getFollowUpAnswerMap(reportContract: Record<string, unknown>): Record<string, string> {
  const payload = asRecord(reportContract.follow_up_answers) ?? {};
  return Object.fromEntries(
    Object.entries(payload).filter(
      (entry): entry is [string, string] => typeof entry[0] === "string" && typeof entry[1] === "string" && entry[1].trim().length > 0,
    ),
  );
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
    await page.waitForTimeout(1_000);
    const snapshotResponse = await page.request.get(`${API_BASE_URL}/api/sessions/${sessionId}`);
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

async function confirmReportContractViaApi(page: Page, fallbackPrompt?: string): Promise<void> {
  await openReportDefinition(page, 30_000);
  const sessionIdValue = await readCurrentSessionId(page);
  expect(sessionIdValue).toBeTruthy();
  if (!sessionIdValue) {
    throw new Error("Expected an active session id before confirming the report contract.");
  }
  const sessionId = sessionIdValue;

  const currentSnapshotResponse = await page.request.get(`${API_BASE_URL}/api/sessions/${sessionId}`);
  if (!currentSnapshotResponse.ok()) {
    throw new Error(
      `Session snapshot fetch failed with ${currentSnapshotResponse.status()} ${currentSnapshotResponse.statusText()}: ${await currentSnapshotResponse.text()}`,
    );
  }
  const currentSnapshot = (await currentSnapshotResponse.json()) as Record<string, unknown>;
  const preferredPrompt = fallbackPrompt?.trim() || "";
  const prompt = preferredPrompt || (await readContractPrompt(page, sessionId)).trim() || "";
  if (prompt.length < 5) {
    throw new Error("Expected a non-empty report contract prompt before drafting the report contract.");
  }
  let followUpAnswers: Record<string, string> = {};
  let draftSnapshot = currentSnapshot;
  let reportContract: Record<string, unknown> = {};
  const existingPrompt = typeof asRecord(draftSnapshot.report_contract)?.raw_prompt === "string"
    ? String(asRecord(draftSnapshot.report_contract)?.raw_prompt ?? "").trim()
    : "";

  if (Object.keys(asRecord(draftSnapshot.report_contract) ?? {}).length === 0 || (preferredPrompt && existingPrompt !== preferredPrompt)) {
    const draftResponse = await page.request.post(`${API_BASE_URL}/api/sessions/${sessionId}/report-intent/draft`, {
      data: {
        prompt,
        follow_up_answers: followUpAnswers,
      },
    });
    if (!draftResponse.ok()) {
      throw new Error(
        `Report contract draft failed with ${draftResponse.status()} ${draftResponse.statusText()}: ${await draftResponse.text()}`,
      );
    }
    draftSnapshot = await waitForReportContractDraft(page, sessionId, (await draftResponse.json()) as Record<string, unknown>);
  } else {
    draftSnapshot = await waitForReportContractDraft(page, sessionId, draftSnapshot);
  }

  for (let attempt = 0; attempt < 6; attempt += 1) {
    reportContract = asRecord(draftSnapshot.report_contract) ?? {};
    const unresolvedQuestions = getReportContractFollowUpQuestions(reportContract);
    if (unresolvedQuestions.length === 0) {
      break;
    }

    const nextAnswers = { ...getFollowUpAnswerMap(reportContract), ...followUpAnswers };
    let changed = false;
    for (const question of unresolvedQuestions) {
      if (nextAnswers[question]?.trim()) {
        continue;
      }
      nextAnswers[question] = defaultAnswerForFollowUp(question, prompt);
      changed = true;
    }
    followUpAnswers = nextAnswers;
    if (!changed) {
      break;
    }
    const draftResponse = await page.request.post(`${API_BASE_URL}/api/sessions/${sessionId}/report-intent/draft`, {
      data: {
        prompt,
        follow_up_answers: followUpAnswers,
      },
    });
    if (!draftResponse.ok()) {
      throw new Error(
        `Report contract draft failed with ${draftResponse.status()} ${draftResponse.statusText()}: ${await draftResponse.text()}`,
      );
    }
    draftSnapshot = await waitForReportContractDraft(page, sessionId, (await draftResponse.json()) as Record<string, unknown>);
  }

  if (!draftSnapshot) {
    throw new Error("Report contract draft did not return a session snapshot.");
  }
  reportContract = asRecord(draftSnapshot.report_contract) ?? {};
  const unresolvedQuestions = getReportContractFollowUpQuestions(reportContract);
  if (unresolvedQuestions.length > 0) {
    throw new Error(`Report contract still has unresolved follow-up questions: ${unresolvedQuestions.join(" | ")}`);
  }

  await page.reload();
  await openReportDefinition(page, 30_000);

  const confirmButton = page.getByTestId("confirm-report-contract");
  await expect(confirmButton).toBeVisible({ timeout: 30_000 });
  await expect(confirmButton).toBeEnabled({ timeout: 30_000 });

  const confirmResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-storyboard/confirm") &&
      response.request().method() === "POST",
  );
  await confirmButton.click();
  const confirmResponse = await confirmResponsePromise;
  if (!confirmResponse.ok()) {
    throw new Error(
      `Report storyboard confirmation failed with ${confirmResponse.status()} ${confirmResponse.statusText()}: ${await confirmResponse.text()}`,
    );
  }

  await openReportExecutionStep(page, 30_000);
}

async function generateDemoReport(page: Page): Promise<Record<string, unknown>> {
  await loadDemoDatasetAndReachRepair(page, "messy_operations");

  await buildWorkingLayer(page, "defer");
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
  await openReportDefinition(page, 30_000);
  await confirmReportContractViaApi(page, MESSY_OPERATIONS_PROMPT);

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
    const sessionResponse = await page.request.get(`${API_BASE_URL}/api/sessions/${sessionId}`);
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
  await gotoClassicHome(page);

  await openReferenceDatasetDisclosure(page);
  await expect(page.getByRole("button", { name: /Auto-detect \(Recommended\)/i })).toBeVisible();
  await expect(page.locator("button").filter({ hasText: "Healthcare" }).filter({ hasText: "Demo-optimized lens" })).toBeVisible();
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

test("guided module 1 prioritizes portfolio demos and summarizes profile outcome", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  let currentSnapshot: Record<string, unknown> = structuredClone(snapshots.upload);
  const hydrationErrors = captureHydrationConsoleErrors(page);

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onUpload: () => currentSnapshot,
    onProfileSuccess: () => {
      currentSnapshot = structuredClone(snapshots.profile);
      return currentSnapshot;
    },
    onRepairPlanSuccess: () => {
      currentSnapshot = structuredClone(snapshots.repairPlan);
      return currentSnapshot;
    },
    onLoadDemo: () => {
      currentSnapshot = structuredClone(snapshots.profile);
      return currentSnapshot;
    },
    demoDatasets: [
      {
        dataset_id: "hc_showcase_payer_balance_denial",
        title: "Payer balance and denial demo",
        description: "Healthcare showcase workbook optimized for payer-plan balance, denial burden, and revenue-cycle reporting.",
        acceptable_report_archetypes: ["Executive Summary", "Comparison Report", "Diagnostic / Outlier Report"],
        primary_file: "healthcare_showcase_1000.xlsx",
      },
      {
        dataset_id: "hc_upload_wait_by_patient_segment",
        title: "ED waits by patient segment demo",
        description: "Clinical encounter workbook optimized for ED wait-time, patient segment, and throughput reporting.",
        acceptable_report_archetypes: ["Operational Monitoring View", "Comparison Report", "Trend Analysis"],
        primary_file: "clinical_encounter_demo_500.xlsx",
      },
      {
        dataset_id: "messy_operations",
        title: "Messy operations",
        description: "Legacy fixture dataset.",
        acceptable_report_archetypes: ["Operational Monitoring View"],
        primary_file: "data.csv",
      },
    ],
  });

  await page.goto("/?view=guided&step=upload");
  await expect(page.getByTestId("guided-upload-step")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: /Auto-detect \(Recommended\)/i })).toBeVisible();
  await expect(page.locator("button").filter({ hasText: "Healthcare" }).filter({ hasText: "Demo-optimized lens" })).toBeVisible();

  const demoButtons = page.locator('[data-testid^="guided-load-demo-"]');
  await expect(demoButtons.first()).toContainText("Payer balance and denial demo");
  await expect(demoButtons.nth(1)).toContainText("ED waits by patient segment demo");
  await expect(page.getByTestId("guided-load-demo-hc_showcase_payer_balance_denial")).toContainText("Portfolio demo");

  await page.getByTestId("guided-load-demo-hc_showcase_payer_balance_denial").click();
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible({ timeout: 60_000 });
  await page.getByRole("button", { name: /Module 1\s+Analyze/i }).click();
  await expect(page.getByTestId("guided-module1-outcome-summary")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("What Module 1 learned", { exact: true })).toBeVisible();
  await expect(page.getByText("Row meaning", { exact: true })).toBeVisible();
  await expect(page.getByText("Candidate measures", { exact: true })).toBeVisible();
  await expect(page.getByText("Protected fields", { exact: true })).toBeVisible();
  expect(hydrationErrors).toEqual([]);
});

test("restored repair navigation stays stable and reference navigation returns without browser back", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.completeRepair);
  const maximumUpdateDepthErrors = captureMaximumUpdateDepthErrors(page);

  await seedPersistedSession(page, "session-upload", {
    appViewMode: "classic",
    workflowStep: "repair",
  });
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
  });

  await page.goto("/?view=classic&step=repair&session=session-upload");
  await expect(page).toHaveURL(/view=classic/);
  await expect(page.getByTestId("repair-page-build")).toBeVisible({ timeout: 15_000 });
  await expect(page).toHaveURL(/step=repair/);

  await expect(page.getByTestId("open-reference-page")).toBeVisible();
  const returnHref = "/?view=classic&step=repair&session=session-upload";
  const referenceHref = `/reference?view=classic&step=repair&session=session-upload&return=${encodeURIComponent(returnHref)}`;
  await page.goto(referenceHref);
  await expect(page).toHaveURL(/\/reference\?/);
  await expect(page.getByTestId("reference-return-to-workflow")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("reference-return-to-workflow").click();

  await expect(page).toHaveURL(/view=classic/);
  await expect(page).toHaveURL(/step=repair/);
  await expect(page.getByTestId("repair-page-build")).toBeVisible({ timeout: 15_000 });
  expect(maximumUpdateDepthErrors).toEqual([]);
});

test("reference drawer returns to the same guided workflow state without browser back", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.completeRepair);

  await seedPersistedSession(page, "session-upload", {
    appViewMode: "guided",
    workflowStep: "repair",
  });
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
  });

  await page.goto("/?view=guided&step=repair&session=session-upload");
  await expect(page.getByTestId("guided-repair-step")).toBeVisible({ timeout: 15_000 });
  await expect(page).toHaveURL(/view=guided/);
  await expect(page).toHaveURL(/step=repair/);

  await page.getByTestId("open-reference-drawer").click();
  await expect(page.getByTestId("return-to-workflow-drawer")).toBeVisible({ timeout: 15_000 });
  await page.getByTestId("return-to-workflow-drawer").click();

  await expect(page.getByTestId("return-to-workflow-drawer")).toHaveCount(0);
  await expect(page).toHaveURL(/view=guided/);
  await expect(page).toHaveURL(/step=repair/);
  await expect(page.getByTestId("guided-repair-step")).toBeVisible({ timeout: 15_000 });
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

  await gotoClassicHome(page);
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

  await openRepairProofSurface(page);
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
  await page.getByRole("button", { name: "Working Layer and Download", exact: true }).click();
  await expect(page.getByTestId("download-working-layer")).toBeVisible();
  await expect(page.getByText(/Downloaded CSV files write nulls as blank cells\./)).toBeVisible();
  await expect(page.getByTestId("continue-to-report")).toBeEnabled();
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();

  await page.getByRole("button", { name: /Module 1 Analyze/i }).click();
  await expectAnalyzeLanding(page);
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toHaveCount(0);

  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Working Layer and Download", exact: true }).click();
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

  await openReportDefinition(page, 30_000);
  await expect(page.getByTestId("report-contract-root")).toBeVisible();
  await expect(page.getByRole("button", { name: /Build semantic model/i })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Build report contract/i })).toHaveCount(0);

  const refreshedQuestionInput = await visibleContractQuestionInput(page);
  if (refreshedQuestionInput) {
    await refreshedQuestionInput.fill("Track open incidents, SLA risk, and queue-level pressure for operations review.");
    const regenerateDraftResponsePromise = page.waitForResponse(
      (response) =>
        response.url().includes("/api/sessions/") &&
        response.url().includes("/report-intent/draft") &&
        response.request().method() === "POST" &&
        response.ok(),
    );
    await page.getByTestId("regenerate-report-contract").click();
    await regenerateDraftResponsePromise;
  } else {
    const sessionIdValue = await readCurrentSessionId(page);
    expect(sessionIdValue).toBeTruthy();
    if (!sessionIdValue) {
      throw new Error("Expected an active session id before drafting the report contract.");
    }
    const draftResponse = await page.evaluate(
      async ({ sessionId, prompt }) => {
        const response = await fetch(`/api-proxy/api/sessions/${sessionId}/report-intent/draft`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompt }),
        });
        return {
          ok: response.ok,
          status: response.status,
          statusText: response.statusText,
          text: await response.text(),
        };
      },
      {
        sessionId: sessionIdValue,
        prompt: "Track open incidents, SLA risk, and queue-level pressure for operations review.",
      },
    );
    expect(draftResponse.ok, `Draft fallback failed with ${draftResponse.status} ${draftResponse.statusText}: ${draftResponse.text}`).toBeTruthy();
    await openReportDefinition(page, 30_000);
  }
  await expect(page.getByTestId("confirm-report-contract")).toBeVisible();
  await expect(page.getByText("Context", { exact: true })).toBeVisible();
  const advancedEvidence = page.getByTestId("contract-advanced-evidence");
  await expect(advancedEvidence).toBeVisible();
  await expect(advancedEvidence).not.toHaveAttribute("open", "");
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
  test.setTimeout(300_000);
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
  test.setTimeout(45_000);
  const initialSnapshot = buildCompletedReportSnapshot();
  await seedPersistedSession(page, "session-report-ready", {
    appViewMode: "classic",
    workflowStep: "report",
  });
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => initialSnapshot,
    onProfileSuccess: () => initialSnapshot,
    onRepairPlanSuccess: () => initialSnapshot,
    onFetchSession: () => initialSnapshot,
    onCreateSession: () => initialSnapshot,
  });
  await installCompletionRoutes(page, initialSnapshot);
  await page.goto("/?view=classic&step=report&session=session-report-ready");
  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });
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
  await expect(page.getByRole("button", { name: "Export HTML" })).toBeEnabled();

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
  await expect(page.locator("p").filter({ hasText: /^Operational readout$/ }).first()).toBeVisible();
  await expect(page.getByText("Why this section exists", { exact: true }).first()).toBeVisible();
  await expect(page.getByText("Exports and caveats", { exact: true })).toHaveCount(0);
});

test("report follow-up beta answers bounded questions and can promote them into a new report question", async ({ page }) => {
  test.setTimeout(45_000);
  const initialSnapshot = buildCompletedReportSnapshot();
  await seedPersistedSession(page, "session-report-ready", {
    appViewMode: "classic",
    workflowStep: "report",
  });
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => initialSnapshot,
    onProfileSuccess: () => initialSnapshot,
    onRepairPlanSuccess: () => initialSnapshot,
    onFetchSession: () => initialSnapshot,
    onCreateSession: () => initialSnapshot,
  });
  await installCompletionRoutes(page, initialSnapshot);
  await page.goto("/?view=classic&step=report&session=session-report-ready");
  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: "Ask / Explore", exact: true }).click();
  await expect(page.getByTestId("report-follow-up-panel")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("follow-up-starter-which-queue-needs-the-next-escalation")).toBeVisible();

  const followUpResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-follow-up") &&
      response.request().method() === "POST",
  );
  await page
    .getByTestId("report-follow-up-input")
    .fill("Which queue needs the next escalation based on the current backlog and SLA risk?");
  await page.getByTestId("submit-report-follow-up").click();
  const followUpResponse = await followUpResponsePromise;
  expect(followUpResponse.ok()).toBeTruthy();

  await expect(page.getByText("Answered from dataset", { exact: true })).toBeVisible();
  await expect(page.getByText("Queue B is carrying the highest combined open backlog and overdue SLA pressure.", { exact: true })).toBeVisible();
  await expect(page.getByText("Metric: backlog_sla_pressure", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Promote to new section", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Use as new report question", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Use as new report question", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Define the report" })).toBeVisible({ timeout: 15_000 });
  const promotedQuestionInput = page.getByTestId("contract-question-prompt");
  await expect(promotedQuestionInput).toBeVisible({ timeout: 15_000 });
  const promotedQuestion = (await promotedQuestionInput.inputValue()).toLowerCase();
  expect(promotedQuestion).toContain("queue");
  expect(promotedQuestion).toContain("backlog");
  expect(promotedQuestion).toContain("sla");
});

test("report follow-up beta can apply a structured visual edit from the same thread", async ({ page }) => {
  test.setTimeout(45_000);
  const initialSnapshot = buildCompletedReportSnapshot();
  await seedPersistedSession(page, "session-report-follow-up-edit", {
    appViewMode: "classic",
    workflowStep: "report",
  });
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => initialSnapshot,
    onProfileSuccess: () => initialSnapshot,
    onRepairPlanSuccess: () => initialSnapshot,
    onFetchSession: () => initialSnapshot,
    onCreateSession: () => initialSnapshot,
  });
  await installCompletionRoutes(page, initialSnapshot);
  await page.goto("/?view=classic&step=report&session=session-report-follow-up-edit");
  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: "Ask / Explore", exact: true }).click();
  await expect(page.getByTestId("report-follow-up-panel")).toBeVisible({ timeout: 15_000 });

  const followUpResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-follow-up") &&
      response.request().method() === "POST",
  );
  await page.getByTestId("report-follow-up-input").fill("Change the visual for visualization 1.");
  await page.getByTestId("submit-report-follow-up").click();
  const followUpResponse = await followUpResponsePromise;
  expect(followUpResponse.ok()).toBeTruthy();

  await expect(page.getByText("Actionable report edit", { exact: true })).toBeVisible();
  await expect(page.getByText("Choose a validated replacement visual for Section 1.", { exact: true })).toBeVisible();
  await expect(page.getByTestId(/follow-up-edit-proposal-turn-/)).toBeVisible();
  await expect(page.getByText("The report is unchanged until you apply this proposal.", { exact: false })).toBeVisible();

  const applyResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-follow-up/") &&
      response.url().includes("/apply") &&
      response.request().method() === "POST",
  );
  await page.getByRole("button", { name: "Box Plot", exact: true }).click();
  const applyResponse = await applyResponsePromise;
  expect(applyResponse.ok()).toBeTruthy();

  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Ask / Explore", exact: true }).click();
  await expect(page.getByTestId("report-follow-up-panel")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Applied", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Applied Box Plot through Ask / Explore.", { exact: true })).toBeVisible();
  await expect(page.getByText("Report regeneration started in the background.", { exact: true })).toBeVisible();
});

test("report follow-up can promote a bounded dataset answer into a draft section", async ({ page }) => {
  test.setTimeout(45_000);
  const initialSnapshot = buildCompletedReportSnapshot();
  await seedPersistedSession(page, "session-report-follow-up-section", {
    appViewMode: "classic",
    workflowStep: "report",
  });
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => initialSnapshot,
    onProfileSuccess: () => initialSnapshot,
    onRepairPlanSuccess: () => initialSnapshot,
    onFetchSession: () => initialSnapshot,
    onCreateSession: () => initialSnapshot,
  });
  await installCompletionRoutes(page, initialSnapshot);
  await page.goto("/?view=classic&step=report&session=session-report-follow-up-section");
  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 15_000 });

  await page.getByRole("button", { name: "Ask / Explore", exact: true }).click();
  await expect(page.getByTestId("report-follow-up-panel")).toBeVisible({ timeout: 15_000 });

  const followUpResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-follow-up") &&
      response.request().method() === "POST",
  );
  await page
    .getByTestId("report-follow-up-input")
    .fill("Which queue needs the next escalation based on the current backlog and SLA risk?");
  await page.getByTestId("submit-report-follow-up").click();
  const followUpResponse = await followUpResponsePromise;
  expect(followUpResponse.ok()).toBeTruthy();

  await page.getByRole("button", { name: "Promote to new section", exact: true }).click();
  await expect(page.getByText("Structured report adjustments", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Added a draft section from Ask / Explore.", { exact: false })).toBeVisible();
  await expect(page.locator('input[value="Which queue needs the next escalation based on the current backlog and SLA risk?"]').first()).toBeVisible();
});

test("report generation resumes in background after reload and survives session refresh hiccups", async ({ page }) => {
  test.setTimeout(60_000);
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

  await gotoClassicHome(page);
  await page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine/i }).click();
  await expect(page.getByText("AI report generation is running")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Background watch", { exact: true })).toBeVisible();
  await expect(page.getByText("Repairing Plan", { exact: true })).toBeVisible();

  const elapsedLocator = page.getByText(/^Elapsed \d+s$/).first();
  await expect(elapsedLocator).toBeVisible();
  await expect(
    page.getByText("Still generating. Session refresh is delayed: Recovered invalid report-generation stage from storage."),
  ).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Refresh delayed", { exact: true })).toBeVisible();

  const elapsedWhileDegraded = await elapsedLocator.textContent();
  await expect
    .poll(async () => await elapsedLocator.textContent(), {
      timeout: 10_000,
      message: "Expected the elapsed timer to continue advancing while background recovery was in progress.",
    })
    .not.toBe(elapsedWhileDegraded);

  await expect(page.getByText("Report draft", { exact: true })).toBeVisible({ timeout: 20_000 });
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

  await gotoClassicHome(page);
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

  await gotoClassicHome(page);
  await page.getByLabel("Choose dataset").setInputFiles(dataset);
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible({ timeout: 30_000 });
  await ensureRepairStrategyLoaded(page, 30_000);
  await page.getByRole("button", { name: /Module 1 Analyze/i }).click();
  await expect(page.getByText("data.csv", { exact: true }).first()).toBeVisible();
  expect(hydrationErrors).toEqual([]);
});

test("xlsx upload recovers from profile failure and retries with workbook context", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  let shouldFailProfile = true;
  let currentSnapshot: Record<string, unknown> = structuredClone(snapshots.upload);
  const maximumUpdateDepthErrors = captureMaximumUpdateDepthErrors(page);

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

  await gotoClassicHome(page);
  await openReferenceDatasetDisclosure(page);
  await expect(page.getByRole("button", { name: /Auto-detect \(Recommended\)/i })).toBeVisible();
  await expect(page.locator("button").filter({ hasText: "Healthcare" }).filter({ hasText: "Demo-optimized lens" })).toBeVisible();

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
  await expect(page.getByRole("heading", { name: "Review the repair strategy" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeVisible();
  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await expect(page.getByRole("heading", { name: "Review the repair strategy" })).toBeVisible();
  await expect(page).toHaveURL(/step=repair/);
  expect(maximumUpdateDepthErrors).toEqual([]);
});

test("dataset picker routes semantic workbook uploads to module-local sidecar guidance", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  let currentSnapshot: Record<string, unknown> = {
    ...structuredClone(snapshots.upload),
    session: {
      ...(asRecord(snapshots.upload.session) ?? {}),
      stage: "created",
      upload_name: null,
      raw_upload_available: false,
      semantic_pack_available: false,
      semantic_pack_name: null,
    },
    ingestion_preview: null,
    profile: null,
    repair_plan: null,
  };
  const semanticPackSnapshot = {
    ...currentSnapshot,
    session: {
      ...(asRecord(currentSnapshot.session) ?? {}),
      stage: "semantic_pack_uploaded",
      semantic_pack_available: true,
      semantic_pack_name: "enterprise_semantic_pack.xlsx",
    },
    semantic_pack: {
      workbook_name: "enterprise_semantic_pack.xlsx",
      semantic_objects: [],
      governed_kpis: [],
      validation_notes: [],
    },
  };

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onUpload: () => {
      currentSnapshot = semanticPackSnapshot;
      return currentSnapshot;
    },
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
  });

  await page.goto("/?view=guided&step=upload");
  await expect(page.getByTestId("guided-upload-step")).toBeVisible({ timeout: 15_000 });
  await page.getByLabel("Choose dataset").setInputFiles({
    name: "enterprise_semantic_pack.xlsx",
    mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    buffer: Buffer.from("fake semantic workbook bytes"),
  });

  await expect(
    page
      .getByTestId("guided-upload-step")
      .getByText("enterprise_semantic_pack.xlsx was attached as metadata, not profiled as the source dataset.")
      .first(),
  ).toBeVisible();
  await expect(page.getByTestId("guided-upload-step").getByText("Load or upload the source dataset next.").first()).toBeVisible();
  await expect(page.getByTestId("guided-upload-step").getByText("Raw dataset is still empty for this session.").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /Module 2\s+Fix/i })).toBeDisabled();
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

  await gotoClassicHome(page);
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
  await expect(page.getByRole("heading", { name: "Review the repair strategy" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Internal Server Error")).toHaveCount(0);
  await expect(retryRepairStrategist).toBeVisible({ timeout: 15_000 });
  const strategistIssue = page
    .getByText(/Repair strategist is unavailable or returned an invalid response\.|Repair strategist is still unavailable\./i)
    .first();
  if (await strategistIssue.count()) {
    await expect(strategistIssue).toBeVisible();
  }

  shouldFailRepairPlan = false;
  await retryRepairStrategist.click();
  await expect(page.getByRole("heading", { name: "Review the repair strategy" })).toBeVisible();
});

test("module 3 contract timeout shows retry guidance and recovers after the provider becomes available", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const semanticSnapshot = buildSemanticSnapshot(structuredClone(snapshots.completeRepair));
  const blockedQuestion = "Which insurance types have the highest average charges, and how does age differ across them?";
  let currentSnapshot: Record<string, unknown> = {
    ...semanticSnapshot,
    ai_runtime: buildLocalBestQualityRuntime(),
    working_layer_summary: {
      ...(asRecord(semanticSnapshot.working_layer_summary) ?? {}),
      modeling_safe_fields: [],
    },
    report_contract: null,
    report_storyboard: null,
    report_intent: null,
    report_plan: null,
    report_brief: null,
    report_generation_run: null,
    report_quality_check: null,
    computed_report_data: null,
    rendered_report: null,
    run_state: {
      module: "contract",
      status: "blocked",
      report_contract_status: "blocked",
      last_error:
        "Ollama report-contract planner timed out while contacting http://127.0.0.1:11434/api/chat. Retry after the provider is responsive.",
      retry_hint: "Confirm the Module 3 provider is available and retry report-contract drafting.",
      detail: ["Module 3 report-contract drafting timed out while contacting the local Ollama provider."],
    },
    intent_brief: {
      raw_prompt: blockedQuestion,
      operator_question: blockedQuestion,
    },
  };
  let allowContractRecovery = false;
  const handleContractDraft = async (payload: Record<string, unknown>) => {
    const prompt = typeof payload.prompt === "string" ? payload.prompt : "";
    if (!allowContractRecovery) {
      currentSnapshot = {
        ...currentSnapshot,
        run_state: {
          module: "contract",
          status: "blocked",
          report_contract_status: "blocked",
          last_error:
            "Ollama report-contract planner timed out while contacting http://127.0.0.1:11434/api/chat. Retry after the provider is responsive.",
          retry_hint: "Confirm the Module 3 provider is available and retry report-contract drafting.",
          detail: ["Module 3 report-contract drafting timed out while contacting the local Ollama provider."],
        },
        report_contract: null,
        report_storyboard: null,
        report_intent: null,
      };
      return currentSnapshot;
    }

    const recoveredDraftSnapshot = buildDraftContractSnapshot(buildSemanticSnapshot(structuredClone(snapshots.completeRepair)), {
      prompt,
    });
    currentSnapshot = buildConfirmedContractSnapshot({
      ...recoveredDraftSnapshot,
      ai_runtime: buildLocalBestQualityRuntime(),
    });
    return currentSnapshot;
  };

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
    onReportIntentDraft: handleContractDraft,
    onReportSuggestions: async () => currentSnapshot,
  });

  await seedPersistedSession(page, "session-upload", {
    appViewMode: "classic",
    workflowStep: "contract",
  });
  await page.goto("/?view=classic&step=contract&session=session-upload");
  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
  await expect(page.getByText(/Requested preset:\s*Local Best Quality/i)).toBeVisible();
  await expect(page.getByTestId("report-contract-root")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("contract-question-prompt")).toHaveValue(blockedQuestion);

  const contractIssue = page.getByText(
    "Ollama report-contract planner timed out while contacting http://127.0.0.1:11434/api/chat. Retry after the provider is responsive.",
    { exact: true },
  ).first();
  await expect(contractIssue).toBeVisible({ timeout: 30_000 });
  await expect(
    page.getByText("Confirm the Module 3 provider is available and retry report-contract drafting.").first(),
  ).toBeVisible();
  await expect(page.getByTestId("retry-report-contract-banner")).toBeVisible();
  await expect(page.getByTestId("confirm-report-contract")).toBeDisabled();
  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();

  allowContractRecovery = true;
  const retryContractDraftResponsePromise = page.waitForResponse(
    (response) =>
      response.url().includes("/api/sessions/") &&
      response.url().includes("/report-intent/draft") &&
      response.request().method() === "POST",
    { timeout: 30_000 },
  );
  await page.getByTestId("retry-report-contract-banner").click();
  await retryContractDraftResponsePromise;
  await expect(page.getByRole("button", { name: /Module 4\s+Plan \/ Report \/ Refine Open/i })).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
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

  await gotoClassicHome(page);

  await expectAnalyzeLanding(page);
  await expect(page.getByRole("button", { name: /Module 3\s+Define Report/i })).toBeDisabled();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toHaveCount(0);

  await page.waitForTimeout(250);
  await expectAnalyzeLanding(page);

  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await expect(page.getByText("Grouped change receipts", { exact: true })).toBeVisible();
  expect(hydrationErrors).toEqual([]);
});

test("cold boot creates one session and keeps the launch runtime banner stable", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const maximumUpdateDepthErrors = captureMaximumUpdateDepthErrors(page);
  const currentSnapshot = structuredClone(snapshots.upload) as Record<string, unknown>;
  const sessionRecord = asRecord(currentSnapshot.session) ?? {};
  currentSnapshot.session = {
    ...sessionRecord,
    session_id: "session-launch-runtime",
    stage: "uploaded",
  };
  currentSnapshot.ai_runtime = {
    launcher_selection: "recommended_quality_cost",
    selection_source: "launcher",
    module_provider_map: {
      module2: "openai",
      module3: "ollama",
      module4: "openai",
    },
    module_model_map: {
      module2: "gpt-5.4-mini",
      module3: "phi4:14b",
      module4: "gpt-5.4",
    },
    desired_module_provider_map: {
      module2: "openai",
      module3: "openai",
      module4: "openai",
    },
    desired_module_model_map: {
      module2: "gpt-5.4-mini",
      module3: "gpt-5.4-mini",
      module4: "gpt-5.4",
    },
    module_fallback_reason_map: {
      module3: "insufficient_quota",
    },
    module_fallback_confirmed_map: {
      module3: true,
    },
  };

  let createCalls = 0;
  let fetchCalls = 0;

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => {
      createCalls += 1;
      return currentSnapshot;
    },
    onFetchSession: () => {
      fetchCalls += 1;
      return currentSnapshot;
    },
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
  });

  await page.goto("/?view=classic&step=upload");
  await switchToClassicIfNeeded(page);
  await expectAnalyzeLanding(page);
  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
  await expect(page.getByText(/Requested preset:\s*Recommended Quality Cost/i)).toBeVisible();
  await expect(page.getByText(/Effective:\s*Ollama \/ phi4:14b/i)).toBeVisible();
  await expect(page.getByText("Fallback confirmed for this launch")).toBeVisible();
  await expect(page.getByText("insufficient_quota")).toBeVisible();

  await page.waitForTimeout(750);
  expect(createCalls).toBe(1);
  expect(fetchCalls).toBe(0);
  expect(maximumUpdateDepthErrors).toEqual([]);
});

test("session query restore fetches once and shows launch runtime details immediately", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.completeRepair) as Record<string, unknown>;
  const sessionRecord = asRecord(currentSnapshot.session) ?? {};
  currentSnapshot.session = {
    ...sessionRecord,
    session_id: "session-runtime-restore",
  };
  currentSnapshot.ai_runtime = {
    launcher_selection: "recommended_quality_cost",
    selection_source: "launcher",
    module_provider_map: {
      module2: "openai",
      module3: "ollama",
      module4: "openai",
    },
    module_model_map: {
      module2: "gpt-5.4-mini",
      module3: "phi4:14b",
      module4: "gpt-5.4",
    },
    desired_module_provider_map: {
      module2: "openai",
      module3: "openai",
      module4: "openai",
    },
    desired_module_model_map: {
      module2: "gpt-5.4-mini",
      module3: "gpt-5.4-mini",
      module4: "gpt-5.4",
    },
    module_fallback_reason_map: {
      module3: "insufficient_quota",
    },
    module_fallback_confirmed_map: {
      module3: true,
    },
  };

  let createCalls = 0;
  let fetchCalls = 0;

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => {
      createCalls += 1;
      return currentSnapshot;
    },
    onFetchSession: () => {
      fetchCalls += 1;
      return currentSnapshot;
    },
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
  });

  await page.goto("/?view=classic&step=upload&session=session-runtime-restore");
  await switchToClassicIfNeeded(page);
  await expectAnalyzeLanding(page);
  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
  await expect(page.getByText(/Requested preset:\s*Recommended Quality Cost/i)).toBeVisible();
  await expect(page.getByText(/Effective:\s*Ollama \/ phi4:14b/i)).toBeVisible();

  await page.waitForTimeout(750);
  expect(createCalls).toBe(0);
  expect(fetchCalls).toBe(1);
});

test("launch runtime banner shows the local best quality tier and concrete Ollama models", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const currentSnapshot = structuredClone(snapshots.upload) as Record<string, unknown>;
  const sessionRecord = asRecord(currentSnapshot.session) ?? {};
  currentSnapshot.session = {
    ...sessionRecord,
    session_id: "session-local-best-quality",
    stage: "uploaded",
  };
  currentSnapshot.ai_runtime = {
    launcher_selection: "local_best_quality",
    selection_source: "launcher",
    module_provider_map: {
      module2: "ollama",
      module3: "ollama",
      module4: "ollama",
    },
    module_model_map: {
      module2: "qwen2.5:14b",
      module3: "qwen2.5:14b",
      module4: "qwen2.5:32b",
    },
    desired_module_provider_map: {
      module2: "ollama",
      module3: "ollama",
      module4: "ollama",
    },
    desired_module_model_map: {
      module2: "qwen2.5:14b",
      module3: "qwen2.5:14b",
      module4: "qwen2.5:32b",
    },
  };

  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => currentSnapshot,
    onCreateSession: () => currentSnapshot,
    onFetchSession: () => currentSnapshot,
    onProfileSuccess: () => currentSnapshot,
    onRepairPlanSuccess: () => currentSnapshot,
  });

  await page.goto("/?view=classic&step=upload");
  await switchToClassicIfNeeded(page);
  await expectAnalyzeLanding(page);
  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
  await expect(page.getByText(/Requested preset:\s*Local Best Quality/i)).toBeVisible();
  await expect(page.getByText(/Requested:\s*Ollama \/ qwen2\.5:14b/i)).toHaveCount(2);
  await expect(page.getByText(/Effective:\s*Ollama \/ qwen2\.5:14b/i)).toHaveCount(2);
  await expect(page.getByText(/Requested:\s*Ollama \/ qwen2\.5:32b/i)).toHaveCount(1);
  await expect(page.getByText(/Effective:\s*Ollama \/ qwen2\.5:32b/i)).toHaveCount(1);
});

test("hc_showcase_payer_balance_denial demo smoke keeps Module 3 grounded on balance and denial", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const semanticSnapshot = buildSemanticSnapshot(structuredClone(snapshots.completeRepair));
  const payerPrompt = "Which insurance types have the highest average charges, and how does age differ across them?";
  const payerSnapshot = buildDraftContractSnapshot(semanticSnapshot, { prompt: payerPrompt });
  const currentSnapshot = {
    ...payerSnapshot,
    ai_runtime: buildLocalBestQualityRuntime(),
  };

  await installDemoContractSmokeRoutes(page, currentSnapshot);
  await seedPersistedSession(page, "session-upload", {
    appViewMode: "classic",
    workflowStep: "contract",
  });
  await page.goto("/?view=classic&step=contract&session=session-upload");

  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
  await expect(page.getByText(/Requested preset:\s*Local Best Quality/i)).toBeVisible();
  await expect(page.getByTestId("report-contract-root")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("contract-question-prompt")).toHaveValue(payerPrompt);
  await expect(page.getByText(/Evidence:\s*bal_amt/i)).toBeVisible();
  await expect(page.locator('[data-testid^="suggested-question-"]').first()).toBeVisible();
  await expect(page.getByText(/balance/i).first()).toBeVisible();
  await expect(page.getByText(/denial/i).first()).toBeVisible();
  await expect(page.getByTestId("confirm-report-contract")).toBeVisible();
  await expect(page.getByTestId("confirm-report-contract")).toBeEnabled();
});

test("hc_upload_wait_by_patient_segment demo smoke keeps Module 3 grounded on wait time", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const semanticSnapshot = buildSemanticSnapshot(structuredClone(snapshots.completeRepair));
  const ehrPrompt = "Which patient segments are experiencing the longest ED waits?";
  const ehrSnapshot = buildDraftContractSnapshot(semanticSnapshot, { prompt: ehrPrompt });
  const currentSnapshot = {
    ...ehrSnapshot,
    ai_runtime: buildLocalBestQualityRuntime(),
  };

  await installDemoContractSmokeRoutes(page, currentSnapshot);
  await seedPersistedSession(page, "session-upload", {
    appViewMode: "classic",
    workflowStep: "contract",
  });
  await page.goto("/?view=classic&step=contract&session=session-upload");

  await expect(page.getByTestId("launch-runtime-banner")).toBeVisible();
  await expect(page.getByText(/Requested preset:\s*Local Best Quality/i)).toBeVisible();
  await expect(page.getByTestId("report-contract-root")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("contract-question-prompt")).toHaveValue(ehrPrompt);
  await expect(
    page.getByTestId(
      "suggested-question-which-patient-segments-are-experiencing-the-longest-wait-times-before-provider-contact",
    ).getByText(/Evidence:\s*avg_time_to_provider/i),
  ).toBeVisible();
  await expect(page.locator('[data-testid^="suggested-question-"]').first()).toBeVisible();
  await expect(page.getByText(/wait/i).first()).toBeVisible();
  await expect(page.getByText(/provider/i).first()).toBeVisible();
  await expect(page.getByTestId("confirm-report-contract")).toBeVisible();
  await expect(page.getByTestId("confirm-report-contract")).toBeEnabled();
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

  await gotoClassicHome(page);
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

  await gotoClassicHome(page);
  await page.getByRole("button", { name: /Module 2\s+Fix/i }).click();
  await page.getByTestId("repair-page-working_layer").click();

  await expect(page.getByText("Residual risk review", { exact: true })).toBeVisible();
  await expect(page.getByText("Low-confidence repair note: First uncertain repair note for payer cleanup.")).toBeVisible();
  await expect(page.getByText("Low-confidence repair note: Second uncertain repair note for chief complaint cleanup.")).toBeVisible();
  await expect(page.getByText("First uncertain repair note for payer cleanup.", { exact: true })).toBeVisible();
  await expect(page.getByText("Second uncertain repair note for chief complaint cleanup.", { exact: true })).toBeVisible();
  expect(duplicateKeyErrors).toEqual([]);
});

test("guided report keeps trust accessible when the report is blocked without a rendered draft", async ({ page }) => {
  const snapshots = buildMockSnapshots();
  const blockedSnapshot = buildConfirmedContractSnapshot(
    buildDraftContractSnapshot(buildSemanticSnapshot(structuredClone(snapshots.completeRepair)), {
      prompt: "Show the current backlog risk and explain why report generation was blocked.",
    }),
  ) as Record<string, unknown>;

  blockedSnapshot.session = {
    ...(asRecord(blockedSnapshot.session) ?? {}),
    session_id: "session-report-blocked",
    stage: "report_ready",
  };
  blockedSnapshot.run_state = {
    module: "report",
    status: "blocked",
    progress_phase: "Report generation blocked",
    last_error: "Report QC blocked export because the generated narrative stayed too shallow.",
    retry_hint: "Review trust details, then regenerate after revising the report definition.",
    detail: ["A deterministic QC block prevented export and draft publication."],
  };
  blockedSnapshot.report_generation_run = {
    status: "blocked",
    current_stage: "repairing_plan",
    started_at: "2026-03-27T05:00:00Z",
    completed_at: "2026-03-27T05:01:20Z",
    active_operation: "repairing_plan",
    watchdog_status: "blocked",
    stale_reason: "Recovery exhausted",
  };
  blockedSnapshot.report_quality_check = {
    verdict: "fail",
    score: 0.42,
    summary: ["The draft was blocked before export because the report quality gates failed."],
    export_blocked: true,
    auto_fixes_applied: [],
    checks: [
      {
        check_id: "narrative-depth",
        title: "Narrative quality",
        verdict: "fail",
        summary: "The draft did not provide a decision-grade explanation.",
        detail: "The narrative never moved beyond a generic summary, so the draft was blocked.",
        fix_suggestion: "Revise the report definition or regenerate with a clearer operator question.",
      },
    ],
  };
  blockedSnapshot.methodology = {
    deterministic_boundary: ["Only confirmed working-layer-safe fields were used."],
    report_qc_summary: ["The report was blocked before export because the narrative quality check failed."],
    formula_drilldown: ["Open incidents = SUM(open_incidents) grouped by queue."],
  };
  blockedSnapshot.rendered_report = null;
  blockedSnapshot.computed_report_data = null;
  blockedSnapshot.report_brief = null;
  blockedSnapshot.report_plan = {
    generated_at: "2026-03-27T04:58:00Z",
    archetype: "Operational Monitoring View",
    report_mode: "operational",
    story_title: "Queue risk watch",
    story_subtitle: "Blocked before export by report QC.",
    narrative_goals: [],
    assumptions: [],
    sections: [],
  };

  await seedPersistedSession(page, "session-report-blocked");
  await installMockWorkflowRoutes(page, {
    currentSnapshot: () => blockedSnapshot,
    onProfileSuccess: () => blockedSnapshot,
    onRepairPlanSuccess: () => blockedSnapshot,
    onFetchSession: () => blockedSnapshot,
    onCreateSession: () => blockedSnapshot,
  });
  await page.route(/\/api\/sessions\/session-report-blocked\/methodology$/, async (route) => {
    await json(route, blockedSnapshot);
  });

  await page.goto("/?view=guided&step=report&session=session-report-blocked");
  const guidedReportStep = page.getByTestId("guided-report-step");
  await expect(guidedReportStep).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("guided-report-view-trust")).toBeVisible();
  await expect(page.getByTestId("trust-canvas")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("Report QC verdict", { exact: true })).toBeVisible();
  await expect(page.getByText("Blocked", { exact: true })).toBeVisible();
  await expect(
    page.getByText("The report was blocked before export because the narrative quality check failed.", { exact: true }),
  ).toBeVisible();
});

async function installCompletionRoutes(page: Page, initialSnapshot: Record<string, unknown>) {
  let mockedSnapshot = structuredClone(initialSnapshot);
  let followUpThread = asObjectArray(mockedSnapshot.report_follow_up_thread);
  let pendingSettledSnapshot: Record<string, unknown> | null = null;
  let reportPollsBeforeSettle = 0;
  const starterPrompts = [
    "Which queue needs the next escalation?",
    "What changed most since the prior reporting window?",
    "Should this become a new report question?",
  ];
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

  await page.route(/\/api\/sessions\/[^/]+\/report-status$/, async (route) => {
    if (reportPollsBeforeSettle > 0) {
      reportPollsBeforeSettle -= 1;
      await json(route, mockedSnapshot);
      return;
    }
    if (pendingSettledSnapshot) {
      mockedSnapshot = pendingSettledSnapshot;
      pendingSettledSnapshot = null;
    }
    await json(route, mockedSnapshot);
  });

  await page.route(/\/api\/sessions\/[^/]+$/, async (route) => {
    if (reportPollsBeforeSettle > 0) {
      reportPollsBeforeSettle -= 1;
      await json(route, mockedSnapshot);
      return;
    }
    if (pendingSettledSnapshot) {
      mockedSnapshot = pendingSettledSnapshot;
      pendingSettledSnapshot = null;
    }
    await json(route, mockedSnapshot);
  });

  await page.route(/\/api\/sessions\/[^/]+\/report-follow-up$/, async (route) => {
    if (route.request().method() === "GET") {
      await json(route, {
        latest_turn: followUpThread.length > 0 ? followUpThread[followUpThread.length - 1] : null,
        thread: followUpThread,
        starter_prompts: starterPrompts,
      });
      return;
    }

    const payload = JSON.parse(route.request().postData() ?? "{}") as { question?: string };
    const question = payload.question ?? "";
    const normalizedQuestion = question.toLowerCase();
    const nextTurn = normalizedQuestion.includes("escalation")
      ? {
          turn_id: `turn-${followUpThread.length + 1}`,
          question,
          answer: "Queue B is carrying the highest combined open backlog and overdue SLA pressure.",
          outcome: "answered_from_dataset",
          source_classification: "dataset_query",
          evidence: [
            {
              label: "Metric: backlog_sla_pressure",
              source_type: "computed_report_data",
              source_ref: "metrics.backlog_sla_pressure",
            },
            {
              label: "Dimension: queue",
              source_type: "semantic_model",
              source_ref: "fields.queue",
            },
          ],
          used_dataset_query: true,
          suggested_actions: [
            {
              action: "new_section",
              label: "Promote to new section",
              prompt: "Which queue needs the next escalation based on the current backlog and SLA risk?",
            },
            {
              action: "report_revision",
              label: "Use as report revision",
              prompt: "Rebuild the report around queue backlog and SLA pressure by queue.",
            },
            {
              action: "new_question",
              label: "Use as new report question",
              prompt: "Which queue should the next report compare for backlog and SLA pressure?",
            },
          ],
          provider: "openai",
          model: "gpt-5.4-mini",
          created_at: "2026-03-27T06:05:00Z",
        }
      : normalizedQuestion.includes("change the visual")
        ? {
            turn_id: `turn-${followUpThread.length + 1}`,
            question,
            answer: "Choose a validated replacement visual for Section 1. Pick one of the grounded options below so the change can be applied safely.",
            outcome: "actionable_report_edit",
            source_classification: "actionable_report_edit",
            evidence: [
              {
                label: "Section 1",
                source_type: "rendered_report",
                source_ref: "queue-risk",
              },
              {
                label: "Current storyboard",
                source_type: "rendered_report",
                source_ref: "Queue risk watch",
              },
            ],
            used_dataset_query: false,
            suggested_actions: [],
            edit_proposal: {
              intent: "change_visual",
              state: "needs_input",
              summary: "Choose a validated replacement visual for Section 1.",
              rationale: "These alternatives are grounded in the current computed section payload.",
              apply_route: "storyboard_update",
              requires_regeneration: true,
              targets: [
                {
                  block_id: "queue-risk",
                  block_ordinal: 1,
                  block_title: "Queue risk concentration",
                },
              ],
              preview_summary: [
                "Section 1 can swap to a different validated visual without changing the report question.",
              ],
              choices: [
                {
                  choice_id: "queue-risk:box_plot",
                  label: "Box Plot",
                  detail: "Use Box Plot for Section 1.",
                  apply_route: "storyboard_update",
                  requires_regeneration: true,
                },
                {
                  choice_id: "queue-risk:matrix_table",
                  label: "Matrix Table",
                  detail: "Use Matrix Table for Section 1.",
                  apply_route: "storyboard_update",
                  requires_regeneration: true,
                },
              ],
            },
            provider: "openai",
            model: "gpt-5.4-mini",
            created_at: "2026-03-27T06:05:00Z",
          }
        : normalizedQuestion.includes("4th part") || normalizedQuestion.includes("storyboard") || normalizedQuestion.includes("longer")
          ? {
              turn_id: `turn-${followUpThread.length + 1}`,
              question,
              answer: "Add a supported Section 2 to extend the storyboard. Pick one of the grounded options below so the change can be applied safely.",
              outcome: "actionable_report_edit",
              source_classification: "actionable_report_edit",
              evidence: [
                {
                  label: "Current storyboard",
                  source_type: "rendered_report",
                  source_ref: "Queue risk watch",
                },
              ],
              used_dataset_query: false,
              suggested_actions: [],
              edit_proposal: {
                intent: "add_section",
                state: "needs_input",
                summary: "Add a supported Section 2 to extend the storyboard.",
                rationale: "These options lengthen the report without changing the current report question beyond its safe scope.",
                apply_route: "storyboard_update",
                requires_regeneration: true,
                preview_summary: [
                  "The report can safely add one supporting section tied to the current backlog and SLA story.",
                ],
                choices: [
                  {
                    choice_id: "add-trend-section",
                    label: "Add Section 2: trend over opened_at",
                    detail: "Adds a time-based extension of the current primary metric.",
                    apply_route: "storyboard_update",
                    requires_regeneration: true,
                  },
                  {
                    choice_id: "add-evidence-section",
                    label: "Add Section 2: evidence appendix",
                    detail: "Adds a supporting evidence-oriented section tied to the current report scope.",
                    apply_route: "storyboard_update",
                    requires_regeneration: true,
                  },
                ],
              },
              provider: "openai",
              model: "gpt-5.4-mini",
              created_at: "2026-03-27T06:05:00Z",
            }
          : {
              turn_id: `turn-${followUpThread.length + 1}`,
              question,
              answer: "This follow-up stays grounded in the current report, but it should become a separate report question.",
              outcome: "requires_report_revision",
              source_classification: "revision_request",
              evidence: [
                {
                  label: "Scope exceeded current report",
                  source_type: "report_brief",
                  source_ref: "executive_thesis",
                },
              ],
              used_dataset_query: false,
              suggested_actions: [
                {
                  action: "new_question",
                  label: "Use as new report question",
                  prompt: "Which queue should the next report compare for backlog and SLA pressure?",
                },
              ],
              provider: "openai",
              model: "gpt-5.4-mini",
              created_at: "2026-03-27T06:05:00Z",
            };

    followUpThread = [...followUpThread, nextTurn];
    mockedSnapshot = {
      ...mockedSnapshot,
      report_follow_up_thread: followUpThread,
    };

    await json(route, {
      latest_turn: nextTurn,
      thread: followUpThread,
      starter_prompts: starterPrompts,
    });
  });

  await page.route(/\/api\/sessions\/[^/]+\/report-follow-up\/[^/]+\/apply$/, async (route) => {
    const payload = JSON.parse(route.request().postData() ?? "{}") as { choice_id?: string | null };
    const turnId = route.request().url().split("/").slice(-2)[0];
    const turnIndex = followUpThread.findIndex((turn) => String(turn.turn_id) === turnId);
    expect(turnIndex).toBeGreaterThanOrEqual(0);
    const currentTurn = { ...followUpThread[turnIndex] };
    const proposal = asRecord(currentTurn.edit_proposal) ?? {};
    const choices = asObjectArray(proposal.choices);
    const selectedChoice = payload.choice_id
      ? (asRecord(choices.find((choice) => String(asRecord(choice)?.choice_id) === payload.choice_id)) ?? null)
      : (asRecord(choices[0]) ?? null);
    const appliedLabel = typeof selectedChoice?.label === "string" ? selectedChoice.label : "Requested change";
    const chosenVisualKind =
      typeof payload.choice_id === "string" && payload.choice_id.includes(":")
        ? payload.choice_id.split(":").pop() ?? null
        : null;

    const updatedTurn = {
      ...currentTurn,
      answer: `${appliedLabel} is ready to apply. The change has been sent to report regeneration.`,
      applied_at: "2026-03-27T06:07:00Z",
      applied_via: typeof selectedChoice?.apply_route === "string" ? selectedChoice.apply_route : "storyboard_update",
      applied_summary: [
        `Applied ${appliedLabel} through Ask / Explore.`,
        "Report regeneration started in the background.",
      ],
      edit_proposal: {
        ...proposal,
        state: "ready",
        choices: [],
        preview_summary: [
          typeof selectedChoice?.detail === "string" ? selectedChoice.detail : `Apply ${appliedLabel}.`,
          ...(Array.isArray(proposal.preview_summary) ? proposal.preview_summary : []),
        ],
      },
    };

    followUpThread = followUpThread.map((turn, index) => (index === turnIndex ? updatedTurn : turn));

    const storyboard = asRecord(mockedSnapshot.report_storyboard);
    const storyboardBlocks = asObjectArray(storyboard?.blocks).map((block) => ({ ...block }));
    if (storyboardBlocks.length > 0 && chosenVisualKind) {
      storyboardBlocks[0] = {
        ...storyboardBlocks[0],
        recommended_visual: chosenVisualKind,
        selection_reason: `Ask / Explore applied ${appliedLabel} to Section 1.`,
      };
    }

    const renderedReport = asRecord(mockedSnapshot.rendered_report);
    const renderedBlocks = asObjectArray(renderedReport?.blocks).map((block) => ({ ...block }));
    if (renderedBlocks.length > 1) {
      const body = asRecord(renderedBlocks[1].body);
      renderedBlocks[1] = {
        ...renderedBlocks[1],
        body: {
          ...(body ?? {}),
          paragraphs: [
            `Ask / Explore applied ${appliedLabel} to Section 1.`,
            "The regenerated report kept the current queue-risk thesis while updating the presentation choice.",
          ],
        },
      };
    }

    const runningSnapshot: Record<string, unknown> = {
      ...mockedSnapshot,
      report_follow_up_thread: followUpThread,
      report_storyboard: storyboard
        ? {
            ...storyboard,
            blocks: storyboardBlocks,
          }
        : mockedSnapshot.report_storyboard,
      report_generation_run: {
        status: "running",
        current_stage: "interpreting_storyboard",
        detail: ["Regenerating the report after an Ask / Explore change."],
        preferred_provider: "openai",
        preferred_model: "gpt-5.4-mini",
        effective_provider: "openai",
        effective_model: "gpt-5.4-mini",
        started_at: "2026-03-27T06:07:00Z",
      },
      run_state: {
        ...(asRecord(mockedSnapshot.run_state) ?? {}),
        module: "report",
        status: "running",
        progress_phase: "Interpreting storyboard",
        last_error: null,
        retry_hint: "Report regeneration is running in the background.",
      },
      session: {
        ...(asRecord(mockedSnapshot.session) ?? {}),
        stage: "report_generation_started",
      },
    };

    const settledSnapshot: Record<string, unknown> = {
      ...runningSnapshot,
      report_generation_run: {
        status: "complete",
        current_stage: "complete",
        detail: ["Ask / Explore change applied and the report was regenerated."],
        preferred_provider: "openai",
        preferred_model: "gpt-5.4-mini",
        effective_provider: "openai",
        effective_model: "gpt-5.4-mini",
        started_at: "2026-03-27T06:07:00Z",
        completed_at: "2026-03-27T06:07:03Z",
      },
      run_state: {
        ...(asRecord(runningSnapshot.run_state) ?? {}),
        status: "complete",
        progress_phase: null,
        retry_hint: null,
      },
      rendered_report: {
        ...(renderedReport ?? {}),
        revision_count: Number(renderedReport?.revision_count ?? 0) + 1,
        blocks: renderedBlocks,
      },
      methodology: buildMethodologySnapshot({
        snapshot: {
          ...runningSnapshot,
          rendered_report: {
            ...(renderedReport ?? {}),
            revision_count: Number(renderedReport?.revision_count ?? 0) + 1,
            blocks: renderedBlocks,
          },
        },
        refinementInstruction: latestRefinementInstruction(mockedSnapshot),
        exportArtifacts: asObjectArray(asRecord(mockedSnapshot.rendered_report)?.export_artifacts),
        evaluationSummary: stringArray(asRecord(mockedSnapshot.evaluation_results)?.summary),
        evaluationOutcomes: asObjectArray(asRecord(mockedSnapshot.evaluation_results)?.outcomes),
      }),
    };

    mockedSnapshot = runningSnapshot;
    pendingSettledSnapshot = settledSnapshot;
    reportPollsBeforeSettle = 1;

    await json(route, runningSnapshot);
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
    onUpload,
    onProfileSuccess,
    onRepairPlanSuccess,
    onApproveRepairs,
    onReportContractConfirm,
    onReportIntentDraft,
    onReportSuggestions,
    onWorkingLayerPreview,
    onLoadDemo,
    demoDatasets,
    profileFailure,
    repairPlanFailure,
  }: {
    currentSnapshot: () => Record<string, unknown>;
    onCreateSession: () => Record<string, unknown>;
    onFetchSession: () => Record<string, unknown>;
    onUpload?: () => Record<string, unknown>;
    onProfileSuccess: () => Record<string, unknown>;
    onRepairPlanSuccess: () => Record<string, unknown>;
    onApproveRepairs?: (payload: Record<string, unknown>) => Record<string, unknown>;
    onReportContractConfirm?: (payload: Record<string, unknown>) => Record<string, unknown>;
    onReportIntentDraft?: (payload: Record<string, unknown>) => Promise<Record<string, unknown>> | Record<string, unknown>;
    onReportSuggestions?: (payload: Record<string, unknown>) => Promise<Record<string, unknown>> | Record<string, unknown>;
    onWorkingLayerPreview?: (requestUrl: URL) => Record<string, unknown>;
    onLoadDemo?: (datasetId: string) => Record<string, unknown>;
    demoDatasets?: Record<string, unknown>[];
    profileFailure?: () => boolean;
    repairPlanFailure?: () => boolean;
  },
) {
  let snapshotOverride: Record<string, unknown> | null = null;
  const activeSnapshot = () => snapshotOverride ?? currentSnapshot();

  await page.route(/\/api\/reference\/demo-datasets$/, async (route) => {
    await json(route, { datasets: demoDatasets ?? [] });
  });

  await page.route(/\/api\/sessions$/, async (route) => {
    snapshotOverride = onCreateSession();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+$/, async (route) => {
    const current = activeSnapshot();
    const nextSnapshot = onFetchSession();
    const activeRunState = asRecord(current.run_state) ?? {};
    const nextRunState = asRecord(nextSnapshot.run_state) ?? {};
    const preferActiveRunState =
      activeRunState.repair_strategy_status === "blocked" || activeRunState.status === "blocked";
    snapshotOverride = {
      ...current,
      ...nextSnapshot,
      session: {
        ...(asRecord(current.session) ?? {}),
        ...(asRecord(nextSnapshot.session) ?? {}),
      },
      run_state: preferActiveRunState
        ? {
            ...nextRunState,
            ...activeRunState,
          }
        : {
            ...activeRunState,
            ...nextRunState,
          },
    };
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/upload$/, async (route) => {
    snapshotOverride = onUpload ? onUpload() : activeSnapshot();
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/load-demo\/[^/]+$/, async (route) => {
    const datasetId = new URL(route.request().url()).pathname.split("/").pop() ?? "";
    snapshotOverride = onLoadDemo ? onLoadDemo(datasetId) : activeSnapshot();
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
      const current = activeSnapshot();
      snapshotOverride = {
        ...current,
        session: {
          ...(asRecord(current.session) ?? {}),
          stage: "profiled",
        },
        run_state: {
          ...(asRecord(current.run_state) ?? {}),
          module: "repair",
          status: "needs_retry",
          repair_strategy_status: "blocked",
          last_error: "Repair strategist is unavailable or returned an invalid response.",
          retry_hint: "Check the strategist provider environment, then retry from the Repair step.",
          detail: ["Repair strategist unavailable."],
        },
        repair_plan: null,
      };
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
    if (onReportIntentDraft) {
      snapshotOverride = await onReportIntentDraft(payload);
      await json(route, snapshotOverride);
      return;
    }
    const prompt = typeof payload.prompt === "string" ? payload.prompt : "";
    const followUpAnswers = asRecord(payload.follow_up_answers) ?? {};
    snapshotOverride = buildDraftContractSnapshot(buildSemanticSnapshot(activeSnapshot()), {
      prompt,
      followUpAnswers,
    });
    await json(route, snapshotOverride);
  });

  await page.route(/\/api\/sessions\/[^/]+\/report-suggestions$/, async (route) => {
    const payload = JSON.parse(route.request().postData() ?? "{}") as Record<string, unknown>;
    if (onReportSuggestions) {
      snapshotOverride = await onReportSuggestions(payload);
      await json(route, snapshotOverride);
      return;
    }
    const prompt = typeof payload.prompt === "string" ? payload.prompt : "";
    snapshotOverride = buildDraftContractSnapshot(buildSemanticSnapshot(activeSnapshot()), {
      prompt,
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

  await page.route(/\/api\/sessions\/[^/]+\/methodology$/, async (route) => {
    await json(route, activeSnapshot());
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
  const normalizedPrompt = normalizeText(prompt);
  if (isPayerPrompt(normalizedPrompt)) {
    return buildPayerDraftContractSnapshot(snapshot, prompt, options?.followUpAnswers);
  }
  if (isEhrPrompt(normalizedPrompt)) {
    return buildEhrDraftContractSnapshot(snapshot, prompt, options?.followUpAnswers);
  }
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
  const suggestedQuestions = [
    {
      question: "Which queue is carrying the most open incidents right now, and how fast is that backlog growing?",
      why_it_matters: "This isolates the queue creating the most operational pressure before the SLA risk becomes widespread.",
      default_report_mode: "operational",
      default_analysis_type: "monitoring",
      default_story_title: "Queue backlog and SLA watch",
      default_decision_summary: "Identify which queue needs intervention first.",
      evidence_metric_id: "open_incidents",
      primary_metric_id: "open_incidents",
      primary_metric_kind: "count",
      evidence_fields: ["queue", "opened_at", "open_incidents"],
      candidate_visual_families: ["line_chart", "grouped_bar_chart"],
      uses_derived_metric: false,
      grounding_confidence: "high",
      reportability_score: 0.94,
      suggestion_batch_id: "mock-incident-batch",
    },
    {
      question: "Where is SLA breach risk rising fastest, and which severity bands are driving it?",
      why_it_matters: "This shows whether the problem is broad backlog growth or a concentrated SLA problem in high-risk work.",
      default_report_mode: "analyst",
      default_analysis_type: "diagnostic",
      default_story_title: "Escalating SLA pressure by severity",
      default_decision_summary: "Pinpoint the severity mix driving breach risk.",
      evidence_metric_id: "breach_rate",
      primary_metric_id: "breach_rate",
      primary_metric_kind: "rate",
      evidence_fields: ["queue", "severity", "breach_rate"],
      candidate_visual_families: ["heatmap", "grouped_bar_chart"],
      uses_derived_metric: false,
      grounding_confidence: "high",
      reportability_score: 0.91,
      suggestion_batch_id: "mock-incident-batch",
    },
    {
      question: "What changed this week in incident backlog, and which queue needs an immediate staffing or routing response?",
      why_it_matters: "This frames the data around near-term operational action instead of passive monitoring.",
      default_report_mode: "operational",
      default_analysis_type: "trend",
      default_story_title: "Weekly backlog intervention watch",
      default_decision_summary: "Determine where to intervene this week.",
      evidence_metric_id: "open_incidents",
      primary_metric_id: "open_incidents",
      primary_metric_kind: "count",
      evidence_fields: ["opened_at", "queue", "open_incidents"],
      candidate_visual_families: ["line_chart", "waterfall"],
      uses_derived_metric: false,
      grounding_confidence: "medium",
      reportability_score: 0.88,
      suggestion_batch_id: "mock-incident-batch",
    },
    {
      question: "Which queue combines the largest backlog with the weakest SLA performance for leadership review?",
      why_it_matters: "This converts the same operational data into a leadership-level risk summary with a clear escalation focus.",
      default_report_mode: "executive",
      default_analysis_type: "comparison",
      default_story_title: "Queue risk summary for leadership",
      default_decision_summary: "Highlight the queue with the worst combined backlog and SLA risk.",
      evidence_metric_id: "breach_rate",
      primary_metric_id: "breach_rate",
      primary_metric_kind: "rate",
      evidence_fields: ["queue", "open_incidents", "breach_rate"],
      candidate_visual_families: ["bullet_chart", "grouped_bar_chart"],
      uses_derived_metric: false,
      grounding_confidence: "medium",
      reportability_score: 0.86,
      suggestion_batch_id: "mock-incident-batch",
    },
  ];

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
      suggested_questions: suggestedQuestions,
    },
    report_storyboard: null,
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
      suggested_questions: suggestedQuestions,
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

function isPayerPrompt(normalizedPrompt: string): boolean {
  return (
    normalizedPrompt.includes("insurance types") ||
    normalizedPrompt.includes("payer") ||
    normalizedPrompt.includes("balance") ||
    normalizedPrompt.includes("denial")
  );
}

function isEhrPrompt(normalizedPrompt: string): boolean {
  return (
    normalizedPrompt.includes("patient segment") ||
    normalizedPrompt.includes("patient segments") ||
    normalizedPrompt.includes("time to provider") ||
    normalizedPrompt.includes("wait") ||
    normalizedPrompt.includes("ehr")
  );
}

function buildPayerDraftContractSnapshot(
  snapshot: Record<string, unknown>,
  prompt: string,
  followUpAnswers?: Record<string, unknown>,
): Record<string, unknown> {
  const normalizedFollowUpAnswers = followUpAnswers ?? {};
  const storyboardBlocks = [
    {
      block_id: "payer-balance",
      title: "Payer balance and denial watch",
      question_answered: "Which insurance types carry the highest unpaid balances and how does age differ across them?",
      primary_measure: "bal_amt",
      comparison_measure: "age",
      grouping_dimension: "payer",
      recommended_visual: "grouped_bar_chart",
      selection_reason: "Payer balance is the clearest primary measure for the requested comparison.",
      status: "draft",
    },
  ];
  const suggestedQuestions = [
    {
      question: "Which insurance types carry the highest unpaid balances and denial concentration, and how does age differ across them?",
      why_it_matters: "This keeps the report focused on balance and denial pressure by payer while still comparing patient age across those groups.",
      default_report_mode: "executive",
      default_analysis_type: "comparison",
      default_story_title: "Payer balance, denial, and age comparison",
      default_decision_summary: "Compare balance and denial burden by insurance type and age.",
      evidence_metric_id: "bal_amt",
      primary_metric_id: "bal_amt",
      primary_metric_kind: "currency",
      evidence_fields: ["payer", "plan_name", "bal_amt", "age", "total_charges"],
      candidate_visual_families: ["grouped_bar_chart", "stacked_bar_chart"],
      uses_derived_metric: false,
      grounding_confidence: "high",
      reportability_score: 0.96,
      suggestion_batch_id: "mock-payer-balance-batch",
    },
    {
      question: "Where are denial patterns concentrated across insurance groups and plan names?",
      why_it_matters: "Denial pressure often explains why balance changes matter operationally, so this preserves the revenue-cycle angle.",
      default_report_mode: "operational",
      default_analysis_type: "diagnostic",
      default_story_title: "Denial concentration by payer",
      default_decision_summary: "Identify which payer groups need attention for denials.",
      evidence_metric_id: "denial_rate",
      primary_metric_id: "denial_rate",
      primary_metric_kind: "rate",
      evidence_fields: ["payer", "plan_name", "denial_rate"],
      candidate_visual_families: ["heatmap", "grouped_bar_chart"],
      uses_derived_metric: true,
      grounding_confidence: "high",
      reportability_score: 0.93,
      suggestion_batch_id: "mock-payer-balance-batch",
    },
    {
      question: "How does average age differ across the highest-balance payer segments?",
      why_it_matters: "This preserves the age comparison without drifting away from the balance question.",
      default_report_mode: "executive",
      default_analysis_type: "comparison",
      default_story_title: "Age comparison by payer balance",
      default_decision_summary: "Compare age across the most pressured payer groups.",
      evidence_metric_id: "age",
      primary_metric_id: "age",
      primary_metric_kind: "measure",
      evidence_fields: ["payer", "age", "bal_amt"],
      candidate_visual_families: ["grouped_bar_chart", "bullet_chart"],
      uses_derived_metric: false,
      grounding_confidence: "medium",
      reportability_score: 0.9,
      suggestion_batch_id: "mock-payer-balance-batch",
    },
  ];

  return {
    ...snapshot,
    report_intent: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      raw_prompt: prompt,
      operator_question: prompt,
      decision_summary: "Compare payer balance pressure and denial concentration across insurance types.",
      audience: "executive",
      analysis_type: "comparison",
      what_i_heard: [
        "Compare payer groups instead of generic encounter trends.",
        "Keep the report focused on balance, denial, and age comparisons.",
      ],
      what_will_be_built: [
        "A payer comparison section with balance, denial, and age evidence.",
      ],
      what_still_needs_your_answer: [],
      semantic_model_explainer:
        "The semantic model interprets the cleaned working layer so Module 4 only counts, groups, and compares safe payer fields.",
      quality_notes: [
        "Drafted from payer-safe fields only.",
        "Balance and denial were selected because the prompt is a payer comparison.",
      ],
      strategy_provider: "ollama",
      strategy_model: "qwen2.5:14b",
      suggested_questions: suggestedQuestions,
    },
    report_storyboard: null,
    report_contract: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      entity_name: "payer_revenue_cycle",
      grain: "one row per encounter",
      safe_fields: ["payer", "plan_name", "bal_amt", "total_charges", "paid_amount", "age", "denial_rate"],
      business_question: prompt,
      decision_summary: "Compare payer balance pressure and denial concentration across insurance types.",
      audience: "executive",
      analysis_type: "comparison",
      recommended_archetype: "Executive Comparison View",
      primary_measure: "bal_amt",
      comparison_measure: "age",
      primary_dimension: "payer",
      primary_time_field: null,
      what_i_heard: [
        "Compare payer groups instead of generic encounter trends.",
        "Keep the report focused on balance, denial, and age comparisons.",
      ],
      what_will_be_built: ["A payer comparison section with balance, denial, and age evidence."],
      what_still_needs_your_answer: [],
      analysis_blocks: storyboardBlocks,
      follow_up_questions: [],
      follow_up_answers: normalizedFollowUpAnswers,
      caveats: ["Denial rate remains reviewable as a secondary operational signal."],
      strategy_provider: "ollama",
      strategy_model: "qwen2.5:14b",
      quality_notes: ["Drafted from payer-safe fields only.", "Balance and denial were selected because the prompt is a payer comparison."],
      raw_prompt: prompt,
      suggested_questions: suggestedQuestions,
      primary_metric_id: "bal_amt",
      primary_metric_kind: "currency",
    },
    intent_brief: {
      business_question: prompt,
      audience: "executive",
      analysis_type: "comparison",
      narrative_direction: "Highlight payer balance pressure and denial concentration before comparing age differences.",
      success_criteria: ["Surface the payer groups with the highest balance pressure.", "Show how age varies across those payer groups."],
      caveats: ["Denial rate remains reviewable as a secondary operational signal."],
      follow_up_questions: [],
      follow_up_answers: normalizedFollowUpAnswers,
      prompt,
    },
    run_state: {
      module: "intent",
      status: "complete",
      progress_phase: "Drafting report contract",
      report_contract_status: "draft",
      detail: ["Module 3 drafted a payer report contract from semantic candidates and the working layer."],
    },
  };
}

function buildEhrDraftContractSnapshot(
  snapshot: Record<string, unknown>,
  prompt: string,
  followUpAnswers?: Record<string, unknown>,
): Record<string, unknown> {
  const normalizedFollowUpAnswers = followUpAnswers ?? {};
  const storyboardBlocks = [
    {
      block_id: "ehr-wait-times",
      title: "ED wait time by patient segment",
      question_answered: "Which patient segments are experiencing the longest ED waits?",
      primary_measure: "avg_time_to_provider",
      comparison_measure: "age",
      grouping_dimension: "patient_segment",
      recommended_visual: "grouped_bar_chart",
      selection_reason: "Average time to provider is the most direct wait-time measure for the prompt.",
      status: "draft",
    },
  ];
  const suggestedQuestions = [
    {
      question: "Which patient segments are experiencing the longest wait times before provider contact?",
      why_it_matters: "This keeps the report tightly aligned to the wait-time question and the patient-segment comparison.",
      default_report_mode: "executive",
      default_analysis_type: "comparison",
      default_story_title: "Patient segment wait time comparison",
      default_decision_summary: "Compare wait times across patient segments.",
      evidence_metric_id: "avg_time_to_provider",
      primary_metric_id: "avg_time_to_provider",
      primary_metric_kind: "derived",
      evidence_fields: ["patient_segment", "arrival_datetime", "provider_seen_datetime"],
      candidate_visual_families: ["grouped_bar_chart", "line_chart"],
      uses_derived_metric: true,
      grounding_confidence: "high",
      reportability_score: 0.97,
      suggestion_batch_id: "mock-ehr-wait-batch",
    },
    {
      question: "Which arrival patterns or acuity segments appear to be driving the longest waits?",
      why_it_matters: "This preserves the operational context without drifting away from wait-time evidence.",
      default_report_mode: "operational",
      default_analysis_type: "diagnostic",
      default_story_title: "Wait-time drivers by segment",
      default_decision_summary: "Identify which segments need operational attention.",
      evidence_metric_id: "avg_time_to_provider",
      primary_metric_id: "avg_time_to_provider",
      primary_metric_kind: "derived",
      evidence_fields: ["patient_segment", "acuity_level", "avg_time_to_provider"],
      candidate_visual_families: ["heatmap", "grouped_bar_chart"],
      uses_derived_metric: true,
      grounding_confidence: "high",
      reportability_score: 0.94,
      suggestion_batch_id: "mock-ehr-wait-batch",
    },
    {
      question: "How do age and wait times move together across the longest-wait segments?",
      why_it_matters: "This keeps age in the story while retaining the core wait-time focus.",
      default_report_mode: "executive",
      default_analysis_type: "comparison",
      default_story_title: "Age and wait-time comparison",
      default_decision_summary: "Compare wait time with age across segments.",
      evidence_metric_id: "avg_time_to_provider",
      primary_metric_id: "avg_time_to_provider",
      primary_metric_kind: "derived",
      evidence_fields: ["patient_segment", "age", "avg_time_to_provider"],
      candidate_visual_families: ["grouped_bar_chart", "bullet_chart"],
      uses_derived_metric: true,
      grounding_confidence: "medium",
      reportability_score: 0.9,
      suggestion_batch_id: "mock-ehr-wait-batch",
    },
  ];

  return {
    ...snapshot,
    report_intent: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      raw_prompt: prompt,
      operator_question: prompt,
      decision_summary: "Compare wait times by patient segment and arrival patterns.",
      audience: "executive",
      analysis_type: "comparison",
      what_i_heard: [
        "Focus the report on wait times rather than a general encounter summary.",
        "Compare patient segments and preserve the age comparison.",
      ],
      what_will_be_built: [
        "A wait-time comparison section grounded in patient-segment evidence.",
      ],
      what_still_needs_your_answer: [],
      semantic_model_explainer:
        "The semantic model interprets the cleaned working layer so Module 4 only counts, groups, and compares safe encounter fields.",
      quality_notes: [
        "Drafted from wait-time-safe fields only.",
        "Wait time and patient segment were selected because the prompt is operational.",
      ],
      strategy_provider: "ollama",
      strategy_model: "qwen2.5:14b",
      suggested_questions: suggestedQuestions,
    },
    report_storyboard: null,
    report_contract: {
      status: "draft",
      generated_at: "2026-03-25T06:50:00Z",
      entity_name: "encounter_wait",
      grain: "one row per encounter",
      safe_fields: ["patient_segment", "arrival_datetime", "provider_seen_datetime", "avg_time_to_provider", "age"],
      business_question: prompt,
      decision_summary: "Compare wait times by patient segment and arrival patterns.",
      audience: "executive",
      analysis_type: "comparison",
      recommended_archetype: "Executive Comparison View",
      primary_measure: "avg_time_to_provider",
      comparison_measure: "age",
      primary_dimension: "patient_segment",
      primary_time_field: "arrival_datetime",
      what_i_heard: [
        "Focus the report on wait times rather than a general encounter summary.",
        "Compare patient segments and preserve the age comparison.",
      ],
      what_will_be_built: ["A wait-time comparison section grounded in patient-segment evidence."],
      what_still_needs_your_answer: [],
      analysis_blocks: storyboardBlocks,
      follow_up_questions: [],
      follow_up_answers: normalizedFollowUpAnswers,
      caveats: ["Age remains a comparison signal rather than a causal claim."],
      strategy_provider: "ollama",
      strategy_model: "qwen2.5:14b",
      quality_notes: ["Drafted from wait-time-safe fields only.", "Wait time and patient segment were selected because the prompt is operational."],
      raw_prompt: prompt,
      suggested_questions: suggestedQuestions,
      primary_metric_id: "avg_time_to_provider",
      primary_metric_kind: "derived",
    },
    intent_brief: {
      business_question: prompt,
      audience: "executive",
      analysis_type: "comparison",
      narrative_direction: "Highlight patient-segment wait times before comparing age differences.",
      success_criteria: ["Surface the patient segments with the longest waits.", "Show how age varies across those segments."],
      caveats: ["Age remains a comparison signal rather than a causal claim."],
      follow_up_questions: [],
      follow_up_answers: normalizedFollowUpAnswers,
      prompt,
    },
    run_state: {
      module: "intent",
      status: "complete",
      progress_phase: "Drafting report contract",
      report_contract_status: "draft",
      detail: ["Module 3 drafted an EHR wait-time report contract from semantic candidates and the working layer."],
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

function buildCompletedReportSnapshot(): Record<string, unknown> {
  const snapshots = buildMockSnapshots();
  const baseSnapshot = buildConfirmedContractSnapshot(
    buildDraftContractSnapshot(buildSemanticSnapshot(structuredClone(snapshots.completeRepair)), {
      prompt: "Which queue needs intervention first based on backlog and SLA risk?",
    }),
  );
  const reportPlan = {
    generated_at: "2026-03-27T06:00:00Z",
    archetype: "Operational Monitoring View",
    report_mode: "operational",
    story_title: "Queue risk watch",
    story_subtitle: "Track the queues with the highest combined backlog and SLA pressure.",
    narrative_goals: ["Surface the queue that needs escalation first."],
    assumptions: ["Backlog and SLA counts were computed from the cleaned working layer."],
    sections: [
      {
        section_id: "queue-risk",
        title: "Queue risk concentration",
        section_type: "comparison",
        question_answered: "Which queue currently carries the most combined backlog and SLA pressure?",
      },
    ],
  };
  const reportBrief = {
    generated_at: "2026-03-27T06:00:03Z",
    report_mode: "operational",
    executive_thesis: "Queue B is the clearest intervention target because it combines the largest backlog with the highest overdue SLA load.",
    audience_summary: "Operations leaders need to reallocate staffing toward Queue B before backlog spillover worsens.",
    executive_summary: [
      "Queue B has the largest combined backlog and overdue SLA pressure in the current reporting window.",
      "Queue A is elevated but materially below Queue B on both open volume and overdue work.",
    ],
    sections: [
      {
        section_id: "queue-risk",
        title: "Queue risk concentration",
        why_this_section_exists: "This section shows which queue needs escalation first and why the recommendation is grounded.",
        narrative_paragraphs: [
          "Queue B is carrying the highest combined backlog and overdue SLA pressure in the current window.",
          "The gap versus Queue A is large enough that the next staffing or routing intervention should focus on Queue B first.",
        ],
        insight_claims: [
          "Queue B has the largest backlog_sla_pressure score in the cleaned working layer.",
          "Queue A is the second-highest queue, but the gap is not close enough to justify split escalation.",
        ],
        audience_fit: "strong",
        relevance_score: 0.93,
        metric_focus: ["backlog_sla_pressure"],
      },
    ],
    what_the_data_says: ["Queue B is the highest-risk queue in the current snapshot."],
    what_it_suggests: ["Escalate Queue B before Queue A to reduce overdue spillover."],
    why_it_matters_now: ["Current SLA misses are concentrated enough that delaying intervention increases near-term breach risk."],
    insight_claims: ["Queue B remains the highest-risk queue after working-layer cleanup."],
  };
  const computedReportData = {
    metrics: [
      {
        name: "backlog_sla_pressure",
        value: 184,
        unit: "tickets",
        context: "Open backlog plus overdue SLA count for the current reporting window.",
        aggregation: "sum",
        valid_row_count: 84,
        excluded_row_count: 0,
      },
      {
        name: "queue_b_overdue_rate",
        value: 0.37,
        unit: "percentage",
        context: "Share of Queue B work currently overdue against SLA.",
        aggregation: "average",
        valid_row_count: 42,
        excluded_row_count: 0,
      },
    ],
    sections: [
      {
        section_id: "queue-risk",
        title: "Queue risk concentration",
        section_type: "comparison",
        question_answered: "Which queue currently carries the most combined backlog and SLA pressure?",
        why_this_section_exists: "This section identifies where the next escalation should land.",
        metrics: [
          {
            name: "backlog_sla_pressure",
            value: 184,
            unit: "tickets",
          },
        ],
        visuals: [
          {
            visual_id: "queue-risk-primary",
            kind: "grouped_bar_chart",
            title: "Queue backlog vs overdue SLA",
            is_selected: true,
            supports_chart: true,
            visual_rationale: "A grouped bar chart compares open backlog and overdue SLA counts across queues without collapsing the two signals.",
            columns: ["queue", "open_backlog", "overdue_sla"],
            rows: [
              { queue: "Queue B", open_backlog: 112, overdue_sla: 72 },
              { queue: "Queue A", open_backlog: 91, overdue_sla: 41 },
              { queue: "Queue C", open_backlog: 58, overdue_sla: 19 },
            ],
          },
          {
            visual_id: "queue-risk-table",
            kind: "matrix_table",
            title: "Queue evidence table",
            supports_chart: false,
            columns: ["queue", "open_backlog", "overdue_sla", "pressure_score"],
            rows: [
              { queue: "Queue B", open_backlog: 112, overdue_sla: 72, pressure_score: 184 },
              { queue: "Queue A", open_backlog: 91, overdue_sla: 41, pressure_score: 132 },
              { queue: "Queue C", open_backlog: 58, overdue_sla: 19, pressure_score: 77 },
            ],
          },
        ],
        evidence_rows: [
          { queue: "Queue B", open_backlog: 112, overdue_sla: 72, pressure_score: 184 },
          { queue: "Queue A", open_backlog: 91, overdue_sla: 41, pressure_score: 132 },
        ],
      },
    ],
    caveats: ["The comparison reflects the current working-layer snapshot, not a forecast."],
  };
  const reportQualityCheck = {
    verdict: "warn",
    score: 0.88,
    summary: ["The draft is grounded and exportable, with a warning to review queue staffing assumptions."],
    issues: [],
    auto_fixes_applied: [],
    export_blocked: false,
  };
  const renderedReport = {
    title_text: "Queue risk watch",
    subtitle: "Operational view of the queues with the highest combined backlog and SLA pressure.",
    archetype: "Operational Monitoring View",
    report_mode: "operational",
    export_ready: true,
    revision_count: 1,
    template_variant: "operational-briefing",
    blocks: [
      {
        block_id: "report-summary",
        kind: "summary",
        body: {
          paragraphs: [
            "Queue B is carrying the highest combined backlog and overdue SLA pressure.",
            "The gap versus Queue A is large enough that the next intervention should focus on Queue B first.",
          ],
        },
      },
      {
        block_id: "report-section-queue-risk",
        kind: "section_summary",
        body: {
          paragraphs: [
            "Queue B is the highest-risk queue in the current window.",
            "Queue A remains elevated but does not currently warrant the first escalation.",
          ],
        },
      },
    ],
    export_artifacts: [],
  };

  const snapshot: Record<string, unknown> = {
    ...baseSnapshot,
    session: {
      ...(asRecord(baseSnapshot.session) ?? {}),
      session_id: "session-report-ready",
      stage: "report_generated",
    },
    run_state: {
      module: "report",
      status: "completed",
      progress_phase: "Report generated",
      detail: ["The report draft is available for review."],
      last_error: null,
      retry_hint: null,
    },
    report_generation_run: {
      status: "completed",
      current_stage: "rendering_report",
      active_operation: "rendering_report",
      started_at: "2026-03-27T06:00:00Z",
      completed_at: "2026-03-27T06:00:08Z",
      preferred_provider: "openai",
      preferred_model: "gpt-5.4-mini",
      effective_provider: "openai",
      effective_model: "gpt-5.4-mini",
      detail: ["Background generation completed successfully."],
      watchdog_status: "healthy",
      stale_reason: null,
    },
    report_plan: reportPlan,
    report_brief: reportBrief,
    computed_report_data: computedReportData,
    report_quality_check: reportQualityCheck,
    rendered_report: renderedReport,
    refinement_history: [],
    evaluation_results: null,
    report_follow_up_thread: [],
  };

  return {
    ...snapshot,
    methodology: buildMethodologySnapshot({
      snapshot,
      refinementInstruction: null,
      exportArtifacts: [],
      evaluationSummary: [],
      evaluationOutcomes: [],
    }),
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
