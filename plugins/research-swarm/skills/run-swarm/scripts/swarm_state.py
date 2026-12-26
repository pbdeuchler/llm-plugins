#!/usr/bin/env python3
"""Deterministic bookkeeping for a research-swarm session.

`swarm.jsonl` is an append-only event log. Every command validates one batch of
events against the replayed state and appends it; every view (`status`, `pairs`,
`select`) is a pure function of the replayed log. Covers the proposal lifecycle,
per-island Elo ratings, the coverage archive, judge calibration, and island
stagnation.

Pure Python 3 standard library; zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from itertools import product
from pathlib import Path
from typing import Any, Iterable

LOG_NAME = "swarm.jsonl"
START_RATING = 1200.0
DEFAULTS = {"eloK": 32.0, "stagnationRounds": 3, "saturationRounds": 2, "minCalibrationN": 8}

# Proposal lifecycle. `supported` is an executor's claim, `survived` has passed
# adversarial review, `frozen` has also been independently replicated.
TRANSITIONS: dict[str, frozenset[str]] = {
    "proposed": frozenset({"selected", "retired"}),
    "selected": frozenset({"supported", "refuted", "inconclusive"}),
    "supported": frozenset({"survived", "killed"}),
    "survived": frozenset({"frozen", "killed"}),
    "frozen": frozenset({"overturned"}),
}
EXECUTED = frozenset({"supported", "refuted", "inconclusive", "survived", "killed", "frozen", "overturned"})
OUTCOME_VALUE = {
    "refuted": 0.0, "killed": 0.0, "overturned": 0.0, "inconclusive": 0.5,
    "supported": 1.0, "survived": 1.0, "frozen": 1.0,
}
MATCH_SCORE = {"a": 1.0, "b": 0.0, "draw": 0.5}


class SwarmError(ValueError):
    """Domain error with lowercase composable message."""


def empty_state() -> dict[str, Any]:
    return {"config": None, "round": 0, "islands": {}, "proposals": {}, "played": frozenset()}


def cells_of(config: dict[str, Any]) -> list[str]:
    return ["/".join(combo) for combo in product(*config["axes"].values())]


def expected_score(rating_a: float, rating_b: float) -> float:
    return 1.0 / (1.0 + 10.0 ** ((rating_b - rating_a) / 400.0))


def average_ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Rank correlation; None when either side has no variance."""
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    rx, ry = average_ranks(xs), average_ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    var_x = sum((a - mx) ** 2 for a in rx)
    var_y = sum((b - my) ** 2 for b in ry)
    if var_x == 0 or var_y == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (var_x * var_y) ** 0.5


def peers(state: dict[str, Any], island: str) -> list[dict[str, Any]]:
    """Every proposal of an island's current generation, whatever its status."""
    generation = state["islands"][island]["generation"]
    return [p for p in state["proposals"].values() if p["island"] == island and p["generation"] == generation]


def pool(state: dict[str, Any], island: str) -> list[dict[str, Any]]:
    """Unexecuted candidates of an island's current generation, best rated first."""
    rows = [p for p in peers(state, island) if p["status"] == "proposed"]
    return sorted(rows, key=lambda p: (-p["rating"], p["id"]))


def require(condition: bool, message: str) -> None:
    if not condition:
        raise SwarmError(message)


def known_proposal(state: dict[str, Any], pid: Any) -> dict[str, Any]:
    require(isinstance(pid, str) and pid in state["proposals"], f"unknown proposal '{pid}'")
    return state["proposals"][pid]


