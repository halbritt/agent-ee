# Matched benchmark: agent-ee against stock KRT

A small, repeatable comparison of agent-ee's placement and routing with stock
upstream KiCadRoutingTools (KRT) on real boards. The first run and its
preregistered board set are in
[`docs/benchmarks/krt-matched-2026-11-09.md`](../../docs/benchmarks/krt-matched-2026-11-09.md).

Files:

- `bench.py`: preparation, both arms, scoring and the summary table.
- `direct_route.py`: the labelled secondary router run used when
  `agent-ee place run` refuses a board (runs on the host).
- `inventory.py`: counts footprints, layers and zones for board selection.
- `boards.json`: the board set and the repositories it comes from.

No board is committed. Outputs go to
`~/.local/share/agent-ee/krt-matched-20261109/` (`KRT_BENCH_RUNS` overrides).

## Setup

```sh
mkdir -p ~/.cache/agent-ee-krt-bench/sources && cd ~/.cache/agent-ee-krt-bench
git clone https://github.com/drandyhaas/KiCadRoutingTools.git
cd KiCadRoutingTools
python3 -m venv .venv-bench
.venv-bench/bin/pip install -r requirements.txt
.venv-bench/bin/python build_router.py        # README default: prebuilt router
cd ../sources
git clone --depth 1 --filter=blob:none --sparse https://gitlab.com/kicad/code/kicad.git kicad-demos
git -C kicad-demos sparse-checkout set demos
git clone --depth 1 https://github.com/OLIMEX/ESP32-DevKit-LiPo.git
```

Both arms run on the host. agent-ee uses `AGENT_EE_KICAD_ROUTE_CHECKOUT`
when set, then its built-in engine, then installed `/opt/kicad-route` or a
sibling checkout. To check the bundled router, use
`./bin/agent-ee doctor --checks-only --router-checkout "$PWD/crates/kicad-route"`. Jobs stay
in their output directories, so native report paths remain valid. No CI image
is required.
Before each agent-ee cell, the harness verifies the selected placement binary
against this checkout's engine sources. A mismatch refuses the cell. Set
`AGENT_EE_RUST_PLANNER` to a candidate build; do not replace the shared installed
binary for a comparison. The direct-router secondary uses the product adapter's
subprocess environment, including its private router HOME; the harness keeps the
normal host environment. Each cell records host load and admission occupancy.

## Run

```sh
B=benchmarks/krt-matched/bench.py
S=~/.cache/agent-ee-krt-bench
python3 $B prep  NAME $S/<source from boards.json>   # normalize, strip, lock, unplace
python3 $B baseline NAME                             # score the unrouted input
mise run bench:matched -- route NAME                                # routing arm, both tools
mise run bench:matched -- place NAME                                # placement arm, both tools
python3 $B summary                                   # table + summary.json
# zone fallback, only for a board agent-ee refused because of its pours:
python3 $B prep NAME SOURCE --no-pours && mise run bench:matched -- route NAME --no-pours && mise run bench:matched -- place NAME --no-pours
```

Optional extras: `krt-spread NAME` routes every seed KRT's placer wrote;
`krt-judged NAME` finishes each seed KRT's placer names for judging (below);
`place NAME --tools agent-ee --seed-offset N` repeats agent-ee's search on
other seeds; `place NAME --tools agent-ee --search-b` uses the search setting
of `docs/benchmarks/placement-job-2026-10-24.md` (12 seeds, 10,000 steps,
shortlist 6).

A rerun of one side after a tool change uses the very same prepared boards as
the run it is compared with: `KRT_BENCH_RUNS=NEW python3 $B reuse NAME OLD`
copies `norm`, `route-in`, `place-in` and `prep.json` from the earlier run
directory `OLD` and checks every board against the hashes in `prep.json`;
then run `baseline`, `route --tools agent-ee` and `place --tools agent-ee`.
For stated fab rules, add `--fab-rules-revision 2` to require revision 2. Reuse
reports the revision and refuses project values that differ from the recorded
rule set. Always select a new output directory for a rerun: a repeated cell
replaces its own output directory.

