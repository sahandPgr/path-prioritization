# ASPP — Presentation Guide

**ASPP: Adaptive Security-Aware Path Prioritization for angr**

A guide for presenting an academic research prototype. The talk tells one story: path
explosion makes default exploration expensive; ASPP ranks states with a few cheap
signals; on one controlled benchmark it reaches the target with much less work.

**Audience:** computer-engineering students who know programming and basic software
security, but who have not necessarily used angr.

**Scope and evidence:** every performance result in this guide is a median of five trials
from `results/comparison.json` or `results/sensitivity.json`, unless labeled as a raw
per-trial value or a range. The experiments use one synthetic binary on one machine.
Nothing here proves general superiority.

**How to use this guide:** every main slide has a *Key message*, short content bullets, a
suggested visual, and speaker notes. No presentation timing is prescribed. Technical
detail is kept in the Backup Slides so the main story stays readable.

---

## Slide 1 — Title and Research Objective

**Key message:** We test whether cheap state prioritization can reach a security target
faster than default exploration.

**Content**

- **Title:** ASPP — Adaptive Security-Aware Path Prioritization for angr.
- **Problem:** symbolic execution explores many paths that cannot reach the target.
- **Objective:** rank states so security-relevant paths are explored first, without
  changing angr's execution engine.
- **Research question:** on a controlled binary with a known security target, can a
  combined distance/complexity/revisit/novelty score with beam selection and adaptive
  weighting reach the target using fewer expanded states and less time than angr's
  default exploration?
- This is an academic research prototype, not production tooling.

**Visual:** title slide with a one-line pipeline:
`binary → angr → ASPP ranking → target`.

**Speaker notes:** state the scope immediately: one synthetic binary, five trials per
strategy, one machine. The claim is "faster on this benchmark", never "faster in general".

---

## Slide 2 — Symbolic Execution and Path Explosion

**Key message:** Irrelevant branches multiply work; the order in which states are explored
matters.

**Content**

- Symbolic execution treats an input as a variable rather than a concrete value.
- Each conditional branch adds a constraint and can fork a new state.
- Many irrelevant branches create the **path explosion** problem.
- Default exploration steps every active state; the available budget is finite.
- Prioritizing promising states is a way to spend that budget more effectively.

**Visual:** a small execution tree with many noise leaves and one target leaf.

```
                 entry
               /       \
           noise       noise
          /    \       /    \
      noise  noise  noise  noise
          \    /       \      \
           ...        ...   x == 0x1337
                                 |
                          security_target
```

**Speaker notes:** this is an established problem, not something ASPP invented. ASPP
does not change symbolic execution itself; it changes the order in which states are
explored. References are on the References slide.

---

## Slide 3 — The Benchmark Binary and Target

**Key message:** One real goal, surrounded by deliberate noise.

**Content**

Abridged excerpt (noise bodies shortened; the full source is the reference):

```c
int security_check(uint32_t x, uint32_t y) {
    uint32_t acc = 0x12345678u;
    for (unsigned i = 0; i < 10; i++) {
        if ((y >> i) & 1u) { /* nested noise branches */ }
        else               { /* nested noise branches */ }
    }
    if (x == 0x1337u) {
        security_target();
        return 1;
    }
    return 0;
}
```

- `x` and `y` are symbolic 32-bit inputs.
- The loop processes 10 bits of `y`; nested branches create exploration noise.
- The security target is reached only when `x == 0x1337`.
- Noise branches change exploration cost, not reachability.
- The accumulator update is branchless, and a volatile global keeps the loop from being
  optimized away.
- The loop and the check share one function because `CFGFast` does not model
  call-return edges; a separate noise function would look unreachable.
- The test binary is a Linux x86-64 ELF, analyzed by angr rather than run natively.

**Visual:** a compact CFG sketch: a loop cluster on the left, then a decision diamond for
`x == 0x1337`, then the target block.

**Speaker notes:** the source of truth is `binaries/security_demo.c`. The target condition
depends only on `x`, so different `y` witnesses are equally valid. Exact compile flags
and CFG size are in Backup B1.

---

## Slide 4 — Existing Approaches and the Research Gap

**Key message:** The ingredients are established; our contribution is the combination and
the measurement.

**Content**

