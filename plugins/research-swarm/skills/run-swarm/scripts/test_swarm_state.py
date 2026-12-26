#!/usr/bin/env python3
"""Table-driven, property-based, and CLI integration tests for swarm_state.py."""

from __future__ import annotations

import contextlib
import io
import json
import random
import tempfile
import unittest
from pathlib import Path
from typing import Any

import swarm_state as ss

CONFIG = {
    "type": "config",
    "name": "demo",
    "islands": [{"id": "A", "lens": "algorithmic"}, {"id": "B", "lens": "data layout"}],
    "axes": {"mechanism": ["algo", "layout"], "scope": ["local", "global"]},
}


def proposal(pid: str, island: str = "A", cell: str = "algo/local", **extra: Any) -> dict[str, Any]:
    return {"type": "proposal", "id": pid, "island": island, "cell": cell,
            "title": f"idea {pid}", "falsifier": "metric does not move", **extra}


def advance(pid: str, to: str, **extra: Any) -> dict[str, Any]:
    return {"type": "advance", "id": pid, "to": to, **extra}


def state_of(*events: dict[str, Any]) -> dict[str, Any]:
    return ss.replay([CONFIG, *events])


def executed(pid: str, outcome: str) -> list[dict[str, Any]]:
    return [advance(pid, "selected"), advance(pid, outcome)]


def frozen(pid: str) -> list[dict[str, Any]]:
    return [advance(pid, "selected"), advance(pid, "supported", evidence="run 4"),
            advance(pid, "survived"), advance(pid, "frozen", evidence="rep.md")]


