from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


@dataclass(frozen=True)
class AppSettings:
    app_name: str
    root_dir: Path
    data_dir: Path
    raw_dir: Path
    semantic_pack_dir: Path
    working_dir: Path
    logs_dir: Path
    eval_dir: Path
    tmp_dir: Path
    output_dir: Path
    html_output_dir: Path
    pdf_output_dir: Path
    sqlite_path: Path
    duckdb_path: Path
    contract_dir: Path

    def ensure_directories(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.semantic_pack_dir.mkdir(parents=True, exist_ok=True)
        self.working_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.eval_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.html_output_dir.mkdir(parents=True, exist_ok=True)
        self.pdf_output_dir.mkdir(parents=True, exist_ok=True)
        self.contract_dir.mkdir(parents=True, exist_ok=True)


def get_settings() -> AppSettings:
    root_dir = Path(__file__).resolve().parents[2]
    runtime_root_override = os.environ.get("AI_REPORT_BUILDER_RUNTIME_ROOT", "").strip()
    if runtime_root_override:
        runtime_root = Path(runtime_root_override).expanduser()
        data_dir = runtime_root / "data"
        output_dir = runtime_root / "output"
        tmp_dir = runtime_root / "tmp"
    elif "PYTEST_CURRENT_TEST" in os.environ:
        runtime_root = root_dir / "tmp" / f"pytest-{os.getpid()}"
        data_dir = runtime_root / "data"
        output_dir = runtime_root / "output"
        tmp_dir = runtime_root / "tmp"
    else:
        data_dir = root_dir / "data"
        output_dir = root_dir / "output"
        tmp_dir = root_dir / "tmp"
    return AppSettings(
        app_name="AI First Report Builder",
        root_dir=root_dir,
        data_dir=data_dir,
        raw_dir=data_dir / "raw",
        semantic_pack_dir=data_dir / "semantic-packs",
        working_dir=data_dir / "working",
        logs_dir=data_dir / "logs",
        eval_dir=data_dir / "evals",
        tmp_dir=tmp_dir,
        output_dir=output_dir,
        html_output_dir=output_dir / "html",
        pdf_output_dir=output_dir / "pdf",
        sqlite_path=data_dir / "app.db",
        duckdb_path=data_dir / "analytics.duckdb",
        contract_dir=root_dir / "packages" / "contracts" / "schemas",
    )