| Established idea | Where it already appears |
|---|---|
| Target-directed search | angr `DirectedSearch`; CFG distance |
| Loop and revisit avoidance | angr `LoopSeer`; search heuristics in dynamic symbolic execution |
| Unique-state exploration | angr `UniqueSearch` |
| Beam search | classic heuristic search (HARPY) |
| Novelty | novelty-search literature |

- angr exposes these ideas as separate exploration techniques.
- To our knowledge, angr's built-in techniques do not combine these four signals into one
  score with a bounded frontier, a deferred stash, and stagnation-driven reweighting.
- **Our contribution:** that combination, its integration into angr, and a controlled
  empirical comparison.
- The individual components are prior art; ASPP did not invent them.

**Visual:** three-column strip: **Established** / **Our combination** / **What we
measured**.

**Speaker notes:** this slide protects academic credibility. Say explicitly that beam
search, CFG distance and novelty are not new; the engineering and the evaluation are the
new part.

---

## Slide 5 — How ASPP Works

**Key message:** ASPP is a scheduling layer; angr remains the executor.

**Content**

- **CFG analyzer:** records where blocks are and how far each is from the target.
- **Scoring:** ranks every active state with four signals.
- **Beam search:** keeps the best `K = 5` states for the next step.
- **Deferred stash:** holds the remaining states instead of discarding them.
- **Adaptive manager:** changes the weights when progress stalls.
- **angr technique:** plugs this ordering into the simulation manager.

**Visual:** a six-step loop.

```
┌───────────────────────────────┐
│ 1. Build CFG (once)           │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│ 2. Create symbolic state      │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│ 3. Score active states        │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│ 4. Keep top K, defer the rest │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│ 5. angr executes one step     │
└──────────────┬────────────────┘
               ▼
┌───────────────────────────────┐
│ 6. Check target / update /    │
│    adapt / restore → loop     │
└───────────────────────────────┘
```

**Speaker notes:** scores are computed before each step; visit history, target detection
and stagnation updates happen after it. The full twelve-step flow and pseudocode are in
Backup B1.

---

## Slide 6 — What Makes a State Promising?

**Key message:** Four cheap signals produce one priority ranking.

**Content**

```
score = 0.45·distance + 0.20·complexity + 0.15·revisits − 0.20·novelty
```

Lower is better.

| Signal | Plain meaning | Preferred |
|---|---|---|
| Distance | How far the current block is from the target in the CFG | closer |
| Complexity | How many constraints the state carries | fewer |
| Revisits | How often this block was already seen on this path | fewer |
| Novelty | Whether this block is new for this path | more novel |

- Distance receives the largest weight because it is most directly related to the goal.
- Constraint count is only a rough proxy for solver difficulty.
- Novelty is subtracted because exploring new regions is useful.
- The weights are a design choice, not learned or proven optimal.

**Visual:** the table above, plus two small labeled examples: a "promising" state near the
target with few constraints, and a "less promising" state far away with many revisits.

**Speaker notes:** exact normalization, caps, and a worked example are in Backup B2. Do not
over-interpret "complexity": it counts constraints, not real solver time.

---

## Slide 7 — Beam Search and Deferred States

**Key message:** Explore the best few, park the rest, and keep them available.

**Content**

- Each round, score all active states and continue with the top `K = 5`.
- The remaining states move to a **deferred** stash, not to the bin.
- Deferred states can return when active states run out or progress stalls.
- Restored states are re-scored in the next round; they are not guaranteed to run.
- The stash is capped at 500 states; if the cap is exceeded, the worst-scoring states
  are evicted.
- In the main experiment the cap was never reached (maximum 304 deferred), so eviction is
  covered by unit tests, not observed under load.

**Visual:** a funnel and a return path.

```
active states ──► score ──► top K=5 ──► angr step
                     │
                     └────► deferred (≤ 500) ──► restore
```

**Speaker notes:** the key distinction is "deferred" versus "discarded". Restoration is
bounded: `K` states when the active stash is empty, two states after stagnation. Internal
tie-breaking and identity checks are in Backup B3.

---

## Slide 8 — Adapting When Progress Stalls

**Key message:** If distance stops improving, shift attention toward novelty.

**Content**

- Track the best distance seen in each round.
- Four consecutive rounds without improvement count as stagnation.
- Shift a small amount of weight from distance to novelty.
- Keep the other two signals in proportion and renormalize the weights.
- When progress resumes, move gradually back toward the base weights.
- Example: distance/novelty moves from `0.45 / 0.20` to `0.35 / 0.30`, then toward
  `0.15 / 0.50` at the caps.