class TestApplyEvent(unittest.TestCase):
    def assert_rejected(self, events: list[dict[str, Any]], fragment: str) -> None:
        with self.assertRaises(ss.SwarmError) as ctx:
            ss.replay(events)
        self.assertIn(fragment, str(ctx.exception))

    def test_config_accepts_and_applies_defaults(self) -> None:
        state = ss.replay([{**CONFIG, "eloK": 16}])
        self.assertEqual(state["config"]["eloK"], 16)
        self.assertEqual(state["config"]["stagnationRounds"], ss.DEFAULTS["stagnationRounds"])
        self.assertEqual(state["islands"]["B"], {"lens": "data layout", "generation": 0, "since": 0})
        self.assertEqual(len(ss.cells_of(state["config"])), 4)

    def test_config_rejections(self) -> None:
        cases = [
            ("no_islands", [{**CONFIG, "islands": []}], "at least one island"),
            ("island_without_lens", [{**CONFIG, "islands": [{"id": "A"}]}], "at least one island"),
            ("islands_not_a_list", [{**CONFIG, "islands": "A"}], "at least one island"),
            ("duplicate_island", [{**CONFIG, "islands": [CONFIG["islands"][0]] * 2}], "unique"),
            ("no_axes", [{**CONFIG, "axes": {}}], "at least one axis"),
            ("empty_axis", [{**CONFIG, "axes": {"m": []}}], "at least one axis"),
            ("double_init", [CONFIG, CONFIG], "already initialized"),
            ("event_before_init", [{"type": "round"}], "not initialized"),
            ("unknown_type", [CONFIG, {"type": "bogus"}], "unknown event type"),
        ]
        for name, events, fragment in cases:
            with self.subTest(name):
                self.assert_rejected(events, fragment)

    def test_extend_axis(self) -> None:
        state = state_of({"type": "extend", "axis": "scope", "value": "cross-module"})
        self.assertEqual(len(ss.cells_of(state["config"])), 6)
        self.assertEqual(state_of({"type": "extend", "axis": "scope", "value": "x"}, proposal("p1", cell="algo/x"))["proposals"]["p1"]["cell"], "algo/x")
        cases = [
            ("unknown_axis", {"axis": "nope", "value": "x"}, "unknown axis"),
            ("duplicate_value", {"axis": "scope", "value": "local"}, "already has value"),
            ("empty_value", {"axis": "scope", "value": ""}, "non-empty string"),
            ("slash_in_value", {"axis": "scope", "value": "a/b"}, "non-empty string"),
        ]
        for name, fields, fragment in cases:
            with self.subTest(name):
                self.assert_rejected([CONFIG, {"type": "extend", **fields}], fragment)

    def test_proposal_accepts(self) -> None:
        state = state_of({"type": "round"}, proposal("p1", origin="invert"))
        p = state["proposals"]["p1"]
        self.assertEqual((p["status"], p["rating"], p["matches"], p["round"], p["generation"]),
                         ("proposed", ss.START_RATING, 0, 1, 0))
        self.assertEqual(p["origin"], "invert")

    def test_proposal_rejections(self) -> None:
        cases = [
            ("duplicate", [proposal("p1"), proposal("p1")], "duplicate proposal id"),
            ("unknown_island", [proposal("p1", island="Z")], "unknown island"),
            ("unknown_cell", [proposal("p1", cell="algo/nowhere")], "unknown cell"),
            ("missing_falsifier", [proposal("p1", falsifier="")], "no falsifier"),
            ("missing_title", [proposal("p1", title="")], "needs 'id' and 'title'"),
            ("non_string_id", [proposal(["p1"])], "needs 'id' and 'title'"),  # type: ignore[arg-type]
        ]
        for name, events, fragment in cases:
            with self.subTest(name):
                self.assert_rejected([CONFIG, *events], fragment)

    def test_match_updates_elo(self) -> None:
        cases = [("a", 1216.0, 1184.0), ("b", 1184.0, 1216.0), ("draw", 1200.0, 1200.0)]
        for winner, want_a, want_b in cases:
            with self.subTest(winner):
                state = state_of(proposal("p1"), proposal("p2"), {"type": "match", "a": "p1", "b": "p2", "winner": winner})
                self.assertAlmostEqual(state["proposals"]["p1"]["rating"], want_a)
                self.assertAlmostEqual(state["proposals"]["p2"]["rating"], want_b)
                self.assertEqual(state["proposals"]["p1"]["matches"], 1)
                self.assertIn(frozenset(("p1", "p2")), state["played"])

    def test_match_rejections(self) -> None:
        base = [proposal("p1"), proposal("p2"), proposal("q1", island="B")]
        cases = [
            ("self_match", [{"type": "match", "a": "p1", "b": "p1", "winner": "a"}], "against itself"),
            ("unknown", [{"type": "match", "a": "p1", "b": "zz", "winner": "a"}], "unknown proposal"),
            ("unhashable_id", [{"type": "match", "a": ["p1"], "b": "p2", "winner": "a"}], "unknown proposal"),
            ("bad_winner", [{"type": "match", "a": "p1", "b": "p2", "winner": "p1"}], "winner must be"),
            ("cross_island", [{"type": "match", "a": "p1", "b": "q1", "winner": "a"}], "different islands"),
            ("cross_generation", [{"type": "reset", "island": "A", "lens": "new"}, proposal("p3"),
                                  {"type": "match", "a": "p1", "b": "p3", "winner": "a"}], "different islands"),
        ]
        for name, events, fragment in cases:
            with self.subTest(name):
                self.assert_rejected([CONFIG, *base, *events], fragment)

    def test_lifecycle_transitions(self) -> None:
        paths = [
            ["selected", "supported", "survived", "frozen", "overturned"],
            ["selected", "supported", "survived", "killed"],
            ["selected", "supported", "killed"],
            ["selected", "refuted"],
            ["selected", "inconclusive"],
            ["retired"],
        ]
        for path in paths:
            with self.subTest("->".join(path)):
                events = [advance("p1", to, evidence="e" if to == "frozen" else None) for to in path]
                self.assertEqual(state_of(proposal("p1"), *events)["proposals"]["p1"]["status"], path[-1])

    def test_lifecycle_rejections(self) -> None:
        cases = [
            ("skip_selection", [advance("p1", "supported")], "from proposed to supported"),
            ("freeze_unreviewed", [*executed("p1", "supported"), advance("p1", "frozen", evidence="e")], "from supported to frozen"),
            ("refuted_is_terminal", [*executed("p1", "refuted"), advance("p1", "survived")], "from refuted to survived"),
            ("unknown_target", [advance("p1", "bogus")], "from proposed to bogus"),
            ("unknown_id", [advance("zz", "selected")], "unknown proposal"),
            ("freeze_without_evidence", [*executed("p1", "supported"), advance("p1", "survived"), advance("p1", "frozen")], "needs --evidence"),
            ("retired_generation", [{"type": "reset", "island": "A", "lens": "new"}, advance("p1", "selected")], "retired island generation"),
        ]
        for name, events, fragment in cases:
            with self.subTest(name):
                self.assert_rejected([CONFIG, proposal("p1"), *events], fragment)

    def test_advance_records_payload_percentile_and_rounds(self) -> None:
        state = state_of(
            proposal("p1"), proposal("p2"), proposal("p3"),
            {"type": "match", "a": "p1", "b": "p2", "winner": "a"},
            {"type": "round"},
            advance("p1", "selected"), advance("p2", "selected"),
            advance("p1", "supported", score=1.5, evidence="run 4", note="held on holdout"),
        )
        p1, p2 = state["proposals"]["p1"], state["proposals"]["p2"]
        self.assertEqual((p1["percentile"], p2["percentile"]), (1.0, 0.0))
        self.assertEqual((p1["score"], p1["evidence"], p1["note"], p1["executedRound"]), (1.5, "run 4", "held on holdout", 1))
        self.assertNotIn("executedRound", p2)
        self.assertEqual(state_of(proposal("solo"), advance("solo", "selected"))["proposals"]["solo"]["percentile"], 0.5)

    def test_freeze_keeps_executor_evidence_and_adds_replication(self) -> None:
        p = state_of({"type": "round"}, proposal("p1"), *frozen("p1"))["proposals"]["p1"]
        self.assertEqual((p["evidence"], p["replication"], p["frozenRound"]), ("run 4", "rep.md", 1))

    def test_reset(self) -> None:
        state = state_of({"type": "round"}, proposal("p1"), {"type": "reset", "island": "A", "lens": "new lens"})
        self.assertEqual(state["islands"]["A"], {"lens": "new lens", "generation": 1, "since": 1})
        self.assertEqual(ss.pool(state, "A"), [])
        self.assert_rejected([CONFIG, {"type": "reset", "island": "Z", "lens": "x"}], "unknown island")
        self.assert_rejected([CONFIG, {"type": "reset", "island": "A", "lens": ""}], "needs a new lens")

    def test_apply_event_does_not_mutate_input_state(self) -> None:
        before = state_of(proposal("p1"), proposal("p2"))
        snapshot = json.dumps(before, sort_keys=True, default=list)
        ss.apply_event(before, {"type": "match", "a": "p1", "b": "p2", "winner": "a"})
        ss.apply_event(before, advance("p1", "selected"))
        self.assertEqual(json.dumps(before, sort_keys=True, default=list), snapshot)


