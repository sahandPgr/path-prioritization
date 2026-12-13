"""Beam selection and a bounded deferred stash.

The manager is deliberately angr-agnostic: it operates on state objects and
numeric scores (lower = better). The exploration technique owns the actual
SimulationManager stashes and passes their contents here.

Guarantees:
- a state object is never present twice (identity-based checks);
- states removed from the beam are kept in `deferred`, not discarded;
- when `deferred_cap` is exceeded, the worst-scoring deferred states are
  evicted (and counted), so memory cannot grow without bound;
- restoration removes states from `deferred`, so they cannot be restored twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, Sequence, TypeVar

S = TypeVar("S")


@dataclass(frozen=True)
class DeferredEntry(Generic[S]):
    state: S
    score: float
    seq: int  # insertion order, used only for deterministic tie-breaking


@dataclass
class Selection(Generic[S]):
    kept: list[S]
    deferred: list[S]
    evicted: list[S]


class BeamStateManager(Generic[S]):
    """Keeps the top `beam_width` states and defers the rest with a hard cap."""

    def __init__(self, beam_width: int = 5, deferred_cap: int = 500) -> None:
        if beam_width < 1:
            raise ValueError("beam_width must be >= 1")
        if deferred_cap < 1:
            raise ValueError("deferred_cap must be >= 1")
        self.beam_width = beam_width
        self.deferred_cap = deferred_cap

        self._deferred: list[DeferredEntry[S]] = []
        self._seq = 0
        self.evicted_count = 0
        self.restored_count = 0

    @property
    def deferred_count(self) -> int:
        return len(self._deferred)

    def deferred_states(self) -> list[S]:
        """Best-scoring deferred states first (read-only copy)."""
        return [entry.state for entry in sorted(self._deferred, key=lambda e: (e.score, e.seq))]

    def select(self, scored: Sequence[tuple[S, float]]) -> Selection[S]:
        """Keep the best `beam_width`; move the rest to the deferred stash."""
        if not scored:
            return Selection(kept=[], deferred=[], evicted=[])

        ids = [id(state) for state, _ in scored]
        if len(ids) != len(set(ids)):
            raise ValueError("active states contain duplicate object identities")
        if any(id(state) in {id(entry.state) for entry in self._deferred} for state, _ in scored):
            raise ValueError("a state cannot be both active and deferred")

        ordered = sorted(scored, key=lambda pair: pair[1])  # stable for ties
        kept = [state for state, _ in ordered[: self.beam_width]]
        rest = [(state, score) for state, score in ordered[self.beam_width :]]

        evicted = self._defer(rest)
        return Selection(kept=kept, deferred=[state for state, _ in rest], evicted=evicted)

    def restore(self, limit: int | None = None) -> list[S]:
        """Remove and return the best deferred states, at most `limit`."""
        if limit is None:
            limit = len(self._deferred)
        if limit <= 0 or not self._deferred:
            return []

        ordered = sorted(self._deferred, key=lambda e: (e.score, e.seq))
        chosen = ordered[:limit]
        chosen_ids = {id(entry.state) for entry in chosen}
        self._deferred = [entry for entry in self._deferred if id(entry.state) not in chosen_ids]
        self.restored_count += len(chosen)
        return [entry.state for entry in chosen]

    def _defer(self, entries: Sequence[tuple[S, float]]) -> list[S]:
        existing_ids = {id(entry.state) for entry in self._deferred}
        for state, score in entries:
            if id(state) in existing_ids:
                raise ValueError("state is already deferred")
            existing_ids.add(id(state))
            self._deferred.append(DeferredEntry(state, float(score), self._seq))
            self._seq += 1

        if len(self._deferred) <= self.deferred_cap:
            return []

        ordered = sorted(self._deferred, key=lambda e: (e.score, e.seq))
        survivors = ordered[: self.deferred_cap]
        evicted = ordered[self.deferred_cap :]
        self._deferred = survivors
        self.evicted_count += len(evicted)
        return [entry.state for entry in evicted]
