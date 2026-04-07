# Case Study: AI Report Builder

## Problem

Teams often have data, but not in a form that is ready for business review. The normal path still runs through spreadsheet cleanup, manual charting, BI setup, and slide rewriting. That slows down decision-making and makes it harder to trust the final story.

## User

The strongest fit is a PM, analyst, operations lead, or finance partner who has a single exported dataset and needs a decision-ready report quickly without becoming a BI-tool builder.

## Solution

AI Report Builder compresses that workflow into a guided sequence:

1. ingest one CSV or XLSX dataset
2. profile the structure and issues
3. propose reviewable repairs
4. build a semantic view of the cleaned working layer
5. translate a plain-English question into a report contract
6. compute and render a report with deterministic metrics, visible methodology, and exports

## Product strategy

The core product decision was to stay outcome-first and trust-first.

- Outcome-first means the user starts from the answer they need, not from chart assembly.
- Trust-first means AI helps with inference, planning, and narrative, while deterministic code owns numerical truth.
- Scope discipline keeps the workflow bounded to one dataset, guided steps, and renderer-owned outputs instead of turning into a general BI platform.

## Technical decisions

- local-first storage for sessions and working data
- explicit raw-versus-cleaned separation for data trust
- JSON-schema contracts shared across backend and frontend
- FastAPI backend plus Next.js frontend for a guided single-page workflow
- LLM provider abstraction that supports OpenAI and Ollama
- report rendering and exports controlled by code, not model-authored UI

## Tradeoffs

- The app is intentionally narrower than a full BI suite.
- Single-dataset sessions improve clarity and demoability but limit multi-table analysis.
- Guided flow improves consistency, but reduces freeform flexibility.
- Deterministic reporting increases trust, but requires stronger structure and template guardrails.

## Why this is relevant in PM interviews

This project is useful in PM interviews because it demonstrates:

- clear product framing and scope discipline
- honest AI positioning without inflated claims
- practical data quality and trust design
- workflow design for a messy analytics problem
- enough technical depth to discuss contracts, evaluation, LLM/runtime tradeoffs, and launch ergonomics credibly
