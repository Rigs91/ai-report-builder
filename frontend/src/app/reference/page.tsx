import { templateDefinitions, visualLintRules } from "@/lib/reference";

export default function ReferencePage() {
  return (
    <main className="min-h-screen px-5 py-8 lg:px-8">
      <div className="mx-auto max-w-6xl space-y-6">
        <section className="hero-shell">
          <p className="eyebrow">Reference</p>
          <h1 className="hero-title section-title">Template definitions and visual-lint guardrails</h1>
          <p className="hero-copy">
            This coded reference mirrors the six archetypes and lint rules locked in the brief so future
            renderer work starts from a stable contract instead of ad hoc chart choices.
          </p>
        </section>

        <section className="glass-panel rounded-[34px] p-6">
          <p className="section-title text-2xl font-semibold text-foreground">Report archetypes</p>
          <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {templateDefinitions.map((template) => (
              <article key={template.name} className="rounded-[28px] border border-line bg-surface-strong p-5">
                <p className="eyebrow">{template.audience_mode}</p>
                <h2 className="mt-2 section-title text-xl font-semibold text-foreground">{template.name}</h2>
                <p className="mt-3 text-sm leading-7 text-muted">{template.objective}</p>
                <div className="mt-4 flex flex-wrap gap-2 text-xs text-stone-600">
                  {(template.preferred_visuals ?? []).map((visual) => (
                    <span key={visual} className="status-chip">
                      {visual}
                    </span>
                  ))}
                </div>
              </article>
            ))}
          </div>
        </section>

        <section className="glass-panel rounded-[34px] p-6">
          <p className="section-title text-2xl font-semibold text-foreground">Visual lint highlights</p>
          <div className="mt-5 grid gap-3 md:grid-cols-2">
            {visualLintRules.map((rule) => (
              <article key={rule.rule_id} className="rounded-2xl bg-accent-soft px-4 py-3 text-sm text-foreground">
                <p className="font-semibold">{rule.rule_id}</p>
                <p className="mt-1 leading-6">{rule.description}</p>
                <p className="mt-2 text-xs uppercase tracking-[0.16em] text-stone-600">{rule.threshold}</p>
              </article>
            ))}
          </div>
        </section>
      </div>
    </main>
  );
}
