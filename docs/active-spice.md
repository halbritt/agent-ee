# Captured active-device SPICE checks

`active_spice` is separate from `rc_transient`. It accepts explicitly captured
subcircuit models and runs native ngspice transient and AC analyses against the
preceding native KiCad XML export. It does not discover models, infer model pin
order or replace missing active parts with ideal devices.

The [owned control scope](../fixtures/active-spice/control.scope.json) is a
complete declaration. Its amplifier model is synthetic, written for software
regression tests, and is **not vendor qualification**. Its schematic uses an
owned five-terminal amplifier symbol with explicit package pin numbers. The
accompanying board records the same components/nets but is unrouted, with
abstract pads; it is not a layout or fabrication fixture. Only the schematic
netlist and simulation checks are declared.

## Declaration

Use `params.contract: "active-spice/1"` and an explicit `dialect` of `ngspice`
or `ngspice-ps` (PSpice compatibility, including [continuous switches](#continuous-pspice-switches)).
`netlist_check` must identify an earlier successful native `netlist` check for
the same candidate. `ground_net` selects one actual native net as SPICE zero;
all other nets receive generated identifiers, with a retained reverse map.
`temperature_c` is explicit and finite, above absolute zero and at most 1000 C.
This software range does not qualify a component's temperature range.

`model_files` lists the complete captured model closure, including nested
includes. Each populated non-passive component needs an `active_parts` entry:

- `model_file`: one file in that immutable list containing the actual header;
- `subcircuit`: the actual, unambiguous `.SUBCKT` name;
- `pin_map`: native symbol pin number to exact formal terminal token.

The mapping must cover **every native symbol pin and every formal exactly once**.
The generated X instance follows header order, never map or pin-number order.
Different pins on the same native net are valid. Missing/disconnected/NC pins,
missing symbol inventories and partial multi-unit bindings are unsupported.
No omitted-pin or automatic multi-channel decomposition contract is provided.
The handler reads the complete native `libparts` pin inventory directly from
retained XML; it does not depend on optional connectivity pin-metadata additions.
Duplicate native connections are refused. Known native R/C/L symbols use actual
positive scalar values; connectors, virtual power symbols and DNP parts are
explicitly inventoried as excluded. All other populated components need models.

`sources` declares voltage sources with unique safe `id`, native
`positive_net`/`negative_net` and finite `dc_v`. Optional positive
`ac_magnitude_v` sets a zero-phase AC excitation. An optional `step` declares
`initial_v`, `final_v`, nonnegative `delay_s` and positive `rise_s`; initial
voltage must equal DC bias. This is a finite-rise, piecewise-linear step, not an
instantaneous mathematical discontinuity. Supply names do not imply voltages.

A voltage source can declare `current_limit` with all three fields:
`source_a`, `sink_a`, and `resistance_ohm`. Currents must be finite and nonnegative,
at least one must be positive, and resistance must be finite and positive.
Delivered current is `(command_voltage - terminal_voltage) / resistance_ohm`,
clamped between `-sink_a` and `source_a`. Zero sink current models a supply that
cannot discharge the output; zero source current models a load that cannot
back-power it. DC, step and AC values command the internal ideal source; the
actual terminal voltage includes resistance drop and current limiting. All
parameters are explicit engineering test conditions, not inferred power-supply
specifications. Omitted `current_limit` preserves the original ideal source.

Optional `current_sources` declare loads with unique `id` (distinct from voltage
source IDs), native `positive_net`/`negative_net` and finite `dc_a`. SPICE
current flows from the positive net through the source, so a positive `dc_a`
from an output to ground sinks load current. An optional `step` has
`initial_a` (equal to `dc_a`), `final_a`, `delay_s` and `rise_s`, with the same
finite-rise piecewise-linear meaning as a voltage step. Current sources carry no
AC excitation.

`analyses` has unique safe IDs (`models` and `version` are reserved) and at
least one measurement per analysis:

| Kind | Analysis fields | Supported measurement |
| --- | --- | --- |
| `transient` | Positive `step_s < stop_s`, at most one million nominal intervals | `observable: "voltage"` with `at_s`; `"voltage_change"` (value at `to_s` minus value at `from_s`); `"voltage_minimum"`/`"voltage_maximum"` over `from_s < to_s`. Explicit `positive_net`/`negative_net`, times in the simulated interval, `unit: "V"` |
| `ac` | `sweep: "dec"`, integer `points_per_decade` from 1 to 10000, positive `start_hz < stop_hz`, at most one million samples | `observable: "transfer_magnitude"`, explicit `output_positive_net`/`output_negative_net` and `input_positive_net`/`input_negative_net`, `at_hz` in the sweep, `unit: "V/V"` |
| `dc` | `source` names a declared voltage source; finite `start_v < stop_v`; integer `points` from 2 to 100001 | `observable: "voltage"` with `at_v`, or `"voltage_change"` (value at `to_v` minus value at `from_v`). Explicit `positive_net`/`negative_net`, sweep values in the interval, `unit: "V"` |

A DC sweep replaces the named source's DC value with the linear grid
`start_v + i * (stop_v - start_v) / (points - 1)`. Each retained sweep sample
must match its grid value to within 1e-9 of the span, and measurements use the
declared grid. Window extremes are taken over the linear interpolant, that is,
the window ends plus the retained samples inside it. Their accuracy between
samples depends on the declared resolution. The final transient sample must
match `stop_s` to within 1e-9 relative, and `stop_s` is then a valid time for a
measurement.

Measurement names are unique across the check. At least one finite `min` or
`max` creates a criterion; reversed limits are refused. Unbounded measurements
must explicitly set `informational: true`. An all-informational check returns
`info`, not `pass`.

[Role-keyed templates](spice-templates.md) can generate `sources`,
`current_sources` and `analyses` from a captured library, reference
architecture, targets and interface contract. A `template` object replaces
those fields, and unparseable values make measurements unsupported, never
substituted.

## Model containment and supported dialect

All roots and transitive dependencies must appear in `model_files`, be captured
with matching SHA-256, and have literal relative paths without traversal or
symlinks. That entire list becomes immutable baseline files under scope/2, even
when someone tries to list a model in campaign `mutable_inputs`. Undeclared
includes are refused before ngspice. Limits are 64 files, 2 MB combined model
text and include depth 16. Include cycles and repeated include expansion are refused. This bounds captured
model input, not every possible nonlinear solver cost; the normal run deadline
and per-invocation 600-second timeout also apply.

Full comment lines may contain non-ASCII vendor text. Before parsing and
staging, those bytes become literal ASCII escapes such as `\x96`; active
statements remain strictly ASCII. Original captured bytes and their hashes stay
unchanged, and the model manifest separately binds the staged files.
Comment encodings cannot introduce directives or logical newlines.

The initial dialect accepts ASCII `.SUBCKT`, `.ENDS`, `.MODEL`, `.PARAM`, and
captured `.INCLUDE` outside subcircuits, plus R/C/L, literal DC V/I, E/F/G/H,
D/Q/J/M/S and X device statements. Supported `.MODEL` types are D, NPN, PNP,
NJF, PJF, NMOS, PMOS, R/RES, C, SW and VSWITCH. E/G VALUE and TABLE expressions
may use V/I, abs, sqrt, exp, ln/log/log10, pow/pwr, min/max, limit, if,
sin/cos/tan/tanh. Unknown functions, model types and directives are refused;
this is not arbitrary PSpice or arbitrary behavioral-model support.
Duplicate model names in the same scope and explicit diode `level` selectors
are refused: ngspice can silently select a definition or fall back for unknown
diode levels. Diode models use the native default level only. Native
ngspice must still accept and solve the qualified model's device syntax.

`.ENDS` may be bare or name the open subcircuit, as many vendor libraries
write it. Other directives need their arguments, and a directive word after a
statement's first token, including through a continuation (`.ends` then
`+ .control`), is refused.

Continuations and directive case are normalized for validation. Only the
copies supplied to ngspice have their include paths, comment encodings and
continuous PSpice switches adjusted. Alternate comment delimiters, quoted
expressions, `.LIB` sections, `.FUNC`, encrypted models, XSPICE/code models,
file-driven sources, user control blocks, analyses, measurements and termination
commands are unsupported. File-reading/output keywords and unrecognized function
calls are refused. Only the coordinator supplies the control script, executable
arguments, generated net IDs, numeric source declarations and output paths.
`ngspice -n -b` disables startup-file loading and runs in the existing networkless
sandbox, with validated staged models mounted read-only. No new dependency or
sandbox network permission is needed.

### Continuous PSpice switches

For `ngspice-ps`, an S device whose VSWITCH model specifies `Von` or `Voff`
uses the [logarithmic switch curve in the ngspice manual](https://ngspice.sourceforge.io/docs/ngspice-47-manual.pdf#page=200).
Some native switch implementations [substitute the wrong resistance](benchmarks/ngspice-inverse-switch-2026-10-24.md)
when `Ron` exceeds `Roff`. Exchanging the two labels can also lose a
microohm endpoint. The coordinator writes this curve directly as a current
source in the staged model, with a 1 TΩ load across the control pins.

1. Compute `t = (Vcontrol - Voff) / (Von - Voff)` and clip it to the range 0 to 1.
2. Set `f = t² (3 - 2t)`. Resistance is `Roff^(1 - f) × Ron^f`.
3. Divide the voltage across the two switched terminals by that resistance.

The thresholds can run in either direction and must differ. Both resistances
must be positive. The defaults are 1 Ω on, 1 MΩ off, 1 V on and 0 V off.
Use literal values or static parameter expressions in braces. The simulator
evaluates model parameters in their original scope. Delay fields and extra
instance options are unsupported. SW and hysteretic VT/VH switches still
use native ngspice, as do models in the plain `ngspice` dialect.

To inspect a run, compare the captured file under `inputs/` with the copy
under `work/<check>/models/`. The result flags the conversion and the model
manifest gives the original and generated hashes. User models still cannot
supply behavioral B devices.

## Measurements and evidence

Each analysis has its own deck, sole coordinator control script, execution,
stdout/stderr, log and binary raw trace. Model/source hashes, generated hashes,
formal-header locators, native pin inventory, component UUID/sheet identity,
explicit pin-to-net-to-node bindings, exclusions and tool hash/version are
retained. These artifacts use the existing coordinator seal and witness gates.

The parser validates real/complex raw shape, vector names/types, finite samples,
strictly increasing time/frequency and complete declared analysis intervals.
Raw files are bounded to 128 MB and eight million point-variable pairs.
Time-domain samples use linear interpolation. AC samples interpolate real and
imaginary voltages linearly in frequency, then compute the magnitude of the
**complex differential output/input ratio**. Zero input denominators and
out-of-trace queries are malformed, not gain measurements. Choose sweep density
and transient step appropriate to an independently established error envelope;
interpolation does not certify accuracy between samples. The owned RC fixture's
100 Hz point is on the declared logarithmic grid, and its finite-rise transient
is compared with an independent analytic RC response with an explicit tolerance.

All analyses must finish before any metrics can pass. Missing models/maps,
unsupported dialect, or unsafe includes yield `unsupported/unknown`; unavailable
or wrong-candidate prerequisites yield `not_run/unknown`; solver errors yield
`failed/unknown`. Otherwise, simulator warnings and diagnostics reporting ignored,
unrecognized, unsupported, substituted, replaced, reset, clamped or out-of-range
semantics yield `unsupported/unknown` before measurement extraction. The check
examines the native log and stdout/stderr; no warning is qualified as harmless
under this contract. Logs and any produced raw trace remain evidence, but no
partial metrics or measurement record are emitted. This does not certify
arbitrary parameter semantics that ngspice changes without a diagnostic.
Missing/invalid traces or measurements yield
`malformed/unknown`. Timeout/unavailable/interrupted retain normal execution
semantics. Complete valid metrics are judged by the existing coordinator margin
and calibration functions. Complete bound violations are `ok/defect` and still
need sealed, mapped witnesses for accepted defects. Owner review remains
separate from implementation and peer review.

The [container](container.md) also qualifies its own ngspice 47 switch
correction against 20 independent operating points. Local active checks use
the continuous switch model above. The native tests exercise an RC transient,
DC sweeps and the AC slope through a loaded control port. Other models and
simulator builds need their own qualification.

These checks establish only declared conditions using supplied models. Effects
absent from model coverage, tolerances, thermal behavior, PCB parasitics, EMC,
noise, faults, startup and hardware performance remain untested unless separately
modeled and checked. Manufacturer provenance does not establish model accuracy
or redistribution rights. Third-party models/designs must remain outside the
repository until the owner authorizes publication. The committed synthetic model
does not satisfy vendor-model acceptance by itself.

## Vendor model qualification

`scripts/qualify_vendor_spice.py` qualifies one captured vendor op-amp model
against the owned control circuit without bringing the vendor bytes into the
repository. A manifest (`agent-ee.vendor-spice-manifest/1`) names the vendor,
part and source, maps every model file's relative path to its SHA-256, and
declares the subcircuit, the explicit map from the owned symbol pins (3 IN+,
2 IN-, 7 V+, 4 V-, 6 OUT) to header formals, the supplies (default +/-15 V) and
the dialect. Pin order is never inferred.

```sh
PYTHONPATH=src python3 scripts/qualify_vendor_spice.py MANIFEST MODEL_DIR --out NEW_PRIVATE_DIR
```

`MODEL_DIR` is resolved once and read exactly once. Before any file is copied,
every component of the resolved `MODEL_DIR` is opened from `/`, each relative to
its already-open parent with `O_PATH | O_DIRECTORY | O_NOFOLLOW`, and those
root and ancestor descriptors stay open for the whole closure. Each declared
file is then opened relative to the pinned root descriptor (never by pathname),
every component of its relative path with `O_NOFOLLOW`, so a link anywhere on
the path refuses instead of being followed. The file is read once into a
private read-only `snapshot/` under the output directory, then every component
name is looked up again in its pinned parent and must still be the same
unlinked directory or file, and the hash of exactly the copied bytes is
compared with the manifest. The root and its ancestors are checked against
their original device and inode before and after every file and once more
before the closure is accepted, so a model root renamed and replaced between
copies, by a link or by a lookalike directory with identical bytes, refuses. A
missing, linked, non-regular or changed file
(including one whose inode, size or modification time moves while it is
copied), or an ancestor directory renamed, replaced or linked while the closure is
read, refuses; the partial snapshot is removed and no receipt is written. The parse and every scenario are
derived from that verified snapshot only; each scenario source rechecks the
snapshot bytes, so a later change to the live directory cannot reach a run. The
closure is parsed with the same `capture_models` policy as the check; a refused
closure (unsupported dialect, non-ASCII text, unsafe directive) or a pin map
whose formals differ from the actual header is recorded as unqualified with the
reason, and no scenario runs. Otherwise six real active_spice runs go through
capture, the native netlist, sandboxed ngspice and the evidence seal:

| Scenario | Mutation | Required status |
| --- | --- | --- |
| `control` | none: follower of the owned 10 kohm / 100 nF low-pass | `ok/pass` against the owned bounds around the analytic response (63.2 mV at 1 ms, 0.847 V/V at 100 Hz) |
| `seeded` | 10 kohm changed to 100 kohm | `ok/defect` |
| `missing_model` | a second populated part without a model | `unsupported/unknown` |
| `invalid_formal` | pin 3 mapped to a nonexistent formal | `unsupported/unknown` |
| `unsafe_directive` | `.control` block appended to a copy of each root model | `unsupported/unknown`, before any ngspice invocation |
| `solver_failure` | a second, conflicting supply source | `failed/unknown` |

After each run the candidate snapshot is reverified and its captured
`design/vendor/` hashes are compared with the verified hashes and recorded as
the scenario's `model_binding`. The `unsafe_directive` roots must equal the
verified bytes plus exactly the declared appended `.control` block (its hash and
the mutated roots are recorded); every other file and scenario must equal the
verified bytes. The model is qualified only if every scenario returns exactly
its required status and binds the verified bytes; an unbound capture is never
credited, even when its status matches. The receipt
(`agent-ee.vendor-spice-receipt/1`) records the manifest and model hashes,
header locator, metrics, deck hashes, ngspice hash, each scenario's model
binding and evidence-seal hash; it contains no model text. The private output
directory does keep copies of the model in `snapshot/` and inside each run and is never a
publication artifact. Qualification covers only these declared conditions at
the declared supplies and 25 C; it says nothing about the model's accuracy
elsewhere; the bounds exercise a unity-gain follower at low frequency only.

[`fixtures/active-spice/vendor-qualifications.json`](../fixtures/active-spice/vendor-qualifications.json)
is the tracked record: hashes and receipt hashes only. A `qualified` entry needs
model file hashes and a receipt hash; an `unqualified` entry needs a reason. The
TI OPA197 capture behind the AGENTEE-19 scenario report is recorded as
unqualified: its bytes, hashes and receipts were not retained, so the report
cannot be rerun or bound. Publication of vendor files stays behind AGENTEE-118.

## Scope/3 coverage

The executable-coverage audit validates the active-SPICE declaration and its
preceding native netlist prerequisite, freezes every declared model file, and
counts only measurements with explicit bounds toward acceptance coverage.
Informational-only analyses cannot satisfy an acceptance requirement. Native
connectivity, complete populated-device bindings, include closure and solver
behavior still require runtime verification; the static audit does not certify
a model or its applicability.