def apply_event(state: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
    """Pure transition: validate one event and return the next state."""
    kind = event.get("type")
    if kind == "config":
        require(state["config"] is None, "session already initialized")
        islands, axes = event.get("islands") or [], event.get("axes") or {}
        require(
            isinstance(islands, list) and bool(islands)
            and all(isinstance(i, dict) and i.get("id") and i.get("lens") for i in islands),
            "config needs at least one island, each with 'id' and 'lens'",
        )
        require(
            isinstance(axes, dict) and bool(axes) and all(isinstance(v, list) and v for v in axes.values()),
            "config needs at least one axis with values",
        )
        require(len({i["id"] for i in islands}) == len(islands), "island ids must be unique")
        return {
            **state,
            "config": {**DEFAULTS, **event},
            "islands": {i["id"]: {"lens": i["lens"], "generation": 0, "since": 0} for i in islands},
        }
    require(state["config"] is not None, "session not initialized: run 'init' first")
    config = state["config"]

    if kind == "round":
        return {**state, "round": state["round"] + 1}

    if kind == "extend":
        axis, value = event.get("axis"), event.get("value")
        require(axis in config["axes"], f"unknown axis '{axis}'")
        require(isinstance(value, str) and bool(value) and "/" not in value, "axis value must be a non-empty string without '/'")
        require(value not in config["axes"][axis], f"axis '{axis}' already has value '{value}'")
        return {**state, "config": {**config, "axes": {**config["axes"], axis: [*config["axes"][axis], value]}}}

    if kind == "proposal":
        pid = event.get("id")
        require(isinstance(pid, str) and bool(pid) and bool(event.get("title")), "proposal needs 'id' and 'title'")
        require(pid not in state["proposals"], f"duplicate proposal id '{pid}'")
        require(event.get("island") in state["islands"], f"unknown island '{event.get('island')}'")
        require(event.get("cell") in cells_of(config), f"unknown cell '{event.get('cell')}'")
        require(bool(event.get("falsifier")), f"proposal '{pid}' has no falsifier")
        proposal = {
            **{k: v for k, v in event.items() if k != "type"},
            "generation": state["islands"][event["island"]]["generation"],
            "round": state["round"], "status": "proposed", "rating": START_RATING, "matches": 0,
        }
        return {**state, "proposals": {**state["proposals"], pid: proposal}}

    if kind == "match":
        a, b = known_proposal(state, event.get("a")), known_proposal(state, event.get("b"))
        require(a["id"] != b["id"], "a proposal cannot be matched against itself")
        require(event.get("winner") in MATCH_SCORE, "winner must be one of a, b, draw")
        require(
            (a["island"], a["generation"]) == (b["island"], b["generation"]),
            f"'{a['id']}' and '{b['id']}' are in different islands or generations",
        )
        delta = config["eloK"] * (MATCH_SCORE[event["winner"]] - expected_score(a["rating"], b["rating"]))
        updated = {
            a["id"]: {**a, "rating": a["rating"] + delta, "matches": a["matches"] + 1},
            b["id"]: {**b, "rating": b["rating"] - delta, "matches": b["matches"] + 1},
        }
        return {
            **state,
            "proposals": {**state["proposals"], **updated},
            "played": state["played"] | {frozenset((a["id"], b["id"]))},
        }

    if kind == "advance":
        proposal, target = known_proposal(state, event.get("id")), event.get("to")
        require(
            target in TRANSITIONS.get(proposal["status"], frozenset()),
            f"cannot advance '{proposal['id']}' from {proposal['status']} to {target}",
        )
        extra = {k: event[k] for k in ("score", "evidence", "note") if event.get(k) is not None}
        if target == "selected":
            rivals = peers(state, proposal["island"])
            require(proposal in rivals, f"'{proposal['id']}' belongs to a retired island generation")
            below = sum(1 for p in rivals if p["rating"] < proposal["rating"])
            extra = {**extra, "percentile": below / (len(rivals) - 1) if len(rivals) > 1 else 0.5}
        if proposal["status"] == "selected":
            extra = {**extra, "executedRound": state["round"]}
        if target == "frozen":
            require(bool(event.get("evidence")), "freezing needs --evidence pointing at the replication")
            kept = {k: v for k, v in extra.items() if k != "evidence"}  # keep the executor's evidence
            extra = {**kept, "replication": event["evidence"], "frozenRound": state["round"]}
        return {**state, "proposals": {**state["proposals"], proposal["id"]: {**proposal, **extra, "status": target}}}

    if kind == "reset":
        island = event.get("island")
        require(island in state["islands"], f"unknown island '{island}'")
        require(bool(event.get("lens")), "reset needs a new lens")
        previous = state["islands"][island]
        return {
            **state,
            "islands": {
                **state["islands"],
                island: {"lens": event["lens"], "generation": previous["generation"] + 1, "since": state["round"]},
            },
        }

    raise SwarmError(f"unknown event type '{kind}'")


def replay(events: Iterable[dict[str, Any]], state: dict[str, Any] | None = None) -> dict[str, Any]:
    current = state if state is not None else empty_state()
    for event in events:
        current = apply_event(current, event)
    return current


def parse_log(text: str) -> list[dict[str, Any]]:
    try:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    except json.JSONDecodeError as exc:
        raise SwarmError(f"corrupt {LOG_NAME}: {exc}") from exc


def calibration(state: dict[str, Any]) -> tuple[float | None, int]:
    """Spearman between a proposal's pool percentile when selected and how it turned out."""
    rows = [p for p in state["proposals"].values() if p["status"] in EXECUTED and "percentile" in p]
    if len(rows) < state["config"]["minCalibrationN"]:
        return None, len(rows)
    return spearman([p["percentile"] for p in rows], [OUTCOME_VALUE[p["status"]] for p in rows]), len(rows)


def coverage(state: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(explored cells, unexplored cells) across every island and generation."""
    explored = {p["cell"] for p in state["proposals"].values() if p["status"] in EXECUTED}
    cells = cells_of(state["config"])
    return [c for c in cells if c in explored], [c for c in cells if c not in explored]


def elites(state: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Best executed proposal per cell: furthest along the lifecycle, then best rated."""
    best: dict[str, dict[str, Any]] = {}
    for p in state["proposals"].values():
        rank = (OUTCOME_VALUE.get(p["status"], -1.0), p["status"] == "frozen", p["rating"])
        held = best.get(p["cell"])
        if p["status"] in EXECUTED and (held is None or rank > held["rank"]):
            best = {**best, p["cell"]: {"id": p["id"], "status": p["status"], "rank": rank}}
    return best


def island_last_progress(state: dict[str, Any], island: str) -> int:
    info = state["islands"][island]
    return max([info["since"], *[p["frozenRound"] for p in peers(state, island) if p["status"] == "frozen"]])


def stagnant_islands(state: dict[str, Any]) -> list[str]:
    limit = state["config"]["stagnationRounds"]
    return [i for i in state["islands"] if state["round"] - island_last_progress(state, i) >= limit]


def saturated(state: dict[str, Any]) -> bool:
    """No newly explored cell and nothing frozen for `saturationRounds` rounds."""
    window = state["config"]["saturationRounds"]
    if state["round"] < window:
        return False
    cutoff = state["round"] - window
    first_explored: dict[str, int] = {}
    for p in state["proposals"].values():
        if p["status"] in EXECUTED:
            first_explored[p["cell"]] = min(first_explored.get(p["cell"], p["executedRound"]), p["executedRound"])
    recent_cell = any(r > cutoff for r in first_explored.values())
    recent_freeze = any(p.get("frozenRound", -1) > cutoff for p in state["proposals"].values())
    return not recent_cell and not recent_freeze


def suggest_pairs(state: dict[str, Any], island: str, count: int) -> list[tuple[str, str]]:
    """Least-compared candidates first, each against its nearest unplayed neighbour
    (same cell preferred, then closest rating)."""
    require(island in state["islands"], f"unknown island '{island}'")
    candidates = pool(state, island)
    pairs: list[tuple[str, str]] = []
    taken: frozenset[frozenset[str]] = state["played"]
    progressed = True
    while progressed and len(pairs) < count:
        progressed = False
        for a in sorted(candidates, key=lambda p: (p["matches"], p["id"])):
            opponents = [b for b in candidates if b["id"] != a["id"] and frozenset((a["id"], b["id"])) not in taken]
            if len(pairs) >= count or not opponents:
                continue
            b = min(opponents, key=lambda o: (o["cell"] != a["cell"], abs(o["rating"] - a["rating"]), o["id"]))
            pairs = [*pairs, (a["id"], b["id"])]
            taken = taken | {frozenset((a["id"], b["id"]))}
            progressed = True
    return pairs


def suggest_selection(state: dict[str, Any], island: str, exploit: int, explore: int) -> dict[str, list[str]]:
    """Portfolio: the `exploit` best rated, plus the best candidate from each of
    up to `explore` cells that nothing has explored yet."""
    require(island in state["islands"], f"unknown island '{island}'")
    require(exploit >= 0 and explore >= 0, "exploit and explore must be non-negative")
    candidates = pool(state, island)
    top = [p["id"] for p in candidates[:exploit]]
    _, unexplored = coverage(state)
    wild: list[str] = []
    for cell in unexplored:
        if len(wild) >= explore:
            break
        pick = next((p["id"] for p in candidates if p["cell"] == cell and p["id"] not in top), None)
        if pick is not None:
            wild = [*wild, pick]
    return {"exploit": top, "explore": wild}


def render_status(state: dict[str, Any], tail: int) -> str:
    config = state["config"]
    explored, unexplored = coverage(state)
    rho, n = calibration(state)
    calib = f"rho={rho:.2f} n={n}" if rho is not None else f"n/a (n={n}, need {config['minCalibrationN']} with spread)"
    counts: dict[str, int] = {}
    for p in state["proposals"].values():
        counts[p["status"]] = counts.get(p["status"], 0) + 1
    lines = [
        f"session: {config.get('name', '')} | round {state['round']} | proposals {len(state['proposals'])}",
        "status: " + (" ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"),
        f"coverage: {len(explored)}/{len(explored) + len(unexplored)} cells explored",
        "elites: " + (", ".join(f"{c}={e['id']}({e['status']})" for c, e in sorted(elites(state).items())) or "none"),
        "unexplored: " + (", ".join(unexplored) or "none"),
        f"judge calibration: {calib}",
        f"saturated: {'yes' if saturated(state) else 'no'}",
        "stagnant islands: " + (", ".join(stagnant_islands(state)) or "none"),
        "islands:",
    ]
    for island, info in state["islands"].items():
        candidates = pool(state, island)
        lead = ", ".join(f"{p['id']}({p['rating']:.0f})" for p in candidates[:3]) or "empty"
        lines.append(
            f"  {island} gen{info['generation']} | lens: {info['lens']} | pool {len(candidates)} | "
            f"last progress round {island_last_progress(state, island)} | top: {lead}"
        )
    frozen = [p for p in state["proposals"].values() if p["status"] == "frozen"]
    lines.append(f"frozen ({len(frozen)}):")
    lines.extend(
        f"  {p['id']} [{p['cell']}] {p['title']} | evidence: {p.get('evidence', '')} | replication: {p['replication']}"
        for p in frozen
    )
    recent = [p for p in state["proposals"].values() if p["status"] in EXECUTED][-tail:] if tail > 0 else []
    lines.append(f"recent executed ({len(recent)}):")
    lines.extend(
        f"  {p['id']} {p['status']} [{p['cell']}] {p['title']}" + (f" | {p['note']}" if p.get("note") else "")
        for p in recent
    )
    return "\n".join(lines)


def load_json_arg(raw: str | None, path: str | None, what: str) -> Any:
    require(bool(raw) != bool(path), f"provide exactly one of inline {what} or --file")
    try:
        return json.loads(raw if raw else Path(path).read_text(encoding="utf-8"))  # type: ignore[arg-type]
    except (OSError, json.JSONDecodeError) as exc:
        raise SwarmError(f"cannot read {what}: {exc}") from exc


def parse_match(spec: str) -> dict[str, Any]:
    parts = spec.split(":")
    require(len(parts) == 3, f"invalid match '{spec}': expected a:b:winner")
    return {"type": "match", "a": parts[0], "b": parts[1], "winner": parts[2]}


def build_events(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Translate a mutating CLI command into the events it appends."""
    if args.command == "init":
        config = load_json_arg(args.config, args.file, "config")
        require(isinstance(config, dict), "config must be a JSON object")
        return [{**config, "type": "config"}]
    if args.command == "round":
        return [{"type": "round"}]
    if args.command == "extend":
        return [{"type": "extend", "axis": args.axis, "value": args.value}]
    if args.command == "propose":
        rows = load_json_arg(None, args.file, "proposals")
        require(
            isinstance(rows, list) and bool(rows) and all(isinstance(r, dict) for r in rows),
            "proposals file must be a non-empty JSON list of objects",
        )
        return [{**row, "type": "proposal"} for row in rows]
    if args.command == "match":
        from_file = load_json_arg(None, args.file, "matches") if args.file else []
        require(
            isinstance(from_file, list) and all(isinstance(m, dict) for m in from_file),
            "matches file must be a JSON list of objects",
        )
        events = [*[{**m, "type": "match"} for m in from_file], *[parse_match(s) for s in args.result]]
        require(bool(events), "no matches given")
        return events
    if args.command == "advance":
        payload = {"score": args.score, "evidence": args.evidence, "note": args.note}
        return [{"type": "advance", "id": pid, "to": args.to, **payload} for pid in args.id]
    if args.command == "reset":
        return [{"type": "reset", "island": args.island, "lens": args.lens}]
    raise SwarmError(f"unknown command '{args.command}'")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", default="research-swarm", help="Session directory holding swarm.jsonl.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Start a session from a config JSON object.")
    p_init.add_argument("--config", help="Inline JSON config.")
    p_init.add_argument("--file", help="Path to a JSON config file.")

    sub.add_parser("round", help="Open the next round.")

    p_ext = sub.add_parser("extend", help="Add a value to a coverage axis.")
    p_ext.add_argument("--axis", required=True)
    p_ext.add_argument("--value", required=True)

    p_prop = sub.add_parser("propose", help="Add proposals from a JSON list file.")
    p_prop.add_argument("--file", required=True)

    p_match = sub.add_parser("match", help="Record pairwise judgments and update Elo.")
    p_match.add_argument("--file", help="JSON list of {a, b, winner}.")
    p_match.add_argument("--result", action="append", default=[], help="a:b:winner (winner is a, b or draw).")

    p_adv = sub.add_parser("advance", help="Move proposals along the lifecycle.")
    p_adv.add_argument("--id", action="append", required=True)
    p_adv.add_argument("--to", required=True)
    p_adv.add_argument("--score", type=float)
    p_adv.add_argument("--evidence")
    p_adv.add_argument("--note")

    p_reset = sub.add_parser("reset", help="Restart a stagnant island under a new lens.")
    p_reset.add_argument("--island", required=True)
    p_reset.add_argument("--lens", required=True)

    p_pairs = sub.add_parser("pairs", help="Suggest matchups for an island's pool.")
    p_pairs.add_argument("--island", required=True)
    p_pairs.add_argument("--count", type=int, default=12)

    p_sel = sub.add_parser("select", help="Suggest a portfolio to execute.")
    p_sel.add_argument("--island", required=True)
    p_sel.add_argument("--exploit", type=int, default=2)
    p_sel.add_argument("--explore", type=int, default=1)

    p_stat = sub.add_parser("status", help="Print compact session state.")
    p_stat.add_argument("--tail", type=int, default=6)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    log_path = Path(args.dir) / LOG_NAME
    try:
        events = parse_log(log_path.read_text(encoding="utf-8")) if log_path.is_file() else []
        state = replay(events)
        if args.command in ("pairs", "select", "status"):
            require(state["config"] is not None, "session not initialized: run 'init' first")
            if args.command == "pairs":
                print(json.dumps([{"a": a, "b": b} for a, b in suggest_pairs(state, args.island, args.count)]))
            elif args.command == "select":
                print(json.dumps(suggest_selection(state, args.island, args.exploit, args.explore)))
            else:
                print(render_status(state, args.tail))
            return 0
        stamp = int(time.time() * 1000)
        new_events = [{**e, "ts": stamp} for e in build_events(args)]
        replay(new_events, state)  # validate the whole batch before writing any of it
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write("".join(json.dumps(e, separators=(",", ":")) + "\n" for e in new_events))
        print(f"recorded {len(new_events)} {args.command} event(s)")
        return 0
    except SwarmError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