class TestStatistics(unittest.TestCase):
    def test_average_ranks(self) -> None:
        cases = [([10.0, 30.0, 20.0], [1.0, 3.0, 2.0]), ([5.0, 5.0, 9.0], [1.5, 1.5, 3.0]), ([], [])]
        for values, want in cases:
            with self.subTest(values=values):
                self.assertEqual(ss.average_ranks(values), want)

    def test_spearman(self) -> None:
        cases = [
            ("perfect", [1.0, 2.0, 3.0], [10.0, 20.0, 30.0], 1.0),
            ("inverse", [1.0, 2.0, 3.0], [3.0, 2.0, 1.0], -1.0),
            ("monotone_nonlinear", [1.0, 2.0, 3.0, 4.0], [1.0, 4.0, 9.0, 100.0], 1.0),
            ("no_variance", [1.0, 2.0, 3.0], [7.0, 7.0, 7.0], None),
            ("too_short", [1.0], [1.0], None),
            ("length_mismatch", [1.0, 2.0], [1.0], None),
        ]
        for name, xs, ys, want in cases:
            with self.subTest(name):
                got = ss.spearman(xs, ys)
                self.assertIsNone(got) if want is None else self.assertAlmostEqual(got, want)

    def test_elo_is_zero_sum_and_replay_is_deterministic(self) -> None:
        rng = random.Random(7)
        ids = [f"p{i}" for i in range(8)]
        matches = [
            {"type": "match", "a": a, "b": b, "winner": rng.choice(["a", "b", "draw"])}
            for a, b in (rng.sample(ids, 2) for _ in range(200))
        ]
        events = [*[proposal(i) for i in ids], *matches]
        state = state_of(*events)
        self.assertAlmostEqual(sum(p["rating"] for p in state["proposals"].values()), ss.START_RATING * len(ids))
        self.assertEqual(sum(p["matches"] for p in state["proposals"].values()), 400)
        self.assertEqual(state, state_of(*events))

    def test_expected_score(self) -> None:
        self.assertAlmostEqual(ss.expected_score(1200, 1200), 0.5)
        self.assertAlmostEqual(ss.expected_score(1600, 1200) + ss.expected_score(1200, 1600), 1.0)
        self.assertGreater(ss.expected_score(1600, 1200), 0.9)


