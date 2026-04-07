from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import get_args
from uuid import uuid4

import duckdb

from app.config import AppSettings
from app.models.contracts import (
    AnalysisContextRequest,
    AiRuntimeMetadata,
    AuditMethodologySummary,
    CleanedDatasetVersion,
    ComputedReportData,
    DataQualityRepairPlan,
    DatasetProfile,
    DemoDatasetInfo,
    EvaluationResults,
    IngestionPreview,
    IntentBrief,
    Module1ReadinessSummary,
    Module2RepairSummary,
    ReportIntent,
    ReportIntentDraftRequest,
    ReportBrief,
    ReportContract,
    ReportContractConfirmRequest,
    ReportContractDraftRequest,
    ReportFollowUpApplyRequest,
    ReportFollowUpRequest,
    ReportFollowUpResponse,
    ReportFollowUpTurn,
    ReportSuggestionsRequest,
    ReportGenerationRun,
    ReportGenerationStage,
    ReportStatusSnapshot,
    ReportQualityCheck,
    ReportStoryboard,
    ReportStoryboardConfirmRequest,
    ReportStoryboardUpdateRequest,
    ReadinessDecision,
    RunState,
    RepairExecutionReceipt,
    RefinementRecord,
    RefinementRequest,
    RenderedReport,
    ResidualRiskSummary,
    RepairApprovalRequest,
    ReportPlan,
    SemanticPack,
    SemanticModel,
    SessionSnapshot,
    SessionState,
    SuggestedReportQuestion,
    TransformationLogEntry,
    WorkingLayerSummary,
    WorkingLayerPreview,
    utc_now_iso,
)
from app.services import (
    demo_datasets,
    deterministic_compute,
    evaluation,
    ai_runtime,
    intent,
    methodology,
    profiling,
    repair,
    refinement,
    report_export,
    report_follow_up,
    report_contract_planner,
    report_planning,
    report_quality,
    report_rendering,
    report_writer,
    semantic,
    semantic_pack,
    storage,
)


MODEL_FIELDS = {
    "ingestion_preview": IngestionPreview,
    "semantic_pack": SemanticPack,
    "profile": DatasetProfile,
    "repair_plan": DataQualityRepairPlan,
    "cleaned_dataset": CleanedDatasetVersion,
    "repair_execution_receipt": RepairExecutionReceipt,
    "working_layer_summary": WorkingLayerSummary,
    "working_layer_preview": WorkingLayerPreview,
    "residual_risk_summary": ResidualRiskSummary,
    "modeling_readiness": ReadinessDecision,
    "run_state": RunState,
    "semantic_model": SemanticModel,
    "report_intent": ReportIntent,
    "report_storyboard": ReportStoryboard,
    "report_contract": ReportContract,
    "intent_brief": IntentBrief,
    "report_plan": ReportPlan,
    "report_brief": ReportBrief,
    "report_generation_run": ReportGenerationRun,
    "report_quality_check": ReportQualityCheck,
    "ai_runtime": AiRuntimeMetadata,
    "computed_report_data": ComputedReportData,
    "rendered_report": RenderedReport,
    "evaluation_results": EvaluationResults,
    "methodology": AuditMethodologySummary,
}

SESSION_JSON_COLUMNS = {
    "ingestion_preview_json": "TEXT",
    "semantic_pack_json": "TEXT",
    "profile_json": "TEXT",
    "repair_plan_json": "TEXT",
    "cleaned_dataset_json": "TEXT",
    "transformation_log_json": "TEXT",
    "repair_execution_receipt_json": "TEXT",
    "working_layer_summary_json": "TEXT",
    "working_layer_preview_json": "TEXT",
    "residual_risk_summary_json": "TEXT",
    "modeling_readiness_json": "TEXT",
    "run_state_json": "TEXT",
    "semantic_model_json": "TEXT",
    "report_intent_json": "TEXT",
    "report_storyboard_json": "TEXT",
    "report_contract_json": "TEXT",
    "intent_brief_json": "TEXT",
    "report_plan_json": "TEXT",
    "report_brief_json": "TEXT",
    "report_generation_run_json": "TEXT",
    "report_quality_check_json": "TEXT",
    "ai_runtime_json": "TEXT",
    "computed_report_data_json": "TEXT",
    "rendered_report_json": "TEXT",
    "refinement_history_json": "TEXT",
    "report_follow_up_thread_json": "TEXT",
    "evaluation_results_json": "TEXT",
    "methodology_json": "TEXT",
}

LOCAL_GUIDED_REUSE_ALIGNMENT_THRESHOLD = 80


_REPORT_CONTRACT_JOB_LOCK = threading.Lock()
_REPORT_CONTRACT_JOBS: dict[str, threading.Thread] = {}
_REPORT_GENERATION_JOB_LOCK = threading.Lock()
_REPORT_GENERATION_JOBS: dict[str, tuple[str, threading.Thread]] = {}
_DUCKDB_LOCK = threading.RLock()
_DUCKDB_CONNECTIONS: dict[str, duckdb.DuckDBPyConnection] = {}

REPORT_LOCAL_STALE_SECONDS = 90
REPORT_GENERATION_WALL_CLOCK_SECONDS = 900
REPORT_GENERATION_MAX_RECOVERY_COUNT = 1
REPORT_GENERATION_STARTUP_GRACE_SECONDS = 2
_UNSET = object()
_REPORT_GENERATION_STAGE_VALUES = frozenset(get_args(ReportGenerationStage))
_REPORT_GENERATION_STAGE_ALIASES = {
    "auto_repairing_plan": "repairing_plan",
}
_REPORT_GENERATION_ACTIVE_OPERATION_STAGE_MAP = {
    "interpreting_storyboard": "interpreting_storyboard",
    "compiling_plan": "compiling_plan",
    "computing_metrics": "computing_metrics",
    "drafting_report_brief": "drafting_report_brief",
    "drafting_report_brief_openai": "drafting_report_brief",
    "drafting_report_brief_ollama": "drafting_report_brief",
    "rendering_report": "rendering_report",
    "running_qc": "running_qc",
    "repairing_plan": "repairing_plan",
    "auto_repairing_plan": "repairing_plan",
    "auto_revising": "auto_revising",
    "complete": "complete",
    "blocked": "blocked",
}


def _report_contract_job_running(session_id: str) -> bool:
    with _REPORT_CONTRACT_JOB_LOCK:
        job = _REPORT_CONTRACT_JOBS.get(session_id)
        if job and job.is_alive():
            return True
        if job and not job.is_alive():
            _REPORT_CONTRACT_JOBS.pop(session_id, None)
        return False


def _register_report_contract_job(session_id: str, worker: threading.Thread) -> None:
    with _REPORT_CONTRACT_JOB_LOCK:
        _REPORT_CONTRACT_JOBS[session_id] = worker


def _clear_report_contract_job(session_id: str) -> None:
    with _REPORT_CONTRACT_JOB_LOCK:
        _REPORT_CONTRACT_JOBS.pop(session_id, None)


def _report_generation_job_running(session_id: str) -> bool:
    with _REPORT_GENERATION_JOB_LOCK:
        record = _REPORT_GENERATION_JOBS.get(session_id)
        if record:
            worker = record[1]
            if worker.is_alive() or worker.ident is None:
                return True
            _REPORT_GENERATION_JOBS.pop(session_id, None)
        return False


def _register_report_generation_job(session_id: str, generation_token: str, worker: threading.Thread) -> None:
    with _REPORT_GENERATION_JOB_LOCK:
        _REPORT_GENERATION_JOBS[session_id] = (generation_token, worker)


def _clear_report_generation_job(session_id: str, generation_token: str | None = None) -> None:
    with _REPORT_GENERATION_JOB_LOCK:
        record = _REPORT_GENERATION_JOBS.get(session_id)
        if record is None:
            return
        if generation_token is None or record[0] == generation_token:
            _REPORT_GENERATION_JOBS.pop(session_id, None)


def _report_generation_worker_alive(session_id: str, generation_token: str | None = None) -> bool:
    with _REPORT_GENERATION_JOB_LOCK:
        record = _REPORT_GENERATION_JOBS.get(session_id)
        if record is None:
            return False
        if generation_token is not None and record[0] != generation_token:
            return False
        worker = record[1]
        if worker.is_alive():
            return True
        if worker.ident is None:
            return False
        _REPORT_GENERATION_JOBS.pop(session_id, None)
        return False


def _report_generation_worker_started(session_id: str, generation_token: str | None = None) -> bool:
    with _REPORT_GENERATION_JOB_LOCK:
        record = _REPORT_GENERATION_JOBS.get(session_id)
        if record is None:
            return False
        if generation_token is not None and record[0] != generation_token:
            return False
        return record[1].ident is not None


def _parse_iso(timestamp: str | None) -> datetime | None:
    if not timestamp:
        return None
    return datetime.fromisoformat(timestamp.replace("Z", "+00:00")).astimezone(timezone.utc)


