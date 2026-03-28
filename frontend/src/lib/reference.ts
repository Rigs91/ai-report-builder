import type { TemplateDefinition, VisualLintRule } from "./types";

export type GuideSection = {
  id: string;
  eyebrow: string;
  title: string;
  summary: string;
  guidedSummary: string;
  classicSummary: string;
  important: string[];
  shouldKnow: string[];
  niceToKnow: string[];
  tips: string[];
};

export type ReferenceModeDifference = {
  mode: "executive" | "operational" | "analyst";
  bestFor: string;
  defaultFocus: string;
  evidenceDensity: string;
  sectionShape: string;
};

export type Module2Check = {
  id: string;
  title: string;
  description: string;
  whyItMatters: string;
};

export const workflowGuideSections: GuideSection[] = [
  {
    id: "module1-analyze",
    eyebrow: "Module 1",
    title: "Analyze",
    summary: "Choose the lens, confirm the main sheet, and diagnose whether the raw dataset is safe to hand into repair planning.",
    guidedSummary: "Guided mode keeps this to setup plus readiness.",
    classicSummary: "Classic keeps the full field, risk, and repair-handoff evidence visible.",
    important: [
      "Module 1 never mutates the raw upload.",
      "The selected sheet is the main table the rest of the workflow will treat as the source.",
      "Readiness is the gate into Module 2.",
    ],
    shouldKnow: [
      "Protected and reference-like fields stay visible for traceability but are not safe KPI defaults.",
      "Row meaning and grain shape what Module 3 can safely ask.",
      "A workbook can have supporting sheets without changing which sheet is the main dataset.",
    ],
    niceToKnow: [
      "The domain lens can bias profiling toward the right semantic clues.",
      "Auto-detect is useful when the workbook does not match a known domain pattern cleanly.",
    ],
    tips: [
      "If readiness is weak, confirm the sheet choice before retrying profile.",
      "Treat Module 1 as an audit step, not a cleanup step.",
    ],
  },
  {
    id: "module2-fix",
    eyebrow: "Module 2",
    title: "Fix",
    summary: "Review deterministic repair proposals, build the working layer, and keep proof plus residual risk explicit.",
    guidedSummary: "Guided mode surfaces recommended fixes, required decisions, and the final working-layer outcome.",
    classicSummary: "Classic keeps grouped receipts, sampled changed rows, and proof preview controls visible.",
    important: [
      "The working layer is the cleaned dataset Module 3 inherits.",
      "Deferred fixes stay visible as residual risk instead of being silently hidden.",
      "A field can remain reportable while still being restricted from modeling.",
    ],
    shouldKnow: [
      "Transform repairs use Apply or Defer.",
      "Sparse-field reviews can keep, restrict, or exclude a field.",
      "Readiness reasons explain whether Module 3 is safe after the build.",
    ],
    niceToKnow: [
      "Proof receipts show what changed, where, and how much.",
      "Sampled preview rows are for operator validation, not full-data browsing.",
    ],
    tips: [
      "If a field behaves like an identifier or code, prefer restricting it from modeling.",
      "If the working layer builds but proof is incomplete, stop and review before continuing.",
    ],
  },
  {
    id: "module3-define-report",
    eyebrow: "Module 3",
    title: "Define Report",
    summary: "Turn the cleaned working layer into a supported question, a framed story, and a confirmable storyboard.",
    guidedSummary: "Guided mode emphasizes question selection, framing, and confirmation.",
    classicSummary: "Classic exposes audience, analysis type, story fields, and block-level storyboard editing together.",
    important: [
      "The operator question is the source of truth.",
      "Generated questions should be grounded in fields or derived KPIs the dataset actually supports.",
      "Module 4 stays locked until the storyboard is confirmed.",
    ],
    shouldKnow: [
      "Decision summary is the concise answer or decision the report should support.",
      "Story title and subtitle shape the Module 4 report surface.",
      "Report mode changes the structure and density of the final report.",
    ],
    niceToKnow: [
      "Analysis type changes the dominant reasoning mode of the report.",
      "Follow-up answers exist to resolve planner ambiguity before confirmation.",
    ],
    tips: [
      "If the question changes, refresh the draft before confirming.",
      "If the suggested questions feel weak, regenerate the batch instead of forcing a poor report.",
    ],
  },
  {
    id: "module4-plan-report-refine",
    eyebrow: "Module 4",
    title: "Plan / Report / Refine",
    summary: "Compile the confirmed storyboard, compute the evidence, render the report, and attach QC and trust output.",
    guidedSummary: "Guided mode keeps the report first and pushes technical controls behind trust and Classic view.",
    classicSummary: "Classic keeps report, adjust, and trust views together with export and evaluation controls.",
    important: [
      "Module 4 should answer the confirmed storyboard, not improvise a different report.",
      "Trust explains deterministic boundaries, QC, caveats, and export readiness.",
      "Blocked report states should remain readable and should not trap the user away from trust.",
    ],
    shouldKnow: [
      "Generation phases tell you whether planning, compute, rendering, QC, or repair is running.",
      "Primary visual and validated alternates should be meaningfully different, not cosmetic duplicates.",
      "Exports should be blocked when QC says the draft is not safe to ship.",
    ],
    niceToKnow: [
      "Evaluation is separate from QC. QC checks report safety and fit; evaluation checks scenario expectations.",
      "Background watch lets long-running report builds continue without freezing the app.",
    ],
    tips: [
      "If the narrative feels weak but the structure is right, trust and Classic view help explain what to refine.",
      "If generation blocks, inspect trust before changing the dataset or question blindly.",
    ],
  },
];

