#!/usr/bin/env python3
"""Deterministic metric parsing, gate validation, Pareto frontier evaluation,
MAD confidence scoring, JSONL persistence, and safe git state management for
autoresearch sessions.

Pure Python 3 standard library; zero third-party dependencies.
"""

from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any

METRIC_LINE_RE = re.compile(r"^METRIC\s+([A-Za-z0-9_.µ-]+)=(\S+)\s*$")
METRIC_NAME_RE = re.compile(r"^[A-Za-z0-9_.µ-]+$")

PROTECTED_SESSION_FILES: tuple[str, ...] = (
    "autoresearch.jsonl",
    "autoresearch.md",
    "autoresearch.ideas.md",
    "autoresearch.sh",
    "autoresearch.checks.sh",
    "autoresearch.config.json",
    "autoresearch.frontier.json",
)

SCRATCH_FILES: tuple[str, ...] = (
    ".autoresearch.run.log",
    ".autoresearch.bench.json",
)

VALID_DIRECTIONS = {"lower", "higher"}
DIRECTION_ALIASES = {
    "lower": "lower",
    "min": "lower",
    "minimize": "lower",
    "higher": "higher",
    "max": "higher",
    "maximize": "higher",
}


class AutoresearchError(ValueError):
    """Domain error with lowercase composable message."""


@dataclass(frozen=True)
class ObjectiveSpec:
    name: str
    direction: str
    unit: str = ""
    epsilon: float = 0.0

    @staticmethod
    def parse(
        name: str,
        direction: str,
        unit: str | None = None,
        epsilon: float = 0.0,
    ) -> ObjectiveSpec:
        clean_name = name.strip()
        if not clean_name or not METRIC_NAME_RE.match(clean_name):
            raise AutoresearchError(
                f"invalid objective name '{name}': expected [A-Za-z0-9_.µ-]+"
            )
        canon_dir = DIRECTION_ALIASES.get(direction.strip().lower())
        if canon_dir not in VALID_DIRECTIONS:
            raise AutoresearchError(
                f"invalid direction '{direction}' for objective '{clean_name}': "
                "expected 'lower' or 'higher'"
            )
        if not math.isfinite(epsilon) or epsilon < 0.0:
            raise AutoresearchError(
                f"invalid epsilon {epsilon} for objective '{clean_name}': "
                "expected finite number >= 0"
            )
        resolved_unit = infer_unit(clean_name) if unit is None else unit.strip()
        return ObjectiveSpec(
            name=clean_name,
            direction=canon_dir,
            unit=resolved_unit,
            epsilon=float(epsilon),
        )

    def improvement(self, candidate: float, reference: float) -> float:
        """Return signed improvement of candidate over reference (> 0 is better)."""
        if self.direction == "lower":
            return reference - candidate
        return candidate - reference

    def is_better(self, a: float, b: float) -> bool:
        return self.improvement(a, b) > 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "unit": self.unit,
            "direction": self.direction,
            "epsilon": self.epsilon,
        }


@dataclass(frozen=True)
class MetricGate:
    metric: str
    min_val: float | None = None
    max_val: float | None = None

    @staticmethod
    def parse(
        metric: str,
        min_val: float | None = None,
        max_val: float | None = None,
    ) -> MetricGate:
        clean = metric.strip()
        if not clean or not METRIC_NAME_RE.match(clean):
            raise AutoresearchError(
                f"invalid gate metric name '{metric}': expected [A-Za-z0-9_.µ-]+"
            )
        if min_val is None and max_val is None:
            raise AutoresearchError(
                f"invalid gate for '{clean}': at least one of min or max is required"
            )
        if min_val is not None and not math.isfinite(min_val):
            raise AutoresearchError(f"invalid min bound for '{clean}': must be finite")
        if max_val is not None and not math.isfinite(max_val):
            raise AutoresearchError(f"invalid max bound for '{clean}': must be finite")
        if min_val is not None and max_val is not None and min_val > max_val:
            raise AutoresearchError(
                f"invalid gate for '{clean}': min ({min_val}) exceeds max ({max_val})"
            )
        return MetricGate(
            metric=clean,
            min_val=float(min_val) if min_val is not None else None,
            max_val=float(max_val) if max_val is not None else None,
        )

    def check(self, metrics: dict[str, float]) -> str | None:
        """Return failure reason if gate is violated, else None."""
        if self.metric not in metrics:
            return f"gate failed: required metric '{self.metric}' missing from output"
        val = metrics[self.metric]
        if not math.isfinite(val):
            return f"gate failed: metric '{self.metric}' is not finite"
        if self.min_val is not None and val < self.min_val:
            return (
                f"gate failed: {self.metric}={format_num(val)} "
                f"is below min {format_num(self.min_val)}"
            )
        if self.max_val is not None and val > self.max_val:
            return (
                f"gate failed: {self.metric}={format_num(val)} "
                f"exceeds max {format_num(self.max_val)}"
            )
        return None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"metric": self.metric}
        if self.min_val is not None:
            out["min"] = self.min_val
        if self.max_val is not None:
            out["max"] = self.max_val
        return out