def _iso_after_seconds(timestamp: str, seconds: float) -> str:
    base = _parse_iso(timestamp)
    if base is None:
        return utc_now_iso()
    return (base + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _canonicalize_report_generation_active_operation(active_operation: str | None) -> str | None:
    if active_operation is None:
        return None
    return _REPORT_GENERATION_STAGE_ALIASES.get(active_operation, active_operation)


def _canonicalize_report_generation_stage(
    current_stage: str | None,
    *,
    active_operation: str | None = None,
) -> str | None:
    if current_stage is not None:
        normalized_stage = _REPORT_GENERATION_STAGE_ALIASES.get(current_stage, current_stage)
        if normalized_stage in _REPORT_GENERATION_STAGE_VALUES:
            return normalized_stage
    normalized_operation = _canonicalize_report_generation_active_operation(active_operation)
    if normalized_operation is None:
        return None
    mapped_stage = _REPORT_GENERATION_ACTIVE_OPERATION_STAGE_MAP.get(normalized_operation)
    if mapped_stage in _REPORT_GENERATION_STAGE_VALUES:
        return mapped_stage
    return None


@contextmanager
def _shared_duckdb_connection(path: Path):
    connection_key = str(path.resolve())
    with _DUCKDB_LOCK:
        connection = _DUCKDB_CONNECTIONS.get(connection_key)
        if connection is None:
            connection = duckdb.connect(connection_key)
            _DUCKDB_CONNECTIONS[connection_key] = connection
        yield connection

SESSION_SCALAR_COLUMNS = {
    "preferred_domain": "TEXT DEFAULT 'auto'",
    "domain_locked_by_user": "INTEGER DEFAULT 0",
    "selected_sheet": "TEXT",
    "supporting_sheets_json": "TEXT DEFAULT '[]'",
    "semantic_pack_name": "TEXT",
    "semantic_pack_path": "TEXT",
    "semantic_pack_cache_path": "TEXT",
}


def _preview_available_columns(preview: WorkingLayerPreview) -> list[str]:
    ordered: list[str] = []
    for row in preview.rows:
        for column in row.values.keys():
            if column not in ordered:
                ordered.append(column)
    for column in preview.visible_columns:
        if column not in ordered:
            ordered.append(column)
    return ordered


def _derive_visible_preview_columns(
    preview: WorkingLayerPreview,
    filtered_rows,
    *,
    action_id: str | None,
    field_name: str | None,
    receipt: RepairExecutionReceipt | None,
) -> list[str]:
    available_columns = _preview_available_columns(preview)
    if not available_columns:
        return preview.visible_columns

    required: list[str] = []

    def add_required(column: str | None) -> None:
        if column and column in available_columns and column not in required:
            required.append(column)

    add_required(field_name)
    if action_id and receipt is not None:
        for entry in receipt.entries:
            if entry.action_id == action_id:
                add_required(entry.field_name)
    for row in filtered_rows:
        for column in row.changed_fields:
            add_required(column)

    ordered_columns: list[str] = list(required)
    for column in preview.visible_columns:
        if column not in ordered_columns and column in available_columns:
            ordered_columns.append(column)
    for column in available_columns:
        if column not in ordered_columns:
            ordered_columns.append(column)

    column_limit = max(len(required), repair.WORKING_LAYER_PREVIEW_VISIBLE_COLUMNS)
    return ordered_columns[:column_limit]


def _build_readiness_summary(
    state: SessionState,
    *,
    ingestion_preview: IngestionPreview | None,
    profile: DatasetProfile | None,
    semantic_model: SemanticModel | None,
    run_state: RunState | None,
) -> Module1ReadinessSummary | None:
    if ingestion_preview is None and profile is None:
        return None

    dataset_name = profile.dataset_name if profile is not None else state.dataset_name
    selected_sheet = state.selected_sheet or (ingestion_preview.selected_sheet if ingestion_preview is not None else None)
    selected_sheet_preview = (
        next(
            (sheet for sheet in ingestion_preview.available_sheets if sheet.name == selected_sheet),
            None,
        )
        if ingestion_preview is not None and selected_sheet
        else None
    )
    resolved_domain = profile.resolved_domain if profile is not None else None
    resolved_entity = (
        semantic_model.entity_name
        if semantic_model is not None
        else profile.resolved_entity
        if profile is not None
        else None
    )
    row_count = profile.row_count if profile is not None else selected_sheet_preview.row_count if selected_sheet_preview is not None else None
    column_count = (
        profile.column_count if profile is not None else selected_sheet_preview.column_count if selected_sheet_preview is not None else None
    )

    if ingestion_preview is not None and ingestion_preview.blocked:
        readiness_status = "blocked"
    elif profile is not None:
        readiness_status = profile.readiness_decision.status
    elif run_state is not None and run_state.status == "blocked":
        readiness_status = "blocked"
    elif ingestion_preview is not None and ingestion_preview.parse_warnings:
        readiness_status = "ready_with_caveats"
    else:
        readiness_status = "ready"

    key_risks = list(
        dict.fromkeys(
            [
                *(profile.readiness_decision.reasons if profile is not None else []),
                *(ingestion_preview.parse_warnings[:4] if ingestion_preview is not None else []),
                *((run_state.detail or [])[:3] if run_state is not None and run_state.status == "blocked" else []),
            ]
        )
    )[:6]
    promising_signals = list(
        dict.fromkeys(
            [
                *(profile.operator_brief[:4] if profile is not None else []),
                *(
                    [profile.domain_resolution_summary]
                    if profile is not None and profile.domain_resolution_summary
                    else []
                ),
                *(
                    [f"Selected sheet: {selected_sheet}."]
                    if selected_sheet
                    else []
                ),
            ]
        )
    )[:6]
    conclusion_map = {
        "ready": "The dataset is ready to move into repair planning.",
        "ready_with_caveats": "The dataset is usable, but the issues below should stay visible through repair and trust.",
        "needs_review": "The dataset is understood well enough to continue, but it still needs operator review before Module 2 decisions are safe.",
        "blocked": "The current workbook selection is blocked and needs a different sheet, lens, or a profile retry before the workflow can continue.",
    }

    return Module1ReadinessSummary(
        dataset_name=dataset_name,
        selected_sheet=selected_sheet,
        resolved_domain=resolved_domain,
        resolved_entity=resolved_entity,
        row_count=row_count,
        column_count=column_count,
        readiness_status=readiness_status,
        conclusion=conclusion_map[readiness_status],
        key_risks=key_risks,
        promising_signals=promising_signals,
    )


def _build_repair_summary(
    *,
    repair_plan: DataQualityRepairPlan | None,
    repair_execution_receipt: RepairExecutionReceipt | None,
    working_layer_summary: WorkingLayerSummary | None,
    residual_risk_summary: ResidualRiskSummary | None,
    modeling_readiness: ReadinessDecision | None,
) -> Module2RepairSummary | None:
    if (
        repair_plan is None
        and repair_execution_receipt is None
        and working_layer_summary is None
        and residual_risk_summary is None
        and modeling_readiness is None
    ):
        return None

    actions = repair_plan.actions if repair_plan is not None else []
    auto_apply_count = len([action for action in actions if not action.requires_review])
    review_actions = [action for action in actions if action.requires_review]
    approved_count = len(
        [
            entry
            for entry in (repair_execution_receipt.entries if repair_execution_receipt is not None else [])
            if entry.status == "applied"
        ]
    )
    deferred_count = len(
        [
            entry
            for entry in (repair_execution_receipt.entries if repair_execution_receipt is not None else [])
            if entry.status == "deferred"
        ]
    )
    working_layer_ready = bool(working_layer_summary and repair_execution_receipt and modeling_readiness)
    modeling_status = modeling_readiness.status if modeling_readiness is not None else "needs_review"
    if working_layer_ready:
        next_action = "Continue to Module 3 and define the report."
    elif repair_plan is not None:
        next_action = "Review the repair recommendations and build the working layer once."
    else:
        next_action = "Build or retry the repair strategy before Module 3."

    what_executes_now = list(
        dict.fromkeys(
            [
                *(repair_execution_receipt.summary[:4] if repair_execution_receipt is not None else []),
                *(
                    [f"{auto_apply_count} deterministic repair{'s' if auto_apply_count != 1 else ''} can auto-apply."]
                    if auto_apply_count > 0
                    else []
                ),
                *(
                    [f"{len(review_actions)} review-required repair{'s' if len(review_actions) != 1 else ''} need operator decisions."]
                    if repair_execution_receipt is None and review_actions
                    else []
                ),
            ]
        )
    )[:6]
    residual_risks = list(
        dict.fromkeys(
            [
                *(residual_risk_summary.summary[:4] if residual_risk_summary is not None else []),
                *(
                    [f"{item.title}: {item.description}" for item in residual_risk_summary.items[:4]]
                    if residual_risk_summary is not None
                    else []
                ),
            ]
        )
    )[:6]
    check_taxonomy = list(
        dict.fromkeys(
            [
                action.category.replace("_", " ").title()
                for action in actions
                if action.category
            ]
        )
    )[:8]

    return Module2RepairSummary(
        auto_apply_count=auto_apply_count,
        review_required_count=len(review_actions),
        approved_count=approved_count,
        deferred_count=deferred_count,
        working_layer_ready=working_layer_ready,
        modeling_readiness_status=modeling_status,
        next_action=next_action,
        what_executes_now=what_executes_now,
        residual_risks=residual_risks,
        check_taxonomy=check_taxonomy,
    )


class SessionStore:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.settings.ensure_directories()
        self._init_sqlite()
        self._init_duckdb()

    @contextmanager
    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.settings.sqlite_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _init_sqlite(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                  id TEXT PRIMARY KEY,
                  stage TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL,
                  dataset_name TEXT,
                  upload_name TEXT,
                  preferred_domain TEXT DEFAULT 'auto',
                  domain_locked_by_user INTEGER DEFAULT 0,
                  selected_sheet TEXT,
                  supporting_sheets_json TEXT DEFAULT '[]',
                  raw_upload_path TEXT,
                  ingestion_preview_json TEXT,
                  profile_json TEXT,
                  repair_plan_json TEXT,
                  cleaned_dataset_json TEXT,
                  transformation_log_json TEXT,
                  repair_execution_receipt_json TEXT,
                  working_layer_summary_json TEXT,
                  residual_risk_summary_json TEXT,
                  modeling_readiness_json TEXT,
                  run_state_json TEXT,
                  semantic_model_json TEXT,
                  report_contract_json TEXT,
                  intent_brief_json TEXT,
                  report_plan_json TEXT,
                  computed_report_data_json TEXT,
                  rendered_report_json TEXT,
                  methodology_json TEXT
                )
                """
            )
            existing_columns = {
                str(row["name"])
                for row in connection.execute("PRAGMA table_info(sessions)").fetchall()
            }
            for column_name, column_type in SESSION_JSON_COLUMNS.items():
                if column_name not in existing_columns:
                    connection.execute(f"ALTER TABLE sessions ADD COLUMN {column_name} {column_type}")
            for column_name, column_type in SESSION_SCALAR_COLUMNS.items():
                if column_name not in existing_columns:
                    connection.execute(f"ALTER TABLE sessions ADD COLUMN {column_name} {column_type}")

    def _init_duckdb(self) -> None:
        with _shared_duckdb_connection(self.settings.duckdb_path) as connection:
            connection.execute("CREATE SCHEMA IF NOT EXISTS report_builder")

    def _artifact_reset_fields(self) -> dict[str, str | None]:
        return {
            "profile_json": None,
            "repair_plan_json": None,
            "cleaned_dataset_json": None,
            "transformation_log_json": "[]",
            "repair_execution_receipt_json": None,
            "working_layer_summary_json": None,
            "working_layer_preview_json": None,
            "residual_risk_summary_json": None,
            "modeling_readiness_json": None,
            "semantic_model_json": None,
            "report_intent_json": None,
            "report_storyboard_json": None,
            "report_contract_json": None,
            "intent_brief_json": None,
            "report_plan_json": None,
            "report_brief_json": None,
            "report_generation_run_json": None,
            "report_quality_check_json": None,
            "ai_runtime_json": ai_runtime.launcher_runtime_from_env().model_dump_json(),
            "computed_report_data_json": None,
            "rendered_report_json": None,
            "refinement_history_json": "[]",
            "report_follow_up_thread_json": "[]",
            "evaluation_results_json": None,
            "methodology_json": None,
        }

    def _analysis_context_reset_fields(self) -> dict[str, str | None]:
        reset = self._artifact_reset_fields()
        reset["methodology_json"] = None
        return reset

    def create_session(self) -> SessionState:
        session_id = uuid4().hex
        timestamp = utc_now_iso()
        launcher_runtime = ai_runtime.launcher_runtime_from_env()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO sessions (
                  id,
                  stage,
                  created_at,
                  updated_at,
                  preferred_domain,
                  domain_locked_by_user,
                  selected_sheet,
                  supporting_sheets_json,
                  transformation_log_json,
                  ai_runtime_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    "created",
                    timestamp,
                    timestamp,
                    "auto",
                    0,
                    None,
                    "[]",
                    "[]",
                    launcher_runtime.model_dump_json(),
                ),
            )
        return self.get_state(session_id)

    def get_row(self, session_id: str) -> sqlite3.Row:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise KeyError(session_id)
        return row

    def update_fields(self, session_id: str, **values: str | None) -> SessionState:
        if not values:
            return self.get_state(session_id)
        assignments = ", ".join(f"{column} = ?" for column in values)
        parameters = list(values.values()) + [utc_now_iso(), session_id]
        with self._connect() as connection:
            connection.execute(
                f"UPDATE sessions SET {assignments}, updated_at = ? WHERE id = ?",
                parameters,
            )
        return self.get_state(session_id)

    def get_state(self, session_id: str) -> SessionState:
        row = self.get_row(session_id)
        return SessionState(
            session_id=row["id"],
            stage=row["stage"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            dataset_name=row["dataset_name"],
            upload_name=row["upload_name"],
            preferred_domain=row["preferred_domain"] or "auto",
            domain_locked_by_user=bool(row["domain_locked_by_user"]),
            selected_sheet=row["selected_sheet"],
            supporting_sheets=json.loads(row["supporting_sheets_json"] or "[]"),
            raw_upload_available=bool(row["raw_upload_path"]),
            cleaned_dataset_available=bool(row["cleaned_dataset_json"]),
            semantic_pack_name=row["semantic_pack_name"],
            semantic_pack_available=bool(row["semantic_pack_json"]),
        )

    def _blocked_report_generation_run_from_payload(
        self,
        session_id: str,
        *,
        raw_payload: dict[str, object] | None,
        reason: str,
    ) -> ReportGenerationRun:
        safe_payload = raw_payload or {}
        existing_detail = safe_payload.get("detail") if isinstance(safe_payload.get("detail"), list) else []
        detail_items = [str(item) for item in existing_detail if isinstance(item, str)]
        existing_issues = safe_payload.get("issues") if isinstance(safe_payload.get("issues"), list) else []
        issue_items = [str(item) for item in existing_issues if isinstance(item, str)]
        preferred_provider = safe_payload.get("preferred_provider") if isinstance(safe_payload.get("preferred_provider"), str) else None
        preferred_model = safe_payload.get("preferred_model") if isinstance(safe_payload.get("preferred_model"), str) else None
        effective_provider = safe_payload.get("effective_provider") if isinstance(safe_payload.get("effective_provider"), str) else None
        effective_model = safe_payload.get("effective_model") if isinstance(safe_payload.get("effective_model"), str) else None
        fallback_reason = safe_payload.get("fallback_reason") if isinstance(safe_payload.get("fallback_reason"), str) else None
        retry_hint = safe_payload.get("retry_hint") if isinstance(safe_payload.get("retry_hint"), str) else None
        runtime_event = safe_payload.get("runtime_event") if isinstance(safe_payload.get("runtime_event"), str) else None
        active_operation = safe_payload.get("active_operation") if isinstance(safe_payload.get("active_operation"), str) else None
        generation_token = safe_payload.get("generation_token") if isinstance(safe_payload.get("generation_token"), str) else None
        started_at = safe_payload.get("started_at") if isinstance(safe_payload.get("started_at"), str) else None
        attempt_started_at = safe_payload.get("attempt_started_at") if isinstance(safe_payload.get("attempt_started_at"), str) else None
        attempt_deadline_at = safe_payload.get("attempt_deadline_at") if isinstance(safe_payload.get("attempt_deadline_at"), str) else None
        retry_attempts = safe_payload.get("retry_attempts") if isinstance(safe_payload.get("retry_attempts"), int) else 0
        attempt_number = safe_payload.get("attempt_number") if isinstance(safe_payload.get("attempt_number"), int) else 0
        recovery_count = safe_payload.get("recovery_count") if isinstance(safe_payload.get("recovery_count"), int) else 0

        return ReportGenerationRun(
            session_id=session_id,
            status="blocked",
            current_stage="blocked",
            detail=list(dict.fromkeys([reason, *detail_items]))[:4],
            started_at=started_at,
            completed_at=utc_now_iso(),
            issues=list(dict.fromkeys([reason, *issue_items]))[:4],
            preferred_provider=preferred_provider,
            preferred_model=preferred_model,
            effective_provider=effective_provider,
            effective_model=effective_model,
            fallback_reason=fallback_reason,
            retry_hint=retry_hint or "Retry report generation after refreshing the session.",
            retry_attempts=retry_attempts,
            runtime_event=runtime_event or "Recovered an invalid persisted report-generation state from storage.",
            last_progress_at=utc_now_iso(),
            last_stage_change_at=utc_now_iso(),
            last_runtime_event_at=utc_now_iso(),
            active_operation=active_operation,
            attempt_number=attempt_number,
            attempt_started_at=attempt_started_at,
            attempt_deadline_at=attempt_deadline_at,
            generation_token=generation_token,
            recovery_count=recovery_count,
            stale_reason=reason,
            watchdog_status="blocked",
        )

    def _normalize_report_generation_run_row(self, session_id: str, row: sqlite3.Row) -> tuple[sqlite3.Row, ReportGenerationRun | None]:
        payload = row["report_generation_run_json"]
        if not payload:
            return row, None

        raw_payload: dict[str, object] | None = None
        try:
            decoded_payload = json.loads(payload)
        except json.JSONDecodeError:
            normalized_run = self._blocked_report_generation_run_from_payload(
                session_id,
                raw_payload=None,
                reason="Recovered an unreadable persisted report-generation state from storage.",
            )
            self.update_fields(
                session_id,
                report_generation_run_json=normalized_run.model_dump_json(),
                methodology_json=None,
                stage="report_generation_blocked",
            )
            return self.get_row(session_id), normalized_run

        if not isinstance(decoded_payload, dict):
            normalized_run = self._blocked_report_generation_run_from_payload(
                session_id,
                raw_payload=None,
                reason="Recovered an invalid persisted report-generation payload from storage.",
            )
            self.update_fields(
                session_id,
                report_generation_run_json=normalized_run.model_dump_json(),
                methodology_json=None,
                stage="report_generation_blocked",
            )
            return self.get_row(session_id), normalized_run

        raw_payload = dict(decoded_payload)
        normalized_payload = dict(raw_payload)
        normalized_payload["session_id"] = session_id

        normalized_operation = _canonicalize_report_generation_active_operation(
            normalized_payload.get("active_operation") if isinstance(normalized_payload.get("active_operation"), str) else None
        )
        if normalized_operation is not None:
            normalized_payload["active_operation"] = normalized_operation

        raw_stage = normalized_payload.get("current_stage") if isinstance(normalized_payload.get("current_stage"), str) else None
        normalized_stage = _canonicalize_report_generation_stage(raw_stage, active_operation=normalized_operation)

        if normalized_stage is not None:
            normalized_payload["current_stage"] = normalized_stage
        else:
            reason = (
                f"Recovered an invalid persisted report-generation stage from storage: {raw_stage}."
                if raw_stage
                else "Recovered a report-generation state with a missing public stage from storage."
            )
            normalized_run = self._blocked_report_generation_run_from_payload(
                session_id,
                raw_payload=normalized_payload,
                reason=reason,
            )
            self.update_fields(
                session_id,
                report_generation_run_json=normalized_run.model_dump_json(),
                methodology_json=None,
                stage="report_generation_blocked",
            )
            return self.get_row(session_id), normalized_run

        try:
            normalized_run = ReportGenerationRun.model_validate(normalized_payload)
        except Exception:
            normalized_run = self._blocked_report_generation_run_from_payload(
                session_id,
                raw_payload=normalized_payload,
                reason="Recovered an invalid persisted report-generation state from storage.",
            )
            self.update_fields(
                session_id,
                report_generation_run_json=normalized_run.model_dump_json(),
                methodology_json=None,
                stage="report_generation_blocked",
            )
            return self.get_row(session_id), normalized_run

        if (
            normalized_run.status == "running"
            and row["computed_report_data_json"]
            and row["report_brief_json"]
            and row["report_quality_check_json"]
            and row["rendered_report_json"]
        ):
            normalized_run = normalized_run.model_copy(
                update={
                    "status": "complete",
                    "current_stage": "complete",
                    "completed_at": normalized_run.completed_at or utc_now_iso(),
                    "detail": ["Report generation completed.", "Recovered completion state from persisted report outputs."],
                    "active_operation": "complete",
                    "attempt_number": 0,
                    "attempt_started_at": None,
                    "attempt_deadline_at": None,
                    "stale_reason": None,
                    "watchdog_status": "healthy",
                }
            )
            self.update_fields(
                session_id,
                report_generation_run_json=normalized_run.model_dump_json(),
                stage="report_generated",
            )
            return self.get_row(session_id), normalized_run

        normalized_json = normalized_run.model_dump_json()
        if payload != normalized_json:
            self.update_fields(
                session_id,
                report_generation_run_json=normalized_json,
                methodology_json=None,
            )
            return self.get_row(session_id), normalized_run

        return row, normalized_run

    def _deserialize(self, row: sqlite3.Row, key: str):
        payload = row[f"{key}_json"]
        model_cls = MODEL_FIELDS.get(key)
        if model_cls is None or not payload:
            return None
        return model_cls.model_validate_json(payload)

    def _current_ai_runtime(self, row: sqlite3.Row) -> AiRuntimeMetadata:
        persisted = self._deserialize(row, "ai_runtime")
        return ai_runtime.overlay_launcher_runtime(persisted)

    def _persist_ai_runtime(self, session_id: str, runtime: AiRuntimeMetadata) -> AiRuntimeMetadata:
        self.update_fields(session_id, ai_runtime_json=runtime.model_dump_json())
        return runtime

    def _record_ai_runtime_usage(
        self,
        session_id: str,
        *,
        module_key: str,
        provider: str | None,
        model: str | None,
        desired_provider: str | None = None,
        desired_model: str | None = None,
        fallback_reason: str | None = None,
        retry_hint: str | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        total_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
        note: str | None = None,
    ) -> AiRuntimeMetadata:
        row = self.get_row(session_id)
        current_runtime = ai_runtime.overlay_launcher_runtime(self._deserialize(row, "ai_runtime"))
        usage = None
        if input_tokens is not None or output_tokens is not None or total_tokens is not None:
            usage = ai_runtime.OpenAiUsage(
                input_tokens=max(input_tokens or 0, 0),
                output_tokens=max(output_tokens or 0, 0),
                total_tokens=max(total_tokens or ((input_tokens or 0) + (output_tokens or 0)), 0),
            )
        next_runtime = ai_runtime.merge_module_usage(
            current_runtime,
            module_key=module_key,
            provider=provider,
            model=model,
            desired_provider=desired_provider,
            desired_model=desired_model,
            fallback_reason=fallback_reason,
            retry_hint=retry_hint,
            usage=usage,
            cost_usd=estimated_cost_usd,
            note=note,
        )
        self.update_fields(session_id, ai_runtime_json=next_runtime.model_dump_json())
        return next_runtime

    def _record_report_brief_usage(
        self,
        session_id: str,
        report_brief: ReportBrief | None,
        *,
        note: str,
    ) -> None:
        if report_brief is None:
            return
        self._record_ai_runtime_usage(
            session_id,
            module_key="module4",
            provider=report_brief.strategy_provider,
            model=report_brief.strategy_model,
            desired_provider=report_brief.preferred_strategy_provider,
            desired_model=report_brief.preferred_strategy_model,
            fallback_reason=report_brief.strategy_fallback_reason,
            retry_hint=report_brief.strategy_retry_hint,
            input_tokens=report_brief.strategy_input_tokens,
            output_tokens=report_brief.strategy_output_tokens,
            total_tokens=report_brief.strategy_total_tokens,
            estimated_cost_usd=report_brief.strategy_estimated_cost_usd,
            note=note,
        )

    def _default_run_state(self, session_id: str, *, module1_status: str = "idle") -> RunState:
        status = "blocked" if module1_status == "blocked" else "running" if module1_status == "uploaded" else "idle"
        return RunState(
            session_id=session_id,
            module="upload",
            status=status,  # type: ignore[arg-type]
            module1_status=module1_status,  # type: ignore[arg-type]
            repair_strategy_status="pending",
            repair_execution_status="pending",
            report_contract_status="pending",
        )

    def _derive_run_state(
        self,
        row: sqlite3.Row,
        *,
        report_generation_run: ReportGenerationRun | None = None,
    ) -> RunState:
        persisted = self._deserialize(row, "run_state")
        if persisted is not None:
            return persisted

        session_id = row["id"]
        ingestion_preview = self._deserialize(row, "ingestion_preview")
        profile = self._deserialize(row, "profile")
        repair_plan = self._deserialize(row, "repair_plan")
        cleaned_dataset = self._deserialize(row, "cleaned_dataset")
        receipt = self._deserialize(row, "repair_execution_receipt")
        working_layer_summary = self._deserialize(row, "working_layer_summary")
        modeling_readiness = self._deserialize(row, "modeling_readiness")
        report_intent = self._deserialize(row, "report_intent")
        report_storyboard = self._deserialize(row, "report_storyboard")
        report_contract = self._deserialize(row, "report_contract")
        report_plan = self._deserialize(row, "report_plan")
        report_brief = self._deserialize(row, "report_brief")
        if report_generation_run is None:
            row, report_generation_run = self._normalize_report_generation_run_row(str(row["id"]), row)
        rendered_report = self._deserialize(row, "rendered_report")

        module1_status = "idle"
        if ingestion_preview is not None:
            module1_status = "blocked" if ingestion_preview.blocked else "uploaded"
        if profile is not None:
            module1_status = "profiled"

        repair_strategy_status = "pending"
        if repair_plan is not None:
            repair_strategy_status = repair_plan.strategy_status

        repair_execution_status = "pending"
        if cleaned_dataset and receipt and working_layer_summary and modeling_readiness:
            repair_execution_status = "ready" if modeling_readiness.status == "ready" else "needs_retry"
        elif cleaned_dataset or receipt or working_layer_summary:
            repair_execution_status = "needs_retry"

        report_contract_status = "pending"
        if report_storyboard is not None:
            report_contract_status = report_storyboard.status
        elif report_intent is not None:
            report_contract_status = report_intent.status
        elif report_contract is not None:
            report_contract_status = report_contract.status

        last_error = None
        retry_hint = None
        detail: list[str] = []
        if module1_status == "uploaded" and profile is None and row["raw_upload_path"]:
            retry_hint = "Open the profile step and retry analysis after confirming the workbook sheet."
        if repair_plan is not None and repair_strategy_status == "blocked":
            retry_hint = "Review the strategist output and blocked repair items before retrying."
            detail.extend(repair_plan.warnings[:3])
        if cleaned_dataset and not receipt:
            last_error = "The working layer is incomplete because the proof receipt is missing."
            retry_hint = "Re-run repair approval so the receipt and working layer summary can be regenerated."
        if ingestion_preview is not None:
            detail.extend(ingestion_preview.parse_warnings[:3])
        if report_storyboard is not None:
            detail.extend(report_storyboard.quality_notes[:2])
        elif report_intent is not None:
            detail.extend(report_intent.quality_notes[:2])
        elif report_contract is not None:
            detail.extend(report_contract.quality_notes[:2])

        module = "upload"
        status = "idle"
        if last_error:
            status = "needs_retry"
        elif report_generation_run is not None and report_generation_run.status in {"running", "blocked"}:
            module = "report"
            status = "running" if report_generation_run.status == "running" else "blocked"
            last_error = (
                report_generation_run.issues[0]
                if row["stage"] == "report_generation_blocked" and report_generation_run.issues
                else None
            )
            retry_hint = (
                (
                    report_generation_run.retry_hint
                    or (report_brief.strategy_retry_hint if report_brief is not None else None)
                    or "Retry report generation after adjusting the storyboard or correcting invalid metrics."
                )
                if report_generation_run.status == "blocked"
                else retry_hint
            )
            detail.extend(report_generation_run.detail[:3])
        elif rendered_report is not None or report_plan is not None:
            module = "report"
            status = "complete" if rendered_report is not None else "running"
        elif report_storyboard is not None or report_intent is not None or report_contract is not None:
            module = "contract"
            active_contract_status = report_storyboard.status if report_storyboard is not None else report_intent.status if report_intent is not None else report_contract.status
            if active_contract_status == "blocked":
                status = "blocked"
                retry_hint = retry_hint or (
                    report_intent.strategy_retry_hint
                    if report_intent is not None and report_intent.strategy_retry_hint
                    else report_contract.strategy_retry_hint
                    if report_contract is not None and report_contract.strategy_retry_hint
                    else "Retry report-contract drafting after the planner is available."
                )
            elif active_contract_status == "drafting":
                status = "running"
            elif active_contract_status == "needs_input":
                status = "needs_retry"
                retry_hint = retry_hint or "Answer the follow-up questions or confirm the draft to continue."
            else:
                status = "complete"
        elif repair_execution_status in {"ready", "needs_retry", "blocked"} or repair_plan is not None:
            module = "repair"
            if repair_execution_status == "ready":
                status = "complete"
            elif repair_execution_status == "needs_retry":
                status = "needs_retry"
            elif repair_execution_status == "blocked":
                status = "blocked"
            elif repair_strategy_status == "blocked":
                status = "blocked"
            elif repair_strategy_status == "needs_retry":
                status = "needs_retry"
            else:
                status = "running"
        elif module1_status == "profiled":
            module = "upload"
            status = "complete"
        elif module1_status == "uploaded":
            module = "upload"
            status = "running"
        elif module1_status == "blocked":
            module = "upload"
            status = "blocked"

        return RunState(
            session_id=session_id,
            module=module,  # type: ignore[arg-type]
            status=status,  # type: ignore[arg-type]
            module1_status=module1_status,  # type: ignore[arg-type]
            repair_strategy_status=repair_strategy_status,  # type: ignore[arg-type]
            repair_execution_status=repair_execution_status,  # type: ignore[arg-type]
            report_contract_status=report_contract_status,  # type: ignore[arg-type]
            last_error=last_error,
            retry_hint=retry_hint,
            detail=list(dict.fromkeys(detail))[:6],
        )

    def _persist_run_state(
        self,
        session_id: str,
        *,
        module: str | None = None,
        status: str | None = None,
        module1_status: str | None = None,
        repair_strategy_status: str | None = None,
        repair_execution_status: str | None = None,
        report_contract_status: str | None = None,
        progress_phase: str | None | object = _UNSET,
        started_at: str | None = None,
        last_error: str | None = None,
        retry_hint: str | None = None,
        detail: list[str] | None = None,
        expected_generation_token: str | None = None,
    ) -> RunState:
        row, current_report_run = self._normalize_report_generation_run_row(session_id, self.get_row(session_id))
        if expected_generation_token is not None:
            if current_report_run and current_report_run.generation_token != expected_generation_token:
                return self._derive_run_state(row, report_generation_run=current_report_run)
        current = self._derive_run_state(row, report_generation_run=current_report_run)
        next_state = current.model_copy(
            update={
                "module": module or current.module,
                "status": status or current.status,
                "module1_status": module1_status or current.module1_status,
                "repair_strategy_status": repair_strategy_status or current.repair_strategy_status,
                "repair_execution_status": repair_execution_status or current.repair_execution_status,
                "report_contract_status": report_contract_status or current.report_contract_status,
                "progress_phase": progress_phase if progress_phase is not _UNSET else current.progress_phase,
                "started_at": started_at if started_at is not None else current.started_at,
                "last_error": last_error,
                "retry_hint": retry_hint,
                "detail": detail if detail is not None else current.detail,
            }
        )
        self.update_fields(session_id, run_state_json=next_state.model_dump_json())
        return next_state

    def get_snapshot(self, session_id: str) -> SessionSnapshot:
        row = self._reconcile_report_generation_watchdog(session_id, self.get_row(session_id))
        row, report_generation_run = self._normalize_report_generation_run_row(session_id, row)
        transform_payload = json.loads(row["transformation_log_json"] or "[]")
        transformation_log = [TransformationLogEntry.model_validate(item) for item in transform_payload]
        state = self.get_state(session_id)
        run_state = self._derive_run_state(row, report_generation_run=report_generation_run)
        ingestion_preview = self._deserialize(row, "ingestion_preview")
        semantic_pack_payload = self._deserialize(row, "semantic_pack")
        profile = self._deserialize(row, "profile")
        repair_plan = self._deserialize(row, "repair_plan")
        repair_execution_receipt = self._deserialize(row, "repair_execution_receipt")
        working_layer_summary = self._deserialize(row, "working_layer_summary")
        working_layer_preview = self._deserialize(row, "working_layer_preview")
        residual_risk_summary = self._deserialize(row, "residual_risk_summary")
        modeling_readiness = self._deserialize(row, "modeling_readiness")
        semantic_model = self._deserialize(row, "semantic_model")
        report_follow_up_thread = [
            ReportFollowUpTurn.model_validate(item)
            for item in json.loads(row["report_follow_up_thread_json"] or "[]")
        ]
        return SessionSnapshot(
            session=state,
            ingestion_preview=ingestion_preview,
            semantic_pack=semantic_pack_payload,
            run_state=run_state,
            readiness_summary=_build_readiness_summary(
                state,
                ingestion_preview=ingestion_preview,
                profile=profile,
                semantic_model=semantic_model,
                run_state=run_state,
            ),
            profile=profile,
            repair_plan=repair_plan,
            cleaned_dataset=self._deserialize(row, "cleaned_dataset"),
            transformation_log=transformation_log,
            repair_execution_receipt=repair_execution_receipt,
            working_layer_summary=working_layer_summary,
            working_layer_preview=working_layer_preview,
            repair_summary=_build_repair_summary(
                repair_plan=repair_plan,
                repair_execution_receipt=repair_execution_receipt,
                working_layer_summary=working_layer_summary,
                residual_risk_summary=residual_risk_summary,
                modeling_readiness=modeling_readiness,
            ),
            residual_risk_summary=residual_risk_summary,
            modeling_readiness=modeling_readiness,
            semantic_model=semantic_model,
            report_intent=self._deserialize(row, "report_intent"),
            report_storyboard=self._deserialize(row, "report_storyboard"),
            report_contract=self._deserialize(row, "report_contract"),
            intent_brief=self._deserialize(row, "intent_brief"),
            report_plan=self._deserialize(row, "report_plan"),
            report_brief=self._deserialize(row, "report_brief"),
            report_generation_run=report_generation_run,
            report_quality_check=self._deserialize(row, "report_quality_check"),
            ai_runtime=self._deserialize(row, "ai_runtime"),
            computed_report_data=self._deserialize(row, "computed_report_data"),
            rendered_report=self._deserialize(row, "rendered_report"),
            refinement_history=[
                RefinementRecord.model_validate(item)
                for item in json.loads(row["refinement_history_json"] or "[]")
            ],
            report_follow_up_thread=report_follow_up_thread,
            evaluation_results=self._deserialize(row, "evaluation_results"),
            methodology=self._deserialize(row, "methodology"),
        )

    def get_report_status(self, session_id: str) -> ReportStatusSnapshot:
        row = self._reconcile_report_generation_watchdog(session_id, self.get_row(session_id))
        row, report_generation_run = self._normalize_report_generation_run_row(session_id, row)
        return self._build_report_status_snapshot(session_id, row, report_generation_run=report_generation_run)

    def get_report_follow_up(self, session_id: str) -> ReportFollowUpResponse:
        snapshot = self.get_snapshot(session_id)
        return ReportFollowUpResponse(
            latest_turn=snapshot.report_follow_up_thread[-1] if snapshot.report_follow_up_thread else None,
            thread=list(snapshot.report_follow_up_thread),
            starter_prompts=report_follow_up.default_starter_prompts(snapshot),
        )

    def submit_report_follow_up(
        self,
        session_id: str,
        payload: ReportFollowUpRequest,
    ) -> ReportFollowUpResponse:
        snapshot = self.get_snapshot(session_id)
        latest_turn = report_follow_up.answer_follow_up(
            session_id=session_id,
            question=payload.question,
            snapshot=snapshot,
            profile=snapshot.profile or self.get_or_build_profile(session_id),
            semantic_model=snapshot.semantic_model or self.get_or_build_semantic_model(session_id),
            dataframe_loader=lambda: self._load_cleaned_dataframe(session_id),
            contract_request_builder=lambda prompt, follow_up_answers=None: self._build_report_contract_request(
                session_id,
                prompt=prompt,
                follow_up_answers=follow_up_answers,
            ),
        )
        thread = [*snapshot.report_follow_up_thread, latest_turn]
        self.update_fields(
            session_id,
            report_follow_up_thread_json=json.dumps([turn.model_dump(mode="json") for turn in thread]),
            methodology_json=None,
            stage="report_follow_up_answered",
        )
        return ReportFollowUpResponse(
            latest_turn=latest_turn,
            thread=thread,
            starter_prompts=report_follow_up.default_starter_prompts(self.get_snapshot(session_id)),
        )

    def apply_report_follow_up(
        self,
        session_id: str,
        turn_id: str,
        payload: ReportFollowUpApplyRequest,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        apply_result = report_follow_up.apply_edit_proposal(
            snapshot=snapshot,
            thread=list(snapshot.report_follow_up_thread),
            turn_id=turn_id,
            choice_id=payload.choice_id,
        )
        if apply_result.apply_route == "storyboard_update" and apply_result.storyboard_update is not None:
            return self.adjust_report(
                session_id,
                apply_result.storyboard_update,
                preserve_follow_up_thread=apply_result.thread,
            )
        if apply_result.apply_route == "refine" and apply_result.refinement_request is not None:
            return self.refine_report(
                session_id,
                apply_result.refinement_request,
                preserve_follow_up_thread=apply_result.thread,
            )
        raise ValueError("This follow-up change cannot be applied automatically.")

    def _hydrate_upload(
        self,
        session_id: str,
        *,
        file_name: str,
        saved_path: Path,
        dataset_name: str,
        ingestion_preview: IngestionPreview,
    ) -> SessionSnapshot:
        next_state = self._default_run_state(
            session_id,
            module1_status="blocked" if ingestion_preview.blocked else "uploaded",
        )
        self.update_fields(
            session_id,
            stage="uploaded",
            upload_name=file_name,
            dataset_name=dataset_name,
            selected_sheet=ingestion_preview.selected_sheet or ingestion_preview.suggested_data_sheet,
            supporting_sheets_json=json.dumps(ingestion_preview.supporting_sheets),
            raw_upload_path=str(saved_path),
            ingestion_preview_json=ingestion_preview.model_dump_json(),
            run_state_json=next_state.model_dump_json(),
            **self._artifact_reset_fields(),
        )
        return self.get_snapshot(session_id)

    def _store_semantic_pack_from_path(
        self,
        session_id: str,
        *,
        file_name: str,
        saved_path: Path,
    ) -> SessionSnapshot:
        parsed_pack = semantic_pack.try_parse_semantic_pack(saved_path)
        if parsed_pack is None:
            raise ValueError(
                f"Workbook '{file_name}' does not match the semantic-pack contract. Attach a workbook with Data_Dictionary, Semantic_Objects, Semantic_Fields, KPI_Catalog, and NLQ_Examples sheets."
            )
        cache_path = storage.write_semantic_pack_cache(
            self.settings,
            session_id,
            workbook_name=file_name,
            payload=parsed_pack.model_dump_json(indent=2),
        )
        semantic_payload = parsed_pack.model_copy(
            update={
                "source_path": str(saved_path),
                "cached_json_path": str(cache_path),
            }
        )
        self.update_fields(
            session_id,
            semantic_pack_json=semantic_payload.model_dump_json(),
            semantic_pack_name=semantic_payload.workbook_name,
            semantic_pack_path=str(saved_path),
            semantic_pack_cache_path=str(cache_path),
            stage="semantic_pack_uploaded",
            **self._artifact_reset_fields(),
        )

        refreshed = self.get_snapshot(session_id)
        if not refreshed.session.raw_upload_available:
            self.get_or_build_methodology(session_id)
            return self.get_snapshot(session_id)

        self.get_or_build_profile(session_id)
        try:
            self.get_or_build_repair_plan(session_id)
        except ValueError:
            return self.get_snapshot(session_id)
        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    async def store_upload(self, session_id: str, upload_file) -> SessionSnapshot:
        file_name, saved_path = await storage.save_upload(self.settings, session_id, upload_file)
        ingestion_preview = profiling.inspect_upload(
            saved_path,
            preferred_domain=self.get_state(session_id).preferred_domain,
        )
        if ingestion_preview.semantic_pack_candidate:
            return self._store_semantic_pack_from_path(
                session_id,
                file_name=file_name,
                saved_path=saved_path,
            )
        dataset_name = Path(file_name).stem
        return self._hydrate_upload(
            session_id,
            file_name=file_name,
            saved_path=saved_path,
            dataset_name=dataset_name,
            ingestion_preview=ingestion_preview,
        )

    async def store_semantic_pack_upload(self, session_id: str, upload_file) -> SessionSnapshot:
        file_name, saved_path = await storage.save_semantic_pack_upload(self.settings, session_id, upload_file)
        return self._store_semantic_pack_from_path(
            session_id,
            file_name=file_name,
            saved_path=saved_path,
        )

    def list_demo_datasets(self) -> list[DemoDatasetInfo]:
        return demo_datasets.list_demo_datasets(self.settings)

    def load_demo_dataset(self, session_id: str, dataset_id: str) -> SessionSnapshot:
        demo_info, source_path = demo_datasets.resolve_demo_dataset(self.settings, dataset_id)
        file_name, saved_path = storage.copy_upload_from_path(self.settings, session_id, source_path)
        ingestion_preview = profiling.inspect_upload(
            saved_path,
            preferred_domain="healthcare" if "healthcare" in dataset_id else "auto",
        )
        self._hydrate_upload(
            session_id,
            file_name=file_name,
            saved_path=saved_path,
            dataset_name=demo_info.title,
            ingestion_preview=ingestion_preview,
        )
        preferred_domain = "healthcare" if "healthcare" in dataset_id else "auto"
        self.update_fields(
            session_id,
            preferred_domain=preferred_domain,
            domain_locked_by_user="0",
        )
        self.get_or_build_profile(session_id)
        try:
            self.get_or_build_repair_plan(session_id)
        except ValueError:
            # Keep the dataset loaded and profiled so Module 2 can surface recovery UI.
            pass
        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    def _load_dataset(self, session_id: str) -> profiling.LoadedDataset:
        row = self.get_row(session_id)
        raw_upload_path = row["raw_upload_path"]
        if not raw_upload_path:
            raise ValueError("No uploaded dataset is available for this session.")
        return profiling.load_dataset(
            raw_upload_path,
            selected_sheet=row["selected_sheet"],
            preferred_domain=row["preferred_domain"] or "auto",
        )

    def _load_cleaned_dataframe(self, session_id: str):
        snapshot = self.get_snapshot(session_id)
        if not snapshot.cleaned_dataset:
            raise ValueError("Approve repairs before generating a report.")
        if not (
            snapshot.repair_plan
            and snapshot.repair_execution_receipt
            and snapshot.working_layer_summary
            and snapshot.modeling_readiness
        ):
            raise ValueError(
                "The working layer is incomplete. Re-open Module 2 and regenerate the proof package before continuing."
            )
        return profiling.load_dataset(snapshot.cleaned_dataset.cleaned_path).dataframe

    def get_working_layer_preview(
        self,
        session_id: str,
        *,
        mode: str = "all",
        action_id: str | None = None,
        field_name: str | None = None,
    ) -> WorkingLayerPreview:
        snapshot = self.get_snapshot(session_id)
        preview = snapshot.working_layer_preview
        if preview is None:
            raise ValueError("Build the working layer before previewing the cleaned dataset.")

        filtered_rows = preview.rows
        if mode == "changed_only":
            filtered_rows = [row for row in filtered_rows if row.changed]
        elif mode != "all":
            raise ValueError("Preview mode must be 'all' or 'changed_only'.")

        if action_id:
            filtered_rows = [row for row in filtered_rows if action_id in row.action_ids]
        if field_name:
            filtered_rows = [row for row in filtered_rows if field_name in row.changed_fields]

        visible_columns = _derive_visible_preview_columns(
            preview,
            filtered_rows,
            action_id=action_id,
            field_name=field_name,
            receipt=snapshot.repair_execution_receipt,
        )

        empty_reason: str | None = None
        if not filtered_rows:
            if action_id or field_name:
                empty_reason = "No sampled changed rows match the current preview focus."
            elif mode == "changed_only":
                empty_reason = "Changed-only mode is active, but no sampled rows are currently in view."
            else:
                empty_reason = "No sampled rows are currently in view."

        return preview.model_copy(
            update={
                "mode": mode,
                "active_action_id": action_id,
                "active_field_name": field_name,
                "empty_reason": empty_reason,
                "rows": filtered_rows,
                "sample_size": len(filtered_rows),
                "visible_columns": visible_columns,
            }
        )

    def get_working_layer_download(self, session_id: str) -> tuple[Path, str]:
        snapshot = self.get_snapshot(session_id)
        cleaned_dataset = snapshot.cleaned_dataset
        if cleaned_dataset is None:
            raise ValueError("Build the working layer before downloading the cleaned dataset.")
        cleaned_path = Path(cleaned_dataset.cleaned_path)
        if not cleaned_path.exists():
            raise ValueError("The cleaned working-layer file is missing. Rebuild the working layer and try again.")
        download_name = f"{Path(cleaned_dataset.source_upload_name).stem}_working_layer.csv"
        return cleaned_path, download_name

    def get_or_build_profile(self, session_id: str) -> DatasetProfile:
        row = self.get_row(session_id)
        if row["profile_json"]:
            return DatasetProfile.model_validate_json(row["profile_json"])
        attached_semantic_pack = self._deserialize(row, "semantic_pack")
        try:
            loaded = self._load_dataset(session_id)
            profile = profiling.build_profile(
                session_id,
                loaded,
                preferred_domain=(row["preferred_domain"] or "auto"),
                domain_locked_by_user=bool(row["domain_locked_by_user"]),
                semantic_pack=attached_semantic_pack,
            )
        except (TypeError, ValueError) as exc:
            self._persist_run_state(
                session_id,
                module="upload",
                status="blocked",
                module1_status="blocked",
                last_error=str(exc),
                retry_hint="Retry the profile step after confirming the workbook sheet and analysis lens.",
                detail=[str(exc)],
            )
            raise

        self.update_fields(
            session_id,
            profile_json=profile.model_dump_json(),
            selected_sheet=profile.ingestion_audit.selected_sheet,
            supporting_sheets_json=json.dumps(profile.ingestion_audit.supporting_sheets),
            stage="profiled",
        )
        self._persist_run_state(
            session_id,
            module="upload",
            status="complete",
            module1_status="profiled",
            last_error=None,
            retry_hint=None,
            detail=profile.operator_brief[:4],
        )
        return profile

    def update_analysis_context(self, session_id: str, payload: AnalysisContextRequest) -> SessionSnapshot:
        row = self.get_row(session_id)
        current_supporting_sheets = json.loads(row["supporting_sheets_json"] or "[]")
        preferred_domain = payload.preferred_domain or row["preferred_domain"] or "auto"
        domain_locked_by_user = (
            bool(payload.domain_locked_by_user)
            if payload.domain_locked_by_user is not None
            else bool(row["domain_locked_by_user"]) or payload.preferred_domain is not None
        )

        next_sheet = payload.selected_sheet
        if payload.selected_sheet is None:
            next_sheet = row["selected_sheet"]

        self.update_fields(
            session_id,
            preferred_domain=preferred_domain,
            domain_locked_by_user="1" if domain_locked_by_user else "0",
            selected_sheet=next_sheet,
            supporting_sheets_json=json.dumps(current_supporting_sheets),
            **self._analysis_context_reset_fields(),
        )

        row = self.get_row(session_id)
        if row["raw_upload_path"]:
            refreshed_preview = profiling.inspect_upload(
                row["raw_upload_path"],
                selected_sheet=next_sheet,
                preferred_domain=preferred_domain,
            )
            self.update_fields(
                session_id,
                ingestion_preview_json=refreshed_preview.model_dump_json(),
                selected_sheet=refreshed_preview.selected_sheet or next_sheet,
                supporting_sheets_json=json.dumps(refreshed_preview.supporting_sheets),
            )

        refreshed = self.get_snapshot(session_id)
        if not refreshed.session.raw_upload_available:
            return refreshed

        self.get_or_build_profile(session_id)
        try:
            self.get_or_build_repair_plan(session_id)
        except ValueError:
            return self.get_snapshot(session_id)
        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    def get_or_build_repair_plan(self, session_id: str) -> DataQualityRepairPlan:
        row = self.get_row(session_id)
        if row["repair_plan_json"]:
            return DataQualityRepairPlan.model_validate_json(row["repair_plan_json"])
        profile = self.get_or_build_profile(session_id)
        loaded = self._load_dataset(session_id)
        self._persist_run_state(
            session_id,
            module="repair",
            status="running",
            repair_strategy_status="pending",
            last_error=None,
            retry_hint="Waiting for the repair strategist to return a validated plan.",
            detail=["Repair strategist request started."],
        )
        try:
            repair_plan = repair.build_repair_plan(profile, loaded.dataframe)
        except ValueError as exc:
            self._persist_run_state(
                session_id,
                module="repair",
                status="blocked",
                repair_strategy_status="blocked",
                last_error=str(exc),
                retry_hint=(
                    getattr(exc, "retry_hint", None)
                    or "Confirm the repair strategist provider is configured and retry repair planning."
                ),
                detail=[str(exc)],
            )
            raise

        self.update_fields(session_id, repair_plan_json=repair_plan.model_dump_json(), stage="repair_planned")
        detail = [*repair_plan.summary[:2], *repair_plan.strategy_summary[:2], *repair_plan.warnings[:1]]
        self._persist_run_state(
            session_id,
            module="repair",
            status=(
                "blocked"
                if repair_plan.strategy_status == "blocked"
                else "needs_retry"
                if repair_plan.strategy_status == "needs_retry"
                else "running"
            ),
            repair_strategy_status=repair_plan.strategy_status,
            last_error=None,
            retry_hint=(
                "Review the blocked repair items before approval."
                if repair_plan.strategy_status == "blocked"
                else "Review the strategist output and retry the repair plan."
                if repair_plan.strategy_status == "needs_retry"
                else repair_plan.strategy_retry_hint
            ),
            detail=[item for item in detail if item],
        )
        return repair_plan

    def approve_repairs(self, session_id: str, approval: RepairApprovalRequest) -> SessionSnapshot:
        loaded = self._load_dataset(session_id)
        repair_plan = self.get_or_build_repair_plan(session_id)
        self._persist_run_state(
            session_id,
            module="repair",
            status="running",
            repair_execution_status="pending",
            last_error=None,
            retry_hint="Building the working layer and proof receipt.",
            detail=["Repair execution started."],
        )
        try:
            repair_result = repair.apply_repairs(
                loaded.dataframe,
                repair_plan,
                approval.action_decisions,
                self.get_or_build_profile(session_id),
            )
        except ValueError as exc:
            self._persist_run_state(
                session_id,
                module="repair",
                status="blocked",
                repair_execution_status="blocked",
                last_error=str(exc),
                retry_hint="Re-open the proof step and retry the approved repairs.",
                detail=[str(exc)],
            )
            raise

        cleaned_dataset = storage.write_cleaned_dataset(
            self.settings,
            session_id,
            loaded.path.name,
            repair_result.cleaned_frame,
            repair_result.execution_receipt.approved_action_ids,
            repair_result.excluded_fields,
            protected_fields=list(repair_result.working_layer_summary.protected_fields),
            safe_for_modeling_fields=list(repair_result.working_layer_summary.modeling_safe_fields),
            restricted_fields=list(repair_result.working_layer_summary.restricted_fields),
        )
        storage.write_transformation_log(self.settings, session_id, repair_result.transformation_log)

        working_layer_summary = repair_result.working_layer_summary.model_copy(
            update={"cleaned_dataset_version_id": cleaned_dataset.version_id}
        )
        working_layer_preview = repair_result.working_layer_preview.model_copy(
            update={"cleaned_dataset_version_id": cleaned_dataset.version_id}
        )
        modeling_readiness = repair_result.modeling_readiness
        cleaned_dataset = cleaned_dataset.model_copy(
            update={
                "protected_fields": working_layer_summary.protected_fields,
                "safe_for_modeling_fields": working_layer_summary.modeling_safe_fields,
                "restricted_fields": working_layer_summary.restricted_fields,
                "readiness": modeling_readiness.status,
            }
        )

        with _shared_duckdb_connection(self.settings.duckdb_path) as duck:
            table_name = f"report_builder.session_{session_id[:12]}"
            cleaned_csv = cleaned_dataset.cleaned_path.replace("\\", "/")
            duck.execute(
                f"CREATE OR REPLACE TABLE {table_name} AS SELECT * FROM read_csv_auto(?)",
                [cleaned_csv],
            )

        self.update_fields(
            session_id,
            cleaned_dataset_json=cleaned_dataset.model_dump_json(),
            transformation_log_json=json.dumps(
                [entry.model_dump(mode="json") for entry in repair_result.transformation_log]
            ),
            repair_execution_receipt_json=repair_result.execution_receipt.model_dump_json(),
            working_layer_summary_json=working_layer_summary.model_dump_json(),
            working_layer_preview_json=working_layer_preview.model_dump_json(),
            residual_risk_summary_json=repair_result.residual_risk_summary.model_dump_json(),
            modeling_readiness_json=modeling_readiness.model_dump_json(),
            run_state_json=self._persist_run_state(
                session_id,
                module="repair",
                status="complete" if modeling_readiness.status == "ready" else "needs_retry",
                repair_execution_status=(
                    "ready" if modeling_readiness.status == "ready" else "needs_retry"
                ),
                last_error=None,
                retry_hint=(
                    "Review the residual risk summary before advancing."
                    if modeling_readiness.status != "ready"
                    else None
                ),
                detail=[
                    *repair_result.execution_receipt.summary[:3],
                    *repair_result.residual_risk_summary.summary[:2],
                ],
            ).model_dump_json(),
            semantic_model_json=None,
            report_contract_json=None,
            intent_brief_json=None,
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            report_plan_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            refinement_history_json="[]",
            evaluation_results_json=None,
            methodology_json=None,
            stage="repair_approved",
        )
        return self.get_snapshot(session_id)

    def get_or_build_semantic_model(self, session_id: str) -> SemanticModel:
        row = self.get_row(session_id)
        if row["semantic_model_json"]:
            return SemanticModel.model_validate_json(row["semantic_model_json"])

        profile = self.get_or_build_profile(session_id)
        snapshot = self.get_snapshot(session_id)
        if snapshot.cleaned_dataset and not (
            snapshot.repair_plan
            and snapshot.repair_execution_receipt
            and snapshot.working_layer_summary
            and snapshot.modeling_readiness
        ):
            raise ValueError(
                "Module 2 is incomplete. Re-open the working-layer proof step before building the semantic model."
            )
        dataframe = (
            profiling.load_dataset(snapshot.cleaned_dataset.cleaned_path).dataframe
            if snapshot.cleaned_dataset
            else self._load_dataset(session_id).dataframe
        )
        semantic_model = semantic.build_semantic_model(
            profile,
            dataframe,
            working_layer_summary=snapshot.working_layer_summary,
            modeling_readiness=snapshot.modeling_readiness,
            residual_risk_summary=snapshot.residual_risk_summary,
            semantic_pack=snapshot.semantic_pack,
        )
        self.update_fields(session_id, semantic_model_json=semantic_model.model_dump_json(), stage="modeled")
        return semantic_model

    def capture_intent(self, session_id: str, prompt: str) -> IntentBrief:
        semantic_model = self.get_or_build_semantic_model(session_id)
        brief = intent.build_intent_brief(session_id, prompt, semantic_model)
        snapshot = self.get_snapshot(session_id)
        legacy_contract = self._legacy_report_contract_from_intent(
            session_id=session_id,
            semantic_model=semantic_model,
            intent_brief=brief,
            snapshot=snapshot,
        )
        report_intent, report_storyboard, _ = self._contract_bundle_from_contract(legacy_contract)
        self.update_fields(
            session_id,
            report_intent_json=report_intent.model_dump_json(),
            report_storyboard_json=report_storyboard.model_dump_json(),
            report_contract_json=legacy_contract.model_dump_json(),
            intent_brief_json=brief.model_dump_json(),
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            report_plan_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            refinement_history_json="[]",
            evaluation_results_json=None,
            methodology_json=None,
            stage="intent_captured",
        )
        return brief

    def _build_report_contract_request(
        self,
        session_id: str,
        *,
        prompt: str,
        follow_up_answers: dict[str, str] | None = None,
    ) -> report_contract_planner.ReportContractPlannerRequest:
        snapshot = self.get_snapshot(session_id)
        if not snapshot.cleaned_dataset or not snapshot.working_layer_summary or not snapshot.modeling_readiness:
            raise ValueError("Build the working layer before drafting the report contract.")

        profile = snapshot.profile or self.get_or_build_profile(session_id)
        semantic_model = snapshot.semantic_model or self.get_or_build_semantic_model(session_id)
        safe_fields = list(snapshot.working_layer_summary.modeling_safe_fields)
        candidate_measures = list(
            dict.fromkeys(
                [
                    report_contract_planner.ROW_COUNT_MEASURE,
                    *[field.name for field in semantic_model.measures if field.name in safe_fields],
                ]
            )
        )
        candidate_time_fields = [field.name for field in semantic_model.time_fields if field.name in safe_fields]
        candidate_dimensions = [
            field.name
            for field in semantic_model.dimensions
            if field.name in safe_fields and field.role in {"dimension", "text"}
        ]
        planner_grounding = (
            semantic_pack.build_planner_grounding(snapshot.semantic_pack, safe_fields)
            if snapshot.semantic_pack is not None
            else None
        )

        request = report_contract_planner.ReportContractPlannerRequest(
            session_id=session_id,
            dataset_name=profile.dataset_name,
            preferred_domain=profile.preferred_domain,
            resolved_domain=profile.resolved_domain,
            resolved_entity=profile.resolved_entity,
            domain_resolution_summary=profile.domain_resolution_summary,
            domain_resolution_confidence=profile.domain_resolution_confidence,
            domain_resolution_reasons=list(profile.domain_resolution_reasons),
            auto_lens_applied=profile.auto_lens_applied,
            extract_family=profile.extract_family,
            row_meaning=profile.row_meaning,
            entity_name=semantic_model.entity_name,
            grain=semantic_model.grain,
            working_layer_summary=snapshot.working_layer_summary.summary[:6],
            residual_risk_summary=(snapshot.residual_risk_summary.summary[:4] if snapshot.residual_risk_summary else []),
            safe_fields=safe_fields,
            restricted_fields=list(snapshot.working_layer_summary.restricted_fields),
            protected_fields=list(snapshot.working_layer_summary.protected_fields),
            candidate_measures=candidate_measures,
            candidate_dimensions=candidate_dimensions,
            candidate_time_fields=candidate_time_fields,
            kpi_candidates=list(semantic_model.kpi_candidates),
            derived_metrics=list(semantic_model.derived_metrics),
            semantic_objects=list(planner_grounding.semantic_objects if planner_grounding is not None else []),
            governed_kpis=list(planner_grounding.governed_kpis if planner_grounding is not None else []),
            nlq_examples=list(planner_grounding.nlq_examples if planner_grounding is not None else []),
            field_synonyms=dict(planner_grounding.field_synonyms if planner_grounding is not None else {}),
            phi_policies=dict(planner_grounding.phi_policies if planner_grounding is not None else {}),
            ambiguity_rules=list(planner_grounding.ambiguity_rules if planner_grounding is not None else []),
            prompt=prompt,
            follow_up_answers=follow_up_answers or {},
        )
        return request.model_copy(
            update={
                "supported_archetypes": report_contract_planner._supported_archetypes_for_request(request)
            }
        )

    def _placeholder_report_contract(
        self,
        request: report_contract_planner.ReportContractPlannerRequest,
        *,
        status: str,
        suggested_questions: list[SuggestedReportQuestion] | None = None,
        quality_notes: list[str] | None = None,
    ) -> ReportContract:
        default_suggestions = suggested_questions or report_contract_planner._suggested_questions_for_request(request)
        return ReportContract(
            session_id=request.session_id,
            status=status,  # type: ignore[arg-type]
            raw_prompt=request.prompt,
            entity_name=request.entity_name,
            grain=request.grain,
            safe_fields=request.safe_fields,
            business_question=request.prompt.strip() or "Drafting report contract.",
            story_title=report_contract_planner._default_story_title(
                request,
                request.supported_archetypes[0] if request.supported_archetypes else "Executive Summary",
            ),
            audience="general",
            report_mode=report_contract_planner._report_mode_from_prompt(request.prompt),
            analysis_type="summary",
            recommended_archetype=request.supported_archetypes[0] if request.supported_archetypes else "Executive Summary",
            suggested_questions=default_suggestions,
            follow_up_answers=request.follow_up_answers,
            quality_notes=quality_notes or [],
            resolved_domain=request.resolved_domain,
            resolved_entity=request.resolved_entity,
            domain_resolution_summary=request.domain_resolution_summary,
            domain_resolution_confidence=request.domain_resolution_confidence,
            domain_resolution_reasons=list(request.domain_resolution_reasons),
            auto_lens_applied=request.auto_lens_applied,
        )

    @staticmethod
    def _select_reusable_local_guided_suggestions(
        request: report_contract_planner.ReportContractPlannerRequest,
        suggestions: list[SuggestedReportQuestion] | None,
    ) -> list[SuggestedReportQuestion]:
        if not suggestions:
            return []
        scored: list[tuple[int, float, int, str, SuggestedReportQuestion]] = []
        for suggestion in suggestions:
            question = suggestion.question.strip()
            if not question:
                continue
            focus_score = report_contract_planner._suggestion_focus_alignment_score(request.prompt, question)
            scored.append(
                (
                    focus_score,
                    float(suggestion.reportability_score or 0.0),
                    len(suggestion.evidence_fields),
                    question.lower(),
                    suggestion,
                )
            )
        scored.sort(reverse=True)
        strongly_aligned = [
            suggestion
            for focus_score, _, _, _, suggestion in scored
            if focus_score >= LOCAL_GUIDED_REUSE_ALIGNMENT_THRESHOLD
        ]
        return strongly_aligned[:4] if len(strongly_aligned) >= 3 else []

    def _placeholder_report_intent(
        self,
        request: report_contract_planner.ReportContractPlannerRequest,
        *,
        status: str,
        suggested_questions: list[SuggestedReportQuestion] | None = None,
        quality_notes: list[str] | None = None,
    ) -> ReportIntent:
        default_suggestions = suggested_questions or report_contract_planner._suggested_questions_for_request(request)
        return ReportIntent(
            session_id=request.session_id,
            status=status,  # type: ignore[arg-type]
            raw_prompt=request.prompt,
            operator_question=request.prompt.strip() or "Drafting report intent.",
            decision_summary=request.prompt.strip() or "Drafting report intent.",
            story_title=report_contract_planner._default_story_title(
                request,
                request.supported_archetypes[0] if request.supported_archetypes else "Executive Summary",
            ),
            audience="general",
            report_mode=report_contract_planner._report_mode_from_prompt(request.prompt),
            analysis_type="summary",
            what_i_heard=[request.prompt.strip()] if request.prompt.strip() else [],
            suggested_questions=default_suggestions,
            semantic_model_explainer=(
                (
                    f"{request.domain_resolution_summary} "
                    if request.domain_resolution_summary
                    else ""
                )
                + "The semantic model is the system's structured understanding of the cleaned working layer. "
                "It does not change the data and only constrains what is safe to report."
            ),
            quality_notes=quality_notes or [],
            resolved_domain=request.resolved_domain,
            resolved_entity=request.resolved_entity,
            domain_resolution_summary=request.domain_resolution_summary,
            domain_resolution_confidence=request.domain_resolution_confidence,
            domain_resolution_reasons=list(request.domain_resolution_reasons),
            auto_lens_applied=request.auto_lens_applied,
        )

    def _placeholder_report_storyboard(
        self,
        request: report_contract_planner.ReportContractPlannerRequest,
        *,
        status: str,
        quality_notes: list[str] | None = None,
    ) -> ReportStoryboard:
        return ReportStoryboard(
            session_id=request.session_id,
            status=status,  # type: ignore[arg-type]
            story_title=report_contract_planner._default_story_title(
                request,
                request.supported_archetypes[0] if request.supported_archetypes else "Executive Summary",
            ),
            entity_name=request.entity_name,
            grain=request.grain,
            follow_up_answers=request.follow_up_answers,
            quality_notes=quality_notes or [],
        )

    def _contract_bundle_from_contract(
        self,
        contract: ReportContract,
    ) -> tuple[ReportIntent, ReportStoryboard, IntentBrief]:
        report_intent = report_contract_planner.build_report_intent(contract)
        report_storyboard = report_contract_planner.build_report_storyboard(contract)
        intent_brief = report_contract_planner.report_contract_to_intent_brief(contract)
        return report_intent, report_storyboard, intent_brief

    def _generate_suggestion_batch_with_provider(
        self,
        provider: object,
        request: report_contract_planner.ReportContractPlannerRequest,
        *,
        excluded_questions: list[str] | None = None,
        desired_count: int = 4,
        fallback_note: str | None = None,
    ) -> report_contract_planner.ReportSuggestionBatchResult:
        generator = getattr(provider, "generate_report_suggestions", None)
        if callable(generator):
            try:
                return generator(
                    request,
                    excluded_questions=excluded_questions,
                    desired_count=desired_count,
                )
            except (AttributeError, NotImplementedError):
                pass
        return report_contract_planner.fallback_report_suggestion_batch(
            request,
            excluded_questions=excluded_questions,
            desired_count=desired_count,
            note=fallback_note or "Provider did not implement Module 3 grounded question generation.",
        )

    def _legacy_report_contract_from_intent(
        self,
        *,
        session_id: str,
        semantic_model: SemanticModel,
        intent_brief: IntentBrief,
        snapshot: SessionSnapshot,
    ) -> ReportContract:
        safe_fields = (
            snapshot.working_layer_summary.modeling_safe_fields
            if snapshot.working_layer_summary
            else list(
                dict.fromkeys(
                    [
                        *[item.name for item in semantic_model.measures],
                        *[item.name for item in semantic_model.dimensions],
                        *[item.name for item in semantic_model.time_fields],
                    ]
                )
            )
        )
        return report_planning.legacy_report_contract_from_intent(
            session_id=session_id,
            semantic_model=semantic_model,
            intent_brief=intent_brief,
            safe_fields=safe_fields,
        )

    def _effective_intent_brief(self, snapshot: SessionSnapshot) -> IntentBrief | None:
        if snapshot.intent_brief is not None:
            return snapshot.intent_brief
        if snapshot.report_contract and snapshot.report_contract.status == "confirmed":
            return report_contract_planner.report_contract_to_intent_brief(snapshot.report_contract)
        return None

    def _run_report_contract_job(
        self,
        session_id: str,
        request: report_contract_planner.ReportContractPlannerRequest,
        *,
        started_at: str,
        prior_snapshot: SessionSnapshot | None = None,
    ) -> None:
        try:
            provider = report_contract_planner.create_report_contract_planner_provider()
            preferred_provider = getattr(provider, "preferred_provider", provider.provider_name)
            preferred_model = getattr(provider, "preferred_model", provider.model_name)
            effective_provider = getattr(provider, "effective_provider", provider.provider_name)
            effective_model = getattr(provider, "effective_model", provider.model_name)
            fallback_reason = getattr(provider, "fallback_reason", None)
            planner_retry_hint = getattr(provider, "retry_hint", None)
            planner_retry_attempts = getattr(provider, "runtime_retry_attempts", 0)
            prior_snapshot = prior_snapshot or self.get_snapshot(session_id)
            placeholder = self._placeholder_report_contract(
                request,
                status="drafting",
                quality_notes=[
                    f"Using {effective_provider} / {effective_model} for report-contract drafting."
                ],
            ).model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                }
            )
            placeholder_intent = self._placeholder_report_intent(
                request,
                status="drafting",
                quality_notes=placeholder.quality_notes,
            ).model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                }
            )
            placeholder_storyboard = self._placeholder_report_storyboard(
                request,
                status="drafting",
                quality_notes=placeholder.quality_notes,
            ).model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                }
            )
            self.update_fields(
                session_id,
                report_intent_json=placeholder_intent.model_dump_json(),
                report_storyboard_json=placeholder_storyboard.model_dump_json(),
                report_contract_json=placeholder.model_dump_json(),
                methodology_json=None,
            )
            self._persist_run_state(
                session_id,
                module="intent",
                status="running",
                report_contract_status="drafting",
                started_at=started_at,
                progress_phase="Drafting report contract",
                last_error=None,
                retry_hint="Local planning model is drafting the report contract. This can take up to a few minutes.",
                detail=[
                    f"Desired runtime: {preferred_provider} / {preferred_model}.",
                    f"Effective runtime: {effective_provider} / {effective_model}.",
                    *([fallback_reason] if fallback_reason else []),
                    *([f"Planner retry attempts so far: {planner_retry_attempts}."] if planner_retry_attempts else []),
                    "Drafting the report contract from the working layer.",
                ],
            )
            launcher_selection = (
                (ai_runtime.launcher_runtime_from_env().launcher_selection or "").strip().lower()
            )
            existing_guided_suggestions = (
                prior_snapshot.report_contract.suggested_questions
                if prior_snapshot.report_contract is not None and prior_snapshot.report_contract.suggested_questions
                else prior_snapshot.report_intent.suggested_questions
                if prior_snapshot.report_intent is not None and prior_snapshot.report_intent.suggested_questions
                else []
            )
            reusable_suggestions = self._select_reusable_local_guided_suggestions(
                request,
                list(existing_guided_suggestions),
            )
            local_locked_guided_flow = (
                effective_provider == "ollama"
                and (
                    ai_runtime.launcher_module_is_locked_to_ollama("module3")
                    or launcher_selection in {"local_best_quality", "local_fast_fallback", "local_ollama"}
                )
            )
            can_reuse_local_guided_suggestions = local_locked_guided_flow and len(reusable_suggestions) >= 3
            prompt_focused_local_batch: report_contract_planner.ReportSuggestionBatchResult | None = None
            if local_locked_guided_flow and not can_reuse_local_guided_suggestions:
                prompt_focused_local_batch = report_contract_planner.fallback_report_suggestion_batch(
                    request,
                    desired_count=4,
                    note="Local guided flow refocused the question set for the selected prompt before drafting the report contract.",
                )
                prompt_focused_suggestions = self._select_reusable_local_guided_suggestions(
                    request,
                    list(prompt_focused_local_batch.suggestions),
                )
                if len(prompt_focused_suggestions) >= 3:
                    prompt_focused_local_batch = prompt_focused_local_batch.model_copy(
                        update={"suggestions": prompt_focused_suggestions}
                    )
                else:
                    prompt_focused_local_batch = None
            if can_reuse_local_guided_suggestions:
                self._persist_run_state(
                    session_id,
                    module="intent",
                    status="running",
                    report_contract_status="drafting",
                    started_at=started_at,
                    progress_phase="Reusing grounded questions",
                    last_error=None,
                    retry_hint="Reusing the current guided question set while drafting the report contract.",
                    detail=[
                        f"Desired runtime: {preferred_provider} / {preferred_model}.",
                        f"Effective runtime: {effective_provider} / {effective_model}.",
                        *([fallback_reason] if fallback_reason else []),
                        "Reusing the visible guided question set instead of regenerating a second local suggestion batch.",
                    ],
                )
                suggestion_result = report_contract_planner._validated_suggestion_batch(
                    request,
                    report_contract_planner.ReportSuggestionBatchResult(
                        status="ready",
                        batch_id=uuid4().hex,
                        notes=["Reused the current guided question set while drafting the local report contract."],
                        suggestions=list(reusable_suggestions),
                    ),
                    desired_count=min(4, max(3, len(reusable_suggestions))),
                )
            elif prompt_focused_local_batch is not None:
                self._persist_run_state(
                    session_id,
                    module="intent",
                    status="running",
                    report_contract_status="drafting",
                    started_at=started_at,
                    progress_phase="Refocusing guided questions",
                    last_error=None,
                    retry_hint="Refocusing the guided question set around the selected business question before drafting the report contract.",
                    detail=[
                        f"Desired runtime: {preferred_provider} / {preferred_model}.",
                        f"Effective runtime: {effective_provider} / {effective_model}.",
                        *([fallback_reason] if fallback_reason else []),
                        "Using the prompt-focused grounded question set instead of running a second local suggestion pass.",
                    ],
                )
                suggestion_result = prompt_focused_local_batch
            else:
                self._persist_run_state(
                    session_id,
                    module="intent",
                    status="running",
                    report_contract_status="drafting",
                    started_at=started_at,
                    progress_phase="Generating grounded questions",
                    last_error=None,
                    retry_hint="Generating grounded question opportunities from the semantic model before drafting the report.",
                    detail=[
                        f"Desired runtime: {preferred_provider} / {preferred_model}.",
                        f"Effective runtime: {effective_provider} / {effective_model}.",
                        *([fallback_reason] if fallback_reason else []),
                        "Generating a fresh batch of report questions from the semantic model and KPI catalog.",
                    ],
                )
                suggestion_result = self._generate_suggestion_batch_with_provider(
                    provider,
                    request,
                    desired_count=4,
                    fallback_note="Provider did not implement Module 3 grounded question generation during contract drafting.",
                )
            draft_result = provider.draft_report_contract(request)
            preferred_provider = getattr(provider, "preferred_provider", preferred_provider)
            preferred_model = getattr(provider, "preferred_model", preferred_model)
            effective_provider = getattr(provider, "effective_provider", effective_provider)
            effective_model = getattr(provider, "effective_model", effective_model)
            fallback_reason = getattr(provider, "fallback_reason", fallback_reason)
            planner_retry_hint = getattr(provider, "retry_hint", planner_retry_hint)
            planner_retry_attempts = getattr(provider, "runtime_retry_attempts", planner_retry_attempts)
            combined_input_tokens = (suggestion_result.usage_input_tokens or 0) + (draft_result.usage_input_tokens or 0)
            combined_output_tokens = (suggestion_result.usage_output_tokens or 0) + (draft_result.usage_output_tokens or 0)
            combined_total_tokens = (suggestion_result.usage_total_tokens or 0) + (draft_result.usage_total_tokens or 0)
            combined_cost_usd = (suggestion_result.estimated_cost_usd or 0.0) + (draft_result.estimated_cost_usd or 0.0)
            self._persist_run_state(
                session_id,
                module="intent",
                status="running",
                report_contract_status="drafting",
                started_at=started_at,
                progress_phase="Validating fields and archetype",
                last_error=None,
                retry_hint="Validating the drafted contract against the cleaned working layer.",
                detail=[
                    f"Desired runtime: {preferred_provider} / {preferred_model}.",
                    f"Effective runtime: {effective_provider} / {effective_model}.",
                    *([fallback_reason] if fallback_reason else []),
                    *([f"Planner retry attempts: {planner_retry_attempts}."] if planner_retry_attempts else []),
                    "Validating selected fields against the cleaned working layer.",
                    "Checking archetype support before exposing the draft.",
                ],
            )
            base_contract = report_contract_planner.build_report_contract(
                request=request,
                draft=draft_result,
                suggested_questions=suggestion_result.suggestions,
            )
            contract = base_contract.model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                    "strategy_input_tokens": combined_input_tokens or None,
                    "strategy_output_tokens": combined_output_tokens or None,
                    "strategy_total_tokens": combined_total_tokens or None,
                    "strategy_estimated_cost_usd": combined_cost_usd or None,
                    "quality_notes": list(
                        dict.fromkeys(
                            [
                                *base_contract.quality_notes,
                                *suggestion_result.notes,
                                f"Generated {len(suggestion_result.suggestions)} grounded question opportunity"
                                f"{'' if len(suggestion_result.suggestions) == 1 else 'ies'} before drafting.",
                            ]
                        )
                    )[:12],
                }
            )
            report_intent, report_storyboard, intent_brief = self._contract_bundle_from_contract(contract)
            report_intent = report_intent.model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                    "strategy_input_tokens": combined_input_tokens or None,
                    "strategy_output_tokens": combined_output_tokens or None,
                    "strategy_total_tokens": combined_total_tokens or None,
                    "strategy_estimated_cost_usd": combined_cost_usd or None,
                }
            )
            report_storyboard = report_storyboard.model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                    "strategy_input_tokens": combined_input_tokens or None,
                    "strategy_output_tokens": combined_output_tokens or None,
                    "strategy_total_tokens": combined_total_tokens or None,
                    "strategy_estimated_cost_usd": combined_cost_usd or None,
                }
            )
            self._record_ai_runtime_usage(
                session_id,
                module_key="module3",
                provider=effective_provider,
                model=effective_model,
                desired_provider=preferred_provider,
                desired_model=preferred_model,
                fallback_reason=fallback_reason,
                retry_hint=planner_retry_hint,
                input_tokens=combined_input_tokens or None,
                output_tokens=combined_output_tokens or None,
                total_tokens=combined_total_tokens or None,
                estimated_cost_usd=combined_cost_usd or None,
                note="Module 3 question generation and draft generation",
            )
            final_run_state = self._persist_run_state(
                session_id,
                module="contract",
                status="blocked"
                if contract.status == "blocked"
                else "needs_retry"
                if contract.status == "needs_input"
                else "complete",
                report_contract_status=contract.status,
                started_at=started_at,
                progress_phase=None,
                last_error=contract.quality_notes[0] if contract.status == "blocked" and contract.quality_notes else None,
                retry_hint=(
                    "Answer the follow-up questions or confirm the draft to continue."
                    if contract.status == "needs_input"
                    else "Revise the question or accept a suggested KPI before continuing."
                    if contract.status == "blocked"
                    else planner_retry_hint
                ),
                detail=[
                    f"Desired runtime: {preferred_provider} / {preferred_model}.",
                    f"Effective runtime: {effective_provider} / {effective_model}.",
                    f"Archetype: {contract.recommended_archetype}.",
                    f"Primary metric: {contract.primary_metric_id or contract.primary_measure or 'not selected'}.",
                    *([fallback_reason] if fallback_reason else []),
                    *([f"Planner retry attempts: {planner_retry_attempts}."] if planner_retry_attempts else []),
                    *contract.quality_notes[:3],
                ],
            )
            self.update_fields(
                session_id,
                report_intent_json=report_intent.model_dump_json(),
                report_storyboard_json=report_storyboard.model_dump_json(),
                report_contract_json=contract.model_dump_json(),
                intent_brief_json=intent_brief.model_dump_json(),
                run_state_json=final_run_state.model_dump_json(),
                methodology_json=None,
                stage="report_contract_drafted",
            )
        except ValueError as exc:
            preferred_provider = getattr(exc, "preferred_provider", None)
            preferred_model = getattr(exc, "preferred_model", None)
            effective_provider = getattr(exc, "effective_provider", None)
            effective_model = getattr(exc, "effective_model", None)
            fallback_reason = getattr(exc, "fallback_reason", None)
            planner_retry_hint = getattr(exc, "retry_hint", None)
            planner_retry_attempts = getattr(exc, "retry_attempts", None)
            error_detail = list(getattr(exc, "detail", None) or [str(exc)])
            blocked_contract = self._placeholder_report_contract(
                request,
                status="blocked",
                quality_notes=[str(exc)],
            ).model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                }
            )
            blocked_intent = self._placeholder_report_intent(
                request,
                status="blocked",
                quality_notes=[str(exc)],
            ).model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                }
            )
            blocked_storyboard = self._placeholder_report_storyboard(
                request,
                status="blocked",
                quality_notes=[str(exc)],
            ).model_copy(
                update={
                    "preferred_strategy_provider": preferred_provider,
                    "preferred_strategy_model": preferred_model,
                    "strategy_provider": effective_provider,
                    "strategy_model": effective_model,
                    "strategy_fallback_reason": fallback_reason,
                    "strategy_retry_hint": planner_retry_hint,
                }
            )
            final_run_state = self._persist_run_state(
                session_id,
                module="contract",
                status="blocked",
                report_contract_status="blocked",
                started_at=started_at,
                progress_phase=None,
                last_error=str(exc),
                retry_hint=(
                    planner_retry_hint
                    or "Confirm the Module 3 provider is available and retry report-contract drafting."
                ),
                detail=[
                    *(
                        [f"Desired runtime: {preferred_provider} / {preferred_model}."]
                        if preferred_provider and preferred_model
                        else []
                    ),
                    *(
                        [f"Effective runtime at failure: {effective_provider} / {effective_model}."]
                        if effective_provider and effective_model
                        else []
                    ),
                    *([fallback_reason] if fallback_reason else []),
                    *([f"Planner retry attempts: {planner_retry_attempts}."] if planner_retry_attempts else []),
                    *error_detail,
                ],
            )
            self.update_fields(
                session_id,
                report_intent_json=blocked_intent.model_dump_json(),
                report_storyboard_json=blocked_storyboard.model_dump_json(),
                report_contract_json=blocked_contract.model_dump_json(),
                run_state_json=final_run_state.model_dump_json(),
                methodology_json=None,
                stage="report_contract_blocked",
            )
        except Exception as exc:
            message = f"Report contract drafting failed unexpectedly: {exc}"
            blocked_contract = self._placeholder_report_contract(
                request,
                status="blocked",
                quality_notes=[message],
            )
            blocked_intent = self._placeholder_report_intent(
                request,
                status="blocked",
                quality_notes=[message],
            )
            blocked_storyboard = self._placeholder_report_storyboard(
                request,
                status="blocked",
                quality_notes=[message],
            )
            final_run_state = self._persist_run_state(
                session_id,
                module="contract",
                status="blocked",
                report_contract_status="blocked",
                started_at=started_at,
                progress_phase=None,
                last_error=message,
                retry_hint="Retry report-contract drafting after the Module 3 planner is available.",
                detail=[message],
            )
            self.update_fields(
                session_id,
                report_intent_json=blocked_intent.model_dump_json(),
                report_storyboard_json=blocked_storyboard.model_dump_json(),
                report_contract_json=blocked_contract.model_dump_json(),
                run_state_json=final_run_state.model_dump_json(),
                methodology_json=None,
                stage="report_contract_blocked",
            )
        finally:
            _clear_report_contract_job(session_id)

    def start_report_contract_draft(
        self,
        session_id: str,
        payload: ReportContractDraftRequest,
    ) -> SessionSnapshot:
        if _report_contract_job_running(session_id):
            return self.get_snapshot(session_id)

        request = self._build_report_contract_request(
            session_id,
            prompt=payload.prompt,
            follow_up_answers=payload.follow_up_answers,
        )
        prior_snapshot = self.get_snapshot(session_id)
        placeholder = self._placeholder_report_contract(
            request,
            status="drafting",
            quality_notes=["Reading the working-layer context before drafting the report contract."],
        )
        started_at = utc_now_iso()
        run_state = self._persist_run_state(
            session_id,
            module="contract",
            status="running",
            report_contract_status="drafting",
            started_at=started_at,
            progress_phase="Reading working-layer context",
            last_error=None,
            retry_hint="Local planning model is drafting the report contract. This can take up to a few minutes.",
            detail=[
                "Reading the working-layer context.",
                "Preparing the report-contract prompt.",
            ],
        )
        self.update_fields(
            session_id,
            report_intent_json=self._placeholder_report_intent(
                request,
                status="drafting",
                quality_notes=placeholder.quality_notes,
            ).model_dump_json(),
            report_storyboard_json=self._placeholder_report_storyboard(
                request,
                status="drafting",
                quality_notes=placeholder.quality_notes,
            ).model_dump_json(),
            report_contract_json=placeholder.model_dump_json(),
            intent_brief_json=None,
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            report_plan_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            refinement_history_json="[]",
            evaluation_results_json=None,
            methodology_json=None,
            run_state_json=run_state.model_dump_json(),
            stage="report_contract_drafting",
        )

        worker = threading.Thread(
            target=self._run_report_contract_job,
            args=(session_id, request),
            kwargs={"started_at": started_at, "prior_snapshot": prior_snapshot},
            daemon=True,
        )
        _register_report_contract_job(session_id, worker)
        worker.start()
        return self.get_snapshot(session_id)

    def start_report_intent_draft(
        self,
        session_id: str,
        payload: ReportIntentDraftRequest,
    ) -> SessionSnapshot:
        return self.start_report_contract_draft(
            session_id,
            ReportContractDraftRequest(
                prompt=payload.prompt,
                follow_up_answers=payload.follow_up_answers,
            ),
        )

    def generate_report_suggestions(
        self,
        session_id: str,
        payload: ReportSuggestionsRequest,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        current_contract = snapshot.report_contract
        current_intent = snapshot.report_intent
        current_storyboard = snapshot.report_storyboard
        prompt = (
            (payload.prompt or "").strip()
            or (current_contract.raw_prompt.strip() if current_contract and current_contract.raw_prompt.strip() else "")
            or (current_intent.raw_prompt.strip() if current_intent and current_intent.raw_prompt.strip() else "")
            or "Suggest the strongest grounded report questions this dataset can answer."
        )
        follow_up_answers = dict(current_contract.follow_up_answers) if current_contract is not None else {}
        request = self._build_report_contract_request(
            session_id,
            prompt=prompt,
            follow_up_answers=follow_up_answers,
        )

        visible_suggestions = (
            current_contract.suggested_questions
            if current_contract is not None
            else current_intent.suggested_questions
            if current_intent is not None
            else []
        )
        current_batch_id = next(
            (
                suggestion.suggestion_batch_id
                for suggestion in visible_suggestions
                if suggestion.suggestion_batch_id
            ),
            None,
        )
        inherited_exclusions = (
            [
                suggestion.question
                for suggestion in visible_suggestions
                if suggestion.question.strip()
            ]
            if payload.prior_batch_id is not None and payload.prior_batch_id == current_batch_id
            else []
        )
        excluded_questions = list(
            dict.fromkeys(
                [
                    *(payload.excluded_questions or []),
                    *inherited_exclusions,
                ]
            )
        )

        preferred_provider = None
        preferred_model = None
        effective_provider = None
        effective_model = None
        fallback_reason = None
        planner_retry_hint = None
        planner_retry_attempts = 0

        try:
            provider = report_contract_planner.create_report_contract_planner_provider()
            preferred_provider = getattr(provider, "preferred_provider", provider.provider_name)
            preferred_model = getattr(provider, "preferred_model", provider.model_name)
            effective_provider = getattr(provider, "effective_provider", provider.provider_name)
            effective_model = getattr(provider, "effective_model", provider.model_name)
            fallback_reason = getattr(provider, "fallback_reason", None)
            planner_retry_hint = getattr(provider, "retry_hint", None)
            planner_retry_attempts = getattr(provider, "runtime_retry_attempts", 0)
            launcher_runtime = snapshot.ai_runtime or ai_runtime.launcher_runtime_from_env()
            initial_local_guided_batch = (
                getattr(provider, "provider_name", "") == "ollama"
                and launcher_runtime.launcher_selection in {"local_best_quality", "local_fast_fallback", "local_ollama"}
                and payload.prior_batch_id is None
                and not visible_suggestions
            )
            if initial_local_guided_batch:
                effective_provider = "deterministic"
                effective_model = "deterministic-report-suggestions"
                fallback_reason = "Local guided flow used deterministic starter suggestions so Module 3 could load immediately."
                planner_retry_hint = "Use Refresh questions when you want a fuller regenerated suggestion batch after the guided step is visible."
                planner_retry_attempts = 0
                suggestion_batch = report_contract_planner.fallback_report_suggestion_batch(
                    request,
                    excluded_questions=excluded_questions,
                    desired_count=max(3, min(payload.desired_count, 3)),
                    note=fallback_reason,
                )
            else:
                suggestion_batch = self._generate_suggestion_batch_with_provider(
                    provider,
                    request,
                    excluded_questions=excluded_questions,
                    desired_count=payload.desired_count,
                    fallback_note="Provider did not implement Module 3 grounded question generation.",
                )
        except ValueError as exc:
            effective_provider = getattr(exc, "effective_provider", effective_provider)
            effective_model = getattr(exc, "effective_model", effective_model)
            fallback_reason = getattr(exc, "fallback_reason", fallback_reason)
            planner_retry_hint = getattr(exc, "retry_hint", planner_retry_hint)
            planner_retry_attempts = getattr(exc, "retry_attempts", planner_retry_attempts) or 0
            suggestion_batch = report_contract_planner.fallback_report_suggestion_batch(
                request,
                excluded_questions=excluded_questions,
                desired_count=payload.desired_count,
                note=str(exc),
            )

        quality_note = (
            f"Generated {len(suggestion_batch.suggestions)} grounded question opportunity"
            f"{'' if len(suggestion_batch.suggestions) == 1 else 'ies'} for Module 3."
        )
        lineage_note = (
            f"Regenerated a new question batch after excluding the prior suggestion batch {payload.prior_batch_id}."
            if payload.prior_batch_id is not None and payload.prior_batch_id == current_batch_id
            else None
        )
        suggestion_quality_notes = list(
            dict.fromkeys(
                [
                    *suggestion_batch.notes,
                    quality_note,
                    *([lineage_note] if lineage_note else []),
                    *([fallback_reason] if fallback_reason else []),
                ]
            )
        )[:12]

        updated_contract = (
            current_contract
            if current_contract is not None
            else self._placeholder_report_contract(
                request,
                status="draft",
                suggested_questions=suggestion_batch.suggestions,
                quality_notes=suggestion_quality_notes,
            )
        ).model_copy(
            update={
                "raw_prompt": request.prompt,
                "business_question": current_contract.business_question if current_contract is not None else request.prompt.strip(),
                "report_mode": (
                    current_contract.report_mode
                    if current_contract is not None
                    else report_contract_planner._report_mode_from_prompt(request.prompt)
                ),
                "suggested_questions": suggestion_batch.suggestions,
                "quality_notes": list(
                    dict.fromkeys(
                        [
                            *(current_contract.quality_notes if current_contract is not None else []),
                            *suggestion_quality_notes,
                        ]
                    )
                )[:12],
                "preferred_strategy_provider": preferred_provider,
                "preferred_strategy_model": preferred_model,
                "strategy_provider": effective_provider,
                "strategy_model": effective_model,
                "strategy_fallback_reason": fallback_reason,
                "strategy_retry_hint": planner_retry_hint,
                "strategy_input_tokens": suggestion_batch.usage_input_tokens,
                "strategy_output_tokens": suggestion_batch.usage_output_tokens,
                "strategy_total_tokens": suggestion_batch.usage_total_tokens,
                "strategy_estimated_cost_usd": suggestion_batch.estimated_cost_usd,
            }
        )
        updated_intent = (
            current_intent
            if current_intent is not None
            else self._placeholder_report_intent(
                request,
                status="draft",
                suggested_questions=suggestion_batch.suggestions,
                quality_notes=suggestion_quality_notes,
            )
        ).model_copy(
            update={
                "raw_prompt": request.prompt,
                "operator_question": current_intent.operator_question if current_intent is not None else request.prompt.strip(),
                "report_mode": updated_contract.report_mode,
                "suggested_questions": suggestion_batch.suggestions,
                "quality_notes": list(
                    dict.fromkeys(
                        [
                            *(current_intent.quality_notes if current_intent is not None else []),
                            *suggestion_quality_notes,
                        ]
                    )
                )[:12],
                "preferred_strategy_provider": preferred_provider,
                "preferred_strategy_model": preferred_model,
                "strategy_provider": effective_provider,
                "strategy_model": effective_model,
                "strategy_fallback_reason": fallback_reason,
                "strategy_retry_hint": planner_retry_hint,
                "strategy_input_tokens": suggestion_batch.usage_input_tokens,
                "strategy_output_tokens": suggestion_batch.usage_output_tokens,
                "strategy_total_tokens": suggestion_batch.usage_total_tokens,
                "strategy_estimated_cost_usd": suggestion_batch.estimated_cost_usd,
            }
        )
        updated_storyboard = (
            current_storyboard
            if current_storyboard is not None
            else self._placeholder_report_storyboard(
                request,
                status="draft",
                quality_notes=suggestion_quality_notes,
            )
        ).model_copy(
            update={
                "report_mode": updated_contract.report_mode,
                "quality_notes": list(
                    dict.fromkeys(
                        [
                            *(current_storyboard.quality_notes if current_storyboard is not None else []),
                            *suggestion_quality_notes,
                        ]
                    )
                )[:12],
            }
        )

        self._record_ai_runtime_usage(
            session_id,
            module_key="module3",
            provider=effective_provider,
            model=effective_model,
            desired_provider=preferred_provider,
            desired_model=preferred_model,
            fallback_reason=fallback_reason,
            retry_hint=planner_retry_hint,
            input_tokens=suggestion_batch.usage_input_tokens,
            output_tokens=suggestion_batch.usage_output_tokens,
            total_tokens=suggestion_batch.usage_total_tokens,
            estimated_cost_usd=suggestion_batch.estimated_cost_usd,
            note="Module 3 question generation",
        )
        run_state = self._persist_run_state(
            session_id,
            module="contract",
            status="complete",
            report_contract_status=updated_contract.status,
            started_at=snapshot.run_state.started_at if snapshot.run_state and snapshot.run_state.module == "contract" else None,
            progress_phase=None,
            last_error=None,
            retry_hint=planner_retry_hint,
            detail=[
                f"Desired runtime: {preferred_provider} / {preferred_model}.",
                f"Effective runtime: {effective_provider} / {effective_model}.",
                *([fallback_reason] if fallback_reason else []),
                *([f"Planner retry attempts: {planner_retry_attempts}."] if planner_retry_attempts else []),
                *suggestion_quality_notes[:4],
            ],
        )
        self.update_fields(
            session_id,
            report_contract_json=updated_contract.model_dump_json(),
            report_intent_json=updated_intent.model_dump_json(),
            report_storyboard_json=updated_storyboard.model_dump_json(),
            run_state_json=run_state.model_dump_json(),
            methodology_json=None,
        )
        return self.get_snapshot(session_id)

    def confirm_report_contract(
        self,
        session_id: str,
        payload: ReportContractConfirmRequest,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        current_contract = snapshot.report_contract
        if current_contract is None:
            raise ValueError("Draft the report contract before confirming it.")
        if current_contract.status == "drafting":
            raise ValueError("The report contract is still drafting. Wait for the draft to finish before confirming it.")

        request = self._build_report_contract_request(
            session_id,
            prompt=current_contract.raw_prompt,
            follow_up_answers={**current_contract.follow_up_answers, **payload.follow_up_answers},
        )
        merged_contract = report_contract_planner.merge_report_contract_confirmation(
            current_contract,
            business_question=payload.business_question,
            decision_summary=current_contract.decision_summary,
            audience=payload.audience,
            analysis_type=payload.analysis_type,
            recommended_archetype=payload.recommended_archetype,
            primary_measure=payload.primary_measure,
            comparison_measure=payload.comparison_measure,
            primary_dimension=payload.primary_dimension,
            primary_time_field=payload.primary_time_field,
            follow_up_answers=payload.follow_up_answers,
            caveats=payload.caveats,
        )
        confirmed_contract = report_contract_planner.validate_confirmed_report_contract(
            merged_contract,
            request=request,
        )
        report_intent, report_storyboard, intent_brief = self._contract_bundle_from_contract(confirmed_contract)
        run_state = self._persist_run_state(
            session_id,
            module="contract",
            status="complete",
            report_contract_status="confirmed",
            progress_phase=None,
            last_error=None,
            retry_hint=None,
            detail=[
                f"Storyboard blocks: {len(confirmed_contract.analysis_blocks)}.",
                f"Confirmed archetype: {confirmed_contract.recommended_archetype}.",
                f"Primary measure: {confirmed_contract.primary_measure or 'record count fallback'}.",
            ],
        )
        self.update_fields(
            session_id,
            report_intent_json=report_intent.model_dump_json(),
            report_storyboard_json=report_storyboard.model_dump_json(),
            report_contract_json=confirmed_contract.model_dump_json(),
            intent_brief_json=intent_brief.model_dump_json(),
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            report_plan_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            refinement_history_json="[]",
            evaluation_results_json=None,
            methodology_json=None,
            run_state_json=run_state.model_dump_json(),
            stage="report_contract_confirmed",
        )
        return self.get_snapshot(session_id)

    def confirm_report_storyboard(
        self,
        session_id: str,
        payload: ReportStoryboardConfirmRequest,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        current_contract = snapshot.report_contract
        if current_contract is None:
            raise ValueError("Draft the report intent before confirming the storyboard.")
        merged_contract = report_contract_planner.merge_report_contract_confirmation(
            current_contract,
            business_question=payload.operator_question,
            decision_summary=payload.decision_summary,
            story_title=payload.story_title,
            audience=payload.audience,
            report_mode=payload.report_mode,
            analysis_type=payload.analysis_type,
            primary_metric_kind=payload.primary_metric_kind,
            primary_metric_id=payload.primary_metric_id,
            primary_formula_hint=payload.primary_formula_hint,
            primary_metric_unit=payload.primary_metric_unit,
            analysis_blocks=payload.blocks if payload.blocks else current_contract.analysis_blocks,
            follow_up_answers=payload.follow_up_answers,
            caveats=payload.caveats,
        )
        confirmed = report_contract_planner.validate_confirmed_report_contract(
            merged_contract,
            request=self._build_report_contract_request(
                session_id,
                prompt=current_contract.raw_prompt,
                follow_up_answers={**current_contract.follow_up_answers, **payload.follow_up_answers},
            ),
        )
        report_intent, report_storyboard, intent_brief = self._contract_bundle_from_contract(confirmed)
        if payload.story_title:
            report_storyboard = report_storyboard.model_copy(update={"story_title": payload.story_title})
        if payload.subtitle is not None:
            report_storyboard = report_storyboard.model_copy(update={"subtitle": payload.subtitle})
        if payload.report_mode is not None:
            report_storyboard = report_storyboard.model_copy(update={"report_mode": payload.report_mode})
            confirmed = confirmed.model_copy(update={"report_mode": payload.report_mode})
            report_intent = report_intent.model_copy(update={"report_mode": payload.report_mode})
        self.update_fields(
            session_id,
            report_intent_json=report_intent.model_dump_json(),
            report_storyboard_json=report_storyboard.model_dump_json(),
            report_contract_json=confirmed.model_dump_json(),
            intent_brief_json=intent_brief.model_dump_json(),
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            report_plan_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            refinement_history_json="[]",
            report_follow_up_thread_json="[]",
            evaluation_results_json=None,
            methodology_json=None,
            run_state_json=self._persist_run_state(
                session_id,
                module="contract",
                status="complete",
                report_contract_status="confirmed",
                progress_phase=None,
                last_error=None,
                retry_hint=None,
                detail=[
                    f"Confirmed storyboard with {len(report_storyboard.blocks)} sections.",
                    f"Archetype: {confirmed.recommended_archetype}.",
                ],
            ).model_dump_json(),
            stage="report_storyboard_confirmed",
        )
        return self.get_snapshot(session_id)

    def update_report_storyboard(
        self,
        session_id: str,
        payload: ReportStoryboardUpdateRequest,
        *,
        preserve_follow_up_thread: list[ReportFollowUpTurn] | None = None,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        storyboard = snapshot.report_storyboard
        contract = snapshot.report_contract
        if storyboard is None or contract is None or contract.status != "confirmed":
            raise ValueError("Confirm the storyboard before updating the report structure.")
        next_storyboard = storyboard.model_copy(
            update={
                "story_title": payload.story_title or storyboard.story_title,
                "subtitle": payload.subtitle if payload.subtitle is not None else storyboard.subtitle,
                "report_mode": payload.report_mode or storyboard.report_mode,
                "blocks": payload.blocks or storyboard.blocks,
            }
        )
        primary_block = next_storyboard.blocks[0] if next_storyboard.blocks else None
        next_contract_update = {
            "story_title": payload.story_title or contract.story_title,
            "analysis_blocks": next_storyboard.blocks,
            "report_mode": next_storyboard.report_mode,
            "decision_summary": (
                payload.decision_summary
                if payload.decision_summary is not None
                else contract.decision_summary
            ),
        }
        if primary_block is not None:
            next_contract_update.update(
                {
                    "primary_metric_kind": primary_block.metric_kind,
                    "primary_metric_id": primary_block.metric_id,
                    "primary_formula_hint": primary_block.formula_hint,
                    "primary_metric_unit": primary_block.unit,
                    "primary_measure": primary_block.primary_measure,
                    "comparison_measure": primary_block.comparison_measure,
                    "primary_dimension": primary_block.grouping_dimension,
                    "primary_time_field": primary_block.time_field,
                }
            )
        next_contract = contract.model_copy(
            update=next_contract_update
        )
        next_intent = (
            snapshot.report_intent.model_copy(
                update={
                    "report_mode": next_storyboard.report_mode,
                    "story_title": next_storyboard.story_title,
                }
            )
            if snapshot.report_intent is not None
            else None
        )
        follow_up_thread_json = (
            json.dumps([turn.model_dump(mode="json") for turn in preserve_follow_up_thread])
            if preserve_follow_up_thread is not None
            else "[]"
        )
        self.update_fields(
            session_id,
            report_intent_json=next_intent.model_dump_json() if next_intent is not None else None,
            report_storyboard_json=next_storyboard.model_dump_json(),
            report_contract_json=next_contract.model_dump_json(),
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            report_plan_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            report_follow_up_thread_json=follow_up_thread_json,
            methodology_json=None,
            evaluation_results_json=None,
            stage="report_storyboard_updated",
        )
        return self.get_snapshot(session_id)

    def get_or_build_report_plan(self, session_id: str) -> ReportPlan:
        row = self.get_row(session_id)
        if row["report_plan_json"]:
            return ReportPlan.model_validate_json(row["report_plan_json"])

        snapshot = self.get_snapshot(session_id)
        if not snapshot.cleaned_dataset:
            raise ValueError("Approve repairs before generating a report.")

        profile = snapshot.profile or self.get_or_build_profile(session_id)
        semantic_model = snapshot.semantic_model or self.get_or_build_semantic_model(session_id)
        report_intent = snapshot.report_intent
        report_storyboard = snapshot.report_storyboard
        report_contract = snapshot.report_contract
        if report_contract is None:
            if not snapshot.intent_brief:
                raise ValueError("Draft and confirm the report contract before report planning.")
            report_contract = self._legacy_report_contract_from_intent(
                session_id=session_id,
                semantic_model=semantic_model,
                intent_brief=snapshot.intent_brief,
                snapshot=snapshot,
            )
        elif report_contract.status != "confirmed":
            raise ValueError("Confirm the report contract before report planning.")
        methodology_summary = snapshot.methodology or self.get_or_build_methodology(session_id)
        report_plan = report_planning.build_report_plan(
            session_id=session_id,
            profile=profile,
            semantic_model=semantic_model,
            report_intent=report_intent,
            report_storyboard=report_storyboard,
            report_contract=report_contract,
            intent_brief=snapshot.intent_brief,
            methodology_summary=methodology_summary,
        )
        self.update_fields(session_id, report_plan_json=report_plan.model_dump_json(), stage="report_planned")
        return report_plan

    def get_or_build_computed_report_data(self, session_id: str) -> ComputedReportData:
        row = self.get_row(session_id)
        if row["computed_report_data_json"]:
            return ComputedReportData.model_validate_json(row["computed_report_data_json"])

        snapshot = self.get_snapshot(session_id)
        if not snapshot.cleaned_dataset:
            raise ValueError("Approve repairs before generating a report.")

        profile = snapshot.profile or self.get_or_build_profile(session_id)
        semantic_model = snapshot.semantic_model or self.get_or_build_semantic_model(session_id)
        if not snapshot.report_contract or snapshot.report_contract.status != "confirmed":
            raise ValueError("Confirm the report contract before computing report data.")
        report_plan = snapshot.report_plan or self.get_or_build_report_plan(session_id)
        dataframe = self._load_cleaned_dataframe(session_id)

        computed = deterministic_compute.build_report_data(
            session_id=session_id,
            dataframe=dataframe,
            profile=profile,
            semantic_model=semantic_model,
            intent_brief=self._effective_intent_brief(snapshot),
            report_plan=report_plan,
        )
        self.update_fields(
            session_id,
            computed_report_data_json=computed.model_dump_json(),
            stage="report_computed",
        )
        return computed

    def get_or_build_rendered_report(self, session_id: str) -> RenderedReport:
        row = self.get_row(session_id)
        if row["rendered_report_json"]:
            return RenderedReport.model_validate_json(row["rendered_report_json"])

        snapshot = self.get_snapshot(session_id)
        profile = snapshot.profile or self.get_or_build_profile(session_id)
        if not snapshot.report_contract or snapshot.report_contract.status != "confirmed":
            raise ValueError("Confirm the report contract before rendering a report.")
        report_plan = snapshot.report_plan or self.get_or_build_report_plan(session_id)
        computed_report_data = (
            snapshot.computed_report_data or self.get_or_build_computed_report_data(session_id)
        )
        report_brief_artifact = snapshot.report_brief or report_writer.build_report_brief(
            session_id=session_id,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            report_plan=report_plan,
            computed_report_data=computed_report_data,
        )
        if snapshot.report_brief is None:
            self._record_report_brief_usage(session_id, report_brief_artifact, note="Module 4 render preparation")

        rendered = report_rendering.build_rendered_report(
            session_id=session_id,
            profile=profile,
            report_brief=report_brief_artifact,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            report_contract=snapshot.report_contract,
            report_plan=report_plan,
            computed_report_data=computed_report_data,
        )
        self.update_fields(
            session_id,
            rendered_report_json=rendered.model_dump_json(),
            stage="report_generated",
        )
        return rendered

    def _persist_report_generation_run(
        self,
        session_id: str,
        *,
        status: str | None = None,
        current_stage: str | None = None,
        detail: list[str] | None = None,
        started_at: str | None = None,
        completed_at: str | None | object = _UNSET,
        auto_revised: bool | None = None,
        issues: list[str] | None = None,
        preferred_provider: str | None = None,
        preferred_model: str | None = None,
        effective_provider: str | None = None,
        effective_model: str | None = None,
        fallback_reason: str | None = None,
        retry_hint: str | None = None,
        retry_attempts: int | None = None,
        runtime_event: str | None | object = _UNSET,
        last_progress_at: str | None = None,
        active_operation: str | None = None,
        attempt_number: int | None = None,
        attempt_started_at: str | None | object = _UNSET,
        attempt_deadline_at: str | None | object = _UNSET,
        generation_token: str | None = None,
        recovery_count: int | None = None,
        stale_reason: str | None = None,
        watchdog_status: str | None = None,
        expected_generation_token: str | None = None,
    ) -> ReportGenerationRun:
        row, current = self._normalize_report_generation_run_row(session_id, self.get_row(session_id))
        current = current or ReportGenerationRun(session_id=session_id)
        if expected_generation_token is not None and current.generation_token not in {None, expected_generation_token}:
            return current
        now_iso = last_progress_at or utc_now_iso()
        next_active_operation = (
            _canonicalize_report_generation_active_operation(active_operation)
            if active_operation is not None
            else current.active_operation
        )
        next_stage = current.current_stage
        if current_stage is not None:
            next_stage = _canonicalize_report_generation_stage(current_stage, active_operation=next_active_operation)
            if next_stage is None:
                raise ValueError(f"Unsupported report generation stage: {current_stage}")
        next_runtime_event = runtime_event if runtime_event is not _UNSET else current.runtime_event
        next_run = current.model_copy(
            update={
                "status": status or current.status,
                "current_stage": next_stage,
                "detail": detail if detail is not None else current.detail,
                "started_at": started_at if started_at is not None else current.started_at,
                "completed_at": completed_at if completed_at is not _UNSET else current.completed_at,
                "auto_revised": auto_revised if auto_revised is not None else current.auto_revised,
                "issues": issues if issues is not None else current.issues,
                "preferred_provider": preferred_provider if preferred_provider is not None else current.preferred_provider,
                "preferred_model": preferred_model if preferred_model is not None else current.preferred_model,
                "effective_provider": effective_provider if effective_provider is not None else current.effective_provider,
                "effective_model": effective_model if effective_model is not None else current.effective_model,
                "fallback_reason": fallback_reason if fallback_reason is not None else current.fallback_reason,
                "retry_hint": retry_hint if retry_hint is not None else current.retry_hint,
                "retry_attempts": retry_attempts if retry_attempts is not None else current.retry_attempts,
                "runtime_event": next_runtime_event,
                "last_progress_at": now_iso,
                "last_stage_change_at": (
                    now_iso
                    if current_stage is not None and next_stage != current.current_stage
                    else current.last_stage_change_at
                ),
                "last_runtime_event_at": (
                    now_iso
                    if runtime_event is not _UNSET and runtime_event != current.runtime_event
                    else current.last_runtime_event_at
                ),
                "active_operation": next_active_operation,
                "attempt_number": attempt_number if attempt_number is not None else current.attempt_number,
                "attempt_started_at": (
                    attempt_started_at if attempt_started_at is not _UNSET else current.attempt_started_at
                ),
                "attempt_deadline_at": (
                    attempt_deadline_at if attempt_deadline_at is not _UNSET else current.attempt_deadline_at
                ),
                "generation_token": generation_token if generation_token is not None else current.generation_token,
                "recovery_count": recovery_count if recovery_count is not None else current.recovery_count,
                "stale_reason": stale_reason if stale_reason is not None else current.stale_reason,
                "watchdog_status": watchdog_status if watchdog_status is not None else current.watchdog_status,
            }
        )
        self.update_fields(session_id, report_generation_run_json=next_run.model_dump_json())
        return next_run

    def _persist_report_generation_runtime_event(
        self,
        session_id: str,
        event: report_writer.ReportWriterRuntimeEvent,
        *,
        expected_generation_token: str | None = None,
    ) -> ReportGenerationRun:
        return self._persist_report_generation_run(
            session_id,
            preferred_provider=event.preferred_provider,
            preferred_model=event.preferred_model,
            effective_provider=event.effective_provider,
            effective_model=event.effective_model,
            fallback_reason=event.fallback_reason,
            retry_hint=event.retry_hint,
            retry_attempts=event.retry_attempts,
            runtime_event=event.event_text,
            active_operation=event.active_operation,
            attempt_number=event.attempt_number,
            attempt_started_at=event.attempt_started_at,
            attempt_deadline_at=event.attempt_deadline_at,
            watchdog_status="lease_active" if event.attempt_deadline_at else "healthy",
            expected_generation_token=expected_generation_token,
        )

    def _report_generation_token_current(self, session_id: str, expected_generation_token: str | None) -> bool:
        if expected_generation_token is None:
            return True
        _, current = self._normalize_report_generation_run_row(session_id, self.get_row(session_id))
        return bool(current and current.generation_token == expected_generation_token)

    def _persist_report_outputs_if_current(
        self,
        session_id: str,
        *,
        report_plan: ReportPlan,
        report_brief_artifact: ReportBrief,
        quality_check: ReportQualityCheck,
        computed_report_data: ComputedReportData,
        rendered_report: RenderedReport,
        expected_generation_token: str | None,
    ) -> bool:
        if not self._report_generation_token_current(session_id, expected_generation_token):
            return False
        self.update_fields(
            session_id,
            report_plan_json=report_plan.model_dump_json(),
            report_brief_json=report_brief_artifact.model_dump_json(),
            report_quality_check_json=quality_check.model_dump_json(),
            computed_report_data_json=computed_report_data.model_dump_json(),
            rendered_report_json=rendered_report.model_dump_json(),
            methodology_json=None,
            stage="report_generated",
        )
        return True

    def _build_report_status_snapshot(
        self,
        session_id: str,
        row: sqlite3.Row | None = None,
        *,
        report_generation_run: ReportGenerationRun | None = None,
    ) -> ReportStatusSnapshot:
        current_row = row or self.get_row(session_id)
        if report_generation_run is None:
            current_row, report_generation_run = self._normalize_report_generation_run_row(session_id, current_row)
        return ReportStatusSnapshot(
            session=self.get_state(session_id),
            run_state=self._derive_run_state(current_row, report_generation_run=report_generation_run),
            report_generation_run=report_generation_run,
        )

    def _block_report_generation_run(
        self,
        session_id: str,
        run: ReportGenerationRun,
        *,
        reason: str,
        retry_hint: str,
    ) -> sqlite3.Row:
        detail = list(dict.fromkeys([reason, *(run.detail or [])]))[:4]
        self._persist_report_generation_run(
            session_id,
            status="blocked",
            current_stage="blocked",
            completed_at=utc_now_iso(),
            detail=detail,
            issues=[reason],
            preferred_provider=run.preferred_provider,
            preferred_model=run.preferred_model,
            effective_provider=run.effective_provider,
            effective_model=run.effective_model,
            fallback_reason=run.fallback_reason,
            retry_hint=retry_hint,
            retry_attempts=run.retry_attempts,
            runtime_event=reason,
            active_operation=run.active_operation,
            attempt_number=run.attempt_number,
            attempt_started_at=run.attempt_started_at,
            attempt_deadline_at=run.attempt_deadline_at,
            generation_token=run.generation_token,
            recovery_count=run.recovery_count,
            stale_reason=reason,
            watchdog_status="blocked",
        )
        self._persist_run_state(
            session_id,
            module="report",
            status="blocked",
            progress_phase=None,
            started_at=run.started_at,
            last_error=reason,
            retry_hint=retry_hint,
            detail=detail,
            expected_generation_token=run.generation_token,
        )
        self.update_fields(session_id, methodology_json=None, stage="report_generation_blocked")
        return self.get_row(session_id)

    def _start_report_generation_recovery(self, session_id: str, run: ReportGenerationRun, *, reason: str) -> sqlite3.Row:
        recovery_count = (run.recovery_count or 0) + 1
        generation_token = str(uuid4())
        started_at = run.started_at or utc_now_iso()
        detail = [
            "The prior Module 4 attempt stopped making progress before reaching a terminal state.",
            reason,
            "Recovering from the last durable report checkpoint.",
        ]
        self._persist_report_generation_run(
            session_id,
            status="running",
            current_stage=run.current_stage,
            detail=detail,
            started_at=started_at,
            completed_at=None,
            preferred_provider=run.preferred_provider,
            preferred_model=run.preferred_model,
            effective_provider=run.effective_provider,
            effective_model=run.effective_model,
            fallback_reason=run.fallback_reason,
            retry_hint="The stalled Module 4 attempt is being retried from the last durable checkpoint.",
            retry_attempts=run.retry_attempts,
            runtime_event="Attempt exceeded its lease, recovering from checkpoint.",
            active_operation="recovering_from_checkpoint",
            attempt_number=0,
            attempt_started_at=None,
            attempt_deadline_at=None,
            generation_token=generation_token,
            recovery_count=recovery_count,
            stale_reason=reason,
            watchdog_status="recovering",
        )
        self._persist_run_state(
            session_id,
            module="report",
            status="running",
            progress_phase="Recovering report generation",
            started_at=started_at,
            last_error=None,
            retry_hint="Recovering the report from the last durable checkpoint.",
            detail=detail,
            expected_generation_token=generation_token,
        )
        worker = threading.Thread(
            target=self._execute_report_generation,
            kwargs={"session_id": session_id, "started_at": started_at, "generation_token": generation_token},
            daemon=True,
        )
        _register_report_generation_job(session_id, generation_token, worker)
        worker.start()
        return self.get_row(session_id)

    def _reconcile_report_generation_watchdog(self, session_id: str, row: sqlite3.Row | None = None) -> sqlite3.Row:
        current_row = row or self.get_row(session_id)
        current_row, run = self._normalize_report_generation_run_row(session_id, current_row)
        if run is None or run.status != "running":
            return current_row

        now = datetime.now(timezone.utc)
        started_at = _parse_iso(run.started_at)
        last_progress_at = _parse_iso(run.last_progress_at or run.started_at)
        attempt_deadline_at = _parse_iso(run.attempt_deadline_at)
        worker_alive = _report_generation_worker_alive(session_id, run.generation_token)
        is_provider_phase = bool(run.active_operation and run.active_operation.startswith("drafting_report_brief_"))

        if started_at and (now - started_at).total_seconds() > REPORT_GENERATION_WALL_CLOCK_SECONDS:
            return self._block_report_generation_run(
                session_id,
                run,
                reason="Report generation exceeded the 15-minute wall-clock budget.",
                retry_hint="Retry report generation after narrowing the question or confirming the active provider is responsive.",
            )

        if run.watchdog_status == "recovering" and worker_alive:
            return current_row

        if is_provider_phase and attempt_deadline_at and now <= attempt_deadline_at and worker_alive:
            if run.watchdog_status != "lease_active":
                self._persist_report_generation_run(
                    session_id,
                    watchdog_status="lease_active",
                    expected_generation_token=run.generation_token,
                )
                return self.get_row(session_id)
            return current_row

        if is_provider_phase and attempt_deadline_at and now > attempt_deadline_at:
            if (run.recovery_count or 0) < REPORT_GENERATION_MAX_RECOVERY_COUNT:
                return self._start_report_generation_recovery(
                    session_id,
                    run,
                    reason="OpenAI attempt exceeded lease." if "openai" in (run.active_operation or "") else "Provider attempt exceeded lease.",
                )
            return self._block_report_generation_run(
                session_id,
                run,
                reason="Recovery exhausted after the provider attempt exceeded its lease.",
                retry_hint="Retry report generation after confirming the live provider or backup path is healthy.",
            )

        if not worker_alive:
            startup_reference = last_progress_at or started_at
            if (
                not _report_generation_worker_started(session_id, run.generation_token)
                and startup_reference
                and (now - startup_reference).total_seconds() <= REPORT_GENERATION_STARTUP_GRACE_SECONDS
            ):
                return current_row
            if is_provider_phase and (run.recovery_count or 0) < REPORT_GENERATION_MAX_RECOVERY_COUNT:
                return self._start_report_generation_recovery(
                    session_id,
                    run,
                    reason="The report-generation worker exited before persisting a terminal state.",
                )
            return self._block_report_generation_run(
                session_id,
                run,
                reason="Worker died before terminal state update.",
                retry_hint="Retry report generation after the current provider path is available.",
            )

        if (
            is_provider_phase
            and attempt_deadline_at is None
            and last_progress_at
            and (now - last_progress_at).total_seconds() > REPORT_LOCAL_STALE_SECONDS
        ):
            if (run.recovery_count or 0) < REPORT_GENERATION_MAX_RECOVERY_COUNT:
                return self._start_report_generation_recovery(
                    session_id,
                    run,
                    reason="Provider attempt stopped reporting lease metadata.",
                )
            return self._block_report_generation_run(
                session_id,
                run,
                reason="Recovery exhausted after provider lease tracking stopped reporting.",
                retry_hint="Retry report generation after confirming the active provider is healthy.",
            )

        if (
            not is_provider_phase
            and last_progress_at
            and (now - last_progress_at).total_seconds() > REPORT_LOCAL_STALE_SECONDS
        ):
            return self._block_report_generation_run(
                session_id,
                run,
                reason="Report generation stopped making backend progress during a deterministic phase.",
                retry_hint="Retry report generation after refreshing the session.",
            )

        return current_row

    def _should_skip_local_narrative_auto_revision(
        self,
        quality_check: ReportQualityCheck,
        report_brief: ReportBrief | None = None,
    ) -> bool:
        if report_brief is None:
            return False
        if not report_brief.reviewer_pass_applied:
            return False
        if (report_brief.strategy_provider or "").strip().lower() != "ollama":
            return False
        if (report_brief.strategy_model or "").strip().lower() != "qwen2.5:32b":
            return False
        non_pass_checks = [item for item in quality_check.checks if item.verdict != "pass"]
        if not non_pass_checks or any(item.verdict == "fail" for item in non_pass_checks):
            return False
        return all(
            item.fix_scope == "narrative"
            or item.check_id.startswith("narrative-")
            or item.check_id.startswith("section-")
            for item in non_pass_checks
        )

    def _report_auto_revision_focus(
        self,
        quality_check: ReportQualityCheck,
        report_brief: ReportBrief | None = None,
    ) -> list[str]:
        if self._should_skip_local_narrative_auto_revision(quality_check, report_brief):
            return []
        focus_ids = {
            "duplicate_or_template_filler_narrative",
            "executive_surface_contains_no_internal_noise",
            "question_coverage_wait_time",
            "metric_matches_question_average",
            "metric_matches_question_charges",
            "metric_matches_question",
            "section_answers_storyboard_question",
            "section_relevance_weak",
            "narrative-grounding",
            "narrative_writer_degraded",
        }
        focus = [
            item.fix_suggestion or item.summary
            for item in quality_check.checks
            if item.verdict != "pass"
            and (
                item.check_id in focus_ids
                or item.check_id.startswith("narrative-")
                or item.check_id.startswith("section-")
            )
        ]
        return [item for item in focus if item][:3]

    def _report_auto_fix_scopes(self, quality_check: ReportQualityCheck) -> list[str]:
        scopes: list[str] = []
        for item in quality_check.checks:
            if item.verdict == "pass" or not item.auto_fixable or not item.fix_scope:
                continue
            if item.fix_scope not in scopes:
                scopes.append(item.fix_scope)
        return scopes

    def _build_report_outputs(
        self,
        session_id: str,
        *,
        persist_generation_progress: bool = False,
        generation_token: str | None = None,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        profile = snapshot.profile or self.get_or_build_profile(session_id)
        semantic_model = snapshot.semantic_model or self.get_or_build_semantic_model(session_id)
        report_plan = snapshot.report_plan or self.get_or_build_report_plan(session_id)
        computed_report_data = snapshot.computed_report_data or self.get_or_build_computed_report_data(session_id)
        runtime_event_callback = (
            (lambda event: self._persist_report_generation_runtime_event(session_id, event, expected_generation_token=generation_token))
            if persist_generation_progress
            else None
        )
        if persist_generation_progress:
            self._persist_report_generation_run(
                session_id,
                current_stage="drafting_report_brief",
                detail=["Drafting the report brief and section rationale."],
                active_operation="drafting_report_brief",
                watchdog_status="healthy",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="running",
                progress_phase="Drafting report brief",
                detail=["Drafting the report brief and section rationale."],
                expected_generation_token=generation_token,
            )
        report_brief_artifact = report_writer.build_report_brief(
            session_id=session_id,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            report_plan=report_plan,
            computed_report_data=computed_report_data,
            runtime_event_callback=runtime_event_callback,
        )
        if not self._report_generation_token_current(session_id, generation_token):
            return self.get_snapshot(session_id)
        self._record_report_brief_usage(session_id, report_brief_artifact, note="Module 4 draft generation")
        if persist_generation_progress:
            self._persist_report_generation_run(
                session_id,
                current_stage="rendering_report",
                detail=["Rendering the report-first surface."],
                active_operation="rendering_report",
                attempt_number=0,
                attempt_started_at=None,
                attempt_deadline_at=None,
                watchdog_status="healthy",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="running",
                progress_phase="Rendering report",
                detail=["Rendering the report-first surface."],
                expected_generation_token=generation_token,
            )
        rendered_report = report_rendering.build_rendered_report(
            session_id=session_id,
            profile=profile,
            report_brief=report_brief_artifact,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            report_contract=snapshot.report_contract,
            report_plan=report_plan,
            computed_report_data=computed_report_data,
        )
        quality_check = report_quality.build_report_quality_check(
            session_id=session_id,
            semantic_model=semantic_model,
            report_plan=report_plan,
            computed_report_data=computed_report_data,
            report_brief=report_brief_artifact,
            rendered_report=rendered_report,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            report_contract=snapshot.report_contract,
        )
        auto_fixes_applied: list[str] = []
        auto_fix_scopes = self._report_auto_fix_scopes(quality_check)
        if any(scope in {"plan", "visual"} for scope in auto_fix_scopes):
            if persist_generation_progress:
                self._persist_report_generation_run(
                    session_id,
                    current_stage="repairing_plan",
                    detail=["QC flagged plan or visual fit issues. Running one deterministic repair pass before finalizing the draft."],
                    active_operation="repairing_plan",
                    attempt_number=0,
                    attempt_started_at=None,
                    attempt_deadline_at=None,
                    watchdog_status="healthy",
                    expected_generation_token=generation_token,
                )
                self._persist_run_state(
                    session_id,
                    module="report",
                    status="running",
                    progress_phase="Repairing plan",
                    detail=["QC flagged plan or visual fit issues. Running one deterministic repair pass before finalizing the draft."],
                    expected_generation_token=generation_token,
                )
            report_plan = report_planning.build_report_plan(
                session_id=session_id,
                profile=profile,
                semantic_model=semantic_model,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
                intent_brief=self._effective_intent_brief(snapshot),
                methodology_summary=snapshot.methodology,
            )
            computed_report_data = deterministic_compute.build_report_data(
                session_id=session_id,
                dataframe=self._load_cleaned_dataframe(session_id),
                profile=profile,
                semantic_model=semantic_model,
                intent_brief=self._effective_intent_brief(snapshot),
                report_plan=report_plan,
            )
            report_brief_artifact = report_writer.build_report_brief(
                session_id=session_id,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_plan=report_plan,
                computed_report_data=computed_report_data,
                previous_brief=report_brief_artifact,
                revision_focus=["Apply the QC fixes to section selection and visual choice before finalizing the narrative."],
                runtime_event_callback=runtime_event_callback,
            )
            if not self._report_generation_token_current(session_id, generation_token):
                return self.get_snapshot(session_id)
            self._record_report_brief_usage(session_id, report_brief_artifact, note="Module 4 auto repair")
            rendered_report = report_rendering.build_rendered_report(
                session_id=session_id,
                profile=profile,
                report_brief=report_brief_artifact,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
                report_plan=report_plan,
                computed_report_data=computed_report_data,
            )
            quality_check = report_quality.build_report_quality_check(
                session_id=session_id,
                semantic_model=semantic_model,
                report_plan=report_plan,
                computed_report_data=computed_report_data,
                report_brief=report_brief_artifact,
                rendered_report=rendered_report,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
            )
            auto_fixes_applied.append(
                "Ran one deterministic repair pass on section planning and visual selection after QC flagged question-fit or visual-fit issues."
            )
        if persist_generation_progress:
            self._persist_report_generation_run(
                session_id,
                current_stage="running_qc",
                detail=["Running semantic QC against the generated report draft."],
                active_operation="running_qc",
                attempt_number=0,
                attempt_started_at=None,
                attempt_deadline_at=None,
                watchdog_status="healthy",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="running",
                progress_phase="Running QC",
                detail=["Running semantic QC against the generated report draft."],
                expected_generation_token=generation_token,
            )
        auto_revised = False
        revision_focus = self._report_auto_revision_focus(quality_check, report_brief_artifact)
        if revision_focus:
            auto_revised = True
            if persist_generation_progress:
                self._persist_report_generation_run(
                    session_id,
                    current_stage="auto_revising",
                    detail=["QC flagged weak narrative quality. Rewriting the executive summary and section copy once before finalizing the draft."],
                    auto_revised=True,
                    active_operation="auto_revising",
                    watchdog_status="healthy",
                    expected_generation_token=generation_token,
                )
                self._persist_run_state(
                    session_id,
                    module="report",
                    status="running",
                    progress_phase="Auto revising",
                    detail=["QC flagged weak narrative quality. Rewriting the executive summary and section copy once before finalizing the draft."],
                    expected_generation_token=generation_token,
                )
            report_brief_artifact = report_writer.build_report_brief(
                session_id=session_id,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_plan=report_plan,
                computed_report_data=computed_report_data,
                previous_brief=report_brief_artifact,
                revision_focus=revision_focus,
                runtime_event_callback=runtime_event_callback,
            )
            if not self._report_generation_token_current(session_id, generation_token):
                return self.get_snapshot(session_id)
            self._record_report_brief_usage(session_id, report_brief_artifact, note="Module 4 auto revision")
            rendered_report = report_rendering.build_rendered_report(
                session_id=session_id,
                profile=profile,
                report_brief=report_brief_artifact,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
                report_plan=report_plan,
                computed_report_data=computed_report_data,
            )
            quality_check = report_quality.build_report_quality_check(
                session_id=session_id,
                semantic_model=semantic_model,
                report_plan=report_plan,
                computed_report_data=computed_report_data,
                report_brief=report_brief_artifact,
                rendered_report=rendered_report,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
            )
            auto_fixes_applied.append("Ran one automatic narrative revision pass after QC flagged wording or grounding issues.")
        if auto_fixes_applied:
            quality_check = quality_check.model_copy(
                update={
                    "auto_fixes_applied": list(dict.fromkeys([*quality_check.auto_fixes_applied, *auto_fixes_applied]))
                }
            )
        rendered_report = rendered_report.model_copy(update={"export_ready": not quality_check.export_blocked})
        if not self._persist_report_outputs_if_current(
            session_id,
            report_plan=report_plan,
            report_brief_artifact=report_brief_artifact,
            quality_check=quality_check,
            computed_report_data=computed_report_data,
            rendered_report=rendered_report,
            expected_generation_token=generation_token,
        ):
            return self.get_snapshot(session_id)
        if persist_generation_progress and auto_revised:
            self._persist_report_generation_run(
                session_id,
                auto_revised=True,
                expected_generation_token=generation_token,
            )
        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    def _execute_report_generation(self, session_id: str, *, started_at: str, generation_token: str) -> None:
        try:
            self._persist_report_generation_run(
                session_id,
                status="running",
                current_stage="interpreting_storyboard",
                started_at=started_at,
                detail=["Reading the confirmed storyboard and report intent."],
                issues=[],
                active_operation="interpreting_storyboard",
                generation_token=generation_token,
                stale_reason=None,
                watchdog_status="healthy",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="running",
                progress_phase="Interpreting storyboard",
                started_at=started_at,
                last_error=None,
                retry_hint="Report generation is running in the background.",
                detail=["Reading the confirmed storyboard and report intent."],
                expected_generation_token=generation_token,
            )
            self._persist_report_generation_run(
                session_id,
                current_stage="compiling_plan",
                detail=["Compiling a deterministic report plan from the confirmed storyboard."],
                active_operation="compiling_plan",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="running",
                progress_phase="Compiling plan",
                started_at=started_at,
                detail=["Compiling a deterministic report plan from the confirmed storyboard."],
                expected_generation_token=generation_token,
            )
            self.get_or_build_report_plan(session_id)
            self._persist_report_generation_run(
                session_id,
                current_stage="computing_metrics",
                detail=["Computing metrics and section payloads from the cleaned working layer."],
                active_operation="computing_metrics",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="running",
                progress_phase="Computing metrics",
                started_at=started_at,
                detail=["Computing metrics and section payloads from the cleaned working layer."],
                expected_generation_token=generation_token,
            )
            self.get_or_build_computed_report_data(session_id)
            self._build_report_outputs(session_id, persist_generation_progress=True, generation_token=generation_token)
            if not self._report_generation_token_current(session_id, generation_token):
                return
            self._persist_report_generation_run(
                session_id,
                status="complete",
                current_stage="complete",
                completed_at=utc_now_iso(),
                detail=["Report generation completed.", "QC verdict is attached to the report snapshot."],
                active_operation="complete",
                attempt_number=0,
                attempt_started_at=None,
                attempt_deadline_at=None,
                watchdog_status="healthy",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="complete",
                progress_phase=None,
                started_at=started_at,
                last_error=None,
                retry_hint=None,
                detail=["Report generated.", "QC verdict attached."],
                expected_generation_token=generation_token,
            )
        except Exception as exc:
            if not self._report_generation_token_current(session_id, generation_token):
                return
            message = str(exc)
            detail = list(getattr(exc, "detail", []) or [message])
            retry_hint = getattr(exc, "retry_hint", None)
            self._persist_report_generation_run(
                session_id,
                status="blocked",
                current_stage="blocked",
                completed_at=utc_now_iso(),
                detail=detail,
                issues=[message],
                preferred_provider=getattr(exc, "preferred_provider", None),
                preferred_model=getattr(exc, "preferred_model", None),
                effective_provider=getattr(exc, "effective_provider", None),
                effective_model=getattr(exc, "effective_model", None),
                fallback_reason=getattr(exc, "fallback_reason", None),
                retry_hint=retry_hint,
                retry_attempts=getattr(exc, "retry_attempts", None),
                runtime_event=retry_hint or getattr(exc, "fallback_reason", None),
                active_operation="blocked",
                watchdog_status="blocked",
                expected_generation_token=generation_token,
            )
            self._persist_run_state(
                session_id,
                module="report",
                status="blocked",
                progress_phase=None,
                started_at=started_at,
                last_error=message,
                retry_hint=(
                    retry_hint
                    or "Adjust the storyboard or retry report generation after the invalid metric pairing is fixed."
                ),
                detail=detail,
                expected_generation_token=generation_token,
            )
            self.update_fields(session_id, methodology_json=None, stage="report_generation_blocked")
        finally:
            _clear_report_generation_job(session_id, generation_token)

    def start_report_generation(
        self,
        session_id: str,
        *,
        preserve_follow_up_thread: list[ReportFollowUpTurn] | None = None,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        if not snapshot.cleaned_dataset:
            raise ValueError("Approve repairs before generating a report.")
        if not snapshot.report_contract or snapshot.report_contract.status != "confirmed":
            raise ValueError("Confirm the report contract before generating a report.")
        if _report_generation_job_running(session_id):
            return snapshot

        started_at = utc_now_iso()
        generation_token = str(uuid4())
        self.update_fields(
            session_id,
            report_plan_json=None,
            report_brief_json=None,
            report_generation_run_json=None,
            report_quality_check_json=None,
            computed_report_data_json=None,
            rendered_report_json=None,
            evaluation_results_json=None,
            report_follow_up_thread_json=(
                json.dumps([turn.model_dump(mode="json") for turn in preserve_follow_up_thread])
                if preserve_follow_up_thread is not None
                else "[]"
            ),
            methodology_json=None,
            stage="report_generation_started",
        )
        self._persist_report_generation_run(
            session_id,
            status="running",
            current_stage="interpreting_storyboard",
            started_at=started_at,
            detail=["Reading the confirmed storyboard and report intent."],
            issues=[],
            active_operation="interpreting_storyboard",
            generation_token=generation_token,
            recovery_count=0,
            stale_reason=None,
            watchdog_status="healthy",
        )
        self._persist_run_state(
            session_id,
            module="report",
            status="running",
            progress_phase="Interpreting storyboard",
            started_at=started_at,
            last_error=None,
            retry_hint="Report generation is running in the background.",
            detail=["Reading the confirmed storyboard and report intent."],
            expected_generation_token=generation_token,
        )
        worker = threading.Thread(
            target=self._execute_report_generation,
            kwargs={"session_id": session_id, "started_at": started_at, "generation_token": generation_token},
            daemon=True,
        )
        _register_report_generation_job(session_id, generation_token, worker)
        worker.start()
        return self.get_snapshot(session_id)

    def adjust_report(
        self,
        session_id: str,
        payload: ReportStoryboardUpdateRequest,
        *,
        preserve_follow_up_thread: list[ReportFollowUpTurn] | None = None,
    ) -> SessionSnapshot:
        self.update_report_storyboard(
            session_id,
            payload,
            preserve_follow_up_thread=preserve_follow_up_thread,
        )
        return self.start_report_generation(
            session_id,
            preserve_follow_up_thread=preserve_follow_up_thread,
        )

    def rerun_report_quality_check(self, session_id: str) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        if not snapshot.report_plan or not snapshot.computed_report_data:
            raise ValueError("Generate the report before rerunning report QC.")
        semantic_model = snapshot.semantic_model or self.get_or_build_semantic_model(session_id)
        quality_check = report_quality.build_report_quality_check(
            session_id=session_id,
            semantic_model=semantic_model,
            report_plan=snapshot.report_plan,
            computed_report_data=snapshot.computed_report_data,
            report_brief=snapshot.report_brief,
            rendered_report=snapshot.rendered_report,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            report_contract=snapshot.report_contract,
        )
        rendered_report = snapshot.rendered_report
        rendered_payload = (
            rendered_report.model_copy(update={"export_ready": not quality_check.export_blocked})
            if rendered_report is not None
            else None
        )
        self.update_fields(
            session_id,
            report_quality_check_json=quality_check.model_dump_json(),
            rendered_report_json=rendered_payload.model_dump_json() if rendered_payload is not None else None,
            methodology_json=None,
            stage="report_qc_reran",
        )
        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    def refine_report(
        self,
        session_id: str,
        payload: RefinementRequest,
        *,
        preserve_follow_up_thread: list[ReportFollowUpTurn] | None = None,
    ) -> SessionSnapshot:
        snapshot = self.get_snapshot(session_id)
        if not snapshot.report_contract or snapshot.report_contract.status != "confirmed":
            raise ValueError("Confirm the report contract before refining the report.")
        if not snapshot.report_plan or not snapshot.rendered_report or not snapshot.computed_report_data:
            raise ValueError("Generate the report before requesting refinement.")

        semantic_model = snapshot.semantic_model or self.get_or_build_semantic_model(session_id)
        report_plan = snapshot.report_plan
        rendered_report = snapshot.rendered_report
        computed_report_data = snapshot.computed_report_data
        profile = snapshot.profile or self.get_or_build_profile(session_id)
        refinement_history = list(snapshot.refinement_history)
        effective_intent_brief = self._effective_intent_brief(snapshot)
        if effective_intent_brief is None:
            raise ValueError("A report intent is required before refinement can run.")
        needs_recompute, candidate_intent = refinement.determine_recompute(
            scope=payload.scope,
            instruction=payload.instruction,
            current_intent=effective_intent_brief,
            semantic_model=semantic_model,
        )

        if needs_recompute and candidate_intent is not None:
            candidate_contract = self._legacy_report_contract_from_intent(
                session_id=session_id,
                semantic_model=semantic_model,
                intent_brief=candidate_intent,
                snapshot=snapshot,
            )
            candidate_report_intent, candidate_storyboard, _ = self._contract_bundle_from_contract(candidate_contract)
            next_plan = report_planning.build_report_plan(
                session_id=session_id,
                profile=profile,
                semantic_model=semantic_model,
                report_intent=candidate_report_intent,
                report_storyboard=candidate_storyboard,
                report_contract=candidate_contract,
                intent_brief=candidate_intent,
                methodology_summary=snapshot.methodology or self.get_or_build_methodology(session_id),
            )
            dataframe = self._load_cleaned_dataframe(session_id)
            next_computed = deterministic_compute.build_report_data(
                session_id=session_id,
                dataframe=dataframe,
                profile=profile,
                semantic_model=semantic_model,
                intent_brief=candidate_intent,
                report_plan=next_plan,
            )
            next_brief = report_writer.build_report_brief(
                session_id=session_id,
                report_intent=candidate_report_intent,
                report_storyboard=candidate_storyboard,
                report_plan=next_plan,
                computed_report_data=next_computed,
            )
            self._record_report_brief_usage(session_id, next_brief, note="Module 4 refinement recompute")
            next_rendered = report_rendering.build_rendered_report(
                session_id=session_id,
                profile=profile,
                report_brief=next_brief,
                report_intent=candidate_report_intent,
                report_storyboard=candidate_storyboard,
                report_contract=candidate_contract,
                report_plan=next_plan,
                computed_report_data=next_computed,
            )
            next_quality_check = report_quality.build_report_quality_check(
                session_id=session_id,
                semantic_model=semantic_model,
                report_plan=next_plan,
                computed_report_data=next_computed,
                report_brief=next_brief,
                rendered_report=next_rendered,
                report_intent=candidate_report_intent,
                report_storyboard=candidate_storyboard,
                report_contract=candidate_contract,
            )
            next_rendered = next_rendered.model_copy(update={"export_ready": not next_quality_check.export_blocked})
            next_rendered.revision_count = len(refinement_history) + 1
            refinement_record = RefinementRecord(
                instruction=payload.instruction,
                scope=payload.scope,
                recomputed=True,
                updated_prompt=candidate_intent.raw_prompt,
                result_summary=[
                    f"Recomputed the report after interpreting the refinement as a {candidate_intent.analysis_type} request.",
                    f"Selected archetype: {next_plan.archetype}.",
                ],
            )
            refinement_history.append(refinement_record)
            self.update_fields(
                session_id,
                report_intent_json=candidate_report_intent.model_dump_json(),
                report_storyboard_json=candidate_storyboard.model_dump_json(),
                report_contract_json=candidate_contract.model_dump_json(),
                intent_brief_json=candidate_intent.model_dump_json(),
                report_plan_json=next_plan.model_dump_json(),
                report_brief_json=next_brief.model_dump_json(),
                report_quality_check_json=next_quality_check.model_dump_json(),
                computed_report_data_json=next_computed.model_dump_json(),
                rendered_report_json=next_rendered.model_dump_json(),
                refinement_history_json=json.dumps(
                    [entry.model_dump(mode="json") for entry in refinement_history]
                ),
                report_follow_up_thread_json=(
                    json.dumps([turn.model_dump(mode="json") for turn in preserve_follow_up_thread])
                    if preserve_follow_up_thread is not None
                    else "[]"
                ),
                evaluation_results_json=None,
                methodology_json=None,
                stage="report_refined",
            )
        else:
            next_plan, next_rendered, refinement_record = refinement.apply_wording_refinement(
                rendered_report=rendered_report,
                computed_report_data=computed_report_data,
                report_plan=report_plan,
                instruction=payload.instruction,
                scope=payload.scope,
                prior_refinements=refinement_history,
            )
            next_brief = report_writer.build_report_brief(
                session_id=session_id,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_plan=next_plan,
                computed_report_data=computed_report_data,
                previous_brief=snapshot.report_brief,
                revision_focus=[payload.instruction, f"Scope: {payload.scope}"],
            )
            self._record_report_brief_usage(session_id, next_brief, note="Module 4 wording refinement")
            next_rendered = report_rendering.build_rendered_report(
                session_id=session_id,
                profile=profile,
                report_brief=next_brief,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
                report_plan=next_plan,
                computed_report_data=computed_report_data,
            ).model_copy(update={"revision_count": getattr(next_rendered, "revision_count", 0)})
            next_quality_check = report_quality.build_report_quality_check(
                session_id=session_id,
                semantic_model=semantic_model,
                report_plan=next_plan,
                computed_report_data=computed_report_data,
                report_brief=next_brief,
                rendered_report=next_rendered,
                report_intent=snapshot.report_intent,
                report_storyboard=snapshot.report_storyboard,
                report_contract=snapshot.report_contract,
            )
            next_rendered = next_rendered.model_copy(update={"export_ready": not next_quality_check.export_blocked})
            refinement_history.append(refinement_record)
            self.update_fields(
                session_id,
                report_plan_json=next_plan.model_dump_json(),
                report_brief_json=next_brief.model_dump_json(),
                report_quality_check_json=next_quality_check.model_dump_json(),
                rendered_report_json=next_rendered.model_dump_json(),
                refinement_history_json=json.dumps(
                    [entry.model_dump(mode="json") for entry in refinement_history]
                ),
                report_follow_up_thread_json=json.dumps(
                    [
                        turn.model_dump(mode="json")
                        for turn in (
                            preserve_follow_up_thread
                            if preserve_follow_up_thread is not None
                            else snapshot.report_follow_up_thread
                        )
                    ]
                ),
                evaluation_results_json=None,
                methodology_json=None,
                stage="report_refined",
            )

        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    def export_html(self, session_id: str) -> tuple[str, str]:
        snapshot = self.get_snapshot(session_id)
        effective_intent_brief = self._effective_intent_brief(snapshot)
        if not effective_intent_brief:
            raise ValueError("Confirm the report contract before exporting the report.")
        if not snapshot.report_plan or not snapshot.rendered_report:
            raise ValueError("Generate the report before requesting export.")
        if snapshot.report_quality_check and snapshot.report_quality_check.export_blocked:
            raise ValueError("Report export is blocked until the report QC issues are resolved.")

        methodology_summary = snapshot.methodology or self.get_or_build_methodology(session_id)
        artifact, html_payload, issues = report_export.create_html_export(
            settings=self.settings,
            session_id=session_id,
            report_plan=snapshot.report_plan,
            rendered_report=snapshot.rendered_report,
            methodology=methodology_summary,
            refinements=snapshot.refinement_history,
            intent_brief=effective_intent_brief,
        )
        if issues:
            raise ValueError("HTML export is not ready: " + " ".join(issues))
        next_rendered = report_export.attach_export_artifact(snapshot.rendered_report, artifact)
        self.update_fields(
            session_id,
            rendered_report_json=next_rendered.model_dump_json(),
            methodology_json=None,
            stage="exported_html",
        )
        self.get_or_build_methodology(session_id)
        return html_payload, artifact.file_name

    def export_pdf(self, session_id: str) -> tuple[str, str]:
        snapshot = self.get_snapshot(session_id)
        if not snapshot.rendered_report:
            raise ValueError("Generate the report before requesting PDF export.")
        effective_intent_brief = self._effective_intent_brief(snapshot)
        if not effective_intent_brief or not snapshot.report_plan:
            raise ValueError("Confirm the report contract and generate the report before requesting PDF export.")
        if snapshot.report_quality_check and snapshot.report_quality_check.export_blocked:
            raise ValueError("Report export is blocked until the report QC issues are resolved.")

        methodology_summary = snapshot.methodology or self.get_or_build_methodology(session_id)
        html_artifact, _, issues = report_export.create_html_export(
            settings=self.settings,
            session_id=session_id,
            report_plan=snapshot.report_plan,
            rendered_report=snapshot.rendered_report,
            methodology=methodology_summary,
            refinements=snapshot.refinement_history,
            intent_brief=effective_intent_brief,
        )
        if issues:
            raise ValueError("PDF export is not ready: " + " ".join(issues))
        pdf_artifact = report_export.create_pdf_export(self.settings, session_id, html_artifact)
        next_rendered = report_export.attach_export_artifact(snapshot.rendered_report, html_artifact)
        next_rendered = report_export.attach_export_artifact(next_rendered, pdf_artifact)
        self.update_fields(
            session_id,
            rendered_report_json=next_rendered.model_dump_json(),
            methodology_json=None,
            stage="exported_pdf",
        )
        self.get_or_build_methodology(session_id)
        return pdf_artifact.file_path, pdf_artifact.file_name

    def run_evaluation(self, session_id: str) -> SessionSnapshot:
        evaluation_results = evaluation.run_fixture_eval_suite(self.settings)
        storage.write_eval_results(self.settings, session_id, evaluation_results.model_dump_json(indent=2))
        self.update_fields(
            session_id,
            evaluation_results_json=evaluation_results.model_dump_json(),
            methodology_json=None,
            stage="evaluated",
        )
        self.get_or_build_methodology(session_id)
        return self.get_snapshot(session_id)

    def generate_report(self, session_id: str) -> SessionSnapshot:
        return self.start_report_generation(session_id)

    def get_or_build_methodology(self, session_id: str) -> AuditMethodologySummary:
        snapshot = self.get_snapshot(session_id)
        row = self.get_row(session_id)
        raw_dataset_path = row["raw_upload_path"]
        profile = snapshot.profile
        if profile is None and raw_dataset_path:
            profile = self.get_or_build_profile(session_id)
        methodology_summary = methodology.build_methodology_summary(
            session_id=session_id,
            raw_dataset_path=raw_dataset_path,
            cleaned_dataset=snapshot.cleaned_dataset,
            profile=profile,
            transformation_log=snapshot.transformation_log,
            repair_plan=snapshot.repair_plan,
            repair_execution_receipt=snapshot.repair_execution_receipt,
            working_layer_summary=snapshot.working_layer_summary,
            residual_risk_summary=snapshot.residual_risk_summary,
            modeling_readiness=snapshot.modeling_readiness,
            semantic_pack=snapshot.semantic_pack,
            semantic_model=snapshot.semantic_model,
            report_contract=snapshot.report_contract,
            report_intent=snapshot.report_intent,
            report_storyboard=snapshot.report_storyboard,
            intent_brief=snapshot.intent_brief,
            refinement_history=snapshot.refinement_history,
            evaluation_results=snapshot.evaluation_results,
            report_plan=snapshot.report_plan,
            report_brief=snapshot.report_brief,
            report_generation_run=snapshot.report_generation_run,
            computed_report_data=snapshot.computed_report_data,
            rendered_report=snapshot.rendered_report,
            report_quality_check=snapshot.report_quality_check,
            ai_runtime_metadata=snapshot.ai_runtime or ai_runtime.launcher_runtime_from_env(),
        )
        self.update_fields(
            session_id,
            methodology_json=methodology_summary.model_dump_json(),
        )
        return methodology_summary
