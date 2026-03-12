# AGENTS.md

## Mission
Build a market-facing MVP for a structured-first, unstructured-assisted AI reporting platform.
Traditional BI tools make users build reports.
This platform makes users describe outcomes.

## Build objective
Produce a trustworthy local-first application that:
1. accepts messy CSV/XLSX datasets
2. profiles and repairs them
3. builds a semantic model
4. captures the user’s desired outcome in plain English
5. generates a deterministic, polished report
6. supports refinement
7. exposes methodology and audit details

## Product boundaries
### Do
- outcome-first workflow
- strong dataset profiling
- safe data repair
- semantic modeling
- structured report planning
- deterministic compute
- premium report rendering
- trust / methodology panel
- export to HTML/PDF

### Do not
- build a drag-and-drop BI clone
- allow arbitrary chart creation without templates
- let the LLM directly render UI
- rely on AI for numeric truth
- silently modify raw data
- overbuild auth/collaboration/connectors in MVP

## Architecture rules
- Keep AI planning separate from computation and rendering
- Use JSON schemas for all AI-produced artifacts
- Every engine should have clear input/output contracts
- Prefer deterministic code over prompt-only logic
- Build with testability and evals from day one
- Preserve raw data, cleaned data, and transformation log separately

## Visual quality rules
- Clean, premium, minimal UI
- No dense BI chrome
- One screen should tell one story
- Prefer 2-3 major views per section
- Avoid decorative clutter
- Use strong typography and spacing
- Default outputs should look executive-ready
- Every visual needs context and readable labels
- Empty states and loading states must feel intentional
- PDF/export view must be high quality

## UX workflow
analyze -> fix -> model -> plan -> report -> refine

## Data trust rules
- repairs must be explainable
- confidence must be surfaced
- low-confidence decisions must be reviewable
- all formulas must be inspectable
- narrative text must map to computed values

## LLM rules
- Use LLMs for inference, planning, and narrative only
- Use deterministic computation for all numerical results
- Provider support must be model-agnostic
- Support OpenAI first, then OpenAI-compatible endpoints, then Gemini
- No provider-specific assumptions in core domain logic

## Execution style
- Work in small, testable increments
- After each major milestone, run tests and summarize findings
- Prefer finishing vertical slices over building disconnected subsystems
- Keep the repo tidy and document decisions in place
- When uncertain, choose the more trustworthy and more maintainable path

## Required artifacts
- architecture docs
- JSON schemas
- seed datasets / eval fixtures
- unit tests
- Playwright tests
- visual QC checklist
- methodology / audit UI
- README with local setup and workflow

## Definition of done for MVP
A user can upload a messy dataset, approve repairs, ask for an outcome, receive a polished trustworthy report, inspect how it was built, refine it, and export it — all without needing to design charts manually.

