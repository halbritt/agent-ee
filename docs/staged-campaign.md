# Opt-in staged campaign contract

AGENTEE-48/88 extends the existing repair campaign. Independent initial reviews,
central adjudication, sealed check evidence, the immutable baseline and the one
implementation writer remain the acceptance path. The owner signed off the
convergence contract with [two guards](decisions.md#convergence-contract-signed-off-with-two-guards):
a minimum retry limit of 2 and regression protection for successful `info` checks.
Tests supply executable evidence, not independent review or physical qualification.
No new generator, router or acceptance state is introduced.

Scopes without stage declarations keep their unstaged convergence projection
and progress rules. Both staged and unstaged campaigns protect successful `pass`
and `info` checks against later defects. A staged scope/2 or scope/3 adds this field:

```json
{
  "stages": {
    "schema": "agent-ee.stages/1",
    "order": ["schematic", "placement", "routing"],
    "subjects": {
      "schematic": {
        "path": "project/design.kicad_sch",
        "kind": "symbols",
        "references": ["R1", "C1"]
      },
      "placement": {
        "path": "project/design.kicad_pcb",
        "kind": "footprints",
        "references": ["R1", "C1"]
      },
      "routing": {
        "path": "project/design.kicad_pcb",
        "kind": "tracks",
        "minimum": 1
      }
    },
    "finding_retry_limit": 3
  }
}
```

This is a field fragment, not a complete scope. Every check must also declare
`stage`, for example `"stage": "schematic"`. Checks must follow stage order;
every declared stage needs at least one check. `order` is a unique subsequence
of `schematic`, `placement`, `routing`, `verification`, `fab`. The retry limit is
an integer in 2..100. Campaign configuration loading refuses a lower limit with
`finding_retry_limit must be between 2 and 100`, before creating the campaign or
running checks or agents. At least one subject must be declared; stages without a
subject use their ordinary checks after preceding gates open. All other scope
requirements and executable-coverage rules still apply.

The complete declaration participates in the immutable baseline identity.
Subjects name captured native design files, outside immutable verification
sources. Symbol and footprint subjects require nonempty unique Reference strings;
track subjects require an integer minimum in 1..1000000. Expected inventory is an
explicit owner declaration, not inferred intent or a passing parts-subset check.
Changing it requires a new baseline and fresh qualification.

## Gate evidence

Before a stage check, a networkless sandbox reads its captured native subject.
Schematic subjects require successful KiCad XML netlist export. Checks in the
same stage of one run can share that export when every required symbol was
present and the captured input files and baseline still match. Each check
retains the original export and execution log in its own directory and
evaluates its own prerequisites. Failed exports and missing symbols are
checked again. Board subjects require successful pcbnew loading.
The native inventory must agree with the
bounded text reader before an absence witness can be produced. The probe retains
its native observation and, for schematics, the raw XML netlist. Public verification
requires successful probe execution and checks these observations against the
captured inventory. It counts top-level placed symbols or footprints by explicit Reference property,
or saved straight/arc segments. Nested library definitions are not instances.
Only symbols whose matching embedded library definition has a `power` flag and
whose instance explicitly declares both `in_bom no` and `on_board no` are excluded
from physical presence. The library definition is selected by `lib_name` when
present, otherwise `lib_id`; missing or ambiguous definitions refuse classification.
A Reference starting with `#` must meet these same conditions, or the probe
refuses the disagreement. KiCad omits such references even for ordinary parts,
so agreement with the exported reference list alone cannot qualify them.
The probe also refuses ordinary non-power symbols marked no/no; KiCad still
exports these references. The disagreement leaves coverage unknown.

Eeschema and the owned [schematic emitter](schematic-emitter.md) write power
symbols and `PWR_FLAG` with `in_bom no` and `on_board no`, so a schematic with
power symbols passes the probe on those flags together with the library power flag.
Hierarchical subjects use the existing sheet-occurrence binding parser. Child
files must stay within the root schematic's project directory; occurrence
references are used instead of a reused sheet's display Reference property.
The complete inventory must agree with native export. Missing children, cycles,
escaping paths, duplicate/missing references and malformed syntax refuse probe
execution, never establish absence evidence. The parser is
bounded to 32 MiB and 128 levels. The qualified source-version set is schematic
20250114/20260306 and board 20250114/20260101/20260206; other versions remain
unknown even if the native reader accepts an empty document. This is presence extraction, not native ERC,
parity, placement suitability, connectivity or routing-quality verification.

Missing expected content produces `execution: ok`, `outcome: defect`, with
`details.reason: stage_not_reached`. Its coordinator-produced
`work/<check>/stage-subject.json` records candidate and baseline IDs, source hash,
expected inventory, observed inventory and missing content. The probe's execution,
console and output artifacts are retained. Public verification reconstructs the
witness from the captured native source and immutable declaration.

A defect in an earlier stage blocks later handlers. Later declared subjects may
still receive cheap native presence probes: absent content gets its own
`stage_not_reached` witness. When a later subject is present, or has no declaration,
its coordinator gate verdict is `ok/defect`, reason `stage_blocked`, with a witness binding the earlier
check results. It says that the gate is closed; it does not claim that the later
tool executed. An earlier failed/unknown check instead leaves later checks
`not_run/unknown`. Crashes, unsupported inputs, missing output, malformed findings,
timeouts and cancellation remain missing coverage and terminate incomplete.
Unknown tools are not relabelled as stage absence. A simulation with missing nets
or an unsupported model remains unknown once its declared stage opens.

## Progress and repair

The reducer records `earliest_failing_stage`, per-stage failed sets,
`blocked_checks`, the stage-policy identity and recurring finding identities in
each history record. Stage progress is earned only in the previously earliest
failing stage: its failed set shrinks, or the same checks fail with a strict
subset of the previous finding identities (a check without `gate_findings`
contributes its check id). A fix that does not clear its finding, or that clears
one finding while introducing another, is not progress. Clearing that stage
permits the next one. Otherwise progress requires the existing strict metric
rule applied within that active stage: comparable bounds, at least one negative
margin improves, no other negative margin worsens, and no new failed check.
Improving a later stage cannot mask an earlier stall.

All previously evaluated `ok/pass` and `ok/info` checks and nonnegative metric
bounds remain protected, including checks in completed stages. A protected check
becoming defective yields `regression`; missing coverage still terminates as
`incomplete`. Repeated captured designs,
regression, stalled progress, unresolved review claims and iteration/wall-clock
budgets retain their existing stop behavior. The configured retry limit also
stops recurring finding identities, even when their metrics improve. The first
appearance counts toward the limit, so a limit of 2 permits one repair attempt
before the same finding exhausts its budget. Deferred
`stage_blocked` verdicts and later-stage content absence do not consume the retry
count; only findings in the currently earliest failing stage consume attempts. Campaign public
verification recomputes the same projection from each retained run.

Checks may attach `details.gate_findings`:

```json
[
  {
    "check_id": "placement",
    "entity": "R1",
    "kind": "overlap",
    "suggested_fix": {"op": "move", "params": {"x_mm": 20, "y_mm": 30}}
  }
]
```

Native [ERC and placement checks](check-reference.md#erc) attach identity
findings; only placement connector-edge findings carry declaration-derived
`move`, `rotate` or `flip` hints. Other producers may be added per check.
Each finding requires nonempty `check_id`, `entity`, `kind`; `check_id` must match
its enclosing check. Duplicate entity/kind identities, unknown fields, malformed
fixes and nonfinite JSON parameters are rejected. `suggested_fix` is optional and
contains exactly a nonempty `op` and object `params`. These hints are retained on
collected coordinator findings, then exposed to the sole writer only through
accepted findings. They never apply edits, establish evidence, reset retry counts
or satisfy a criterion. Every captured proposal receives fresh checks.

## Qualification limits

[Original snapshots](../fixtures/stages/README.md) exercise empty, schematic,
placed and saved-copper presence. Tests run sandboxed presence probes, real narrow
board geometry checks and the existing campaign with a synthetic measurement
producer and scripted independent reviewer/adjudicator responses. Scripted ERC
in the transition test is explicitly not native ERC evidence. Separately, native
ERC on the schematic snapshot reports unconnected pins: that defect blocks the
present placement subject with a sealed `stage_blocked` witness and the placement
handler does not run. A real process aborting inside the check sandbox gives
`execution: failed` and leaves later stages `not_run/unknown`; the run is
incomplete. A campaign test shows an accepted finding's hint reaching the sole
writer and the writer's proposal receiving fresh checks; that hint is scripted
over a real sandboxed measurement. Existing unstaged
convergence tests also cover informational-check regression and missing coverage.

Run the stage and convergence tests from the repository root with:

```sh
AGENT_EE_REQUIRE_TOOLCHAIN=1 PYTHONPATH=src python3 -m unittest discover -s tests -p test_stages.py -v
AGENT_EE_REQUIRE_TOOLCHAIN=1 PYTHONPATH=src python3 -m unittest tests.test_convergence -v
AGENT_EE_REQUIRE_TOOLCHAIN=1 PYTHONPATH=src:tests python3 -m unittest tests.test_campaign tests.test_rung1_campaign -v
```

The scaffold test runs a checks-only native review: `erc`, `netlist`, `drc`
and `geometry` report `stage_not_reached`, and `rc-step` reports `stage_blocked`.
No check passes on that empty candidate. The checks-only result does not supply
reviewer or adjudicator acceptance.

A complete native RC ladder is unmet: these snapshots do not supply ERC-clean
connectivity, native footprint closure, schematic/PCB parity, placement acceptance,
qualified simulation or a sealed fabrication-package gate. The production scaffold
and routing writer constraints remain separate lanes. The writer prompt limits work to the earliest
failing stage; arbitrary writer investigative commands are not a stage-specific
OS allowlist. Coordinator-run steps honor the same gate: a staged campaign's step plan holds
only the earliest failing stage's [implementation steps](stage-receipts.md#campaign-integration),
and the [placement adapter](placement-adapter.md) runs only on placement turns. When steps are declared,
the retained writer prompt lists all steps and their write paths, identifies the scheduled steps, and
reserves their stages for coordinator execution. A writer change to a scheduled step's output is
refused as `writer_step_output_edit` before any step runs. The writer can prepare other mutable inputs
or return a no-op summary. The owner sign-off above does not establish a complete
native generation rung.

The ordered scheduler changes the identity of `checks.py`, which the existing
passive-corner contract pins as its parser module. Requalification compared the
changed source with the assigned baseline: only `run_checks` changed; RC value
extraction, deck production, simulation parsing and the corner model were unchanged.
The native corner corpus reran complete control/defect/zero-tolerance ensembles,
independent analytical endpoint comparisons, partial/corrupt output and identity
failure boundaries in the pinned image before refreshing the shipped qualification
record. Existing electrical expectations and tests were preserved. This numerical
requalification supplies no physical validation or owner acceptance.
