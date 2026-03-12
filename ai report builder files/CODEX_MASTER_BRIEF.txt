# Market-Ready AI Reporting Platform — Codex Master Build Brief

## Product thesis
Traditional BI tools make users build reports.
This platform makes users describe outcomes.

The system accepts messy structured data, profiles it, repairs it into a trustworthy working layer, builds a semantic understanding of the data, captures the user’s desired outcome in plain English, plans the right analysis, and renders a polished report that can be refined without forcing the user into a blank-canvas BI workflow.

## Product category
Structured-first, unstructured-assisted AI reporting platform.

## Core promise
"Give me your data and tell me what outcome you want. I will help you get to a trustworthy report."

## Primary users
- Product managers
- Operations leaders
- Analysts who want speed
- Directors / VPs who need executive-ready reporting
- Domain experts with weak BI-tool fluency

## Supported data boundary
### First-class
- CSV
- XLSX
- single-table datasets at MVP
- spreadsheet-shaped / tabular exports

### Assisted
- PDFs with extractable tables
- docs with business definitions
- text columns inside datasets
- notes / survey comments / ticket comments as enrichment

### Not MVP core
- image-first analysis
- audio/video-first analysis
- arbitrary document-only analytics
- huge warehouse semantic modeling
- full drag/drop report builder

## Product principles
- Outcome-first, not chart-first
- Trust before polish
- Repair messy data before reporting on it
- AI plans; system computes and renders
- Deterministic calculations only
- Strong defaults, lightweight overrides
- No blank-canvas builder in core flow
- Presentation-ready outputs by default
- Every inference, repair, and caveat should be inspectable

## End-to-end workflow
1. Upload data
2. Profile data
3. Diagnose quality issues
4. Propose / apply repairs
5. Build semantic model
6. Capture business outcome
7. Generate report plan
8. Compute results deterministically
9. Render report
10. Refine report
11. Export / share
12. View methodology / audit trail

## Engines
### 1) Ingestion & Profiling Engine
Responsibilities:
- file parsing
- schema inspection
- type detection
- null analysis
- duplicate detection
- date parsing detection
- grain detection
- candidate measure / dimension detection
- domain hypothesis generation

Outputs:
- DatasetProfile

### 2) Data Quality & Repair Engine
Responsibilities:
- quality scoring
- issue detection
- safe coercions
- category normalization
- duplicate warnings
- missing-value strategy recommendations
- unusable-field exclusion
- repair plan generation
- raw vs cleaned dataset lineage

Outputs:
- DataQualityRepairPlan
- CleanedDatasetVersion
- TransformationLog

### 3) Semantic Modeling Engine
Responsibilities:
- business-friendly field naming
- measures / dimensions / entity detection
- hierarchy detection
- time grain inference
- KPI candidate generation
- domain pack enrichment
- alias / description generation

Outputs:
- SemanticModel
- KPIRegistryCandidate

### 4) Intent & Brief Engine
Responsibilities:
- interpret user question / desired outcome
- infer audience / tone / output style
- classify analysis type
- capture constraints and scope
- ask only minimal follow-up when required

Outputs:
- IntentBrief

### 5) Report Planning Engine
Responsibilities:
- choose report archetype
- choose sections / visuals / tables
- select metrics and dimensions
- define calculations
- define narrative needs
- define caveats / assumptions

Outputs:
- ReportPlan JSON

### 6) Deterministic Compute Engine
Responsibilities:
- execute all calculations from ReportPlan
- compute KPIs, trend series, comparisons, outliers
- produce chart-ready and table-ready data
- enforce numerical correctness
- support reproducibility

Outputs:
- ComputedReportData

### 7) Visualization Composition Engine
Responsibilities:
- map report spec to deterministic UI templates
- apply design tokens
- enforce visual lint rules
- select chart/table variants within guardrails
- handle empty states, long labels, density, responsive layout
- ensure export-friendly rendering

Outputs:
- RenderedReport

### 8) Trust & Audit Engine
Responsibilities:
- show how report was built
- display domain confidence
- show issues found
- show repairs applied
- show excluded fields
- list assumptions and caveats
- show metric definitions / formulas
- expose confidence levels

Outputs:
- AuditMethodologySummary

### 9) AI Gateway & Evaluation Engine
Responsibilities:
- provider abstraction
- routing by task
- provider capability manifest
- fallback chains
- admission tests for models
- continuous evals
- prompt templates / schemas / tracing

Outputs:
- ProviderConfig
- ModelCapabilityManifest
- EvaluationResults

## Core objects
1. DatasetProfile
2. DataQualityRepairPlan
3. CleanedDatasetVersion
4. TransformationLog
5. SemanticModel
6. KPIRegistryCandidate
7. IntentBrief
8. ReportPlan
9. ComputedReportData
10. RenderedReport
11. AuditMethodologySummary
12. EvaluationResults

## MVP boundary
### In
- Local-first web app
- Single dataset per session
- CSV/XLSX upload
- Strong profiling
- Strong repair workflow
- Strong semantic model
- Plain-English outcome capture
- 4-6 fixed report archetypes
- Deterministic compute engine
- Premium report renderer
- Audit / methodology panel
- Prompt-based refinement
- Export to HTML and PDF
- Local session persistence

### Out
- Collaboration
- Auth / RBAC
- Live connectors
- Multi-table semantic joins
- Full drag-and-drop builder
- Scheduled refresh
- Predictive ML suite
- Arbitrary document-only analytics

