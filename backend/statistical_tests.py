"""Paired statistical tests and effect sizes for classifier comparisons."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import numpy as np
from sklearn.metrics import (
    average_precision_score,
    roc_auc_score,
)

from backend.evaluation import (
    _binary_confusion_metric_arrays,
    _validated_labels,
    _validated_probabilities,
    _validated_threshold,
    compute_classification_metrics,
)


def mcnemar_test(
    y_true: np.ndarray,
    pred_a: np.ndarray,
    pred_b: np.ndarray,
    baseline_name: str = "tfidf_logistic",
) -> Dict[str, Any]:
    """
    McNemar test for paired classifier errors on the same labeled samples.
    Uses exact binomial inference for fewer than 25 discordant pairs and the
    continuity-corrected chi-square approximation otherwise.
    """
    y_true = _validated_labels(y_true)
    pred_a = _validated_labels(pred_a)
    pred_b = _validated_labels(pred_b)
    if len(pred_a) != len(y_true) or len(pred_b) != len(y_true):
        raise ValueError(
            "McNemar inputs must have the same non-zero sample count"
        )
    correct_a = pred_a == y_true
    correct_b = pred_b == y_true
    b = int(np.sum(correct_a & ~correct_b))
    c = int(np.sum(~correct_a & correct_b))
    n_discordant = b + c
    if n_discordant == 0:
        return {
            "discordant_b": b,
            "discordant_c": c,
            "n_discordant": 0,
            "statistic": None,
            "statistic_name": None,
            "p_value": 1.0,
            "significant_005": False,
            "interpretation": (
                "No discordant pairs — models agree on every sample."
            ),
        }
    if n_discordant < 25:
        statistic = float(min(b, c))
        statistic_name = "k (binomial)"
        try:
            from scipy.stats import binomtest

            p_value = float(
                binomtest(
                    min(b, c),
                    n=n_discordant,
                    p=0.5,
                    alternative="two-sided",
                ).pvalue
            )
        except ImportError:
            from math import comb

            k = min(b, c)
            p_one = sum(
                comb(n_discordant, i) for i in range(k + 1)
            ) / (2**n_discordant)
            p_value = float(min(1.0, 2.0 * p_one))
        method = "exact binomial (two-sided, p=0.5)"
    else:
        statistic = float((abs(b - c) - 1) ** 2 / n_discordant)
        statistic_name = "χ² (continuity-corrected)"
        try:
            from scipy.stats import chi2

            p_value = float(chi2.sf(statistic, df=1))
        except ImportError:
            from math import erfc, sqrt

            p_value = float(erfc(sqrt(statistic / 2.0)))
        method = "chi-square continuity correction (df=1)"
    significant = p_value < 0.05
    winner = "distilbert" if b > c else baseline_name if c > b else "tie"
    return {
        "discordant_b": b,
        "discordant_c": c,
        "n_discordant": n_discordant,
        "statistic": statistic,
        "statistic_name": statistic_name,
        "p_value": p_value,
        "significant_005": significant,
        "method": method,
        "favors": winner,
        "interpretation": (
            f"b={b} (DistilBERT correct, baseline wrong), "
            f"c={c} (baseline correct, DistilBERT wrong). "
            f"p={p_value:.4g} — "
            f"{'significant' if significant else 'not significant'} "
            "at α=0.05."
        ),
    }


def bootstrap_metric_difference(
    y_true: np.ndarray,
    prob_a: np.ndarray,
    prob_b: np.ndarray,
    threshold: float = 0.5,
    metrics: Tuple[str, ...] = ("accuracy", "f1"),
    n_bootstrap: int = 20000,
    seed: int = 42,
    familywise_alpha: float = 0.05,
    family_size: int = 21,
) -> Dict[str, Dict[str, Any]]:
    """Paired bootstrap tests with Bonferroni simultaneous difference CIs."""
    y_true = _validated_labels(y_true, allow_empty=True)
    prob_a = _validated_probabilities(prob_a, len(y_true), name="prob_a")
    prob_b = _validated_probabilities(prob_b, len(y_true), name="prob_b")
    threshold = _validated_threshold(threshold)
    if not 0.0 < familywise_alpha < 1.0:
        raise ValueError("familywise_alpha must be between 0 and 1")
    if family_size < 1:
        raise ValueError("family_size must be at least 1")
    n = len(y_true)
    if n < 10 or n_bootstrap < 1:
        return {}

    rng = np.random.default_rng(seed)
    negative = y_true == 0
    positive = y_true == 1
    n_negative = int(np.sum(negative))
    n_positive = int(np.sum(positive))
    if not n_negative or not n_positive:
        return {}

    pred_a = (prob_a >= threshold).astype(int)
    pred_b = (prob_b >= threshold).astype(int)
    negative_counts = rng.multinomial(
        n_negative,
        np.bincount(
            pred_a[negative] * 2 + pred_b[negative], minlength=4
        ) / n_negative,
        size=n_bootstrap,
    )
    positive_counts = rng.multinomial(
        n_positive,
        np.bincount(
            pred_a[positive] * 2 + pred_b[positive], minlength=4
        ) / n_positive,
        size=n_bootstrap,
    )
    fp_a = negative_counts[:, 2] + negative_counts[:, 3]
    fp_b = negative_counts[:, 1] + negative_counts[:, 3]
    tp_a = positive_counts[:, 2] + positive_counts[:, 3]
    tp_b = positive_counts[:, 1] + positive_counts[:, 3]
    samples_a = _binary_confusion_metric_arrays(
        fp_a, tp_a, n_negative, n_positive
    )
    samples_b = _binary_confusion_metric_arrays(
        fp_b, tp_b, n_negative, n_positive
    )
    point_a = compute_classification_metrics(y_true, prob_a, threshold)
    point_b = compute_classification_metrics(y_true, prob_b, threshold)
    out: Dict[str, Dict[str, Any]] = {}
    per_interval_alpha = familywise_alpha / family_size
    ci_low_percentile = 100.0 * per_interval_alpha / 2.0
    ci_high_percentile = 100.0 * (1.0 - per_interval_alpha / 2.0)
    for metric in metrics:
        arr = samples_a[metric] - samples_b[metric]
        observed = float(point_a[metric] - point_b[metric])
        # Center bootstrap samples under H0 for the two-sided tail.
        null_distribution = arr - observed
        p_two = float(
            (1 + np.count_nonzero(np.abs(null_distribution) >= abs(observed)))
            / (n_bootstrap + 1)
        )
        out[metric] = {
            "mean_diff": observed,
            "bootstrap_mean_diff": float(np.mean(arr)),
            "ci_low": float(np.percentile(arr, ci_low_percentile)),
            "ci_high": float(np.percentile(arr, ci_high_percentile)),
            "confidence_level": 1.0 - per_interval_alpha,
            "familywise_confidence": 1.0 - familywise_alpha,
            "family_size": family_size,
            "n_bootstrap": n_bootstrap,
            "interval_method": (
                "Bonferroni-adjusted paired class-stratified percentile bootstrap"
            ),
            "p_value_two_sided": p_two,
            "significant_005": p_two < 0.05,
            "interpretation": (
                "Paired stratified bootstrap; simultaneous family-wise CI and "
                "null-centered two-sided test"
            ),
        }
    return out


def bootstrap_paired_probability_score_difference(
    y_true: np.ndarray,
    prob_a: np.ndarray,
    prob_b: np.ndarray,
    n_bootstrap: int = 20000,
    seed: int = 42,
    ece_bins: int = 10,
    familywise_alpha: float = 0.05,
    family_size: int = 21,
) -> Dict[str, Dict[str, Any]]:
    """Bonferroni simultaneous paired bootstrap CIs for score differences.

    ``family_size`` is the pre-specified number of paired metric gaps covered
    by the family (three baselines by seven metrics in this project).
    The same sampled review indices are used for both models. No p-values are
    calculated. Positive deltas favor model A for ranking scores and model B
    for loss/error scores.
    """
    y_true = _validated_labels(y_true, allow_empty=True)
    prob_a = _validated_probabilities(prob_a, len(y_true), name="prob_a")
    prob_b = _validated_probabilities(prob_b, len(y_true), name="prob_b")
    if ece_bins < 1:
        raise ValueError("ece_bins must be at least 1")
    if not 0.0 < familywise_alpha < 1.0:
        raise ValueError("familywise_alpha must be between 0 and 1")
    if family_size < 1:
        raise ValueError("family_size must be at least 1")
    if len(y_true) < 10 or n_bootstrap < 1:
        return {}

    class_rows = [np.flatnonzero(y_true == label) for label in (0, 1)]
    if any(rows.size == 0 for rows in class_rows):
        return {}

    metric_names = (
        "roc_auc",
        "average_precision",
        "brier_score",
        "log_loss",
        f"ece_{ece_bins}_bin",
    )

    bin_edges = np.linspace(0.0, 1.0, ece_bins + 1)
    probability_epsilon = np.finfo(np.float64).eps

    def score_values(labels: np.ndarray, probabilities: np.ndarray) -> Dict[str, float]:
        labels_float = labels.astype(np.float64, copy=False)
        clipped = np.clip(
            probabilities,
            probability_epsilon,
            1.0 - probability_epsilon,
        )
        bin_indices = np.minimum(
            np.searchsorted(bin_edges, probabilities, side="right") - 1,
            ece_bins - 1,
        )
        bin_counts = np.bincount(bin_indices, minlength=ece_bins)
        bin_positive = np.bincount(
            bin_indices, weights=labels_float, minlength=ece_bins
        )
        bin_probability = np.bincount(
            bin_indices, weights=probabilities, minlength=ece_bins
        )
        occupied = bin_counts > 0
        ece = float(
            np.sum(
                np.abs(
                    bin_positive[occupied] / bin_counts[occupied]
                    - bin_probability[occupied] / bin_counts[occupied]
                )
                * bin_counts[occupied]
            )
            / len(labels)
        )
        return {
            "roc_auc": float(roc_auc_score(labels, probabilities)),
            "average_precision": float(
                average_precision_score(labels, probabilities)
            ),
            "brier_score": float(np.mean((probabilities - labels_float) ** 2)),
            "log_loss": float(
                -np.mean(
                    labels_float * np.log(clipped)
                    + (1.0 - labels_float) * np.log1p(-clipped)
                )
            ),
            f"ece_{ece_bins}_bin": ece,
        }

    point_a = score_values(y_true, prob_a)
    point_b = score_values(y_true, prob_b)
    observed = {name: point_a[name] - point_b[name] for name in metric_names}
    samples = {
        name: np.empty(n_bootstrap, dtype=float) for name in metric_names
    }
    rng = np.random.default_rng(seed)
    for index in range(n_bootstrap):
        sampled_rows = np.concatenate(
            [rng.choice(rows, size=rows.size, replace=True) for rows in class_rows]
        )
        labels = y_true[sampled_rows]
        values_a = score_values(labels, prob_a[sampled_rows])
        values_b = score_values(labels, prob_b[sampled_rows])
        for name in metric_names:
            samples[name][index] = values_a[name] - values_b[name]

    higher_is_better = {"roc_auc", "average_precision"}
    per_interval_alpha = familywise_alpha / family_size
    ci_low_percentile = 100.0 * per_interval_alpha / 2.0
    ci_high_percentile = 100.0 * (1.0 - per_interval_alpha / 2.0)
    return {
        name: {
            "mean_diff": float(observed[name]),
            "bootstrap_mean_diff": float(np.mean(values)),
            "ci_low": float(np.percentile(values, ci_low_percentile)),
            "ci_high": float(np.percentile(values, ci_high_percentile)),
            "confidence_level": 1.0 - per_interval_alpha,
            "familywise_confidence": 1.0 - familywise_alpha,
            "family_size": family_size,
            "n_bootstrap": n_bootstrap,
            "higher_is_better": name in higher_is_better,
            "interval_method": (
                "Bonferroni-adjusted paired class-stratified percentile bootstrap"
            ),
        }
        for name, values in samples.items()
    }


def cohens_h(p1: float, p2: float) -> float:
    """Cohen's h effect size for two proportions (arcsine difference)."""
    p1 = float(np.clip(p1, 0.0, 1.0))
    p2 = float(np.clip(p2, 0.0, 1.0))
    return float(2.0 * (np.arcsin(np.sqrt(p1)) - np.arcsin(np.sqrt(p2))))


