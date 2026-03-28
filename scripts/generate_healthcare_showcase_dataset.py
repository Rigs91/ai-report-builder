from __future__ import annotations

import argparse
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.services.showcase_dataset import SHOWCASE_ROW_COUNT, SHOWCASE_SEED, write_healthcare_showcase_artifacts


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate the deterministic healthcare showcase workbook and companion files.")
    parser.add_argument("--rows", type=int, default=SHOWCASE_ROW_COUNT, help="Number of encounter rows to generate.")
    parser.add_argument("--seed", type=int, default=SHOWCASE_SEED, help="Deterministic RNG seed.")
    parser.add_argument(
        "--output-xlsx",
        default=str(REPO_ROOT / "sample datasets" / "healthcare_showcase_1000.xlsx"),
        help="Path to the output workbook.",
    )
    parser.add_argument(
        "--output-csv",
        default=str(REPO_ROOT / "sample datasets" / "healthcare_showcase_1000.csv"),
        help="Path to the companion CSV.",
    )
    parser.add_argument(
        "--output-notes",
        default=str(REPO_ROOT / "sample datasets" / "healthcare_showcase_1000.notes.md"),
        help="Path to the dataset notes markdown file.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    dataframe = write_healthcare_showcase_artifacts(
        output_xlsx=Path(args.output_xlsx).resolve(),
        output_csv=Path(args.output_csv).resolve(),
        output_notes=Path(args.output_notes).resolve(),
        rows=args.rows,
        seed=args.seed,
    )
    print(
        f"Generated healthcare showcase dataset: rows={len(dataframe)} cols={len(dataframe.columns)} "
        f"xlsx={Path(args.output_xlsx).resolve()}"
    )


if __name__ == "__main__":
    main()
