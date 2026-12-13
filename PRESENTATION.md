# ASPP — 10-Minute Presentation Outline

**Audience:** university course. **Goal:** explain the problem, the proposed heuristic,
and report honestly what was measured on one small binary.

**Golden rule for the talk:** say “on this binary, in these five trials” — never “ASPP is
faster” as a general claim.

---

## Slide 1 — Title and one-sentence claim (0:15)

**ASPP: Adaptive Security-Aware Path Prioritization for angr**

> “Can a cheap state-scoring heuristic reach a security-relevant target faster than
> angr’s default exploration, without hiding the cases where it does not?”

Speaker note: state up front that this is a synthetic-binary demo, not production tooling.

---

## Slide 2 — Symbolic execution and path explosion (1:05)

- Symbolic execution explores feasible paths; each branch forks states.
- Irrelevant branches multiply the state space: the “path explosion” problem.
- Default breadth-first exploration can spend its budget on states that cannot reach the
  target.
- Visual: one state splitting into a tree, with the target on one branch.

**Established technique** — say this is a known problem, not something we invented.

---

## Slide 3 — The demo target (0:55)

- `security_check(x, y)` reaches `security_target()` only when `x == 0x1337`.
- Before that check: a 10-iteration loop over bits of `y`, with unrelated nested branches.
- These branches cannot affect reaching the target but multiply states.
- Binary: Linux x86-64 ELF, compiled `-O0 -fno-pie -fno-inline`; angr simulates it.
- Why in one function: `CFGFast` has no call-return edges, so a separate noise function
  would have no CFG path to the target.

Numbers to quote: default angr reaches the target in 34 rounds but expands **12,544**
states and peaks at **1,346** active states.

---

## Slide 4 — What already exists (0:40)

**Established techniques** (name them as prior art):

- CFG-based distance / target-directed search.
- Beam search to bound the active frontier.
- Novelty and loop/revisit heuristics.
- angr’s own `ExplorationTechnique` hook mechanism.

**Our proposed combination:** put all four signals into one score, add adaptive
reweighting under stagnation, and keep displaced states in a capped deferred stash.

---

## Slide 5 — ASPP scoring (1:05)

```
Score(s) = 0.45·D + 0.20·C + 0.15·L − 0.20·N      (lower is better)
```

- **D:** normalized CFG distance to target; unreachable → 1.0, never a fake 0.
- **C:** normalized constraint count — explicitly a **weak** proxy for solver difficulty.
- **L:** revisit/loop penalty.
- **N:** novelty of the current block; subtracted because higher is better.
- Per-path visit history is an immutable tuple; scoring never mutates constraints.

Speaker note: the weights are a design choice, not learned or proven optimal.

---

## Slide 6 — Beam search, deferred states, adaptation (1:05)

- Each round: score active states, keep top **K = 5**, move the rest to `deferred`.
- Deferred stash is capped at **500**; worst-scoring states are evicted when full.
- Active empty → restore best deferred states. Stagnation → restore a bounded slice
  (default 2).
- Stagnation (`>= 4` rounds without a better D): shift up to 0.10 from D to N, keep C:L
  ratio, renormalize, log the change.
- Progress resumes → interpolate back toward base weights.
- Identity checks: a state is never in two stashes; `run_aspp` asserts this every run.

---

## Slide 7 — Experimental protocol (0:40)

- Same binary, same symbolic `x`/`y`, same `call_state` start, same target, same
  `--max-steps 500`.
- Three strategies:
  1. default angr (`simgr.step()`),
  2. ASPP with static base weights,
  3. ASPP with adaptive weights.
- **5 trials each**, fresh subprocess per trial.
- Metrics: success, time, rounds, expanded states, active/deferred counts, RSS before/after,
  adaptation events.
- Artifacts committed: `results/comparison.json`, `results/sensitivity.json`.

---

## Slide 8 — Measured results (1:30)

| Strategy | Success | Median | Expanded | Max active | Memory after |
|---|---:|---:|---:|---:|---:|
| default angr | 5/5 | 21.560 s | 12,544 | 1,346 | 899 MB |
| ASPP static K=5 | 5/5 | 3.468 s | 1,688 | 12 | 239 MB |
| ASPP adaptive K=5 | 5/5 | **1.099 s** | **518** | 12 | **202 MB** |

- All runs extracted `x = 0x1337`.
- Median speedup vs default: **~19.6×**; static vs default **~6.2×**; adaptive vs static
  **~3.2×**.
- Expanded states: **~24× fewer**; memory after: **~4.4× lower**.
- Scoring overhead: **0.043 s** (~3.9%); CFG setup **0.02–0.04 s**, reported separately.

Speaker note: these are medians of five trials on one laptop; variability was
21.46–26.35 s for default and 1.02–1.24 s for adaptive.

---

## Slide 9 — Sensitivity and overhead (0:50)

| Variant | Median | Rounds | Expanded |
|---|---:|---:|---:|
| static K=3 | 1.350 s | 235 | 698 |
| static K=5 | 3.303 s | 341 | 1,688 |
| static K=10 | 1.388 s | 77 | 720 |
| adaptive K=3 | 2.897 s | 480 | 1,433 |
| adaptive K=5 | **1.014 s** | 107 | 518 |
| adaptive K=10 | 1.956 s | 107 | 1,020 |

**Honest observation:** no monotonic “wider is better” trend. K=5 was chosen *before*
this run. Static weights preferred K=3/K=10. One binary, so do not generalize.

---

## Slide 10 — Limitations and threats to validity (0:55)

- Constraint count ignores constraint structure and nonlinearity.
- CFG distance is coarse and intraprocedural; call-return edges are missing.
- Beam search can deprioritize the path that would have been fastest.
- Single synthetic binary, five trials, no confidence intervals.
- Deferred-cap eviction was not triggered (max deferred 304 < 500); only unit-tested.
- Memory is RSS before/after, not peak.
- Unicorn was unavailable; results use angr’s VEX engine.
- **Conclusion:** results support the hypothesis *on this benchmark*, not general
  superiority.

---

## Slide 11 — Future work and close (0:40)

- More binaries (real-world ELF, multiple target functions) and more trials.
- Interprocedural CFG distance or call-aware target reachability.
- Better solver-difficulty signal than constraint count (e.g. measured solve time or
  constraint features).
- Ablate each scoring term; learn weights instead of choosing them.
- Test eviction under memory pressure with larger binaries.

**Close:** “ASPP is a small, honest demonstration that combining cheap static and dynamic
signals can reduce path explosion on a controlled benchmark — with clear limits.”

---

## Backup slides (if asked)

- angr 10 pitfalls: bundled claripy; `SpillingCFG.to_networkx()`; `step` hook semantics;
  `call_state(prototype=...)`.
- Raw per-trial table from `results/comparison.json`.
- Stash-consistency invariant and the 45-test suite (`pytest -v`).

---

## Three claims to keep separate

| Kind | Example |
|---|---|
| **Established** | Symbolic execution suffers path explosion; beam search and CFG-distance heuristics exist. |
| **Our combination** | D+C+L−N scoring with adaptive reweighting and a capped deferred stash inside an angr technique. |
| **Measured here** | 21.560 s → 1.099 s median on `security_demo`, 5 trials, fixed configuration. |