@dataclass(frozen=True)
class SessionConfig:
    name: str
    objectives: tuple[ObjectiveSpec, ...]
    gates: tuple[MetricGate, ...] = ()

    @staticmethod
    def create(
        name: str,
        objectives: list[ObjectiveSpec],
        gates: list[MetricGate] | None = None,
    ) -> SessionConfig:
        clean_name = name.strip() or "autoresearch"
        if not objectives:
            raise AutoresearchError("session config requires at least one objective")
        seen: set[str] = set()
        for obj in objectives:
            if obj.name in seen:
                raise AutoresearchError(f"duplicate objective '{obj.name}'")
            seen.add(obj.name)
        return SessionConfig(
            name=clean_name,
            objectives=tuple(objectives),
            gates=tuple(gates or ()),
        )

    @property
    def primary(self) -> ObjectiveSpec:
        return self.objectives[0]

    @property
    def objective_names(self) -> set[str]:
        return {o.name for o in self.objectives}

    def to_record(self) -> dict[str, Any]:
        lead = self.primary
        rec: dict[str, Any] = {
            "type": "config",
            "name": self.name,
            "metricName": lead.name,
            "metricUnit": lead.unit,
            "bestDirection": lead.direction,
            "objectives": [o.to_dict() for o in self.objectives],
        }
        if self.gates:
            rec["gates"] = [g.to_dict() for g in self.gates]
        return rec

    @staticmethod
    def from_record(raw: dict[str, Any]) -> SessionConfig:
        if raw.get("type") != "config":
            raise AutoresearchError("record is not a config header")
        name = str(raw.get("name") or "autoresearch")
        raw_objectives = raw.get("objectives")
        objectives: list[ObjectiveSpec] = []
        if isinstance(raw_objectives, list) and raw_objectives:
            for item in raw_objectives:
                if not isinstance(item, dict):
                    raise AutoresearchError("invalid objective entry in config header")
                objectives.append(
                    ObjectiveSpec.parse(
                        name=str(item.get("name", "")),
                        direction=str(item.get("direction", "")),
                        unit=item.get("unit"),
                        epsilon=float(item.get("epsilon", 0.0)),
                    )
                )
        else:
            metric_name = str(raw.get("metricName", ""))
            direction = str(raw.get("bestDirection", ""))
            unit = raw.get("metricUnit")
            epsilon = float(raw.get("epsilon", 0.0))
            objectives.append(
                ObjectiveSpec.parse(
                    name=metric_name,
                    direction=direction,
                    unit=str(unit) if unit is not None else None,
                    epsilon=epsilon,
                )
            )

        gates: list[MetricGate] = []
        for g in raw.get("gates") or []:
            if not isinstance(g, dict):
                raise AutoresearchError("invalid gate entry in config header")
            gates.append(
                MetricGate.parse(
                    metric=str(g.get("metric", "")),
                    min_val=float(g["min"]) if g.get("min") is not None else None,
                    max_val=float(g["max"]) if g.get("max") is not None else None,
                )
            )
        return SessionConfig.create(name=name, objectives=objectives, gates=gates)


@dataclass(frozen=True)
class FrontierEntry:
    run: int
    commit: str
    parent: str
    description: str
    metrics: dict[str, float]

    def objective_values(self, config: SessionConfig) -> dict[str, float]:
        return {o.name: self.metrics[o.name] for o in config.objectives}

    def to_dict(self, config: SessionConfig) -> dict[str, Any]:
        return {
            "run": self.run,
            "commit": self.commit,
            "parent": self.parent,
            "description": self.description,
            "objectives": self.objective_values(config),
            "metrics": dict(self.metrics),
        }


@dataclass(frozen=True)
class GateEvaluation:
    passed: bool
    status: str  # "ok", "crash", or "checks_failed"
    reason: str


@dataclass(frozen=True)
class ParetoDecision:
    accepted: bool
    frontier: tuple[FrontierEntry, ...]
    pruned: tuple[FrontierEntry, ...]
    dominated_by: FrontierEntry | None
    reason: str


@dataclass(frozen=True)
class SegmentState:
    segment: int
    config: SessionConfig
    records: tuple[dict[str, Any], ...]
    frontier: tuple[FrontierEntry, ...]
    baseline: dict[str, float] | None
    total_runs: int
    consecutive_non_keeps: int
    secondary_names: tuple[str, ...]


def format_num(val: float) -> str:
    """Format finite numbers concisely without noisy trailing float zeros."""
    if float(val).is_integer() and abs(val) < 1e15:
        return str(int(val))
    return f"{val:.6g}"


def infer_unit(metric_name: str) -> str:
    """Infer display unit from metric name suffix."""
    lower = metric_name.lower()
    if metric_name.endswith("µs") or lower.endswith("_us"):
        return "us"
    if lower.endswith("_ns"):
        return "ns"
    if lower.endswith("_ms"):
        return "ms"
    if lower.endswith("_s") or lower.endswith("_sec") or lower.endswith("_secs"):
        return "s"
    if lower.endswith("_kb"):
        return "kb"
    if lower.endswith("_mb"):
        return "mb"
    if lower.endswith("_gb"):
        return "gb"
    if lower.endswith("_pct") or lower.endswith("_percent"):
        return "%"
    if lower == "loc" or lower.endswith("_loc") or lower == "lines_of_code":
        return "loc"
    return ""


def parse_metrics(output: str) -> dict[str, float]:
    """Parse METRIC <name>=<value> lines. Last valid finite value per name wins."""
    parsed: dict[str, float] = {}
    for raw_line in output.splitlines():
        m = METRIC_LINE_RE.match(raw_line)
        if not m:
            continue
        name, raw_val = m.group(1), m.group(2)
        try:
            val = float(raw_val)
        except ValueError:
            continue
        if not math.isfinite(val):
            continue
        parsed[name] = val
    return parsed


def evaluate_gates(
    metrics: dict[str, float],
    config: SessionConfig,
    bench_timed_out: bool = False,
    checks_passed: bool = True,
    checks_timed_out: bool = False,
) -> GateEvaluation:
    """Evaluate Tier 1 execution, correctness, and metric guardrail gates."""
    if bench_timed_out:
        return GateEvaluation(
            passed=False,
            status="crash",
            reason="benchmark timed out before completing",
        )

    missing = [
        o.name
        for o in config.objectives
        if o.name not in metrics or not math.isfinite(metrics[o.name])
    ]
    if missing:
        joined = ", ".join(missing)
        return GateEvaluation(
            passed=False,
            status="crash",
            reason=f"benchmark output missing finite objective metric(s): {joined}",
        )

    if checks_timed_out:
        return GateEvaluation(
            passed=False,
            status="checks_failed",
            reason="autoresearch.checks.sh timed out",
        )

    if not checks_passed:
        return GateEvaluation(
            passed=False,
            status="checks_failed",
            reason="autoresearch.checks.sh exited non-zero",
        )

    for gate in config.gates:
        violation = gate.check(metrics)
        if violation is not None:
            return GateEvaluation(
                passed=False,
                status="checks_failed",
                reason=violation,
            )

    return GateEvaluation(passed=True, status="ok", reason="all gates passed")


