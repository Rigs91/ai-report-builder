from __future__ import annotations

import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def _read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _relative(base: Path, target: Path | None) -> str | None:
    if target is None:
        return None
    try:
        return target.relative_to(base).as_posix()
    except ValueError:
        return target.as_posix()


def _thumb(path_value: str | None, label: str) -> str:
    if not path_value:
        return f"<span class='empty'>{html.escape(label)} unavailable</span>"
    safe_path = html.escape(path_value)
    safe_label = html.escape(label)
    return (
        f"<a class='thumb' href='{safe_path}'>"
        f"<img src='{safe_path}' alt='{safe_label}' />"
        f"<span>{safe_label}</span>"
        "</a>"
    )


def _file_link(path_value: str | None, label: str) -> str:
    if not path_value:
        return f"<span class='empty'>{html.escape(label)} unavailable</span>"
    safe_path = html.escape(path_value)
    safe_label = html.escape(label)
    return f"<a href='{safe_path}'>{safe_label}</a>"


def build_index(bundle_dir: Path) -> None:
    fixture_eval_path = bundle_dir / "fixture-evaluation.json"
    fixture_eval = _read_json(fixture_eval_path) if fixture_eval_path.exists() else None
    scenario_dirs = sorted(
        path.parent
        for path in bundle_dir.glob("*/acceptance-summary.json")
        if path.is_file()
    )
    scenario_rows: list[dict] = []
    for scenario_dir in scenario_dirs:
        summary_path = scenario_dir / "acceptance-summary.json"
        manifest_path = scenario_dir / "scenario-manifest.json"
        summary = _read_json(summary_path)
        manifest = _read_json(manifest_path) if manifest_path.exists() else {}
        screenshots = summary.get("screenshots", {})
        exports = summary.get("exports", {})
        suggestion_quality = summary.get("suggestion_quality", {}) if isinstance(summary.get("suggestion_quality"), dict) else {}
        narrative_quality = summary.get("narrative_quality", {}) if isinstance(summary.get("narrative_quality"), dict) else {}
        visual_quality = summary.get("visual_quality", {}) if isinstance(summary.get("visual_quality"), dict) else {}
        mode_comparison = summary.get("mode_comparison", {}) if isinstance(summary.get("mode_comparison"), dict) else {}
        scenario_rows.append(
            {
                "scenario_id": summary.get("scenario_id", scenario_dir.name),
                "title": summary.get("title") or manifest.get("title") or scenario_dir.name,
                "question": summary.get("question") or manifest.get("question") or "",
                "status": summary.get("status", "unknown"),
                "requested_provider": summary.get("requested_provider"),
                "effective_provider": summary.get("effective_provider"),
                "primary_metric_label": summary.get("primary_metric_label"),
                "primary_visual_kind": summary.get("selected_primary_visual_kind"),
                "hard_failures": summary.get("hard_failures", []),
                "warnings": summary.get("warnings", []),
                "question_opportunity_count": len(summary.get("question_opportunities", []) if isinstance(summary.get("question_opportunities"), list) else []),
                "question_opportunity_target": suggestion_quality.get("target_count"),
                "question_opportunity_grounded": suggestion_quality.get("grounded_count"),
                "question_opportunity_gap": suggestion_quality.get("target_gap"),
                "narrative_quality_score": narrative_quality.get("quality_score"),
                "narrative_quality_verdict": narrative_quality.get("quality_verdict"),
                "visual_validation_status": visual_quality.get("validation_status"),
                "visual_alternate_count": visual_quality.get("alternate_count"),
                "mode_comparison_diverged": mode_comparison.get("diverged"),
                "overview": _relative(bundle_dir, scenario_dir / screenshots["overview"]) if screenshots.get("overview") else None,
                "primary_section": _relative(bundle_dir, scenario_dir / screenshots["primary_section"]) if screenshots.get("primary_section") else None,
                "trust": _relative(bundle_dir, scenario_dir / screenshots["trust"]) if screenshots.get("trust") else None,
                "mode_executive": _relative(bundle_dir, scenario_dir / screenshots["mode_executive"]) if screenshots.get("mode_executive") else None,
                "mode_operational": _relative(bundle_dir, scenario_dir / screenshots["mode_operational"]) if screenshots.get("mode_operational") else None,
                "mode_analyst": _relative(bundle_dir, scenario_dir / screenshots["mode_analyst"]) if screenshots.get("mode_analyst") else None,
                "question_opportunities": _relative(bundle_dir, scenario_dir / "question-opportunities.json") if (scenario_dir / "question-opportunities.json").exists() else None,
                "suggestion_quality": _relative(bundle_dir, scenario_dir / "suggestion-quality.json") if (scenario_dir / "suggestion-quality.json").exists() else None,
                "narrative_quality": _relative(bundle_dir, scenario_dir / "narrative-quality.json") if (scenario_dir / "narrative-quality.json").exists() else None,
                "visual_quality": _relative(bundle_dir, scenario_dir / "visual-quality.json") if (scenario_dir / "visual-quality.json").exists() else None,
                "mode_comparison": _relative(bundle_dir, scenario_dir / "mode-comparison.json") if (scenario_dir / "mode-comparison.json").exists() else None,
                "export_html": _relative(bundle_dir, scenario_dir / exports["html"]["path"]) if isinstance(exports.get("html"), dict) and exports["html"].get("path") else None,
                "export_pdf": _relative(bundle_dir, scenario_dir / exports["pdf"]["path"]) if isinstance(exports.get("pdf"), dict) and exports["pdf"].get("path") else None,
                "session_snapshot": _relative(bundle_dir, scenario_dir / "session-snapshot.json") if (scenario_dir / "session-snapshot.json").exists() else None,
                "methodology": _relative(bundle_dir, scenario_dir / "methodology.json") if (scenario_dir / "methodology.json").exists() else None,
                "summary": _relative(bundle_dir, summary_path),
            }
        )

    aggregate_summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scenario_count": len(scenario_rows),
        "passed_count": sum(1 for row in scenario_rows if row["status"] == "passed"),
        "blocked_count": sum(1 for row in scenario_rows if row["status"] == "blocked"),
        "failed_count": sum(1 for row in scenario_rows if row["status"] == "failed"),
        "scenarios": scenario_rows,
        "fixture_evaluation": {
            "path": _relative(bundle_dir, fixture_eval_path) if fixture_eval_path.exists() else None,
            "summary": fixture_eval.get("summary") if isinstance(fixture_eval, dict) else None,
            "outcome_count": len(fixture_eval.get("outcomes", [])) if isinstance(fixture_eval, dict) else 0,
            "failed_count": sum(
                1 for outcome in fixture_eval.get("outcomes", []) if not outcome.get("passed", False)
            )
            if isinstance(fixture_eval, dict)
            else 0,
        },
    }
    (bundle_dir / "acceptance-summary.json").write_text(json.dumps(aggregate_summary, indent=2), encoding="utf-8")

    scenario_manifests = []
    for scenario_dir in scenario_dirs:
        manifest_path = scenario_dir / "scenario-manifest.json"
        if manifest_path.exists():
            scenario_manifests.append(_read_json(manifest_path))
    (bundle_dir / "scenario-manifest.json").write_text(json.dumps(scenario_manifests, indent=2), encoding="utf-8")

    cards = []
    for row in scenario_rows:
        hard_failures = "".join(f"<li>{html.escape(item)}</li>" for item in row["hard_failures"])
        warnings = "".join(f"<li>{html.escape(item)}</li>" for item in row["warnings"])
        cards.append(
            f"""
            <article class="card status-{html.escape(str(row['status']))}">
                <div class="header">
                <div>
                  <p class="eyebrow">{html.escape(str(row['scenario_id']))}</p>
                  <h2>{html.escape(str(row['title']))}</h2>
                  <p class="question">{html.escape(str(row['question']))}</p>
                </div>
                <span class="status-pill">{html.escape(str(row['status']).upper())}</span>
              </div>
              <dl class="meta">
                <div><dt>Requested provider</dt><dd>{html.escape(str(row['requested_provider'] or 'n/a'))}</dd></div>
                <div><dt>Effective provider</dt><dd>{html.escape(str(row['effective_provider'] or 'n/a'))}</dd></div>
                <div><dt>Primary KPI</dt><dd>{html.escape(str(row['primary_metric_label'] or 'n/a'))}</dd></div>
                <div><dt>Primary visual</dt><dd>{html.escape(str(row['primary_visual_kind'] or 'n/a'))}</dd></div>
                <div><dt>Question opportunities</dt><dd>{html.escape(str(row['question_opportunity_count'] or 'n/a'))} / {html.escape(str(row['question_opportunity_target'] or 'n/a'))}</dd></div>
                <div><dt>Narrative quality</dt><dd>{html.escape(str(row['narrative_quality_verdict'] or 'n/a'))} / {html.escape(str(row['narrative_quality_score'] or 'n/a'))}</dd></div>
                <div><dt>Visual validation</dt><dd>{html.escape(str(row['visual_validation_status'] or 'n/a'))} / alternates {html.escape(str(row['visual_alternate_count'] or '0'))}</dd></div>
                <div><dt>Mode divergence</dt><dd>{html.escape('yes' if row['mode_comparison_diverged'] else 'no')}</dd></div>
              </dl>
              <div class="thumb-grid">
                {_thumb(row["overview"], "Overview")}
                {_thumb(row["primary_section"], "Primary section")}
                {_thumb(row["trust"], "Trust")}
                {_thumb(row["mode_executive"], "Mode executive")}
                {_thumb(row["mode_operational"], "Mode operational")}
                {_thumb(row["mode_analyst"], "Mode analyst")}
              </div>
              <div class="links">
                {_file_link(row["export_html"], "Export HTML")}
                {_file_link(row["export_pdf"], "Export PDF")}
                {_file_link(row["session_snapshot"], "Session snapshot")}
                {_file_link(row["methodology"], "Methodology")}
                {_file_link(row["question_opportunities"], "Question opportunities")}
                {_file_link(row["suggestion_quality"], "Suggestion quality")}
                {_file_link(row["narrative_quality"], "Narrative quality")}
                {_file_link(row["visual_quality"], "Visual quality")}
                {_file_link(row["mode_comparison"], "Mode comparison")}
                {_file_link(row["summary"], "Acceptance summary")}
              </div>
              <div class="issues">
                <div>
                  <h3>Hard failures</h3>
                  <ul>{hard_failures or "<li>None</li>"}</ul>
                </div>
                <div>
                  <h3>Warnings</h3>
                  <ul>{warnings or "<li>None</li>"}</ul>
                </div>
              </div>
            </article>
            """
        )

    fixture_summary_html = ""
    if isinstance(fixture_eval, dict):
        fixture_lines = fixture_eval.get("summary", [])
        fixture_summary_html = f"""
        <section class="fixture-summary">
          <div>
            <p class="eyebrow">Fixture evaluation</p>
            <h2>Deterministic preflight</h2>
            <p>{html.escape(' '.join(str(item) for item in fixture_lines) or 'Fixture evaluation summary unavailable.')}</p>
          </div>
          <div class="fixture-meta">
            <span>Cases: {aggregate_summary['fixture_evaluation']['outcome_count']}</span>
            <span>Failures: {aggregate_summary['fixture_evaluation']['failed_count']}</span>
            {_file_link(aggregate_summary['fixture_evaluation']['path'], 'Fixture evaluation JSON')}
          </div>
        </section>
        """

    index_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Workflow Acceptance Review</title>
  <style>
    body {{
      font-family: "Segoe UI", Arial, sans-serif;
      margin: 0;
      background: #f4f1ea;
      color: #1c2a2b;
    }}
    main {{
      max-width: 1400px;
      margin: 0 auto;
      padding: 32px;
    }}
    h1 {{
      margin-bottom: 8px;
      font-size: 2rem;
    }}
    .summary {{
      display: flex;
      gap: 16px;
      flex-wrap: wrap;
      margin: 20px 0 28px;
    }}
    .summary-card, .card {{
      border: 1px solid #d7d1c5;
      background: rgba(255, 255, 255, 0.9);
      border-radius: 18px;
      box-shadow: 0 12px 32px rgba(28, 42, 43, 0.07);
    }}
    .fixture-summary {{
      display: flex;
      justify-content: space-between;
      gap: 18px;
      align-items: flex-start;
      margin: 0 0 28px;
      padding: 18px;
      border: 1px solid #d7d1c5;
      border-radius: 18px;
      background: rgba(255, 255, 255, 0.9);
      box-shadow: 0 12px 32px rgba(28, 42, 43, 0.07);
    }}
    .fixture-meta {{
      display: flex;
      flex-direction: column;
      gap: 8px;
      min-width: 220px;
      font-weight: 600;
    }}
    .summary-card {{
      padding: 16px 18px;
      min-width: 180px;
    }}
    .summary-card dt {{
      font-size: 0.75rem;
      text-transform: uppercase;
      color: #667778;
      letter-spacing: 0.08em;
    }}
    .summary-card dd {{
      margin: 8px 0 0;
      font-size: 1.5rem;
      font-weight: 700;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
      gap: 20px;
    }}
    .card {{
      padding: 18px;
    }}
    .header {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
      align-items: flex-start;
    }}
    .eyebrow {{
      text-transform: uppercase;
      letter-spacing: 0.12em;
      font-size: 0.7rem;
      color: #667778;
      margin: 0 0 6px;
    }}
    .question {{
      color: #445758;
      line-height: 1.5;
    }}
    .status-pill {{
      padding: 6px 10px;
      border-radius: 999px;
      font-size: 0.8rem;
      background: #e6f4f1;
      color: #1e6a64;
      white-space: nowrap;
    }}
    .status-failed .status-pill {{
      background: #ffe8e2;
      color: #9f4126;
    }}
    .status-blocked .status-pill {{
      background: #fff2d9;
      color: #9a6400;
    }}
    .meta {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
      margin: 16px 0;
    }}
    .meta dt {{
      font-size: 0.75rem;
      color: #667778;
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }}
    .meta dd {{
      margin: 4px 0 0;
      font-weight: 600;
    }}
    .thumb-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }}
    .thumb {{
      display: flex;
      flex-direction: column;
      gap: 8px;
      text-decoration: none;
      color: inherit;
    }}
    .thumb img {{
      width: 100%;
      height: 180px;
      object-fit: cover;
      border: 1px solid #d7d1c5;
      border-radius: 14px;
      background: white;
    }}
    .links, .issues {{
      display: flex;
      flex-wrap: wrap;
      gap: 12px 16px;
      margin-top: 12px;
    }}
    .issues {{
      justify-content: space-between;
    }}
    .issues > div {{
      flex: 1 1 220px;
    }}
    .empty {{
      color: #8a9898;
    }}
    a {{
      color: #1e6a64;
    }}
  </style>
</head>
<body>
  <main>
    <p class="eyebrow">Workflow acceptance</p>
    <h1>Reviewable report artifacts</h1>
    <p>Open the scenario cards below to inspect screenshots, exports, methodology, and the acceptance summary for each workflow run.</p>
    <section class="summary">
      <dl class="summary-card"><dt>Scenarios</dt><dd>{aggregate_summary['scenario_count']}</dd></dl>
      <dl class="summary-card"><dt>Passed</dt><dd>{aggregate_summary['passed_count']}</dd></dl>
      <dl class="summary-card"><dt>Blocked</dt><dd>{aggregate_summary['blocked_count']}</dd></dl>
      <dl class="summary-card"><dt>Failed</dt><dd>{aggregate_summary['failed_count']}</dd></dl>
    </section>
    {fixture_summary_html}
    <section class="grid">
      {''.join(cards)}
    </section>
  </main>
</body>
</html>"""
    (bundle_dir / "index.html").write_text(index_html, encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Usage: build_acceptance_index.py <bundle_dir>")
    build_index(Path(sys.argv[1]).resolve())


if __name__ == "__main__":
    main()
