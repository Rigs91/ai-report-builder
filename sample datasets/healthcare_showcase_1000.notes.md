# Healthcare Showcase Dataset

## Dataset
- File: `healthcare_showcase_1000.xlsx`
- Grain: one row per ED, observation, or short-stay encounter
- Rows: 1000
- Columns: 45
- Deterministic seed: `20260327`

## Why this workbook exists
This sample is designed to showcase the strongest path through Modules 1 to 4:
- clear encounter timing fields for LOS, triage delay, and time-to-provider
- operational stress patterns by facility and shift
- revenue-cycle differences by payer and plan
- enough dimensional structure to support comparison, composition, distribution, and process visuals
- mild repair friction without compromising report quality

## Planted stories
### Highest wait-time combinations
- Harbor View Medical Center / Night: 80.1 average minutes to provider
- Harbor View Medical Center / Evening: 52.9 average minutes to provider
- Summit Regional Hospital / Night: 46.0 average minutes to provider

### Highest admitted boarding pressure
- Summit Regional Hospital: 293.6 average boarding minutes
- Harbor View Medical Center: 130.2 average boarding minutes
- North Medical Center: 122.9 average boarding minutes

### Highest balance and denial burden
- Self Pay / Self Pay Installment: $7,078 average balance
- Exchange / Silver Exchange 4500: $6,719 average balance
- Medicare / Medicare Advantage: $5,639 average balance
- Self Pay / Self Pay Installment: 35.4% denial rate
- Exchange / Silver Exchange 4500: 38.8% denial rate
- Medicare / Medicare Advantage: 9.0% denial rate

### Highest LWBS combinations
- Harbor View Medical Center / Night: 47.3% LWBS rate
- Summit Regional Hospital / Night: 38.9% LWBS rate
- North Medical Center / Night: 34.3% LWBS rate

### Highest seasonal respiratory months
- 2025-12: 61 respiratory-related encounters
- 2026-01: 54 respiratory-related encounters
- 2026-02: 40 respiratory-related encounters

### Longest-stay complaint groups
- Behavioral Health: 569.7 average LOS minutes
- Infection and Sepsis: 457.3 average LOS minutes
- Surgical Follow Up: 430.1 average LOS minutes

## Suggested showcase questions
- How long are patients staying overall, and which facilities are carrying the longest stays?
- Which facilities and shifts are driving the longest time-to-provider delays?
- Which chief complaint groups drive the most encounters, and what dispositions follow each group?
- Which payer-plan combinations are driving the largest balance and denial burden?
- Where are boarding delays creating the biggest bottlenecks for admitted patients?
- Which encounter patterns are most associated with patients leaving without being seen?

## Deliberate Module 2 repair friction
- small casing and synonym drift in `insurance_type`, `arrival_mode`, and `claim_status`
- light missingness in `language`, `race`, and a small subset of `plan_name`
- provider timestamps missing on all LWBS rows plus a small review subset
- a few high-charge outliers