- Adaptation is a heuristic; it does not always improve results.

**Visual:** two stacked bars, "base weights" and "after stagnation", with the distance
segment shrinking and the novelty segment growing.

**Speaker notes:** in the recorded adaptive trial, boosts occurred at rounds 5, 9 and 13;
the cap was reached at round 17; recovery began at rounds 105–106. Detailed equations and
the event log are in Backup B3.

---

## Slide 9 — Inside angr: How ASPP Integrates

**Key message:** ASPP plugs into the simulation manager without changing angr's engine.

**Content**

- angr loads the ELF and lifts machine instructions to an intermediate representation.
- `CFGFast` builds the control-flow graph used for distance.
- A symbolic start state is created at `security_check` with symbolic `x` and `y`.
- The simulation manager stores states in stashes: `active`, `deferred`, and `found`.
- ASPP is an exploration technique: it decides which active states are stepped next.
- When a state reaches `security_target`, it moves to `found` and the solver produces a
  witness for `x` and `y`.
- The execution engine used here is VEX because Unicorn is unavailable on this machine.

**Visual:** a wrapper diagram.

```
┌──────────────────── angr ────────────────────┐
│ Project → CFG → SimulationManager            │
│                  ▲                           │
│        ASPP exploration technique (ordering) │
└──────────────────┬───────────────────────────┘
                   ▼
          found state + witness
```

**Speaker notes:** ASPP still uses angr's solver and stepping; it does not reimplement
symbolic execution. API names, stash mechanics and hook details are in Backup B4.

---

## Slide 10 — Experimental Methodology

**Key message:** Identical conditions, three strategies, five runs each.

**Content**

- **Environment:** macOS arm64, Python 3.12.16, angr 10.0.8.
- **Same conditions:** the same Linux x86-64 binary, symbolic `x`/`y`, start function,
  target, and 500-step limit.
- **Strategies:**
  1. default angr exploration,
  2. ASPP with static weights,
  3. ASPP with adaptive weights.
- **Protocol:** five trials per strategy, each in a fresh subprocess.
- **Metrics:** success, exploration time, expanded states, maximum active states, and
  memory after the run.
- Reported time is exploration time; interpreter and angr startup are excluded.
- CFG construction time is reported separately for ASPP.
- Memory is RSS after execution, not peak memory.

**Visual:** three experiment cards side by side, sharing one "fixed conditions" header.

**Speaker notes:** full metric definitions for every metric on this slide and in the results
tables are in Backup B6. Five trials give medians, not confidence intervals.

---

## Slide 11 — Main Results

**Key message:** On this benchmark, ASPP did far less work to reach the same target.

**Content**

| Strategy | Success | Exploration time | Expanded states | Max active | Memory after |
|---|---:|---:|---:|---:|---:|
| Default angr | 5/5 | 21.56 s | 12,544 | 1,346 | 899 MB |
| ASPP static, K=5 | 5/5 | 3.47 s | 1,688 | 12 | 239 MB |
| ASPP adaptive, K=5 | 5/5 | 1.10 s | 518 | 12 | 202 MB |

```
default angr   ████████████████████  21.56 s
ASPP static    ███                    3.47 s
ASPP adaptive  █                      1.10 s
```

- All five trials per strategy found the target; the extracted `x` was `0x1337`.
- The `y` witness can differ because the target condition depends only on `x`.
- Adaptive ASPP was about **19.6× faster in exploration time** and expanded about
  **24× fewer states** than default angr.
- Memory after the run was about **4.4× lower** (202 MB versus 899 MB).
- Scoring time was 0.043 s at the median, about 3.9% of adaptive exploration time.

**Visual:** the table and the time bars above.

**Speaker notes:** these are medians of five trials on one binary; do not generalize. The
end-to-end wall-clock speedup is about 8× (23.3 s to 2.9 s) because angr startup dominates
the faster runs. In percentage terms, adaptive ASPP used about 95% less exploration time
and expanded about 96% fewer states. Static ASPP was about 6.2× faster than default;
adaptive was about 3.2× faster than static. Full per-trial data is in Backup B5.

---

## Slide 12 — Sensitivity and Limitations

**Key message:** The gain is real but narrow, and parameter choice matters.

**Content**

Beam-width sensitivity, medians of a **separate** five-trial run:

