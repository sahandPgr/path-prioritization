# ASPP — Adaptive Security-Aware Path Prioritization

ASPP is a path-prioritization heuristic for the [angr](https://angr.io/) symbolic
execution framework. It aims to reach a security-relevant target function faster than
angr's default exploration by mitigating path explosion.

**Status:** work in progress. Measured results will be added after the benchmarks run;
nothing here is a performance claim yet.

## Setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Run `python src/check_installation.py` to verify the environment.

## Project layout

```
binaries/    test ELF binary and its C source
src/aspp/    CFG analysis, scoring, state management, angr integration
benchmarks/  baseline, ASPP runner, comparison
tests/       pytest suite
results/     generated benchmark JSON
```
