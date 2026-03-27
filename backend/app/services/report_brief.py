from __future__ import annotations

from app.models.contracts import ComputedReportData, ReportBrief, ReportIntent, ReportPlan, ReportStoryboard
from app.services import report_writer


def build_report_brief(
    *,
    session_id: str,
    report_intent: ReportIntent | None,
    report_storyboard: ReportStoryboard | None,
    report_plan: ReportPlan,
    computed_report_data: ComputedReportData,
) -> ReportBrief:
    return report_writer.build_report_brief(
        session_id=session_id,
        report_intent=report_intent,
        report_storyboard=report_storyboard,
        report_plan=report_plan,
        computed_report_data=computed_report_data,
    )