| Beam width K | Static weights | Adaptive weights |
|---:|---:|---:|
| 3 | 1.350 s | 2.897 s |
| 5 | 3.303 s | 1.014 s |
| 10 | 1.388 s | 1.956 s |

- There is no monotonic "wider is better" pattern.
- Adaptive weights were fastest at `K = 5`; static weights were fastest at `K = 3` and
  `K = 10`.
- Adaptation therefore helped at `K = 5` but not at the other widths.
- This is an independent run, so its medians differ slightly from Slide 11.

**Limitations**

- One synthetic binary and five trials per configuration.
- No confidence intervals or significance tests.
- Constraint count is a weak proxy for solver difficulty.
- CFG distance is coarse and intraprocedural.
- Beam search can defer a path that would have reached the target fastest.
- Memory is RSS after execution, not peak; deferred-cap eviction was not triggered; the
  measurements use angr's VEX engine.

**Visual:** the mini-table, plus a small "scope" box listing the limits.

**Speaker notes:** this is the honesty slide. The sensitivity table is from
`results/sensitivity.json`, not from the main comparison, so never merge the two sets of
numbers. Full sensitivity metrics are in Backup B6.

---

## Slide 13 — Conclusion and Future Work

**Key message:** A small, honest proof of concept — not a general claim.

**Content**

- **Problem:** path explosion wastes the exploration budget on irrelevant branches.
- **Approach:** rank states with four cheap signals, keep the best `K`, defer the rest,
  and adapt when progress stalls.
- **Finding:** on this binary, all strategies succeeded, while adaptive ASPP was about
  19.6× faster and expanded 24× fewer states than default angr.
- **Limits:** one binary, five trials, approximate signals, no peak-memory measurement.
- **Future work:** more binaries, multiple target functions, interprocedural CFG
  distance, better solver-complexity estimation, ablation studies, and principled weight
  selection.

**Visual:** a three-step summary strip: **Problem → ASPP → Measured result**, with a
"limits" caption underneath.

**Speaker notes:** close with the scoped conclusion below, not with a claim of general
superiority.

> ASPP shows that a cheap, combined prioritization heuristic can reduce wasted
> exploration on a controlled benchmark. Whether it generalizes is an open empirical
> question.

---

## References

1. J. C. King, "Symbolic Execution and Program Testing," *Communications of the ACM*,
   vol. 19, no. 7, pp. 385–394, 1976.
   <https://doi.org/10.1145/360248.360252>
2. R. Baldoni, E. Coppa, D. C. D'Elia, C. Demetrescu, and I. Finocchi, "A Survey of
   Symbolic Execution Techniques," *ACM Computing Surveys*, vol. 51, no. 3, 2018.
   <https://doi.org/10.1145/3182657>
3. C. Cadar, D. Dunbar, and D. Engler, "KLEE: Unassisted and Automatic Generation of
   High-Coverage Tests for Complex Systems Programs," in *Proc. 8th USENIX Symposium on
   Operating Systems Design and Implementation (OSDI)*, 2008.
   <https://www.usenix.org/conference/osdi-08/klee-unassisted-and-automatic-generation-high-coverage-tests-complex-systems>
4. E. J. Schwartz, T. Avgerinos, and D. Brumley, "All You Ever Wanted to Know about
   Dynamic Taint Analysis and Forward Symbolic Execution (but Might Have Been Afraid to
   Ask)," in *Proc. IEEE Symposium on Security and Privacy (S&P)*, 2010, pp. 317–331.
   <https://doi.org/10.1109/SP.2010.26>
5. Y. Shoshitaishvili et al., "SOK: (State of) The Art of War: Offensive Techniques in
   Binary Analysis," in *Proc. IEEE Symposium on Security and Privacy (S&P)*, 2016,
   pp. 138–157. <https://doi.org/10.1109/SP.2016.17>
6. angr project, "angr documentation." <https://docs.angr.io/>; source code:
   <https://github.com/angr/angr> (accessed December 2026).
7. F. E. Allen, "Control Flow Analysis," *ACM SIGPLAN Notices*, vol. 5, no. 7, pp. 1–19,
   1970. <https://doi.org/10.1145/390013.808479>
8. J. Burnim and K. Sen, "Heuristics for Scalable Dynamic Test Generation," in *Proc.
   IEEE/ACM International Conference on Automated Software Engineering (ASE)*, 2008,
   pp. 443–446. <https://doi.org/10.1109/ASE.2008.69>
