# Third-party origins and publication status

This page summarizes the [file-origin inventory](file-origins.json) for owner
review (AGENTEE-14). The inventory classifies every tracked file by kind,
origin, known upstream license and publication status. It was prepared on
2026-10-17 against baseline `69d7bbf`, with 5,166 tracked files at that
baseline. Main integration extended the inventory to all 5,407 tracked files,
including the new native fixtures, generation tooling and vendored viewer runtime.

## Status

- MIT is the license in [LICENSE](../LICENSE) for origins `AE` (written for
  agent-ee), `AE-RUN` (outputs of agent-ee runs on such material), `T1` (the
  FOME-MC RC filter fixture) and `T2` (the FOME-MC `eda.py`-derived logic in
  `src/agent_ee/checks.py`). An owner decision of 2026-10-22, relayed by the
  coordinator, approved it; [decisions](decisions.md#mit-license-approved-agentee-14-2026-10-22)
  quotes the relay verbatim, and each origin's `owner_record` gives its date,
  text and where it was relayed. These four origins are `owner-confirmed`.
  The RC fixture embeds KiCad stock library data (`T6`, unresolved), so
  `scripts/check_origins.py` reports files whose only origin is `T1` as
  **derived** and names `T6`; files that also declare `T6` stay unresolved.
- `T16` is also **owner-confirmed**, by a separate decision: the fome-mc
  reference block captures under `fixtures/fome-mc/`. On 2026-10-18 the owner decided they are
  committed as fixtures, stated that the owner holds the rights to fome-mc and
  agent-ee, and answered that derived-from-Polygonus (and other derived) sheets
  are admitted with their upstream origin and licence recorded in the block
  record and notice ([decision](decisions.md#fome-mc-reference-sheets-are-committed-as-fixtures),
  [notice](../fixtures/fome-mc/LICENSE-NOTICE.md)). The decision chooses no
  repository licence for those files, so they are not offered under MIT either.
  fome-mc sheets embed upstream content from FOME-Tech Polygonus-Universal-112
  (`T3`, no licence file found), FOME-Tech `kicad-libraries` (`T4`, no licence
  file found; SamacSys terms not reviewed), KiCad 10.0.7 stock libraries (`T6`,
  CC-BY-SA-4.0 with the KiCad library exception), FOME-Tech Polygonus (`T8`, no
  licence file found) and `mck1117/wideband` (`T9`, MIT, Copyright (c) 2023
  Matthew Kennedy). Because those embedded upstream origins remain unresolved in
  the origin table, `scripts/check_origins.py` folds every `T16` file's status
  to **derived** (never `owner-confirmed`) and names each embedded upstream
  origin id and `upstream_license`.
- `KICAD-HAPPY-219`, the vendored kicad-happy MIT correction patch, is
  **owner-confirmed** for publication under its own upstream MIT license, with
  its notice, by a decision of 2026-10-22 relayed by agent-519 (AGENTEE-219
  Plane comment `91bc4b33-e29a-480c-9f8f-2a4599f6d3a7`; class owner-relayed,
  agent-transcribed). The relay reads, verbatim: "APPROVED: vendor the
  kicad-happy MIT correction patch (origin KICAD-HAPPY-219) into the public
  agent-ee repo with its MIT notice, AND send the fix upstream; move the pin
  when upstream lands. The held 51f7bcf chain may be integrated." It is not
  covered by agent-ee's MIT grant: the origin carries `license_basis`
  `upstream`, and its files report **owner-confirmed-upstream-license**. The
  patch was already public from 2026-10-19 (commit `51f7bcf4`), which that
  authorization does not cover; see the row below. The upstream submission and
  the pin move are open.
- The Studio distribution retains the upstream MIT notices for the
  [native router and KiCad bridge](../crates/kicad-route/LICENSE)
  (`KICAD-ROUTE-NATIVE`), the impedance adaptation in
  [placement_impedance.py](../src/agent_ee/placement_impedance.py)
  (`KICAD-ROUTE-IMPEDANCE`), KiCadRoutingTools methods in
  [job.rs](../crates/placement-engine/src/job.rs) (`KRT-515`), and the
  [three.js viewer](../src/agent_ee/viewer_assets/vendor/LICENSE) (`T14`).
  The owner authorized a verified prerelease and delegated license selection
  on 2026-12-29. The maintainer chose to keep the upstream licenses.
  The Linux binary bundle also contains `RUST-NOTICES.txt`, collected
  from the actual dependency versions in both Cargo lockfiles.
- Every other origin is **unresolved**. Those files are not offered under MIT.
  Each origin needs an owner decision, recorded in the inventory, before its
  status changes. Ownership of this repository, or of the checkout a file was
  copied from, is not treated as a right to redistribute it.
- Observation, not a rights decision: on 2026-10-17 the GitHub API reported
  `halbritt/agent-ee` and `halbritt/fome-mc` as public, with agent-ee `main` at
  `69d7bbf`. That branch already contains the unresolved files, for example
  `references/TJA1051.pdf` and the evidence archives. Removing them from
  published history would be a history rewrite, which is a separate owner gate.

At the baseline, 367 files were proposed for MIT and 4,799 were unresolved.
After the 2026-10-22 decision, `check_origins.py` reported 6,501 files at
commit `bf10b44ba0524f1e1d1a4d8c7b7646fdae241ea6`: 1,469 `owner-confirmed`,
225 `derived` and 4,807 unresolved. These are snapshot counts; they change as
files are added. Reproduce the current counts with
`python3 scripts/check_origins.py` (the `by_status` object). Most unresolved
files are retained evidence, which is classified by directory.

## Origins

| ID | Origin | Upstream license, as checked | Tracked material |
| --- | --- | --- | --- |
| AE | agent-ee original material | MIT, owner-confirmed 2026-10-22 | Code, tests, scripts, docs, planning records, original fixtures |
| AE-RUN | agent-ee run outputs | MIT, owner-confirmed 2026-10-22 | Records, native tool output and reviewer output from runs on agent-ee material |
| T1 | FOME-MC RC filter fixture (`halbritt/fome-mc`, `5b7b175`) | No license file upstream; MIT owner-confirmed 2026-10-22 (embeds `T6`) | `fixtures/rc/control/`, `seeded/` and the AGENTEE-103 stage variants in `derived/`, 90 copies and variants in evidence, RC evidence directories and archives |
| T2 | FOME-MC `toolchain/eda.py` | No license file upstream; MIT owner-confirmed 2026-10-22 | Adapted logic in `src/agent_ee/checks.py` |
| T3 | Polygonus-Universal-112 donor (`FOME-Tech`, `ddcf0f7`) | No license found | Donor and model-baseline evidence, its Gerber/drill/render outputs, three reports, eight archives |
| T4 | FOME-Tech kicad-libraries (`ab9c5f8`) | No license found; SamacSys terms not reviewed | Donor captures in archives; donor evidence |
| T5 | rusEFI libraries vendored in the donor | Mixed; includes a GPLv3 credit | Donor captures in archives; donor evidence |
| T6 | KiCad 10.0.7 stock libraries | CC-BY-SA-4.0 with a design exception | Library collections in 15 archives; data embedded in T1 and donor designs |
| T7 | KiCad CLI documentation page | GPL-3.0+ or CC-BY-3.0+ | One saved page, an excerpt and probe records |
| T8 | FOME-Tech Polygonus brain module (`b3176cb` or unpinned) | No license found | 27 schematic copies, READMEs, a PDF export, derived netlists |
| T9 | mck1117/wideband (`0a26d3b` or unpinned) | MIT; notice not included with copies | Schematics, firmware sources, READMEs, derived netlists |
| T10 | NXP, Infineon, ST, Maxim, TI datasheets | Proprietary | 21 PDFs and text extractions; two one-line TJA1051 quotations in a fixture and a test |
| T11 | LCSC pages and web-search captures | Proprietary; terms not reviewed | 11 pages and captures |
| T12 | KiCad 10.0 PPA signing public key | No license stated | `docker/kicad-10.0-releases.asc` |
| T13 | Benchmark source records and task specifications | Seeded metadata: CC-BY-SA-4.0, CERN-OHL-P/S-2.0. PCBBench tasks: MIT. Open-Schematics-Eval: MIT benchmark layer → CC-BY-4.0 dataset → unreviewed source-project licences | Tier-1 tasks and derivatives remain published pending the owner decision. The combined chain is not licence-verified; publication status is unresolved. |
| T14 | three.js r187 (0.187.0) | MIT; upstream notice retained | Viewer runtime, loader and controls in `src/agent_ee/viewer_assets/vendor/`; exact sources and transforms in its manifest |
| T15 | FOME-MC seeded-benchmark records (`halbritt/fome-mc`, `5954c3a`) | No license found | None tracked: the AGENTEE-108 expectations manifest and run reports stay in a private store; the repository keeps only their SHA-256 hashes ([seeded benchmark](seeded-benchmark.md)). Publication is AGENTEE-118 |
| T16 | fome-mc reference block captures (`halbritt/fome-mc`, `df304f3`) | No licence file in fome-mc; owner holds the rights and admitted derived sheets with upstream licences recorded (2026-10-18): `T3` and `T8` (FOME-Tech Polygonus-Universal-112 `ddcf0f7` and Polygonus `b3176cb`, no licence file found), `T4` (FOME-Tech `kicad-libraries` `ab9c5f8`, no licence file found; SamacSys terms not reviewed), `T6` (KiCad 10.0.7 stock libraries, CC-BY-SA-4.0 with the KiCad library exception), `T9` (`mck1117/wideband` Rev C `ca2adce`, MIT notice in `fixtures/fome-mc/LICENSE-NOTICE.md`); files report `derived` | `fixtures/fome-mc/`: copied sheets and project libraries (inventory, PSU block and wideband channels), and the block entries, contracts and inventories generated from them (each carrying `upstream_origin` and `upstream_license`); planning documents are cited by pinned identity, not copied |
| KICAD-HAPPY-219 | kicad-happy MIT correction patch (`aklofas/kicad-happy`, base `0684046` v2.3.1; also applies to v2.3.2 `2fd9aa0`) | MIT, Copyright (c) 2025 Andrew Klofas, per its notice `correction-LICENSE.txt`. Publication with that notice is owner-confirmed 2026-10-22 under the upstream MIT license, not agent-ee's grant (`license_basis` `upstream`): AGENTEE-219 Plane comment `91bc4b33-e29a-480c-9f8f-2a4599f6d3a7`, posted by agent-519, owner-relayed and agent-transcribed. Caveat: the decision question framed the patch as not yet landed, but `51f7bcf4` had already published it to the public agent-ee repository on 2026-10-19, so publication from 2026-10-19 to 2026-10-22 was not owner-authorized at the time; the authorization applies from 2026-10-22. Still open, not done: the upstream submission. Since 2026-11-03 the image build applies the patch to the newest 2.x release (`docker/kicad-happy/install.py`) instead of holding a fixed version; a release the patch no longer applies to, such as one that already includes the fix, fails the build until the correction is re-derived or removed. Files report `owner-confirmed-upstream-license` | `fixtures/kicad-happy/ac4-false-positives/correction.patch` and `correction-LICENSE.txt` |
| T17 | `kicad-route` `routability-experiment/1` receipts (`halbritt/kicad-route`, `4f06368f` and `a0ed434`) | MIT (`kicad-route` `LICENSE`, Copyright (c) 2026 halbritt); `permission_status`: `unresolved-owner-decision-required` pending owner confirmation to publish producer-host paths | `tests/fixtures/k91-real/` (`PROVENANCE.md`, `SHA256SUMS`, sidecar and configuration JSONs) |
| KRT-515 | KiCadRoutingTools placement methods | MIT, notice in `crates/placement-engine/src/job.rs` | Rust planner and `src/agent_ee/placement_job.py` |
| KRT-DELTA | Historical KiCadRoutingTools research diff | MIT, separate release decision unresolved | `docs/research/krt-2026-10-24/d24a760/` |
| KICAD-ROUTE-IMPEDANCE | Impedance equations and saved geometry checks from kicad-route | MIT, upstream notice retained | `src/agent_ee/placement_impedance.py` |
| KICAD-ROUTE-NATIVE | kicad-route native engine, KiCad bridge and synthetic tests | MIT, with KiCad library terms for test footprints as described below | `crates/kicad-route/` |

The inventory gives each origin's repository, revisions, local source path,
license evidence and owner decision. The exact files are listed by rule, and
`python3 scripts/check_origins.py --list` expands the rules to one record per
file.

## Kinds of file

The inventory separates:

- material written here: `owned-source`, `owned-documentation`,
  `owned-fixture` and `owned-metadata`. Metadata names or describes
  third-party material without copying it, for example the donor scopes.
- `adapted-source`: only `src/agent_ee/checks.py`. It shares 29 distinct
  non-trivial lines with FOME-MC `eda.py` at `5b7b175`. `executor.py` shares
  3 generic lines with that file and is treated as agent-ee material.
- `copied-design`: copies and variants of design files from another project.
- `third-party-document`: verbatim documents, pages, firmware sources and
  text extractions.
- `retained-output` and `generated-design-output`: tool, coordinator and
  reviewer outputs, plus plots, renders, Gerber and drill files.
- `evidence-archive`: the 17 archives. Each holds a readable copy of its
  evidence directory, the captured inputs, and generated configuration.

Original fixtures (active SPICE, datasheet pins, DC path, hardware interface,
kicad-happy qualification, netclass, passive corners and closed loop) were
generated or hand-authored here. Their symbols and footprints were checked to
contain no stock library graphics. Each KiCad file in them is listed with a
recorded review.

## What the check enforces

`python3 scripts/check_origins.py` and `tests/test_file_origins.py` fail when:

- a file has no rule, two equally specific rules, or a rule path selects no
  file;
- a file that looks like third-party material is classified as agent-ee
  material without an exact-path rule that records a review. "Looks like"
  means a file type such as PDF, HTML, image, archive, KiCad design or library,
  Gerber or drill, C/C++ or PGP key. For agent-ee files, it also means
  content markers such as embedded KiCad text, PDF or HTML headers, rights
  notices and third-party project names;
- a retained `candidate.json` captured inputs from an origin that its rule
  omits, or a captured source matches no known origin;
- an archive omits an origin of the evidence directory it holds;
- a third-party origin is marked as proposed for MIT, or an origin is marked
  `owner-confirmed` without an `owner_record`, or with a structured
  `owner_record` that lacks a non-empty `date`, `decision` or `where`;
- an origin has a `license_basis` other than `upstream`, an agent-ee origin
  (`AE`, `AE-RUN`) has one, or an `owner-confirmed` origin with
  `license_basis` `upstream` lacks a structured `owner_record` with non-empty
  `date`, `decision`, `where`, `class` and `applies`.

A file is unresolved if any of its declared origins is unresolved. Otherwise,
if an `owner-confirmed` origin transitively lists an unresolved upstream origin
in `embedded_origins`, the file's status folds to `derived` and its inventory
entry names each embedded upstream origin `id` and `upstream_license` in
`upstream_origins`, so an owner decision admitting a derived sheet records the
upstream provenance without marking the file `owner-confirmed`. Otherwise a
file is `owner-confirmed-upstream-license` if any of its origins, declared or
embedded, has `license_basis` `upstream`: the owner approved publishing that
third-party material under its own upstream license, which is not agent-ee's
MIT grant. Otherwise a file is `owner-confirmed` if any of its origins is, or
proposed for MIT only when all of its origins are agent-ee origins. An unknown or self-referencing
embedded origin is an error.

Without `.git`, as in the container image, the check walks the checkout with
the `.gitignore` exclusions.

## Limits

- Evidence directories are classified as a whole. Their files were not
  reviewed one by one. The directory's origins are assigned because its
  packets, native reports and reviewer outputs embed or quote those designs.
- Origin detection relies on provenance records, captured-source paths, file
  types and content markers. Copying that leaves none of those traces would
  not be detected.
- License statements come from upstream files and installed packages at the
  cited revisions. "No license found" means no grant is known. This page does
  not give legal advice and does not settle anyone's rights.
- Agent-ee material was written by the owner and by AI agents working under
  the owner's direction. How AI authorship and provider terms affect copyright
  was not analysed.
- KiCad is installed, not vendored. `geometry_probe` and `dc_geometry_probe`
  import `pcbnew` in sandboxed child processes. `benchmark.verify_pcb_protection`
  imports it inside the `seeded_benchmark.py` preparation process. The fixture
  generators also import it. Whether these imports satisfy decision 6 ("GPL
  tools are called as processes, never linked") for distribution is open.
- The container image clones kicad-happy (MIT; its `LICENSE` stays in the
  image) and installs KiCad, ngspice and Ubuntu packages under their own
  licenses. Publishing an image would be a separate distribution, which this
  inventory does not cover.

## Owner decision needed

One question for Heath, answered per part:

> Do you approve (1) MIT for agent-ee material (`AE`, `AE-RUN`) with the
> copyright line `Copyright (c) 2026 Heath (GitHub: halbritt)`, and (2) MIT for
> the FOME-MC RC fixture and `eda.py`-derived logic (T1, T2), as their sole
> author? (3) Do you confirm that T3–T13 stay excluded from MIT and unresolved
> until you choose, per origin, to obtain permission, add the upstream notices,
> or keep only links, revisions and hashes in future trees?

Parts 1 and 2 are permissions only the owner can give. Part 3 covers other
parties' material, which the owner cannot relicense. Removing those files from
published history, or deciding the decision 6 question above, needs separate
owner decisions.

## Recording a decision

Set the origin's `permission_status` to `owner-confirmed` and add an
`owner_record` with the date, the decision and where the owner gave it. The
check refuses a confirmed status without that record. For third-party
material the owner approves publishing under its own upstream license, also set
`license_basis` to `upstream` and give the structured record a `class` (for
example `owner-relayed`) and the scope it `applies` to; its files then report
`owner-confirmed-upstream-license`, never `owner-confirmed`. A decision to remove or
replace files is a separate change. Do not delete or rewrite retained evidence
to make the inventory pass.

### Tier-1 benchmark task provenance

The 18 PCBBench tasks in `fixtures/pcbschemagen-tier1/tasks/` retain the MIT
record from PCBSchemaGen-Benchmarks at
`baf1235ae6270419b8444ffe618632f17621a3f9`. Its verbatim notice is
[retained here](../references/pcbschemagen-benchmarks-LICENSE.txt).

The seven Open-Schematics-Eval tasks **104, 146, 176, 181, 208, 218 and 246**,
both their JSON and Markdown files, have a longer chain:
PCBSchemaGen-Benchmarks (MIT), derived from **Open Schematics: A Dataset of
Electronic Schematics and PCB Layouts from Hardware Projects**, by **bshada**,
Hugging Face, 2026 ([dataset and attribution](https://huggingface.co/datasets/bshada/open-schematics)),
derived from original source projects whose licences have not been reviewed.
The [dataset card](https://huggingface.co/datasets/bshada/open-schematics/blob/main/README.md)
declares [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/) and requires compliance with original source-project
licences. The [PCBSchemaGen_v2 README](https://github.com/HZou9/PCBSchemaGen_v2#license)
instead calls that dataset MIT. This inconsistency is unresolved; the
Open-Schematics task chain and the mixed Tier-1 manifest are **not licence-verified**.

T13 records these source groups separately and leaves publication status
unresolved. Its open owner question explicitly covers continued publication
of all 25 Tier-1 task specifications, their derivatives and the mixed manifest
in this public repository. The files remain in place pending that decision.

The retained task specifications were extracted into the Tier-1 subset and
wrapped with agent-ee interface and placement requirements; they are derivatives,
not unmodified copies of original project CAD. The upstream notices and this
attribution do not establish that the source-project licences have been satisfied.

## Native router and test inputs

Studio runs the bundled `kicad-route-engine route-native` process with
`--native-bridge tools/rust_engine_kicad.py`. The [import revision](../crates/kicad-route/UPSTREAM)
identifies the source in [halbritt/kicad-route](https://github.com/halbritt/kicad-route).
The legacy Python router and campaign state stay outside the import. The two
Rust engines have separate Cargo lockfiles. Each application download includes
the compiled engines, the upstream MIT notices and `RUST-NOTICES.txt`.

The source tree includes synthetic [routing tests](../crates/kicad-route/fixtures/)
and three [KiCad utilities](../crates/kicad-route/src/kicad_route/kicad/)
from the same revision. The portable and Debian packages omit both.
The [KiCad Libraries authors](https://gitlab.com/kicad/libraries/kicad-footprints)
provide the following footprints under [CC BY-SA 4.0 with the KiCad design-use exception](../crates/kicad-route/fixtures/bus_routing/Connector_PinHeader_2.54mm.pretty/LICENSE.md).
The library files retain these terms.

- The `Connector_PinHeader_2.54mm.pretty` directories contain unmodified
  1×01, 1×02 or 1×08 vertical headers, with the KiCad library license.
- `ac_matching/AcQualification.pretty` contains the 1×02 header and the
  `Capacitor_SMD/C_0402_1005Metric` footprint saved with local IDs, references,
  values and fixed positions by the upstream test generator.
- `delay_matching/Delay.pretty` contains a header terminal adapted by the
  upstream generator to use an undrilled top-side surface-mount pad.

The boards use the [KiCad library exception](https://www.kicad.org/libraries/license/).
The modules in `inter_pair_matching/PairQualification.pretty` come from the
router's own test generator.

### External benchmark inputs
- **Runtime-only benchmark inputs**: `benchmarks/krt-matched/boards.json` is the
  committed manifest of external benchmark repositories and commits; the
  third-party benchmark boards it fetches under `~/.cache/agent-ee-krt-bench/`
  stay external and runtime-only (never committed into `agent-ee`).
- The external One-Air-Max routing case uses the KiCad project at commit
  `f87615475ec8b349c979b22474eb1c3d2d284f65`. The local router lab keeps
  a placed, unrouted derivative and uses the original project rules. The
  upstream project carries CC BY-SA 4.0. [Project and licence](https://gitlab.com/kicad/code/kicad/-/blob/f87615475ec8b349c979b22474eb1c3d2d284f65/demos/openair-max/LICENSE.txt)
- The release's `RELEASE.json` records the exact router commit and binary
  hashes. Each Studio build includes the tool versions in `versions.txt`.