`--tools krt` or `--tools agent-ee` reruns one side. `KRT_BENCH_BUDGET_S`
(default 900) is the wall-clock budget of each routing or placement run.
Each cell writes `boards/NAME/results/<arm>-<tool>.json`; logs and boards are
under `boards/NAME/runs/`, the scored copies and DRC reports under
`boards/NAME/score/`.

## Generic rules

Nothing is keyed on a board. Every rule below applies to every board.

- **Normalize**: load and save the source once with the installed pcbnew. The
  saved `.kicad_pro` (and `.kicad_dru`) are the board's own rules and are
  restored beside every output before scoring, because routers may rewrite
  the project file.
- **Routing input**: tracks, vias and teardrop zones removed; every footprint
  locked; pours, rule areas and rules kept.
- **Placement input**: locks reset to source locks + footprints without a
  netted pad + reference prefixes `J P CN CON USB H MH SW`; everything else
  piled off the board by KRT's `make_unplaced.py --keep-locked`.
- **Groups** (same groups for both placers): one group per schematic sheet,
  anchor = member with the most pads; only `name`, `anchor`, `refs`.
- **Each placer reads the groups in its own file.** A groups file built
  mechanically is not an engineer's declaration, and the file each tool reads
  says so in that tool's terms. agent-ee reads a copy in which every row
  states `"origin": "sheet"`: such a group is membership context and adds no
  cost to the search (no group term, no member-to-anchor link and, since
  AGENTEE-648, no link between its members). KRT reads the file without that key, because its reader
  refuses a key it does not know (`placement/grouping.py`, `GROUP_KEYS`).
  A key one tool needs is never added to the file the other tool reads. Each
  agent-ee cell records the origin and the pull of every group (`job_groups`).
- **KRT**: `route.py IN OUT` with no option; `check_floorplan.py
  --emit-intent` then `place_simple.py` with its default seeds (`--jobs 1`),
  keeping the first seed its `judge.json` names.
- **agent-ee**: `place run` with paths and hashes, the groups file, an intent
  holding only the schema line and a fixed pose per locked, named footprint, the
  design compiler's default search (4 clustered seeds, shortlist 4, and since
  AGENTEE-637 no step count: the engine sizes the seeds to the budget; `place
  --capped` runs the earlier default of 100,000 steps per seed), `router.checkout` and the budget. No `router.*` option.
- **Placement arm routing**: both chosen placements are stripped of copper
  and routed by the same stock KRT `route.py`. agent-ee's placement is its
  routed board when the job produced one; otherwise the placement the job
  chose (`incumbent.json`, else `best-diagnostic.json`), recorded as
  `placement_kind`.
- **Search record**: every agent-ee cell records how the placement search used
  its time (`job_search`, `engine_budget`, one `engine_seeds` row per seed with
  its steps and measured step rate) and the placement the job offers
  (`job_placement`), which a job ending `deadline` also names.
- **Versions**: every agent-ee cell records the agent-ee commit (and whether
  the tree was dirty), host execution (`ci_image: null`), and the job's own preflight record
  (engine binary hash, router commit, pcbnew and kicad-cli versions).
- **Zone fallback**: `--no-pours` removes every pour zone and reruns both
  tools; reported separately.
- **Score**: `kicad-cli pcb drc --format json --severity-all --refill-zones`,
  plus via count and track length read with pcbnew, plus wall-clock time.
  KRT outputs get a second score beside the project file KRT wrote
  (`score_tool_rules`), because KRT lowers rule minimums to what it routed.
- **Verdict** (since 2026-11-10): a cell passes when its board has 0 open
  connections and no DRC error beyond those the unrouted routing input
  already has, against the board's own rule files. Vias, track length and
  time only rank cells that pass. A finding is matched to the input's by its
  type and the items it names, without positions, so a finding the design
  carries (two pads of one footprint closer than the rule) is not charged to
  a tool, and one a tool removes earns nothing. `summary` prints the verdict
  per cell and, per arm and tool, how many boards of the chosen set pass.
  `reference as-designed` rows score the source board where it is routed.
