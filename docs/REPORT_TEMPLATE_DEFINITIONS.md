# Report Template Definitions

## Template design rules
- One screen should tell one story.
- Reports use fixed archetypes, not freeform dashboard assembly.
- Templates must work for executive and analyst modes without breaking guardrails.
- The renderer owns chart, table, spacing, typography, and export behavior.

## Shared visual lint rules
- Maximum KPI cards per row: 4.
- Maximum chart series before small-multiple review: 4.
- Maximum stacked categories before alternate view: 6.
- Maximum pie or donut slices: 5.
- Dual-axis charts require explicit justification metadata.
- Long labels must wrap, abbreviate, or fall back to table treatment.
- Dense tables require search, sort, freeze, or summarization treatment.
- Every chart needs a title plus context or subtitle.
- Empty states must explain what happened and what the user should do next.
- Print and PDF readiness is required before any template ships.

## 1. Executive Summary
- Use when: a leader wants the answer fast.
- Typical sections:
  - title and scope
  - 3-4 KPI cards
  - one primary chart
  - key caveats and confidence
  - short evidence table
- Visual behavior:
  - minimal chrome
  - stronger summaries than detail
  - dense diagnostics hidden behind drill detail later

## 2. KPI Performance Report
- Use when: performance versus target or benchmark is the main question.
- Typical sections:
  - KPI headline row
  - target versus actual comparison
  - variance explanation block
  - supporting breakdown table
- Preferred visuals:
  - bullet or bar comparisons
  - simple trend line
  - compact variance tables

## 3. Trend Analysis
- Use when: time movement matters most.
- Typical sections:
  - summary KPI cards
  - time-series chart
  - segment comparison view
  - caveat block about seasonality or gaps
- Preferred visuals:
  - line charts
  - small multiples when series count gets high
  - supporting monthly or weekly table

## 4. Comparison Report
- Use when: users need one group, site, region, or segment compared against another.
- Typical sections:
  - comparison summary
  - rank-ordered comparison chart
  - delta callouts
  - supporting table
- Preferred visuals:
  - grouped bars
  - slope or delta tables where readable

## 5. Diagnostic / Outlier Report
- Use when: users want to understand what is broken, unusual, or risky.
- Typical sections:
  - issue summary
  - outlier chart or table
  - suspected drivers
  - trust and caveat panel
- Preferred visuals:
  - ranked bars
  - scatter or box-style treatment only if interpretability remains strong
  - evidence table with flags

## 6. Operational Monitoring View
- Use when: the user needs recurring health or workload visibility.
- Typical sections:
  - service health or throughput KPIs
  - time trend
  - backlog or SLA view
  - exception list
- Preferred visuals:
  - status KPI cards
  - trend line
  - SLA attainment bars
  - exception table

## Executive mode vs analyst mode
- Executive mode:
  - fewer components
  - stronger summary language
  - only the highest-signal evidence visible
- Analyst mode:
  - more supporting rows and caveats
  - additional breakdown tables
  - still template-bound with no arbitrary charting

## First-slice expectation
The first implementation slice does not render full reports yet.
It should still:
- define these archetypes in config/schema/docs
- expose which archetypes are recommended from the intent step
- keep methodology and trust information visible
- preserve the same visual lint rules the future renderer will enforce
