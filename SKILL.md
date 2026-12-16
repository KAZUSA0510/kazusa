---
name: auditable-statistical-analysis
description: Reproducible statistical analysis and interpretation for research tables and SQLite databases, including data dictionaries, missing values, duplicates, outliers, descriptive statistics, assumption diagnostics, independent/paired/multi-group tests, categorical analysis, correlation, regression, effect sizes, confidence intervals, plots, SQL evidence, and output-contract validation. Use when a research case supplies CSV/TSV/TXT/DATA/JSON/JSONL/XLSX or SQLite materials and asks for actual calculations or a reproducible statistical report. Do not use it as a substitute for experimental design, sample-size estimation, survey-weighted analysis, mixed-effects models, or unsupported exact tests.
---

# Auditable statistical analysis

Produce results from the actual case materials, not from dataset names or prepared answers. Preserve enough evidence for another analyst to reproduce every reported number.

## 1. Establish the case contract first

1. Read `/input/case.json`, `/input/task.md`, every supplied data dictionary/readme, and `environment/resources.yaml` when present. Inspect actual files; a domain label is not evidence for field semantics, units, or dataset provenance.
2. Before calculating, write down the requested scientific question, primary outcome, estimand, group or pairing structure, unit, direction of contrast, confidence level, and every field in the original `output_contract`.
3. Use `/app/work` for drafts and `/app/output` for final results and editable artifacts. Do not write case outputs into the installed Skill directory.
4. Initialize an honest partial result and hash/inspect the inputs:

```bash
python /skills/weekly-skill/scripts/workflow.py init \
  --input /input --case /input/case.json \
  --work /app/work --output /app/output
```

Read `/app/output/evidence/input_inventory.json`. For SQLite, inspect table names, declared types, keys, row counts, and any separate field/unit metadata. Complete `evidence/data_dictionary_review.md`; the workflow will not overwrite an existing review. If a unit, key, or field meaning remains unknown, state that explicitly and request clarification when the task permits. Do not invent it.

## 2. Declare an analysis plan before viewing inferential p-values

Read `references/plan-guide.md` and create `/app/work/analysis_plan.json`. The plan must identify:

- the actual source file and, for SQLite, table or read-only query;
- numeric, categorical, datetime and identifier fields, documented units, and valid ranges;
- explicit missing tokens, inclusion filters, duplicate policy and outlier policy;
- primary and sensitivity analyses, group order or pairing keys, and the multiplicity family;
- the random seed and confidence level.

Defaults are deliberately conservative: standard text missing tokens are recognized, zero is **not** missing, duplicates and statistical outliers are **reported but not removed**, and no inferential test is run unless requested in the plan. Exact duplicate removal, key-based deduplication, range exclusion, or outlier exclusion requires a case-specific justification. Never remove repeated biological measurements merely because their values repeat.

For headerless input, set `header: null` and supply `column_names`; validate `expected_columns`. Do not allow the first observation to become a header. If several tables or files could be the source, resolve the ambiguity from the task/data dictionary instead of choosing the first.

## 3. Preserve the estimand and choose the design correctly

- Distinguish independent, paired, repeated-measures and categorical designs from the data structure. Never analyze three or more groups with an unadjusted two-sample test.
- `auto` keeps a mean-based primary estimand: Welch for independent groups, Welch ANOVA for multiple independent groups, and paired t for paired means. It can add a clearly labelled rank-based sensitivity analysis. It does not select whichever method has the smaller p-value.
- Use Student t/ordinary ANOVA only when the equal-variance assumption is justified. Use Mann-Whitney, Kruskal-Wallis or Wilcoxon as the **primary** method only when the declared research question concerns stochastic ordering/ranks or the plan explicitly justifies that estimand. These tests are not automatically tests of equal means or medians.
- Evaluate normality on residuals or within-pair differences where applicable, together with histograms, Q–Q/residual plots, leverage and substantive measurement knowledge. A normality p-value alone neither proves nor disproves model adequacy.
- Report the estimate, direction, test statistic, degrees of freedom when defined, raw p-value, design-matched effect size and confidence interval. Declare all tests forming a multiplicity family before inspecting their p-values; use Holm adjustment for primary families and pairwise non-Games-Howell contrasts.
- A two-sided interval printed beside a one-sided p-value is labelled as such; it is not the dual one-sided bound. Approximate and bootstrap intervals retain their method labels.
- Statistical significance does not establish practical importance or causation. Non-significance does not establish equivalence. Confidence intervals quantify uncertainty in an estimate, not the span of individual observations.

