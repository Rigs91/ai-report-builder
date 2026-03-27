from __future__ import annotations

from app.models.contracts import (
    ComputedReportData,
    DatasetProfile,
    ReportBrief,
    RenderedReport,
    ReportContract,
    ReportIntent,
    ReportPlan,
    ReportStoryboard,
)
from app.services import report_render


def build_rendered_report(
    *,
    session_id: str,
    profile: DatasetProfile,
    report_brief: ReportBrief | None,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_contract: ReportContract | None,
    report_plan: ReportPlan,
    computed_report_data: ComputedReportData,
) -> RenderedReport:
    del session_id, profile
    return report_render.build_rendered_report(
        plan=report_plan,
        computed_report_data=computed_report_data,
        report_brief=report_brief,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_contract=report_contract,
    )
