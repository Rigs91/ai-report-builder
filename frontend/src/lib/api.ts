import type {
  DemoDatasetInfo,
  RefinementScope,
  IntentBrief,
  RepairActionDecision,
  ReportFollowUpResponse,
  ReportStatusSnapshot,
  SessionSnapshot,
  TemplateDefinition,
  VisualLintRule,
  WorkingLayerPreview,
} from "./types";

const API_BASE_URL = "/api-proxy";

async function extractErrorMessage(response: Response): Promise<string> {
  const contentType = response.headers.get("content-type") ?? "";

  if (contentType.includes("application/json")) {
    const payload = (await response.json()) as { detail?: unknown; message?: unknown };
    if (typeof payload.detail === "string") {
      return payload.detail;
    }
    if (typeof payload.message === "string") {
      return payload.message;
    }
    if (payload.detail) {
      return JSON.stringify(payload.detail);
    }
  }

  const payload = await response.text();
  return payload || `Request failed with ${response.status}`;
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    throw new Error(await extractErrorMessage(response));
  }
  return (await response.json()) as T;
}

async function parseBinaryResponse(
  response: Response,
): Promise<{ blob: Blob; fileName: string; mediaType: string }> {
  if (!response.ok) {
    throw new Error(await extractErrorMessage(response));
  }

  const disposition = response.headers.get("content-disposition") ?? "";
  const fileNameMatch = disposition.match(/filename="?([^"]+)"?/i);
  const fileName = fileNameMatch?.[1] ?? "report-export";
  return {
    blob: await response.blob(),
    fileName,
    mediaType: response.headers.get("content-type") ?? "application/octet-stream",
  };
}

export async function createSession(): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions`, { method: "POST", cache: "no-store" }),
  );
}

export async function fetchSession(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}`, { cache: "no-store" }),
  );
}

export async function fetchReportStatus(sessionId: string): Promise<ReportStatusSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-status`, { cache: "no-store" }),
  );
}

export async function fetchReportFollowUp(sessionId: string): Promise<ReportFollowUpResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-follow-up`, { cache: "no-store" }),
  );
}

export async function submitReportFollowUp(
  sessionId: string,
  payload: { question: string },
): Promise<ReportFollowUpResponse> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-follow-up`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function applyReportFollowUpChange(
  sessionId: string,
  turnId: string,
  payload: { choice_id?: string | null } = {},
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-follow-up/${turnId}/apply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function uploadDataset(sessionId: string, file: File): Promise<SessionSnapshot> {
  const formData = new FormData();
  formData.append("file", file);
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/upload`, {
      method: "POST",
      body: formData,
    }),
  );
}

export async function uploadSemanticPack(sessionId: string, file: File): Promise<SessionSnapshot> {
  const formData = new FormData();
  formData.append("file", file);
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/semantic-pack/upload`, {
      method: "POST",
      body: formData,
    }),
  );
}

export async function loadDemoDataset(sessionId: string, slug: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/load-demo/${slug}`, {
      method: "POST",
    }),
  );
}

export async function requestProfile(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/profile`, { cache: "no-store" }),
  );
}

export async function updateAnalysisContext(
  sessionId: string,
  payload: { preferred_domain?: string; selected_sheet?: string | null; domain_locked_by_user?: boolean },
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/analysis-context`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function requestRepairPlan(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/repair-plan`, { method: "POST" }),
  );
}

export async function approveRepairs(
  sessionId: string,
  actionDecisions: RepairActionDecision[],
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/repair-approval`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_decisions: actionDecisions }),
    }),
  );
}

export async function downloadWorkingLayer(
  sessionId: string,
): Promise<{ blob: Blob; fileName: string; mediaType: string }> {
  return parseBinaryResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/working-layer/download`, {
      cache: "no-store",
    }),
  );
}

export async function fetchWorkingLayerPreview(
  sessionId: string,
  filters: {
    mode?: "all" | "changed_only";
    action_id?: string | null;
    field_name?: string | null;
  } = {},
): Promise<WorkingLayerPreview> {
  const params = new URLSearchParams();
  if (filters.mode) {
    params.set("mode", filters.mode);
  }
  if (filters.action_id) {
    params.set("action_id", filters.action_id);
  }
  if (filters.field_name) {
    params.set("field_name", filters.field_name);
  }
  const query = params.toString();
  return parseResponse(
    await fetch(
      `${API_BASE_URL}/api/sessions/${sessionId}/working-layer/preview${query ? `?${query}` : ""}`,
      { cache: "no-store" },
    ),
  );
}

export async function requestSemanticModel(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/semantic-model`, { cache: "no-store" }),
  );
}

