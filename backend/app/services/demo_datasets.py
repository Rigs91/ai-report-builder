from __future__ import annotations

import json
from pathlib import Path

from app.config import AppSettings
from app.models.contracts import DemoDatasetInfo


def _fixtures_root(settings: AppSettings) -> Path:
    return settings.root_dir / "fixtures" / "golden-datasets"


def list_demo_datasets(settings: AppSettings) -> list[DemoDatasetInfo]:
    datasets: list[DemoDatasetInfo] = []
    fixtures_root = _fixtures_root(settings)
    for manifest_path in sorted(fixtures_root.glob("*/manifest.json")):
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        datasets.append(
            DemoDatasetInfo(
                dataset_id=payload["dataset_id"],
                title=payload["title"],
                description=payload["description"],
                acceptable_report_archetypes=payload.get("acceptable_report_archetypes", []),
                primary_file=payload.get("primary_file", "data.csv"),
            )
        )
    return datasets


def resolve_demo_dataset(settings: AppSettings, slug: str) -> tuple[DemoDatasetInfo, Path]:
    manifest_path = _fixtures_root(settings) / slug / "manifest.json"
    if not manifest_path.exists():
        raise ValueError(f"Unknown demo dataset '{slug}'.")

    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    dataset = DemoDatasetInfo(
        dataset_id=payload["dataset_id"],
        title=payload["title"],
        description=payload["description"],
        acceptable_report_archetypes=payload.get("acceptable_report_archetypes", []),
        primary_file=payload.get("primary_file", "data.csv"),
    )
    data_path = manifest_path.parent / dataset.primary_file
    if not data_path.exists():
        raise ValueError(f"Demo dataset '{slug}' is missing its primary file.")
    return dataset, data_path
