from __future__ import annotations

import json

from app.config import get_settings
from app.models.contracts import (
    AuditMethodologySummary,
    CleanedDatasetVersion,
    ComputedReportData,
    DataQualityRepairPlan,
    DatasetProfile,
    DemoDatasetInfo,
    ExportArtifact,
    EvaluationResults,
    IntentBrief,
    KPIRegistryCandidate,
    Module1ReadinessSummary,
    Module2RepairSummary,
    ModelCapabilityManifest,
    ProviderConfig,
    RefinementRecord,
    RefinementRequest,
    ReportBrief,
    ReportContract,
    ReportFollowUpResponse,
    ReportFollowUpTurn,
    ReportGenerationRun,
    ReportIntent,
    ReportStatusSnapshot,
    ReportTemplateDefinition,
    ReportPlan,
    ReportQualityCheck,
    ReportStoryboard,
    RenderedReport,
    SemanticModel,
    SessionSnapshot,
    SessionState,
    TransformationLogEntry,
    VisualLintRule,
)


MODELS = [
    DatasetProfile,
    DataQualityRepairPlan,
    CleanedDatasetVersion,
    TransformationLogEntry,
    DemoDatasetInfo,
    KPIRegistryCandidate,
    Module1ReadinessSummary,
    Module2RepairSummary,
    SemanticModel,
    IntentBrief,
    ReportIntent,
    ReportStoryboard,
    ReportContract,
    ReportBrief,
    ReportFollowUpTurn,
    ReportFollowUpResponse,
    ReportGenerationRun,
    ReportStatusSnapshot,
    SessionState,
    SessionSnapshot,
    ReportPlan,
    ComputedReportData,
    ReportQualityCheck,
    ExportArtifact,
    RenderedReport,
    RefinementRecord,
    RefinementRequest,
    AuditMethodologySummary,
    EvaluationResults,
    ProviderConfig,
    ModelCapabilityManifest,
    VisualLintRule,
    ReportTemplateDefinition,
]


def main() -> None:
    settings = get_settings()
    settings.ensure_directories()
    for model in MODELS:
        schema_path = settings.contract_dir / f"{model.__name__}.json"
        schema_path.write_text(json.dumps(model.model_json_schema(), indent=2), encoding="utf-8")
        print(f"Wrote {schema_path}")


if __name__ == "__main__":
    main()
