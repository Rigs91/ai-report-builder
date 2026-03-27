from __future__ import annotations

import polars as pl

from app.models.contracts import ComputedReportData, DatasetProfile, IntentBrief, ReportPlan, SemanticModel
from app.services import report_compute


def build_report_data(
    *,
    session_id: str,
    dataframe: pl.DataFrame,
    profile: DatasetProfile,
    semantic_model: SemanticModel,
    intent_brief: IntentBrief,
    report_plan: ReportPlan,
) -> ComputedReportData:
    del session_id, profile, intent_brief
    return report_compute.build_computed_report_data(
        plan=report_plan,
        semantic_model=semantic_model,
        dataframe=dataframe,
    )
