"""Adaptive weighting: respond to search stagnation without losing balance.

If the best distance-to-target does not improve for `stagnation_threshold`
rounds, transfer weight from distance to novelty. The other two weights keep
their relative proportions and all four are renormalized to sum to 1. Once
progress resumes, interpolate back toward the base weights over several rounds.

The controller is deliberately independent of angr: `observe()` is called once
per exploration round with the best distance seen in that round.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Weights

EPSILON = 1e-9


@dataclass(frozen=True)
class WeightEvent:
    round: int
    event: str  # "boost" | "recover"
    reason: str
    before: Weights
    after: Weights
    changed: bool


def _renormalized(distance: float, constraints: float, revisits: float, novelty: float) -> Weights:
    """Clamp to non-negative values, renormalize, and preserve ratios."""
    values = [max(0.0, value) for value in (distance, constraints, revisits, novelty)]
    total = sum(values)
    if total <= 0:
        raise ValueError("cannot normalize all-zero weights")
    return Weights(*(value / total for value in values))


class AdaptiveWeightController:
    """Tracks progress and boosts novelty when the search stalls."""

    def __init__(
        self,
        base: Weights | None = None,
        stagnation_threshold: int = 4,
        novelty_boost: float = 0.10,
        max_novelty: float = 0.50,
        min_distance: float = 0.10,
        recovery_rate: float = 0.25,
    ) -> None:
        if stagnation_threshold < 1:
            raise ValueError("stagnation_threshold must be >= 1")
        if not 0.0 < recovery_rate <= 1.0:
            raise ValueError("recovery_rate must be in (0, 1]")
        if novelty_boost <= 0:
            raise ValueError("novelty_boost must be positive")

        self.base = base or Weights()
        self.current = self.base
        self.stagnation_threshold = stagnation_threshold
        self.novelty_boost = novelty_boost
        self.max_novelty = max_novelty
        self.min_distance = min_distance
        self.recovery_rate = recovery_rate

        self.best_distance: float | None = None
        self.stagnant_rounds = 0
        self.recovering = False
        self.adaptations = 0
        self._capped_logged = False
        self.events: list[WeightEvent] = []

    @property
    def at_base(self) -> bool:
        return all(
            abs(a - b) <= EPSILON
            for a, b in zip(
                (self.current.distance, self.current.constraints, self.current.revisits, self.current.novelty),
                (self.base.distance, self.base.constraints, self.base.revisits, self.base.novelty),
            )
        )

    def observe(self, round_number: int, best_distance: float | None) -> Weights:
        """Feed the round's best distance; return the weights for the next round."""
        improved = (
            best_distance is not None
            and (self.best_distance is None or best_distance < self.best_distance - EPSILON)
        )

        if improved:
            self.best_distance = best_distance
            self.stagnant_rounds = 0
            self.recovering = True
            self._recover(round_number)
            return self.current

        self.stagnant_rounds += 1
        if self.recovering:
            self._recover(round_number)

        if self.stagnant_rounds >= self.stagnation_threshold:
            self.stagnant_rounds = 0
            self.recovering = False
            self._boost(round_number)

        return self.current

    def _boost(self, round_number: int) -> None:
        before = self.current
        transfer = min(
            self.novelty_boost,
            before.distance - self.min_distance,
            self.max_novelty - before.novelty,
        )
        if transfer <= EPSILON:
            if not self._capped_logged:
                self.events.append(
                    WeightEvent(round_number, "boost", "already at cap", before, before, False)
                )
                self._capped_logged = True
            return

        distance = before.distance - transfer
        novelty = before.novelty + transfer
        remaining = 1.0 - distance - novelty
        other_total = before.constraints + before.revisits
        scale = remaining / other_total if other_total > 0 else 0.0
        after = _renormalized(
            distance,
            before.constraints * scale,
            before.revisits * scale,
            novelty,
        )

        self.current = after
        self.adaptations += 1
        self._capped_logged = False
        self.events.append(
            WeightEvent(
                round_number,
                "boost",
                f"no distance improvement for {self.stagnation_threshold} rounds",
                before,
                after,
                True,
            )
        )

    def _recover(self, round_number: int) -> None:
        before = self.current
        if self.at_base:
            self.recovering = False
            return

        factor = 1.0 - self.recovery_rate
        after = _renormalized(
            self.base.distance + (before.distance - self.base.distance) * factor,
            self.base.constraints + (before.constraints - self.base.constraints) * factor,
            self.base.revisits + (before.revisits - self.base.revisits) * factor,
            self.base.novelty + (before.novelty - self.base.novelty) * factor,
        )
        if self._close_to_base(after):
            after = self.base
            self.recovering = False

        self.current = after
        self._capped_logged = False
        self.events.append(
            WeightEvent(round_number, "recover", "progress resumed", before, after, after != before)
        )

    def _close_to_base(self, candidate: Weights) -> bool:
        return all(
            abs(a - b) <= EPSILON
            for a, b in zip(
                (candidate.distance, candidate.constraints, candidate.revisits, candidate.novelty),
                (self.base.distance, self.base.constraints, self.base.revisits, self.base.novelty),
            )
        )

    def as_dict(self) -> dict:
        return {
            "current": self.current.as_dict(),
            "base": self.base.as_dict(),
            "best_distance": self.best_distance,
            "stagnant_rounds": self.stagnant_rounds,
            "recovering": self.recovering,
            "adaptations": self.adaptations,
            "events": [
                {
                    "round": event.round,
                    "event": event.event,
                    "reason": event.reason,
                    "before": event.before.as_dict(),
                    "after": event.after.as_dict(),
                    "changed": event.changed,
                }
                for event in self.events
            ],
        }
