from __future__ import annotations

import time

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse

from app.config import AppSettings, get_settings
from app.models.contracts import (
    AnalysisContextRequest,
    IntentBrief,
    IntentRequest,
    ReportContractConfirmRequest,
    ReportContractDraftRequest,
    ReportIntentDraftRequest,
    ReportFollowUpApplyRequest,
    ReportFollowUpRequest,
    ReportFollowUpResponse,
    ReportSuggestionsRequest,
    ReportStoryboardConfirmRequest,
    ReportStoryboardUpdateRequest,
    ReportStatusSnapshot,
    RefinementRequest,
    RepairApprovalRequest,
    SessionSnapshot,
    WorkingLayerPreview,
)
from app.services import demo_datasets
from app.services.sessions import SessionStore
from app.services.stubs import (
    default_capability_manifest,
    default_provider_configs,
    stub_computed_report_data,
    stub_evaluation_results,
    stub_rendered_report,
    stub_report_plan,
)
from app.services.template_catalog import REPORT_TEMPLATE_DEFINITIONS, VISUAL_LINT_RULES


router = APIRouter(prefix="/api")


def get_store(settings: AppSettings = Depends(get_settings)) -> SessionStore:
    return SessionStore(settings)


@router.get("/health")
def health() -> dict[str, object]:
    settings = get_settings()
    settings.ensure_directories()
    return {
        "status": "ok",
        "app_name": settings.app_name,
        "supports": ["csv", "xlsx"],
        "semantic_pack_sidecar": True,
        "guided_flow": [
            "upload",
            "profile",
            "repair",
            "semantic_candidates",
            "report_contract",
            "report",
            "refine",
            "export",
            "evaluate",
            "methodology",
        ],
        "demo_datasets": True,
    }