export const reportModeDifferences: ReferenceModeDifference[] = [
  {
    mode: "executive",
    bestFor: "Leaders who need the decision, the implication, and the watchout quickly.",
    defaultFocus: "Thesis, top takeaways, implications, and actions.",
    evidenceDensity: "Lowest by default.",
    sectionShape: "Fewest sections and the highest relevance threshold.",
  },
  {
    mode: "operational",
    bestFor: "Operators who need status, bottlenecks, service impact, and the next intervention.",
    defaultFocus: "Status, change, bottlenecks, and actions now.",
    evidenceDensity: "Moderate by default.",
    sectionShape: "Process-oriented sections with more delivery detail.",
  },
  {
    mode: "analyst",
    bestFor: "Users who need deeper evidence, caveats, and follow-up questions.",
    defaultFocus: "Findings, evidence, caveats, and driver interpretation.",
    evidenceDensity: "Highest by default.",
    sectionShape: "More sections and deeper section-level detail.",
  },
];

export const module2Checks: Module2Check[] = [
  {
    id: "structural",
    title: "Structural and header checks",
    description: "Detects sheet/header issues, duplicate headers, and obviously broken tabular structure.",
    whyItMatters: "Bad structure cascades into every later module.",
  },
  {
    id: "duplicates",
    title: "Duplicate and conflict checks",
    description: "Flags repeated rows or conflicting records that can distort counts and KPIs.",
    whyItMatters: "Counts, rates, and ranked segments become misleading when duplicate burden is ignored.",
  },
  {
    id: "missingness",
    title: "Missingness and completeness checks",
    description: "Measures null burden and decides whether sparse fields stay safe, restricted, or excluded.",
    whyItMatters: "A field can be useful evidence while still being unsafe for modeling.",
  },
  {
    id: "parsing",
    title: "Parsing and normalization checks",
    description: "Normalizes exact deterministic aliases, formatting, and parseable values without inventing data.",
    whyItMatters: "Deterministic cleanup improves consistency without hiding ambiguity.",
  },
  {
    id: "semantic",
    title: "Semantic role checks",
    description: "Infers whether columns behave like measures, dimensions, time fields, identifiers, or protected references.",
    whyItMatters: "Module 3 and 4 depend on safe field roles to stay grounded.",
  },
  {
    id: "proof",
    title: "Proof and residual-risk checks",
    description: "Captures what changed, what was deferred, and what still needs operator attention after build.",
    whyItMatters: "The workflow must stay auditable and honest about what remains unresolved.",
  },
];

export const technicalReferenceNotes = [
  "Visual lint rules exist to stop technically valid but semantically poor chart choices.",
  "Report archetypes are defaults, not permission to ignore the confirmed storyboard.",
  "Protected or restricted fields can still matter for evidence and caveats even when they are not safe modeling inputs.",
];