def is_epsilon_covered(
    candidate_metrics: dict[str, float],
    incumbent: FrontierEntry,
    objectives: tuple[ObjectiveSpec, ...],
) -> bool:
    """Return True if incumbent covers candidate within additive epsilon.

    Incumbent covers candidate iff on EVERY objective i, candidate's improvement
    over incumbent is <= epsilon_i. This rejects regressions, exact ties, and
    within-epsilon measurement jitter.
    """
    for obj in objectives:
        imp = obj.improvement(candidate_metrics[obj.name], incumbent.metrics[obj.name])
        if imp > obj.epsilon:
            return False
    return True


def transitively_dominates(
    candidate_metrics: dict[str, float],
    incumbent: FrontierEntry,
    objectives: tuple[ObjectiveSpec, ...],
) -> bool:
    """Return True if candidate dominates incumbent without regression on any axis.

    Requires >= 0 improvement on all objectives (preserving monotonicity and
    preventing creeping drift) and > epsilon improvement on at least one.
    """
    strictly_better = False
    for obj in objectives:
        imp = obj.improvement(candidate_metrics[obj.name], incumbent.metrics[obj.name])
        if imp < 0.0:
            return False
        if imp > obj.epsilon:
            strictly_better = True
    return strictly_better


def evaluate_pareto(
    candidate: FrontierEntry,
    frontier: tuple[FrontierEntry, ...],
    objectives: tuple[ObjectiveSpec, ...],
) -> ParetoDecision:
    """Evaluate candidate against current Pareto frontier."""
    if not frontier:
        return ParetoDecision(
            accepted=True,
            frontier=(candidate,),
            pruned=(),
            dominated_by=None,
            reason="baseline seeded frontier",
        )

    for incumbent in frontier:
        if is_epsilon_covered(candidate.metrics, incumbent, objectives):
            ref = f"run #{incumbent.run}"
            if incumbent.commit:
                ref += f" ({incumbent.commit})"
            if len(objectives) == 1:
                obj = objectives[0]
                cand_v = candidate.metrics[obj.name]
                inc_v = incumbent.metrics[obj.name]
                imp = obj.improvement(cand_v, inc_v)
                if imp <= 0:
                    detail = (
                        f"{obj.name}={format_num(cand_v)} did not beat "
                        f"best {format_num(inc_v)} ({ref})"
                    )
                else:
                    detail = (
                        f"{obj.name} improved by {format_num(imp)} <= "
                        f"epsilon {format_num(obj.epsilon)} vs {ref}"
                    )
            else:
                detail = f"dominated within epsilon by {ref}"
            return ParetoDecision(
                accepted=False,
                frontier=frontier,
                pruned=(),
                dominated_by=incumbent,
                reason=detail,
            )

    pruned: list[FrontierEntry] = []
    surviving: list[FrontierEntry] = []
    for incumbent in frontier:
        if transitively_dominates(candidate.metrics, incumbent, objectives):
            pruned.append(incumbent)
        else:
            surviving.append(incumbent)

    new_frontier = tuple(surviving + [candidate])
    if len(objectives) == 1:
        obj = objectives[0]
        prev = frontier[0].metrics[obj.name]
        curr = candidate.metrics[obj.name]
        reason = f"improved {obj.name} from {format_num(prev)} to {format_num(curr)}"
    elif pruned:
        pruned_runs = ", ".join(f"#{p.run}" for p in pruned)
        reason = (
            f"accepted onto frontier (size {len(new_frontier)}; "
            f"pruned {len(pruned)}: {pruned_runs})"
        )
    else:
        reason = f"accepted onto frontier as non-dominated tradeoff (size {len(new_frontier)})"

    return ParetoDecision(
        accepted=True,
        frontier=new_frontier,
        pruned=tuple(pruned),
        dominated_by=None,
        reason=reason,
    )


def sorted_median(values: list[float]) -> float:
    s = sorted(values)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return s[mid]
    return 0.5 * (s[mid - 1] + s[mid])


def compute_mad(values: list[float]) -> float | None:
    """Compute Median Absolute Deviation for 3+ finite values, else None."""
    if len(values) < 3:
        return None
    med = sorted_median(values)
    deviations = [abs(v - med) for v in values]
    return sorted_median(deviations)


def compute_confidences(
    records: tuple[dict[str, Any], ...],
    config: SessionConfig,
) -> tuple[float | None, dict[str, float | None], dict[str, float | None]]:
    """Compute MAD-based confidence scores for all objectives in current segment.

    Returns (primary_confidence, per_objective_confidence, per_objective_mad).
    """
    if not records:
        empty = {o.name: None for o in config.objectives}
        return None, dict(empty), dict(empty)

    per_conf: dict[str, float | None] = {}
    per_mad: dict[str, float | None] = {}

    for idx, obj in enumerate(config.objectives):
        all_vals: list[float] = []
        kept_vals: list[float] = []
        baseline_val: float | None = None

        for rec in records:
            val = extract_record_metric(rec, obj.name, is_primary=(idx == 0))
            if val is None or not math.isfinite(val):
                continue
            status = rec.get("status")
            if status not in ("keep", "discard"):
                continue
            if baseline_val is None:
                baseline_val = val
            all_vals.append(val)
            if status == "keep":
                kept_vals.append(val)

        mad = compute_mad(all_vals)
        per_mad[obj.name] = round(mad, 6) if mad is not None else None

        if mad is None or mad == 0.0 or baseline_val is None or not kept_vals:
            per_conf[obj.name] = None
            continue

        best_kept = (
            min(kept_vals) if obj.direction == "lower" else max(kept_vals)
        )
        delta = obj.improvement(best_kept, baseline_val)
        if delta <= 0.0:
            per_conf[obj.name] = None
            continue

        per_conf[obj.name] = round(delta / mad, 2)

    return per_conf[config.primary.name], per_conf, per_mad


