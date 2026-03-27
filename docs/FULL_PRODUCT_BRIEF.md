# Full Product Brief

## Product name
AI-First Report Builder

## One-line summary
A local-first, structured-first AI reporting platform that turns messy spreadsheet-shaped data plus a plain-English outcome request into a trustworthy, deterministic, presentation-ready report.

## Product thesis
Traditional BI tools make users build reports.
This product makes users describe outcomes.

The product is designed for the moment when someone has a messy CSV or XLSX export, a real business question, and not enough time or fluency to rebuild the same analytical workflow manually. The system should accept imperfect tabular data, diagnose and repair it safely, build a semantic understanding of the dataset, interpret the user's desired reporting outcome, and generate a polished report without forcing the user into a blank-canvas dashboard builder.

## Product category
Structured-first, unstructured-assisted AI reporting platform.

## Core promise
"Give me your data and tell me the outcome you want. I will help you get to a trustworthy report."

## Why this product should exist
Teams constantly lose time moving between spreadsheet exports, ad hoc cleanup work, BI tools, slide-building, and stakeholder rewrites. The current market splits badly:

- BI tools are powerful, but they make the user design the report.
- Spreadsheet cleanup tools can normalize data, but they do not complete the reporting workflow.
- LLM summary tools can sound smart, but they are weak at deterministic truth and auditability.

This product is the wedge between them. It is not trying to replace a full enterprise BI stack. It is trying to own the high-value workflow where a user needs a fast, credible answer from messy tabular data.

## Problem statement
The target user does not want to:

- manually inspect schema and nulls
- guess which fields are measures versus identifiers
- normalize categories by hand
- build charts from scratch
- wonder whether an AI summary invented numbers
- recreate the same reporting logic every week

The target user wants to:

- upload one dataset
- understand what is wrong with it
- approve safe fixes
- state the reporting goal in plain English
- receive a polished report
- inspect how the report was built
- refine the wording safely
- export the result

## Target users
- Product managers
- Operations leaders
- Analysts who want speed without losing trust
- Directors and VPs who want executive-ready reporting
- Domain experts who are weak in BI-tool workflows

## Primary use cases
- Operational reporting from ticket, incident, queue, or service exports
- KPI review from performance exports
- Trend reviews from time-series spreadsheet data
- Comparison reporting across teams, sites, regions, or segments
- Diagnostic reporting when a user wants to understand what is broken, unusual, or risky
- Executive summary generation from one messy but reportable dataset

## Jobs to be done
- "Help me turn this messy export into a report I can trust."
- "Show me what is wrong with this dataset before I build on top of it."
- "Tell me which fields matter and what they likely mean."
- "Let me describe the outcome I want instead of designing charts by hand."
- "Give me a report that looks presentation-ready by default."
- "Let me inspect repairs, formulas, caveats, and confidence before I share it."

## Product principles
- Outcome-first, not chart-first.
- Trust before polish.
- Repair messy data before reporting on it.
- AI plans and narrates; deterministic code computes and renders.
- No blank-canvas builder in the core flow.
- Every inference, repair, and caveat must be inspectable.
- Raw data remains intact.
- Strong defaults beat complex setup.

## Non-negotiables
- Do not build a drag-and-drop BI clone.
- Do not allow arbitrary chart soup.
- Do not let the LLM directly author the presentation layer.
- Do not rely on AI for numerical truth.
- Do not silently mutate raw data.
- Do not hide methodology, caveats, or confidence.

## Product boundaries
### In scope for MVP
- Local-first web app
- Single dataset per session
- CSV and XLSX support
- Strong profiling and repair workflow
- Semantic modeling
- Plain-English outcome capture
- Fixed report archetypes
- Deterministic computation
- Premium renderer-owned report output
- Methodology and audit panel
- Refinement
- HTML and PDF export
- Local session persistence

### Out of scope for MVP
- Collaboration
- Auth and RBAC
- Live connectors
- Scheduled refresh
- Multi-table semantic modeling
- Full blank-canvas dashboarding
- Arbitrary chart authoring
- Predictive ML suite

## Supported data boundary
### First-class inputs
- CSV
- XLSX
- Single-table datasets
- Spreadsheet-shaped exports

### Assisted inputs
- PDFs with extractable tables
- Business-definition documents
- Text columns within datasets
- Notes, survey comments, and ticket comments as enrichment

### Not first-wave focus
- Image-first analytics
- Audio-first analytics
- Arbitrary document-only analytics without structured data
- Huge warehouse-scale semantic modeling

## End-to-end workflow
1. Upload data
2. Profile data
3. Diagnose quality issues
4. Propose and apply repairs
5. Build semantic model
6. Capture business outcome
7. Generate report plan
8. Compute results deterministically
9. Render report
10. Refine report
11. Export
12. Inspect methodology and audit trail

## User-facing modules

## Module 1: Analyze
### Purpose
Understand the uploaded dataset before anything is repaired.

### User promise
"Show me what this data is, what is risky or ambiguous, and whether it is ready for repair planning."

