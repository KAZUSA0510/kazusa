# Analysis plan and method guide

The workflow consumes one UTF-8 JSON plan. Field names must match the actual loaded table exactly; SQLite numeric group labels can be supplied as numbers and are normalized only for contrast display.

## Source specification

```json
{
  "source": {
    "path": "measurements.csv",
    "delimiter": ",",
    "encoding": "utf-8",
    "header": 0,
    "expected_columns": ["subject_id", "group", "value"]
  }
}
```

Supported source options:

| Option | Meaning |
|---|---|
| `path` | File path relative to `--input`, or an absolute supplied path. Required for `run`. |
| `table` | Exact SQLite table/view name. Required when more than one is available. |
| `sql` | One read-only `SELECT`/`WITH` query for the main SQLite source. Multiple statements are rejected. |
| `delimiter` | Delimiter such as `,`, `;`, or `\t`. Without it, tab is used for `.tsv`, comma otherwise, with a recorded sniffing fallback. |
| `header` | Pandas header row, normally `0`. For no header, use `null` plus `column_names`. |
| `column_names` | Explicit schema for headerless delimited input. |
| `expected_columns` | Expected list of column names or expected column count; mismatch stops the run. |
| `skiprows`, `encoding` | Optional pandas reader controls. |
| `sheet` | Sheet name/index for XLSX/XLS. |
| `records_key` | Dot-separated path to records inside a JSON object. |

Delimited, `.data`, JSON, JSONL, XLSX/XLS, SQLite, SQLite3 and DB inputs are supported. XLSX requires `openpyxl`; legacy XLS support depends on the installed pandas Excel engine. Duplicate loaded column names are rejected.

## Cleaning and description

```json
{
  "source": {"path": "measurements.csv"},
  "numeric_columns": ["value"],
  "categorical_columns": ["group"],
  "datetime_columns": [],
  "id_columns": ["subject_id"],
  "units": {"value": "mg/L"},
  "missing_tokens": ["", "NA", "N/A", "not measured"],
  "filters": [
    {"column": "include", "operator": "==", "value": 1}
  ],
  "duplicate_policy": "report",
  "duplicate_key": ["subject_id", "visit"],
  "range_rules": [
    {"column": "value", "min": 0, "action": "report", "basis": "documented physical lower bound"}
  ],
  "outlier_columns": ["value"],
  "outlier_policy": "report",
  "descriptive_columns": ["value"],
  "group_column": "group",
  "confidence_level": 0.95,
  "seed": 20261216,
  "analyses": []
}
```

Filter operators are `==`, `!=`, `>`, `>=`, `<`, `<=`, `in`, `notna`, and `isna`.

`duplicate_policy` values:

- `report`: retain all rows and list exact/key duplicate groups;
- `drop_exact`: remove later rows identical on every original field;
- `drop_key`: keep the first row for each `duplicate_key`; use only when the key and deduplication rule are documented.

Range actions are `report`, `missing`, and `exclude`. Statistical outlier policies are `report` and `exclude`; exclusion uses the declared `outlier_methods` (`iqr`, `modified_z`, or both). IQR fences and modified robust z scores are screening diagnostics, not proof of error. Preserve raw values and exclusion reasons even when the task requests removal.

Numeric inference uses a 0.95 parse threshold only for unspecified fields. Explicit `numeric_columns` are preferred. Invalid parses and infinite values become missing only with counts and raw-value examples in the cleaning log. Analysis-specific valid sample sizes can be smaller than the cleaned row count because of missing outcomes, group labels, or pairing.

## Analysis specifications

Give every analysis a unique `id`. All analyses accept `confidence_level`; random procedures accept `seed`. Bootstrap/Monte Carlo repetitions must be zero or at least 20. The defaults of 500–2000 repetitions can be reduced for a quick draft, but final Monte Carlo error should be considered.

### Two independent groups

```json
{
  "id": "primary_group_difference",
  "type": "independent",
  "outcome": "value",
  "group": "group",
  "group_order": ["control", "treatment"],
  "method": "auto",
  "alternative": "two-sided",
  "bootstrap": 1000
}
```

Methods: `auto`, `welch`, `student`, `mann_whitney`. The contrast and Hedges g direction are first group minus second group. `auto` uses Welch as primary and Mann-Whitney as sensitivity. Welch reports a mean difference with a Welch–Satterthwaite interval and Hedges g with an approximate normal interval. Mann-Whitney reports U, rank-biserial correlation and bootstrap intervals; its median difference is descriptive, not a universal Mann-Whitney estimand.

### Three or more independent groups

```json
{
  "id": "omnibus_group_difference",
  "type": "oneway",
  "outcome": "value",
  "group": "group",
  "group_order": ["A", "B", "C"],
  "method": "auto",
  "posthoc": true,
  "bootstrap": 500
}
```

