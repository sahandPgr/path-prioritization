#!/usr/bin/env python
"""Optional parameter sensitivity: beam width x static/adaptive weights.

Runs the ASPP CLI in fresh subprocesses for each trial so memory numbers are
comparable. This is one small binary: treat the results as a local observation,
not a general law.
"""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

from aspp.experiment import portable_path
from compare import summarize

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINARY = ROOT / "binaries" / "security_demo"
TRIALS_DIR = ROOT / "results" / "sensitivity"

VARIANTS = [
    ("static-k3", 3, True),
    ("static-k5", 5, True),
    ("static-k10", 10, True),
    ("adaptive-k3", 3, False),
    ("adaptive-k5", 5, False),
    ("adaptive-k10", 10, False),
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=str(DEFAULT_BINARY))
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--max-steps", type=int, default=500)
    parser.add_argument("--output", default=str(ROOT / "results" / "sensitivity.json"))
    return parser.parse_args()


def run_trial(name: str, beam: int, static: bool, trial: int, args: argparse.Namespace) -> dict:
    TRIALS_DIR.mkdir(parents=True, exist_ok=True)
    output = TRIALS_DIR / f"{name}_{trial}.json"
    output.unlink(missing_ok=True)

    command = [
        sys.executable,
        str(ROOT / "benchmarks" / "run_aspp.py"),
        "--binary",
        args.binary,
        "--beam-width",
        str(beam),
        "--max-steps",
        str(args.max_steps),
        "--stagnation-threshold",
        "4",
        "--stagnation-restore",
        "2",
        "--output",
        str(output),
    ]
    if static:
        command.append("--no-adaptive")

    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command, cwd=ROOT, capture_output=True, text=True, timeout=360
        )
        returncode = completed.returncode
        error = None if returncode == 0 else completed.stderr[-2000:]
    except subprocess.TimeoutExpired as exc:
        returncode = None
        error = f"subprocess timeout: {exc}"
    wall = time.perf_counter() - started

    if not output.exists():
        return {
            "trial": trial,
            "success": False,
            "error": error or "no result JSON",
            "wall_seconds": round(wall, 3),
        }

    result = json.loads(output.read_text())
    aspp = result.get("aspp", {})
    return {
        "trial": trial,
        "success": bool(result.get("success")),
        "timed_out": bool(result.get("timed_out")),
        "exploration_seconds": result.get("exploration_seconds"),
        "wall_seconds": round(wall, 3),
        "rounds": result.get("exploration_rounds"),
        "expanded_states": result.get("expanded_states"),
        "max_active_states": result.get("max_active_states"),
        "active_end": result.get("active_states_end"),
        "deferred_end": aspp.get("deferred_end", 0),
        "max_deferred_states": aspp.get("max_deferred_states", 0),
        "evicted_states": aspp.get("evicted_states", 0),
        "adaptations": aspp.get("adaptations", 0),
        "memory_before_mb": result.get("memory_before_mb"),
        "memory_after_mb": result.get("memory_after_mb"),
        "solution": result.get("solution"),
        "error": error,
    }


def main() -> int:
    args = parse_args()
    started = time.perf_counter()
    trials: dict[str, list[dict]] = {}

    for name, beam, static in VARIANTS:
        print(f"Running {name} ...", flush=True)
        trials[name] = [
            run_trial(name, beam, static, trial, args) for trial in range(1, args.trials + 1)
        ]

    report = {
        "binary": portable_path(args.binary),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "config": {
            "trials_per_variant": args.trials,
            "max_steps": args.max_steps,
            "stagnation_threshold": 4,
            "stagnation_restore": 2,
            "deferred_cap": 500,
        },
        "total_wall_seconds": round(time.perf_counter() - started, 1),
        "summary": {name: summarize(values) for name, values in trials.items()},
        "trials": trials,
        "notes": [
            "One small binary; do not generalize these numbers.",
            "Static = base weights, no adaptation. Adaptive = default ASPP weights.",
            "All variants use the same start state, target, and step limit.",
        ],
    }

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")

    header = f"{'variant':<14} {'ok':>3} {'median_s':>9} {'min_s':>8} {'max_s':>8} {'rounds':>7} {'expanded':>9} {'active':>7} {'deferred':>9} {'mem_MB':>8}"
    print("\n" + header)
    print("-" * len(header))
    for name, summary in report["summary"].items():
        timing = summary["time_seconds"]
        print(
            f"{name:<14} {summary['successes']:>3} "
            f"{(timing['median'] if timing['median'] is not None else float('nan')):>9.3f} "
            f"{(timing['min'] if timing['min'] is not None else float('nan')):>8.3f} "
            f"{(timing['max'] if timing['max'] is not None else float('nan')):>8.3f} "
            f"{(summary['rounds_median'] or 0):>7.0f} "
            f"{(summary['expanded_states_median'] or 0):>9.0f} "
            f"{(summary['max_active_states_median'] or 0):>7.0f} "
            f"{(summary['deferred_end_median'] or 0):>9.0f} "
            f"{(summary['memory_after_mb_median'] or 0):>8.1f}"
        )

    print(f"\nWrote {output} in {report['total_wall_seconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
