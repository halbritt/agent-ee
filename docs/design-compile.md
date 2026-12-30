# Compile a design statement

`agent-ee design` is the general path from explicit circuit and board decisions to
a captured engineering build. For requirements text, use the bounded
[`agent-ee design generate` loop](design-generate.md). Design text generation is
performed via `agent-ee design generate`; `agent_ee.generate` is an internal
module (not a root CLI command), and `generate.py` remains an internal driver.

```sh
agent-ee design capture fixtures/design-examples/i2c-sensor.json --out captures/i2c
agent-ee design compile fixtures/design-examples/i2c-sensor.json \
  --captures captures/i2c --out bundles/i2c
agent-ee build run bundles/i2c/build-plan.json --out runs/i2c
```

Use new output directories. Capture needs local KiCad libraries
(default `/usr/share/kicad`, override with `--kicad-root`). Supplier capture
also needs network access. [Hand assembly](#hand-assembly) works offline. The
[footprint rule check](#footprints-against-the-boards-fabrication-rules) also
needs `pcbnew` and `kicad-cli` in the native sandbox. Compile needs neither
network nor a native KiCad process. Native builds need the documented
[build runtime](build-workflow.md), including its router and placement engine.
In this campaign, run native jobs through `native-admit`; the retained run script
in the evidence directory records the exact production image and mounts.

## Statement format

The schema is `agent-ee.design/1`. The complete examples are
[`i2c-sensor.json`](../fixtures/design-examples/i2c-sensor.json) and
[`555-oscillator.json`](../fixtures/design-examples/555-oscillator.json).
Unknown fields are refused.

| Field | Design decision |
| --- | --- |
| `name` | Short project identifier, also used for native filenames. |
| `requirement_prefix` | 1–16 uppercase ASCII letters/digits, beginning with a letter; used for generated source requirement IDs. |
| `intent` | One paragraph describing the design and its limits. |
| `board` | `width_mm`, `height_mm`, `thickness_mm` (1.2 or 1.6), `copper_layers` (2), `max_component_height_mm`. |
| `assembly` | Omit for supplier capture. Use `"hand"` to specify parts by value and footprint for [hand assembly](#hand-assembly). |
| `parts` | Object keyed by reference. Each part has `value`, `lib_id`, `footprint`, `group` and optional `connector: {rows, columns}` and `thickness_fit`. Supplier capture also requires `lcsc` and accepts `datasheet: {url, sha256}` (see [Datasheet sources](#datasheet-sources)) and `cpl_registration` (below). Surface mount or through hole comes from the native footprint attribute. |
| `nets` | Object mapping each net name to a list of `REF.PIN` strings. Names have no native `/` prefix. Each net needs at least two physical terminals. |
| `no_connects` | List of `REF.PIN` strings. Every symbol pin needs one net or a no-connect entry. |
| `power_flags` | Unique net names that need virtual `PWR_FLAG` symbols. |
| `ground` | The declared ground net; currently `GND`. A virtual GND symbol supplies its native power name. |
| `connectors` | List of `{reference, edge, position_mm, inset_mm, rotation_deg, insertion}` plus `local_mating_axis` for `through_edge`. Edges are `top`, `right`, `bottom`, `left`; insertion is `from_top` or `through_edge`. `position_mm` is measured from the edge's start corner along its direction. Seen from the front, the edges run clockwise: `top` starts at the top-left corner and runs east, `right` starts at the top-right corner and runs south, `bottom` starts at the bottom-right corner and runs west, and `left` starts at the bottom-left corner and runs north. Rotations are multiples of 90 degrees and are normalized modulo 360. |
| `decoupling` | List of `{capacitor, device, supply, return, max_distance_mm}` with optional positive `max_loop_mm`. Each pair is `[DEVICE.PIN, CAPACITOR.PIN]`; both endpoints must share a net. Generates locked local copper and a final native [loop check](decoupling-loops.md). |
| `groups` | List of `{name, anchor, title}`. Members come from the parts' `group` fields. |
| `plane` | `{net, layer}`; choose a declared net and `F.Cu` or `B.Cu`. |
| `functional` | Nonempty list of `{text, witnesses}`. Each requirement needs independent topology witnesses. |
| `rc_transient` | Optional [passive step response](#passive-step-response) checked by ngspice against the native netlist. |
| `electrical_roles` | Authored differential-bus and off-board-control bindings for the existing bias checks; see below. Optional for existing design files; required from the `design generate` author. |
| `bench` | Nonempty list of physical follow-ups. These remain physical obligations, separate from executable file checks. |
| `diff_pairs` | Optional list of declared differential pairs `{positive, negative}` with optional `intra_pair_match` and `impedance`; see [Differential pairs](#differential-pairs). Omitted means no pair handling. |
| `placement` | Optional `{budget_s, seeds, steps_per_seed}`; defaults are 600 seconds and 4 seeds. Without `steps_per_seed` each seed runs for its share of the budget; with it, for at most that many steps. |
| `mechanics` | Optional `{access_owners, packages}`; see below. Omitted means no declared body/access model. |
| `markings` | Optional list of visible silkscreen labels; see Board text below. |
| `currents` | Optional object mapping a declared net to `{current_ma}`, its continuous current in mA; see Declared currents below. Omitted means every net keeps the Default width. |

## Hand assembly

Set `"assembly": "hand"` on the design and omit `lcsc`, `datasheet` and
`cpl_registration` from every part. Use footprints with stock models installed
under the local KiCad `3dmodels` directory. Capture copies the referenced models,
symbols and footprints and runs the footprint rule check. The compiler makes the
models portable with `${KIPRJMOD}/3dmodels` references. No supplier service, model
download or language model is needed to build a hand-written design this way.

The Studio starter uses this mode. To change its circuit beyond the form controls,
copy the bundle's `inputs/design.json`, edit it and run the capture, compile and
build commands above with the edited file and fresh output directories.
The [hand assembly BOM](fab-export.md#hand-assembly) lists what to fit by
reference, nominal value and footprint. Choose actual parts and verify their
ratings, tolerances, pinout and mechanical fit before assembly. Stock, supplier
placement angles and assembly service compatibility remain unchecked.

## Passive step response

The optional `rc_transient` object defines an ideal source, an output and
voltage limits at specific times. Net names use the design's spelling.
Ground comes from `ground`. For example, the default starter has a 10 kΩ
series resistor and 100 nF to ground, giving a nominal time constant of 1 ms.

```json
{
  "input_net": "IN",
  "output_net": "OUT",
  "step_v": 1,
  "stop_ms": 6,
  "measurements": [
    {"name": "one_tau", "at_ms": 1, "min": 0.62, "max": 0.64},
    {"name": "five_tau", "at_ms": 5, "min": 0.99, "max": 1.00}
  ]
}
```

The build derives the ngspice circuit from the exported native XML netlist.
The source rises from 0 V to `step_v` in 1 ns. The check accepts supported
passive R, L and C symbols with plain SPICE values and ignores connectors and
virtual power symbols. Each measurement needs a unique name, a positive time
through `stop_ms` and finite voltage bounds. The simulated output has no external
load. Check the real source, load and component tolerances on the bench.

## Electrical roles

Declare both `differential_buses` and `offboard_controls`. Each is a list; use
`[]` only when no such roles apply. The compiler reports empty or omitted role
coverage as not checked. Existing design files without this field still compile.
New generation requests an explicit declaration and returns an omission to the
author within the existing attempt and time limits.

`differential_buses` selects the RS-485/RS-422 idle-bias rule only. Do not
include CAN, LVDS or USB pairs. `positive` means the line intended to idle high,
which the rule checks for a pull-up; `negative` idles low and needs a pull-down.
Determine these roles from the transceiver pin definitions, not A/B names alone.
This differs from `diff_pairs`, which declares physical routing constraints and
can describe other bus types without selecting an idle-bias rule.

Each declared RS-485/RS-422 bus has `id`, `positive`, `negative`, `rail`, `ground`, and
`transceiver: {reference, part_number}`. Each terminal is `{reference, pin}`,
with a string pin number. For example, for the designer's declared pin roles:

```json
{
  "differential_buses": [{
    "id": "bus", "positive": {"reference": "U1", "pin": "6"},
    "negative": {"reference": "U1", "pin": "7"},
    "rail": {"reference": "U1", "pin": "8"},
    "ground": {"reference": "U1", "pin": "5"},
    "transceiver": {"reference": "U1", "part_number": "SP3485EN-L/TR"}
  }],
  "offboard_controls": [{
    "id": "enable", "connector": {"reference": "J1", "pin": "5"},
    "ic": {"reference": "U1", "pin": "3"}, "net": "DE",
    "expected_bias": "pulldown", "ground": {"reference": "U1", "pin": "5"}
  }]
}
```

Off-board controls here are static inputs such as enable or reset, not serial
data or clock lines. An off-board control needs `id`, `connector`, `ic`, `net`,
`expected_bias`, and
an explicit `ground` terminal for `pulldown` or `rail` for `pullup`. Its connector
must appear in `connectors`; `net` names the IC terminal's declared net, without
the native `/` prefix. The connector terminal is descriptive context: the rule
does not verify its
signal path to the IC. A series resistor can separate the two nets.
All terminals must belong to the authored circuit. The compiler preserves these
as design-author interpretations, not owner or verified datasheet bindings.

The compiled review selects the existing `diff-bus-failsafe-bias/1` and
`offboard-control-default-state/1` rules over the native netlist. Their severity
is unchanged: missing bias produces warnings. Generation attempt and benchmark
reports retain those warnings, including the check, card and affected role.
Warnings also enter author feedback when a failed attempt returns to the author;
an otherwise accepted attempt is not retried solely for a warning. This path
supplies no verified
internal-bias or true-failsafe facts, so such a device may need a separate
datasheet-facts review to resolve a warning. The checks do not establish bias
voltage margins, buffering, transient tolerance, simulation or hardware behavior.
An empty declaration cannot establish that the author identified every applicable
role. Inspect the retained bindings and coverage limitations with the results.

## Declared currents

Declare the continuous current of each net that carries one. Compile derives the
net's minimum track width and the build routes and checks the net at that width.

```json
"currents": {"SOURCE_12V": {"current_ma": 1000}, "LOAD_12V": {"current_ma": 1000}}
```

`current_ma` is a positive number of at most 30000 (the fit's range). Net names
with a declared current use only letters, digits and underscores, at most 56
characters. The router matches netclass patterns as globs and cannot bind an
escaped `+`, `.` or `-`; such a name is refused with `[tool_gap]`. A current on a
member of a declared [differential pair](#differential-pairs) is also refused
with `[tool_gap]`: the router draws a pair at its diff-pair width, which a
current-derived width does not set yet.

The width comes from the existing IPC-2152 generic-chart fit in
[net constraints](net-constraints.md#track-width-from-current), with this basis:

| Basis | Value and source |
| --- | --- |
| Current | The declared `current_ma` (`design.json` `/currents/<NET>/current_ma`). |
| Copper | The thinnest copper layer of the fab profile's stackup (`fab-profile.json` `/stackup/layers`): 1 oz, 0.034798 mm for the packaged JLC profile. |
| Temperature rise | 10 °C. The tool had no default, so this value is agent-selected (AGENTEE-582, 2026-11-03): a conservative rise for continuous-current traces, and the value of the tool's existing net-constraint example. It is not an owner, datasheet or fabricator limit. |
| Result | The width rounded up to 0.001 mm: 1000 mA gives 0.288 mm, 2000 mA gives 1.012 mm. |

Compile writes:

- `net-constraints.json`: the `agent-ee.net-constraints/1` document, one class
  `CURRENT_<NET>` per declared net.
- `project/<name>.kicad_pro`: each class, with a literal `netclass_patterns`
  entry for its net. The class copies the Default values and routes at the
  larger of the derived width and the Default track width, so a small current
  never narrows a net. The router reads this class width.
- `project/<name>.kicad_dru`: a native `track_width (min …)` rule per class,
  after the fab profile's plated-hole rule, which stays first and unchanged. The
  record keeps both the profile rules' hash (`template_rules_sha256`) and the
  composed file's. Native DRC reports a narrower track under it. The rule has no cited source
  declaration, so constraint provenance grades that finding advisory; the final
  check below is the gate.
- `net-constraints.record.json`: the record, with a `basis` per class: the
  current, rise, copper, method and width, and the sources of the current, rise
  and copper.
- A Manufacturing requirement (`DELIV-2`, or `DELIV-3` with `markings`) that
  states each net's current and width. It and `DELIV-1` bind the final
  `geometry` check (`copper-width/1`) to the record, so every routed track and
  arc of the net is held to its derived minimum.

Nets without a declared current get no class, pattern or rule, and a statement
without `currents` compiles to the same bundle as before.

The current is per net: every track and arc of the net is held to its minimum,
including a branch that carries little of it, such as a sense connection. Vias,
zones, pads and pours are outside the width rule.

Validation refuses one case, before any placement: **local copper narrower than
the width.** Generated decoupling copper is no wider than the smaller dimension
of its narrower land, so a decoupling leg on a net whose derived width exceeds
that land is refused, with both terminals named:

```text
Design refused:
- decoupling[0].supply: generated local copper on SIGNAL is at most 1 mm wide (the narrower land of R1.1 and R2.1), below the 1.012 mm its declared 2000 mA needs (IPC-2152 generic-chart fit, 10 C agent-selected temperature rise, thinnest copper of fab profile jlcpcb-2layer-1oz); select parts whose lands are at least that wide, or lower the declared current if the requirement allows it
```

Whether a routed track of the derived width reaches each land is decided only by
the final check on the routed board. Compile adds an advisory, never a refusal,
for a land that no straight track of that width reaches from its centre along
the router's eight directions while keeping the fab profile's minimum clearance
(0.1 mm) from the part's lands on other nets. A route with bends can still reach
such a land. Advisories go to the `warnings` of `design-compile-report.json` and
to standard error. Lands are modelled exactly for rectangles, rounded
rectangles, ovals and circles; a chamfered or trapezoid land is taken as a
containing rectangle, and a footprint with a custom land gets no advisory.
Other parts are placed later, so a narrow passage between parts is found by the
final check only.

When the router narrows a net anyway (its power neck-down near a crowded land),
the final check fails and its summary names the net, the declared current, the
recorded minimum and the narrowest routed width. The design loop passes each
failed check's summary to the author.

## Differential pairs

Declare a differential pair in `diff_pairs`. A net name alone does not make a
pair: without `diff_pairs`, the board routes with no pair handling.

```json
"diff_pairs": [
  {"positive": "USB_P", "negative": "USB_N",
   "intra_pair_match": {"tolerance_mm": 0.1, "amplitude_mm": 1},
   "impedance": {"target_ohm": 90, "tolerance_percent": 10, "max_uncoupled_mm": 3}}
]
```

`positive` and `negative` are declared nets. A net belongs to at most one pair.
The router pairs nets only by name, so a pair must be named `STEM_P` and
`STEM_N`. The compiler never renames a net. A pair with other names is refused,
and the message gives the names to use, for example `USB_D_P` and `USB_D_N` for
`USB_DP` and `USB_DM`. Rename the nets in `nets`, `diff_pairs` and every
witness.

When `diff_pairs` is present, the router runs with `--diff-pairs auto`, which
also treats these nets as pair members:

- every net whose name ends in `_P`, `_N`, `+` or `-`;
- two nets whose names differ only in a final `P` and `N`, such as `TXP` and `TXN`.

Each such net that is not in a declared pair is refused under `nets.<name>`.
Declare its pair, or rename the net. Without `diff_pairs`, names are not
constrained. A sense net such as `LOAD_P` then routes as an ordinary net, and
the board router gets no `--diff-pairs` option.

The compiled build plan carries the declaration in `placement.router`:
`diff_pairs: "auto"`, plus `intra_pair_match`, and `pair_layers` with
`pair_impedance`, when they are declared. The
[placement job](placement-job.md) passes these to kicad-route as `--diff-pairs auto`,
`--diff-pair-intra-match`, `--pair-layers` and `--pair-impedance` with its
`--impedance-*` limits. The router takes the pair width and gap from the pair's
net class and refuses a pair without them. When pairs are declared, the compiled
project's Default class therefore gets KiCad's own defaults: `diff_pair_width`
0.2 mm, `diff_pair_gap` and `diff_pair_via_gap` 0.25 mm, each at least the
routing track width or clearance. `project-rule-derivation.json` records them.

Optional intent, with the router's own limits:

- `intra_pair_match`: `tolerance_mm` and `amplitude_mm`, both finite and at
  least 0.000001 mm. Saved pair lengths must match within the tolerance.
- `impedance`: `target_ohm`, `tolerance_percent` (below 100) and
  `max_uncoupled_mm`, all finite and positive. The pair is planned as nominal
  microstrip on the outer layer opposite `plane.layer`, referenced to
  `plane.net`. The placement job checks the board's stackup before routing and
  measures the saved geometry after routing. This is an analytic estimate, not a
  measured impedance.

The router applies one matching setting and one impedance setting to every pair.
Give every pair the same `intra_pair_match` and the same `impedance`, or omit
them on all pairs. Different values per pair are refused as `[tool_gap]`.

## Board text

Use `markings` for board names, connector pin names and polarity marks. Values
on fabrication layers do not satisfy a printed-label requirement.

```json
"markings": [
  {"id": "board-name", "text": "Sensor", "layer": "F.SilkS",
   "anchor": {"at_mm": [15, 4]}},
  {"id": "supply", "text": "+", "layer": "F.SilkS",
   "anchor": {"reference": "J1", "pin": "1", "offset_mm": [3, 0]}},
  {"id": "connector", "text": "POWER", "layer": "F.SilkS",
   "anchor": {"reference": "J1", "offset_mm": [0, 5]}, "rotation_deg": 90}
]
```

Each label needs a unique `id`, literal `text`, `layer` and `anchor`. The id
matches `[A-Za-z][A-Za-z0-9_-]{0,63}` (1–64 ASCII characters). Text is one
nonblank line of at most 256 printable characters. KiCad variables `${...}`,
arithmetic `@{...}`, overbar `~{...}`, subscript `_{...}`, superscript `^{...}`
and backslash escapes are refused, including escaped forms of those constructs.
KiCad brace escape tokens such as `{slash}`, `{dollar}`, `{brace}` and `{return}`
are also refused at statement validation.
Final verification compares KiCad's shown text with the declared literal.
Layers are `F.SilkS` and `B.SilkS`. The anchor is the centre of the text.
Free `at_mm` coordinates are measured from the board's top-left corner, with x
right and y down; x must be in `[0, board.width_mm]`, y in
`[0, board.height_mm]`, both exact to one nanometre. A centre on an edge is
allowed in the statement, but the full text bounds must fit at final verification.
Attached `offset_mm` is measured from the part origin or the named physical pad,
in the footprint's local front-side frame. A pin must select exactly one pad;
repeated pad numbers are refused. Attached labels are footprint graphics and
follow translation, rotation and side flips. Their layer is relative to the
part's original front side: `F.SilkS` follows the component side and `B.SilkS`
follows its opposite side. Back text is mirrored for reading from the back.

Optional `rotation_deg` defaults to zero and must be a multiple of 90. Attached
labels move and rotate with their part, including the placer's left-right side
flip. Keep-upright is disabled: declared 180 and 270 degree text retains those
orientations instead of being rendered as 0 or 90. Optional
`height_mm` and `stroke_mm` default to the published JLCPCB legend data's
1.0 mm and 0.15 mm minima; smaller sizes are refused. The native font size is
`[height_mm, height_mm]`, so width scales with height using KiCad's proportional
stroke-font glyph widths. There is no independent width compression or wrapping.
Compilation retains the complete four-limit legend data, its advisories and
source facts separately from the structural fabrication profile.
The generated `board-text.json` and build plan cause native emission after
forward annotation. In the build placer, free text is a fixed-body keep-out;
attached text extends its part's occupied bounding region. These conservative
projected regions reserve space on both sides. Connector seat geometry keeps
its original native body bounds. Attached text retains its declared offset;
the artwork mover does not relocate it. Final checks also refuse a label covered
by another part's same-side courtyard (or native bounds when no courtyard exists).
When a statement declares `mechanics`, free board text (`anchor.at_mm`) is
supported alongside declared mechanics: free text participates in placement as a
fixed-body obstacle without requiring physical 3D package models or access
corridors. Part and component-terminal labels remain supported with mechanics
and retain the original mechanics model and sources.

The final `board_text` file check verifies content, visibility, attachment, side,
position, angle, font and size on the saved board. It requires the full native
text bounds inside the outline. Native stroke shapes must not overlap other
silk. Generated text must clear same-side pad copper and resolved mask openings
by 0.15 mm each. Native pad shapes resolve mask expansion and contraction;
custom pads with negative mask expansion are refused. Other mask geometry
includes exposed tracks and vias, mask graphics and filled zones, using
conservative outside polygons with at most 0.001 mm contour error. A borderline
curved non-pad aperture may therefore be refused conservatively. Size and
clearance boundaries are inclusive.
Native DRC also runs on the complete
board; no label is hidden, clipped or moved to a fabrication layer to pass.
Neither check establishes physical printing or readability after assembly.

These four published supplier minima are the generator's design rules for its
declared labels: 1.0 mm text height, 0.15 mm stroke width, 0.15 mm pad clearance
and 0.15 mm mask clearance. The `board_text` output records this basis, each
sourced rule and advisories retaining the supplier scope and order limitations.
It does not give a qualified fabrication-profile grade. Missing fabrication
order or supplier applicability does not block this generated-text check.
Compilation adds no `board-text-fab` gate. Existing stock-footprint artwork's
own dimensions and clearances are not graded by this feature; it remains an
obstacle to the new labels. Other existing package checks still run.

Set `board.thickness_mm` to the nominal thickness required by the parts.
The compiler selects a JLCPCB profile for conventional FR-4 with two 1 oz
copper layers and a routed edge. It refuses other thicknesses and layer counts.

| Nominal board | Finished range at ±10% | Nominal KiCad core | Source checked (UTC) |
| --- | --- | --- | --- |
| 1.2 mm | 1.08–1.32 mm | 1.13 mm | 2026-11-04 |
| 1.6 mm | 1.44–1.76 mm | 1.53 mm | 2026-12-30 |

The [JLCPCB capabilities table](https://jlcpcb.com/capabilities/pcb-capabilities)
gives the finished thickness tolerance. The compiler subtracts two nominal
35 µm copper layers from the selected thickness for the KiCad core, using
[JLCPCB's copper weight guide](https://jlcpcb.com/help/article/jlcpcb-copper-weight).
The supplier profile leaves the physical core thickness unspecified.
Each bundle includes the selected profile and its source transcription in
`inputs/fab-profile.json` and `inputs/fab-sources/selected-facts.txt`.
Through-hole fit declarations are checked against the nominal board.
Check part limits across the finished range before ordering.

Multi-unit symbols and custom pads are also
outside this compiler's current subset. Symbol and footprint pad-number sets
must agree. Repeated physical lands with one number are allowed in that set,
but a repeated-number **decoupling endpoint** is refused: the compiler cannot yet
derive the native land UUID. Choose an unambiguous package or extend that
compiler capability; no pad is guessed.

## Supplier pad correspondence and orientation

Supplier pad numbers may differ from the symbol/native footprint numbers. The
compiler can register footprints without a pad named `1`, with composite supplier
pad numbers, or with differently numbered repeated plated lands. The ordinary
pin-1 frame and polarity checks remain in use for previously supported parts.

Orientation considers all four quarter turns without using the author's map or
circuit nets to select one. Independent pad identities or a single admissible
copper registration can establish the turn. Ambiguous geometry requires matching
captured supplier and native symbol pin names; an author declaration cannot
resolve it. When at least two unique pad numbers occur on both sides on identical
copper surfaces, their coordinate-wise median centre displacement supplies the
translation datum. Otherwise it centres the copper bounding boxes. Every native and supplier land needs
certified positive copper overlap on the same surfaces. Possible copper contact
with an unrelated identity on any shared surface refuses. These checks establish
registration, not physical assembly suitability; the existing overlap diagnostic
and its warning threshold remain separate.

Electrical identity has an explicit basis in `design-compile-report.json`:

- Equal pad numbers must overlap only the same native terminal number. Geometry
  cannot relabel a swapped electrical pin.
- A composite supplier number must be an exact concatenation of the overlapping
  native terminal numbers. All distinct terminals in one supplier land must have
  the same connected net. Missing nets and no-connects cannot authorize a short.
- A differently numbered plated land can be located automatically only when
  it corresponds to one land of a repeated native number, with uniquely
  overlapping drilled apertures. Each aperture must have unambiguous ownership
  at its pad centre under the existing `100000` nm tolerance. At least two identified
  electrical terminal groups must establish the automatic orientation. This is
  positional evidence for the repeated land, not proof of its physical function.
  Separate supplier symbol pin records do not veto that correspondence. Fully
  renumbered groups inherit the native terminal's design net. Any supplier-number
  net binding must agree with the native net, including an explicit unconnected
  binding. When a group retains a shared native/supplier terminal number, an
  additional unconnected supplier pin cannot alias onto its connected net. All
  unconnected repeated lands may correspond; a connected pin cannot land on an
  unconnected native terminal. These electrical checks run after orientation is
  derived, so the design's nets cannot select a turn.
- Other numbering needs a declaration. It records an author-supplied electrical
  identity, checked against the captured copper and circuit nets; it does not
  independently authenticate that identity against a manufacturer datasheet.

An optional part field declares a complete map from supplier numbers to lists of
native numbers. For example, an original
connector whose supplier calls one joined land `JOIN` could declare:

```json
"cpl_registration": {
  "pad_map": {"JOIN": ["K1", "K2"], "S0": ["S0"], "S1": ["S1"]}
}
```

The map must cover every supplier number and agree with every overlapping land.
It cannot override a conflicting common pad number, contradict a supplier-number
net binding or merge distinct circuit nets. An optional legacy `rotation_degrees`
can assert the independently derived quarter turn, but never selects it.
Registrations requiring reflection, uncovered lands and ambiguous
rotations refuse. Geometrically indistinguishable reflections cannot be detected.
Polarized parts still require their existing pin-1 polarity gate; this declaration
cannot replace it.

The compiled CPL policy retains each registration in `pad_registrations` by
designator. At package time, `cpl_rotation` rechecks it against the captured board
and supplier bytes and the sealed board pad nets, and checks the policy angle.
Its `pin1` record names `electrical_pad_correspondence` as the orientation reference
and retains the pad map, physical land pairs and the evidence used at that boundary.
`orientation_proof` records independent pad identities, unique copper geometry or
captured symbol pin names. Compiler-derived aliases are checked as a supplied
policy map at package time, so their package identity proof is
`declared_map_and_copper`; it does not repeat the compiler's automatic plated-land
proof. Native symbol-name fallback uses captured board pin functions or the
sealed native netlist with matching part and pad-net bindings.
Supplier placement preview and physical validation remain required.

A footprint may mix SMD and plated through-hole terminals under one explicit
native assembly attribute. CAD assignment records the mixed pad technology and
uses that attribute as the primary assembly type. Numbered contacts stay
electrical for symbol parity unless a captured mechanical declaration says
otherwise. Stock `MP` pads do not count as connector positions, preserving the
existing position-count rule. Shared-number SMD/through-hole lands still need the
existing thermal-via declaration; missing or competing assembly attributes refuse.

Supplier `POLYGON` pads use exact decimal vertices from the
[EasyEDA standard PAD record](https://docs.easyeda.com/en/DocumentFormat/3-EasyEDA-PCB-File-Format/#pad).
Conversion removes consecutive duplicate endpoints and the closing duplicate,
preserves concavity, and refuses self-intersections or zero area. The pad's centre
must match the outline bounding-box centre within the source tolerance, and its
size, after the declared quarter turn, must match that box. These checks also
precede placement of a plated drill at the recorded centre. Non-quarter-turn pad
rotations refuse. Polygon vertices are already in canvas coordinates and are not
rotated a second time; the checked centre remains the position used for pin-1
classification and registration anchors. The geometry
kernel uses the resulting polygon exactly, including under registration; it
does not replace it with a rectangle or convex hull.

Supplier-parser refusals during capture name every affected `parts.<ref>.lcsc`,
the LCSC id and the parser mode. Unsupported supplier capability carries
`[tool_gap]`; malformed or inconsistent source metadata does not. Missing-model
capture and independently unresolved orientation also carry `[tool_gap]`.
Feedback keeps the part field and records the tool gap. The `captures` infrastructure
path is not classified as a design field. The full supplier response remains
in the failed capture directory for diagnosis.

## Functional witnesses

Wiring and intended function are separate statements. This example keeps the
connector's intended SDA pin fixed even when a circuit author changes `nets`:

```json
{
  "text": "J2 pin 3 shall carry SDA with a 4.7 k pull-up to V3V3.",
  "witnesses": [
    {"id": "j2-sda", "type": "pin_net", "terminal": "J2.3", "net": "SDA"},
    {"id": "sda-pullup", "type": "element_between", "class": "resistor",
     "nets": ["SDA", "V3V3"], "value": "4.7k"}
  ]
}
```

`pin_net` asserts a reference/pin on a named net. `element_between` asserts an
element class and value between two distinct nets. It can specify `lib_id` and
`pins` (two physical pin numbers); otherwise the compiler uses the corresponding
standard `Device` symbol with pins 1 and 2. Supported undirected classes are `resistor`,
`capacitor`, `inductor`, `ferrite`, and `fuse`. Polarized capacitors, diodes and
LEDs need a separate `pin_net` witness for each pin; `element_between` cannot
establish direction. The compiler derives classes from the `Device` R, C, C_Polarized, L, D, LED,
Fuse, Polyfuse and FerriteBead name families, including underscore variants, and refuses
class contradictions. Polarized variants remain polarized.
Other explicit classifications are design declarations, not independent
identification of a symbol's electrical meaning. Rule IDs must be unique across
the design. The compiler converts label nets to `/NAME` and keeps the GND power-symbol net bare.

Each functional requirement maps to the generated `topology_rules` check. Exact
netlist parity maps only to the separate native topology requirement. Witness
values and pins are not inferred from `nets`; changing the wiring therefore
does not rewrite the functional oracle. The [topology rule evaluator](topology-rules.md)
checks only those pin assignments and class/value relationships. "Independent"
means authored separately from `nets`; it does not mean independently reviewed.
The tool cannot establish that witnesses imply the requirement's prose. Generated
functional clauses name only the witness assertion as executable, and label the
original text in a separate prose context section as a design-stated purpose
that the witnesses do not establish. Its obligation is `context`, not `executable`.

Put frequency, accuracy, surge survival, suitability and other engineering or
bench claims in `bench`. For example, keep "U1.1 is GND" as a functional witness
and put "Measure 1 kHz at 0.1% and test 100 V surge survival" in `bench`. A sentence
that combines topology and behavior must be split across these fields. Bench
spans are physical obligations and have no executable topology check. A passing
witness never proves omitted behavior.

## Capture and compilation

Generated projects set a 6 mil (0.1524 mm) schematic wire width in the Default
net class so connected wires stay visible when printed or exported to PDF.
PCB track widths use separate millimetre settings and fabrication checks.

Supplier capture downloads exact JLC stock responses, datasheets, supplier component
records and models. [Datasheet sources](#datasheet-sources) gives the order of
datasheet sources, the optional declared source, and the refusal for a part
without a complete PDF. Partial captures remain on disk after failure; each
capture needs a new directory.
Stock timestamps are generated by `jlc_stock_capture` and never edited. Builds
require stock evidence no older than 24 hours. Compilation refuses future
catalog times and prints the hours remaining under that policy, including a
negative value for stale stock. A successful compile does not reserve stock.

### Footprints against the board's fabrication rules

Capture checks each chosen footprint alone against this board's fabrication
rules. The check runs right after capture retains the footprints, before any
stock, datasheet, supplier or model download. A footprint that breaks a rule on
its own is refused there. Without the check, final verification after placement
and routing would fail it as a pre-existing error (tool defect #32).

For each part, a scratch board holds only that part's footprint, with the
part's reference, value and design nets. Each no-connect pin gets its own net,
and other pads get none. Next to the scratch board are the rule files that
compile emits for this board, today one project file
([`footprint_rules.rule_files`](../src/agent_ee/footprint_rules.py) calls the
compiler's own derivation). Every setting that the project leaves out
takes KiCad's default, as on the built board. Hole clearances come from the JLC
profile, not from KiCad's unsourced 0.25 mm default. JLCPCB publishes NPTH to
track 0.2 mm, PTH to track 0.28 mm and via hole to track 0.2 mm. Compile writes
the NPTH limit into the project's board-wide `min_hole_clearance`, which KiCad
applies to every drilled hole. The plated-hole limit is the custom rule
`fab_pth-copper` in `project/<name>.kicad_dru`; it never becomes the board-wide
value. KiCad tests a rule condition with A and B both ways and cannot tell which
item holds the hole. So the rule leaves out pairs with an NPTH pad or a via, and
those holes keep the board-wide 0.2 mm. KiCad itself exempts a pad's own hole
from its own copper, and copper of the same net.
Native DRC runs in the sandbox with the same `kicad-cli pcb drc` command as the
placement job's input DRC. Grading follows the placement job's pre-existing
rule: an error-severity finding is refused only when every item it names
belongs to the footprint. The report lists the scratch board's own errors (it
has no outline) and the warning types, and the retained DRC report keeps the
unconnected items. None of these is refused.

Each refused part gets one line under `parts.<ref>.footprint`. The line gives
the footprint and the error count. For each of up to six findings it gives the
rule type and the items KiCad names. For a numeric rule it also gives the
measured value, the limit and the limit's source: a fab profile limit, a value
the compiled project sets, KiCad's default, a net class or a custom rule. It
counts any further findings and ends with what to do: choose another footprint
whose holes and pads meet the rules. For example:

```text
Design refused:
- parts.J1.footprint: Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal breaks this board's fabrication rules on its own, before placement or routing: 4 native DRC errors inside the footprint, which final verification fails as pre-existing whatever the placement. hole_clearance: Pad A1 [GND] of J1 on F.Cu and NPTH pad of J1 measure 0.1944 mm against the 0.2000 mm limit of board setup constraints hole clearance (board.design_settings.rules.min_hole_clearance from fab profile limit 'npth-copper' (min_npth_hole_clearance_mm)); ... Choose another footprint for J1 whose holes and pads meet these rules, for example one whose holes are farther from its pads; footprint-rules/report.json in the capture directory lists every finding
```

The line names a design field and no tool gap. The generate loop therefore
returns it to the author as a design issue. `footprint-rules/` in the capture
directory keeps the scratch boards, the rule files used, the native records and
`report.json` (`agent-ee.footprint-rules/1`). The report lists every part's
status, errors, other errors and warning types. If a native run does not
complete, capture refuses under `captures.footprint-rules`. It never passes
without native evidence.

The check grades only what the board's own rule files and KiCad decide. When a
fabrication capability allows a feature, the rule files carry that allowance,
and the check follows it. Examples are a minimum-tier limit (a preferred
limit is only a surcharge and is not a DRC limit), a custom rule or a native
footprint exemption such as a net tie or a pad's own hole. A footprint that the
rules allow is never refused. Nothing here sets or relaxes a rule. The check
does not cover what depends on the placement: clearance to other parts, to the
board edge and to routed copper.

Compile requires `capture.json` and compares its complete file/hash inventory
before using captured inputs. Missing, changed or added files refuse. Supplier
response-span receipts are mandatory as well as provenance. This detects
accidental edits; it does not authenticate a vendor response against forgery.

Local symbol subsets and footprints are retained in `cad/`. Model downloads use
the footprints' stock model references through the public
`models3d.fetch_stock_references` function; no placed board is required. If a
model file is missing from the model repository at every revision tried, capture
refuses. The refusal names each part, its footprint, the model file and the
revisions tried; `models-report.json` keeps every model's result. Supplier
capture retains the full response, the exact UTF-8 byte span of its top-level
`result` object, and provenance plus byte offsets and hashes. Nothing uploads
project files or places an order.

If a footprint references a model absent from the stock repository, capture can
take `--model-sources FILE`. The JSON object maps exact referenced model paths to
`{"source_url": "https://…", "sha256": "…"}` records. Only HTTPS URLs without
embedded credentials or fragments are accepted, and paths absent from the
selected footprints refuse. The declared URL takes precedence for that path;
other references still use the stock resolver. Capture retains the declaration
in `model-sources.json` and verifies the downloaded bytes against its digest.
An incorrect digest refuses before publishing the final cache entry and leaves
the downloaded bytes in a separate `.model-rejected-*` file for diagnosis.
The model receipt records `source: declared-url`, the URL, size and digest;
compile retains and verifies that receipt and the model bytes. This verifies
agreement with the declared content digest and records the URL. It does not
authenticate the source's identity or establish model dimensions or suitability.
The generate loop does not yet forward this option; a missing stock model still
refuses there, with a tool-gap classification.

Compile generates the spec and byte-located record, selected-part records, CAD
closure, circuit, layout, envelope, sourced project rules, groups, placement and
locality contracts, planes, supplier CPL policy, assembly profile, typed
obligations, requirement map and `agent-ee.build-plan/2`. It replays the existing
parts producer, pure schematic emitter and requirement compiler in a temporary
preflight before publishing the bundle. It never publishes a partial bundle.
The same design and captured bytes produce identical bundle bytes, regardless
of the output directory. Capture itself records real timestamps and is not
expected to reproduce identical bytes across network runs.

The JLC fab profile and original selected-fact transcription are package data.
The instantiated profile cites only `fab-sources/selected-facts.txt`; no vendor
PDF or captured vendor page ships in the repository. Project rule keys and
minima come from `scaffold.produced_rules`, including the native
`min_copper_edge_clearance` key. Default clearance uses the sourced fab floor under the recorded owner decision.
Default track width is at least the pinned native routing default (0.2 mm);
routing via sizes also preserve native defaults and meet drill and annular-width rules.
These routing defaults are not fabrication limits. `project-rule-derivation.json` binds both sources and the selected values. CPL rotations come from footprint-local geometry
and captured supplier pin-1 geometry before a board exists. Supplier preview
remains a physical delivery obligation. Compile and package call the same
`cpl_rotation.select_polarity` function: polarity is required for `D#`/`LED#`
references and two-pad parts numbered 1/2 whose board pin 1 names a polarity.
Both use `check_pin_polarity` for the selected supplier pin. Thus a battery with
board pin 1 named `+` and unresolved supplier polarity is refused at compile,
with its reference. The `C` cathode alias applies only to `D#`/`LED#`, so a
phototransistor collector does not select this gate.

An unnamed board pin 1 establishes no polarity, including on
`Device:C_Polarized` and `Device:Fuse_Polarized`. No family convention is
inferred. For references outside `D#`/`LED#`, these parts can compile; their
compile report and package record explicitly say `assessment: "ungraded"`.
Passing pin-number geometry does not verify their physical polarity. Named
pins come from the captured symbol at compile and the board pinfunction or
guarded sealed-netlist fallback at package.
The compiler also shares pad-set comparison with the CPL gate, refuses reflections and incompatible pad sets, and
uses component overrides when shared footprints need different rotations.

The compiler refuses explicitly marked standard passive size mismatches (such as
catalog 0603 and `C_0805_2012Metric`). `design-compile-report.json` records measured
copper/hole overlap at the declared CPL registration. This is diagnostic; no
universal overlap threshold has been justified, and no new package claim is made.
Copper overlap below 0.5 produces a part-named warning in the report and on stderr;
it remains diagnostic, including for the intended BME280 footprint. Size agreement
is a compile refusal, not a claim established by the bound `parts` check.
The report also warns about footprints with no model reference, whose height
cannot be established at package. CAD assignment checks do not prove full land
pattern suitability.

The manufacturing clause binds the generated `fab_package` and a following
`fab_roundtrip` check of that sealed package, as required for typed file
qualification. The roundtrip is an additional check; the package gate remains
the generation done check.

## Datasheet sources

Capture needs one complete PDF for each purchased part (`lcsc`). A complete PDF
starts with the PDF header and ends with the `%%EOF` end-of-file marker
(trailing whitespace is ignored). This is an envelope check, not a PDF parse:
a file damaged inside that still ends with `%%EOF` passes. Nothing checks that
a PDF describes the purchased part. Any source, the cascade included, can serve
another part's datasheet, and a declared `sha256` fixes the exact bytes, not
their applicability. For each LCSC id, capture tries these sources in order and
stops at the first complete PDF:

1. the source declared in `parts.<ref>.datasheet` (below);
2. JLC's hosted file: `dataManualFileAccessIdUrl` in the captured JLC row;
3. the manufacturer link in the same row: `dataManualOfficialLink`;
4. the [datasheet source cascade](datasheet-cascade.md), which reads
   `dataManualUrl` from the captured JLC row. Capture declares only the
   cascade's JLC tier. It has no DigiKey capture or catalog index for the part,
   and it does not run Exa search.

A part with a declared source uses that source only. Every other part goes
through sources 2 to 4 on its own, so the result for one part does not change
the sources tried for another.

### Declared source

`datasheet` is an optional part field. For example, as `parts.Q1`:

```json
{
  "lcsc": "C20917",
  "value": "AO3400A",
  "lib_id": "Transistor_FET:AO3400A",
  "footprint": "Package_TO_SOT_SMD:SOT-23",
  "group": "switch",
  "datasheet": {
    "url": "https://www.example.com/ao3400a.pdf",
    "sha256": "<SHA-256 of the PDF you checked, as 64 lowercase hex digits>"
  }
}
```

- `url` is required. Use an `http` or `https` URL without credentials or a
  fragment. Capture applies the same rule to redirect targets.
- `sha256` is optional. Give it to fix one recorded version. Capture refuses a
  PDF with a different hash and keeps that PDF under
  `datasheet-attempts/declared/` for inspection.
- Capture gets datasheets per LCSC id, so one declaration applies to every part
  with the same `lcsc`. Parts with the same `lcsc` that both declare a source
  must declare the same one.
- Capture does not fall back to the JLC sources for a declared part. If the
  declared source fails, the capture refuses for that part.
- Compile refuses a capture whose datasheet for the part has another URL, or
  another hash when `sha256` is given. Capture again into a new directory.

### Evidence

```text
datasheet-attempts/declared/      declared sources
datasheet-attempts/signed/        JLC's hosted files
datasheet-attempts/official/      manufacturer links
datasheet-attempts/cascade-<n>/   one datasheet cascade output directory
datasheets/                       the selected PDF of each part and its manifest
datasheet-sources.json            agent-ee.design-datasheet-sources/1
```

An attempt directory exists only when capture tried that source for at least
one part. Each cascade directory has the [cascade output](datasheet-cascade.md#output)
layout, for at most 64 parts. `datasheets/manifest.json` is an
`agent-ee.datasheet-capture/1` manifest whose record IDs are the LCSC ids.
Capture writes `datasheets/` only when every part has a PDF.

`datasheet-sources.json` lists, for each LCSC id, its references, the declared
source or `null`, the outcome (`selected` or `unresolved`), the selected source
and every attempt. An attempt records the source, the JLC field, the URL, the
outcome (`selected`, `failed` or `unavailable`), the reason, the failure class,
whether the failure can be temporary (`transient`), the HTTP status, the
declared `Content-Length` and the received byte count, the PDF hash, both
downloads (`fetches`) when capture downloaded the source twice, and the
acquisition manifest that holds the record. Of these datasheet files, compile
copies only `datasheets/` into the bundle. The attempts and
`datasheet-sources.json` stay in the capture directory, and `capture.json`
records their hashes.

### Failures and refusal

| Failure | Meaning | Can be temporary |
| --- | --- | --- |
| `truncated` | A PDF that stops before its end-of-file marker, with every declared byte received, so the hosted file itself is cut. Without a declared length, capture downloads the source once more, and `truncated` needs the same truncated bytes twice. | no |
| `not_pdf` | No PDF header, for example an HTML page. | no |
| `too_large` | More than the 20 MiB limit. | no |
| `invalid_url` | The URL or a redirect target is not an allowed HTTP(S) URL, for example a redirect to `file:`. | no |
| `tls_verification` | The server's TLS certificate fails verification, for example because it has expired, is untrusted or names another host. | no |
| `http_status` | An HTTP error status. | 408, 425, 429, 500, 502, 503 and 504 only |
| `hash_mismatch` | The PDF's SHA-256 differs from the declared `sha256`. | no |
| `no_url` | The source gives no URL for the part. | no |
| `incomplete_transfer` | Fewer bytes arrived than the server declared. Or a response without a declared length stopped before its end-of-file marker, and a second download returned other truncated bytes or failed in a way that can be temporary. | yes |
| `network` | A DNS, connection, socket timeout, HTTP protocol or other TLS failure. | yes |
| `deadline` | The 30-second fetch deadline expired. Both downloads of one URL share it. | yes |

When the second download of a truncated PDF without a declared length is
complete, capture uses it. A second download that fails in a way that repeats
keeps that class and its advice, for example `tls_verification` or
`invalid_url`. One that runs out of time is `deadline`. `fetches` records both
downloads.

A part without a complete PDF refuses the capture. The refusal has one line for
each such part, under `parts.<ref>.datasheet` for the part's first reference.
The line names the LCSC id and its references. Then it gives each source tried:
its URL without the query string, why it failed, and `[can be temporary]` or
`[repeats on every download]`. The next action follows from those failures:

- A declared `sha256` differs: inspect the copy kept under
  `datasheet-attempts/declared/`, then set `sha256` to its hash, or point `url`
  at the recorded version.
- A failure can be temporary: retry capture into a new directory. If it
  repeats, correct the declared `url`; for a part without a declaration,
  declare a complete copy or choose another part.
- A declared source fails in a way that repeats: correct its `url`, or remove
  the declaration to use the JLC sources.
- Every failure of a part without a declaration repeats: a new capture fails
  in the same way. To keep the part, declare a complete copy in
  `parts.<ref>.datasheet`; otherwise choose another part.

When a TLS certificate fails verification, the line also says to use another
URL with a valid certificate, or to correct the capture host's trust store.
Capture never turns verification off.

For example:

```text
Design refused:
- parts.Q1.datasheet: no complete datasheet PDF for C20917 (Q1); sources tried: (1) JLC's hosted file (dataManualFileAccessIdUrl) https://files.jlc.example/C20917.pdf?...: response is not a complete PDF envelope: the PDF stops after 491520 bytes without its %%EOF end-of-file marker; the file is truncated [repeats on every download]; (2) the manufacturer link in the JLC row (dataManualOfficialLink): the JLC row gives none; (3) the datasheet cascade (dataManualUrl) https://www.lcsc.example/datasheet/C20917.pdf: HTTP Error 404: Not Found [repeats on every download]. Next: every failure repeats on each download, so a new capture fails in the same way; to keep this part, declare a complete copy of its datasheet in parts.Q1.datasheet as {"url": "https://...", "sha256": "<64 lowercase hex digits>"}; otherwise choose another part. datasheet-sources.json in the capture directory lists every source with its byte counts
```

## Declared mechanics

Add `"mechanics": {"access_owners": ["J1"]}` to request the existing
[design-declared mechanics](build-workflow.md#declared-mechanics) path. Owners
must be declared fixed connectors. `packages` can override individual bodies
with `{size_mm: [x, y, z], offset_mm: [x, y]}` in the footprint's **local frame**.
Unspecified bodies use the bounding box of front courtyard line/rectangle
endpoints and the design's maximum component height. Curved or missing
courtyards require explicit sizes. The generated model and its cited
`analysis/body-basis.txt` plainly mark these dimensions as measurement stand-ins;
they are not measured physical bodies.

## Refusal feedback

Independent shape errors are collected before semantic validation; semantic
errors are also collected before compilation. For example:

```text
Design refused:
- board.copper_layers: only two copper layers are supported; set 2
- functional[0].witnesses: add independent pin_net or element_between assertions
```

Correct the named fields and compile again into a new output directory. Missing
captures, absent symbol pins, symbol/footprint mismatches, duplicate terminal
assignments, one-terminal nets, and off-edge connector positions are refused.
Decoupling citations include each stated distance in millimetres. Preflight
requires the existing source-authority checker to qualify them as hard
engineering requirements; an advisory citation cannot satisfy a file requirement.
These limits are labelled "Agent-selected measurement requirement; not an owner
or datasheet ruling". Here `hard` means the build enforces the number stated in
the design; it does not promote that number to an owner or datasheet limit.
Capacitor and device must differ, supply and return terminals must be distinct,
supply and return nets must differ, and the locality limit must be less than the board diagonal.

Each decoupling limit must also be reachable by its two parts. With the front
courtyard boxes apart (touching is allowed) and every quarter-turn rotation,
the validator finds the smallest value of the longer of the two legs. A
`max_distance_mm` below it is refused, at capture's CAD check before any
download and again at compile; the message names both legs and gives that
value. For example, when the two device pads are diagonal corner pins of
`Package_SO:SOIC-8_3.9x4.9mm_P1.27mm` (pins 4 and 8, or 1 and 5), a
`Capacitor_SMD:C_0603_1608Metric` capacitor needs at least 5.335 mm, so a 5 mm
limit is refused. The check uses only these two parts: other parts, the outline
and copper clearance can raise the distance a real placement needs, so passing
it does not prove a placement exists. The placer keeps a movable part's
courtyard box clear of every other part's box, so the check needs at least one
movable part. No check is made when both parts are declared connectors: the
placer does not separate two fixed parts, and their courtyards can be apart
while their boxes overlap. No check is made either when a footprint's front
courtyard is missing or curved, when a land has a drill offset, a chamfer, a
per-layer padstack or a shape other than rect, roundrect, circle or oval, or
when the relation already has another refusal.

A connector's rotated front courtyard must reach within 1 mm of its declared
edge. Along the edge, the courtyard must stay between the edge's two corners.
Compile refuses a courtyard that runs past either corner. The message names
the edge's start corner and direction and gives the range of `position_mm`
values that fit. The fixed-pose gate checks position, rotation and insertion side. Through-edge
connectors require `local_mating_axis` (`x+`, `x-`, `y+`, `y-`) in the footprint
local frame. Compile refuses a rotation that does not face the declared edge; the
retained predicate also checks facing. The axis is a design declaration checked
against pose; physical mouth geometry and mating access remain unverified.
Older envelope records may omit the axis without changing their identity or
meaning; their generated statements do not claim a mating axis.
Board width/height follow the profile's 670/600 mm maxima and must be exact to
one nanometre. Sizing `board.width_mm` and `board.height_mm` can use the sum of
component courtyard bounding areas from `agent_ee.design_tools courtyard` as a
rough lower bound, allowing room for routing and clearance; board dimensions
remain discretionary choices and must be recorded in `agent_selected`.
The compiler supports height envelopes up to 1000 mm; that bound
is a compiler support limit, not a manufacturer allowance. Intent must parse as a single paragraph in the generated spec. Markdown structure
is refused with the `intent` field name; plain text such as `1.5 V board` is valid.
Producer or native-stage failures retain their own evidence; a successful compile
does not predict a successful physical design.

## Real-run example and claims

The examples are an I2C sensor board and a NE555 astable oscillator with 10 k
resistors and 100 nF capacitors. Round 2 measurements were invalidated by a router runtime mismatch. Their retained
logs under `evidence-r2` are historical failures of verification, not current
router evidence. That round also incorrectly lowered Default track width and
covered only eight exact Device symbols, rather than their name families.
Round 3 uses router pin `995891ae8852f6524815d5f06ad3a062f40ed8e0` from
`track-overshoot-r1/final/router-runtime-r1/checkout`, with native tests and builds
admitted in the production image. The pin file must not be edited to match a runtime.
Round 3 evidence is retained under
`~/.local/share/agent-ee/zeroasic-20261029-agent707/design-compile-r1/evidence-r3`;
its report records actual outcomes, timings, widths and route attempts.

`accepted` means only the typed software file claim. These runs do not establish
supplier confirmation, physical operation, full component or land-pattern
suitability, real body dimensions or mouth direction, independent engineering
review, installation, or interrupted-build resume. Physical, operational and
supplier qualification remain pending.
