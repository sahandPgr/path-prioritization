"""Verify that the ASPP environment is usable.

Run with the project venv:
    python src/check_installation.py
"""

from __future__ import annotations

import inspect
import platform
import sys

import angr
import networkx
import psutil
import pytest
from angr import claripy


def main() -> int:
    print(f"Python:     {platform.python_version()} ({platform.machine()})")
    print(f"angr:       {angr.__version__}")
    print(f"networkx:   {networkx.__version__}")
    print(f"psutil:     {psutil.__version__}")
    print(f"pytest:     {pytest.__version__}")

    # claripy is bundled inside angr in angr 10; a standalone PyPI claripy
    # would conflict with the z3-solver pinned by angr.
    print(f"claripy:    {claripy.__name__} (bundled, no standalone package)")

    # Concrete smoke test of the symbolic solver API we will rely on.
    x = claripy.BVS("x", 32)
    solver = claripy.Solver()
    solver.add(x == 0x1337)
    if not solver.satisfiable():
        print("FAIL: solver could not satisfy x == 0x1337")
        return 1
    solved = solver.eval(x, 1)[0]
    if solved != 0x1337:
        print(f"FAIL: solver returned {solved:#x}, expected 0x1337")
        return 1
    print("solver:     x == 0x1337 -> 0x1337 OK")

    # The two angr APIs called out in the compatibility notes.
    signature = inspect.signature(angr.ExplorationTechnique.step)
    print(f"technique:  step{signature}")
    from angr.knowledge_plugins.cfg.spilling_cfg import SpillingCFG

    if not hasattr(SpillingCFG, "to_networkx"):
        print("FAIL: SpillingCFG.to_networkx missing")
        return 1
    print("cfg:        SpillingCFG.to_networkx available")

    # Unicorn is an optional fast-path engine on some platforms. angr falls
    # back to VEX, so this is informational rather than a failure.
    try:
        import unicorn  # noqa: F401

        print("unicorn:    available")
    except Exception:
        print("unicorn:    unavailable (VEX engine will be used; not required)")

    print("PASS: installation is usable")
    return 0


if __name__ == "__main__":
    sys.exit(main())
