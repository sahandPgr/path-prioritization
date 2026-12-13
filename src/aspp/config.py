"""ASPP configuration and scoring weights."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Weights:
    """Weights of the ASPP score. Magnitudes must sum to 1.0."""

    distance: float = 0.45
    constraints: float = 0.20
    revisits: float = 0.15
    novelty: float = 0.20

    def __post_init__(self) -> None:
        values = (self.distance, self.constraints, self.revisits, self.novelty)
        if any(value < 0 for value in values):
            raise ValueError(f"weights must be non-negative: {values}")
        total = sum(values)
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"weight magnitudes must sum to 1.0, got {total}")

    def as_dict(self) -> dict[str, float]:
        return {
            "distance": self.distance,
            "constraints": self.constraints,
            "revisits": self.revisits,
            "novelty": self.novelty,
        }


@dataclass
class ASPPConfig:
    """Experiment-wide settings shared by the scorer and exploration loop."""

    weights: Weights = field(default_factory=Weights)
    beam_width: int = 5
    stagnation_threshold: int = 4
    deferred_cap: int = 500
    max_steps: int = 500
    timeout: float = 300.0

    # Scoring scales. Constraint count is a deliberately simple proxy for
    # solver complexity; see scoring.py.
    constraint_cap: float = 32.0
    loop_cap: float = 4.0
    missing_distance: float = 1.0

    # Adaptive weighting (TASK 8).
    adaptive_enabled: bool = True
    novelty_boost: float = 0.10
    max_novelty: float = 0.50
    min_distance: float = 0.10
    recovery_rate: float = 0.25
    stagnation_restore: int = 2

    def __post_init__(self) -> None:
        if self.beam_width < 1:
            raise ValueError("beam_width must be >= 1")
        if self.stagnation_threshold < 1:
            raise ValueError("stagnation_threshold must be >= 1")
        if self.deferred_cap < 1:
            raise ValueError("deferred_cap must be >= 1")
        if self.constraint_cap <= 0 or self.loop_cap <= 0:
            raise ValueError("scoring caps must be positive")
        if not 0.0 <= self.missing_distance <= 1.0:
            raise ValueError("missing_distance must be in [0, 1]")
        if self.novelty_boost <= 0:
            raise ValueError("novelty_boost must be positive")
        if not 0.0 < self.recovery_rate <= 1.0:
            raise ValueError("recovery_rate must be in (0, 1]")
        if self.stagnation_restore < 1:
            raise ValueError("stagnation_restore must be >= 1")
        if not 0.0 <= self.min_distance < self.weights.distance:
            raise ValueError("min_distance must be below the base distance weight")
        if self.max_novelty < self.weights.novelty:
            raise ValueError("max_novelty must be at least the base novelty weight")
