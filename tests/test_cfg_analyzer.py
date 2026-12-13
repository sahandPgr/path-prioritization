import networkx as nx
import pytest

from aspp.cfg_analyzer import (
    TargetMissingError,
    compute_distances,
    normalize_distances,
)


def chain(*addrs):
    graph = nx.DiGraph()
    graph.add_nodes_from(addrs)
    graph.add_edges_from(zip(addrs, addrs[1:]))
    return graph


def test_distance_linear_chain():
    graph = chain(0x10, 0x20, 0x30, 0x40)
    distances = compute_distances(graph, target_addr=0x40)
    assert distances == {0x10: 3, 0x20: 2, 0x30: 1, 0x40: 0}


def test_distance_branch_and_loop():
    graph = nx.DiGraph()
    # 0x10 -> 0x20 -> 0x30 -> target; 0x20 -> 0x40 -> 0x20 (loop)
    graph.add_edges_from(
        [(0x10, 0x20), (0x20, 0x30), (0x30, 0x50), (0x20, 0x40), (0x40, 0x20)]
    )
    distances = compute_distances(graph, target_addr=0x50)
    assert distances[0x10] == 3
    assert distances[0x20] == 2
    assert distances[0x40] == 3


def test_unreachable_node_is_absent_not_faked():
    graph = nx.DiGraph()
    graph.add_edges_from([(0x10, 0x20), (0x99, 0x98)])  # separate component
    distances = compute_distances(graph, target_addr=0x20)
    assert distances == {0x10: 1, 0x20: 0}
    assert 0x99 not in distances


def test_missing_target_raises():
    with pytest.raises(TargetMissingError):
        compute_distances(chain(0x10, 0x20), target_addr=0xDEAD)


def test_normalization():
    normalized, maximum = normalize_distances({0x10: 6, 0x20: 3, 0x30: 0})
    assert maximum == 6
    assert normalized == {0x10: 1.0, 0x20: 0.5, 0x30: 0.0}


def test_normalization_all_zero_distance():
    normalized, maximum = normalize_distances({0x10: 0})
    assert maximum == 0
    assert normalized == {0x10: 0.0}


def test_normalization_empty():
    assert normalize_distances({}) == ({}, 0)


def test_distance_prefers_smallest_when_addresses_collide():
    class Node:
        def __init__(self, addr):
            self.addr = addr

    graph = nx.DiGraph()
    a, b, target = Node(0x10), Node(0x10), Node(0x20)
    graph.add_edges_from([(a, target), (b, target)])
    distances = compute_distances(graph, target_addr=0x20)
    assert distances == {0x10: 1, 0x20: 0}