9. T. Xie, N. Tillmann, J. de Halleux, and W. Schulte, "Fitness-Guided Path Exploration in
   Dynamic Symbolic Execution," in *Proc. IEEE/IFIP International Conference on Dependable
   Systems and Networks (DSN)*, 2009, pp. 359–368.
   <https://doi.org/10.1109/DSN.2009.5270315>
10. J. Lehman and K. O. Stanley, "Abandoning Objectives: Evolution Through the Search for
    Novelty Alone," *Evolutionary Computation*, vol. 19, no. 2, pp. 189–223, 2011.
    <https://doi.org/10.1162/EVCO_a_00025>
11. B. T. Lowerre and R. Reddy, "The Harpy Speech Understanding System," in *Readings in
    Speech Recognition*, Morgan Kaufmann, 1990, pp. 576–586.
    <https://doi.org/10.1016/B978-0-08-051584-7.50053-X>
12. S. K. Cha, T. Avgerinos, A. Rebert, and D. Brumley, "Unleashing Mayhem on Binary
    Code," in *Proc. IEEE Symposium on Security and Privacy (S&P)*, 2012, pp. 380–394.
    <https://doi.org/10.1109/SP.2012.31>

---

## Backup Slides

> The following material is not part of the main talk. It supports questions about
> implementation, experimental detail, and reproducibility.

### B1 — Full Execution Flow and Pseudocode

The implementation in `src/aspp/algorithm.py` performs these steps:

1. Load the binary with `angr.Project(binary, auto_load_libs=False)`.
2. Resolve the start and target symbols.
3. Build the CFG with `CFGFast(normalize=True, data_references=True)` and convert
   `cfg.model.graph` to NetworkX.
4. Compute the shortest-path distance from every reachable block to the target.
5. Create the symbolic start state at `security_check` with `x` and `y` as 32-bit
   symbolic bitvectors.
6. Create the simulation manager and install the ASPP technique.
7. If the active stash is empty but deferred states exist, restore the best `K`.
8. Score every active state and keep the top `K = 5`; defer the rest.
9. Record the current blocks in the per-path visit history.
10. Run angr's real step on the active states.
11. If a state reached the target, move it to `found` and stop. Otherwise update the best
    distance and the stagnation counter.
12. Feed the round's best distance to the adaptive controller; if stagnation persists,
    restore two deferred states. Repeat until target, 500 rounds, timeout, or no states.

Simplified pseudocode:

```text
project  = angr.Project(binary)
cfg      = analyze(project, target="security_target")
state    = call_state(security_check, BVS("x", 32), BVS("y", 32))
simgr    = project.factory.simgr(state)
simgr.use_technique(ASPPTechnique(cfg, target))

while rounds < 500 and not complete():
    if active is empty and deferred is not empty:
        restore(best K)
    score active states
    keep top K; defer the rest
    record current blocks in path history
    angr_step(active)
    if target reached: found = state; stop
    update best distance and stagnation
    adjust weights if stagnating
    restore two states if stagnation threshold reached
```

Binary details:

- Built with `gcc -O0 -g -fno-pie -no-pie -fno-inline -fno-stack-protector`.
- The result is a Linux x86-64 ELF.
- The CFG analysis reports 20 reachable blocks and a maximum target distance of 9 edges.
- The volatile global `g_sink` prevents the loop result from being optimized away.

### B2 — Scoring Reference

For a state `s` at basic block `addr`:

```
Score(s) = wD·D(s) + wC·C(s) + wL·L(s) − wN·N(s)
```

Base weights and exact components:

| Component | Implementation | Range |
|---|---|---|
| `D` | `distance(addr) / max_reachable_distance`; if absent, `missing_distance = 1.0` | `[0, 1]` |
| `C` | `min(1, constraint_count / 32)` | `[0, 1]` |
| `L` | `min(1, prior_visits / 4)` | `[0, 1]` |
| `N` | `1.0` if unseen, else `1 / (1 + prior_visits)` | `(0, 1]` |

- Base weights: `wD = 0.45`, `wC = 0.20`, `wL = 0.15`, `wN = 0.20`.
- Weight magnitudes must be non-negative and sum to 1.0; this is validated at
  construction.
- A block that cannot reach the target is absent from the distance map and is scored at
  `1.0`; it is never given an optimistic zero.
- Distance normalization uses the largest shortest-path distance among reachable blocks,
  so a block next to the target has distance near zero.