def extract_record_metric(
    record: dict[str, Any],
    metric_name: str,
    is_primary: bool = False,
) -> float | None:
    """Extract finite metric value from new or legacy JSONL experiment record."""
    metrics_map = record.get("metrics")
    if isinstance(metrics_map, dict) and metric_name in metrics_map:
        raw = metrics_map[metric_name]
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw):
            return float(raw)
    if is_primary:
        raw_top = record.get("metric")
        if (
            isinstance(raw_top, (int, float))
            and not isinstance(raw_top, bool)
            and math.isfinite(raw_top)
        ):
            # Legacy crash records wrote metric: 0; ignore non-valid statuses.
            if record.get("status") in ("keep", "discard"):
                return float(raw_top)
    return None


def reconstruct_state(jsonl_text: str) -> SegmentState:
    """Deterministically reconstruct current segment and Pareto frontier from JSONL."""
    config: SessionConfig | None = None
    segment = -1
    segment_records: list[dict[str, Any]] = []
    total_runs = 0

    for line_no, raw_line in enumerate(jsonl_text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise AutoresearchError(
                f"failed to parse autoresearch.jsonl at line {line_no}: {exc}"
            ) from exc
        if not isinstance(obj, dict):
            raise AutoresearchError(
                f"invalid JSONL entry at line {line_no}: expected JSON object"
            )
        if obj.get("type") == "config":
            config = SessionConfig.from_record(obj)
            segment += 1
            segment_records = []
            continue

        total_runs += 1
        segment_records.append(obj)

    if config is None:
        raise AutoresearchError(
            "no config header found in autoresearch.jsonl: run 'init' first"
        )

    frontier: tuple[FrontierEntry, ...] = ()
    baseline: dict[str, float] | None = None
    secondary_seen: list[str] = []
    secondary_set: set[str] = set()
    obj_names = config.objective_names

    for rec in segment_records:
        unified_metrics: dict[str, float] = {}
        raw_map = rec.get("metrics")
        if isinstance(raw_map, dict):
            for k, v in raw_map.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                    unified_metrics[str(k)] = float(v)
                    if k not in obj_names and k not in secondary_set:
                        secondary_set.add(k)
                        secondary_seen.append(k)

        lead_name = config.primary.name
        if lead_name not in unified_metrics:
            lead_val = extract_record_metric(rec, lead_name, is_primary=True)
            if lead_val is not None:
                unified_metrics[lead_name] = lead_val

        status = rec.get("status")
        has_all_objectives = all(o.name in unified_metrics for o in config.objectives)

        if baseline is None and status in ("keep", "discard") and has_all_objectives:
            baseline = {o.name: unified_metrics[o.name] for o in config.objectives}

        if status == "keep" and has_all_objectives:
            entry = FrontierEntry(
                run=int(rec.get("run", 0)),
                commit=str(rec.get("commit", "")),
                parent=str(rec.get("parent", "")),
                description=str(rec.get("description", "")),
                metrics=unified_metrics,
            )
            decision = evaluate_pareto(entry, frontier, config.objectives)
            if decision.accepted:
                frontier = decision.frontier
            else:
                # Preserve explicit historical keep if epsilon changed or tied.
                frontier = tuple(list(frontier) + [entry])

    consecutive_non_keeps = 0
    for rec in reversed(segment_records):
        if rec.get("status") == "keep":
            break
        consecutive_non_keeps += 1

    return SegmentState(
        segment=max(segment, 0),
        config=config,
        records=tuple(segment_records),
        frontier=frontier,
        baseline=baseline,
        total_runs=total_runs,
        consecutive_non_keeps=consecutive_non_keeps,
        secondary_names=tuple(secondary_seen),
    )


def parse_objective_arg(spec: str) -> ObjectiveSpec:
    """Parse '<name>:<direction>[:<unit>[:<epsilon>]]' CLI flag."""
    parts = spec.split(":")
    if len(parts) < 2 or len(parts) > 4:
        raise AutoresearchError(
            f"invalid objective spec '{spec}': "
            "expected '<name>:<lower|higher>[:<unit>[:<epsilon>]]'"
        )
    name = parts[0]
    direction = parts[1]
    unit = parts[2] if len(parts) >= 3 and parts[2] != "" else None
    epsilon = 0.0
    if len(parts) == 4 and parts[3] != "":
        try:
            epsilon = float(parts[3])
        except ValueError as exc:
            raise AutoresearchError(
                f"invalid epsilon '{parts[3]}' in objective '{spec}'"
            ) from exc
    return ObjectiveSpec.parse(name=name, direction=direction, unit=unit, epsilon=epsilon)


def parse_gate_arg(spec: str) -> MetricGate:
    """Parse '<metric>:min=<v>,max=<v>' CLI flag."""
    if ":" not in spec:
        raise AutoresearchError(
            f"invalid gate spec '{spec}': expected '<metric>:max=<val>' or '<metric>:min=<val>,max=<val>'"
        )
    metric, bounds_str = spec.split(":", 1)
    min_val: float | None = None
    max_val: float | None = None
    for part in bounds_str.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise AutoresearchError(
                f"invalid bound '{part}' in gate '{spec}': expected min=<val> or max=<val>"
            )
        key, raw_v = part.split("=", 1)
        key = key.strip().lower()
        try:
            num = float(raw_v.strip())
        except ValueError as exc:
            raise AutoresearchError(
                f"invalid numeric bound '{raw_v}' in gate '{spec}'"
            ) from exc
        if key == "min":
            min_val = num
        elif key == "max":
            max_val = num
        else:
            raise AutoresearchError(
                f"unknown gate bound key '{key}' in '{spec}': expected 'min' or 'max'"
            )
    return MetricGate.parse(metric=metric, min_val=min_val, max_val=max_val)


def parse_asi_arg(raw: str | None) -> tuple[dict[str, Any] | None, str]:
    """Normalize --asi input into (json_object_or_none, one_line_summary)."""
    if raw is None or not raw.strip():
        return None, ""
    stripped = raw.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict):
                summary = str(
                    parsed.get("summary")
                    or parsed.get("lesson")
                    or parsed.get("hypothesis")
                    or json.dumps(parsed, ensure_ascii=True)
                )
                return parsed, " ".join(summary.splitlines())
        except json.JSONDecodeError:
            pass
    one_line = " ".join(stripped.splitlines())
    return {"summary": one_line}, one_line


