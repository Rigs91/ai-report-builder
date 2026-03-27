# Evaluation Strategy

## Purpose
The eval pack ensures the platform is trustworthy before it is polished. The first slice needs enough fixture coverage to validate profiling, repair proposals, semantic modeling, methodology, and intent scaffolding before later report-planning work begins.

## Golden dataset pack
The implementation ships with six datasets:
- clean sales
- messy operations
- messy healthcare utilization
- survey comments
- finance variance
- intentionally broken schema

Each dataset folder contains:
- one small realistic CSV file
- one manifest JSON file

Each manifest defines:
- expected profile bounds
- expected repair-plan bounds
- expected semantic-model highlights
- acceptable report archetypes
- narrative claim boundaries

## Evaluation categories
### Dataset profiling eval
- row and column counts match expectations
- likely data types are inferred correctly enough for the first slice
- nulls, duplicates, time fields, and grain hints are surfaced
- domain hypothesis stays inside reasonable bounds

### Repair safety eval
- risky or low-confidence changes do not auto-apply
- missing-value, normalization, and exclusion proposals are explainable
- raw versus cleaned lineage remains separate
- duplicate warnings appear where expected

### Semantic-model eval
- measures, dimensions, and time fields are detected correctly enough for the dataset
- KPI candidates are grounded in actual fields
- semantic confidence notes appear when the shape is ambiguous

### Report-plan schema eval
- report archetype metadata validates against schema
- future `ReportPlan` stubs validate even before runtime planning ships

### Grounding and hallucination eval
- narrative claims stay within what the data can support
- system avoids unsupported causality and certainty

### Latency and stability eval
- first-slice endpoints complete reliably on the small pack
- repeated runs on the same dataset yield the same deterministic profile and repair outputs

## Acceptance thresholds for this phase
- All six dataset manifests parse successfully.
- The first vertical slice runs end-to-end on at least one messy dataset.
- At least 80 percent of dataset-level acceptance checks pass before broader feedback.
- No fixture allows a narrative claim that requires invented numbers or unsupported causality.

## How the pack should be used
- Unit tests target specific profile and repair invariants per dataset.
- Schema tests validate JSON artifacts and future object stubs.
- Playwright smoke tests use the messy operations dataset as the main first-slice UI path.
- Later model-admission tests reuse the same pack for semantic, planning, and grounding checks.

## Scoring model
- `pass`: all required bounds met.
- `warn`: run succeeds but one or more soft expectations miss.
- `fail`: required bounds miss, lineage breaks, schema breaks, or narrative rules break.

## First-slice recommended coverage
- Clean sales: positive-control baseline.
- Messy operations: main repair-review happy path.
- Messy healthcare utilization: domain-heavy messy structured data.
- Survey comments: text-bearing structured dataset.
- Finance variance: numeric coercion and comparison use case.
- Broken schema: safe-failure and low-confidence review case.
