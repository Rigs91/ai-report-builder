from __future__ import annotations

import json
from pathlib import Path

from app.config import AppSettings
from app.models.contracts import DemoDatasetInfo


PUBLIC_SAMPLE_DEMOS: tuple[dict[str, object], ...] = (
    {
        "dataset_id": "hc_showcase_payer_balance_denial",
        "title": "Payer balance and denial demo",
        "description": "Healthcare showcase workbook optimized for payer-plan balance, denial burden, and revenue-cycle reporting.",
        "acceptable_report_archetypes": ["Executive Summary", "Comparison Report", "Diagnostic / Outlier Report"],
        "primary_file": "healthcare_showcase_1000.xlsx",
        "preferred_domain": "healthcare",
    },
    {
        "dataset_id": "hc_upload_wait_by_patient_segment",
        "title": "ED waits by patient segment demo",
        "description": "Clinical encounter workbook optimized for ED wait-time, patient segment, and throughput reporting.",
        "acceptable_report_archetypes": ["Operational Monitoring View", "Comparison Report", "Trend Analysis"],
        "primary_file": "clinical_encounter_demo_500.xlsx",
        "preferred_domain": "healthcare",
    },
)


def _fixtures_root(settings: AppSettings) -> Path:
    return settings.root_dir / "fixtures" / "golden-datasets"


def _sample_datasets_root(settings: AppSettings) -> Path:
    return settings.root_dir / "sample datasets"


def _demo_info_from_payload(payload: dict[str, object]) -> DemoDatasetInfo:
    return DemoDatasetInfo(
        dataset_id=str(payload["dataset_id"]),
        title=str(payload["title"]),
        description=str(payload["description"]),
        acceptable_report_archetypes=[str(item) for item in payload.get("acceptable_report_archetypes", [])],
        primary_file=str(payload.get("primary_file", "data.csv")),
    )


def preferred_domain_for_demo(dataset_id: str) -> str:
    for payload in PUBLIC_SAMPLE_DEMOS:
        if payload["dataset_id"] == dataset_id:
            return str(payload.get("preferred_domain") or "auto")
    return "healthcare" if "healthcare" in dataset_id or dataset_id.startswith("hc_") else "auto"


def list_demo_datasets(settings: AppSettings) -> list[DemoDatasetInfo]:
    datasets: list[DemoDatasetInfo] = []
    sample_root = _sample_datasets_root(settings)
    for payload in PUBLIC_SAMPLE_DEMOS:
        if (sample_root / str(payload["primary_file"])).exists():
            datasets.append(_demo_info_from_payload(payload))

    datasets.extend(list_fixture_demo_datasets(settings))
    return datasets


def list_fixture_demo_datasets(settings: AppSettings) -> list[DemoDatasetInfo]:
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
    for payload in PUBLIC_SAMPLE_DEMOS:
        if payload["dataset_id"] == slug:
            data_path = _sample_datasets_root(settings) / str(payload["primary_file"])
            if not data_path.exists():
                raise ValueError(f"Demo dataset '{slug}' is missing its primary file.")
            return _demo_info_from_payload(payload), data_path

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