def _cohens_h_magnitude(h: float) -> str:
    a = abs(h)
    if a < 0.2:
        return "negligible"
    if a < 0.5:
        return "small"
    if a < 0.8:
        return "medium"
    return "large"


def classification_effect_sizes(
    y_true: np.ndarray,
    prob_a: np.ndarray,
    prob_b: np.ndarray,
    threshold: float = 0.5,
) -> Dict[str, Any]:
    """Summarize paired accuracy differences and discordant-pair odds."""
    y_true = _validated_labels(y_true)
    prob_a = _validated_probabilities(prob_a, len(y_true), name="prob_a")
    prob_b = _validated_probabilities(prob_b, len(y_true), name="prob_b")
    threshold = _validated_threshold(threshold)
    pred_a = (prob_a >= threshold).astype(int)
    pred_b = (prob_b >= threshold).astype(int)
    acc_a = float(np.mean(pred_a == y_true))
    acc_b = float(np.mean(pred_b == y_true))
    correct_a = pred_a == y_true
    correct_b = pred_b == y_true
    b = int(np.sum(correct_a & ~correct_b))
    c = int(np.sum(~correct_a & correct_b))
    if c == 0:
        odds_ratio = float("inf") if b > 0 else 1.0
    else:
        odds_ratio = float(b / c)
    return {
        "accuracy_primary": acc_a,
        "accuracy_baseline": acc_b,
        "paired_accuracy_difference": float(acc_a - acc_b),
        "discordant_b": b,
        "discordant_c": c,
        "discordant_fraction": (
            float((b + c) / len(y_true)) if len(y_true) else 0.0
        ),
        "odds_ratio_discordant": odds_ratio,
        "interpretation": (
            f"Paired accuracy difference={acc_a - acc_b:+.4f}; "
            f"discordant-pair odds ratio (b/c)={odds_ratio:.3f}."
        ),
        # Retained for consumers of older artifacts; not a paired effect size.
        "cohens_h_accuracy": cohens_h(acc_a, acc_b),
        "cohens_h_magnitude": _cohens_h_magnitude(cohens_h(acc_a, acc_b)),
    }


