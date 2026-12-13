"""CFG construction and distance-to-target analysis.

angr's `CFGFast` model graph is a `SpillingCFG`, not a NetworkX graph. We convert
it with `to_networkx()` once and run NetworkX algorithms on the result. Distances
are expressed in basic blocks, keyed by block address.

A block that cannot reach the target is *absent* from the distance map. Callers
get `None` and must decide how to penalize it; this module never substitutes a
misleadingly small distance for an unreachable block.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import angr
import networkx as nx

TargetMissingError = LookupError


def _addr_of(node: object) -> int:
    """CFG nodes carry an `.addr`; plain ints are accepted for unit tests."""
    addr = getattr(node, "addr", node)
    if not isinstance(addr, int):
        raise TypeError(f"cannot determine address of CFG node {node!r}")
    return addr


def resolve_function_addr(cfg: angr.analyses.CFGFast, name: str) -> int:
    """Return the entry address of a named function, or raise TargetMissingError."""
    function = cfg.kb.functions.function(name=name)
    if function is None:
        raise TargetMissingError(f"function {name!r} not found in CFG")
    return int(function.addr)


def compute_distances(graph: nx.DiGraph, target_addr: int) -> dict[int, int]:
    """Shortest path length (in edges) from every reachable block to `target_addr`.

    The graph is traversed in reverse, so the result answers "how many blocks
    until the target?" for each block. If several CFG nodes share an address,
    the smallest distance wins.
    """
    target_nodes = [node for node in graph.nodes if _addr_of(node) == target_addr]
    if not target_nodes:
        raise TargetMissingError(f"target address {target_addr:#x} is not in the CFG")

    by_addr: dict[int, int] = {}
    for target_node in target_nodes:
        paths = nx.single_source_shortest_path_length(
            graph.reverse(copy=False), source=target_node
        )
        for node, distance in paths.items():
            addr = _addr_of(node)
            previous = by_addr.get(addr)
            if previous is None or distance < previous:
                by_addr[addr] = distance
    return by_addr


def normalize_distances(distances: dict[int, int]) -> tuple[dict[int, float], int]:
    """Scale distances to [0, 1] by the maximum reachable distance.

    Returns `(normalized, max_distance)`. A graph where only the target is
    reachable has max_distance 0 and every normalized distance 0.
    """
    if not distances:
        return {}, 0
    max_distance = max(distances.values())
    if max_distance == 0:
        return {addr: 0.0 for addr in distances}, 0
    return {addr: distance / max_distance for addr, distance in distances.items()}, max_distance


@dataclass(frozen=True)
class CFGInfo:
    """Result of CFG analysis, reusable across scoring calls."""

    graph: nx.DiGraph
    target_addr: int
    target_name: str
    distances: dict[int, int] = field(default_factory=dict)
    max_distance: int = 0
    normalized: dict[int, float] = field(default_factory=dict)

    def distance(self, addr: int) -> int | None:
        """Edges from `addr` to the target, or None if unreachable/unknown."""
        return self.distances.get(addr)

    def normalized_distance(self, addr: int) -> float | None:
        """Distance in [0, 1], or None if unreachable/unknown."""
        return self.normalized.get(addr)

    @property
    def block_count(self) -> int:
        return len(self.distances)


def analyze(
    project: angr.Project,
    target_name: str = "security_target",
    cfg: angr.analyses.CFGFast | None = None,
) -> CFGInfo:
    """Build (or reuse) a CFG and compute every block's distance to `target_name`."""
    if cfg is None:
        cfg = project.analyses.CFGFast(normalize=True, data_references=True)

    graph = cfg.model.graph.to_networkx()
    target_addr = resolve_function_addr(cfg, target_name)
    distances = compute_distances(graph, target_addr)
    normalized, max_distance = normalize_distances(distances)
    return CFGInfo(
        graph=graph,
        target_addr=target_addr,
        target_name=target_name,
        distances=distances,
        max_distance=max_distance,
        normalized=normalized,
    )
