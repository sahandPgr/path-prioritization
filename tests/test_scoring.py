from types import SimpleNamespace

import networkx as nx
import pytest

from aspp.cfg_analyzer import CFGInfo
from aspp.config import ASPPConfig, Weights
from aspp.scoring import (
    constraint_component,
    novelty_component,
    record_visit,
    revisit_component,
    score_state,
)


def cfg_with(normalized: dict[int, float]) -> CFGInfo:
    return CFGInfo(
        graph=nx.DiGraph(),
        target_addr=0x100,
        target_name="target",
        distances={addr: 0 for addr in normalized},
        normalized=normalized,
    )


def state_with_constraints(count: int):
    return SimpleNamespace(
        solver=SimpleNamespace(constraints=[object() for _ in range(count)])
    )


def test_target_state_scores_lowest():
    result = score_state(state_with_constraints(0), 0x100, cfg_with({0x100: 0.0}), {})
    assert result.distance == 0.0
    assert result.novelty == 1.0
    assert result.total == pytest.approx(-0.20)


def test_normal_score_matches_formula():
    cfg = cfg_with({0x200: 0.5})
    result = score_state(state_with_constraints(8), 0x200, cfg, {0x200: 2})
    assert result.distance == 0.5
    assert result.constraints == 0.25
    assert result.revisits == 0.5
    assert result.novelty == pytest.approx(1 / 3)
    expected = 0.45 * 0.5 + 0.20 * 0.25 + 0.15 * 0.5 - 0.20 * (1 / 3)
    assert result.total == pytest.approx(expected)
    assert not result.distance_missing


def test_missing_distance_is_worst_case_not_zero():
    result = score_state(state_with_constraints(0), 0xDEAD, cfg_with({0x100: 0.0}), {})
    assert result.distance_missing
    assert result.distance == 1.0
    assert result.total == pytest.approx(0.45 - 0.20)


def test_custom_missing_distance():
    config = ASPPConfig(missing_distance=0.5)
    result = score_state(state_with_constraints(0), 0xDEAD, cfg_with({}), {}, config=config)
    assert result.distance == 0.5
    assert result.distance_missing


def test_unseen_block_is_more_novel_than_revisited():
    cfg = cfg_with({0x200: 0.5})
    unseen = score_state(state_with_constraints(0), 0x200, cfg, {})
    revisited = score_state(state_with_constraints(0), 0x200, cfg, {0x200: 1})
    assert unseen.novelty == 1.0
    assert revisited.novelty == 0.5
    assert revisited.revisits > unseen.revisits
    assert revisited.total > unseen.total  # higher = worse


def test_constraint_count_increases_score_monotonically():
    cfg = cfg_with({0x200: 0.5})
    totals = [
        score_state(state_with_constraints(n), 0x200, cfg, {}).total
        for n in (0, 8, 16, 32, 100)
    ]
    assert totals == sorted(totals)
    assert constraint_component(state_with_constraints(32), 32) == 1.0
    assert constraint_component(state_with_constraints(1000), 32) == 1.0


def test_component_boundaries():
    assert revisit_component(0x1, {}, 4) == 0.0
    assert revisit_component(0x1, {0x1: 4}, 4) == 1.0
    assert revisit_component(0x1, {0x1: 100}, 4) == 1.0
    assert novelty_component(0x1, {}) == 1.0
    assert novelty_component(0x1, {0x1: 1}) == 0.5
    assert novelty_component(0x1, {0x1: 9}) == 0.1


def test_scoring_is_deterministic_and_does_not_mutate_inputs():
    cfg = cfg_with({0x200: 0.4})
    visited = {0x200: 1}
    state = state_with_constraints(3)
    before_constraints = list(state.solver.constraints)

    first = score_state(state, 0x200, cfg, visited)
    second = score_state(state, 0x200, cfg, visited)

    assert first == second
    assert visited == {0x200: 1}
    assert state.solver.constraints == before_constraints


def test_record_visit_returns_new_mapping():
    original = {0x10: 1}
    updated = record_visit(original, 0x10)
    assert original == {0x10: 1}
    assert updated == {0x10: 2}
    assert record_visit({}, 0x20) == {0x20: 1}


def test_weight_validation():
    with pytest.raises(ValueError):
        Weights(distance=0.45, constraints=0.20, revisits=0.15, novelty=0.30)
    with pytest.raises(ValueError):
        Weights(distance=-0.45, constraints=0.60, revisits=0.65, novelty=0.20)
