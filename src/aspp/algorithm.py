"""ASPP integration with angr.

`ASPPTechnique` is a custom `ExplorationTechnique`. angr installs its `step`
hook on the SimulationManager; inside the hook we score and beam-select the
active stash, then call `simgr.step()` again, which pops our hook and runs the
real `SimulationManager.step()`.

Per-path visit history is stored as an immutable tuple in `state.globals`, so
successor states inherit it without shared mutable state.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Any

import angr

from .adaptive import AdaptiveWeightController
from .cfg_analyzer import CFGInfo, analyze
from .config import ASPPConfig
from .experiment import (
    Inputs,
    load_project,
    make_initial_state,
    portable_path,
    rss_mb,
    symbol_address,
)
from .scoring import score_state
from .state_manager import BeamStateManager

PATH_KEY = "aspp_path"


def check_stash_consistency(stashes: Mapping[str, Sequence[Any]]) -> None:
    """Raise if the same state object appears in more than one stash."""
    seen: set[int] = set()
    for name, states in stashes.items():
        for state in states:
            if id(state) in seen:
                raise RuntimeError(f"state appears in multiple stashes at {name!r}")
            seen.add(id(state))


def _path(state: angr.SimState) -> tuple[int, ...]:
    path = state.globals.get(PATH_KEY, ())
    return path if isinstance(path, tuple) else tuple(path)


class ASPPTechnique(angr.ExplorationTechnique):
    """Beam search with CFG-distance scoring and adaptive novelty weighting."""

    def __init__(
        self,
        config: ASPPConfig,
        cfg: CFGInfo,
        target_addr: int,
    ) -> None:
        super().__init__()
        self.config = config
        self.cfg = cfg
        self.target_addr = target_addr

        self.manager = BeamStateManager(config.beam_width, config.deferred_cap)
        self.adaptive = (
            AdaptiveWeightController(
                base=config.weights,
                stagnation_threshold=config.stagnation_threshold,
                novelty_boost=config.novelty_boost,
                max_novelty=config.max_novelty,
                min_distance=config.min_distance,
                recovery_rate=config.recovery_rate,
            )
            if config.adaptive_enabled
            else None
        )
        self.weights = config.weights

        self.rounds = 0
        self.expanded_states = 0
        self.max_active_states = 0
        self.max_deferred_states = 0
        self.scoring_seconds = 0.0
        self.found_state: angr.SimState | None = None
        self.best_distance: float | None = None
        self.stagnation_rounds = 0
        self.stagnation_restores = 0
        self.restore_events: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ setup
    def setup(self, simgr: angr.SimulationManager) -> None:
        for stash in ("deferred", "found"):
            if stash not in simgr.stashes:
                simgr.stashes[stash] = []
        for state in simgr.stashes.get("active", []):
            if PATH_KEY not in state.globals:
                state.globals[PATH_KEY] = ()

    # ------------------------------------------------------------------- hook
    def step(self, simgr: angr.SimulationManager, stash: str = "active", **kwargs):
        if stash != "active":
            return simgr.step(stash=stash, **kwargs)

        self.setup(simgr)
        if not simgr.stashes[stash] and self.manager.deferred_count:
            self._restore(simgr, self.config.beam_width, reason="active empty")
        if not simgr.stashes[stash]:
            return simgr

        self._beam_select(simgr)
        if not simgr.stashes[stash]:
            return simgr

        self.rounds += 1
        self.expanded_states += len(simgr.stashes[stash])
        self._record_current_blocks(simgr.stashes[stash])

        # Pop our hook and run the real SimulationManager.step().
        simgr.step(stash=stash, **kwargs)

        self._after_step(simgr)
        return simgr

    def complete(self, simgr: angr.SimulationManager) -> bool:
        if self.found_state is not None:
            return True
        return not simgr.stashes.get("active") and not self.manager.deferred_count

    # -------------------------------------------------------------- internals
    def _beam_select(self, simgr: angr.SimulationManager) -> None:
        started = time.perf_counter()
        scored: list[tuple[angr.SimState, float]] = []
        for state in simgr.stashes["active"]:
            path = _path(state)
            visited = {state.addr: path.count(state.addr)}
            breakdown = score_state(
                state,
                state.addr,
                self.cfg,
                visited,
                config=self.config,
                weights=self.weights,
            )
            scored.append((state, breakdown.total))

        selection = self.manager.select(scored)
        self.scoring_seconds += time.perf_counter() - started

        simgr.stashes["active"] = list(selection.kept)
        simgr.stashes["deferred"] = self.manager.deferred_states()
        self.max_deferred_states = max(self.max_deferred_states, len(simgr.stashes["deferred"]))
        self.max_active_states = max(self.max_active_states, len(simgr.stashes["active"]))

    @staticmethod
    def _record_current_blocks(states: list[angr.SimState]) -> None:
        for state in states:
            state.globals[PATH_KEY] = _path(state) + (state.addr,)

    def _after_step(self, simgr: angr.SimulationManager) -> None:
        for state in list(simgr.stashes["active"]):
            if state.addr == self.target_addr:
                simgr.stashes["active"].remove(state)
                simgr.stashes["found"].append(state)
                self.found_state = state
                self.max_active_states = max(self.max_active_states, len(simgr.stashes["active"]))
                return

        distances = [
            distance
            for state in simgr.stashes["active"]
            if (distance := self.cfg.normalized_distance(state.addr)) is not None
        ]
        round_best = min(distances) if distances else None

        if round_best is not None and (
            self.best_distance is None or round_best < self.best_distance
        ):
            self.best_distance = round_best
            self.stagnation_rounds = 0
        else:
            self.stagnation_rounds += 1

        if self.adaptive is not None:
            self.weights = self.adaptive.observe(self.rounds, round_best)

        if (
            self.stagnation_rounds >= self.config.stagnation_threshold
            and self.manager.deferred_count
        ):
            self.stagnation_rounds = 0
            restored = self._restore(
                simgr,
                self.config.stagnation_restore,
                reason=f"stagnation at round {self.rounds}",
            )
            if restored:
                self.stagnation_restores += 1

    def _restore(self, simgr: angr.SimulationManager, limit: int, reason: str) -> list[angr.SimState]:
        restored = self.manager.restore(limit)
        if restored:
            simgr.stashes["active"].extend(restored)
            simgr.stashes["deferred"] = self.manager.deferred_states()
            self.restore_events.append(
                {"round": self.rounds, "count": len(restored), "reason": reason}
            )
            self.max_deferred_states = max(self.max_deferred_states, len(simgr.stashes["deferred"]))
            self.max_active_states = max(self.max_active_states, len(simgr.stashes["active"]))
        return restored

    # ---------------------------------------------------------------- results
    def metrics(self) -> dict[str, Any]:
        return {
            "rounds": self.rounds,
            "expanded_states": self.expanded_states,
            "max_active_states": self.max_active_states,
            "max_deferred_states": self.max_deferred_states,
            "deferred_end": self.manager.deferred_count,
            "evicted_states": self.manager.evicted_count,
            "restored_states": self.manager.restored_count,
            "stagnation_restores": self.stagnation_restores,
            "scoring_seconds": round(self.scoring_seconds, 3),
            "best_distance": self.best_distance,
            "weights": self.weights.as_dict(),
            "adaptation": self.adaptive.as_dict() if self.adaptive else None,
            "restore_events": self.restore_events,
        }


def run_aspp(
    binary: str,
    config: ASPPConfig | None = None,
    start_function: str = "security_check",
    target_function: str = "security_target",
) -> dict[str, Any]:
    """Run ASPP once and return a JSON-serializable result."""
    config = config or ASPPConfig()
    memory_before = rss_mb()
    total_started = time.perf_counter()

    project = load_project(binary)
    start_addr = symbol_address(project, start_function)
    target_addr = symbol_address(project, target_function)

    cfg_started = time.perf_counter()
    cfg = analyze(project, target_name=target_function)
    cfg_seconds = time.perf_counter() - cfg_started

    state, inputs = make_initial_state(project, start_function=start_function)
    state.globals[PATH_KEY] = ()
    simgr = project.factory.simgr(state)

    technique = ASPPTechnique(config, cfg, target_addr)
    simgr.use_technique(technique)

    exploration_started = time.perf_counter()
    timed_out = False
    while technique.rounds < config.max_steps:
        if time.perf_counter() - exploration_started > config.timeout:
            timed_out = True
            break
        if technique.complete(simgr):
            break
        simgr.step(stash="active")

    exploration_seconds = time.perf_counter() - exploration_started
    check_stash_consistency(simgr.stashes)
    found = technique.found_state
    solution = inputs.evaluate(found) if found is not None else None

    metrics = technique.metrics()
    return {
        "strategy": "aspp",
        "binary": portable_path(binary),
        "config": {
            "start_function": start_function,
            "start_addr": hex(start_addr),
            "target_function": target_function,
            "target_addr": hex(target_addr),
            "beam_width": config.beam_width,
            "stagnation_threshold": config.stagnation_threshold,
            "deferred_cap": config.deferred_cap,
            "max_steps": config.max_steps,
            "timeout_seconds": config.timeout,
            "adaptive_weights": config.adaptive_enabled,
            "base_weights": config.weights.as_dict(),
        },
        "success": found is not None,
        "timed_out": timed_out,
        "exploration_seconds": round(exploration_seconds, 3),
        "cfg_seconds": round(cfg_seconds, 3),
        "time_seconds": round(time.perf_counter() - total_started, 3),
        "exploration_rounds": technique.rounds,
        "expanded_states": metrics["expanded_states"],
        "max_active_states": metrics["max_active_states"],
        "active_states_end": len(simgr.stashes["active"]),
        "deadended_states": len(simgr.deadended),
        "errored_states": len(simgr.errored),
        "memory_before_mb": round(memory_before, 1),
        "memory_after_mb": round(rss_mb(), 1),
        "solution": solution,
        "aspp": {
            "cfg_blocks": cfg.block_count,
            "cfg_max_distance": cfg.max_distance,
            "deferred_end": metrics["deferred_end"],
            "max_deferred_states": metrics["max_deferred_states"],
            "evicted_states": metrics["evicted_states"],
            "restored_states": metrics["restored_states"],
            "stagnation_restores": metrics["stagnation_restores"],
            "scoring_seconds": metrics["scoring_seconds"],
            "best_distance": metrics["best_distance"],
            "final_weights": metrics["weights"],
            "adaptations": metrics["adaptation"]["adaptations"] if metrics["adaptation"] else 0,
            "adaptation_events": metrics["adaptation"]["events"] if metrics["adaptation"] else [],
            "restore_events": metrics["restore_events"],
        },
    }


def _main() -> None:  # pragma: no cover - convenience for manual runs
    import json

    print(json.dumps(run_aspp("binaries/security_demo"), indent=2))


if __name__ == "__main__":  # pragma: no cover
    _main()
