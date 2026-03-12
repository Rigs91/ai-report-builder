# Visual QC Checklist

## Core principle
The product must look better than typical self-serve BI defaults.
Every report should feel intentional, calm, and presentation-ready.

## Layout
- One page / screen communicates one main story
- Clear hierarchy: title -> summary -> key metrics -> evidence -> details
- No accidental horizontal scroll
- Avoid vertical sprawl when possible
- Use consistent spacing scale
- Keep the most important content visible first

## KPI cards
- Limit to 3-4 per row
- Each KPI has label, value, and context
- Show comparison basis if used (previous period, target, benchmark)
- Avoid unlabeled percentages or ambiguous deltas

## Charts
- Choose common chart types unless there is strong reason not to
- Avoid more than 4 series before considering small multiples
- Avoid dual axes unless explicitly justified
- Avoid pie/donut with too many categories
- Ensure axes, units, and time grain are explicit
- Labels must not collide
- Legends should not force cognitive hunting
- Use annotation or callout when one insight matters most

## Tables
- Use tables for precise lookup/comparison, not as decorative dumps
- Keep columns task-focused
- Support sorting/search where appropriate
- Freeze or pin important identifiers when density is high
- Split overly complex tables into simpler views when needed

## Narrative
- Keep summary concise and evidence-based
- Do not imply unsupported causality
- Mention caveats when confidence is limited
- Keep tone appropriate to audience

## Accessibility
- Check text contrast
- Check non-text contrast for chart marks and UI elements
- Do not rely on color alone
- Provide alt text / accessible labels where applicable
- Support keyboard navigation for core interactions

## Export
- PDF layout remains readable
- No clipped content
- No orphan legends or broken tables
- Printed output preserves hierarchy and spacing

## Empty / loading / error states
- Explain what is happening
- Provide next action
- Avoid generic dead ends

## Final gate
A report template should not ship until:
- visual review passes
- accessibility pass completes
- export pass completes
- sample data pass completes

