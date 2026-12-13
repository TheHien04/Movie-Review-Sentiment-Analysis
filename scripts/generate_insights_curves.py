"""Export chart assets from the evaluation artifact without re-scoring test data."""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import ARTIFACTS_DIR, load_evaluation_artifact, sanitize_for_json  # noqa: E402


def main():
    artifact = load_evaluation_artifact()
    if not artifact or not artifact.get("curves"):
        raise SystemExit("Missing curves in evaluation.json. Run: make evaluate")

    payload = sanitize_for_json(
        {
            "generated_at": artifact.get("generated_at"),
            "splits": artifact["curves"],
        }
    )
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS_DIR / "insights_curves.json").write_text(
        json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )

    calibration = sanitize_for_json(
        {
            "generated_at": artifact.get("generated_at"),
            "splits": {
                split: values.get("calibration_curve")
                for split, values in artifact["curves"].items()
                if values.get("calibration_curve") is not None
            },
        }
    )
    (ARTIFACTS_DIR / "calibration.json").write_text(
        json.dumps(calibration, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )

    frontend_data = PROJECT_ROOT / "frontend" / "data"
    frontend_data.mkdir(parents=True, exist_ok=True)
    (frontend_data / "calibration.json").write_text(
        json.dumps(calibration, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    bundle = (
        "// Generated from artifacts/results/evaluation.json\n"
        "window.CINESENTIMENT_CALIBRATION = "
        + json.dumps(calibration, indent=2, allow_nan=False)
        + ";\n"
    )
    (frontend_data / "calibration-data.js").write_text(bundle, encoding="utf-8")
    print("Exported chart data from evaluation.json")


if __name__ == "__main__":
    main()