- `prior_visits` is the number of earlier occurrences of the current block in that path's
  immutable history tuple.
- Scoring is deterministic and does not mutate constraints, state, or visit history.

Worked example (illustrative, not a measured run): a block 3 edges from the target, in a
CFG whose maximum distance is 9, with 16 constraints and 2 prior visits:

- `D = 3/9 = 0.333`
- `C = 16/32 = 0.5`
- `L = 2/4 = 0.5`
- `N = 1/(1+2) = 0.333`
- `Score = 0.45(0.333) + 0.20(0.5) + 0.15(0.5) − 0.20(0.333) ≈ 0.258`

The score is not a probability and has no absolute meaning; only the ordering of states
in the same round matters.

### B3 — Beam, Deferred Stash, and Adaptation Internals

Beam selection:

- Active states are sorted by ascending score; Python's stable sort preserves input order
  for exact ties.
- The best `K = 5` are kept; the rest are appended to the deferred list with an insertion
  sequence number.
- Deferred entries are ordered by `(score, sequence)` for deterministic restoration.
- When the deferred list exceeds 500, the best 500 survive and the remainder are evicted
  and counted.
- Restoration removes states from the deferred list and adds them to active; a state
  cannot be restored twice.
- The manager rejects duplicate object identities, and a final consistency check asserts
  that no state object appears in two stashes.

Observed in the main comparison:

| Metric | Static K=5 | Adaptive K=5 |
|---|---:|---:|
| Deferred states at end | 304 | 123 |
| Maximum deferred states | 304 | 123 |
| Evicted states | 0 | 0 |
| Stagnation-restore events | 83 | 25 |

`max_active = 12` is larger than `K = 5` because the beam bounds how many states enter a
step; after angr steps them, successor states fork before the next selection. The recorded
value is sampled after each step.

Adaptive weight update (`src/aspp/adaptive.py`):

- On stagnation, `transfer = min(0.10, current_distance − 0.10, 0.50 − current_novelty)`.
- Distance decreases and novelty increases by `transfer`; constraint and revisit weights
  are scaled so that all four weights still sum to 1.0.
- If the transfer is zero because a cap is reached, a single unchanged "already at cap"
  event is logged.
- After progress resumes, each weight moves 25% of the remaining distance toward its base
  value each round; when all weights are within `1e-9` of base, they snap back exactly.
- The technique keeps its own stagnation counter for deferred-state restoration. The
  adaptive controller keeps a separate counter for weight changes. Both use a threshold of
  four rounds, but they are independent.

Recorded adaptive trial (`results/trials/aspp-adaptive_1.json`):

| Round | Event | Distance | Constraints | Revisits | Novelty |
|---:|---|---:|---:|---:|---:|
| 0 | base | 0.45 | 0.20 | 0.15 | 0.20 |
| 5 | boost | 0.35 | 0.20 | 0.15 | 0.30 |
| 9 | boost | 0.25 | 0.20 | 0.15 | 0.40 |
| 13 | boost | 0.15 | 0.20 | 0.15 | 0.50 |
| 17 | cap reached | 0.15 | 0.20 | 0.15 | 0.50 |
| 105 | recover | 0.225 | 0.20 | 0.15 | 0.425 |
| 106 | recover | 0.28125 | 0.20 | 0.15 | 0.36875 |

The trial recorded three counted adaptations (the capped event is logged with
`changed = false`).

### B4 — angr 10 Implementation Notes

- `import angr`; claripy is bundled, so use `from angr import claripy` rather than a
  standalone PyPI install.
- `angr.Project(binary, auto_load_libs=False)` avoids loading shared libraries that are
  irrelevant to this target.
- `CFGFast(normalize=True, data_references=True)` builds the CFG; `cfg.model.graph` is a
  `SpillingCFG`, so call `.to_networkx()` before using NetworkX algorithms.
- `project.factory.call_state(addr, x, y, prototype="int security_check(unsigned int x, unsigned int y)")`
  creates the two-argument symbolic entry state.
- `claripy.BVS("x", 32)` and `claripy.BVS("y", 32)` create the symbolic inputs.
- `ZERO_FILL_UNCONSTRAINED_REGISTERS` and `ZERO_FILL_UNCONSTRAINED_MEMORY` are applied to
  both baseline and ASPP so unconstrained values stay deterministic and quiet.