### Responsibilities
- Ingest the file safely
- Audit file structure and parse conditions
- Detect field types and parse success rates
- Surface null burden, duplicates, constant columns, and mixed-type risks
- Infer likely measures, dimensions, time fields, identifiers, and candidate keys
- Infer likely grain and domain hypotheses
- Produce a repair handoff without mutating raw data

### Key outputs
- `DatasetProfile`
- readiness decision
- confidence summary
- repair handoff

### UX expectations
- One focused stage, not a dashboard
- Readiness is the hero state
- Evidence is inspectable
- Low-confidence items are clearly marked
- User can move through overview, fields, risks, and repair handoff without losing context

## Module 2: Fix
### Purpose
Convert the raw upload into a trustworthy working layer through reviewable repairs.

### User promise
"Let me approve safe changes with clear rationale before anything downstream relies on them."

### Responsibilities
- Turn profiling findings into reviewable actions
- Separate safe recommendations from review-required actions
- Normalize blanks, whitespace, dates, booleans, categories, and unusable fields where appropriate
- Preserve raw-versus-clean lineage
- Log every applied change

### Key outputs
- `DataQualityRepairPlan`
- `CleanedDatasetVersion`
- `TransformationLog`

### UX expectations
- Repair actions should be grouped and understandable
- Destructive or ambiguous actions require review
- User always knows what will change and what will remain untouched

## Module 3: Model
### Purpose
Build a business-friendly semantic understanding of the cleaned dataset.

### User promise
"Help me understand what these fields mean in reporting terms before I ask for an outcome."

### Responsibilities
- Rename fields into business-friendly labels
- Detect measures, dimensions, entities, hierarchies, and time grain
- Suggest KPI candidates
- Surface semantic confidence notes and ambiguities

### Key outputs
- `SemanticModel`
- `KPIRegistryCandidate`

### UX expectations
- The user should see what the system believes the data means
- Confidence and caveats remain visible
- The model should support the next step without pretending certainty

## Module 4: Plan
### Purpose
Translate the user's desired outcome into a report plan using fixed archetypes and structured sections.

### User promise
"Take my plain-English outcome request and choose the right kind of report."

### Responsibilities
- Interpret intent and audience
- Classify analysis type
- Choose report archetype
- Define sections, visuals, tables, metrics, assumptions, and narrative goals
- Produce schema-valid planning output

### Key outputs
- `IntentBrief`
- `ReportPlan`

### UX expectations
- Minimal follow-up questions
- Clear chosen archetype
- Explicit assumptions and caveats
- No freeform chart design burden on the user

## Module 5: Report
### Purpose
Compute the report deterministically and render it through fixed templates.

### User promise
"Give me a polished report whose numbers I can trust."

### Responsibilities
- Execute all calculations deterministically
- Generate KPI payloads, trends, comparisons, outlier signals, and supporting tables
- Bind those outputs into renderer-owned templates
- Enforce visual lint and layout rules
- Support HTML and PDF readiness

### Key outputs
- `ComputedReportData`
- `RenderedReport`

### UX expectations
- Presentation-ready by default
- One story per screen
- Strong hierarchy and readable evidence
- Methodology accessible without leaving the report

## Module 6: Refine
### Purpose
Let the user improve the report safely after generation.

### User promise
"Help me revise the report without losing trust."

### Responsibilities
- Interpret refinement requests
- Distinguish wording-only changes from changes that require deterministic recompute
- Preserve refinement history
- Keep metric and formula boundaries explicit

### Key outputs
- refinement records
- updated `RenderedReport`
- updated methodology and caveat trail

### UX expectations
- User can revise title, summary, caveats, or full report framing
- Wording-only refinement never silently changes numbers
- Recompute paths are visible and auditable

## Module 7: Methodology and Audit
### Purpose
Explain how the report was built.

### User promise
"Show me why I should trust this output."

### Responsibilities
- Show raw versus cleaned lineage
- Show what repairs were applied
- Show exclusions and assumptions
- Show formulas and metric definitions
- Show confidence notes and caveats
- Show refinement and export history

### Key outputs
- `AuditMethodologySummary`

### UX expectations
- Always visible or one click away
- Written for both operators and leaders
- Concrete enough for an analyst to inspect

## Module 8: AI Gateway and Evaluation
### Purpose
Control where AI is used, how it is evaluated, and when it is safe to trust.

### User promise
"Use AI where it helps, but do not let it become the source of truth."

### Responsibilities
- Provider abstraction
- Task routing
- Capability manifest handling
- Fallback and admission rules
- Eval execution and tracking

### Key outputs
- `ProviderConfig`
- `ModelCapabilityManifest`
- `EvaluationResults`

### UX expectations
- Mostly invisible to end users
- Visible only through trust, reliability, and evaluation status

## Report archetypes
- Executive Summary
- KPI Performance Report
- Trend Analysis
- Comparison Report
- Diagnostic / Outlier Report
- Operational Monitoring View

These archetypes are fixed product behaviors, not open-ended templates. The renderer chooses among them and applies layout rules, chart rules, density rules, and export behavior consistently.

