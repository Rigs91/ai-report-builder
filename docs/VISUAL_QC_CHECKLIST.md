# Visual QC Checklist

## Core principle
The product must look better than typical self-serve BI defaults. Every screen should feel intentional, calm, trustworthy, and presentation-ready.

## Guided workflow UX
- Each step has one primary job.
- Users always know where they are in the flow.
- Methodology and confidence are visible without leaving the task.
- Loading, empty, and error states explain what is happening and what to do next.

## Layout
- One screen communicates one main story.
- Title, summary, key metrics, evidence, and detail appear in a clear hierarchy.
- No accidental horizontal scroll.
- Avoid unnecessary vertical sprawl.
- Spacing is consistent and deliberate.

## KPI cards
- Limit to 3-4 cards per row.
- Every KPI has label, value, and context.
- Comparison basis is explicit when shown.
- Avoid unlabeled percentages and ambiguous deltas.

## Charts
- Use familiar chart types by default.
- Prefer small multiples over unreadable overlays.
- Avoid dual axes unless explicitly justified.
- Avoid pie/donut charts with too many categories.
- Axes, units, and time grain must be explicit.
- Labels cannot collide or truncate meaninglessly.
- Legends cannot force cognitive hunting.

## Tables
- Tables support lookup and evidence, not decorative dumping.
- Columns stay task-focused.
- Dense tables need search, sort, freeze, or summary treatment.
- Overly complex tables split into simpler views.

## Narrative and trust
- Summary text stays concise and evidence-based.
- Do not imply unsupported causality.
- Mention caveats when confidence is limited.
- Surface repairs, exclusions, and assumptions clearly.

## Accessibility
- Check text contrast.
- Check non-text contrast for marks and UI elements.
- Do not rely on color alone.
- Provide accessible labels or alt text where appropriate.
- Support keyboard navigation for core flow actions.

## Export readiness
- PDF/print behavior is part of the design contract even if export ships later.
- Layouts should already avoid patterns that will clip or orphan content in export mode.

## Final ship gate
A template or guided screen should not ship until:
- visual review passes
- accessibility pass completes
- sample-data pass completes
- screenshot baseline looks intentional
- methodology visibility remains intact
