"""Shared experiment setup so baseline and ASPP use identical conditions."""

from __future__ import annotations

import os
from dataclasses import dataclass

import angr
import psutil
from angr import claripy

DEFAULT_START = "security_check"
DEFAULT_TARGET = "security_target"
DEFAULT_PROTOTYPE = "int security_check(unsigned int x, unsigned int y)"

# Keep unconstrained memory/registers deterministic and quiet. These options are
# applied to both baseline and ASPP, so they cannot bias the comparison.
STATE_OPTIONS = {
    angr.options.ZERO_FILL_UNCONSTRAINED_REGISTERS,
    angr.options.ZERO_FILL_UNCONSTRAINED_MEMORY,
}


@dataclass
class Inputs:
    x: claripy.ast.BV
    y: claripy.ast.BV

    def evaluate(self, state: angr.SimState) -> dict[str, int]:
        return {
            "x": state.solver.eval(self.x),
            "y": state.solver.eval(self.y),
        }


def symbol_address(project: angr.Project, name: str) -> int:
    symbol = project.loader.main_object.get_symbol(name)
    if symbol is None:
        raise LookupError(f"symbol {name!r} not found")
    return int(symbol.rebased_addr)


def load_project(binary: str) -> angr.Project:
    return angr.Project(binary, auto_load_libs=False)


def make_initial_state(
    project: angr.Project,
    start_function: str = DEFAULT_START,
    prototype: str = DEFAULT_PROTOTYPE,
) -> tuple[angr.SimState, Inputs]:
    """Create the same symbolic entry state for every strategy."""
    x = claripy.BVS("x", 32)
    y = claripy.BVS("y", 32)
    state = project.factory.call_state(
        symbol_address(project, start_function),
        x,
        y,
        prototype=prototype,
        add_options=STATE_OPTIONS,
    )
    return state, Inputs(x=x, y=y)


def rss_mb() -> float:
    """Current process resident set size in MiB (not peak)."""
    return psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