- `simgr.use_technique(ASPPTechnique(...))` installs the technique.
- Inside `ExplorationTechnique.step(self, simgr, stash="active", **kwargs)`, calling
  `simgr.step(stash="active")` pops the hook and runs angr's original step.
- Stashes: `active` (candidates for the next step), `deferred` (parked states), `found`
  (target reached).
- Target detection compares `state.addr` with the rebased address of `security_target`.
- The witness is extracted with `state.solver.eval(x)` and `state.solver.eval(y)`.
- Unicorn failed to load on this machine, so angr used its VEX engine. Absolute timings
  could differ on a platform with Unicorn.
- Environment pins: angr 10.0.8, z3 5.4.1, networkx 3.7, psutil 7.2.2, pytest 9.2.0,
  Python 3.12.16.

### B5 — Raw Per-Trial Comparison

Times are exploration seconds; wall time includes the fresh subprocess; memory is RSS in
MB after the run; scoring and CFG times are in seconds.

| Strategy | Trial | Expl. s | Wall s | Rounds | Expanded | Max active | Deferred end | Mem after | Δ Mem | Scoring | CFG | x | y |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Default | 1 | 21.461 | 23.334 | 34 | 12,544 | 1,346 | 0 | 960.1 | 816.3 | 0 | 0 | 4919 | 0 |
| Default | 2 | 21.497 | 23.253 | 34 | 12,544 | 1,346 | 0 | 955.3 | 811.3 | 0 | 0 | 4919 | 0 |
| Default | 3 | 21.560 | 23.327 | 34 | 12,544 | 1,346 | 0 | 898.9 | 755.0 | 0 | 0 | 4919 | 0 |
| Default | 4 | 26.349 | 28.528 | 34 | 12,544 | 1,346 | 0 | 693.1 | 549.2 | 0 | 0 | 4919 | 0 |
| Default | 5 | 25.283 | 27.484 | 34 | 12,544 | 1,346 | 0 | 620.0 | 475.6 | 0 | 0 | 4919 | 0 |
| Static | 1 | 3.468 | 4.970 | 341 | 1,688 | 12 | 304 | 225.9 | 81.9 | 0.153 | 0.031 | 4919 | 602 |
| Static | 2 | 3.484 | 4.524 | 341 | 1,688 | 12 | 304 | 239.1 | 95.0 | 0.152 | 0.022 | 4919 | 602 |
| Static | 3 | 3.265 | 4.298 | 341 | 1,688 | 12 | 304 | 248.7 | 104.7 | 0.147 | 0.022 | 4919 | 602 |
| Static | 4 | 3.248 | 4.269 | 341 | 1,688 | 12 | 304 | 262.6 | 118.5 | 0.145 | 0.022 | 4919 | 602 |
| Static | 5 | 5.943 | 7.094 | 341 | 1,688 | 12 | 304 | 209.0 | 65.1 | 0.293 | 0.022 | 4919 | 602 |
| Adaptive | 1 | 1.099 | 3.483 | 107 | 518 | 12 | 123 | 201.7 | 64.4 | 0.043 | 0.044 | 4919 | 716 |
| Adaptive | 2 | 1.243 | 2.926 | 107 | 518 | 12 | 123 | 189.2 | 52.7 | 0.045 | 0.025 | 4919 | 716 |
| Adaptive | 3 | 1.053 | 2.936 | 107 | 518 | 12 | 123 | 203.2 | 66.5 | 0.043 | 0.034 | 4919 | 716 |
| Adaptive | 4 | 1.101 | 2.348 | 107 | 518 | 12 | 123 | 209.1 | 65.0 | 0.043 | 0.026 | 4919 | 716 |
| Adaptive | 5 | 1.022 | 2.122 | 107 | 518 | 12 | 123 | 202.0 | 59.1 | 0.042 | 0.022 | 4919 | 716 |

Derived comparisons:

- Adaptive versus default exploration time: `21.560 / 1.099 ≈ 19.6×`.
- Static versus default: `21.560 / 3.468 ≈ 6.2×`.
- Adaptive versus static: `3.468 / 1.099 ≈ 3.2×`.
- Expanded states: `12,544 / 518 ≈ 24.2×` fewer for adaptive.
- Maximum active states: `1,346 / 12 ≈ 112×` lower.
- Memory after: `898.9 / 202.0 ≈ 4.45×` lower.
- Adaptive scoring median 0.043 s is about 3.9% of its median 1.099 s exploration time.
- CFG construction ranged from 0.022 s to 0.044 s and is reported separately.

