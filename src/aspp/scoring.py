"""Deterministic state scoring for ASPP.

    Score(s) = wD*D(s) + wC*C(s) + wL*L(s) - wN*N(s)

Lower is better. The four weights are non-negative and their magnitudes sum
to 1.0. Scoring reads state data but never mutates constraints or state.

Component semantics:
    D  normalized CFG distance to the target (0 = at target). A block that is
       unreachable or unknown in the CFG scores `missing_distance` (worst case
       by default). It is never given an optimistic zero.
    C  normalized count of solver constraints. This is a *weak* proxy for
       solver difficulty: two states with the same number of constraints can
       differ enormously in structure and nonlinearity.
    L  loop/revisit penalty for the current basic block, saturating at 1.
    N  novelty of the current block: 1.0 if never visited on this path, then
       1/(1+prior_visits). Higher is better, hence subtracted.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import angr

from .cfg_analyzer import CFGInfo
from .config import ASPPConfig, Weights


@dataclass(frozen=True)
class ScoreBreakdown:
    """Per-component score values; `total` is what the beam search sorts by."""

    distance: float
    constraints: float
    revisits: float
    novelty: float
    distance_missing: bool
    total: float


def constraint_component(state: angr.SimState, cap: float) -> float:
    """Saturating constraint-count proxy in [0, 1]. See module caveat."""
    return min(1.0, len(state.solver.constraints) / cap)


def revisit_component(addr: int, visited: Mapping[int, int], cap: float) -> float:
    """0 on first visit; grows with prior visits and saturates at 1."""
    prior = visited.get(addr, 0)
    return min(1.0, prior / cap)


def novelty_component(addr: int, visited: Mapping[int, int]) -> float:
    """1 for an unseen block, decaying as the block is revisited."""
    prior = visited.get(addr, 0)
    return 1.0 if prior == 0 else 1.0 / (1.0 + prior)


def score_state(
    state: angr.SimState,
    addr: int,
    cfg: CFGInfo,
    visited: Mapping[int, int],
    config: ASPPConfig | None = None,
    weights: Weights | None = None,
) -> ScoreBreakdown:
    """Score one state without modifying it or `visited`."""
    config = config or ASPPConfig()
    weights = weights or config.weights

    distance = cfg.normalized_distance(addr)
    missing = distance is None
    if distance is None:
        distance = config.missing_distance

    constraints = constraint_component(state, config.constraint_cap)
    revisits = revisit_component(addr, visited, config.loop_cap)
    novelty = novelty_component(addr, visited)

    total = (
        weights.distance * distance
        + weights.constraints * constraints
        + weights.revisits * revisits
        - weights.novelty * novelty
    )
    return ScoreBreakdown(
        distance=distance,
        constraints=constraints,
        revisits=revisits,
        novelty=novelty,
        distance_missing=missing,
        total=total,
    )


def record_visit(visited: Mapping[int, int], addr: int) -> dict[int, int]:
    """Return a new visit map with `addr` incremented; the input is unchanged."""
    updated = dict(visited)
    updated[addr] = updated.get(addr, 0) + 1
    return updated
