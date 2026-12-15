#!/usr/bin/env python
"""Compare default angr, static-weight ASPP, and adaptive ASPP.

Each trial runs in a fresh subprocess so memory measurements are not polluted by
earlier trials. All strategies use the same binary, symbolic inputs, start
function, target, and step limit.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

from aspp.experiment import portable_path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINARY = ROOT / "binaries" / "security_demo"
TRIALS_DIR = ROOT / "results" / "trials"

STRATEGIES = {
    "angr-default": "baseline.py",
    "aspp-static": "run_aspp.py",
    "aspp-adaptive": "run_aspp.py",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=str(DEFAULT_BINARY))
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--max-steps", type=int, default=500)
    parser.add_argument("--trial-timeout", type=float, default=400.0)
    parser.add_argument("--output", default=str(ROOT / "results" / "comparison.json"))
    return parser.parse_args()


def command_for(strategy: str, args: argparse.Namespace, output: Path) -> list[str]:
    script = ROOT / "benchmarks" / STRATEGIES[strategy]
    command = [
        sys.executable,
        str(script),
        "--binary",
        args.binary,
        "--max-steps",
        str(args.max_steps),
        "--timeout",
        str(args.trial_timeout),
        "--output",
        str(output),
    ]
    if strategy == "aspp-static":
        command.append("--no-adaptive")
    return command


def run_trial(strategy: str, trial: int, args: argparse.Namespace) -> dict:
    TRIALS_DIR.mkdir(parents=True, exist_ok=True)
    output = TRIALS_DIR / f"{strategy}_{trial}.json"
    output.unlink(missing_ok=True)

    started = time.perf_counter()
    try:
        completed = subprocess.run(
            command_for(strategy, args, output),
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=args.trial_timeout + 60,
        )
        returncode = completed.returncode
        error = None if returncode == 0 else completed.stderr[-2000:]
    except subprocess.TimeoutExpired as exc:
        returncode = None
        error = f"subprocess timeout: {exc}"
    wall_seconds = time.perf_counter() - started

    if not output.exists():
        return {
            "trial": trial,
            "success": False,
            "error": error or "no result JSON produced",
            "wall_seconds": round(wall_seconds, 3),
        }

    result = json.loads(output.read_text())
    exploration = result.get("exploration_seconds", result.get("time_seconds"))
    aspp = result.get("aspp", {})
    return {
        "trial": trial,
        "success": bool(result.get("success")),
        "timed_out": bool(result.get("timed_out")),
        "exploration_seconds": exploration,
        "wall_seconds": round(wall_seconds, 3),
        "rounds": result.get("exploration_rounds"),
        "expanded_states": result.get("expanded_states"),
        "max_active_states": result.get("max_active_states"),
        "active_end": result.get("active_states_end"),
        "deferred_end": aspp.get("deferred_end", 0),
        "max_deferred_states": aspp.get("max_deferred_states", 0),
        "evicted_states": aspp.get("evicted_states", 0),
        "stagnation_restores": aspp.get("stagnation_restores", 0),
        "adaptations": aspp.get("adaptations", 0),
        "memory_before_mb": result.get("memory_before_mb"),
        "memory_after_mb": result.get("memory_after_mb"),
        "cfg_seconds": result.get("cfg_seconds", 0.0),
        "scoring_seconds": aspp.get("scoring_seconds", 0.0),
        "solution": result.get("solution"),
        "returncode": returncode,
        "error": error,
    }


def median(values: list[float]) -> float | None:
    return round(statistics.median(values), 4) if values else None


def summarize(trials: list[dict]) -> dict:
    successful = [trial for trial in trials if trial.get("success")]
    times = [trial["exploration_seconds"] for trial in successful if trial.get("exploration_seconds") is not None]
    rounds = [trial["rounds"] for trial in successful if trial.get("rounds") is not None]
    expanded = [trial["expanded_states"] for trial in successful if trial.get("expanded_states") is not None]
    active = [trial["max_active_states"] for trial in successful if trial.get("max_active_states") is not None]
    deferred = [trial["deferred_end"] for trial in successful]
    memory = [trial["memory_after_mb"] for trial in successful if trial.get("memory_after_mb") is not None]
    memory_delta = [
        trial["memory_after_mb"] - trial["memory_before_mb"]
        for trial in successful
        if trial.get("memory_after_mb") is not None and trial.get("memory_before_mb") is not None
    ]
    adaptations = [trial.get("adaptations", 0) for trial in successful]

    return {
        "trials": len(trials),
        "successes": len(successful),
        "success_rate": round(len(successful) / len(trials), 3) if trials else 0.0,
        "time_seconds": {
            "median": median(times),
            "min": round(min(times), 4) if times else None,
            "max": round(max(times), 4) if times else None,
            "stdev": round(statistics.pstdev(times), 4) if len(times) > 1 else 0.0,
        },
        "seconds_per_round_median": median(
            [trial["exploration_seconds"] / trial["rounds"] for trial in successful if trial.get("rounds")]
        ),
        "rounds_median": median(rounds),
        "expanded_states_median": median(expanded),
        "max_active_states_median": median(active),
        "deferred_end_median": median(deferred),
        "memory_after_mb_median": median(memory),
        "memory_delta_mb_median": median(memory_delta),
        "adaptation_events_median": median(adaptations),
        "failures": [
            {"trial": trial["trial"], "error": trial.get("error") or "unsuccessful run"}
            for trial in trials
            if not trial.get("success")
        ],
    }


def main() -> int:
    args = parse_args()
    if args.trials < 1:
        raise SystemExit("--trials must be >= 1")

    started = time.perf_counter()
    all_trials: dict[str, list[dict]] = {}
    for strategy in STRATEGIES:
        print(f"Running {strategy} ...", flush=True)
        all_trials[strategy] = [run_trial(strategy, trial, args) for trial in range(1, args.trials + 1)]

    comparison = {
        "binary": portable_path(args.binary),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "config": {
            "trials_per_strategy": args.trials,
            "max_steps": args.max_steps,
            "beam_width": 5,
            "stagnation_threshold": 4,
            "stagnation_restore": 2,
            "deferred_cap": 500,
            "strategies": {
                "angr-default": "plain simgr.step(), no technique",
                "aspp-static": "beam + CFG scoring, base weights, no adaptation",
                "aspp-adaptive": "beam + CFG scoring + adaptive weights",
            },
        },
        "total_wall_seconds": round(time.perf_counter() - started, 1),
        "summary": {strategy: summarize(trials) for strategy, trials in all_trials.items()},
        "trials": all_trials,
        "notes": [
            "exploration_seconds is time from the first exploration round to the target (or limit).",
            "ASPP's cfg_seconds is reported separately; it is small on this binary and is not hidden.",
            "Default angr has no deferred stash, so its deferred counts are 0 by definition.",
            "Constraint count is a weak proxy for solver difficulty; CFG distance ignores interprocedural returns.",
            "Beam search can deprioritize a path that would have reached the target fastest.",
        ],
    }

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(comparison, indent=2) + "\n")

    header = f"{'strategy':<16} {'ok':>3} {'median_s':>9} {'min_s':>8} {'max_s':>8} {'rounds':>7} {'expanded':>9} {'active':>7} {'deferred':>9} {'mem_MB':>8}"
    print("\n" + header)
    print("-" * len(header))
    for strategy, summary in comparison["summary"].items():
        timing = summary["time_seconds"]
        print(
            f"{strategy:<16} {summary['successes']:>3} "
            f"{(timing['median'] if timing['median'] is not None else float('nan')):>9.3f} "
            f"{(timing['min'] if timing['min'] is not None else float('nan')):>8.3f} "
            f"{(timing['max'] if timing['max'] is not None else float('nan')):>8.3f} "
            f"{(summary['rounds_median'] if summary['rounds_median'] is not None else 0):>7.0f} "
            f"{(summary['expanded_states_median'] if summary['expanded_states_median'] is not None else 0):>9.0f} "
            f"{(summary['max_active_states_median'] if summary['max_active_states_median'] is not None else 0):>7.0f} "
            f"{(summary['deferred_end_median'] if summary['deferred_end_median'] is not None else 0):>9.0f} "
            f"{(summary['memory_after_mb_median'] if summary['memory_after_mb_median'] is not None else 0):>8.1f}"
        )

    print(f"\nWrote {output} in {comparison['total_wall_seconds']}s")

    if all(summary["success_rate"] < 0.5 for summary in comparison["summary"].values()):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