### B6 — Metric Definitions and Sensitivity Detail

| Metric | Definition |
|---|---|
| Success rate | Trials in which `security_target` was reached before the step limit or timeout |
| Median execution time (exploration time) | Median of exploration seconds across successful trials; excludes process startup, project loading, state creation, and CFG construction for ASPP |
| Execution rounds | Number of simulation-manager step rounds |
| Expanded states | Sum of active states entering each step; a state stepped in several rounds is counted each time |
| Maximum active states | Largest observed active-stash size, sampled after each step |
| Deferred states | States parked at the end of the run; zero by definition for default angr |
| Memory after | Current RSS after the run (not peak RSS) |
| Memory delta | RSS after minus RSS before, same process |
| Scoring overhead | Accumulated wall time spent inside score computation |
| CFG construction overhead | Wall time to build `CFGFast` and compute distances |

Sensitivity summary (`results/sensitivity.json`, five trials per variant):

| Variant | Success | Median (s) | Min–max (s) | Rounds | Expanded | Max active | Deferred end | Mem after (MB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| static K=3 | 5/5 | 1.350 | 1.341–1.383 | 235 | 698 | 8 | 159 | 233.4 |
| static K=5 | 5/5 | 3.303 | 3.192–3.502 | 341 | 1,688 | 12 | 304 | 250.9 |
| static K=10 | 5/5 | 1.388 | 1.372–1.399 | 77 | 720 | 20 | 137 | 223.1 |
| adaptive K=3 | 5/5 | 2.897 | 2.840–2.965 | 480 | 1,433 | 8 | 299 | 213.2 |
| adaptive K=5 | 5/5 | 1.014 | 1.006–1.032 | 107 | 518 | 12 | 123 | 209.9 |
| adaptive K=10 | 5/5 | 1.956 | 1.932–1.969 | 107 | 1,020 | 21 | 186 | 236.7 |

Per-trial exploration times in that run (seconds):

| Variant | T1 | T2 | T3 | T4 | T5 |
|---|---:|---:|---:|---:|---:|
| static K=3 | 1.383 | 1.341 | 1.348 | 1.353 | 1.350 |
| static K=5 | 3.192 | 3.303 | 3.502 | 3.303 | 3.254 |
| static K=10 | 1.372 | 1.388 | 1.399 | 1.373 | 1.388 |
| adaptive K=3 | 2.897 | 2.965 | 2.917 | 2.840 | 2.860 |
| adaptive K=5 | 1.006 | 1.006 | 1.032 | 1.014 | 1.020 |
| adaptive K=10 | 1.932 | 1.956 | 1.949 | 1.962 | 1.969 |

The sensitivity run is independent of the main comparison. The same configuration (for
example, static K=5) has slightly different medians in the two runs because of run-to-run
variation. Values from the two artifacts must not be mixed in one table.

### B7 — Unit-Test Coverage

`pytest -v` collects **45 tests**; one is a marked integration test that runs both the
baseline and ASPP on the real binary.

| Module | Tests | Focus |
|---|---:|---|
| `tests/test_adaptive.py` | 8 | threshold behavior, boost, ratio preservation, recovery, caps, invalid config |
| `tests/test_algorithm.py` | 7 | beam/stash sync, immutable history, target detection, bounded restore, identity checks, integration |
| `tests/test_cfg_analyzer.py` | 8 | distances, branches and loops, unreachable blocks, normalization, missing target |
| `tests/test_scoring.py` | 10 | formula, boundaries, missing distance, novelty, determinism, weight validation |
| `tests/test_state_manager.py` | 12 | selection, ties, eviction, restoration, duplicate rejection, no lost states |
| **Total** | **45** | |

The integration test asserts that baseline and ASPP both extract `x = 0x1337`, that the
`y` witness is in range, and that the deferred stash respects the configured cap.

### B8 — Single-Run Smoke Artifacts

Two extra files are single runs, not part of the five-trial comparison:

- `results/aspp.json`: 0.993 s exploration, 107 rounds, 518 expanded states, `x = 4919`.
- `results/baseline.json`: 21.509 s exploration, 34 rounds, 12,544 expanded states,
  `x = 4919`.

They are useful for a quick sanity check and are consistent with the medians, but the
presented medians come from `results/comparison.json`.