def write_frontier_file(work_dir: Path, state: SegmentState) -> None:
    payload = {
        "segment": state.segment,
        "name": state.config.name,
        "objectives": [o.to_dict() for o in state.config.objectives],
        "gates": [g.to_dict() for g in state.config.gates],
        "frontier": [f.to_dict(state.config) for f in state.frontier],
    }
    frontier_path = work_dir / "autoresearch.frontier.json"
    tmp_path = work_dir / ".autoresearch.frontier.tmp"
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(frontier_path)


def run_process_with_timeout(
    cmd: list[str],
    cwd: Path,
    timeout_secs: float,
) -> tuple[int, str, bool]:
    """Run subprocess in its own process group so timeouts kill child processes."""
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=timeout_secs)
        return proc.returncode, out, False
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        out, _ = proc.communicate()
        return -1, out or "", True


def git_run(
    cwd: Path,
    args: list[str],
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=check,
    )


def git_head_short(cwd: Path) -> str:
    res = git_run(cwd, ["rev-parse", "--short=7", "HEAD"], check=False)
    if res.returncode != 0:
        return ""
    return res.stdout.strip()


def anchor_keep_ref(cwd: Path, short_sha: str) -> None:
    """Pin kept commit under refs/autoresearch/keep/<sha> so git gc preserves
    non-linear Pareto frontier commits when HEAD moves to another branch point.
    """
    if not short_sha:
        return
    full = git_run(cwd, ["rev-parse", short_sha], check=False)
    if full.returncode == 0 and full.stdout.strip():
        git_run(
            cwd,
            ["update-ref", f"refs/autoresearch/keep/{short_sha}", full.stdout.strip()],
            check=False,
        )


def remove_scratch_files(work_dir: Path) -> None:
    for name in SCRATCH_FILES:
        p = work_dir / name
        if p.exists():
            p.unlink()


def reset_preserving_session_files(work_dir: Path, target_ref: str = "HEAD") -> None:
    """Reset git working tree + index to target_ref and remove untracked files
    while preserving protected autoresearch.* session files.

    Uses a temporary directory rather than `git stash` so missing optional files
    never abort the stash and existing user stashes are never popped.
    """
    remove_scratch_files(work_dir)
    with tempfile.TemporaryDirectory(prefix="autoresearch-preserve-") as tmp:
        tmp_dir = Path(tmp)
        saved: list[str] = []
        for fname in PROTECTED_SESSION_FILES:
            src = work_dir / fname
            if src.is_file():
                shutil.copy2(src, tmp_dir / fname)
                saved.append(fname)

        res = git_run(work_dir, ["reset", "--hard", target_ref], check=False)
        if res.returncode != 0:
            raise AutoresearchError(
                f"failed to reset git working tree to '{target_ref}': {res.stderr.strip()}"
            )
        git_run(work_dir, ["clean", "-fd"], check=False)

        for fname in saved:
            shutil.copy2(tmp_dir / fname, work_dir / fname)


def commit_kept_experiment(
    work_dir: Path,
    description: str,
    metrics: dict[str, float],
    config: SessionConfig,
) -> str:
    """Commit code changes on keep (if any) and anchor frontier ref."""
    remove_scratch_files(work_dir)

    # Back up session log/frontier files if already present so commit captures code changes
    # cleanly without staging partial scratch state.
    git_run(work_dir, ["add", "-A"], check=True)
    for transient in ("autoresearch.jsonl", "autoresearch.frontier.json"):
        in_head = git_run(
            work_dir, ["cat-file", "-e", f"HEAD:{transient}"], check=False
        )
        if in_head.returncode == 0:
            git_run(work_dir, ["reset", "-q", "HEAD", "--", transient], check=False)
        else:
            git_run(
                work_dir,
                ["rm", "--cached", "-q", "--ignore-unmatch", "--", transient],
                check=False,
            )

    diff_check = git_run(work_dir, ["diff", "--cached", "--quiet"], check=False)
    if diff_check.returncode != 0:
        trailer: dict[str, Any] = {"status": "keep"}
        for obj in config.objectives:
            if obj.name in metrics:
                trailer[obj.name] = metrics[obj.name]
        for k, v in metrics.items():
            if k not in trailer:
                trailer[k] = v
        msg = f"{description.strip()}\n\nResult: {json.dumps(trailer, separators=(',', ':'))}"
        git_run(work_dir, ["commit", "-m", msg], check=True)

    sha = git_head_short(work_dir)
    anchor_keep_ref(work_dir, sha)
    return sha