class TestViews(unittest.TestCase):
    def test_calibration(self) -> None:
        ids = [f"p{i}" for i in range(8)]
        ladder = [{"type": "match", "a": ids[i], "b": ids[j], "winner": "a"} for i in range(8) for j in range(i + 1, 8)]
        base = [*[proposal(i) for i in ids], *ladder]
        good = [e for i, pid in enumerate(ids) for e in executed(pid, "supported" if i < 4 else "refuted")]
        bad = [e for i, pid in enumerate(ids) for e in executed(pid, "refuted" if i < 4 else "supported")]
        flat = [e for pid in ids for e in executed(pid, "refuted")]
        rho_good, n = ss.calibration(state_of(*base, *good))
        self.assertEqual(n, 8)
        self.assertGreater(rho_good, 0.8)
        self.assertLess(ss.calibration(state_of(*base, *bad))[0], -0.8)
        self.assertEqual(ss.calibration(state_of(*base, *flat)), (None, 8))
        self.assertEqual(ss.calibration(state_of(*base, *good[:6])), (None, 3))

    def test_coverage_and_elites(self) -> None:
        state = state_of(
            proposal("p1"), proposal("p2"), proposal("p3", cell="layout/global"), proposal("p4", cell="algo/global"),
            *executed("p1", "refuted"), *frozen("p2"), *executed("p3", "inconclusive"),
        )
        explored, unexplored = ss.coverage(state)
        self.assertEqual(explored, ["algo/local", "layout/global"])
        self.assertEqual(unexplored, ["algo/global", "layout/local"])
        elites = ss.elites(state)
        self.assertEqual({c: e["id"] for c, e in elites.items()}, {"algo/local": "p2", "layout/global": "p3"})
        self.assertEqual(ss.coverage(state_of(proposal("p1"))), ([], ss.cells_of(CONFIG)))
        self.assertEqual(ss.elites(state_of(proposal("p1"))), {})

    def test_stagnation(self) -> None:
        rounds = [{"type": "round"}] * 3
        self.assertEqual(ss.stagnant_islands(state_of(*rounds)), ["A", "B"])
        self.assertEqual(ss.stagnant_islands(state_of(*rounds[:2])), [])
        progressed = state_of(proposal("p1"), *rounds[:2], *frozen("p1"), rounds[0])
        self.assertEqual(ss.stagnant_islands(progressed), ["B"])
        reset = state_of(*rounds, {"type": "reset", "island": "B", "lens": "new"})
        self.assertEqual(ss.stagnant_islands(reset), ["A"])

    def test_saturation(self) -> None:
        r = {"type": "round"}
        cases = [
            ("too_early", [r], False),
            ("idle_two_rounds", [r, r], True),
            ("new_cell_this_round", [proposal("p1"), r, r, *executed("p1", "refuted")], False),
            ("old_cell_only", [proposal("p1"), r, *executed("p1", "refuted"), r, r], True),
            ("recent_freeze_in_old_cell", [proposal("p1"), proposal("p2"), r, *executed("p1", "refuted"), r, r, *frozen("p2")], False),
        ]
        for name, events, want in cases:
            with self.subTest(name):
                self.assertEqual(ss.saturated(state_of(*events)), want)

    def test_suggest_pairs(self) -> None:
        events = [proposal("p1"), proposal("p2", cell="layout/local"), proposal("p3"), proposal("q1", island="B")]
        state = state_of(*events)
        self.assertEqual(ss.suggest_pairs(state, "A", 1), [("p1", "p3")])  # same cell beats nearer id
        everything = ss.suggest_pairs(state, "A", 10)
        self.assertEqual({frozenset(p) for p in everything}, {frozenset(("p1", "p2")), frozenset(("p1", "p3")), frozenset(("p2", "p3"))})
        played = state_of(*events, {"type": "match", "a": "p1", "b": "p3", "winner": "a"})
        self.assertNotIn(frozenset(("p1", "p3")), {frozenset(p) for p in ss.suggest_pairs(played, "A", 10)})
        self.assertEqual(ss.suggest_pairs(played, "A", 1), [("p2", "p1")])  # least compared goes first
        self.assertEqual(ss.suggest_pairs(state, "B", 5), [])
        self.assertEqual(ss.suggest_pairs(state, "A", 0), [])
        with self.assertRaises(ss.SwarmError):
            ss.suggest_pairs(state, "Z", 1)

    def test_suggest_selection(self) -> None:
        state = state_of(
            proposal("p1"), proposal("p2"), proposal("p3", cell="layout/global"), proposal("p4", cell="layout/global"),
            proposal("p5", cell="algo/global"), proposal("done"),
            {"type": "match", "a": "p1", "b": "p2", "winner": "a"},
            {"type": "match", "a": "p4", "b": "p3", "winner": "a"},
            *executed("done", "refuted"),
        )
        self.assertEqual(ss.suggest_selection(state, "A", 1, 2), {"exploit": ["p1"], "explore": ["p5", "p4"]})
        self.assertEqual(ss.suggest_selection(state, "A", 2, 1), {"exploit": ["p1", "p4"], "explore": ["p5"]})
        self.assertEqual(ss.suggest_selection(state, "A", 0, 0), {"exploit": [], "explore": []})
        self.assertEqual(ss.suggest_selection(state, "B", 2, 2), {"exploit": [], "explore": []})
        for island, exploit, explore in [("Z", 1, 1), ("A", -1, 0), ("A", 0, -1)]:
            with self.subTest(island=island, exploit=exploit, explore=explore):
                with self.assertRaises(ss.SwarmError):
                    ss.suggest_selection(state, island, exploit, explore)

    def test_render_status(self) -> None:
        text = ss.render_status(state_of({"type": "round"}, proposal("p1"), proposal("p2"), *frozen("p1")), tail=3)
        for fragment in ["session: demo | round 1 | proposals 2", "frozen=1 proposed=1", "coverage: 1/4",
                         "elites: algo/local=p1(frozen)", "judge calibration: n/a (n=1", "saturated: no",
                         "A gen0 | lens: algorithmic | pool 1", "p1 [algo/local] idea p1 | evidence: run 4 | replication: rep.md"]:
            with self.subTest(fragment):
                self.assertIn(fragment, text)
        empty = ss.render_status(state_of(), tail=0)
        self.assertIn("status: none", empty)
        self.assertIn("top: empty", empty)


