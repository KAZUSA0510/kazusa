# Case-specific statistical conclusion template

This is an editable template, not a prepared case answer. Replace every bracketed field from actual case results; delete inapplicable sections without hiding failures.

## Direct answer

For `[case_id]`, `[population/data scope]`, the primary contrast was `[first level/time minus second level/time]`. The estimated `[mean difference / other estimand]` was `[estimate] [unit]`, with a `[level]%` `[method]` confidence interval of `[lower, upper] [unit]`. The `[test]` produced `[statistic]`, `df=[df or not defined]`, `[raw/Holm-adjusted] p=[p]`. The design-matched effect size was `[name]=[estimate]`, with `[level]%` CI `[lower, upper]`.

State whether the interval excludes the null only after naming the null and multiplicity family. Then assess practical magnitude against a case-supplied threshold; if none exists, do not invent one.

## Data and cleaning account

- Source file/table/query and SHA-256: `[source and hash]`.
- Data dictionary/version and field/unit evidence: `[locations]`.
- Raw rows `[n]`; explicit exclusions `[n]`; cleaned rows `[n]`; analysis complete cases `[n by analysis]`.
- Missing tokens and counts by field: `[rules and counts]`; zero was not converted to missing unless documented.
- Duplicate rule and affected rows: `[rule and lineage]`; explain why repeated measures are or are not duplicates.
- Range violations and outlier flags: `[counts and row references]`; distinguish screening flags from confirmed errors.
- All value/row changes and exclusions: `[change-record locations]`.

## Assumptions and diagnostics

- Design: `[independent / paired / repeated / categorical / regression structure]` and the identifying fields.
- Distribution/residual diagnostics: `[tests plus plots]`; do not use a normality test as the sole decision rule.
- Variance/expected-count diagnostics: `[results and consequence]`.
- Outliers, leverage and influence: `[results and consequence]`.
- Sensitivity analysis: `[method, different estimand if applicable, result]`; do not choose a method by its smaller p-value.

## Secondary results and figures

Report each requested secondary estimate with its direction, unit, interval and multiplicity status. Reference the actual PNG previews and editable code/query files. For regression, include residual/fitted, Q–Q and influence diagnostics; for correlation, inspect the scatterplot; for categorical tables, include observed and expected counts.

## Uncertainty and unresolved items

List unknown units/fields, incomplete metadata, missing observations, assumption failures, Monte Carlo error, unsupported analyses, and failed queries separately. State what cannot be concluded. If the task is incomplete, set `status` to `partial` or `failed` rather than implying completion.

## Reproduction and independent check

Record the command, plan hash or exact plan file, random seed, package versions, code hashes and output paths. Describe the independent numerical spot-check and its agreement or discrepancy. A non-significant finding is not evidence of equivalence unless an equivalence procedure was actually conducted.