def bonferroni_correction(
    p_values: Dict[str, float],
    alpha: float = 0.05,
) -> Dict[str, Any]:
    """Bonferroni-adjusted significance across multiple hypothesis tests."""
    if not p_values:
        return {
            "alpha": alpha,
            "n_tests": 0,
            "adjusted_alpha": alpha,
            "results": {},
        }
    n = len(p_values)
    adj = alpha / n
    results = {}
    for name, p in p_values.items():
        p = float(p)
        results[name] = {
            "p_value": p,
            "p_value_adjusted": min(1.0, p * n),
            "adjusted_alpha": adj,
            "significant_bonferroni": p < adj,
        }
    return {
        "alpha": alpha,
        "n_tests": n,
        "adjusted_alpha": adj,
        "method": "Bonferroni",
        "results": results,
    }


def summarize_hypothesis_block(
    block: Dict[str, Any],
    baseline_label: str = "TF-IDF logistic",
) -> Dict[str, str]:
    """
    Plain-language takeaway for UI and reports.
    Explains significance without changing the test results.
    """
    mcnemar = block.get("mcnemar") or {}
    effect = block.get("effect_sizes") or {}
    boot = block.get("bootstrap_difference") or {}
    acc_boot = boot.get("accuracy") or {}

    p_val = mcnemar.get("p_value")
    adjusted_results = [
        result.get("significant_bonferroni")
        for result in [mcnemar, *boot.values()]
        if isinstance(result, dict) and "significant_bonferroni" in result
    ]
    sig = (
        any(adjusted_results)
        if adjusted_results
        else mcnemar.get("significant_005")
    )
    paired_difference = effect.get("paired_accuracy_difference")
    b = mcnemar.get("discordant_b")
    c = mcnemar.get("discordant_c")
    mean_diff = acc_boot.get("mean_diff")

    if sig:
        headline = (
            "At least one corrected paired test indicates a difference "
            f"between DistilBERT and {baseline_label}."
        )
    else:
        headline = (
            "Corrected tests give insufficient evidence of a difference "
            f"between DistilBERT and {baseline_label}."
        )

    details: List[str] = []
    if isinstance(mean_diff, (int, float)):
        ci_lo = acc_boot.get("ci_low")
        ci_hi = acc_boot.get("ci_high")
        ci_txt = ""
        if isinstance(ci_lo, (int, float)) and isinstance(ci_hi, (int, float)):
            ci_txt = f" (95% CI: {ci_lo:+.2%} to {ci_hi:+.2%})"
        details.append(
            f"Point estimate: DistilBERT is {mean_diff:+.2%} "
            f"more accurate{ci_txt}. "
            "The interval is unadjusted; use the corrected p-value "
            "for the family-wise decision."
        )
    if isinstance(paired_difference, (int, float)):
        details.append(
            f"Paired accuracy difference = {paired_difference:+.2%}; "
            "this describes the observed gap, not equivalence."
        )
    if b is not None and c is not None and p_val is not None:
        details.append(
            f"McNemar discordant pairs: b = {b} (DistilBERT wins), "
            f"c = {c} (baseline wins), p = {p_val:.4g}."
        )

    defense = (
        "For briefings, report point estimates and intervals transparently. "
        "Discuss practical relevance and model requirements separately from "
        "statistical significance."
    )

    return {
        "headline": headline,
        "detail": " ".join(details),
        "defense_note": defense,
        "null_hypothesis": (
            "H₀: DistilBERT and the baseline make the same proportion of "
            "errors on paired test samples."
        ),
    }


