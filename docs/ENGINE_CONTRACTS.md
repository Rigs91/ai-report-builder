# Engine Contracts

## Contract principles
- Every engine has a stable input/output contract.
- AI-authored artifacts must validate against JSON Schema.
- Numerical truth never depends on free-form model output.
- Every repair, exclusion, and caveat must remain inspectable.

## Core object set
### `DatasetProfile`
- Purpose: summarize the uploaded dataset's observed structure and quality.
- Required concerns:
  - row and column counts
  - field types and null ratios
  - duplicate and uniqueness signals
  - time-field and grain hints
  - candidate measures and dimensions
  - domain hypotheses
  - quality issues with severity and confidence

### `DataQualityRepairPlan`
- Purpose: propose safe, reviewable changes to create a trustworthy working layer.
- Required concerns:
  - overall quality score
  - per-field issues
  - recommended action list
  - rationale and confidence
  - low-confidence notes that require review

### `CleanedDatasetVersion`
- Purpose: describe the approved working-layer artifact produced from the raw upload.
- Required concerns:
  - version identifier
  - source upload linkage
  - applied actions
  - excluded fields
  - row and column counts after cleaning

### `TransformationLog`
- Purpose: immutable record of applied repair actions and lineage.
- Required concerns:
  - timestamp
  - action type
  - field or row scope
  - human-readable explanation
  - approval status

### `SemanticModel`
- Purpose: business-friendly abstraction over the working layer.
- Required concerns:
  - entity name
  - time grain hint
  - dimensions and measures
  - aliases and descriptions
  - KPI candidates
  - semantic confidence notes

### `KPIRegistryCandidate`
- Purpose: candidate KPI definition proposed from the data shape and domain context.
- Required concerns:
  - KPI name
  - definition
  - source fields
  - calculation hint
  - confidence

### `IntentBrief`
- Purpose: structured representation of the user's desired outcome.
- Required concerns:
  - raw request
  - audience
  - tone
  - analysis type
  - constraints
  - recommended archetypes
  - follow-up-needed flag

### `ReportPlan`
- Purpose: schema-validated plan for the future rendered report.
- Required concerns:
  - chosen archetype
  - ordered sections
  - visuals and tables
  - metric selections
  - narrative requirements
  - caveats and assumptions

### `ComputedReportData`
- Purpose: deterministic numeric output generated from the `ReportPlan`.
- Required concerns:
  - KPI values
  - trend and comparison series
  - outlier signals
  - chart-ready and table-ready structures
  - formula references

### `RenderedReport`
- Purpose: renderer-owned composition artifact for the final UI/export layer.
- Required concerns:
  - template identity
  - section layout
  - component hierarchy
  - chart/table payload references
  - export metadata

### `AuditMethodologySummary`
- Purpose: explain how the report or first-slice artifacts were built.
- Required concerns:
  - raw versus cleaned lineage
  - repairs and exclusions
  - formulas and definitions
  - confidence notes
  - assumptions and caveats

### `EvaluationResults`
- Purpose: persist model and workflow eval outcomes.
- Required concerns:
  - eval suite identity
  - dataset used
  - pass/fail by category
  - latency or cost notes
  - grounding and safety notes

## Supporting gateway contracts
### `ProviderConfig`
- Provider identifier, endpoint metadata, capability flags, and safety settings.

### `ModelCapabilityManifest`
- Supported tasks, schema-compatibility notes, latency class, and fallback eligibility.

### Routing metadata
- Task type, preferred provider order, fallback chain, and gating requirements.

## Runtime coverage
### Implemented now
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
 - refinement and export artifacts
- provider and routing contracts

## API mapping
- `POST /api/sessions`: create a single-dataset local session.
- `POST /api/sessions/{id}/upload`: store raw upload and session linkage.
- `GET /api/sessions/{id}/profile`: return `DatasetProfile`.
- `POST /api/sessions/{id}/repair-plan`: return `DataQualityRepairPlan`.
- `POST /api/sessions/{id}/repair-approval`: produce `CleanedDatasetVersion` and append `TransformationLog`.
- `GET /api/sessions/{id}/semantic-model`: return `SemanticModel` and KPI candidates.
- `POST /api/sessions/{id}/intent`: return `IntentBrief`.
- `POST /api/sessions/{id}/report-plan`: return `ReportPlan`.
- `POST /api/sessions/{id}/report-data`: return `ComputedReportData`.
- `POST /api/sessions/{id}/rendered-report`: return `RenderedReport`.
- `POST /api/sessions/{id}/generate-report`: orchestrate `plan -> compute -> render`.
- `POST /api/sessions/{id}/refine`: apply wording-only refinement or deterministic recompute.
- `GET /api/sessions/{id}/export/html`: return renderer-owned HTML export and persist export metadata.
- `POST /api/sessions/{id}/export/pdf`: generate PDF from the HTML print surface and persist export metadata.
- `POST /api/sessions/{id}/evaluate`: run the fixture-pack evaluation suite and persist `EvaluationResults`.
- `GET /api/sessions/{id}/methodology`: return `AuditMethodologySummary`.

## Contract guardrails
- Repair proposals are reviewable and reversible.
- Low-confidence inferences surface as warnings, not hidden defaults.
- AI may help infer meaning and wording, but not final numbers.
- Renderer contracts stay template-bound; no arbitrary UI emission from models.
