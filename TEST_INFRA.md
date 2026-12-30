# Agent-EE E2E Test Suite Infrastructure

## Overview
This document describes the layout and runner of the end-to-end tests under `tests/e2e/`, written during the general-tool architecture work (`AGENTEE-571`..`577`, findings `F-01`..`F-04`, `F-09`). Most of them run on temporary directories and synthetic fixtures; they are not board runs and say nothing about board quality. The rest of the suite is under `tests/`, and the [nightly suite](docs/nightly-full-suite.md) runs all of it.

## Studio in a browser

The offline release check uses an extracted Linux bundle with an installed
KiCad toolchain and a separate Python environment with Playwright and Chromium.
Run it from the repository root with paths to the bundle and a new output folder.
The installed application uses its own launcher and system Python.

```sh
python tests/studio/installed.py "$HOME/Downloads/agent-ee-0.2.0rc1-linux-x86_64" "$HOME/studio-test"
```

On the shared host, run it through `mise run host:exec -- --timeout 75m --`
with the path to that Python. The test builds the default filter in Chromium,
checks every download against the run, opens the native views and the interactive
model, matches net totals to saved board measurements, and checks a reload.
It extracts the downloaded project into a fresh directory and repeats KiCad
ERC and DRC with zone refill and schematic parity in an isolated sandbox.
It leaves the project and screenshots inside the output directory. Pass
`--oscillator` with a fresh output folder to build the offline JSON timer and
exercise the submitted net and part list across a progress update. Use
`--open path/to/finished-board` to inspect either saved example without rebuilding it.
The check never enables a subscription.

Run `node --test tests/studio/*.test.mjs` with a recent Node.js to check
cutoff suggestions and copper map hit testing without a browser or KiCad.

For visual layout tests with fixed states, use
`uipass run --manifest tests/studio/uipass.yaml --output DIR` with a new output
directory. Those screenshots include synthetic states such as missing tools and
an interrupted build. They cannot verify an installation or qualify a board.

## Unified Test Runner

After committing, `mise run test:affected` selects unit modules against
`origin/main` and runs the integration tier when files under `tests/e2e/`
change. This includes shared fixtures and removed tests. Only top-level
test modules that still exist go to `test:strict`.

The test suite can be run via its mise task, pytest or the provided runner script:

```bash
# Host task: admission, a deadline, and the native toolchain required instead of skipped
mise run test:integration
mise run test:integration -- tests/e2e/test_tier4_scenarios.py -v

# Direct runner script
./tests/e2e/run_tests.sh

# With pytest directly
PYTHONPATH=src:tests python3 -m pytest tests/e2e/ -v

# Run a specific tier or domain
PYTHONPATH=src:tests python3 -m pytest tests/e2e/test_tier4_scenarios.py -v
PYTHONPATH=src:tests python3 -m pytest tests/e2e/test_tier3_combinations.py -v
```

## Five tiers
The files are grouped in five tiers:

1. **Tier 1: Features** (23 features in six files)
   - `test_tier1_m1_harnesses.py`: Features 1-4 (Harness & schema contracts)
   - `test_tier1_m2_checks.py`: Features 5-9 (Land pattern, checks, qualification, DFM, purpose review)
   - `test_tier1_m3_artwork.py`: Features 10-11 (Artwork isolation, no coordinator pcbnew)
   - `test_tier1_m4_placement.py`: Features 12-15 (Data-driven mechanics, seeds, MILP repair, zero acquisition constants)
   - `test_tier1_m5_completion.py`: Features 16-20 (Checkpoints, build completion, rating lineage, benchmark driver, AST checks)
   - `test_tier1_m6_m7_stages.py`: Features 21-23 (Stage confinement, KiCad staging, clean workspace)

2. **Tier 2: Boundary cases**
   - `test_tier2_boundaries_part1.py`: Boundaries for Features 1-11
   - `test_tier2_boundaries_part2.py`: Boundaries for Features 12-23

3. **Tier 3: Combinations of features**
   - `test_tier3_combinations.py`: Interactions across harnesses, qualification, artwork, placement, completion, and stage isolation.

4. **Tier 4: Workflow scenarios**
   - `test_tier4_scenarios.py`: Workflow scenarios on synthetic fixtures: a minimal 555 oscillator, an I2C sensor board, a mixed SMT/THT board, stage recovery, the typed completion pipeline and review drafts.

5. **Tier 5: Failure modes**
   - `test_tier5_adversarial.py`: Corrupted inputs, resource limits, damaged confinement views, changed candidate directories and malformed receipts in the six components.

The number of tests changes; count them with `python3 -m pytest tests/e2e/ --collect-only -q`.

## Isolation and skips
- Most tests use isolated temporary directories and synthetic fixtures (`e2e_common.py`).
- The strict Rust placement regression requires the retained native problem. Set
  `AGENT_EE_515_E2E_PROBLEM` to the original file. The end-to-end test also checks
  `build/agent545/retained-problem.json` in the current or primary checkout.
  Rust verifies its SHA-256. This private benchmark input stays out of the
  release. To test the shipped workflow on a fresh checkout, use
  `mise run test:studio` after building the engines.
- A test whose module is absent skips instead of failing. A skip is not a pass.
