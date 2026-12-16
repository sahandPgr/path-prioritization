# ASPP — Adaptive Security-Aware Path Prioritization

ASPP is a path-prioritization heuristic for the [angr](https://angr.io/) symbolic
execution framework. It tries to reach a security-relevant target function faster than
angr's default exploration by mitigating **path explosion**.

This is a university presentation project on a small synthetic binary, not a production
tool. Every performance number below was measured on this machine and is stored in
`results/`; nothing is extrapolated or invented.

---

## 1. Overview

Symbolic execution explores many feasible paths through a binary. When irrelevant
branches multiply the state space ("path explosion"), a breadth-first strategy can spend
most of its time on states that cannot possibly reach the security-relevant target.

ASPP combines four cheap signals into a per-state score, keeps only the best `K` states
per round (beam search), defers the rest, and temporarily shifts weight toward novelty
when the search stalls.

The demo target `binaries/security_demo` contains:

- `security_check(uint32_t x, uint32_t y)`: reaches `security_target()` only when
  `x == 0x1337`.
- A 10-step loop over bits of `y` with unrelated nested branches **before** the check.
  Those branches cannot affect reaching the target, but they multiply the explored state
  space.

The noise loop is deliberately in the same function as the check because `CFGFast` does
not model call-return edges; a separate function would have no CFG path to the target.

---

## 2. Scoring

For a state `s` at basic block `addr`:

```
Score(s) = 0.45·D(s) + 0.20·C(s) + 0.15·L(s) − 0.20·N(s)
```

Lower is better. Weight magnitudes sum to 1.0.

| Term | Meaning | Range |
|---|---|---|
| `D` | Normalized CFG shortest-path distance from the current block to the target | `[0, 1]`; unreachable → `1.0` (worst case, never a fake `0`) |
| `C` | `min(1, constraint_count / 32)` | `[0, 1]` |
| `L` | Loop/revisit penalty: `min(1, prior_visits / 4)` | `[0, 1]` |
| `N` | Novelty: `1.0` for an unseen block, `1/(1+prior_visits)` otherwise | `(0, 1]` |

`C` is a **weak proxy** for solver difficulty: it ignores constraint structure and
nonlinearity. Two states with the same constraint count can differ greatly in solver
cost.

Visit history is stored per path as an immutable tuple in `state.globals`, so successors
inherit it without shared mutable state. Scoring never mutates constraints or state.

### Adaptive weights

If the best normalized distance does not improve for `stagnation_threshold` rounds
(default 4):

1. transfer up to `0.10` from distance to novelty, capped by `min_distance=0.10` and
   `max_novelty=0.50`;
2. keep constraint and revisit weights in their original relative proportion and
   renormalize all weights to sum to 1;
3. log the before/after weights and reason.

When progress resumes, interpolate back toward the base weights by `recovery_rate=0.25`
per round. Repeated stagnation can boost again within the caps.

---

## 3. Architecture

```
binaries/security_demo.c     synthetic target + its compiled Linux ELF
src/check_installation.py    environment smoke test
src/aspp/
  config.py                  weights, beam/cap/adaptive settings, validation
  cfg_analyzer.py            CFGFast → NetworkX → per-block distances to target
  scoring.py                 pure D/C/L/N scoring and score breakdown
  adaptive.py                stagnation detection, boost/recovery, event log
  state_manager.py           beam selection, deferred stash, cap eviction, restore
  algorithm.py               ASPPTechnique + run_aspp() orchestration
  experiment.py              shared project/state setup for baseline and ASPP
benchmarks/
  baseline.py                plain simgr.step() control
  run_aspp.py                ASPP CLI
  compare.py                 3 strategies × N trials
  sensitivity.py             beam width × static/adaptive
tests/                       pytest unit + integration tests
results/                     local generated JSON artifacts (gitignored)
```

### How the technique plugs into angr

`ASPPTechnique` subclasses `angr.ExplorationTechnique`. angr installs its `step` hook on
the `SimulationManager` via `use_technique()`. Inside the hook:

1. score active states (ascending score = better);
2. keep the top `K=5`, move the rest to a `deferred` stash;
3. call `simgr.step(stash="active")`, which pops the hook and runs angr's original step;
4. record newly visited blocks, detect the target, update stagnation/weights;
5. after stagnation, restore a bounded slice (default 2) from `deferred`.

The deferred stash is capped at 500 states by default; when full, the worst-scoring
deferred states are evicted. Stash moves are checked for duplicate state objects so a
state is never active twice or silently lost.

---

## 4. Setup

Target: macOS (Apple Silicon), Python 3.12, project-local venv. The analysis target is a
Linux x86-64 ELF because angr lifts Linux ELF semantics most directly; the binary is not
meant to run natively on macOS.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e . --no-deps
python src/check_installation.py
```

`requirements.txt` lists only `angr`, `networkx`, `psutil`, `pytest`. Do **not** install
standalone `claripy`: angr 10 bundles it, and the old PyPI package conflicts with angr's
`z3-solver==5.4.1.0`. `requirements-lock.txt` is the full frozen environment.

### Rebuild the test binary

Docker is used to cross-compile from macOS. On this machine Docker was unavailable, so
Podman (Docker-compatible) was used with the same arguments; either works:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/work -w /work gcc:13-bookworm \
  gcc -O0 -g -fno-pie -no-pie -fno-inline -fno-stack-protector \
  -o binaries/security_demo binaries/security_demo.c
file binaries/security_demo   # ELF 64-bit LSB executable, x86-64
```

---

## 5. Running

```bash
# Default angr control
python benchmarks/baseline.py

# ASPP (writes results/aspp.json)
python benchmarks/run_aspp.py --beam-width 5 --max-steps 500 --stagnation-threshold 4

# Static weights (no adaptation)
python benchmarks/run_aspp.py --no-adaptive

# Full comparison: 3 strategies × 5 trials (about 3 minutes)
python benchmarks/compare.py --trials 5

# Optional beam-width sensitivity: 6 variants × 5 trials (about 90 seconds)
python benchmarks/sensitivity.py
```

Every run records the binary, start/target addresses, step limit, timeout, weights, and
strategy in its JSON result.

### Run with Docker

The image builds the Linux x86-64 demo binary from source, so it works on any Docker
platform (Intel or Apple Silicon/ARM via emulation) without a local Python setup.

```bash
docker build -t aspp .

# Smoke test
docker run --rm aspp

# Run ASPP benchmark (optionally save results locally)
docker run --rm -v "$PWD/results:/app/results" aspp \
  python benchmarks/run_aspp.py --beam-width 5 --max-steps 500 --stagnation-threshold 4

# Full comparison
docker run --rm aspp python benchmarks/compare.py --trials 5

# Run tests
docker run --rm aspp pytest -q
```

---

## 6. Tests

```bash
pytest -v                       # 45 tests, ~26 s (includes one real integration test)
pytest -m "not integration"     # fast unit tests
```

Coverage includes scoring and boundaries, missing/unreachable CFG nodes, loop/novelty,
adaptive stagnation/recovery, beam selection, deferred cap eviction, bounded restoration,
stash identity consistency, target detection, and an integration test where real baseline
and real ASPP both extract `x = 0x1337`.

---

## 7. Measured results

Environment: macOS arm64, Python 3.12.16, angr 10.0.8. Source: local
`results/comparison.json` generated by `python benchmarks/compare.py --trials 5`
(5 trials per strategy, fresh subprocess each, same step limit; result artifacts are gitignored).

| Strategy | Success | Median time | Min–max | Rounds | Expanded | Max active | Deferred end | Memory after | Memory delta |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| angr-default | 5/5 | **21.560 s** | 21.461–26.349 | 34 | 12,544 | 1,346 | 0 | 898.9 MB | 755.0 MB |
| ASPP static K=5 | 5/5 | **3.468 s** | 3.248–5.943 | 341 | 1,688 | 12 | 304 | 239.1 MB | 95.0 MB |
| ASPP adaptive K=5 | 5/5 | **1.099 s** | 1.022–1.243 | 107 | 518 | 12 | 123 | 202.0 MB | 64.4 MB |

All solutions extracted `x = 0x1337` (4919). The `y` witness differs because the target
depends only on `x` (`0x0` baseline, `0x25a` static, `0x2cc` adaptive).

On this binary:

- adaptive ASPP was **~19.6× faster** at the median than default angr;
- it expanded **~24× fewer states** (518 vs 12,544);
- its process memory after the run was **~4.4× lower** (202 MB vs 899 MB);
- static ASPP was ~6.2× faster than baseline, and adaptive was ~3.2× faster than static.

Scoring overhead was measured, not assumed: adaptive scoring took a median **0.043 s**
(~3.9% of its 1.099 s exploration time), and CFG construction took **0.022–0.044 s**
(reported separately as `cfg_seconds`). Baseline rounds are expensive (~0.63 s/round
because ~1,346 states are stepped); ASPP rounds are cheap (~0.01 s/round with ~12 states).

### Beam-width sensitivity

Source: local `results/sensitivity.json` generated by `python benchmarks/sensitivity.py`
(5 trials per variant, separate run from the table above; medians differ slightly from
run-to-run noise; result artifacts are gitignored).

| Variant | Success | Median | Rounds | Expanded | Max active | Deferred | Memory |
|---|---:|---:|---:|---:|---:|---:|---:|
| static K=3 | 5/5 | 1.350 s | 235 | 698 | 8 | 159 | 233 MB |
| static K=5 | 5/5 | 3.303 s | 341 | 1,688 | 12 | 304 | 251 MB |
| static K=10 | 5/5 | 1.388 s | 77 | 720 | 20 | 137 | 223 MB |
| adaptive K=3 | 5/5 | 2.897 s | 480 | 1,433 | 8 | 299 | 213 MB |
| **adaptive K=5** | 5/5 | **1.014 s** | 107 | 518 | 12 | 123 | 210 MB |
| adaptive K=10 | 5/5 | 1.956 s | 107 | 1,020 | 21 | 186 | 237 MB |

There is **no monotonic “wider is better” trend**. K=5 was chosen before the sensitivity
run and happens to be best for adaptive weights here; static weights preferred K=3/K=10.
This is one small binary, not a general rule.

---

## 8. Limitations and honest threats to validity

- **Constraint count is a weak proxy.** It does not capture constraint structure,
  nonlinearity, or actual solver time.
- **CFG distance is coarse and intraprocedural.** `CFGFast` lacks call-return edges, and
  distance is measured in basic blocks. The test binary had to keep the noise loop in the
  same function; a real binary may need a richer interprocedural distance.
- **Beam search can discard the fastest path.** Deferred states are not deleted, but
  keeping only `K` states per round changes the search order and can deprioritize the
  winning path. Static ASPP needed 341 rounds here, showing sensitivity to weights.
- **One synthetic binary, five trials per strategy.** Timing is noisy on a laptop; no
  confidence intervals or significance tests. Do not generalize these speedups.
- **Deferred-cap eviction was not exercised by the benchmark.** Max deferred in the final
  comparison was 304 (< 500); eviction is covered by unit tests, not measured under load.
- **Memory is RSS before/after**, not true peak RSS. Subprocess isolation makes the
  before/after values reasonably comparable.
- **ASPP pays a setup cost the baseline does not** (CFG construction). It is small here
  and is reported separately rather than hidden.
- **Unicorn is unavailable** on this macOS/Python build; angr falls back to VEX, which is
  what these measurements use. A platform with Unicorn could shift absolute timings.
- **Not production software.** Benign academic demo; no exploit payloads.

---

## 9. Established vs. proposed vs. measured

- **Established:** symbolic execution, path explosion, `CFGFast`, beam search, novelty
  and loop heuristics appear in the literature and in angr's own exploration techniques.
- **Our proposed combination:** CFG-distance + constraint-count + revisit penalty +
  novelty, with adaptive reweighting and a capped deferred stash, wired into angr.
- **What we actually measured:** the numbers in §7, on one small binary, with 5 trials.
  They support the hypothesis *on this benchmark*; they do not prove general superiority.

---

## 10. Compatibility notes (angr 10)

- `from angr import claripy` (not `import claripy`); claripy is bundled.
- `cfg.model.graph` is `SpillingCFG`; call `.to_networkx()` before NetworkX algorithms.
- `ExplorationTechnique.step(self, simgr, stash="active", **kwargs)`; calling
  `simgr.step()` inside the hook runs the original step through angr's hook stack.
- `call_state(..., prototype=...)` is used explicitly for the two-argument start state.
- Pins: angr 10.0.8, z3-solver 5.4.1.0, networkx 3.7, psutil 7.2.2, pytest 9.2.0.
