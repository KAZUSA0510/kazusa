#!/usr/bin/env python3
"""Statistical primitives for the reproducible statistical analysis Skill.

No dataset-specific answers are stored here. All functions operate on data supplied
at run time. Confidence intervals for standardized/rank effects that use normal or
bootstrap approximations are explicitly labelled in their return values.
"""
from __future__ import annotations

import math
import warnings
from typing import Any, Callable

import numpy as np
import pandas as pd
from scipy import stats


def native(value: Any) -> Any:
    """Convert scientific-Python objects to strict JSON-compatible objects."""
    if isinstance(value, dict):
        return {str(k): native(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [native(v) for v in value]
    if isinstance(value, np.ndarray):
        return native(value.tolist())
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return float(value) if math.isfinite(float(value)) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if value is pd.NA:
        return None
    return value


def holm(p_values: list[float | None]) -> list[float | None]:
    """Holm step-down adjustment, preserving input order and missing p-values."""
    valid = [(i, float(p)) for i, p in enumerate(p_values) if p is not None and math.isfinite(float(p))]
    adjusted: list[float | None] = [None] * len(p_values)
    if not valid:
        return adjusted
    ordered = sorted(valid, key=lambda item: item[1])
    running = 0.0
    m = len(ordered)
    for rank, (original_index, p_value) in enumerate(ordered):
        candidate = min(1.0, (m - rank) * p_value)
        running = max(running, candidate)
        adjusted[original_index] = running
    return adjusted


def ci_normal(estimate: float, standard_error: float, level: float) -> dict[str, Any]:
    critical = stats.norm.ppf(0.5 + level / 2)
    return {
        "level": level,
        "lower": estimate - critical * standard_error,
        "upper": estimate + critical * standard_error,
        "method": "normal approximation",
        "sidedness": "two-sided",
    }


def mean_ci(values: np.ndarray, level: float) -> dict[str, Any] | None:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    n = len(values)
    if n < 2:
        return None
    mean = float(np.mean(values))
    se = float(stats.sem(values))
    half = float(stats.t.ppf(0.5 + level / 2, n - 1) * se)
    return {"level": level, "lower": mean - half, "upper": mean + half, "method": "Student t", "sidedness": "two-sided; a one-sided test p-value does not make this a one-sided interval"}


def normality(values: np.ndarray) -> dict[str, Any]:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    n = len(values)
    if n < 3:
        return {"status": "not_assessable", "reason": "fewer than 3 finite observations", "n": n}
    if np.all(values == values[0]):
        return {"status": "not_assessable", "reason": "zero variance", "n": n}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if n <= 5000:
            result = stats.shapiro(values)
            return {"status": "ok", "test": "Shapiro-Wilk", "n": n, "statistic": result.statistic, "p_value": result.pvalue}
        if n >= 8:
            result = stats.normaltest(values)
            return {
                "status": "ok",
                "test": "D'Agostino-Pearson",
                "n": n,
                "statistic": result.statistic,
                "p_value": result.pvalue,
                "note": "Large samples can make trivial departures statistically detectable; inspect shape and residuals.",
            }
    return {"status": "not_assessable", "reason": "sample size outside supported test range", "n": n}


def descriptive(series: pd.Series, level: float = 0.95) -> dict[str, Any]:
    numeric = pd.to_numeric(series, errors="coerce")
    values = numeric.to_numpy(dtype=float)
    finite = values[np.isfinite(values)]
    n = len(finite)
    result: dict[str, Any] = {
        "n_total": int(len(series)),
        "n_missing": int(len(series) - n),
        "n_valid": n,
        "missing_fraction": float((len(series) - n) / len(series)) if len(series) else None,
        "unit": None,
    }
    if n == 0:
        result["status"] = "no_valid_observations"
        return native(result)
    q1, median, q3 = np.quantile(finite, [0.25, 0.5, 0.75])
    result.update(
        status="ok",
        mean=float(np.mean(finite)),
        sd_sample=float(np.std(finite, ddof=1)) if n > 1 else None,
        standard_error=float(stats.sem(finite)) if n > 1 else None,
        mean_ci=mean_ci(finite, level),
        median=float(median),
        q1=float(q1),
        q3=float(q3),
        iqr=float(q3 - q1),
        min=float(np.min(finite)),
        max=float(np.max(finite)),
        skewness=float(stats.skew(finite, bias=False)) if n > 2 and np.std(finite) > 0 else None,
        excess_kurtosis=float(stats.kurtosis(finite, bias=False)) if n > 3 and np.std(finite) > 0 else None,
        normality=normality(finite),
    )
    return native(result)


def categorical_summary(series: pd.Series) -> dict[str, Any]:
    valid = series[~series.isna()]
    counts = valid.astype(str).value_counts(dropna=False)
    denominator = len(valid)
    return native(
        {
            "n_total": len(series),
            "n_valid": denominator,
            "n_missing": int(series.isna().sum()),
            "levels": [
                {"value": level, "count": int(count), "proportion": float(count / denominator) if denominator else None}
                for level, count in counts.items()
            ],
        }
    )


def hedges_g(x: np.ndarray, y: np.ndarray, level: float) -> dict[str, Any]:
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        return {"status": "not_estimable", "reason": "each group needs at least two observations"}
    df = n1 + n2 - 2
    pooled_variance = ((n1 - 1) * np.var(x, ddof=1) + (n2 - 1) * np.var(y, ddof=1)) / df
    if pooled_variance <= 0:
        return {"status": "not_estimable", "reason": "pooled within-group standard deviation is zero"}
    d = (np.mean(x) - np.mean(y)) / math.sqrt(pooled_variance)
    if df < 100:
        correction = math.exp(math.lgamma(df / 2) - 0.5 * math.log(df / 2) - math.lgamma((df - 1) / 2))
    else:
        correction = 1 - 3 / (4 * df - 1)
    g = correction * d
    variance_d = (n1 + n2) / (n1 * n2) + d * d / (2 * df)
    se_g = correction * math.sqrt(max(0.0, variance_d))
    return native(
        {
            "status": "ok",
            "name": "Hedges g",
            "estimate": g,
            "direction": "first group minus second group",
            "standard_error": se_g,
            "confidence_interval": ci_normal(g, se_g, level),
            "small_sample_correction": correction,
        }
    )


def bootstrap_two_sample(
    x: np.ndarray,
    y: np.ndarray,
    statistic: Callable[[np.ndarray, np.ndarray], float],
    level: float,
    seed: int,
    repetitions: int,
) -> dict[str, Any] | None:
    if repetitions <= 0 or len(x) == 0 or len(y) == 0:
        return None
    rng = np.random.default_rng(seed)
    estimates = []
    for _ in range(repetitions):
        xb = rng.choice(x, size=len(x), replace=True)
        yb = rng.choice(y, size=len(y), replace=True)
        try:
            estimate = float(statistic(xb, yb))
            if math.isfinite(estimate):
                estimates.append(estimate)
        except Exception:
            continue
    if len(estimates) < max(20, repetitions // 2):
        return None
    alpha = (1 - level) / 2
    return {
        "level": level,
        "lower": float(np.quantile(estimates, alpha)),
        "upper": float(np.quantile(estimates, 1 - alpha)),
        "method": "separately resampled within groups, percentile bootstrap",
        "requested_repetitions": repetitions,
        "successful_repetitions": len(estimates),
    }


def bootstrap_paired(
    x: np.ndarray,
    y: np.ndarray,
    statistic: Callable[[np.ndarray, np.ndarray], float],
    level: float,
    seed: int,
    repetitions: int,
) -> dict[str, Any] | None:
    """Percentile bootstrap that resamples row pairs, preserving dependence."""
    if repetitions <= 0 or len(x) == 0 or len(x) != len(y):
        return None
    rng = np.random.default_rng(seed)
    estimates = []
    for _ in range(repetitions):
        indices = rng.integers(0, len(x), size=len(x))
        try:
            estimate = float(statistic(x[indices], y[indices]))
            if math.isfinite(estimate):
                estimates.append(estimate)
        except Exception:
            continue
    if len(estimates) < max(20, repetitions // 2):
        return None
    alpha = (1 - level) / 2
    return {
        "level": level,
        "lower": float(np.quantile(estimates, alpha)),
        "upper": float(np.quantile(estimates, 1 - alpha)),
        "method": "percentile bootstrap with row pairs resampled together",
        "requested_repetitions": repetitions,
        "successful_repetitions": len(estimates),
    }


def validate_spec(spec: dict[str, Any]) -> None:
    alternative = spec.get("alternative", "two-sided")
    if alternative not in {"two-sided", "greater", "less"}:
        raise ValueError("alternative must be two-sided, greater, or less")
    level = float(spec.get("confidence_level", 0.95))
    if not 0 < level < 1:
        raise ValueError("confidence_level must lie strictly between 0 and 1")
    for name in ["bootstrap", "monte_carlo"]:
        if name in spec:
            repetitions = int(spec[name])
            if repetitions < 0:
                raise ValueError(f"{name} repetitions cannot be negative")
            if 0 < repetitions < 20:
                raise ValueError(f"{name} repetitions must be zero or at least 20")


def category_label(value: Any) -> str:
    """Consistent display/plan labels for integer-valued SQLite REAL categories."""
    if isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_)):
        return str(int(value))
    if isinstance(value, (float, np.floating)) and math.isfinite(float(value)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def _welch(x: np.ndarray, y: np.ndarray, level: float, alternative: str) -> dict[str, Any]:
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        raise ValueError("Welch t-test requires at least two observations per group")
    v1, v2 = np.var(x, ddof=1), np.var(y, ddof=1)
    standard_error = math.sqrt(v1 / n1 + v2 / n2)
    if standard_error == 0:
        raise ValueError("Welch standard error is zero; t-based inference is not estimable")
    difference = float(np.mean(x) - np.mean(y))
    statistic = difference / standard_error
    df = (v1 / n1 + v2 / n2) ** 2 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
    if alternative == "two-sided":
        p_value = 2 * stats.t.sf(abs(statistic), df)
    elif alternative == "greater":
        p_value = stats.t.sf(statistic, df)
    else:
        p_value = stats.t.cdf(statistic, df)
    half = stats.t.ppf(0.5 + level / 2, df) * standard_error
    return native(
        {
            "test": "Welch independent-samples t-test",
            "statistic": statistic,
            "df": df,
            "p_value": p_value,
            "alternative": alternative,
            "estimate": difference,
            "estimate_name": "mean difference (first minus second)",
            "standard_error": standard_error,
            "confidence_interval": {
                "level": level,
                "lower": difference - half,
                "upper": difference + half,
                "method": "Welch-Satterthwaite t interval",
                "sidedness": "two-sided; when alternative is one-sided, this interval is not the dual one-sided bound",
            },
        }
    )


def _student(x: np.ndarray, y: np.ndarray, level: float, alternative: str) -> dict[str, Any]:
    n1, n2 = len(x), len(y)
    if n1 < 2 or n2 < 2:
        raise ValueError("Student t-test requires at least two observations per group")
    df = n1 + n2 - 2
    pooled_variance = ((n1 - 1) * np.var(x, ddof=1) + (n2 - 1) * np.var(y, ddof=1)) / df
    if pooled_variance <= 0:
        raise ValueError("pooled variance is zero; Student t-based inference is not estimable")
    standard_error = math.sqrt(pooled_variance * (1 / n1 + 1 / n2))
    difference = float(np.mean(x) - np.mean(y))
    statistic = difference / standard_error
    if alternative == "two-sided":
        p_value = 2 * stats.t.sf(abs(statistic), df)
    elif alternative == "greater":
        p_value = stats.t.sf(statistic, df)
    else:
        p_value = stats.t.cdf(statistic, df)
    half = stats.t.ppf(0.5 + level / 2, df) * standard_error
    return native(
        {
            "test": "Student independent-samples t-test (equal variances)",
            "statistic": statistic,
            "df": df,
            "p_value": p_value,
            "alternative": alternative,
            "estimate": difference,
            "estimate_name": "mean difference (first minus second)",
            "standard_error": standard_error,
            "confidence_interval": {
                "level": level,
                "lower": difference - half,
                "upper": difference + half,
                "method": "pooled-variance Student t interval",
                "sidedness": "two-sided; when alternative is one-sided, this interval is not the dual one-sided bound",
            },
        }
    )


def _rank_biserial(x: np.ndarray, y: np.ndarray) -> float:
    u = stats.mannwhitneyu(x, y, alternative="two-sided", method="auto").statistic
    return float(2 * u / (len(x) * len(y)) - 1)


def _mann_whitney(
    x: np.ndarray,
    y: np.ndarray,
    level: float,
    alternative: str,
    seed: int,
    repetitions: int,
) -> dict[str, Any]:
    if len(x) < 1 or len(y) < 1:
        raise ValueError("Mann-Whitney test requires observations in both groups")
    test = stats.mannwhitneyu(x, y, alternative=alternative, method="auto")
    effect = _rank_biserial(x, y)
    return native(
        {
            "test": "Mann-Whitney U test",
            "statistic": test.statistic,
            "statistic_name": "U for first group",
            "df": None,
            "p_value": test.pvalue,
            "alternative": alternative,
            "estimate": float(np.median(x) - np.median(y)),
            "estimate_name": "median difference (descriptive; not generally the Mann-Whitney estimand)",
            "confidence_interval": bootstrap_two_sample(
                x, y, lambda a, b: float(np.median(a) - np.median(b)), level, seed, repetitions
            ),
            "effect_size": {
                "name": "rank-biserial correlation",
                "estimate": effect,
                "definition": "2*U/(n1*n2)-1; positive means larger values tend to occur in first group",
                "confidence_interval": bootstrap_two_sample(x, y, _rank_biserial, level, seed + 1, repetitions),
            },
            "interpretation": "Tests distributional/stochastic ordering; equality of medians requires additional shape assumptions.",
        }
    )


def independent(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    outcome, group = spec["outcome"], spec["group"]
    level = float(spec.get("confidence_level", 0.95))
    alternative = spec.get("alternative", "two-sided")
    seed = int(spec.get("seed", 20261216))
    repetitions = int(spec.get("bootstrap", 1000))
    data = df[[outcome, group]].copy()
    data[outcome] = pd.to_numeric(data[outcome], errors="coerce")
    data = data.dropna()
    data[group] = data[group].map(category_label)
    order = [category_label(value) for value in spec["group_order"]] if spec.get("group_order") is not None else sorted(data[group].unique().tolist())
    if len(order) != 2 or set(order) != set(data[group].unique()):
        raise ValueError("independent analysis requires exactly two observed groups matching group_order")
    x = data.loc[data[group] == str(order[0]), outcome].to_numpy(float)
    y = data.loc[data[group] == str(order[1]), outcome].to_numpy(float)
    if not np.all(np.isfinite(np.concatenate([x, y]))):
        raise ValueError("non-finite outcome values require an explicit cleaning rule before inference")
    method = spec.get("method", "auto")
    assumptions = {
        "normality": {str(order[0]): normality(x), str(order[1]): normality(y)},
        "variance": {},
        "design": "independent groups; pairing is not used",
    }
    if len(x) > 1 and len(y) > 1 and (np.var(x) + np.var(y)) > 0:
        levene = stats.levene(x, y, center="median")
        assumptions["variance"] = {"test": "Levene (median-centred/Brown-Forsythe)", "statistic": levene.statistic, "p_value": levene.pvalue}
    else:
        assumptions["variance"] = {"status": "not_assessable"}
    # The default primary estimand remains a mean difference. Distributional
    # diagnostics trigger a labelled sensitivity analysis, not data-dependent
    # replacement of the scientific estimand. A rank-based primary test must be
    # explicitly requested from the research question and measurement scale.
    selected = "welch" if method == "auto" else method
    fallback_reason = None
    if selected == "welch":
        try:
            primary = _welch(x, y, level, alternative)
        except ValueError as exc:
            if method != "auto":
                raise
            selected = "mann_whitney"
            primary = _mann_whitney(x, y, level, alternative, seed, repetitions)
            fallback_reason = f"Welch inference was not estimable before p-value inspection: {exc}"
    elif selected == "student":
        primary = _student(x, y, level, alternative)
    elif selected in {"mann_whitney", "mwu"}:
        primary = _mann_whitney(x, y, level, alternative, seed, repetitions)
    else:
        raise ValueError(f"unsupported independent method: {selected}")
    sensitivity = None
    if method == "auto" and spec.get("sensitivity", True):
        try:
            sensitivity = _welch(x, y, level, alternative) if selected in {"mann_whitney", "mwu"} else _mann_whitney(x, y, level, alternative, seed, repetitions)
        except Exception as exc:
            sensitivity = {"status": "not_estimable", "reason": str(exc)}
    result = {
        "analysis_type": "independent",
        "status": "ok",
        "outcome": outcome,
        "group": group,
        "groups": [
            {"label": str(order[0]), "n": len(x), "mean": np.mean(x), "sd": np.std(x, ddof=1) if len(x) > 1 else None, "median": np.median(x)},
            {"label": str(order[1]), "n": len(y), "mean": np.mean(y), "sd": np.std(y, ddof=1) if len(y) > 1 else None, "median": np.median(y)},
        ],
        "selection_rule": "auto: Welch mean comparison is primary; Mann-Whitney is a sensitivity analysis with a different estimand. A primary rank test requires method='mann_whitney' in the declared plan. Neither result is selected by its p-value." if method == "auto" else "user-specified before examining inferential p-values",
        "primary": primary,
        "fallback_reason": fallback_reason,
        "effect_size_mean": hedges_g(x, y, level),
        "assumptions": assumptions,
        "sensitivity": sensitivity,
        "n_after_listwise_deletion": len(data),
    }
    return native(result)


def _eta_squared(groups: list[np.ndarray]) -> float:
    all_values = np.concatenate(groups)
    grand = np.mean(all_values)
    between = sum(len(group) * (np.mean(group) - grand) ** 2 for group in groups)
    total = np.sum((all_values - grand) ** 2)
    return float(between / total) if total > 0 else float("nan")


def _eta_bootstrap(groups: list[np.ndarray], level: float, seed: int, repetitions: int) -> dict[str, Any] | None:
    if repetitions <= 0:
        return None
    rng = np.random.default_rng(seed)
    estimates = []
    for _ in range(repetitions):
        resampled = [rng.choice(group, size=len(group), replace=True) for group in groups]
        estimate = _eta_squared(resampled)
        if math.isfinite(estimate):
            estimates.append(estimate)
    if len(estimates) < max(20, repetitions // 2):
        return None
    alpha = (1 - level) / 2
    return {
        "level": level,
        "lower": float(np.quantile(estimates, alpha)),
        "upper": float(np.quantile(estimates, 1 - alpha)),
        "method": "within-group percentile bootstrap",
        "successful_repetitions": len(estimates),
    }


def _welch_anova(groups: list[np.ndarray]) -> dict[str, Any]:
    k = len(groups)
    if any(len(group) < 2 for group in groups):
        raise ValueError("Welch ANOVA requires at least two observations per group")
    variances = np.array([np.var(group, ddof=1) for group in groups])
    if np.any(variances <= 0):
        raise ValueError("Welch ANOVA is not estimable with zero within-group variance")
    ns = np.array([len(group) for group in groups], dtype=float)
    means = np.array([np.mean(group) for group in groups])
    weights = ns / variances
    weight_sum = np.sum(weights)
    weighted_mean = np.sum(weights * means) / weight_sum
    correction_sum = np.sum((1 - weights / weight_sum) ** 2 / (ns - 1))
    numerator = np.sum(weights * (means - weighted_mean) ** 2) / (k - 1)
    correction = 1 + 2 * (k - 2) / (k * k - 1) * correction_sum
    statistic = numerator / correction
    df2 = (k * k - 1) / (3 * correction_sum)
    return native({"test": "Welch one-way ANOVA", "statistic": statistic, "df": [k - 1, df2], "p_value": stats.f.sf(statistic, k - 1, df2)})


def _ordinary_anova(groups: list[np.ndarray]) -> dict[str, Any]:
    k = len(groups)
    n_total = sum(len(group) for group in groups)
    all_values = np.concatenate(groups)
    grand = np.mean(all_values)
    ss_between = sum(len(group) * (np.mean(group) - grand) ** 2 for group in groups)
    ss_within = sum(np.sum((group - np.mean(group)) ** 2) for group in groups)
    df1, df2 = k - 1, n_total - k
    if ss_within <= 0 or df2 <= 0:
        raise ValueError("ordinary ANOVA requires positive within-group variance and residual degrees of freedom")
    ms_between, ms_within = ss_between / df1, ss_within / df2
    statistic = ms_between / ms_within
    eta = ss_between / (ss_between + ss_within)
    omega = (ss_between - df1 * ms_within) / (ss_between + ss_within + ms_within)
    return native(
        {
            "test": "ordinary one-way ANOVA (equal variances)",
            "statistic": statistic,
            "df": [df1, df2],
            "p_value": stats.f.sf(statistic, df1, df2),
            "effect_size": {"eta_squared": eta, "omega_squared": omega, "direction": "proportion of total outcome variation"},
        }
    )


def _kruskal_anova(groups: list[np.ndarray]) -> dict[str, Any]:
    all_values = np.concatenate(groups)
    if np.all(all_values == all_values[0]):
        raise ValueError("Kruskal-Wallis inference is not assessable when all observations are identical")
    test = stats.kruskal(*groups)
    n_total = sum(map(len, groups))
    return native({
        "test": "Kruskal-Wallis test",
        "statistic": test.statistic,
        "df": len(groups) - 1,
        "p_value": test.pvalue,
        "effect_size": {"name": "eta_squared_H", "estimate": (test.statistic - len(groups) + 1) / (n_total - len(groups)) if n_total > len(groups) else None},
        "interpretation": "Omnibus distributional test; it is not automatically a test of equal means or medians.",
    })


def _games_howell(groups: list[np.ndarray], labels: list[str], level: float) -> list[dict[str, Any]]:
    if not hasattr(stats, "studentized_range"):
        return [{"status": "not_estimable", "reason": "SciPy studentized_range is unavailable; use pairwise Welch with Holm instead"}]
    k = len(groups)
    output = []
    for i in range(k):
        for j in range(i + 1, k):
            x, y = groups[i], groups[j]
            n1, n2 = len(x), len(y)
            if n1 < 2 or n2 < 2:
                output.append({"contrast": [labels[i], labels[j]], "status": "not_estimable", "reason": "fewer than two observations"})
                continue
            v1, v2 = np.var(x, ddof=1), np.var(y, ddof=1)
            se = math.sqrt(v1 / n1 + v2 / n2)
            if se == 0:
                output.append({"contrast": [labels[i], labels[j]], "status": "not_estimable", "reason": "zero standard error"})
                continue
            difference = float(np.mean(x) - np.mean(y))
            df = se**4 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
            q = math.sqrt(2) * abs(difference) / se
            p_value = float(stats.studentized_range.sf(q, k, df))
            q_critical = float(stats.studentized_range.ppf(level, k, df))
            half = q_critical * se / math.sqrt(2)
            output.append(
                native(
                    {
                        "status": "ok",
                        "contrast": [labels[i], labels[j]],
                        "estimate": difference,
                        "p_value": p_value,
                        "p_value_is_familywise_adjusted": True,
                        "p_adjustment": "Games-Howell family-wise",
                        "confidence_interval": {"level": level, "lower": difference - half, "upper": difference + half, "method": "Games-Howell"},
                    }
                )
            )
    return output


def oneway(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    outcome, group = spec["outcome"], spec["group"]
    level = float(spec.get("confidence_level", 0.95))
    seed = int(spec.get("seed", 20261216))
    repetitions = int(spec.get("bootstrap", 500))
    data = df[[outcome, group]].copy()
    data[outcome] = pd.to_numeric(data[outcome], errors="coerce")
    data = data.dropna()
    data[group] = data[group].map(category_label)
    labels = [category_label(value) for value in (spec.get("group_order") or sorted(data[group].unique()))]
    if len(labels) < 3 or set(labels) != set(data[group].unique()):
        raise ValueError("oneway analysis requires at least three observed groups matching group_order")
    groups = [data.loc[data[group] == label, outcome].to_numpy(float) for label in labels]
    if not np.all(np.isfinite(np.concatenate(groups))):
        raise ValueError("non-finite outcome values require an explicit cleaning rule before inference")
    normality_results = {label: normality(values) for label, values in zip(labels, groups)}
    try:
        levene = stats.levene(*groups, center="median")
        variance_result = {"test": "Levene (median-centred/Brown-Forsythe)", "statistic": levene.statistic, "p_value": levene.pvalue}
    except Exception as exc:
        variance_result = {"status": "not_assessable", "reason": str(exc)}
    method = spec.get("method", "auto")
    selected = "welch" if method == "auto" else method
    if selected == "welch":
        try:
            primary = _welch_anova(groups)
        except ValueError as exc:
            if method != "auto":
                raise
            selected = "kruskal"
            primary = _kruskal_anova(groups)
            primary["fallback_reason"] = f"Welch ANOVA was not estimable before inspecting its p-value: {exc}"
    elif selected in {"anova", "ordinary"}:
        primary = _ordinary_anova(groups)
    elif selected == "kruskal":
        primary = _kruskal_anova(groups)
    else:
        raise ValueError(f"unsupported oneway method: {selected}")
    sensitivity = None
    if method == "auto" and selected == "welch" and spec.get("sensitivity", True):
        try:
            sensitivity = _kruskal_anova(groups)
            sensitivity["role"] = "sensitivity analysis with a distributional, not mean, estimand"
        except Exception as exc:
            sensitivity = {"status": "not_estimable", "reason": str(exc)}
    eta = _eta_squared(groups)
    posthoc: list[dict[str, Any]] = []
    if spec.get("posthoc", True):
        if selected == "welch" and primary.get("test", "").startswith("Welch"):
            posthoc = _games_howell(groups, labels, level)
        else:
            for i in range(len(groups)):
                for j in range(i + 1, len(groups)):
                    x, y = groups[i], groups[j]
                    try:
                        if selected == "kruskal":
                            test = stats.mannwhitneyu(x, y, alternative="two-sided", method="auto")
                            pair_repetitions = int(spec.get("posthoc_bootstrap", repetitions))
                            item = {
                                "contrast": [labels[i], labels[j]],
                                "test": "Mann-Whitney U",
                                "estimate": np.median(x) - np.median(y),
                                "estimate_name": "median difference (descriptive)",
                                "confidence_interval": bootstrap_two_sample(x, y, lambda a, b: float(np.median(a) - np.median(b)), level, seed + i * 101 + j, pair_repetitions),
                                "statistic": test.statistic,
                                "p_value": test.pvalue,
                                "rank_biserial": _rank_biserial(x, y),
                                "rank_biserial_confidence_interval": bootstrap_two_sample(x, y, _rank_biserial, level, seed + i * 101 + j + 50, pair_repetitions),
                            }
                        else:
                            item = _welch(x, y, level, "two-sided") if selected == "welch" else _student(x, y, level, "two-sided")
                            item = {**item, "contrast": [labels[i], labels[j]]}
                        item["status"] = "ok"
                        posthoc.append(native(item))
                    except Exception as exc:
                        posthoc.append({"contrast": [labels[i], labels[j]], "status": "not_estimable", "reason": str(exc)})
            family_complete = all(item.get("status") == "ok" and item.get("p_value") is not None for item in posthoc)
            adjusted = holm([item.get("p_value") for item in posthoc]) if family_complete else [None] * len(posthoc)
            for item, p_adjusted in zip(posthoc, adjusted):
                item["p_adjusted_holm"] = p_adjusted
                if item.get("status") == "ok":
                    item["p_adjustment"] = "Holm across all declared pairwise contrasts" if family_complete else "not estimable because at least one family member failed"
                    if item.get("confidence_interval"):
                        item["confidence_interval"]["multiplicity_scope"] = "pointwise two-sided interval; Holm adjustment applies to p-values only, not to this interval"
    return native(
        {
            "analysis_type": "oneway",
            "status": "ok",
            "outcome": outcome,
            "group": group,
            "groups": [{"label": label, "n": len(values), "mean": np.mean(values), "sd": np.std(values, ddof=1) if len(values) > 1 else None, "median": np.median(values)} for label, values in zip(labels, groups)],
            "primary": primary,
            "effect_size_eta_squared": {"estimate": eta, "confidence_interval": _eta_bootstrap(groups, level, seed, repetitions), "note": "Descriptive ordinary eta squared; for ordinary ANOVA omega squared is also reported."},
            "assumptions": {"normality": normality_results, "variance": variance_result, "design": "independent groups"},
            "posthoc": posthoc,
            "sensitivity": sensitivity,
            "selection_rule": "auto: Welch mean comparison is primary, with Kruskal-Wallis as a differently estimated sensitivity analysis. Kruskal-Wallis is primary only when explicitly requested or when auto Welch is not estimable; fallback is declared before p-value inspection.",
        }
    )


def _paired_vectors(df: pd.DataFrame, spec: dict[str, Any]) -> tuple[np.ndarray, np.ndarray, list[Any]]:
    if "variable1" in spec and "variable2" in spec:
        columns = [spec["variable1"], spec["variable2"]]
        data = df[columns].apply(pd.to_numeric, errors="coerce").dropna()
        return data[columns[0]].to_numpy(float), data[columns[1]].to_numpy(float), data.index.tolist()
    required = [spec["outcome"], spec["condition"], spec["id"]]
    data = df[required].copy()
    data[spec["outcome"]] = pd.to_numeric(data[spec["outcome"]], errors="coerce")
    data = data.dropna()
    if data.duplicated([spec["id"], spec["condition"]]).any():
        raise ValueError("paired long data contain repeated id-condition rows; resolve measurement identity before analysis")
    order = spec.get("condition_order")
    if not order or len(order) != 2:
        raise ValueError("paired long analysis requires condition_order with exactly two labels")
    wide = data.pivot(index=spec["id"], columns=spec["condition"], values=spec["outcome"])
    lookup = {category_label(column): column for column in wide.columns}
    try:
        actual_order = [lookup[category_label(value)] for value in order]
    except KeyError as exc:
        raise ValueError(f"one or both requested conditions are absent: {exc}") from exc
    wide = wide[actual_order].dropna()
    return wide[actual_order[0]].to_numpy(float), wide[actual_order[1]].to_numpy(float), wide.index.tolist()


def _signed_rank_biserial(differences: np.ndarray) -> float:
    nonzero = np.asarray(differences)[np.asarray(differences) != 0]
    if len(nonzero) == 0:
        return 0.0
    ranks = stats.rankdata(np.abs(nonzero))
    w_plus = np.sum(ranks[nonzero > 0])
    w_minus = np.sum(ranks[nonzero < 0])
    return float((w_plus - w_minus) / (w_plus + w_minus))


def paired(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    x, y, ids = _paired_vectors(df, spec)
    if len(x) < 2:
        raise ValueError("paired analysis requires at least two complete pairs")
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("non-finite paired outcomes require an explicit cleaning rule before inference")
    differences = x - y
    level = float(spec.get("confidence_level", 0.95))
    seed = int(spec.get("seed", 20261216))
    repetitions = int(spec.get("bootstrap", 1000))
    normality_result = normality(differences)
    method = spec.get("method", "auto")
    selected = "paired_t" if method == "auto" else method
    fallback_reason = None
    if selected == "paired_t" and np.std(differences, ddof=1) == 0:
        if method != "auto":
            raise ValueError("paired t standard error is zero; t-based inference is not estimable")
        selected = "wilcoxon"
        fallback_reason = "Paired t inference was not estimable because all within-pair differences are identical; rank-based sensitivity became primary before p-value inspection."
    alternative = spec.get("alternative", "two-sided")
    if selected == "paired_t":
        test = stats.ttest_rel(x, y, alternative=alternative)
        difference = float(np.mean(differences))
        primary = {
            "test": "paired-samples t-test",
            "statistic": test.statistic,
            "df": len(differences) - 1,
            "p_value": test.pvalue,
            "alternative": alternative,
            "estimate": difference,
            "estimate_name": "mean within-pair difference (first minus second)",
            "confidence_interval": mean_ci(differences, level),
        }
        sd = np.std(differences, ddof=1)
        if sd > 0:
            dz = difference / sd
            se = math.sqrt(1 / len(differences) + dz * dz / (2 * len(differences)))
            effect = {"name": "Cohen's dz", "estimate": dz, "confidence_interval": ci_normal(dz, se, level), "note": "Large-sample approximate interval; no small-sample correction is claimed and the paired design must be retained."}
        else:
            effect = {"status": "not_estimable", "reason": "difference standard deviation is zero"}
    elif selected == "wilcoxon":
        nonzero = differences[differences != 0]
        if len(nonzero) == 0:
            statistic, p_value = 0.0, 1.0
            effect = {"name": "matched-pairs rank-biserial", "estimate": 0.0}
        else:
            test = stats.wilcoxon(x, y, alternative=alternative, zero_method="wilcox", method="auto")
            statistic, p_value = test.statistic, test.pvalue
            effect = {"name": "matched-pairs rank-biserial", "estimate": _signed_rank_biserial(differences)}
        primary = {
            "test": "Wilcoxon signed-rank test (zeros omitted)",
            "statistic": statistic,
            "df": None,
            "p_value": p_value,
            "alternative": alternative,
            "estimate": float(np.median(differences)),
            "estimate_name": "median within-pair difference (descriptive)",
            "confidence_interval": bootstrap_paired(differences, np.zeros(len(differences)), lambda a, b: float(np.median(a)), level, seed, repetitions),
        }
        if primary["confidence_interval"]:
            primary["confidence_interval"]["method"] = "percentile bootstrap of within-pair median difference; pairs resampled"
        effect["confidence_interval"] = bootstrap_paired(differences, np.zeros(len(differences)), lambda a, b: _signed_rank_biserial(a), level, seed + 2, repetitions)
        effect["note"] = "Signed-rank inference concerns symmetric distribution of differences; median interpretation requires that symmetry assumption. Effect interval is a paired percentile bootstrap."
    else:
        raise ValueError(f"unsupported paired method: {selected}")
    sensitivity = None
    if method == "auto" and spec.get("sensitivity", True):
        other = "wilcoxon" if selected == "paired_t" else "paired_t"
        try:
            sensitivity_result = paired(df, {**spec, "method": other, "sensitivity": False})
            sensitivity = {"primary": sensitivity_result["primary"], "effect_size": sensitivity_result["effect_size"], "role": "sensitivity analysis with a distinct estimand"}
        except Exception as exc:
            sensitivity = {"status": "not_estimable", "reason": str(exc)}
    return native(
        {
            "analysis_type": "paired",
            "status": "ok",
            "n_complete_pairs": len(x),
            "complete_pair_ids": ids,
            "primary": primary,
            "effect_size": effect,
            "sensitivity": sensitivity,
            "selection_rule": "auto retains mean within-pair difference as the primary estimand; Wilcoxon is a sensitivity analysis unless explicitly requested or t inference is degenerate",
            "fallback_reason": fallback_reason,
            "assumptions": {"normality_of_differences": normality_result, "design": "paired; unpaired tests are not interchangeable"},
        }
    )


def repeated(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    if "variables" in spec:
        variables = spec["variables"]
        wide = df[variables].apply(pd.to_numeric, errors="coerce").dropna()
    else:
        outcome, condition, id_column = spec["outcome"], spec["condition"], spec["id"]
        data = df[[outcome, condition, id_column]].copy()
        data[outcome] = pd.to_numeric(data[outcome], errors="coerce")
        data = data.dropna()
        if data.duplicated([id_column, condition]).any():
            raise ValueError("repeated-measures long data contain repeated id-condition rows")
        wide = data.pivot(index=id_column, columns=condition, values=outcome)
        if spec.get("condition_order") is not None:
            lookup = {category_label(column): column for column in wide.columns}
            try:
                variables = [lookup[category_label(value)] for value in spec["condition_order"]]
            except KeyError as exc:
                raise ValueError(f"requested condition is absent: {exc}") from exc
            if len(set(map(category_label, variables))) != len(variables):
                raise ValueError("condition_order contains duplicate labels")
        else:
            variables = list(wide.columns)
        wide = wide[variables].dropna()
    if len(variables) < 3 or len(wide) < 2:
        raise ValueError("Friedman analysis requires at least three conditions and two complete blocks")
    arrays = [wide[column].to_numpy(float) for column in variables]
    if not np.all(np.isfinite(np.concatenate(arrays))):
        raise ValueError("non-finite repeated-measures outcomes require an explicit cleaning rule")
    test = stats.friedmanchisquare(*arrays)
    n, k = len(wide), len(variables)
    posthoc = []
    if spec.get("posthoc", True):
        for i in range(k):
            for j in range(i + 1, k):
                differences = arrays[i] - arrays[j]
                nonzero = differences[differences != 0]
                if len(nonzero) == 0:
                    statistic, p_value = 0.0, 1.0
                else:
                    result = stats.wilcoxon(arrays[i], arrays[j], zero_method="wilcox", method="auto")
                    statistic, p_value = result.statistic, result.pvalue
                posthoc.append(native({"contrast": [str(variables[i]), str(variables[j])], "test": "Wilcoxon signed-rank", "statistic": statistic, "p_value": p_value, "median_difference": np.median(differences)}))
        adjusted = holm([item["p_value"] for item in posthoc])
        for item, p_adjusted in zip(posthoc, adjusted):
            item["p_adjusted_holm"] = p_adjusted
            item["p_adjustment"] = "Holm across pairwise conditions; median differences remain pointwise descriptive estimates"
    w_estimate = test.statistic / (n * (k - 1))
    repetitions = int(spec.get("bootstrap", 500))
    w_samples = []
    rng = np.random.default_rng(int(spec.get("seed", 20261216)))
    for _ in range(repetitions):
        indices = rng.integers(0, n, size=n)
        try:
            statistic = stats.friedmanchisquare(*[array[indices] for array in arrays]).statistic
            estimate = statistic / (n * (k - 1))
            if math.isfinite(estimate):
                w_samples.append(estimate)
        except Exception:
            continue
    level = float(spec.get("confidence_level", 0.95))
    alpha = (1 - level) / 2
    w_interval = {"level": level, "lower": float(np.quantile(w_samples, alpha)), "upper": float(np.quantile(w_samples, 1 - alpha)), "method": "percentile bootstrap resampling complete blocks", "successful_repetitions": len(w_samples)} if len(w_samples) >= max(20, repetitions // 2) else None
    return native(
        {
            "analysis_type": "repeated",
            "status": "ok",
            "conditions": variables,
            "n_complete_blocks": n,
            "primary": {"test": "Friedman test", "statistic": test.statistic, "df": k - 1, "p_value": test.pvalue},
            "effect_size": {"name": "Kendall's W", "estimate": w_estimate, "confidence_interval": w_interval},
            "posthoc": posthoc,
            "assumptions": {"design": "same blocks measured under every condition; complete blocks only"},
        }
    )


def categorical(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    row_column, column_column = spec["row"], spec["column"]
    data = df[[row_column, column_column]].dropna().astype(str)
    if data.empty:
        raise ValueError("no complete categorical observations")
    table = pd.crosstab(data[row_column], data[column_column])
    if table.shape[0] < 2 or table.shape[1] < 2:
        raise ValueError("contingency table must have at least two rows and two columns")
    chi2, chi_p, dof, expected = stats.chi2_contingency(table.to_numpy(), correction=False)
    small_fraction = float(np.mean(expected < 5))
    method = spec.get("method", "auto")
    if method not in {"auto", "fisher", "chi_square", "monte_carlo"}:
        raise ValueError(f"unsupported categorical method: {method}")
    if method == "fisher" and table.shape != (2, 2):
        raise ValueError("this implementation provides Fisher exact inference only for 2x2 tables; use a declared Monte Carlo independence test or an external exact procedure")
    seed = int(spec.get("seed", 20261216))
    repetitions = int(spec.get("monte_carlo", 2000))
    if table.shape == (2, 2) and method in {"auto", "fisher"} and (method == "fisher" or small_fraction > 0.2):
        test = stats.fisher_exact(table.to_numpy(), alternative=spec.get("alternative", "two-sided"))
        primary = {"test": "Fisher exact test", "statistic": test.statistic, "statistic_name": "unconditional sample odds ratio", "df": None, "p_value": test.pvalue}
    elif method == "monte_carlo" or (method == "auto" and small_fraction > 0.2):
        if repetitions < 20:
            raise ValueError("Monte Carlo inference requires at least 20 repetitions; zero disables an optional bootstrap but cannot produce a Monte Carlo p-value")
        observed = chi2
        rows = data[row_column].to_numpy()
        columns = data[column_column].to_numpy()
        rng = np.random.default_rng(seed)
        exceed = 0
        successful = 0
        for _ in range(repetitions):
            permuted = rng.permutation(columns)
            simulated = pd.crosstab(rows, permuted).reindex(index=table.index, columns=table.columns, fill_value=0)
            stat = stats.chi2_contingency(simulated.to_numpy(), correction=False)[0]
            exceed += int(stat >= observed - 1e-12)
            successful += 1
        if successful < 20:
            raise ValueError(f"Monte Carlo inference produced only {successful} valid simulations; p-value is not estimable")
        primary = {"test": "permutation chi-square test of independence", "statistic": observed, "df": dof, "p_value": (exceed + 1) / (successful + 1), "monte_carlo_repetitions": successful, "p_method": "plus-one corrected Monte Carlo p-value"}
    else:
        primary = {"test": "Pearson chi-square test of independence", "statistic": chi2, "df": dof, "p_value": chi_p}
    denominator = min(table.shape) - 1
    cramer_v = math.sqrt(chi2 / (len(data) * denominator))
    effect: dict[str, Any] = {"name": "Cramer's V", "estimate": cramer_v, "range": [0, 1], "confidence_interval": None}
    if table.shape == (2, 2):
        a, b, c, d = table.to_numpy().ravel().astype(float)
        corrected = False
        if min(a, b, c, d) == 0:
            a, b, c, d = a + 0.5, b + 0.5, c + 0.5, d + 0.5
            corrected = True
        odds_ratio = a * d / (b * c)
        log_se = math.sqrt(1 / a + 1 / b + 1 / c + 1 / d)
        level = float(spec.get("confidence_level", 0.95))
        critical = stats.norm.ppf(0.5 + level / 2)
        effect["odds_ratio"] = {
            "estimate": odds_ratio,
            "confidence_interval": {"level": level, "lower": math.exp(math.log(odds_ratio) - critical * log_se), "upper": math.exp(math.log(odds_ratio) + critical * log_se), "method": "Woolf log interval"},
            "haldane_anscombe_correction": corrected,
            "orientation": f"rows {list(table.index)}, columns {list(table.columns)}; OR=ad/bc",
        }
    repetitions_v = int(spec.get("bootstrap", 500))
    level = float(spec.get("confidence_level", 0.95))
    rng_v = np.random.default_rng(int(spec.get("seed", 20261216)) + 17)
    row_values = data[row_column].to_numpy()
    column_values = data[column_column].to_numpy()
    v_samples = []
    for _ in range(repetitions_v):
        indices = rng_v.integers(0, len(data), size=len(data))
        try:
            simulated = pd.crosstab(row_values[indices], column_values[indices]).reindex(index=table.index, columns=table.columns, fill_value=0)
            chi2_v = stats.chi2_contingency(simulated.to_numpy(), correction=False)[0]
            estimate_v = math.sqrt(chi2_v / (len(data) * denominator))
            if math.isfinite(estimate_v):
                v_samples.append(estimate_v)
        except Exception:
            continue
    if len(v_samples) >= max(20, repetitions_v // 2):
        alpha = (1 - level) / 2
        effect["confidence_interval"] = {"level": level, "lower": float(np.quantile(v_samples, alpha)), "upper": float(np.quantile(v_samples, 1 - alpha)), "method": "percentile bootstrap resampling complete row-column pairs", "successful_repetitions": len(v_samples)}
    return native(
        {
            "analysis_type": "categorical",
            "status": "ok",
            "n_complete": len(data),
            "contingency_table": {"row": row_column, "column": column_column, "row_labels": list(table.index), "column_labels": list(table.columns), "counts": table.to_numpy()},
            "expected_counts": expected,
            "expected_count_check": {"minimum": np.min(expected), "fraction_below_5": small_fraction, "rule_of_thumb": "if >20% expected counts <5, asymptotic chi-square approximation needs caution"},
            "primary": primary,
            "effect_size": effect,
        }
    )


def correlation(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    x_column, y_column = spec["x"], spec["y"]
    data = df[[x_column, y_column]].apply(pd.to_numeric, errors="coerce").dropna()
    if len(data) < 3:
        raise ValueError("correlation requires at least three complete pairs")
    x, y = data[x_column].to_numpy(float), data[y_column].to_numpy(float)
    if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("non-finite correlation inputs require an explicit cleaning rule")
    if np.std(x) == 0 or np.std(y) == 0:
        raise ValueError("correlation is undefined for a constant variable")
    method = spec.get("method", "pearson")
    level = float(spec.get("confidence_level", 0.95))
    if method == "pearson":
        test = stats.pearsonr(x, y)
        interval = test.confidence_interval(confidence_level=level)
        primary = {"test": "Pearson product-moment correlation", "statistic": test.statistic, "df": len(data) - 2, "p_value": test.pvalue, "estimate": test.statistic, "confidence_interval": {"level": level, "lower": interval.low, "upper": interval.high, "method": "Fisher z"}}
    elif method == "spearman":
        test = stats.spearmanr(x, y)
        interval = bootstrap_paired(x, y, lambda a, b: float(stats.spearmanr(a, b).statistic) if np.std(a) > 0 and np.std(b) > 0 else float("nan"), level, int(spec.get("seed", 20261216)), int(spec.get("bootstrap", 1000)))
        primary = {"test": "Spearman rank correlation", "statistic": test.statistic, "df": None, "p_value": test.pvalue, "estimate": test.statistic, "confidence_interval": interval}
    else:
        raise ValueError(f"unsupported correlation method: {method}")
    return native({"analysis_type": "correlation", "status": "ok", "x": x_column, "y": y_column, "n_complete_pairs": len(data), "primary": primary, "effect_size": {"name": method + " correlation", "estimate": primary["estimate"]}, "assumptions": {"normality_x": normality(x), "normality_y": normality(y), "note": "Inspect scatterplot for linearity, monotone shape, leverage and clusters; normality alone does not establish validity."}})


def _ols(y: np.ndarray, design: np.ndarray) -> dict[str, Any]:
    """Full-rank OLS using column-scaled SVD; no normal-equation inversion."""
    n, p = design.shape
    if n <= p:
        raise ValueError(f"regression needs n > model columns; got n={n}, columns={p}")
    column_scale = np.sqrt(np.sum(design**2, axis=0))
    if np.any(column_scale == 0):
        raise ValueError("regression design contains an empty/zero column")
    scaled_design = design / column_scale
    u, singular_values, vt = np.linalg.svd(scaled_design, full_matrices=False)
    tolerance = float(np.max(singular_values) * max(scaled_design.shape) * np.finfo(float).eps)
    rank = int(np.sum(singular_values > tolerance))
    if rank < p:
        raise ValueError(f"regression is not identifiable after scaling: n={n}, columns={p}, rank={rank}")
    coefficients_scaled = vt.T @ ((u.T @ y) / singular_values)
    coefficients = coefficients_scaled / column_scale
    fitted = design @ coefficients
    residuals = y - fitted
    df_residual = n - p
    sse = float(residuals @ residuals)
    centered = y - np.mean(y)
    sst = float(centered @ centered)
    if sst == 0:
        raise ValueError("outcome has zero variance; ordinary regression R²/F inference is not applicable")
    if sse <= np.finfo(float).eps * sst * max(n, 1) * 10:
        raise ValueError("residual variance is numerically zero relative to centered outcome variation; fitted coefficients exist but t/F inference is not estimable")
    sigma2 = sse / df_residual
    xtx_inverse_scaled = (vt.T * (1 / singular_values**2)) @ vt
    xtx_inverse = xtx_inverse_scaled / np.outer(column_scale, column_scale)
    covariance = sigma2 * xtx_inverse
    standard_errors = np.sqrt(np.diag(covariance))
    if np.any(standard_errors <= 0) or not np.all(np.isfinite(standard_errors)):
        raise ValueError("one or more OLS coefficient standard errors are not finite and positive")
    with np.errstate(divide="ignore", invalid="ignore"):
        t_values = coefficients / standard_errors
    p_values = 2 * stats.t.sf(np.abs(t_values), df_residual)
    r_squared = 1 - sse / sst if sst > 0 else None
    adjusted = 1 - (1 - r_squared) * (n - 1) / df_residual if r_squared is not None else None
    f_statistic = ((sst - sse) / (p - 1)) / sigma2 if p > 1 else None
    leverage = np.sum(u**2, axis=1)
    scaled_residuals = residuals / np.maximum(1 - leverage, np.finfo(float).eps)
    meat = design.T @ (design * (scaled_residuals**2)[:, None])
    hc3_covariance = xtx_inverse @ meat @ xtx_inverse
    hc3_se = np.sqrt(np.maximum(0, np.diag(hc3_covariance)))
    with np.errstate(divide="ignore", invalid="ignore"):
        hc3_t = coefficients / hc3_se
    hc3_p = 2 * stats.t.sf(np.abs(hc3_t), df_residual)
    cooks = residuals**2 / (p * sigma2) * leverage / np.maximum((1 - leverage) ** 2, np.finfo(float).eps)
    return {
        "coefficients": coefficients,
        "standard_errors": standard_errors,
        "t_values": t_values,
        "p_values": p_values,
        "hc3_standard_errors": hc3_se,
        "hc3_t_values": hc3_t,
        "hc3_p_values": hc3_p,
        "fitted": fitted,
        "residuals": residuals,
        "leverage": leverage,
        "cooks_distance": cooks,
        "df_residual": df_residual,
        "rank": rank,
        "scaled_design_condition_number": float(np.max(singular_values) / np.min(singular_values)),
        "r_squared": r_squared,
        "adjusted_r_squared": adjusted,
        "f_statistic": f_statistic,
        "f_p_value": stats.f.sf(f_statistic, p - 1, df_residual) if f_statistic is not None else None,
    }


def regression(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    validate_spec(spec)
    outcome = spec["outcome"]
    numeric_predictors = spec.get("numeric_predictors", [])
    categorical_predictors = spec.get("categorical_predictors", [])
    predictors = numeric_predictors + categorical_predictors
    if not predictors:
        raise ValueError("regression requires at least one predictor")
    columns = [outcome] + predictors
    data = df[columns].copy()
    for column in [outcome] + numeric_predictors:
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.dropna()
    encoded = pd.get_dummies(data[predictors], columns=categorical_predictors, drop_first=True, dtype=float)
    if encoded.shape[1] == 0:
        raise ValueError("no usable predictor columns after encoding")
    names = ["Intercept"] + encoded.columns.astype(str).tolist()
    design = np.column_stack([np.ones(len(data)), encoded.to_numpy(float)])
    y = data[outcome].to_numpy(float)
    if not np.all(np.isfinite(y)) or not np.all(np.isfinite(design)):
        raise ValueError("non-finite regression inputs require an explicit cleaning rule")
    fit = _ols(y, design)
    level = float(spec.get("confidence_level", 0.95))
    critical = stats.t.ppf(0.5 + level / 2, fit["df_residual"])
    robust = bool(spec.get("robust_hc3", False))
    coefficients = []
    for index, name in enumerate(names):
        se = fit["hc3_standard_errors"][index] if robust else fit["standard_errors"][index]
        estimate = fit["coefficients"][index]
        coefficients.append(
            native(
                {
                    "term": name,
                    "estimate": estimate,
                    "standard_error": se,
                    "statistic": estimate / se,
                    "df": fit["df_residual"],
                    "p_value": fit["hc3_p_values"][index] if robust else fit["p_values"][index],
                    "confidence_interval": {"level": level, "lower": estimate - critical * se, "upper": estimate + critical * se, "method": "HC3 robust t" if robust else "ordinary least-squares t"},
                }
            )
        )
    residuals = fit["residuals"]
    # Breusch-Pagan auxiliary regression, with the same predictor design.
    bp_statistic = bp_p = None
    try:
        auxiliary = _ols(residuals**2, design)
        bp_statistic = len(data) * auxiliary["r_squared"]
        bp_p = stats.chi2.sf(bp_statistic, design.shape[1] - 1)
    except Exception:
        pass
    dw = float(np.sum(np.diff(residuals) ** 2) / np.sum(residuals**2)) if np.sum(residuals**2) > 0 else None
    return native(
        {
            "analysis_type": "regression",
            "status": "ok",
            "outcome": outcome,
            "numeric_predictors": numeric_predictors,
            "categorical_predictors": categorical_predictors,
            "reference_coding": "pandas get_dummies(drop_first=True); first sorted level is reference",
            "n_complete": len(data),
            "coefficients": coefficients,
            "model_fit": {"r_squared": fit["r_squared"], "adjusted_r_squared": fit["adjusted_r_squared"], "f_statistic": fit["f_statistic"], "f_df": [design.shape[1] - 1, fit["df_residual"]], "f_p_value": fit["f_p_value"], "rank": fit["rank"], "scaled_design_condition_number": fit["scaled_design_condition_number"], "solver": "column-scaled dense SVD"},
            "diagnostic_observations": [{"source_index": native(index), "observed": observed, "fitted": fitted, "residual": residual, "leverage": leverage, "cooks_distance": cook} for index, observed, fitted, residual, leverage, cook in zip(data.index.tolist(), y, fit["fitted"], residuals, fit["leverage"], fit["cooks_distance"])],
            "residual_diagnostics": {"normality": normality(residuals), "breusch_pagan": {"statistic": bp_statistic, "df": design.shape[1] - 1, "p_value": bp_p}, "durbin_watson_descriptive": dw, "max_cooks_distance": float(np.max(fit["cooks_distance"])), "n_cooks_above_4_over_n": int(np.sum(fit["cooks_distance"] > 4 / len(data)))},
            "robust_se_primary": robust,
            "notes": ["Listwise deletion was applied within this model only.", "Diagnostic flags do not justify automatic outlier removal or causal interpretation.", "HC3 intervals are reported when robust_hc3=true; otherwise ordinary OLS intervals are primary."],
        }
    )


def run_analysis(df: pd.DataFrame, spec: dict[str, Any]) -> dict[str, Any]:
    dispatch = {
        "independent": independent,
        "oneway": oneway,
        "paired": paired,
        "repeated": repeated,
        "categorical": categorical,
        "correlation": correlation,
        "regression": regression,
    }
    analysis_type = spec.get("type")
    if analysis_type not in dispatch:
        raise ValueError(f"unknown analysis type {analysis_type!r}; choose from {sorted(dispatch)}")
    validate_spec(spec)
    result = dispatch[analysis_type](df, spec)
    result["analysis_id"] = spec.get("id", analysis_type)
    result["requested_specification"] = {key: value for key, value in spec.items() if key not in {"notes"}}
    return native(result)
