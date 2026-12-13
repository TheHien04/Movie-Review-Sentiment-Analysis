"""Synchronize the printable statistics report from the final evaluation artifact."""
from __future__ import annotations

import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
VERSION_FILE = PROJECT_ROOT / "VERSION"
DOC_PATH = PROJECT_ROOT / "docs" / "STATS_REPORT.md"
sys.path.insert(0, str(PROJECT_ROOT))

from backend.ml_core import (  # noqa: E402
    ARTIFACTS_DIR,
    derived_classification_stats,
    load_evaluation_artifact,
)

MARKER_START = "<!-- AUTO_STATS_START -->"
MARKER_END = "<!-- AUTO_STATS_END -->"


def percent(value: float | None, digits: int = 2) -> str:
    if value is None:
        return "not available"
    return f"{value * 100:.{digits}f}%"


def percentage_points(value: float | None) -> str:
    if value is None:
        return "not available"
    return f"{value * 100:+.2f} pp"


def interval_text(interval: dict, *, as_percent: bool = True, digits: int = 2) -> str:
    low, high = interval.get("low"), interval.get("high")
    if low is None or high is None:
        return "not available"
    if as_percent:
        return f"{percent(low, digits)}–{percent(high, digits)}"
    return f"{low:.{digits}f}–{high:.{digits}f}"


def p_value_text(value: float | None) -> str:
    if value is None:
        return "not available"
    return "<0.0001" if value < 0.0001 else f"{value:.4f}"