@router.post("/sessions", response_model=SessionSnapshot)
def create_session(store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    session = store.create_session()
    return store.get_snapshot(session.session_id)


@router.get("/sessions/{session_id}", response_model=SessionSnapshot)
def get_session(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc


@router.post("/sessions/{session_id}/upload", response_model=SessionSnapshot)
async def upload_dataset(
    session_id: str,
    file: UploadFile = File(...),
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        return await store.store_upload(session_id, file)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/semantic-pack/upload", response_model=SessionSnapshot)
async def upload_semantic_pack(
    session_id: str,
    file: UploadFile = File(...),
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        return await store.store_semantic_pack_upload(session_id, file)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.patch("/sessions/{session_id}/analysis-context", response_model=SessionSnapshot)
def update_analysis_context(
    session_id: str,
    payload: AnalysisContextRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        return store.update_analysis_context(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/load-demo/{dataset_id}", response_model=SessionSnapshot)
def load_demo_dataset(session_id: str, dataset_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        return store.load_demo_dataset(session_id, dataset_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/profile", response_model=SessionSnapshot)
def get_profile(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_profile(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/repair-plan", response_model=SessionSnapshot)
def get_repair_plan(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_repair_plan(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/repair-approval", response_model=SessionSnapshot)
def approve_repairs(
    session_id: str,
    payload: RepairApprovalRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.approve_repairs(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/working-layer/download")
def download_working_layer(session_id: str, store: SessionStore = Depends(get_store)) -> FileResponse:
    try:
        cleaned_path, download_name = store.get_working_layer_download(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return FileResponse(
        path=cleaned_path,
        filename=download_name,
        media_type="text/csv",
    )


@router.get("/sessions/{session_id}/working-layer/preview", response_model=WorkingLayerPreview)
def get_working_layer_preview(
    session_id: str,
    mode: str = "all",
    action_id: str | None = None,
    field_name: str | None = None,
    store: SessionStore = Depends(get_store),
) -> WorkingLayerPreview:
    try:
        return store.get_working_layer_preview(
            session_id,
            mode=mode,
            action_id=action_id,
            field_name=field_name,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/semantic-model", response_model=SessionSnapshot)
def get_semantic_model(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_semantic_model(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/intent", response_model=IntentBrief)
def capture_intent(
    session_id: str,
    payload: IntentRequest,
    store: SessionStore = Depends(get_store),
) -> IntentBrief:
    try:
        brief = store.capture_intent(session_id, payload.prompt)
        store.get_or_build_methodology(session_id)
        return brief
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-contract/draft", response_model=SessionSnapshot)
def draft_report_contract(
    session_id: str,
    payload: ReportContractDraftRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.start_report_contract_draft(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-suggestions", response_model=SessionSnapshot)
def generate_report_suggestions(
    session_id: str,
    payload: ReportSuggestionsRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.generate_report_suggestions(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-intent/draft", response_model=SessionSnapshot)
def draft_report_intent(
    session_id: str,
    payload: ReportIntentDraftRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.start_report_intent_draft(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-contract/confirm", response_model=SessionSnapshot)
def confirm_report_contract(
    session_id: str,
    payload: ReportContractConfirmRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.confirm_report_contract(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-storyboard/confirm", response_model=SessionSnapshot)
def confirm_report_storyboard(
    session_id: str,
    payload: ReportStoryboardConfirmRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.confirm_report_storyboard(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-storyboard/update", response_model=SessionSnapshot)
def update_report_storyboard(
    session_id: str,
    payload: ReportStoryboardUpdateRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.update_report_storyboard(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/methodology", response_model=SessionSnapshot)
def get_methodology(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-plan", response_model=SessionSnapshot)
def get_report_plan(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_report_plan(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-data", response_model=SessionSnapshot)
def get_report_data(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_computed_report_data(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/rendered-report", response_model=SessionSnapshot)
def get_rendered_report(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        store.get_or_build_rendered_report(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/generate-report", response_model=SessionSnapshot)
def generate_report(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        snapshot = store.generate_report(session_id)
        for _ in range(80):
            status = store.get_report_status(session_id)
            if status.report_generation_run is None or status.report_generation_run.status != "running":
                break
            time.sleep(0.25)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-generate", response_model=SessionSnapshot)
def start_report_generation(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        snapshot = store.start_report_generation(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/report-status", response_model=ReportStatusSnapshot)
def get_report_status(session_id: str, store: SessionStore = Depends(get_store)) -> ReportStatusSnapshot:
    try:
        return store.get_report_status(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/report-follow-up", response_model=ReportFollowUpResponse)
def get_report_follow_up(session_id: str, store: SessionStore = Depends(get_store)) -> ReportFollowUpResponse:
    try:
        return store.get_report_follow_up(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-follow-up", response_model=ReportFollowUpResponse)
def submit_report_follow_up(
    session_id: str,
    payload: ReportFollowUpRequest,
    store: SessionStore = Depends(get_store),
) -> ReportFollowUpResponse:
    try:
        return store.submit_report_follow_up(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-follow-up/{turn_id}/apply", response_model=SessionSnapshot)
def apply_report_follow_up(
    session_id: str,
    turn_id: str,
    payload: ReportFollowUpApplyRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.apply_report_follow_up(session_id, turn_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-adjust", response_model=SessionSnapshot)
def adjust_report(
    session_id: str,
    payload: ReportStoryboardUpdateRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        snapshot = store.adjust_report(session_id, payload)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/report-qc/rerun", response_model=SessionSnapshot)
def rerun_report_qc(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        snapshot = store.rerun_report_quality_check(session_id)
        store.get_or_build_methodology(session_id)
        return store.get_snapshot(snapshot.session.session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/sessions/{session_id}/refine", response_model=SessionSnapshot)
def refine_report(
    session_id: str,
    payload: RefinementRequest,
    store: SessionStore = Depends(get_store),
) -> SessionSnapshot:
    try:
        return store.refine_report(session_id, payload)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sessions/{session_id}/export/html")
def export_html(session_id: str, store: SessionStore = Depends(get_store)) -> HTMLResponse:
    try:
        html_payload, file_name = store.export_html(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return HTMLResponse(
        content=html_payload,
        headers={"Content-Disposition": f'inline; filename="{file_name}"'},
    )


@router.post("/sessions/{session_id}/export/pdf")
def export_pdf(session_id: str, store: SessionStore = Depends(get_store)) -> FileResponse:
    try:
        file_path, file_name = store.export_pdf(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return FileResponse(
        path=file_path,
        filename=file_name,
        media_type="application/pdf",
    )


@router.post("/sessions/{session_id}/evaluate", response_model=SessionSnapshot)
def run_evaluation(session_id: str, store: SessionStore = Depends(get_store)) -> SessionSnapshot:
    try:
        return store.run_evaluation(session_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Session not found.") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/reference/demo-datasets")
def list_demo_datasets(settings: AppSettings = Depends(get_settings)) -> dict[str, object]:
    return {"datasets": [item.model_dump(mode="json") for item in demo_datasets.list_demo_datasets(settings)]}


@router.get("/reference/templates")
def list_templates() -> dict[str, object]:
    return {"templates": [item.model_dump(mode="json") for item in REPORT_TEMPLATE_DEFINITIONS]}


@router.get("/reference/visual-lint")
def list_visual_lint_rules() -> dict[str, object]:
    return {"rules": [item.model_dump(mode="json") for item in VISUAL_LINT_RULES]}


@router.get("/reference/future-contracts")
def future_contracts() -> dict[str, object]:
    return {
        "report_plan": stub_report_plan("schema-preview").model_dump(mode="json"),
        "computed_report_data": stub_computed_report_data("schema-preview").model_dump(mode="json"),
        "rendered_report": stub_rendered_report("schema-preview").model_dump(mode="json"),
        "provider_configs": [item.model_dump(mode="json") for item in default_provider_configs()],
        "capability_manifest": default_capability_manifest().model_dump(mode="json"),
        "evaluation_results": stub_evaluation_results().model_dump(mode="json"),
    }
