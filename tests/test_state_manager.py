import pytest

from aspp.state_manager import BeamStateManager


def states(count):
    return [object() for _ in range(count)]


def test_keeps_best_and_defers_rest():
    manager = BeamStateManager(beam_width=2)
    a, b, c, d = states(4)
    result = manager.select([(a, 0.5), (b, 0.1), (c, 0.9), (d, 0.3)])

    assert result.kept == [b, d]
    assert result.deferred == [a, c]
    assert result.evicted == []
    assert manager.deferred_count == 2
    assert manager.deferred_states() == [a, c]


def test_ties_are_stable():
    manager = BeamStateManager(beam_width=2)
    a, b, c = states(3)
    result = manager.select([(a, 0.0), (b, 0.0), (c, 0.0)])
    assert result.kept == [a, b]
    assert result.deferred == [c]


def test_deferred_cap_evicts_worst():
    manager = BeamStateManager(beam_width=1, deferred_cap=3)
    a, b, c, d, e = states(5)
    result = manager.select([(a, 0.0), (b, 0.1), (c, 0.2), (d, 0.3), (e, 0.4)])

    assert result.kept == [a]
    assert manager.deferred_count == 3
    assert manager.evicted_count == 1
    # worst score is e; it is evicted, c/d survive
    assert result.evicted == [e]
    assert manager.deferred_states() == [b, c, d]


def test_cap_across_rounds_keeps_best_of_all():
    manager = BeamStateManager(beam_width=1, deferred_cap=2)
    k1, k2, k3, k4, a, b, c, d = states(8)
    manager.select([(k1, 0.0), (a, 0.5)])
    manager.select([(k2, 0.0), (b, 0.4)])
    manager.select([(k3, 0.0), (c, 0.9)])  # c is the worst: evicted
    manager.select([(k4, 0.0), (d, 0.1)])  # a is now worst: evicted

    assert manager.deferred_count == 2
    assert manager.deferred_states() == [d, b]  # 0.1 and 0.4
    assert manager.evicted_count == 2


def test_restore_all_when_active_empty():
    manager = BeamStateManager(beam_width=2)
    a, b, c = states(3)
    manager.select([(a, 0.2), (b, 0.3), (c, 0.1)])
    restored = manager.restore()
    assert restored == [b]  # a and c were kept, only b was deferred
    assert manager.deferred_count == 0
    assert manager.restore() == []
    assert manager.restored_count == 1


def test_bounded_restore_slice():
    manager = BeamStateManager(beam_width=1)
    a, b, c = states(3)
    manager.select([(a, 0.1), (b, 0.2), (c, 0.3)])
    assert manager.deferred_count == 2

    restored = manager.restore(limit=1)
    assert restored == [b]
    assert manager.deferred_count == 1
    assert manager.deferred_states() == [c]


def test_restore_limit_larger_than_stash():
    manager = BeamStateManager(beam_width=1)
    a, b = states(2)
    manager.select([(a, 0.1), (b, 0.2)])
    assert manager.restore(limit=99) == [b]
    assert manager.deferred_count == 0


def test_duplicate_active_state_rejected():
    manager = BeamStateManager(beam_width=2)
    a = object()
    with pytest.raises(ValueError):
        manager.select([(a, 0.1), (a, 0.2)])


def test_state_cannot_be_active_and_deferred():
    manager = BeamStateManager(beam_width=1)
    a, b = states(2)
    manager.select([(a, 0.1), (b, 0.2)])
    with pytest.raises(ValueError):
        manager.select([(b, 0.1)])


def test_no_state_lost_or_duplicated():
    manager = BeamStateManager(beam_width=2, deferred_cap=10)
    all_states = states(6)
    scored = [(state, i / 10) for i, state in enumerate(all_states)]
    result = manager.select(scored)

    kept_ids = {id(state) for state in result.kept}
    deferred_ids = {id(state) for state in result.deferred}
    assert len(kept_ids | deferred_ids) == len(all_states)
    assert kept_ids.isdisjoint(deferred_ids)

    restored = manager.restore()
    assert {id(state) for state in restored} == deferred_ids


def test_empty_selection():
    manager = BeamStateManager()
    result = manager.select([])
    assert result.kept == []
    assert result.deferred == []
    assert manager.deferred_count == 0


def test_invalid_configuration():
    with pytest.raises(ValueError):
        BeamStateManager(beam_width=0)
    with pytest.raises(ValueError):
        BeamStateManager(deferred_cap=0)
