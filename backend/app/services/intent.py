from __future__ import annotations

from app.models.contracts import IntentBrief, SemanticModel


def build_intent_brief(session_id: str, prompt: str, semantic_model: SemanticModel | None = None) -> IntentBrief:
    lowered = prompt.lower()
    if any(word in lowered for word in ["operator", "operations manager", "ops lead", "supervisor"]):
        audience = "operator"
    elif any(word in lowered for word in ["exec", "board", "vp", "director", "leadership", "leaders"]):
        audience = "executive"
    else:
        audience = "analyst"
    tone = "concise" if audience == "executive" else "detailed"

    if any(word in lowered for word in ["trend", "over time", "month", "quarter"]):
        analysis_type = "trend"
    elif any(word in lowered for word in ["compare", "versus", "vs", "benchmark"]):
        analysis_type = "comparison"
    elif any(word in lowered for word in ["outlier", "why", "root cause", "anomaly"]):
        analysis_type = "diagnostic"
    elif any(word in lowered for word in ["monitor", "watch", "daily"]):
        analysis_type = "monitoring"
    else:
        analysis_type = "summary"

    archetype_lookup = {
        "summary": ["Executive Summary", "KPI Performance Report"],
        "trend": ["Trend Analysis", "Executive Summary"],
        "comparison": ["Comparison Report", "Executive Summary"],
        "diagnostic": ["Diagnostic / Outlier Report", "Executive Summary"],
        "monitoring": ["Operational Monitoring View", "KPI Performance Report"],
    }

    constraints: list[str] = []
    if "no ai" in lowered or "deterministic" in lowered:
        constraints.append("Keep computations fully deterministic.")
    if "one page" in lowered:
        constraints.append("Prefer a one-screen executive summary.")
    if semantic_model and not semantic_model.measures:
        constraints.append("Review semantic model because no clear measures were inferred.")

    success_question = prompt.strip().rstrip("?")
    if not success_question.endswith("?"):
        success_question = f"{success_question}?"

    return IntentBrief(
        session_id=session_id,
        raw_prompt=prompt,
        audience=audience,  # type: ignore[arg-type]
        tone=tone,  # type: ignore[arg-type]
        analysis_type=analysis_type,  # type: ignore[arg-type]
        success_question=success_question,
        constraints=constraints,
        follow_up_needed=len(prompt.split()) < 5,
        recommended_archetypes=archetype_lookup[analysis_type],
    )
