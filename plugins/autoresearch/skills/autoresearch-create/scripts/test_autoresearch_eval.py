#!/usr/bin/env python3
"""Comprehensive table-driven, property-based, and real-git integration tests
for autoresearch_eval.py.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import random
import stat
import subprocess
import tempfile
import unittest

import autoresearch_eval as ae


class TestParseMetricsAndUnits(unittest.TestCase):
    def test_parse_metrics_table(self) -> None:
        cases = [
            (
                "single_valid",
                "METRIC total_us=14600\n",
                {"total_us": 14600.0},
            ),
            (
                "multiple_and_micro_sign_and_dot_and_dash",
                "noise line\nMETRIC total_µs=14600.5\nMETRIC cache.hit-rate=0.92\n",
                {"total_µs": 14600.5, "cache.hit-rate": 0.92},
            ),
            (
                "negative_and_zero_values_supported",
                "METRIC log_prob=-1.234\nMETRIC errors=0\n",
                {"log_prob": -1.234, "errors": 0.0},
            ),
            (
                "last_occurrence_wins",
                "METRIC latency_ms=120\nMETRIC latency_ms=95.5\n",
                {"latency_ms": 95.5},
            ),
            (
                "ignores_nan_inf_and_malformed",
                (
                    "METRIC bad_nan=NaN\n"
                    "METRIC bad_inf=Infinity\n"
                    "METRIC bad_ninf=-inf\n"
                    "METRIC bad_str=oops\n"
                    "METRIC missing_eq 123\n"
                    "  METRIC leading_space=10\n"
                    "METRIC ok=42\n"
                ),
                {"ok": 42.0},
            ),
            (
                "empty_output",
                "",
                {},
            ),
        ]
        for name, text, want in cases:
            with self.subTest(name=name):
                self.assertEqual(ae.parse_metrics(text), want)

    def test_infer_unit_table(self) -> None:
        cases = [
            ("total_µs", "us"),
            ("total_us", "us"),
            ("step_ns", "ns"),
            ("compile_ms", "ms"),
            ("wall_s", "s"),
            ("train_sec", "s"),
            ("rss_kb", "kb"),
            ("peak_vram_mb", "mb"),
            ("heap_gb", "gb"),
            ("mfu_percent", "%"),
            ("hit_pct", "%"),
            ("loc", "loc"),
            ("train_loc", "loc"),
            ("lines_of_code", "loc"),
            ("val_bpb", ""),
        ]
        for metric_name, want_unit in cases:
            with self.subTest(metric_name=metric_name):
                self.assertEqual(ae.infer_unit(metric_name), want_unit)


class TestConfigAndGateParsing(unittest.TestCase):
    def test_objective_spec_parse_table(self) -> None:
        valid_cases = [
            ("total_us:lower:us:50", ("total_us", "lower", "us", 50.0)),
            ("val_bpb:minimize::0.002", ("val_bpb", "lower", "", 0.002)),
            ("mfu_percent:maximize", ("mfu_percent", "higher", "%", 0.0)),
            ("score:higher:pts", ("score", "higher", "pts", 0.0)),
        ]
        for spec, want in valid_cases:
            with self.subTest(spec=spec):
                got = ae.parse_objective_arg(spec)
                self.assertEqual((got.name, got.direction, got.unit, got.epsilon), want)

        invalid_cases = [
            "onlyname",
            "a:b:c:d:e",
            ":lower",
            "bad space:lower",
            "lat:sideways",
            "lat:lower:ms:-1",
            "lat:lower:ms:nan",
            "lat:lower:ms:notnum",
        ]
        for spec in invalid_cases:
            with self.subTest(invalid_spec=spec):
                with self.assertRaises(ae.AutoresearchError):
                    ae.parse_objective_arg(spec)

    def test_gate_parse_and_check_table(self) -> None:
        valid_specs = [
            ("rss_mb:max=512", None, 512.0),
            ("acc:min=0.95", 0.95, None),
            ("loc:min=10,max=400", 10.0, 400.0),
        ]
        for spec, want_min, want_max in valid_specs:
            with self.subTest(spec=spec):
                g = ae.parse_gate_arg(spec)
                self.assertEqual((g.min_val, g.max_val), (want_min, want_max))

        invalid_specs = [
            "no_colon",
            "rss_mb:",
            "rss_mb:512",
            "rss_mb:avg=10",
            "rss_mb:max=abc",
            "rss_mb:min=500,max=100",
            "rss_mb:max=inf",
            "bad name:max=10",
        ]
        for spec in invalid_specs:
            with self.subTest(invalid_spec=spec):
                with self.assertRaises(ae.AutoresearchError):
                    ae.parse_gate_arg(spec)

        gate = ae.parse_gate_arg("rss_mb:min=10,max=512")
        check_cases = [
            ("within_bounds", {"rss_mb": 250.0}, None),
            ("exact_min", {"rss_mb": 10.0}, None),
            ("exact_max", {"rss_mb": 512.0}, None),
            ("below_min", {"rss_mb": 5.0}, "below min"),
            ("above_max", {"rss_mb": 600.0}, "exceeds max"),
            ("missing_metric", {}, "missing from output"),
            ("nan_metric", {"rss_mb": float("nan")}, "not finite"),
        ]
        for name, metrics, want_substr in check_cases:
            with self.subTest(check=name):
                res = gate.check(metrics)
                if want_substr is None:
                    self.assertIsNone(res)
                else:
                    self.assertIsNotNone(res)
                    assert res is not None
                    self.assertIn(want_substr, res)

    def test_config_roundtrip_and_legacy_compat(self) -> None:
        legacy = {
            "type": "config",
            "name": "legacy-session",
            "metricName": "total_µs",
            "metricUnit": "µs",
            "bestDirection": "lower",
        }
        cfg = ae.SessionConfig.from_record(legacy)
        self.assertEqual(len(cfg.objectives), 1)
        self.assertEqual(cfg.primary.name, "total_µs")
        self.assertEqual(cfg.primary.direction, "lower")

        multi = ae.SessionConfig.create(
            name="pareto-session",
            objectives=[
                ae.ObjectiveSpec.parse("latency_us", "lower", "us", 25.0),
                ae.ObjectiveSpec.parse("rss_mb", "lower", "mb", 2.0),
            ],
            gates=[ae.MetricGate.parse("loc", max_val=350.0)],
        )
        serialized = multi.to_record()
        restored = ae.SessionConfig.from_record(serialized)
        self.assertEqual(restored, multi)
        self.assertEqual(serialized["metricName"], "latency_us")
        self.assertEqual(serialized["bestDirection"], "lower")

        with self.assertRaises(ae.AutoresearchError):
            ae.SessionConfig.create("dup", [
                ae.ObjectiveSpec.parse("x", "lower"),
                ae.ObjectiveSpec.parse("x", "higher"),
            ])


class TestGatesAndParetoEvaluation(unittest.TestCase):
    def setUp(self) -> None:
        self.objs = (
            ae.ObjectiveSpec.parse("val_bpb", "lower", "", 0.01),
            ae.ObjectiveSpec.parse("vram_mb", "lower", "mb", 100.0),
            ae.ObjectiveSpec.parse("mfu_pct", "higher", "%", 1.0),
        )
        self.cfg = ae.SessionConfig.create(
            name="test",
            objectives=list(self.objs),
            gates=[ae.MetricGate.parse("loc", max_val=500.0)],
        )

    def _entry(self, run: int, bpb: float, vram: float, mfu: float) -> ae.FrontierEntry:
        return ae.FrontierEntry(
            run=run,
            commit=f"c{run:06d}",
            parent="",
            description=f"run {run}",
            metrics={"val_bpb": bpb, "vram_mb": vram, "mfu_pct": mfu, "loc": 300.0},
        )

    def test_evaluate_gates_permutations(self) -> None:
        ok_metrics = {"val_bpb": 1.0, "vram_mb": 8000.0, "mfu_pct": 42.0, "loc": 300.0}
        cases = [
            ("all_ok", ok_metrics, False, True, False, True, "ok"),
            ("bench_timeout", ok_metrics, True, True, False, False, "crash"),
            ("missing_objective", {"val_bpb": 1.0}, False, True, False, False, "crash"),
            ("checks_timeout", ok_metrics, False, False, True, False, "checks_failed"),
            ("checks_nonzero", ok_metrics, False, False, False, False, "checks_failed"),
            (
                "metric_gate_exceeded",
                {**ok_metrics, "loc": 550.0},
                False,
                True,
                False,
                False,
                "checks_failed",
            ),
        ]
        for name, m, b_to, c_ok, c_to, want_pass, want_status in cases:
            with self.subTest(name=name):
                res = ae.evaluate_gates(m, self.cfg, b_to, c_ok, c_to)
                self.assertEqual((res.passed, res.status), (want_pass, want_status))

    def test_pareto_scenarios_table(self) -> None:
        base = self._entry(1, 1.000, 10000.0, 40.0)
        d0 = ae.evaluate_pareto(base, (), self.objs)
        self.assertTrue(d0.accepted)
        self.assertEqual(len(d0.frontier), 1)

        cases = [
            # Within-epsilon improvement on one axis: MUST BE REJECTED (noise immunity!).
            ("within_epsilon_noise_rejected", self._entry(2, 0.995, 10000.0, 40.0), False, 1, 0),
            # Exact tie: rejected.
            ("exact_tie_rejected", self._entry(2, 1.000, 10000.0, 40.0), False, 1, 0),
            # Worse on all axes within epsilon: rejected.
            ("slight_regression_rejected", self._entry(2, 1.004, 10040.0, 39.5), False, 1, 0),
            # Clear improvement beyond epsilon on val_bpb, equal on others: accepted & prunes base.
            ("clear_win_prunes_base", self._entry(2, 0.950, 10000.0, 40.0), True, 1, 1),
            # Genuine tradeoff (better val_bpb beyond eps, worse vram): accepted, keeps both.
            ("tradeoff_keeps_both", self._entry(2, 0.920, 20000.0, 40.0), True, 2, 0),
            # Better val_bpb beyond eps, slight vram regression (within eps): accepted, does NOT prune base (prevents creeping drift!).
            ("no_creeping_drift_on_prune", self._entry(2, 0.950, 10080.0, 40.0), True, 2, 0),
        ]
        for name, cand, want_accept, want_size, want_pruned in cases:
            with self.subTest(name=name):
                dec = ae.evaluate_pareto(cand, d0.frontier, self.objs)
                self.assertEqual(dec.accepted, want_accept)
                self.assertEqual(len(dec.frontier), want_size)
                self.assertEqual(len(dec.pruned), want_pruned)


class TestParetoProperties(unittest.TestCase):
    """Randomized property-based invariant tests over Pareto frontier streams."""

    def test_property_zero_creeping_drift_and_mutual_nondominance(self) -> None:
        rng = random.Random(20261210)
        objs = (
            ae.ObjectiveSpec.parse("lat", "lower", "us", 5.0),
            ae.ObjectiveSpec.parse("mem", "lower", "mb", 10.0),
            ae.ObjectiveSpec.parse("tput", "higher", "rps", 20.0),
        )
        for trial in range(25):
            frontier: tuple[ae.FrontierEntry, ...] = ()
            best_lat = math.inf
            best_mem = math.inf
            best_tput = -math.inf

            for run in range(1, 80):
                cand = ae.FrontierEntry(
                    run=run,
                    commit=f"c{run}",
                    parent="",
                    description="rand",
                    metrics={
                        "lat": rng.uniform(50.0, 200.0),
                        "mem": rng.uniform(50.0, 300.0),
                        "tput": rng.uniform(100.0, 1000.0),
                    },
                )
                dec = ae.evaluate_pareto(cand, frontier, objs)
                frontier = dec.frontier

                cur_best_lat = min(f.metrics["lat"] for f in frontier)
                cur_best_mem = min(f.metrics["mem"] for f in frontier)
                cur_best_tput = max(f.metrics["tput"] for f in frontier)

                # Invariant 1: Best achieved value on EVERY objective is monotonic (zero drift).
                self.assertLessEqual(cur_best_lat, best_lat, f"lat drifted in trial {trial}")
                self.assertLessEqual(cur_best_mem, best_mem, f"mem drifted in trial {trial}")
                self.assertGreaterEqual(cur_best_tput, best_tput, f"tput drifted in trial {trial}")
                best_lat, best_mem, best_tput = cur_best_lat, cur_best_mem, cur_best_tput

                # Invariant 2: No surviving frontier entry transitively dominates another.
                for i, a in enumerate(frontier):
                    for j, b in enumerate(frontier):
                        if i != j:
                            self.assertFalse(
                                ae.transitively_dominates(a.metrics, b, objs),
                                "surviving frontier contains transitively dominated pair",
                            )

    def test_property_noise_ball_never_inflates_archive(self) -> None:
        rng = random.Random(42)
        objs = (
            ae.ObjectiveSpec.parse("a", "lower", "", 1.0),
            ae.ObjectiveSpec.parse("b", "higher", "", 2.0),
        )
        anchor = ae.FrontierEntry(1, "c1", "", "base", {"a": 100.0, "b": 50.0})
        frontier = ae.evaluate_pareto(anchor, (), objs).frontier

        for run in range(2, 250):
            noisy = ae.FrontierEntry(
                run=run,
                commit=f"c{run}",
                parent="c1",
                description="noise",
                metrics={
                    "a": 100.0 + rng.uniform(-1.0, 2.0),  # improvement <= 1.0 == eps_a
                    "b": 50.0 + rng.uniform(-4.0, 2.0),   # improvement <= 2.0 == eps_b
                },
            )
            dec = ae.evaluate_pareto(noisy, frontier, objs)
            self.assertFalse(dec.accepted)
            self.assertEqual(len(dec.frontier), 1)

    def test_property_1d_matches_scalar_running_best_oracle(self) -> None:
        rng = random.Random(99)
        for direction in ("lower", "higher"):
            objs = (ae.ObjectiveSpec.parse("m", direction, "", 0.0),)
            frontier: tuple[ae.FrontierEntry, ...] = ()
            running_best: float | None = None

            for run in range(1, 100):
                val = round(rng.uniform(-50.0, 50.0), 1)
                cand = ae.FrontierEntry(run, f"c{run}", "", "step", {"m": val})
                dec = ae.evaluate_pareto(cand, frontier, objs)
                frontier = dec.frontier

                if running_best is None:
                    want_keep = True
                    running_best = val
                elif direction == "lower" and val < running_best:
                    want_keep = True
                    running_best = val
                elif direction == "higher" and val > running_best:
                    want_keep = True
                    running_best = val
                else:
                    want_keep = False

                self.assertEqual(dec.accepted, want_keep)
                self.assertEqual(len(frontier), 1)
                self.assertEqual(frontier[0].metrics["m"], running_best)


class TestConfidenceScoring(unittest.TestCase):
    def test_mad_and_confidence_including_negative_and_zero_metrics(self) -> None:
        # Matches SKILL.md worked example: [15200, 15400, 14800, 15100, 14600] -> MAD=300, conf=2.0
        cfg = ae.SessionConfig.create(
            "lat", [ae.ObjectiveSpec.parse("total_us", "lower", "us")]
        )
        vals = [
            (15200.0, "keep"),
            (15400.0, "discard"),
            (14800.0, "keep"),
            (15100.0, "discard"),
            (14600.0, "keep"),
        ]
        records = tuple(
            {"run": i + 1, "metric": v, "metrics": {"total_us": v}, "status": st}
            for i, (v, st) in enumerate(vals)
        )
        lead_conf, per_conf, per_mad = ae.compute_confidences(records, cfg)
        self.assertEqual(per_mad["total_us"], 300.0)
        self.assertEqual(lead_conf, 2.0)
        self.assertEqual(per_conf["total_us"], 2.0)

        # Fewer than 3 valid runs -> None; crash runs ignored.
        short_records = (
            {"run": 1, "metric": -2.0, "metrics": {"ll": -2.0}, "status": "keep"},
            {"run": 2, "metric": None, "metrics": {}, "status": "crash"},
            {"run": 3, "metric": -1.5, "metrics": {"ll": -1.5}, "status": "keep"},
        )
        neg_cfg = ae.SessionConfig.create(
            "neg", [ae.ObjectiveSpec.parse("ll", "higher", "")]
        )
        conf_2, _, _ = ae.compute_confidences(short_records, neg_cfg)
        self.assertIsNone(conf_2)

        # Negative values with 3 valid runs work properly (maximizing log-likelihood).
        neg_records = short_records + (
            {"run": 4, "metric": -1.8, "metrics": {"ll": -1.8}, "status": "discard"},
        )
        conf_3, _, mad_3 = ae.compute_confidences(neg_records, neg_cfg)
        self.assertAlmostEqual(mad_3["ll"] or 0.0, 0.2, places=5)
        self.assertAlmostEqual(conf_3 or 0.0, 2.5, places=5)


class TestGitEndToEndIntegration(unittest.TestCase):
    """End-to-end integration tests against a real temporary git repository."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ar-test-repo-")
        self.repo = Path(self._tmp.name)
        self._git("init")
        self._git("config", "user.email", "test@example.com")
        self._git("config", "user.name", "Test Runner")
        (self.repo / "app.py").write_text("LAT = 100\nMEM = 50\n", encoding="utf-8")
        self._git("add", "app.py")
        self._git("commit", "-m", "initial")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _git(self, *args: str) -> str:
        res = subprocess.run(
            ["git", *args],
            cwd=str(self.repo),
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip()

    def _write_bench(self, body: str) -> None:
        p = self.repo / "autoresearch.sh"
        p.write_text(body, encoding="utf-8")
        p.chmod(p.stat().st_mode | stat.S_IXUSR)

    def test_full_pareto_lifecycle_preserves_stashes_optional_files_and_gc_refs(self) -> None:
        # Seed an unrelated user git stash BEFORE autoresearch starts!
        (self.repo / "app.py").write_text("USER_STASHED_WORK = True\n", encoding="utf-8")
        self._git("stash", "push", "-m", "important-unrelated-user-stash")
        stash_before = self._git("stash", "list")
        self.assertIn("important-unrelated-user-stash", stash_before)

        # Write autoresearch.sh WITHOUT optional autoresearch.checks.sh or autoresearch.ideas.md.
        self._write_bench(
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            "python3 -c 'import app; print(f\"METRIC lat_us={app.LAT}\"); print(f\"METRIC mem_mb={app.MEM}\")'\n"
            "echo \"METRIC loc=$(wc -l < app.py | tr -d ' ')\"\n"
        )
        (self.repo / "autoresearch.md").write_text("# Session\n", encoding="utf-8")
        self._git("add", "autoresearch.sh", "autoresearch.md")
        self._git("commit", "-m", "setup autoresearch")

        # 1. Init 2-objective Pareto session with a LOC guardrail.
        rc = ae.main([
            "init",
            "--working-dir", str(self.repo),
            "--name", "pareto-demo",
            "--objective", "lat_us:lower:us:5",
            "--objective", "mem_mb:lower:mb:2",
            "--gate", "loc:max=10",
        ])
        self.assertEqual(rc, 0)

        # 2. Run #1: Baseline -> keep.
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Baseline measurement",
                "--asi", "Initial baseline",
            ]),
            0,
        )
        c_base = self._git("rev-parse", "--short=7", "HEAD")

        # 3. Run #2: Tradeoff A (much faster lat_us=60, higher mem_mb=80) -> keep on frontier!
        (self.repo / "app.py").write_text("LAT = 60\nMEM = 80\n", encoding="utf-8")
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Preallocate lookup table",
                "--asi", "Fast path trades +30MB RAM for -40us latency",
            ]),
            0,
        )
        c_fast = self._git("rev-parse", "--short=7", "HEAD")
        self.assertNotEqual(c_fast, c_base)

        # 4. Run #3: Dominated + staged stray file -> discard! Must cleanly revert without popping user stash!
        (self.repo / "app.py").write_text("LAT = 95\nMEM = 85\n", encoding="utf-8")
        (self.repo / "stray.txt").write_text("unwanted\n", encoding="utf-8")
        self._git("add", "stray.txt")
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Unaligned buffer experiment",
                "--asi", "Dominated by lookup table",
            ]),
            0,
        )
        self.assertFalse((self.repo / "stray.txt").exists())
        self.assertEqual((self.repo / "app.py").read_text(encoding="utf-8"), "LAT = 60\nMEM = 80\n")
        # User's unrelated stash MUST still be intact!
        self.assertEqual(self._git("stash", "list"), stash_before)
        # autoresearch.sh must still be executable!
        self.assertTrue(os.access(self.repo / "autoresearch.sh", os.X_OK))

        # 5. Checkout baseline commit to explore low-memory branch of frontier!
        self.assertEqual(
            ae.main(["checkout", "--working-dir", str(self.repo), "--commit", c_base]),
            0,
        )
        self.assertEqual((self.repo / "app.py").read_text(encoding="utf-8"), "LAT = 100\nMEM = 50\n")

        # Force aggressive git gc --prune=now: c_fast (non-ancestor of HEAD!) MUST survive via refs/autoresearch/keep/!
        self._git("gc", "--prune=now")
        self.assertEqual(self._git("cat-file", "-t", c_fast), "commit")

        # 6. Run #4 from c_base: low-memory win (lat_us=105, mem_mb=30) -> keep! Frontier now has 3 points.
        (self.repo / "app.py").write_text("LAT = 105\nMEM = 30\n", encoding="utf-8")
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Compact bitpacked representation",
                "--asi", "Drops memory to 30MB with slight decode cost",
            ]),
            0,
        )

        # 7. Run #5: Violates LOC gate (> 10 lines) -> checks_failed & reverted!
        bloated = "LAT = 20\nMEM = 10\n" + "# pad\n" * 12
        (self.repo / "app.py").write_text(bloated, encoding="utf-8")
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Bloated unrolled table",
                "--asi", "Violated loc<=10 gate",
            ]),
            0,
        )
        self.assertEqual((self.repo / "app.py").read_text(encoding="utf-8"), "LAT = 105\nMEM = 30\n")

        # Verify JSONL reconstruction == frontier.json (roundtrip invariant).
        jsonl_text = (self.repo / "autoresearch.jsonl").read_text(encoding="utf-8")
        state = ae.reconstruct_state(jsonl_text)
        self.assertEqual(state.total_runs, 5)
        self.assertEqual(state.records[-1]["status"], "checks_failed")
        self.assertEqual(state.records[-1]["metric"], 20.0)
        self.assertEqual(len(state.frontier), 3)

        frontier_disk = json.loads(
            (self.repo / "autoresearch.frontier.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            [f["run"] for f in frontier_disk["frontier"]],
            [f.run for f in state.frontier],
        )

        # Verify status command succeeds.
        self.assertEqual(ae.main(["status", "--working-dir", str(self.repo)]), 0)

    def test_bench_timeout_kills_runaway_process_group_and_records_crash(self) -> None:
        self._write_bench("#!/usr/bin/env bash\nsleep 10\n")
        self.assertEqual(
            ae.main([
                "init",
                "--working-dir", str(self.repo),
                "--name", "hang-test",
                "--objective", "lat_us:lower:us",
            ]),
            0,
        )
        self.assertEqual(
            ae.main(["bench", "--working-dir", str(self.repo), "--timeout", "0.2"]),
            0,
        )
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Infinite loop bug",
                "--asi", "Timed out after 0.2s",
            ]),
            0,
        )
        state = ae.reconstruct_state(
            (self.repo / "autoresearch.jsonl").read_text(encoding="utf-8")
        )
        self.assertEqual(state.total_runs, 1)
        self.assertEqual(state.records[0]["status"], "crash")
        self.assertIsNone(state.records[0]["metric"])

    def test_multi_segment_reset_checks_script_and_cli_sad_paths(self) -> None:
        (self.repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        self._git("add", ".gitignore")
        self._git("commit", "-m", "ignore pycache")

        # CLI sad paths before init: status/bench/record/checkout return exit code 2.
        self.assertEqual(ae.main(["status", "--working-dir", str(self.repo)]), 2)
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 2)
        self.assertEqual(
            ae.main(["record", "--working-dir", str(self.repo), "--description", "x"]),
            2,
        )
        self.assertEqual(
            ae.main(["checkout", "--working-dir", str(self.repo), "--commit", "deadbeef"]),
            2,
        )

        # Init with 5 objectives triggers advisory stderr warning and succeeds.
        self.assertEqual(
            ae.main([
                "init",
                "--working-dir", str(self.repo),
                "--name", "seg0",
                "--objective", "a:lower",
                "--objective", "b:lower",
                "--objective", "c:higher",
                "--objective", "d:lower",
                "--objective", "e:higher",
            ]),
            0,
        )

        # Missing autoresearch.sh returns exit code 2.
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 2)

        # Re-init into segment 1 (single objective) resets frontier while keeping run numbers monotonic.
        self._write_bench("#!/usr/bin/env bash\necho 'METRIC lat_us=50'\n")
        self._git("add", "autoresearch.sh")
        self._git("commit", "-m", "add bench")
        head_before_baseline = self._git("rev-parse", "--short=7", "HEAD")

        self.assertEqual(
            ae.main([
                "init",
                "--working-dir", str(self.repo),
                "--name", "seg1",
                "--objective", "lat_us:lower:us",
            ]),
            0,
        )
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Baseline clean tree",
                "--asi", '{"hypothesis":"seed","summary":"clean baseline"}',
            ]),
            0,
        )
        # Clean baseline makes no empty commit: commit == parent == HEAD.
        state = ae.reconstruct_state(
            (self.repo / "autoresearch.jsonl").read_text(encoding="utf-8")
        )
        self.assertEqual(state.segment, 1)
        self.assertEqual(state.records[0]["commit"], head_before_baseline)
        self.assertEqual(state.records[0]["parent"], head_before_baseline)
        self.assertEqual(state.records[0]["asi"]["hypothesis"], "seed")

        # Add failing autoresearch.checks.sh -> status becomes checks_failed.
        checks = self.repo / "autoresearch.checks.sh"
        checks.write_text("#!/usr/bin/env bash\necho 'unit test failed' >&2\nexit 1\n", encoding="utf-8")
        checks.chmod(checks.stat().st_mode | stat.S_IXUSR)
        self._write_bench("#!/usr/bin/env bash\necho 'METRIC lat_us=30'\n")
        self.assertEqual(ae.main(["bench", "--working-dir", str(self.repo)]), 0)
        self.assertEqual(
            ae.main([
                "record",
                "--working-dir", str(self.repo),
                "--description", "Fast but broke checks",
                "--asi", "Failed unit test",
            ]),
            0,
        )
        state2 = ae.reconstruct_state(
            (self.repo / "autoresearch.jsonl").read_text(encoding="utf-8")
        )
        self.assertEqual(state2.records[-1]["status"], "checks_failed")
        self.assertEqual(len(state2.frontier), 1)
        self.assertEqual(state2.frontier[0].metrics["lat_us"], 50.0)

        # Malformed JSONL sad-path errors.
        for bad_jsonl in ("not json\n", "[]\n", '{"run":1,"status":"keep"}\n'):
            with self.subTest(bad_jsonl=bad_jsonl.strip()):
                with self.assertRaises(ae.AutoresearchError):
                    ae.reconstruct_state(bad_jsonl)


if __name__ == "__main__":
    unittest.main()