def cmd_init(args: argparse.Namespace) -> int:
    work_dir = Path(args.working_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    objectives = [parse_objective_arg(spec) for spec in args.objective]
    gates = [parse_gate_arg(spec) for spec in (args.gate or [])]
    config = SessionConfig.create(name=args.name, objectives=objectives, gates=gates)

    jsonl_path = work_dir / "autoresearch.jsonl"
    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(config.to_record(), separators=(",", ":")) + "\n")

    state = reconstruct_state(jsonl_path.read_text(encoding="utf-8"))
    write_frontier_file(work_dir, state)

    if len(config.objectives) > 4:
        print(
            f"warning: {len(config.objectives)} Pareto objectives configured; "
            "above 3-4 objectives selection pressure drops sharply. "
            "Consider converting secondary limits into --gate bounds.",
            file=sys.stderr,
        )

    obj_summary = ", ".join(
        f"{o.name} ({o.direction}, eps={format_num(o.epsilon)})"
        for o in config.objectives
    )
    print(f"initialized segment {state.segment}: {config.name} | objectives: {obj_summary}")
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    work_dir = Path(args.working_dir).resolve()
    jsonl_path = work_dir / "autoresearch.jsonl"
    if not jsonl_path.is_file():
        raise AutoresearchError("autoresearch.jsonl not found: run 'init' first")
    state = reconstruct_state(jsonl_path.read_text(encoding="utf-8"))

    bench_script = work_dir / "autoresearch.sh"
    if not bench_script.is_file():
        raise AutoresearchError(f"benchmark script not found: {bench_script}")

    start_ns = time.monotonic_ns()
    rc, output, timed_out = run_process_with_timeout(
        ["bash", str(bench_script)],
        cwd=work_dir,
        timeout_secs=float(args.timeout),
    )
    elapsed_s = round((time.monotonic_ns() - start_ns) / 1e9, 2)

    run_log = work_dir / ".autoresearch.run.log"
    run_log.write_text(output, encoding="utf-8")

    metrics = parse_metrics(output) if not timed_out else {}
    has_objectives = all(o.name in metrics for o in state.config.objectives)

    checks_script = work_dir / "autoresearch.checks.sh"
    checks_ran = False
    checks_passed = True
    checks_timed_out = False
    checks_output = ""

    if not timed_out and rc == 0 and has_objectives and checks_script.is_file():
        checks_ran = True
        c_rc, checks_output, checks_timed_out = run_process_with_timeout(
            ["bash", str(checks_script)],
            cwd=work_dir,
            timeout_secs=float(args.checks_timeout),
        )
        checks_passed = (not checks_timed_out) and (c_rc == 0)
        if checks_output:
            with run_log.open("a", encoding="utf-8") as fh:
                fh.write("\n--- autoresearch.checks.sh ---\n")
                fh.write(checks_output)

    # Non-zero exit from autoresearch.sh is treated as crash even if partial METRIC lines printed.
    if rc != 0 and not timed_out:
        metrics_for_gate: dict[str, float] = {}
    else:
        metrics_for_gate = metrics

    gate_eval = evaluate_gates(
        metrics=metrics_for_gate,
        config=state.config,
        bench_timed_out=timed_out,
        checks_passed=checks_passed,
        checks_timed_out=checks_timed_out,
    )

    bench_payload = {
        "exit_code": rc,
        "timed_out": timed_out,
        "elapsed_seconds": elapsed_s,
        "metrics": metrics if rc == 0 and not timed_out else {},
        "checks_ran": checks_ran,
        "checks_passed": checks_passed,
        "checks_timed_out": checks_timed_out,
        "gate_status": gate_eval.status,
        "gate_reason": gate_eval.reason,
    }
    (work_dir / ".autoresearch.bench.json").write_text(
        json.dumps(bench_payload, indent=2) + "\n",
        encoding="utf-8",
    )

    print(f"bench_exit: {rc} ({elapsed_s}s)")
    print(f"gate: {gate_eval.status} -- {gate_eval.reason}")
    if bench_payload["metrics"]:
        formatted = " ".join(
            f"{k}={format_num(v)}" for k, v in bench_payload["metrics"].items()
        )
        print(f"metrics: {formatted}")
    if not gate_eval.passed:
        tail_source = checks_output if (checks_ran and not checks_passed) else output
        tail_lines = tail_source.strip().splitlines()[-20:]
        if tail_lines:
            print("log_tail:")
            for line in tail_lines:
                print(f"  {line}")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    work_dir = Path(args.working_dir).resolve()
    jsonl_path = work_dir / "autoresearch.jsonl"
    if not jsonl_path.is_file():
        raise AutoresearchError("autoresearch.jsonl not found: run 'init' first")

    state = reconstruct_state(jsonl_path.read_text(encoding="utf-8"))
    bench_json_path = work_dir / ".autoresearch.bench.json"

    if args.run_log is not None:
        log_text = Path(args.run_log).read_text(encoding="utf-8")
        metrics = parse_metrics(log_text)
        bench_timed_out = False
        checks_passed = args.checks_status != "fail"
        checks_timed_out = args.checks_status == "timeout"
    elif bench_json_path.is_file():
        bench_data = json.loads(bench_json_path.read_text(encoding="utf-8"))
        metrics = {
            str(k): float(v) for k, v in (bench_data.get("metrics") or {}).items()
        }
        bench_timed_out = bool(bench_data.get("timed_out", False))
        checks_passed = bool(bench_data.get("checks_passed", True))
        checks_timed_out = bool(bench_data.get("checks_timed_out", False))
    else:
        raise AutoresearchError(
            "no benchmark output found: run 'bench' first or pass --run-log"
        )

    run_num = state.total_runs + 1
    parent_sha = git_head_short(work_dir)
    description = " ".join(args.description.strip().splitlines()) or f"Run #{run_num}"
    asi_obj, asi_summary = parse_asi_arg(args.asi)

    gate_eval = evaluate_gates(
        metrics=metrics,
        config=state.config,
        bench_timed_out=bench_timed_out,
        checks_passed=checks_passed,
        checks_timed_out=checks_timed_out,
    )

    commit_sha = ""
    if not gate_eval.passed:
        status = gate_eval.status
        reason = gate_eval.reason
        new_frontier = state.frontier
    else:
        provisional = FrontierEntry(
            run=run_num,
            commit="",
            parent=parent_sha,
            description=description,
            metrics=metrics,
        )
        decision = evaluate_pareto(
            candidate=provisional,
            frontier=state.frontier,
            objectives=state.config.objectives,
        )
        reason = decision.reason
        if decision.accepted:
            status = "keep"
            if not args.no_git:
                commit_sha = commit_kept_experiment(
                    work_dir=work_dir,
                    description=description,
                    metrics=metrics,
                    config=state.config,
                )
            kept_entry = FrontierEntry(
                run=run_num,
                commit=commit_sha,
                parent=parent_sha,
                description=description,
                metrics=metrics,
            )
            new_frontier = evaluate_pareto(
                candidate=kept_entry,
                frontier=state.frontier,
                objectives=state.config.objectives,
            ).frontier
        else:
            status = "discard"
            new_frontier = state.frontier

    lead_name = state.config.primary.name
    raw_lead = metrics.get(lead_name)
    primary_val = (
        raw_lead if (raw_lead is not None and math.isfinite(raw_lead)) else None
    )

    provisional_record: dict[str, Any] = {
        "run": run_num,
        "commit": commit_sha,
        "parent": parent_sha,
        "metric": primary_val,
        "metrics": metrics,
        "status": status,
        "description": description,
        "timestamp": int(time.time() * 1000),
        "segment": state.segment,
        "confidence": None,
        "confidences": {},
        "asi": asi_obj,
    }

    updated_records = tuple(list(state.records) + [provisional_record])
    primary_conf, per_conf, _ = compute_confidences(updated_records, state.config)
    provisional_record["confidence"] = primary_conf
    provisional_record["confidences"] = per_conf

    with jsonl_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(provisional_record, separators=(",", ":")) + "\n")

    final_state = SegmentState(
        segment=state.segment,
        config=state.config,
        records=updated_records,
        frontier=new_frontier,
        baseline=state.baseline
        or (
            {o.name: metrics[o.name] for o in state.config.objectives}
            if status in ("keep", "discard")
            else None
        ),
        total_runs=run_num,
        consecutive_non_keeps=0 if status == "keep" else state.consecutive_non_keeps + 1,
        secondary_names=state.secondary_names,
    )
    write_frontier_file(work_dir, final_state)

    if status != "keep" and not args.no_git:
        reset_preserving_session_files(work_dir, target_ref="HEAD")
    else:
        remove_scratch_files(work_dir)

    obj_names = state.config.objective_names
    obj_kv = " ".join(
        f"{o.name}={format_num(metrics[o.name])}"
        for o in state.config.objectives
        if o.name in metrics
    )
    sec_kv = " ".join(
        f"{k}={format_num(v)}" for k, v in metrics.items() if k not in obj_names
    )

    print("```result")
    print(f"status: {status}")
    print(f"metric: {format_num(primary_val) if primary_val is not None else 'null'}")
    print(f"objectives: {obj_kv or 'none'}")
    print(f"confidence: {primary_conf if primary_conf is not None else 'null'}")
    print(f"frontier_size: {len(new_frontier)}")
    print(f"commit: {commit_sha}")
    print(f"parent: {parent_sha}")
    print(f"reason: {reason}")
    print(f"description: {description}")
    print(f"asi: {asi_summary}")
    print(f"secondary: {sec_kv}")
    print("```")
    return 0


