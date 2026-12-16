# Minimum synthetic calling example

This example is **synthetic and is not an organizer test case, baseline, whiteboard, or prepared official answer**. It demonstrates the complete interface using 12 generated rows: one exact duplicate and one missing outcome. The analysis plan explicitly keeps the first exact duplicate. The cleaned table therefore has 11 rows; the two-group comparison has 10 complete outcomes because the retained missing-outcome row is excluded only for that analysis.

## Input

`input/synthetic.csv`:

```csv
value,group
10.1,control
10.4,control
9.9,control
10.2,control
10.3,control
11.0,treatment
11.4,treatment
10.9,treatment
11.2,treatment
11.1,treatment
10.1,control
,control
```

`input/case.json` declares a synthetic data dictionary and a small output contract. `analysis_plan.json` declares numeric/categorical fields, the synthetic unit, exact-duplicate handling, the group order `treatment - control`, and a Welch analysis. These are example-specific choices, not universal cleaning defaults.

## Call

From the Skill directory:

```bash
python scripts/workflow.py init \
  --input examples/input --case examples/input/case.json \
  --work /tmp/stat-skill-example/work --output /tmp/stat-skill-example/output

python scripts/workflow.py run \
  --input examples/input --case examples/input/case.json \
  --plan examples/analysis_plan.json \
  --work /tmp/stat-skill-example/work --output /tmp/stat-skill-example/output
```

Under the evaluator, replace the script path with `/skills/weekly-skill/scripts/workflow.py`, the input with `/input`, the work directory with `/app/work`, and the output directory with `/app/output`. Complete any unmapped case-contract fields, then use `scripts/validate_result.py` as shown in `SKILL.md`.

## Illustrative output from this synthetic input

The following values were obtained by executing the included plan. They are shown only to illustrate the interface and must not be reused as answers to another dataset.

```json
{
  "case_id": "synthetic-independent-demo",
  "status": "complete",
  "n_raw": 12,
  "n_cleaned": 11,
  "n_after_listwise_deletion": 10,
  "method": "Welch independent-samples t-test",
  "contrast": "treatment minus control",
  "mean_difference_synthetic_unit": 0.94,
  "mean_difference_95_percent_ci": [0.6594624890, 1.2205375110],
  "df": 8.0,
  "raw_p_value": 0.00005603119091,
  "hedges_g": 4.4113552968,
  "hedges_g_95_percent_ci_normal_approximation": [1.9773650477, 6.8453455458]
}
```

The large synthetic effect has no substantive interpretation outside this constructed interface example. Actual reports should additionally inspect `cleaned.csv`, `analysis_results.json`, `evidence/cleaning_log.json`, the grouped figure, the exact plan/code, and environment versions. The example contract contains only base fields, so no custom result mapping is needed; official cases may require additional fields.
