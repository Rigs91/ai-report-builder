from __future__ import annotations

import json
import subprocess
import sys

from app.config import get_settings
from app.services.stubs import default_capability_manifest, default_provider_configs, stub_evaluation_results, stub_report_plan
from app.services.template_catalog import REPORT_TEMPLATE_DEFINITIONS, VISUAL_LINT_RULES


def test_template_catalog_has_six_archetypes() -> None:
    assert len(REPORT_TEMPLATE_DEFINITIONS) == 6
    assert len(VISUAL_LINT_RULES) >= 9


def test_stubbed_future_contracts_are_structurally_valid() -> None:
    manifest = default_capability_manifest()
    assert {provider.provider_name for provider in default_provider_configs()} == {"openai", "ollama", "openai_compatible", "gemini"}
    assert manifest.routing_rules
    assert stub_report_plan("session").archetype == "Executive Summary"
    assert stub_evaluation_results().suite_name == "admission_harness_stub"


def test_contract_export_writes_json_schemas(tmp_path) -> None:
    settings = get_settings()
    command = [sys.executable, "backend/scripts/export_contracts.py"]
    subprocess.run(command, check=True, cwd=settings.root_dir)

    expected = [
        "DemoDatasetInfo.json",
        "DatasetProfile.json",
        "DataQualityRepairPlan.json",
        "SemanticModel.json",
        "IntentBrief.json",
        "RefinementRequest.json",
        "RefinementRecord.json",
        "ExportArtifact.json",
        "ReportPlan.json",
        "EvaluationResults.json",
    ]
    for name in expected:
        payload = json.loads((settings.contract_dir / name).read_text(encoding="utf-8"))
        assert payload["title"]