## Recommended report archetypes
1. Executive Summary
2. KPI Performance Report
3. Trend Analysis
4. Comparison Report
5. Diagnostic / Outlier Report
6. Operational Monitoring View

## Visual design contract
The renderer must not allow the LLM to directly emit arbitrary UI.
The LLM must emit structured report spec only.
The platform renderer owns:
- layout
- spacing
- component hierarchy
- chart theming
- table formatting
- typographic scale
- empty states
- responsive behavior
- export behavior

### Visual rules
- One screen should tell one story
- Avoid dashboard scroll when possible
- Prefer 2-3 primary analytical views per report section
- Use small multiples when overlays become unreadable
- Prefer familiar charts over exotic charts
- Always show context for KPIs
- Never rely on color alone
- Keep tables task-focused and split overly complex tables
- Avoid chart junk and decorative clutter
- Executive mode uses fewer elements and stronger summaries
- Analyst mode can reveal more detail, but still within templates

### Visual lint rules
- Max KPI cards per row: 4
- Max chart series before small-multiple review: 4
- Max stacked categories before alternate view: 6
- Max pie/donut slices: 5
- No dual-axis charts without explicit justification flag
- Long labels require wrap, abbreviate, or table fallback
- Dense tables require search/sort/freeze or summarization
- Every chart requires title, subtitle/context, source/grain note where helpful
- Empty states require explanation + next action
- Print/PDF pass required for every report template

## Trust contract
- All numeric outputs must come from deterministic computation
- AI may describe results, but may not invent numbers or causality
- Low-confidence semantic inferences must be surfaced
- Potentially destructive repairs require review
- Original raw dataset must remain intact
- Every repair must be logged
- Metric definitions must be inspectable

## Recommended technical stack
### Frontend
- Next.js
- TypeScript
- Tailwind CSS
- shadcn/ui
- Zustand or React context for local state
- Framer Motion only if subtle and justified

### Charts
Preferred:
- Apache ECharts

Alternative:
- AG Charts if enterprise-grade chart performance/features are worth tradeoffs

### Tables
Preferred:
- TanStack Table for branded control

Alternative:
- AG Grid if enterprise interactions become necessary

### Data layer
- Python service or local worker
- DuckDB for local OLAP execution
- Polars for fast dataframe transforms
- Pandera for dataframe validation / contracts
- OpenPyXL / pyarrow / pandas only where needed for ingest compatibility

### Persistence
- SQLite for app/session metadata
- local files for uploads
- DuckDB file for analytical work

### Testing
- pytest
- Playwright
- golden datasets
- screenshot regression
- report-plan schema tests
- semantic-model tests
- eval harness for AI tasks

## AI architecture
### Required provider support
- OpenAI API
- OpenAI-compatible endpoints
- Gemini adapter
- Claude adapter later if needed

### Task routing
- Best reasoning model: semantic modeling + report planning
- Cheap/faster model: triage, rewrites, labeling
- Local/self-hosted model: privacy-sensitive/offline mode if it passes evals

### AI-only tasks
- domain inference hypotheses
- semantic labeling
- repair recommendation drafting
- intent classification
- report planning
- narrative wording
- refinement interpretation

### Never AI-only
- final metrics
- aggregations
- filters
- outlier calculations
- chart data generation
- report rendering

## Model admission tests
A model cannot be trusted for production planning unless it passes:
1. Dataset profiling eval
2. Repair safety eval
3. Semantic-model eval
4. Report-plan schema eval
5. Grounding / hallucination eval
6. Latency / cost eval
7. Stability / retry eval

## Golden dataset pack required
Create a seed eval pack with:
- clean sales dataset
- messy operations dataset
- messy healthcare utilization dataset
- survey dataset with text comments
- finance variance dataset
- intentionally broken schema dataset

Each pack needs:
- expected profile
- expected repair plan
- expected semantic model highlights
- acceptable report archetypes
- expected narrative claims bounds

## Delivery phases
### Phase 0: Foundational spec + design system
- lock architecture
- build schema contracts
- build design tokens
- create Figma wireframes or coded design reference
- define evaluation corpus
- define report templates

### Phase 1: Data foundation
- upload
- profile
- repair
- semantic model
- methodology panel v1

### Phase 2: Outcome → report
- intent brief
- report plan
- deterministic compute
- rendered report

### Phase 3: Refinement + export + trust polish
- prompt refinement
- PDF/HTML export
- audit panel polish
- quality/perf hardening

### Phase 4: LLM gateway + eval platform
- provider adapters
- routing
- fallback
- eval dashboards
- custom model admission flow

## Acceptance criteria
- A messy but repairable dataset can be uploaded and profiled without manual coding
- The system can propose repairs with understandable rationale
- The cleaned working layer is inspectable and reversible
- A user can ask for an outcome in plain English
- The system generates a report plan that validates against schema
- The compute engine returns deterministic numbers
- The rendered report is presentation-ready
- The methodology panel explains the report clearly
- A refinement request updates the report without destroying trust
- At least 80% of golden-dataset tasks pass internal acceptance criteria before broader feedback rounds
- Visual QC and accessibility checks pass on every template

## Non-negotiables
- Do not build a blank-canvas BI clone
- Do not allow arbitrary chart soup
- Do not let AI directly author presentation layer
- Do not ship without methodology visibility
- Do not claim certainty when confidence is low
- Do not silently mutate raw data

