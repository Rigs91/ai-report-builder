from __future__ import annotations

import argparse
import sys
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.services.evaluation import run_fixture_eval_suite


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the deterministic fixture evaluation suite.")
    parser.add_argument(
        "--output",
        required=True,
        help="Path to the JSON file that should receive the evaluation results.",
    )
    parser.add_argument(
        "--dataset-id",
        action="append",
        default=[],
        help="Limit the fixture evaluation suite to one or more golden dataset ids.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    settings = get_settings()
    settings.ensure_directories()
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    results = run_fixture_eval_suite(settings, dataset_ids=args.dataset_id)
    output_path.write_text(results.model_dump_json(indent=2), encoding="utf-8")
    print(f"Wrote {output_path}")


if __name__ == "__main__":
    main()
