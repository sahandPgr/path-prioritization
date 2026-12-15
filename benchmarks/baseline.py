#!/usr/bin/env python
"""Default angr exploration baseline.

Plain `simgr.step()` with no custom exploration technique. This is the control
for the ASPP comparison: same binary, same symbolic inputs, same start function.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from pathlib import Path

import angr

from aspp.experiment import (
    Inputs,
    load_project,
    make_initial_state,
    portable_path,
    rss_mb,
    symbol_address,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINARY = ROOT / "binaries" / "security_demo"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=str(DEFAULT_BINARY))
    parser.add_argument("--max-steps", type=int, default=500, help="maximum simgr rounds")
    parser.add_argument("--timeout", type=float, default=300.0, help="wall-clock limit (s)")
    parser.add_argument("--output", default=str(ROOT / "results" / "baseline.json"))
    return parser.parse_args()


def run(binary: str, max_steps: int, timeout: float) -> dict:
    memory_before = rss_mb()
    project = load_project(binary)
    start_addr = symbol_address(project, "security_check")
    target_addr = symbol_address(project, "security_target")

    state, inputs = make_initial_state(project)
    simgr = project.factory.simgr(state)

    started = time.perf_counter()
    rounds = 0
    expanded = 0
    max_active = len(simgr.active)
    hit: angr.SimState | None = None  # type: ignore[name-defined]
    timed_out = False

    while rounds < max_steps:
        if time.perf_counter() - started > timeout:
            timed_out = True
            break

        expanded += len(simgr.active)
        simgr.step()
        rounds += 1
        max_active = max(max_active, len(simgr.active))

        found = [s for s in simgr.active if s.addr == target_addr]
        if found:
            hit = found[0]
            break
    elapsed = time.perf_counter() - started

    result: dict = {
        "strategy": "angr-default",
        "binary": portable_path(binary),
        "config": {
            "start_function": "security_check",
            "start_addr": hex(start_addr),
            "target_function": "security_target",
            "target_addr": hex(target_addr),
            "max_steps": max_steps,
            "timeout_seconds": timeout,
            "python": platform.python_version(),
        },
        "success": hit is not None,
        "timed_out": timed_out,
        "time_seconds": round(elapsed, 3),
        "exploration_rounds": rounds,
        "expanded_states": expanded,
        "max_active_states": max_active,
        "active_states_end": len(simgr.active),
        "deadended_states": len(simgr.deadended),
        "errored_states": len(simgr.errored),
        "memory_before_mb": round(memory_before, 1),
        "memory_after_mb": round(rss_mb(), 1),
        "solution": inputs.evaluate(hit) if hit is not None else None,
    }
    return result


def main() -> int:
    args = parse_args()
    result = run(args.binary, args.max_steps, args.timeout)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")

    print(json.dumps(result, indent=2))
    if not result["success"]:
        print("FAIL: target not reached", file=sys.stderr)
        return 1
    if result["solution"]["x"] != 0x1337:
        print(f"FAIL: unexpected solution {result['solution']}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
