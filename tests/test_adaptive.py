import pytest

from aspp.adaptive import AdaptiveWeightController
from aspp.config import Weights

BASE = Weights()


def total(weights: Weights) -> float:
    return weights.distance + weights.constraints + weights.revisits + weights.novelty


def test_no_boost_before_threshold():
    controller = AdaptiveWeightController(stagnation_threshold=4)
    for round_number in range(1, 5):
        weights = controller.observe(round_number, 0.5)
        assert weights == BASE
    assert controller.adaptations == 0
    assert controller.stagnant_rounds == 3  # rounds 2-4 did not improve


def test_boost_after_threshold():
    controller = AdaptiveWeightController(stagnation_threshold=4)
    controller.observe(1, 0.5)  # establishes best
    for round_number in range(2, 6):  # four non-improving rounds
        controller.observe(round_number, 0.5)

    weights = controller.current
    assert weights.distance < BASE.distance
    assert weights.novelty > BASE.novelty
    assert weights.constraints == pytest.approx(BASE.constraints)
    assert weights.revisits == pytest.approx(BASE.revisits)
    assert total(weights) == pytest.approx(1.0)
    assert controller.adaptations == 1
    assert [event.event for event in controller.events].count("boost") == 1


def test_boost_keeps_other_weights_relative_proportions():
    controller = AdaptiveWeightController(stagnation_threshold=1)
    controller.observe(1, 0.5)
    controller.observe(2, 0.5)
    weights = controller.current
    assert weights.constraints / weights.revisits == pytest.approx(
        BASE.constraints / BASE.revisits
    )
    assert total(weights) == pytest.approx(1.0)


def test_recovery_after_progress():
    controller = AdaptiveWeightController(stagnation_threshold=1, recovery_rate=0.9)
    controller.observe(1, 0.5)
    controller.observe(2, 0.5)
    assert controller.current != BASE
    controller.stagnation_threshold = 1000  # isolate recovery from re-boosting

    controller.observe(3, 0.4)  # improvement starts recovery
    intermediate = controller.current
    assert intermediate.distance < BASE.distance + 0.1
    assert controller.recovering

    for round_number in range(4, 30):
        controller.observe(round_number, 0.4)
    assert controller.current == BASE
    assert not controller.recovering
    assert any(event.event == "recover" for event in controller.events)


def test_repeated_stagnation_boosts_again_within_caps():
    controller = AdaptiveWeightController(stagnation_threshold=2, novelty_boost=0.10)
    controller.observe(1, 0.5)
    first = None
    for round_number in range(2, 40):
        controller.observe(round_number, 0.5)
        if controller.adaptations == 1:
            first = controller.current
    weights = controller.current

    assert controller.adaptations >= 3
    assert first is not None and weights.novelty > first.novelty
    assert weights.novelty <= controller.max_novelty + 1e-9
    assert weights.distance >= controller.min_distance - 1e-9
    assert total(weights) == pytest.approx(1.0)
    assert all(
        weights.novelty >= 0 and weights.distance >= 0
        for weights in (weights,)
    )


def test_capped_boost_logs_unchanged_event():
    controller = AdaptiveWeightController(
        stagnation_threshold=1, novelty_boost=0.50, max_novelty=0.50, min_distance=0.10
    )
    controller.observe(1, 0.5)
    for round_number in range(2, 20):
        controller.observe(round_number, 0.5)
    assert controller.current.novelty <= 0.50 + 1e-9
    assert any(not event.changed for event in controller.events)


def test_none_distance_counts_as_no_progress():
    controller = AdaptiveWeightController(stagnation_threshold=2)
    controller.observe(1, None)
    controller.observe(2, None)
    assert controller.adaptations == 1


def test_invalid_configuration():
    with pytest.raises(ValueError):
        AdaptiveWeightController(stagnation_threshold=0)
    with pytest.raises(ValueError):
        AdaptiveWeightController(recovery_rate=0.0)