def build_auto_block(artifact: dict) -> str:
    test = artifact.get("splits", {}).get("test", {}).get("metrics", {})
    if not test:
        return "No final test metrics are present. Run `make evaluate` after training.\n"

    ci = test.get("confidence_intervals", {})
    lines = [
        "### Primary results: DistilBERT on test",
        "",
        "| Metric | Estimate | 95% CI |",
        "|---|---:|---:|",
    ]
    for key, label in (
        ("accuracy", "Accuracy"),
        ("f1", "F1"),
        ("precision", "Precision"),
        ("recall", "Recall"),
    ):
        if key not in test:
            continue
        interval = ci.get(key, {})
        ci_text = (
            f"{percent(interval['low'])}–{percent(interval['high'])}"
            if interval.get("low") is not None and interval.get("high") is not None
            else "not available"
        )
        lines.append(f"| {label} | {percent(test[key])} | {ci_text} |")

    sample_size = test.get("n_samples")
    sample_text = f"{sample_size:,}" if isinstance(sample_size, int) else "unknown"
    ranking_metrics = []
    for key, label in (
        ("roc_auc", "ROC-AUC"),
        ("average_precision", "average precision"),
    ):
        if test.get(key) is None:
            continue
        ranking_metrics.append(
            f"{label}: {percent(test[key])}"
            f" (95% CI {interval_text(ci.get(key, {}))})"
        )
    ranking_text = "; ".join(value for value in ranking_metrics if value)
    lines.extend(
        [
            "",
            f"Test size: **n = {sample_text}**. Threshold: **0.5**.",
            f"Ranking metrics: {ranking_text}." if ranking_text else "",
        ]
    )
    matrix = test.get("confusion_matrix")
    if matrix:
        derived = derived_classification_stats(matrix)
        lines.extend(
            [
                "",
                "| Confusion matrix | Predicted negative | Predicted positive |",
                "|---|---:|---:|",
                f"| Actual negative | {matrix[0][0]:,} | {matrix[0][1]:,} |",
                f"| Actual positive | {matrix[1][0]:,} | {matrix[1][1]:,} |",
                "",
                f"Sensitivity: {percent(derived['sensitivity'])}; "
                f"specificity: {percent(derived['specificity'])}; "
                f"balanced accuracy: {percent(derived['balanced_accuracy'])}.",
            ]
        )

    baselines = artifact.get("baselines", {})
    if baselines:
        lines.extend(
            [
                "",
                "### Test metrics by baseline",
                "",
                "| Baseline | Accuracy | F1 | Δ accuracy vs DistilBERT | Δ F1 vs DistilBERT |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for name, baseline_block in sorted(baselines.items()):
            baseline = baseline_block.get("splits", {}).get("test", {}).get("metrics", {})
            if not baseline:
                continue
            lines.append(
                f"| {name.replace('_', ' ')} | {percent(baseline.get('accuracy'))} | "
                f"{percent(baseline.get('f1'))} | "
                f"{percentage_points(test.get('accuracy') - baseline.get('accuracy')) if test.get('accuracy') is not None and baseline.get('accuracy') is not None else 'not available'} | "
                f"{percentage_points(test.get('f1') - baseline.get('f1')) if test.get('f1') is not None and baseline.get('f1') is not None else 'not available'} |"
            )

    hypothesis = artifact.get("hypothesis_tests", {}).get("test", {})
    comparisons = hypothesis.get("comparisons", {})
    correction = hypothesis.get("multiple_comparison_correction", {})
    correction_results = correction.get("results", {})
    if comparisons:
        lines.extend(
            [
                "",
                "### Paired tests across the fixed baseline family",
                "",
                "| Baseline | Test | Estimate / discordances | Simultaneous FW95 CI | Raw p | Adjusted p | Decision |",
                "|---|---|---:|---:|---:|---:|---|",
            ]
        )
        for name, comparison in sorted(comparisons.items()):
            mcnemar = comparison.get("mcnemar", {})
            test_key = f"{name}_mcnemar"
            corrected = correction_results.get(test_key, {})
            lines.append(
                f"| {name.replace('_', ' ')} | McNemar | b={mcnemar.get('discordant_b')}, c={mcnemar.get('discordant_c')} | — | "
                f"{p_value_text(mcnemar.get('p_value'))} | "
                f"{p_value_text(corrected.get('p_value_adjusted'))} | "
                f"{'significant' if corrected.get('significant_bonferroni') else 'not significant'} |"
            )
            for metric, result in sorted(comparison.get("bootstrap_difference", {}).items()):
                test_key = f"{name}_bootstrap_{metric}"
                corrected = correction_results.get(test_key, {})
                interval = (
                    f"{percentage_points(result.get('ci_low'))}–"
                    f"{percentage_points(result.get('ci_high'))}"
                )
                lines.append(
                    f"| {name.replace('_', ' ')} | Paired bootstrap Δ {metric} | "
                    f"{percentage_points(result.get('mean_diff'))} | {interval} | "
                    f"{p_value_text(result.get('p_value_two_sided'))} | "
                    f"{p_value_text(corrected.get('p_value_adjusted'))} | "
                    f"{'significant' if corrected.get('significant_bonferroni') else 'not significant'} |"
                )
        lines.extend(
            [
                "",
                "A non-significant result is insufficient evidence of a difference; it does not establish equivalence.",
                f"Bonferroni family: **{correction.get('n_tests', len(correction_results))} tests**.",
            ]
        )

        score_labels = {
            "roc_auc": ("ROC-AUC", True, "higher is better"),
            "average_precision": ("Average precision", True, "higher is better"),
            "brier_score": ("Brier score", False, "lower is better"),
            "log_loss": ("Log loss", False, "lower is better"),
            "ece_10_bin": ("ECE (10 bins)", False, "lower is better"),
        }
        score_rows = []
        for name, comparison in sorted(comparisons.items()):
            score_differences = comparison.get(
                "paired_probability_score_difference", {}
            )
            for metric, (label, as_percent, direction) in score_labels.items():
                result = score_differences.get(metric)
                if not result:
                    continue
                if as_percent:
                    estimate = percentage_points(result.get("mean_diff"))
                    interval = (
                        f"{percentage_points(result.get('ci_low'))}–"
                        f"{percentage_points(result.get('ci_high'))}"
                    )
                else:
                    estimate = f"{result.get('mean_diff', float('nan')):+.4f}"
                    interval = (
                        f"{result.get('ci_low', float('nan')):+.4f}–"
                        f"{result.get('ci_high', float('nan')):+.4f}"
                    )
                score_rows.append(
                    f"| {name.replace('_', ' ')} | {label} | {estimate} | "
                    f"{interval} | {direction} |"
                )
        if score_rows:
            lines.extend(
                [
                    "",
                    "### Paired probability-score differences (simultaneous intervals)",
                    "",
                    "Δ = DistilBERT − baseline, using the same class-stratified review resamples for both models.",
                    "All 21 paired difference intervals (3 baselines × accuracy, F1, and 5 probability scores) use Bonferroni adjustment for 95% family-wise coverage and 20,000 resamples. The table shows the 15 probability-score rows; accuracy/F1 are listed with the paired tests above. These intervals add no p-values to the separate nine-test hypothesis family.",
                    "",
                    "| Baseline | Score | Δ estimate | Simultaneous FW95 CI | Direction |",
                    "|---|---|---:|---:|---|",
                    *score_rows,
                ]
            )

    calibration = artifact.get("curves", {}).get("test", {}).get("calibration_curve", {})
    if calibration:
        score_cis = calibration.get("confidence_intervals", {})
        brier_ci = interval_text(
            score_cis.get("brier_score", {}), as_percent=False, digits=4
        )
        log_loss_ci = interval_text(
            score_cis.get("log_loss", {}), as_percent=False, digits=4
        )
        ece_ci = interval_text(
            score_cis.get("ece", {}), as_percent=False, digits=4
        )
        lines.extend(
            [
                "",
                f"Probability scores: Brier score {calibration.get('brier_score', float('nan')):.4f} "
                f"(95% CI {brier_ci}); log loss {calibration.get('log_loss', float('nan')):.4f} "
                f"(95% CI {log_loss_ci}); ECE ({calibration.get('n_bins', 10)} equal-width bins) "
                f"{calibration.get('ece', float('nan')):.4f} (95% CI {ece_ci}).",
                "Intervals use a class-stratified percentile bootstrap of held-out rows for ranking and probability scores. "
                "They quantify test-sample uncertainty, not variation from retraining the model.",
            ]
        )
    return "\n".join(lines) + "\n"


def sync_version(text: str) -> str:
    version = VERSION_FILE.read_text(encoding="utf-8").strip()
    return re.sub(
        r"^\*\*Version:\*\* [^·]+",
        f"**Version:** {version}",
        text,
        count=1,
        flags=re.MULTILINE,
    )


def main():
    artifact = load_evaluation_artifact()
    if not artifact:
        raise SystemExit(f"Missing {ARTIFACTS_DIR / 'evaluation.json'} — run: make evaluate")
    if not DOC_PATH.is_file():
        raise SystemExit(f"Missing {DOC_PATH}")

    text = sync_version(DOC_PATH.read_text(encoding="utf-8"))
    if MARKER_START not in text or MARKER_END not in text:
        raise SystemExit(f"Missing report markers in {DOC_PATH}")
    before, rest = text.split(MARKER_START, 1)
    _, after = rest.split(MARKER_END, 1)
    new_text = before + MARKER_START + "\n\n" + build_auto_block(artifact) + MARKER_END + after
    DOC_PATH.write_text(new_text, encoding="utf-8")
    print(f"Updated {DOC_PATH}")


if __name__ == "__main__":
    main()
