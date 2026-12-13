#!/usr/bin/env python
"""Run ASPP on a binary and save the result JSON.

Same binary, symbolic inputs, start function, and result fields as
`benchmarks/baseline.py`, plus ASPP-specific metrics under `aspp`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from aspp.algorithm import run_aspp
from aspp.config import ASPPConfig

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BINARY = ROOT / "binaries" / "security_demo"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=str(DEFAULT_BINARY))
    parser.add_argument("--beam-width", type=int, default=5)
    parser.add_argument("--max-steps", type=int, default=500)
    parser.add_argument("--stagnation-threshold", type=int, default=4)
    parser.add_argument("--deferred-cap", type=int, default=500)
    parser.add_argument("--stagnation-restore", type=int, default=2)
    parser.add_argument(
        "--no-adaptive",
        action="store_true",
        help="disable adaptive weight adjustment",
    )
    parser.add_argument("--timeout", type=float, default=300.0, help="wall-clock limit (s)")
    parser.add_argument("--output", default=str(ROOT / "results" / "aspp.json"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = ASPPConfig(
        beam_width=args.beam_width,
        stagnation_threshold=args.stagnation_threshold,
        deferred_cap=args.deferred_cap,
        stagnation_restore=args.stagnation_restore,
        adaptive_enabled=not args.no_adaptive,
        max_steps=args.max_steps,
        timeout=args.timeout,
    )

    result = run_aspp(args.binary, config=config)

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
