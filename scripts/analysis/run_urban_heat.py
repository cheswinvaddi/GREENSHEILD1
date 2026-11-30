"""Run the Phase 6 analysis, map generation, report, and output validation."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from scripts.analysis.analyze_urban_heat import analyze, write_report  # noqa: E402
from scripts.analysis.prepare_hotspots import prepare  # noqa: E402
from scripts.analysis.validate_urban_heat import validate  # noqa: E402
from scripts.analysis.visualize_urban_heat import visualize  # noqa: E402


def run(*, overwrite: bool = False) -> dict[str, object]:
    prepare(overwrite=overwrite)
    metrics = analyze(overwrite=overwrite)
    maps = visualize(metrics, overwrite=overwrite)
    write_report(metrics, overwrite=overwrite)
    validation = validate()
    print(
        "Phase 6 validation passed: "
        f"{validation['scenes_validated']} scenes, "
        f"{validation['georeferenced_rasters_validated']} georeferenced rasters, "
        f"{validation['visualizations_validated']} visualizations. "
        f"Generated {len(maps)} maps."
    )
    return validation


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace only Phase 6 outputs; does not modify source or Phase 3–5 products.",
    )
    args = parser.parse_args()
    run(overwrite=args.overwrite)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