def summarize_hypothesis_report(report: Dict[str, Any]) -> Dict[str, str]:
    """Report-level takeaway across all baseline comparisons."""
    comparisons = report.get("comparisons") or {}
    sig_baselines = []
    for name, block in comparisons.items():
        block = block or {}
        m = block.get("mcnemar") or {}
        boot = block.get("bootstrap_difference") or {}
        adjusted_results = [
            result.get("significant_bonferroni")
            for result in [m, *boot.values()]
            if isinstance(result, dict) and "significant_bonferroni" in result
        ]
        significant = (
            any(adjusted_results)
            if adjusted_results
            else m.get("significant_005")
        )
        if significant:
            sig_baselines.append(name.replace("_", " "))

    primary = comparisons.get("tfidf_logistic") or {}
    takeaway = summarize_hypothesis_block(
        primary, baseline_label="TF-IDF logistic"
    )

    if sig_baselines:
        takeaway["headline"] += (
            " Significant differences were detected vs: "
            f"{', '.join(sig_baselines)}."
        )
    return takeaway


def compare_classifiers_hypothesis(
    y_true: np.ndarray,
    prob_distilbert: np.ndarray,
    prob_baseline: np.ndarray,
    threshold: float = 0.5,
    split: str = "test",
    n_bootstrap: int = 20000,
    seed: int = 42,
    baseline_name: str = "tfidf_logistic",
    family_size: int = 21,
) -> Dict[str, Any]:
    """Compare DistilBERT and a baseline on one labeled split."""
    y_true = np.asarray(y_true, dtype=int)
    prob_distilbert = np.asarray(prob_distilbert, dtype=float)
    prob_baseline = np.asarray(prob_baseline, dtype=float)
    pred_bert = (prob_distilbert >= threshold).astype(int)
    pred_bl = (prob_baseline >= threshold).astype(int)
    mcnemar = mcnemar_test(
        y_true, pred_bert, pred_bl, baseline_name=baseline_name
    )
    bootstrap_diff = bootstrap_metric_difference(
        y_true,
        prob_distilbert,
        prob_baseline,
        threshold=threshold,
        metrics=("accuracy", "f1"),
        n_bootstrap=n_bootstrap,
        seed=seed,
        family_size=family_size,
    )
    probability_score_diff = bootstrap_paired_probability_score_difference(
        y_true,
        prob_distilbert,
        prob_baseline,
        n_bootstrap=n_bootstrap,
        seed=seed,
        family_size=family_size,
    )
    for block in bootstrap_diff.values():
        block["interpretation"] = (
            f"Δ = distilbert − {baseline_name} on bootstrap resamples"
        )
    effect_sizes = classification_effect_sizes(
        y_true, prob_distilbert, prob_baseline, threshold=threshold
    )
    return {
        "split": split,
        "threshold": threshold,
        "n_samples": int(len(y_true)),
        "models": {"primary": "distilbert", "baseline": baseline_name},
        "mcnemar": mcnemar,
        "bootstrap_difference": bootstrap_diff,
        "paired_probability_score_difference": probability_score_diff,
        "effect_sizes": effect_sizes,
        "alpha": 0.05,
        "n_bootstrap": n_bootstrap,
        "seed": seed,
    }