## Architecture overview

## High-level architecture
- Frontend: Next.js + TypeScript guided workflow shell
- Backend: FastAPI services for session orchestration and domain engines
- Data processing: Polars, DuckDB, Pandera, and deterministic Python services
- Contracts: JSON Schema and generated TypeScript types
- Persistence: local files for raw and cleaned artifacts, SQLite for session metadata, DuckDB for analytical work
- Verification: pytest, Playwright, golden datasets, contract tests, and evaluation harnesses

## Architectural rules
- AI planning stays separate from deterministic computation and rendering.
- Every engine owns a clear input/output contract.
- Raw data, cleaned data, and transformation logs remain separate.
- UI stays template-bound and renderer-owned.
- Numerical truth is always computed by code.
- Evaluation is a first-class system concern, not an afterthought.

## Repository shape
- `frontend/`: guided workflow UI, report surfaces, reference pages, Playwright coverage
- `backend/`: API routes, engines, contracts, persistence, tests
- `packages/contracts/`: exported schemas and generated TS types
- `fixtures/golden-datasets/`: sample datasets and manifest-based eval fixtures
- `docs/`: architecture, engine, template, QC, positioning, and product docs
- `scripts/`: bootstrap, launch, run, and verification automation
- `data/`: local uploads, working artifacts, logs, and metadata

## Core system objects
- `DatasetProfile`
- `DataQualityRepairPlan`
- `CleanedDatasetVersion`
- `TransformationLog`
- `SemanticModel`
- `KPIRegistryCandidate`
- `IntentBrief`
- `ReportPlan`
- `ComputedReportData`
- `RenderedReport`
- `AuditMethodologySummary`
- `EvaluationResults`

## Trust model
- Raw uploads are immutable.
- Cleaned outputs are separate.
- Every repair is logged.
- Low-confidence inferences are surfaced.
- Potentially destructive changes require review.
- Narrative text must map to deterministic numbers.
- Metric definitions and formulas must be inspectable.

## Visual design contract
- Clean, premium, minimal UI
- No dense BI chrome
- One screen should tell one story
- Prefer 2-3 major views per section
- Strong typography and spacing
- Executive-ready defaults
- Contextualized visuals
- Intentional loading and empty states
- Print and PDF quality treated as product requirements

## Visual lint rules
- Max KPI cards per row: 4
- Max chart series before small-multiple review: 4
- Max stacked categories before alternate treatment: 6
- Max pie or donut slices: 5
- No dual-axis charts without explicit justification
- Long labels must wrap, abbreviate, or fall back to table treatment
- Dense tables require task-focused controls or summarization
- Every chart needs title and context
- Empty states require explanation and next action
- Print and PDF pass are required for every template

## AI role versus deterministic role
### AI may do
- semantic inference
- domain hypothesis generation
- repair recommendation drafting
- intent classification
- report planning
- narrative wording
- refinement interpretation

### AI may not own
- final metrics
- aggregations
- filters
- outlier calculations
- chart data generation
- renderer output structure

## Differentiation
- Outcome-first instead of chart-first
- Strong repair review instead of silent cleaning
- Deterministic truth boundary instead of AI-number theater
- Renderer-owned premium outputs instead of model-authored UI
- Trust panel as a core feature instead of buried metadata

## First buyer hypothesis
- Operations leaders
- Product managers
- Analysts in speed-critical reporting workflows
- Director or VP stakeholders who need executive-ready output fast

## Success criteria
- A messy but repairable dataset can be profiled without manual coding
- The user understands what is wrong with the data before proceeding
- Repairs are understandable, reviewable, and reversible
- The semantic model is useful without overstating certainty
- The user can describe the desired outcome in plain English
- The report plan validates and stays template-bound
- The compute engine returns deterministic numbers
- The final report is presentation-ready
- Methodology clearly explains the output
- Refinement does not undermine trust

## Commercial framing
This product is best positioned as a workflow replacement for "messy spreadsheet to trustworthy report" rather than as a general BI platform. It should win where speed, trust, and presentation quality matter more than open-ended canvas flexibility.

## Risks and product tensions
- Overclaiming intelligence before profiling and repair are strong enough
- Drifting into dashboard-builder behavior
- Letting AI own too much of the truth pipeline
- Making the audit trail too dense for executives or too shallow for analysts
- Expanding scope into multi-table modeling too early
- Treating export quality as optional when it is part of the product promise

## Current implementation framing
The current product already has the core guided flow and local launcher foundation. The ideal target state remains the source-of-truth architecture described above. The correct way to evaluate progress is by whether each module becomes more trustworthy, inspectable, and presentation-ready, not merely more automated.

## Product story in one paragraph
AI-First Report Builder is a local-first reporting product for people who have messy spreadsheet-shaped data and a real business question, but do not want to become BI-tool builders. It profiles and repairs imperfect data, builds a semantic understanding of the dataset, captures the desired outcome in plain English, computes the report deterministically, renders a polished output through fixed templates, and keeps methodology visible throughout so the user can trust what they are about to share.
