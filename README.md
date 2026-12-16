# Auditable Statistical Analysis Skill

A text-only, Agent-loadable Skill for reproducible analysis of research tables and SQLite databases. It combines explicit cleaning rules, descriptive and inferential statistics, effect sizes, confidence intervals, analysis-specific plots, executable evidence, and validation against the case's original output contract.

## Contents

- `SKILL.md`: Agent trigger conditions and end-to-end runtime instructions.
- `scripts/workflow.py`: input inspection, partial-result initialization, cleaning, analysis orchestration, plots and evidence.
- `scripts/statcore.py`: dataset-independent statistical computations.
- `scripts/validate_result.py`: strict JSON/contract/artifact/canonical-result checks.
- `references/plan-guide.md`: source options, plan syntax, methods and limitations.
- `references/report-template.md`: editable case-specific interpretation template.
- `examples/`: a clearly labelled synthetic minimum example, not an organizer case.
- `tests/test_workflow.py`: synthetic unit and end-to-end regression tests.

## Dependencies

Python 3.10 or newer with NumPy, pandas, SciPy and Matplotlib. XLSX input additionally requires openpyxl. SQLite access uses Python's standard `sqlite3` module; no SQLite command-line binary is required. See `requirements.txt` for minimum versions. The implementation records actual package versions at each run rather than assuming them.

Install into an environment when these packages are not already available:

```bash
python -m pip install -r requirements.txt
```

No network access, personal files, API key, R installation, statsmodels, scikit-learn, or SQLite CLI is required by the core workflow.

## Quick start

Inspect a local case and create an early partial result:

```bash
python scripts/workflow.py init \
  --input /path/to/input --case /path/to/input/case.json \
  --work /path/to/work --output /path/to/output
```

Read the inventory and case contract, then create an explicit plan following `references/plan-guide.md`. Run:

```bash
python scripts/workflow.py run \
  --input /path/to/input --case /path/to/input/case.json \
  --plan /path/to/work/analysis_plan.json \
  --work /path/to/work --output /path/to/output
```

After completing case-specific fields in a final result draft:

```bash
python scripts/validate_result.py \
  --case /path/to/input/case.json \
  --result /path/to/work/result.final.json \
  --output /path/to/output --strict
```

For the Playground runtime, the installed Skill path is `/skills/weekly-skill`, input is `/input`, work is `/app/work`, and output is `/app/output`.

## Outputs

Every successful run retains raw selected values and input hashes, row lineage, cleaning/exclusion records, cleaned data, full descriptive and inferential JSON, a readable report, relevant PNG previews, query text/results, the executed plan and scripts, package versions and random seeds. `result.json` preserves `case_id`, status, sources, uncertainties and change records in addition to case-contract fields.

Statistical outliers and duplicates are reported rather than deleted by default. Zero is not treated as missing. Automatic inference does not switch estimands according to a normality p-value. Non-finite JSON input, unsupported exact tests, duplicate analysis IDs and unexplained changes to canonical numeric results are rejected.

## Tests

```bash
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -v
```

Tests generate synthetic data in temporary directories. They do not contain or reproduce the platform's fixed Concrete, Iris or Wine cases. Passing tests establishes implementation consistency only; it is not a claim about official benchmark performance.

## Scope and maintenance

The current version is 1.0.0. It supports common independent, paired, multi-group, categorical, correlation and ordinary least-squares regression analyses. Complex survey designs, mixed-effects models, time-series dependence, equivalence testing, causal identification and exact Fisher inference beyond 2×2 tables require other documented methods or an explicit partial result. When modifying calculations, add a synthetic regression test, run the full suite, and record the version and methodological change.