class TestCli(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "research-swarm"

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ss.main(["--dir", str(self.dir), *argv])
        return code, out.getvalue(), err.getvalue()

    def write(self, name: str, payload: Any) -> str:
        path = Path(self.tmp.name) / name
        path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
        return str(path)

    def init(self) -> None:
        config = {k: v for k, v in CONFIG.items() if k != "type"}
        self.assertEqual(self.run_cli("init", "--config", json.dumps(config))[0], 0)

    def log_lines(self) -> list[dict[str, Any]]:
        return ss.parse_log((self.dir / ss.LOG_NAME).read_text(encoding="utf-8"))

    def test_full_session(self) -> None:
        self.init()
        self.assertEqual(self.run_cli("round")[0], 0)
        rows = [{k: v for k, v in proposal(p).items() if k != "type"} for p in ("p1", "p2", "p3")]
        self.assertEqual(self.run_cli("propose", "--file", self.write("pool.json", rows))[0], 0)
        code, out, _ = self.run_cli("pairs", "--island", "A", "--count", "2")
        self.assertEqual((code, len(json.loads(out))), (0, 2))
        matches = self.write("m.json", [{"a": "p1", "b": "p2", "winner": "a"}])
        self.assertEqual(self.run_cli("match", "--file", matches, "--result", "p1:p3:draw")[0], 0)
        code, out, _ = self.run_cli("select", "--island", "A", "--exploit", "1", "--explore", "1")
        self.assertEqual(json.loads(out), {"exploit": ["p1"], "explore": ["p3"]})  # p3 drew the leader, p2 lost to it
        self.assertEqual(self.run_cli("advance", "--id", "p1", "--id", "p3", "--to", "selected")[0], 0)
        self.assertEqual(self.run_cli("advance", "--id", "p1", "--to", "supported", "--score", "2.5", "--evidence", "r1")[0], 0)
        self.assertEqual(self.run_cli("reset", "--island", "B", "--lens", "caching")[0], 0)
        self.assertEqual(self.run_cli("extend", "--axis", "scope", "--value", "cross-module")[0], 0)
        code, out, _ = self.run_cli("status", "--tail", "2")
        self.assertEqual(code, 0)
        self.assertIn("selected=1", out)
        self.assertIn("B gen1 | lens: caching", out)
        self.assertIn("coverage: 1/6", out)
        self.assertTrue(all("ts" in e for e in self.log_lines()))

    def test_file_config(self) -> None:
        path = self.write("c.json", {k: v for k, v in CONFIG.items() if k != "type"})
        self.assertEqual(self.run_cli("init", "--file", path)[0], 0)
        self.assertEqual(self.log_lines()[0]["type"], "config")

    def test_failures_exit_one_and_write_nothing(self) -> None:
        self.assertEqual(self.run_cli("status")[0], 1)
        self.assertFalse((self.dir / ss.LOG_NAME).exists())
        self.init()
        good = {k: v for k, v in proposal("p1").items() if k != "type"}
        cases = [
            ("init_twice", ["init", "--config", "{}"], "already initialized"),
            ("init_both_sources", ["init", "--config", "{}", "--file", "x"], "exactly one"),
            ("init_no_source", ["init"], "exactly one"),
            ("init_not_object", ["init", "--config", "[1]"], "must be a JSON object"),
            ("init_bad_json", ["init", "--config", "{nope"], "cannot read config"),
            ("propose_missing_file", ["propose", "--file", "/nonexistent/p.json"], "cannot read proposals"),
            ("propose_not_list", ["propose", "--file", self.write("o.json", {"id": "p1"})], "non-empty JSON list"),
            ("propose_batch_is_atomic", ["propose", "--file", self.write("b.json", [good, {**good, "id": "p2", "cell": "nope"}])], "unknown cell"),
            ("match_bad_spec", ["match", "--result", "p1:p2"], "expected a:b:winner"),
            ("match_none", ["match"], "no matches given"),
            ("match_file_not_list", ["match", "--file", self.write("mm.json", {"a": 1})], "JSON list of objects"),
            ("advance_unknown", ["advance", "--id", "zz", "--to", "selected"], "unknown proposal"),
            ("extend_unknown_axis", ["extend", "--axis", "nope", "--value", "x"], "unknown axis"),
            ("reset_unknown", ["reset", "--island", "Z", "--lens", "x"], "unknown island"),
            ("pairs_unknown", ["pairs", "--island", "Z"], "unknown island"),
            ("select_negative", ["select", "--island", "A", "--exploit", "-1"], "non-negative"),
        ]
        for name, argv, fragment in cases:
            with self.subTest(name):
                code, _, err = self.run_cli(*argv)
                self.assertEqual(code, 1)
                self.assertIn(fragment, err)
                self.assertEqual(len(self.log_lines()), 1)

    def test_corrupt_log(self) -> None:
        self.dir.mkdir(parents=True)
        (self.dir / ss.LOG_NAME).write_text("{not json\n", encoding="utf-8")
        code, _, err = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("corrupt swarm.jsonl", err)


if __name__ == "__main__":
    unittest.main()