Methods: `auto`, `welch`, `ordinary`, `kruskal`. Auto uses Welch ANOVA and a Kruskal-Wallis sensitivity analysis. Welch post-hoc contrasts use Games–Howell family-wise intervals and p-values. Other pairwise families use Holm-adjusted p-values and clearly labelled pointwise intervals. The ordinary eta-squared interval is a within-group bootstrap. The H-based effect for Kruskal-Wallis is named `eta_squared_H`; it is not relabelled as another estimator.

### Paired observations

Wide form:

```json
{
  "id": "within_subject_change",
  "type": "paired",
  "variable1": "after",
  "variable2": "before",
  "method": "auto",
  "bootstrap": 1000
}
```

Long form requires `outcome`, `id`, `condition`, and a two-level `condition_order`. Duplicate id-condition rows stop the analysis. Methods: `auto`, `paired_t`, `wilcoxon`. The paired t analysis reports mean within-pair difference, a t interval and Cohen's dz with an approximate interval. Wilcoxon omits zero differences, reports matched-pairs rank-biserial correlation and paired percentile-bootstrap intervals.

### Three or more repeated conditions

Wide form uses `variables: ["t1", "t2", "t3"]`. Long form uses `outcome`, `id`, `condition`, and `condition_order`. The Friedman analysis retains complete blocks, reports Kendall's W with a block-bootstrap interval, and Holm-adjusted Wilcoxon post-hoc p-values. Do not use this for independent groups or for mixed missingness that requires a mixed-effects model.

### Categorical association

```json
{
  "id": "exposure_outcome_association",
  "type": "categorical",
  "row": "exposure",
  "column": "outcome",
  "method": "auto",
  "monte_carlo": 2000,
  "bootstrap": 500
}
```

Methods: `auto`, `chi_square`, `fisher`, `monte_carlo`. Fisher is implemented only for 2×2 tables. Sparse larger tables require a declared Monte Carlo independence test or an external exact method. Outputs include observed/expected counts, the sparse-cell diagnostic, Cramer's V with a paired-row bootstrap interval, and for 2×2 tables an oriented odds ratio with a Woolf log interval. Any Haldane–Anscombe zero-cell correction is explicitly marked.

### Correlation

```json
{
  "id": "xy_association",
  "type": "correlation",
  "x": "x",
  "y": "y",
  "method": "pearson",
  "bootstrap": 1000
}
```

Methods: `pearson`, `spearman`. Pearson reports the Fisher-z interval; Spearman reports a bootstrap interval that resamples row pairs together. Inspect the scatterplot for nonlinear shape, clusters and leverage. Correlation alone does not establish causation.

### Regression

```json
{
  "id": "adjusted_association",
  "type": "regression",
  "outcome": "strength",
  "numeric_predictors": ["cement", "water", "age"],
  "categorical_predictors": [],
  "robust_hc3": true
}
```

The model uses complete cases, one-hot encoding with the first sorted categorical level as reference, and a column-scaled dense SVD solver. It reports coefficients, standard errors, t/F statistics, degrees of freedom, intervals, R²/adjusted R², residual diagnostics and influence measures. `robust_hc3: true` makes HC3 coefficient intervals primary. This implementation estimates associations; it does not by itself justify causal claims, extrapolation, or automated predictor selection.

## Multiplicity families

For primary analyses sharing one inferential family:

```json
{
  "multiplicity_families": [
    {"id": "co_primary_endpoints", "analysis_ids": ["endpoint_1", "endpoint_2"]}
  ]
}
```

Families must have unique IDs, known unique members, and no overlapping primary membership. If any member has no valid primary p-value, the adjustment is marked not estimable rather than silently reducing the family size. Pairwise post-hoc families are handled inside their parent analysis.

## Output and quality checks

Review these files before completion:

- `result.json`: case-specific final response, all required original contract fields, and any truthful optional content;
- `analysis_results.json`: canonical numeric results, assumptions, effect sizes and sensitivity analyses;
- `descriptive_statistics.json`: counts, units, distribution summaries and group summaries;
- `cleaned.csv` and `evidence/raw_selected_table.csv`: cleaned and raw selected values with source lineage;
- `evidence/cleaning_log.json`, `duplicate_records.csv`, `outlier_flags.csv`, `excluded_rows.csv`: cleaning evidence;
- `queries/*.sql`, `queries/*.csv`, `evidence/query_log.json`: database provenance;
- `figures/*.png`: inspectable analysis graphics;
- `evidence/environment.json`, `code/analysis_plan.json`, copied scripts: reproducibility record;
- `evidence/final_validation.json`: final structural audit, not a scientific certification.

Current implementation is not a substitute for mixed models, cluster-robust/clustered designs beyond HC3, survey weights, time-series methods, equivalence tests, causal inference, or non-2×2 exact Fisher tests. Return an explicit partial result when the requested design needs unsupported methodology.
