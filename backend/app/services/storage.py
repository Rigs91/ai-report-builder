from __future__ import annotations

from pathlib import Path
import shutil
from uuid import uuid4

import polars as pl
from fastapi import UploadFile

from app.config import AppSettings
from app.models.contracts import CleanedDatasetVersion, TransformationLogEntry


def _safe_name(filename: str) -> str:
    return "".join(char if char.isalnum() or char in {".", "-", "_"} else "_" for char in filename)


async def save_upload(settings: AppSettings, session_id: str, upload: UploadFile) -> tuple[str, Path]:
    settings.ensure_directories()
    session_dir = settings.raw_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    file_name = _safe_name(upload.filename or "upload.csv")
    saved_path = session_dir / f"{uuid4().hex[:8]}_{file_name}"
    saved_path.write_bytes(await upload.read())
    return file_name, saved_path


async def save_semantic_pack_upload(settings: AppSettings, session_id: str, upload: UploadFile) -> tuple[str, Path]:
    settings.ensure_directories()
    session_dir = settings.semantic_pack_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    file_name = _safe_name(upload.filename or "semantic-pack.xlsx")
    saved_path = session_dir / f"{uuid4().hex[:8]}_{file_name}"
    saved_path.write_bytes(await upload.read())
    return file_name, saved_path


def copy_upload_from_path(settings: AppSettings, session_id: str, source_path: str | Path) -> tuple[str, Path]:
    settings.ensure_directories()
    source = Path(source_path)
    session_dir = settings.raw_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    file_name = _safe_name(source.name)
    saved_path = session_dir / f"{uuid4().hex[:8]}_{file_name}"
    shutil.copy2(source, saved_path)
    return file_name, saved_path


def write_semantic_pack_cache(
    settings: AppSettings,
    session_id: str,
    *,
    workbook_name: str,
    payload: str,
) -> Path:
    settings.ensure_directories()
    session_dir = settings.semantic_pack_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    target_path = session_dir / f"{uuid4().hex[:10]}_{_safe_name(Path(workbook_name).stem)}.json"
    target_path.write_text(payload, encoding="utf-8")
    return target_path


def write_cleaned_dataset(
    settings: AppSettings,
    session_id: str,
    upload_name: str,
    dataframe: pl.DataFrame,
    applied_actions: list[str],
    excluded_fields: list[str],
    protected_fields: list[str] | None = None,
    safe_for_modeling_fields: list[str] | None = None,
    restricted_fields: list[str] | None = None,
) -> CleanedDatasetVersion:
    settings.ensure_directories()
    version_id = uuid4().hex[:10]
    session_dir = settings.working_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    cleaned_path = session_dir / f"{version_id}_cleaned.csv"
    dataframe.write_csv(cleaned_path)
    return CleanedDatasetVersion(
        session_id=session_id,
        version_id=version_id,
        source_upload_name=upload_name,
        cleaned_path=str(cleaned_path),
        row_count=dataframe.height,
        column_count=dataframe.width,
        applied_actions=applied_actions,
        excluded_fields=excluded_fields,
        protected_fields=protected_fields or [],
        safe_for_modeling_fields=safe_for_modeling_fields or [],
        restricted_fields=restricted_fields or [],
    )


def write_transformation_log(
    settings: AppSettings,
    session_id: str,
    entries: list[TransformationLogEntry],
) -> Path:
    settings.ensure_directories()
    log_path = settings.logs_dir / f"{session_id}.jsonl"
    with log_path.open("w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(entry.model_dump_json())
            handle.write("\n")
    return log_path


def write_html_export(settings: AppSettings, session_id: str, file_name: str, html: str) -> Path:
    settings.ensure_directories()
    session_dir = settings.html_output_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    target_path = session_dir / _safe_name(file_name)
    target_path.write_text(html, encoding="utf-8")
    return target_path


def write_pdf_export(settings: AppSettings, session_id: str, file_name: str, pdf_bytes: bytes) -> Path:
    settings.ensure_directories()
    session_dir = settings.pdf_output_dir / session_id
    session_dir.mkdir(parents=True, exist_ok=True)
    target_path = session_dir / _safe_name(file_name)
    target_path.write_bytes(pdf_bytes)
    return target_path


def write_eval_results(settings: AppSettings, session_id: str, payload: str) -> Path:
    settings.ensure_directories()
    target_path = settings.eval_dir / f"{session_id}.json"
    target_path.write_text(payload, encoding="utf-8")
    return target_path