- **Rules origin**: `summary` says for each board whether its rules come from
  the source's project file or are KiCad's defaults because the source has
  none (esp_prog and tigard in the first set). On such a board a tool that
  chooses its own widths is not lowering anyone's rules; read those rows with
  that in mind.
- **Stated fab rules** (variant, since 2026-11-11): a board whose source has
  no project file gets a second preparation under another name (`boards.json`,
  `fab_rules_boards`): `prep NAME SOURCE --fab-rules` writes the values of
  `fab-rules.json` for the board's layer count into the project file pcbnew
  made, as minimums and as the Default net class. Both tools then design to
  the same named rules. The values are the no-extra-cost fab capability as
  upstream KRT's `standard` tier states it, so KRT's own standard tier is
  legal under them. `prep --fab-rules` refuses a source that has rules of its
  own. `summary` counts these boards in their own table and names the
  revision of `fab-rules.json` each was prepared with. Revision 1 left the
  copper-to-hole clearance at KiCad's default 0.25 mm, which a stated via
  beside a stated track cannot meet on a board of three or more layers
  (0.225 mm); its results on tigard are superseded. Revision 2 states 0.2 mm,
  and `prep` now refuses a rule set that is inconsistent in that way.
- **KRT held to the board's floors** (secondary routing cell): `route NAME
  --tools krt-held` runs stock KRT with `--escalation board
  --no-fix-drc-settings`, its own options for never going below the board's
  declared minimums and not rewriting the project file. The primary KRT cell
  stays `route.py IN OUT` with no option. `place NAME --held` routes each
  tool's placement that way as well (`<tool>-then-krt-held-route`), and
  `place-held NAME` does only that for the placements of an earlier `place`.
- **KRT's label finish** (placement arm): `place_simple.py` does not move a
  label, and KRT's placement instructions end with a separate step
  (`.claude/skills/plan-pcb-placement/SKILL.md`, 3.9): tidy the reference
  labels with `py_placer/beautify_labels.py`, grade the board before and
  after with KiCad's silkscreen findings, keep the tidied board only when it
  has fewer. `place` runs that on the board KRT placed and routed and scores
  the board KRT's rule keeps, as the cell `krt-then-krt-route-labels` (and
  `krt-then-krt-held-route-labels` with `--held`). `place-labels NAME` adds
  the cells to an earlier run. Compare agent-ee, whose job moves labels
  itself, with these cells, not with the cells without the step.
- **The seeds KRT's judge would choose from** (`krt-judged NAME`, after
  `place`): KRT's placement procedure trial-routes the seeds its placer names
  in `judge.json` and keeps the one that routes best, where this benchmark
  keeps the first named. `krt-judged` routes each named seed with KRT held to
  the board's floors, runs the label finish on it and scores both boards, as
  cells of the arm `place-judged`. It bounds what that choice of seed could
  change on a board. It is not a run of the procedure.
- **Refusal**: when `place run` refuses a routing-arm board, `kicad-route run`
  is run directly with the adapter's base flags as a labelled secondary cell.

## Limits

One run per cell. Groups and the lock rule are mechanical, not an engineer's
floorplan.

Every KRT cell is KRT's scripts run once: `place_simple.py` at its default
seeds, `route.py` at its defaults or held, and the label script. KRT
documents its use as two procedures run by an AI agent
(`.claude/skills/plan-pcb-placement` and `plan-pcb-routing`), in which the
agent groups the parts by function, chooses among trial-routed seeds, plans
the routing and has a second agent verify the board. Those procedures are not
run here, so a result of this benchmark compares agent-ee with KRT's scripts,
not with KRT used as its authors intend. Quote it that way.

See the report for the limits of a specific run.
