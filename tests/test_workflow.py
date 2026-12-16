#!/usr/bin/env python3
"""Synthetic regression tests; no organizer case data or prepared official answers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from statcore import bootstrap_paired, categorical, holm, independent, normality, oneway, paired, regression, repeated
from workflow import grouped_outcomes


class StatisticalCoreTests(unittest.TestCase):
    def test_holm_monotonic_and_ordered(self):
        adjusted = holm([0.01, 0.04, 0.03, None])
        np.testing.assert_allclose(adjusted[:3], [0.03, 0.06, 0.06])
        self.assertIsNone(adjusted[3])

    def test_welch_matches_scipy(self):
        frame = pd.DataFrame({"value": [1, 2, 3, 4, 2, 3, 4, 6], "group": list("AAAABBBB")})
        result = independent(frame, {"outcome": "value", "group": "group", "method": "welch", "bootstrap": 0})
        expected = stats.ttest_ind([1, 2, 3, 4], [2, 3, 4, 6], equal_var=False)
        self.assertAlmostEqual(result["primary"]["statistic"], expected.statistic)
        self.assertAlmostEqual(result["primary"]["p_value"], expected.pvalue)
        self.assertIn("confidence_interval", result["effect_size_mean"])

    def test_paired_bootstrap_resamples_pairs_together(self):
        x = np.arange(1.0, 20.0)
        y = x - 1
        interval = bootstrap_paired(x, y, lambda a, b: float(np.mean(a - b)), 0.95, 7, 100)
        self.assertAlmostEqual(interval["lower"], 1.0)
        self.assertAlmostEqual(interval["upper"], 1.0)

    def test_paired_t_matches_scipy(self):
        frame = pd.DataFrame({"before": [1, 2, 4, 5, 8], "after": [2, 2, 5, 7, 9]})
        result = paired(frame, {"variable1": "after", "variable2": "before", "method": "paired_t", "bootstrap": 0})
        expected = stats.ttest_rel(frame["after"], frame["before"])
        self.assertAlmostEqual(result["primary"]["statistic"], expected.statistic)
        self.assertEqual(result["effect_size"]["name"], "Cohen's dz")

    def test_regression_coefficients_match_least_squares(self):
        x = np.array([0, 1, 2, 3, 4, 5, 6], dtype=float)
        y = 2 + 3 * x + np.array([0.1, -0.2, 0.1, 0.0, 0.2, -0.1, 0.0])
        result = regression(pd.DataFrame({"x": x, "y": y}), {"outcome": "y", "numeric_predictors": ["x"]})
        expected = np.linalg.lstsq(np.column_stack([np.ones(len(x)), x]), y, rcond=None)[0]
        np.testing.assert_allclose([item["estimate"] for item in result["coefficients"]], expected)
        shifted = regression(pd.DataFrame({"x": x, "y": y + 1_000_000}), {"outcome": "y", "numeric_predictors": ["x"]})
        self.assertAlmostEqual(shifted["coefficients"][1]["estimate"], expected[1], places=7)
        self.assertAlmostEqual(shifted["coefficients"][0]["estimate"], expected[0] + 1_000_000, places=5)

    def test_zero_cell_odds_ratio_is_labelled(self):
        frame = pd.DataFrame({"exposure": ["yes"] * 3 + ["no"] * 3, "event": ["yes"] * 3 + ["no"] * 3})
        result = categorical(frame, {"row": "exposure", "column": "event", "method": "fisher"})
        self.assertEqual(result["primary"]["test"], "Fisher exact test")
        self.assertTrue(result["effect_size"]["odds_ratio"]["haldane_anscombe_correction"])

    def test_games_howell_uses_simultaneous_level_quantile(self):
        values = [[1, 2, 3, 4], [2, 4, 5, 8], [5, 6, 8, 9]]
        frame = pd.DataFrame({"value": sum(values, []), "group": list("AAAAABBBBCCCC")[:12]})
        # Explicit labels avoid relying on the visual grouping above.
        frame["group"] = [label for label, group in zip("ABC", values) for _ in group]
        result = oneway(frame, {"outcome": "value", "group": "group", "method": "welch", "bootstrap": 0})
        contrast = result["posthoc"][0]
        x, y = np.array(values[0], float), np.array(values[1], float)
        n1, n2 = len(x), len(y)
        v1, v2 = np.var(x, ddof=1), np.var(y, ddof=1)
        se = np.sqrt(v1 / n1 + v2 / n2)
        df = se**4 / ((v1 / n1) ** 2 / (n1 - 1) + (v2 / n2) ** 2 / (n2 - 1))
        q_critical = stats.studentized_range.ppf(0.95, 3, df)
        expected_half_width = q_critical * se / np.sqrt(2)
        actual_half_width = (contrast["confidence_interval"]["upper"] - contrast["confidence_interval"]["lower"]) / 2
        self.assertAlmostEqual(actual_half_width, expected_half_width)

    def test_kruskal_effect_is_not_mislabeled(self):
        frame = pd.DataFrame({"value": [1, 2, 3, 4, 5, 6, 7, 8, 9], "group": ["a"] * 3 + ["b"] * 3 + ["c"] * 3})
        result = oneway(frame, {"outcome": "value", "group": "group", "method": "kruskal", "posthoc": False, "bootstrap": 0})
        self.assertEqual(result["primary"]["effect_size"]["name"], "eta_squared_H")

    def test_numeric_group_and_condition_labels(self):
        frame = pd.DataFrame({"value": [1, 2, 3, 4, 2, 4, 5, 7], "group": [0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 1.0]})
        result = independent(frame, {"outcome": "value", "group": "group", "group_order": [0, 1], "method": "welch", "bootstrap": 0})
        self.assertEqual(result["groups"][0]["label"], "0")
        plot_groups = grouped_outcomes(frame, "value", "group", ["0", "1"])
        self.assertEqual([len(values) for values in plot_groups], [4, 4])
        three = pd.DataFrame({"value": [1, 2, 2, 4, 4, 5, 5, 6, 7], "group": [0.0, 0.0, 0.0, 1.0, 1.0, 1.0, 2.0, 2.0, 2.0]})
        multi = oneway(three, {"outcome": "value", "group": "group", "group_order": [0, 1, 2], "method": "kruskal", "posthoc": False, "bootstrap": 0})
        self.assertEqual([item["label"] for item in multi["groups"]], ["0", "1", "2"])
        long = pd.DataFrame({"id": [1, 1, 1, 2, 2, 2, 3, 3, 3], "condition": [0, 1, 2] * 3, "value": [1, 2, 4, 2, 3, 4, 3, 5, 6]})
        repeated_result = repeated(long, {"outcome": "value", "condition": "condition", "id": "id", "posthoc": False, "bootstrap": 0})
        self.assertEqual(repeated_result["n_complete_blocks"], 3)

    def test_large_offset_values_are_not_called_constant(self):
        result = normality(np.array([1e9, 1e9 + 1, 1e9 + 2, 1e9 + 3]))
        self.assertEqual(result["status"], "ok")

    def test_invalid_method_requests_fail_instead_of_fallback(self):
        with self.assertRaises(ValueError):
            independent(pd.DataFrame({"value": [1, 2, 3, 4], "group": [0, 0, 1, 1]}), {"outcome": "value", "group": "group", "method": "welch", "alternative": "invalid"})
        frame = pd.DataFrame({"a": ["x", "x", "y", "y"], "b": ["u", "v", "u", "v"], "c": [1, 2, 3, 4]})
        with self.assertRaises(ValueError):
            categorical(frame, {"row": "a", "column": "c", "method": "fisher"})
        with self.assertRaises(ValueError):
            categorical(frame, {"row": "a", "column": "c", "method": "monte_carlo", "monte_carlo": 0})


class WorkflowIntegrationTests(unittest.TestCase):
    def test_csv_cleaning_contract_and_finalize(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir, output_dir, work_dir = root / "input", root / "output", root / "work"
            input_dir.mkdir()
            rows = [(1, "A"), (2, "A"), (3, "A"), (4, "A"), (100, "A"), ("", "A"), (2, "B"), (3, "B"), (4, "B"), (5, "B"), (6, "B"), ("NA", "B"), (2, "B")]
            pd.DataFrame(rows, columns=["value", "group"]).to_csv(input_dir / "synthetic.csv", index=False)
            property_types = {"case_id": "string", "status": "string", "main_results": "array", "sources": "array", "uncertainty": "array", "change_records": "array", "custom_answer": "object"}
            properties = {name: {"type": kind} for name, kind in property_types.items()}
            properties["optional_note"] = {"type": "string"}
            case = {"case_id": "synthetic-demo", "output_contract": {"type": "object", "properties": properties, "required": list(property_types)}}
            (input_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
            plan = {"source": {"path": "synthetic.csv"}, "numeric_columns": ["value"], "categorical_columns": ["group"], "group_column": "group", "duplicate_policy": "drop_exact", "analyses": [{"id": "group_comparison", "type": "independent", "outcome": "value", "group": "group", "method": "welch", "bootstrap": 20}]}
            (work_dir).mkdir()
            plan_path = work_dir / "plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "init", "--input", str(input_dir), "--case", str(input_dir / "case.json"), "--output", str(output_dir), "--work", str(work_dir)], check=True, capture_output=True, text=True, env=environment)
            initialized = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(initialized["status"], "partial")
            self.assertIn("custom_answer", initialized)
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "run", "--input", str(input_dir), "--output", str(output_dir), "--work", str(work_dir), "--plan", str(plan_path)], check=True, capture_output=True, text=True, env=environment)
            result = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["data_quality"]["n_raw"], 13)
            self.assertEqual(result["data_quality"]["n_cleaned"], 12)
            self.assertEqual(result["data_quality"]["n_excluded"], 1)
            self.assertIsNone(result["custom_answer"])
            self.assertNotIn("optional_note", result)
            self.assertEqual(result["status"], "partial")
            excluded_path = output_dir / "evidence" / "excluded_rows.csv"
            self.assertTrue(excluded_path.is_file())
            self.assertEqual(len(pd.read_csv(excluded_path)), 1)
            self.assertIn("**Run status:** partial", (output_dir / "report.md").read_text(encoding="utf-8"))
            result["custom_answer"] = {"raw_p": result["main_results"][0]["primary"]["p_value"]}
            result["status"] = "complete"
            candidate = work_dir / "candidate.json"
            candidate.write_text(json.dumps(result), encoding="utf-8")
            completed = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_result.py"), "--case", str(input_dir / "case.json"), "--result", str(candidate), "--output", str(output_dir), "--strict"], capture_output=True, text=True, env=environment)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertTrue(json.loads((output_dir / "evidence" / "final_validation.json").read_text(encoding="utf-8"))["status"] == "passed")
            self.assertIn("**Run status:** complete", (output_dir / "report.md").read_text(encoding="utf-8"))
            tampered = json.loads(candidate.read_text(encoding="utf-8"))
            tampered["main_results"][0]["primary"]["p_value"] = 0.123456
            candidate.write_text(json.dumps(tampered), encoding="utf-8")
            rejected = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_result.py"), "--case", str(input_dir / "case.json"), "--result", str(candidate), "--output", str(output_dir), "--strict"], capture_output=True, text=True, env=environment)
            self.assertEqual(rejected.returncode, 2)
            self.assertIn("canonical analysis_results.json", rejected.stdout)
            nonfinite = json.loads((output_dir / "analysis_results.json").read_text(encoding="utf-8"))[0]["primary"]["p_value"]
            tampered["main_results"][0]["primary"]["p_value"] = nonfinite
            tampered["custom_answer"]["raw_p"] = float("nan")
            candidate.write_text(json.dumps(tampered), encoding="utf-8")
            rejected_nan = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_result.py"), "--case", str(input_dir / "case.json"), "--result", str(candidate), "--output", str(output_dir), "--strict"], capture_output=True, text=True, env=environment)
            self.assertNotEqual(rejected_nan.returncode, 0)
            bypass = json.loads(json.dumps(result))
            bypass.pop("main_results")
            candidate.write_text(json.dumps(bypass), encoding="utf-8")
            rejected_bypass = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_result.py"), "--case", str(input_dir / "case.json"), "--result", str(candidate), "--output", str(output_dir), "--strict"], capture_output=True, text=True, env=environment)
            self.assertEqual(rejected_bypass.returncode, 2)
            failed_query = json.loads(json.dumps(result))
            failed_query["queries"] = [{"id": "hidden_failure", "status": "failed"}]
            candidate.write_text(json.dumps(failed_query), encoding="utf-8")
            rejected_query = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_result.py"), "--case", str(input_dir / "case.json"), "--result", str(candidate), "--output", str(output_dir), "--strict"], capture_output=True, text=True, env=environment)
            self.assertEqual(rejected_query.returncode, 2)
            self.assertIn("failed queries item", rejected_query.stdout)

    def test_descriptive_only_empty_arrays_can_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output_dir, work_dir = root / "output", root / "work"
            work_dir.mkdir()
            plan = {"source": {"path": "synthetic.csv"}, "numeric_columns": ["value"], "categorical_columns": ["group"], "units": {"value": "synthetic unit"}, "duplicate_policy": "report", "outlier_policy": "report", "analyses": []}
            plan_path = work_dir / "plan.json"; plan_path.write_text(json.dumps(plan), encoding="utf-8")
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "run", "--input", str(ROOT / "examples" / "input"), "--case", str(ROOT / "examples" / "input" / "case.json"), "--output", str(output_dir), "--work", str(work_dir), "--plan", str(plan_path)], check=True, capture_output=True, text=True, env=env)
            result = json.loads((output_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["main_results"], [])
            self.assertEqual(result["uncertainty"], [])
            self.assertEqual(result["status"], "complete")
            completed = subprocess.run([sys.executable, str(ROOT / "scripts" / "validate_result.py"), "--case", str(ROOT / "examples" / "input" / "case.json"), "--result", str(output_dir / "result.json"), "--output", str(output_dir), "--strict"], capture_output=True, text=True, env=env)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_headerless_semicolon_data_and_existing_source_row(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir, output_dir, work_dir = root / "input", root / "output", root / "work"
            input_dir.mkdir(); work_dir.mkdir()
            (input_dir / "observations.data").write_text("1;10\n2;20\n3;30\n4;40\n", encoding="utf-8")
            plan = {"source": {"path": "observations.data", "header": None, "column_names": ["source_row", "value"], "expected_columns": ["source_row", "value"]}, "numeric_columns": ["value"]}
            plan_path = work_dir / "plan.json"; plan_path.write_text(json.dumps(plan), encoding="utf-8")
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "run", "--input", str(input_dir), "--output", str(output_dir), "--work", str(work_dir), "--plan", str(plan_path)], check=True, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            cleaned = pd.read_csv(output_dir / "cleaned.csv")
            self.assertEqual(len(cleaned), 4)
            self.assertIn("source_row", cleaned.columns)
            self.assertIn("input_source_row", cleaned.columns)
            self.assertAlmostEqual(cleaned["value"].mean(), 25)
            inventory = json.loads((output_dir / "evidence" / "input_inventory.json").read_text(encoding="utf-8"))
            self.assertEqual(inventory["files"][0]["table"]["n_rows"], 4)
            self.assertIn("explicit analysis plan", inventory["files"][0]["inspection_assumption"])

    def test_regression_and_correlation_diagnostics_are_rendered(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir, output_dir, work_dir = root / "input", root / "output", root / "work"
            input_dir.mkdir(); work_dir.mkdir()
            x = np.arange(1.0, 9.0)
            y = 2 + 3 * x + np.array([0.2, -0.1, 0.3, -0.2, 0.1, 0.0, -0.3, 0.2])
            pd.DataFrame({"x": x, "y": y}).to_csv(input_dir / "regression.csv", index=False)
            plan = {"source": {"path": "regression.csv"}, "numeric_columns": ["x", "y"], "analyses": [{"id": "xy", "type": "correlation", "x": "x", "y": "y"}, {"id": "fit", "type": "regression", "outcome": "y", "numeric_predictors": ["x"]}]}
            plan_path = work_dir / "plan.json"; plan_path.write_text(json.dumps(plan), encoding="utf-8")
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "run", "--input", str(input_dir), "--output", str(output_dir), "--work", str(work_dir), "--plan", str(plan_path)], check=True, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            for name in ["scatter_xy.png", "residual_fitted_fit.png", "observed_fitted_fit.png", "qq_fit.png", "cooks_fit.png"]:
                self.assertTrue((output_dir / "figures" / name).is_file(), name)
            self.assertIn("R²=", (output_dir / "report.md").read_text(encoding="utf-8"))

    def test_sqlite_is_read_only_and_multiple_statements_fail(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_dir, output_dir, work_dir = root / "input", root / "output", root / "work"
            input_dir.mkdir()
            database = input_dir / "synthetic.db"
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE observations (id INTEGER, value REAL)")
                connection.executemany("INSERT INTO observations VALUES (?, ?)", [(1, 1.0), (2, 2.0), (3, 3.0)])
            plan = {"source": {"path": "synthetic.db", "table": "observations"}, "numeric_columns": ["value"], "queries": [{"id": "audited", "sql": "SELECT COUNT(*) AS n FROM observations"}]}
            work_dir.mkdir()
            plan_path = work_dir / "plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "run", "--input", str(input_dir), "--output", str(output_dir), "--work", str(work_dir), "--plan", str(plan_path)], check=True, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            query = pd.read_csv(output_dir / "queries" / "audited.csv")
            self.assertEqual(query.loc[0, "n"], 3)
            self.assertEqual(json.loads((output_dir / "result.json").read_text(encoding="utf-8"))["case_id"], "unknown_case")
            bad_plan = json.loads(plan_path.read_text(encoding="utf-8"))
            bad_plan["queries"] = [{"id": "forbidden", "sql": "SELECT * FROM observations; DELETE FROM observations"}, {"id": "cte_write", "sql": "WITH x AS (SELECT 1) UPDATE observations SET value = 0"}]
            plan_path.write_text(json.dumps(bad_plan), encoding="utf-8")
            subprocess.run([sys.executable, str(ROOT / "scripts" / "workflow.py"), "run", "--input", str(input_dir), "--output", str(output_dir), "--work", str(work_dir), "--plan", str(plan_path)], check=True, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
            log = json.loads((output_dir / "evidence" / "query_log.json").read_text(encoding="utf-8"))
            self.assertEqual(log[0]["status"], "failed")
            self.assertEqual(log[1]["status"], "failed")
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM observations").fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