export const templateDefinitions: TemplateDefinition[] = [
  {
    name: "Executive Summary",
    audience_mode: "executive",
    objective: "Give leaders a one-screen answer with the most important KPIs and caveats first.",
    preferred_visuals: ["kpi_cards", "bar_chart", "summary_table"],
    required_sections: ["overview", "key_metrics", "evidence", "caveats"],
    lint_rule_ids: [
      "max_kpi_cards_per_row",
      "max_chart_series_before_small_multiples",
      "max_stacked_categories",
      "max_pie_slices",
      "no_dual_axis_without_justification",
    ],
  },
  {
    name: "KPI Performance Report",
    audience_mode: "analyst",
    objective: "Explain KPI status, comparisons, and accountability.",
    preferred_visuals: ["kpi_cards", "table", "bar_chart"],
    required_sections: ["kpi_snapshot", "variance", "drivers", "caveats"],
    lint_rule_ids: [
      "max_kpi_cards_per_row",
      "max_chart_series_before_small_multiples",
      "max_stacked_categories",
      "max_pie_slices",
      "no_dual_axis_without_justification",
      "label_wrap_or_fallback",
      "dense_table_controls",
      "chart_context_required",
      "empty_state_next_action",
    ],
  },
  {
    name: "Trend Analysis",
    audience_mode: "analyst",
    objective: "Show directional movement, inflections, and timing context.",
    preferred_visuals: ["line_chart", "small_multiples", "summary_table"],
    required_sections: ["trend", "drivers", "exceptions", "caveats"],
    lint_rule_ids: [
      "max_kpi_cards_per_row",
      "max_chart_series_before_small_multiples",
      "max_stacked_categories",
      "max_pie_slices",
      "no_dual_axis_without_justification",
      "label_wrap_or_fallback",
      "dense_table_controls",
      "chart_context_required",
      "empty_state_next_action",
    ],
  },
  {
    name: "Comparison Report",
    audience_mode: "analyst",
    objective: "Compare segments, periods, or benchmarks without forcing manual chart design.",
    preferred_visuals: ["bar_chart", "table", "bullet_chart"],
    required_sections: ["comparison", "winners_losers", "variance", "caveats"],
    lint_rule_ids: [
      "max_kpi_cards_per_row",
      "max_chart_series_before_small_multiples",
      "max_stacked_categories",
      "max_pie_slices",
      "no_dual_axis_without_justification",
      "label_wrap_or_fallback",
      "dense_table_controls",
      "chart_context_required",
      "empty_state_next_action",
    ],
  },
  {
    name: "Diagnostic / Outlier Report",
    audience_mode: "analyst",
    objective: "Surface anomalies, likely drivers, and confidence/caveat notes.",
    preferred_visuals: ["scatter_plot", "table", "bar_chart"],
    required_sections: ["outliers", "segments", "drivers", "caveats"],
    lint_rule_ids: [
      "max_kpi_cards_per_row",
      "max_chart_series_before_small_multiples",
      "max_stacked_categories",
      "max_pie_slices",
      "no_dual_axis_without_justification",
      "label_wrap_or_fallback",
      "dense_table_controls",
      "chart_context_required",
      "empty_state_next_action",
    ],
  },
  {
    name: "Operational Monitoring View",
    audience_mode: "analyst",
    objective: "Provide a repeatable monitoring view with clear thresholds and actionability.",
    preferred_visuals: ["kpi_cards", "line_chart", "table"],
    required_sections: ["status", "alerts", "recent_changes", "actions"],
    lint_rule_ids: [
      "max_kpi_cards_per_row",
      "max_chart_series_before_small_multiples",
      "max_stacked_categories",
      "max_pie_slices",
      "no_dual_axis_without_justification",
      "label_wrap_or_fallback",
      "dense_table_controls",
      "chart_context_required",
      "empty_state_next_action",
    ],
  },
];

export const visualLintRules: VisualLintRule[] = [
  {
    rule_id: "max_kpi_cards_per_row",
    applies_to: ["kpi_cards"],
    description: "Do not show more than four KPI cards per row.",
    threshold: "4",
    severity: "warning",
  },
  {
    rule_id: "max_chart_series_before_small_multiples",
    applies_to: ["chart"],
    description: "Review any chart with more than four series for small multiples.",
    threshold: "4",
    severity: "warning",
  },
  {
    rule_id: "max_stacked_categories",
    applies_to: ["stacked_chart"],
    description: "Use an alternate view if stacked categories exceed six.",
    threshold: "6",
    severity: "warning",
  },
  {
    rule_id: "max_pie_slices",
    applies_to: ["pie", "donut"],
    description: "Avoid pie or donut charts with more than five slices.",
    threshold: "5",
    severity: "warning",
  },
  {
    rule_id: "no_dual_axis_without_justification",
    applies_to: ["chart"],
    description: "Do not use dual-axis charts without explicit justification.",
    threshold: "justification_required",
    severity: "error",
  },
  {
    rule_id: "label_wrap_or_fallback",
    applies_to: ["chart", "table"],
    description: "Long labels require wrapping, abbreviation, or a table fallback.",
    threshold: "required",
    severity: "warning",
  },
  {
    rule_id: "dense_table_controls",
    applies_to: ["table"],
    description: "Dense tables require sort, search, freeze, or summarization support.",
    threshold: "required",
    severity: "warning",
  },
  {
    rule_id: "chart_context_required",
    applies_to: ["chart"],
    description: "Every chart requires a title and context note.",
    threshold: "required",
    severity: "error",
  },
  {
    rule_id: "empty_state_next_action",
    applies_to: ["empty_state"],
    description: "Empty states must explain what happened and offer a next action.",
    threshold: "required",
    severity: "error",
  },
];
