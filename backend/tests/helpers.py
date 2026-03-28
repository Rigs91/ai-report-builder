from __future__ import annotations

import json
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT_DIR / "fixtures" / "golden-datasets"
SAMPLE_DATASET_DIR = ROOT_DIR / "sample datasets"


def load_manifest(dataset_key: str) -> dict:
    return json.loads((FIXTURE_DIR / dataset_key / "manifest.json").read_text(encoding="utf-8"))


def dataset_path(dataset_key: str) -> Path:
    return FIXTURE_DIR / dataset_key / "data.csv"


def sample_dataset_path(filename: str) -> Path:
    return SAMPLE_DATASET_DIR / filename