def cmd_checkout(args: argparse.Namespace) -> int:
    work_dir = Path(args.working_dir).resolve()
    target = args.commit.strip()
    if not target:
        raise AutoresearchError("commit ref cannot be empty")
    verify = git_run(work_dir, ["rev-parse", "--verify", f"{target}^{{commit}}"], check=False)
    if verify.returncode != 0:
        raise AutoresearchError(f"unknown git commit '{target}'")

    # Anchor current HEAD if it belongs to the frontier before moving away.
    jsonl_path = work_dir / "autoresearch.jsonl"
    if jsonl_path.is_file():
        state = reconstruct_state(jsonl_path.read_text(encoding="utf-8"))
        for entry in state.frontier:
            if entry.commit:
                anchor_keep_ref(work_dir, entry.commit)

    reset_preserving_session_files(work_dir, target_ref=target)
    now_sha = git_head_short(work_dir)
    print(f"checked out parent commit {now_sha} (session files preserved)")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    work_dir = Path(args.working_dir).resolve()
    jsonl_path = work_dir / "autoresearch.jsonl"
    if not jsonl_path.is_file():
        raise AutoresearchError("autoresearch.jsonl not found")

    state = reconstruct_state(jsonl_path.read_text(encoding="utf-8"))
    write_frontier_file(work_dir, state)
    _, per_conf, per_mad = compute_confidences(state.records, state.config)
    head_sha = git_head_short(work_dir)

    mode = (
        "single-objective"
        if len(state.config.objectives) == 1
        else f"pareto ({len(state.config.objectives)} objectives)"
    )
    print(
        f"session: {state.config.name} | segment: {state.segment} | mode: {mode} | "
        f"runs: {state.total_runs} | consecutive_non_keeps: {state.consecutive_non_keeps} | "
        f"head: {head_sha or 'n/a'}"
    )

    print("objectives:")
    for o in state.config.objectives:
        base_v = state.baseline.get(o.name) if state.baseline else None
        best_v: float | None = None
        if state.frontier:
            vals = [f.metrics[o.name] for f in state.frontier]
            best_v = min(vals) if o.direction == "lower" else max(vals)
        delta_pct = ""
        if base_v is not None and best_v is not None and base_v != 0:
            pct = ((best_v - base_v) / abs(base_v)) * 100.0
            delta_pct = f" ({pct:+.2f}%)"
        unit_s = f" {o.unit}" if o.unit else ""
        conf_s = f"{per_conf[o.name]}x" if per_conf[o.name] is not None else "n/a"
        mad_s = format_num(per_mad[o.name]) if per_mad[o.name] is not None else "n/a"
        print(
            f"  - {o.name} ({o.direction}, eps={format_num(o.epsilon)}): "
            f"baseline={format_num(base_v) if base_v is not None else 'n/a'}{unit_s} -> "
            f"best={format_num(best_v) if best_v is not None else 'n/a'}{unit_s}{delta_pct} | "
            f"MAD={mad_s} | confidence={conf_s}"
        )

    if state.config.gates:
        gate_strs = []
        for g in state.config.gates:
            bounds = []
            if g.min_val is not None:
                bounds.append(f"min={format_num(g.min_val)}")
            if g.max_val is not None:
                bounds.append(f"max={format_num(g.max_val)}")
            gate_strs.append(f"{g.metric}({','.join(bounds)})")
        print(f"gates: {', '.join(gate_strs)}")

    print(f"frontier ({len(state.frontier)} non-dominated):")
    for entry in state.frontier:
        vals = " ".join(
            f"{o.name}={format_num(entry.metrics[o.name])}"
            for o in state.config.objectives
        )
        marker = " *HEAD*" if entry.commit and entry.commit == head_sha else ""
        print(
            f"  - run #{entry.run} [{entry.commit or 'uncommitted'}]{marker}: "
            f"{vals} -- {entry.description}"
        )

    tail_n = max(1, int(args.tail))
    recent = state.records[-tail_n:]
    if recent:
        print(f"recent ({len(recent)}):")
        for rec in recent:
            r_num = rec.get("run")
            r_stat = rec.get("status")
            r_desc = rec.get("description", "")
            r_asi = rec.get("asi")
            asi_txt = ""
            if isinstance(r_asi, dict):
                s = r_asi.get("summary") or r_asi.get("lesson") or ""
                if s:
                    asi_txt = f" | asi: {s}"
            lead_v = extract_record_metric(rec, state.config.primary.name, is_primary=True)
            lead_txt = (
                f"{state.config.primary.name}={format_num(lead_v)}"
                if lead_v is not None
                else "no-metric"
            )
            print(f"  - #{r_num} {r_stat} ({lead_txt}): {r_desc}{asi_txt}")

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic evaluator and state manager for autoresearch."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="Initialize a new segment config header.")
    p_init.add_argument("--working-dir", default=".", help="Session directory.")
    p_init.add_argument("--name", required=True, help="Session name.")
    p_init.add_argument(
        "--objective",
        action="append",
        required=True,
        help="Objective spec '<name>:<lower|higher>[:<unit>[:<epsilon>]]' (repeatable; first is primary).",
    )
    p_init.add_argument(
        "--gate",
        action="append",
        default=[],
        help="Hard metric bound '<metric>:max=<v>' or '<metric>:min=<v>,max=<v>' (repeatable).",
    )

    p_bench = sub.add_parser(
        "bench",
        help="Run autoresearch.sh (+ optional autoresearch.checks.sh) with timeout and capture output.",
    )
    p_bench.add_argument("--working-dir", default=".", help="Session directory.")
    p_bench.add_argument(
        "--timeout",
        type=float,
        default=300.0,
        help="Timeout in seconds for autoresearch.sh (default: 300).",
    )
    p_bench.add_argument(
        "--checks-timeout",
        type=float,
        default=300.0,
        help="Timeout in seconds for autoresearch.checks.sh (default: 300).",
    )

    p_rec = sub.add_parser(
        "record",
        help="Evaluate latest benchmark run, append JSONL, update frontier, and commit or revert git state.",
    )
    p_rec.add_argument("--working-dir", default=".", help="Session directory.")
    p_rec.add_argument("--description", required=True, help="One-line run description.")
    p_rec.add_argument(
        "--asi",
        default="",
        help="Learnings from this iteration (string or JSON object).",
    )
    p_rec.add_argument(
        "--run-log",
        default=None,
        help="Optional explicit benchmark output file instead of .autoresearch.bench.json.",
    )
    p_rec.add_argument(
        "--checks-status",
        choices=("pass", "fail", "timeout", "skip"),
        default="pass",
        help="Checks status when --run-log is used directly.",
    )
    p_rec.add_argument(
        "--no-git",
        action="store_true",
        help="Skip git commit/reset (for dry-run or non-git unit tests).",
    )

    p_co = sub.add_parser(
        "checkout",
        help="Switch HEAD to a Pareto frontier commit while preserving session files.",
    )
    p_co.add_argument("--working-dir", default=".", help="Session directory.")
    p_co.add_argument("--commit", required=True, help="Target frontier commit SHA.")

    p_stat = sub.add_parser(
        "status",
        help="Reconstruct state from JSONL, sync frontier file, and print compact summary.",
    )
    p_stat.add_argument("--working-dir", default=".", help="Session directory.")
    p_stat.add_argument(
        "--tail",
        type=int,
        default=5,
        help="Number of recent runs to include (default: 5).",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return cmd_init(args)
        if args.command == "bench":
            return cmd_bench(args)
        if args.command == "record":
            return cmd_record(args)
        if args.command == "checkout":
            return cmd_checkout(args)
        if args.command == "status":
            return cmd_status(args)
        raise AutoresearchError(f"unknown subcommand '{args.command}'")
    except AutoresearchError as exc:
        print(f"autoresearch_eval error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