export async function submitIntent(sessionId: string, prompt: string): Promise<IntentBrief> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/intent`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt }),
    }),
  );
}

export async function draftReportContract(
  sessionId: string,
  payload: { prompt: string; follow_up_answers?: Record<string, string> },
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-contract/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function draftReportIntent(
  sessionId: string,
  payload: { prompt: string; follow_up_answers?: Record<string, string> },
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-intent/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function requestReportSuggestions(
  sessionId: string,
  payload: {
    prompt?: string;
    excluded_questions?: string[];
    prior_batch_id?: string | null;
    desired_count?: 3 | 4;
  } = {},
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-suggestions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function confirmReportContract(
  sessionId: string,
  payload: {
    business_question?: string;
    audience?: string;
    analysis_type?: string;
    recommended_archetype?: string;
    primary_measure?: string | null;
    comparison_measure?: string | null;
    primary_dimension?: string | null;
    primary_time_field?: string | null;
    follow_up_answers?: Record<string, string>;
    caveats?: string[];
  } = {},
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-contract/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function confirmReportStoryboard(
  sessionId: string,
  payload: {
    operator_question?: string;
    decision_summary?: string;
    story_title?: string;
    subtitle?: string | null;
    audience?: string;
    report_mode?: string;
    analysis_type?: string;
    primary_metric_kind?: string | null;
    primary_metric_id?: string | null;
    primary_formula_hint?: string | null;
    primary_metric_unit?: string | null;
    follow_up_answers?: Record<string, string>;
    caveats?: string[];
    blocks?: Array<{
      block_id: string;
      title: string;
      question_answered: string;
      metric_kind?: string | null;
      metric_id?: string | null;
      formula_hint?: string | null;
      unit?: string | null;
      primary_measure?: string | null;
      comparison_measure?: string | null;
      grouping_dimension?: string | null;
      time_field?: string | null;
      breakout_dimension?: string | null;
      top_n?: number | null;
      filters?: Array<{
        field_name: string;
        operator?: "equals" | "in";
        values?: string[];
      }>;
      recommended_visual: string;
      selection_reason: string;
      status?: string;
    }>;
  } = {},
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-storyboard/confirm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function updateReportStoryboard(
  sessionId: string,
  payload: {
    story_title?: string;
    subtitle?: string | null;
    report_mode?: string;
    blocks?: Array<{
      block_id: string;
      title: string;
      question_answered: string;
      metric_kind?: string | null;
      metric_id?: string | null;
      formula_hint?: string | null;
      unit?: string | null;
      primary_measure?: string | null;
      comparison_measure?: string | null;
      grouping_dimension?: string | null;
      time_field?: string | null;
      breakout_dimension?: string | null;
      top_n?: number | null;
      filters?: Array<{
        field_name: string;
        operator?: "equals" | "in";
        values?: string[];
      }>;
      recommended_visual: string;
      selection_reason: string;
      status?: string;
    }>;
  } = {},
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-storyboard/update`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function generateReport(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/generate-report`, {
      method: "POST",
    }),
  );
}

export async function startReportGeneration(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-generate`, {
      method: "POST",
    }),
  );
}

export async function adjustReport(
  sessionId: string,
  payload: {
    story_title?: string;
    subtitle?: string | null;
    report_mode?: string;
    blocks?: Array<{
      block_id: string;
      title: string;
      question_answered: string;
      metric_kind?: string | null;
      metric_id?: string | null;
      formula_hint?: string | null;
      unit?: string | null;
      primary_measure?: string | null;
      comparison_measure?: string | null;
      grouping_dimension?: string | null;
      time_field?: string | null;
      breakout_dimension?: string | null;
      top_n?: number | null;
      filters?: Array<{
        field_name: string;
        operator?: "equals" | "in";
        values?: string[];
      }>;
      recommended_visual: string;
      selection_reason: string;
      status?: string;
    }>;
  } = {},
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-adjust`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  );
}

export async function rerunReportQc(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/report-qc/rerun`, {
      method: "POST",
    }),
  );
}

export async function refineReport(
  sessionId: string,
  instruction: string,
  scope: RefinementScope,
): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/refine`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ instruction, scope }),
    }),
  );
}

export async function exportReportHtml(
  sessionId: string,
): Promise<{ blob: Blob; fileName: string; mediaType: string }> {
  return parseBinaryResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/export/html`, {
      cache: "no-store",
    }),
  );
}

export async function exportReportPdf(
  sessionId: string,
): Promise<{ blob: Blob; fileName: string; mediaType: string }> {
  return parseBinaryResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/export/pdf`, {
      method: "POST",
    }),
  );
}

export async function runEvaluation(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/evaluate`, {
      method: "POST",
    }),
  );
}

export async function requestMethodology(sessionId: string): Promise<SessionSnapshot> {
  return parseResponse(
    await fetch(`${API_BASE_URL}/api/sessions/${sessionId}/methodology`, { cache: "no-store" }),
  );
}

export async function fetchDemoDatasets(): Promise<DemoDatasetInfo[]> {
  const payload = await parseResponse<{ datasets?: DemoDatasetInfo[] } | DemoDatasetInfo[]>(
    await fetch(`${API_BASE_URL}/api/reference/demo-datasets`, { cache: "no-store" }),
  );
  return Array.isArray(payload) ? payload : payload.datasets ?? [];
}

export async function fetchTemplateDefinitions(): Promise<TemplateDefinition[]> {
  const payload = await parseResponse<{ templates: TemplateDefinition[] }>(
    await fetch(`${API_BASE_URL}/api/reference/templates`, { cache: "no-store" }),
  );
  return payload.templates;
}

export async function fetchVisualLintRules(): Promise<VisualLintRule[]> {
  const payload = await parseResponse<{ rules: VisualLintRule[] }>(
    await fetch(`${API_BASE_URL}/api/reference/visual-lint`, { cache: "no-store" }),
  );
  return payload.rules;
}
