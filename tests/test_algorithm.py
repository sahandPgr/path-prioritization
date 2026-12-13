import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import networkx as nx
import pytest

from aspp.algorithm import ASPPTechnique, check_stash_consistency, run_aspp
from aspp.cfg_analyzer import CFGInfo
from aspp.config import ASPPConfig

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "binaries" / "security_demo"


class FakeState:
    def __init__(self, addr: int, constraints: int = 0):
        self.addr = addr
        self.solver = SimpleNamespace(constraints=[object()] * constraints)
        self.globals = {}


class FakeSimgr:
    def __init__(self, active):
        self.stashes = {"active": list(active), "deferred": [], "found": []}


def make_cfg(normalized: dict[int, float]) -> CFGInfo:
    return CFGInfo(
        graph=nx.DiGraph(),
        target_addr=0x400,
        target_name="target",
        distances={addr: 0 for addr in normalized},
        normalized=normalized,
    )


def make_technique(**overrides) -> ASPPTechnique:
    config = ASPPConfig(
        beam_width=2,
        stagnation_threshold=1,
        stagnation_restore=1,
        adaptive_enabled=False,
        **overrides,
    )
    cfg = make_cfg({0x100: 0.9, 0x200: 0.5, 0x300: 0.1, 0x400: 0.0})
    return ASPPTechnique(config, cfg, target_addr=0x400)


def test_beam_select_syncs_stashes_and_defers_losers():
    technique = make_technique()
    states = [FakeState(addr) for addr in (0x100, 0x200, 0x300, 0x400)]
    simgr = FakeSimgr(states)

    technique._beam_select(simgr)

    kept = simgr.stashes["active"]
    deferred = simgr.stashes["deferred"]
    assert [state.addr for state in kept] == [0x400, 0x300]
    assert {state.addr for state in deferred} == {0x100, 0x200}
    assert {id(state) for state in kept}.isdisjoint({id(state) for state in deferred})
    assert {id(state) for state in kept + deferred} == {id(state) for state in states}


def test_record_current_blocks_uses_immutable_history():
    technique = make_technique()
    state = FakeState(0x123)

    technique._record_current_blocks([state])
    first = state.globals["aspp_path"]
    technique._record_current_blocks([state])
    second = state.globals["aspp_path"]

    assert first == (0x123,)
    assert second == (0x123, 0x123)
    assert first is not second


def test_after_step_moves_target_to_found_stash():
    technique = make_technique()
    target = FakeState(0x400)
    other = FakeState(0x200)
    simgr = FakeSimgr([target, other])

    technique._after_step(simgr)

    assert simgr.stashes["found"] == [target]
    assert simgr.stashes["active"] == [other]
    assert technique.found_state is target


def test_stagnation_restores_a_bounded_slice():
    technique = make_technique()
    states = [FakeState(addr) for addr in (0x300, 0x200, 0x100)]
    simgr = FakeSimgr(states)
    technique._beam_select(simgr)
    assert technique.manager.deferred_count == 1

    technique._after_step(simgr)  # first observation establishes best distance
    technique._after_step(simgr)  # no improvement -> stagnation restore

    assert technique.stagnation_restores == 1
    assert technique.manager.deferred_count == 0
    assert len(simgr.stashes["active"]) == 3
    assert technique.restore_events[0]["count"] == 1


def test_stash_consistency_detects_duplicate_object():
    state = object()
    with pytest.raises(RuntimeError):
        check_stash_consistency({"active": [state], "deferred": [state]})


def test_stash_consistency_accepts_distinct_objects():
    check_stash_consistency({"active": [object()], "deferred": [object()]})


@pytest.mark.integration
def test_aspp_reaches_same_target_input_as_baseline(tmp_path):
    baseline_path = tmp_path / "baseline.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "benchmarks" / "baseline.py"),
            "--binary",
            str(BINARY),
            "--output",
            str(baseline_path),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert completed.returncode == 0, completed.stderr[-2000:]
    baseline = json.loads(baseline_path.read_text())

    aspp = run_aspp(str(BINARY), config=ASPPConfig(max_steps=500, timeout=120))

    assert baseline["success"]
    assert aspp["success"]
    assert aspp["solution"]["x"] == baseline["solution"]["x"] == 0x1337
    assert 0 <= aspp["solution"]["y"] <= 0xFFFFFFFF
    assert aspp["exploration_rounds"] > 0
    assert aspp["expanded_states"] >= aspp["exploration_rounds"]
    assert aspp["aspp"]["cfg_blocks"] > 0
    assert aspp["aspp"]["deferred_end"] <= aspp["config"]["deferred_cap"]
    # run_aspp also calls check_stash_consistency on the real SimulationManager.