## 4. Execute and retain evidence

```bash
python /skills/weekly-skill/scripts/workflow.py run \
  --input /input --case /input/case.json \
  --plan /app/work/analysis_plan.json \
  --work /app/work --output /app/output
```

The workflow writes `cleaned.csv`, descriptive and inferential JSON, a report, figures, raw selected-value snapshots, duplicate/outlier/exclusion tables, row lineage, query text/results, the exact plan and code, package versions, script hashes and random seeds. Absolute source paths are provenance; figure and query artifact paths are relative to `/app/output`.

Inspect `evidence/cleaning_log.json` and reconcile raw, excluded, cleaned and analysis-specific complete-case counts. Review every failed analysis/query rather than hiding it. Inspect the PNG previews: distribution and group plots for all appropriate analyses, scatterplots for correlation, and residual/fitted, Q–Q, observed/fitted and Cook-distance plots for regression.

Perform at least one independent numerical spot-check when feasible: recompute a group mean/SD and a primary p-value with a separate SciPy call, or compare a SQL aggregation with a table calculation. Record the check in the report. A check using the same plan is useful for execution, but does not validate an incorrect design choice.

## 5. Complete the original output contract

Open `/app/output/result.json` and `evidence/contract_audit.json`. Copy the draft to `/app/work/result.final.json` and complete every required original `output_contract` field with case-specific actual results. Optional JSON-Schema properties may be omitted unless actual content is available; do not create typed optional placeholders set to `null`. Empty arrays/objects are valid when semantically correct and allowed by the schema. Also:

- retain the exact `case_id` and do not alter canonical `main_results` independently of `analysis_results.json`;
- replace the generic `summary` with a direct answer containing the relevant effect direction, magnitude, interval and uncertainty;
- populate required custom fields with actual numbers/structures rather than file pointers alone;
- keep `sources`, `uncertainty` and `change_records` informative, including unknown units, missing/excluded observations, assumption failures and query failures;
- add a case-specific conclusion to `report.md`, distinguishing statistical and practical significance and identifying any result that is not interpretable;
- use `status: complete` only when all requested analyses and required fields are genuinely resolved. Use `partial` or `failed` with explicit limits otherwise.

Finalize and validate:

```bash
python /skills/weekly-skill/scripts/validate_result.py \
  --case /input/case.json --result /app/work/result.final.json \
  --output /app/output --strict
```

The validator checks field presence, required values, common JSON-Schema types/nesting, case identity, artifact paths, canonical-result consistency and credential patterns. It synchronizes the report status. Structural passage is not proof of scientific correctness; review the final `result.json`, `report.md` and figures once more.

## 6. Failure and time-budget policy

The `init` command leaves a valid partial deliverable early. If execution later fails, retain it or the latest honest `result.json`, write the failing command/error and completed steps into `report.md`, populate all required contract keys that exist, retain truthful optional content, and run the validator without `--strict` to serialize the partial state. Never replace a failed query/test with a more convenient one without labelling the change and its different estimand.

Current boundaries include complex survey weights, mixed-effects or clustered models, time-series dependence, equivalence/non-inferiority testing, Bayesian inference, causal identification, and exact Fisher inference for tables larger than 2×2. Use an appropriate documented method if the environment provides it; otherwise return a partial result identifying the missing capability. Do not fabricate software state, data, comparisons or benchmark scores.
