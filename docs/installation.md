# Installation and environment

## Install Studio

Start with the [Linux release bundle](studio.md#start-studio) for browser and
CLI use. It includes both native executables and the local viewer. Extract the
whole directory, keep its files together and run `./studio`. You can launch it
from anywhere. Projects are stored separately from the software.

## Tested environment

The Studio build host runs Ubuntu 26.04.1 x86-64, Python 3.14.4, KiCad 10.0.9
with matching libraries and Python bindings, ngspice 45.2, Bubblewrap 0.11.1,
NumPy 2.3.5, SciPy 1.16.3 and Poppler 26.01.0. The Linux archive targets
`x86_64-unknown-linux-gnu`. The included `RELEASE.json` records source and
engine versions. Check **Toolchain** in the browser to diagnose local
dependencies. It tests both sandbox startup and the available imports.

The container image uses Linux, Python 3.12, KiCad 10.0.7, corrected ngspice 47
and Bubblewrap 0.9.0. The simulator correction and exact build are documented in
[Container image](container.md). Earlier local review demonstrations used Claude
Code 2.1.302. Install subscription tools separately for the reviews that need
them. Testing covered Linux and KiCad 10. The native checks configure KiCad's
`10.0` settings directory and `KICAD10_*` paths.

The Python package declares version 0.2.0rc1 and Python `>=3.12` in
[pyproject.toml](../pyproject.toml). Orchestration uses the standard library.
The running interpreter must import KiCad's `pcbnew` bindings. The supported
source launcher uses `/usr/bin/python3`; a package entry point can use a different
interpreter. Doctor reports and probes the interpreter actually running it.
A virtual environment that hides system bindings is insufficient.

| Prerequisite | Use |
| --- | --- |
| `git` | Source revision provenance, checkout and evidence archives |
| `/usr/bin/python3` | Source launcher, geometry probe, orchestration |
| `agent-ee-placement` | Complete Rust placement planner; installed at `/usr/local/libexec/agent-ee/agent-ee-placement` in the image |
| `kicad-cli` | JSON ERC/DRC, schematic parity, native XML netlist |
| `pcbnew` / `_pcbnew` | Saved-board geometry and runtime identity |
| `kicad-route-engine` | Native routing engine and bridge supplied in the Linux bundle |
| `numpy`, `scipy` | Placement and numerical optimization in the system interpreter |
| `Pillow` | Automatic camera framing for Studio previews |
| `pdftoppm`, `pdftotext` | Previews and supplier document extraction via Poppler |
| `ngspice` | Passive transient check; also included in runtime fingerprints |
| `bwrap` | Filesystem/process/network isolation for invoked checks and reviewers |
| `claude`, `codex`, `agy` | Selected subscription reviewer/adjudicator harnesses; install those used by your profile |
| Scope-declared measurement producer | Additional installed executable under `/usr`, matching the pinned digest; captured parser/program/model inputs are supplied by the scope |
| `bash` | Link installer |

The optional [3D PCB viewer](pcb-viewer.md) also needs
`kicad-cli pcb export glb` with copper, silkscreen and solder-mask export options,
plus a browser with WebGL support. Install the matching KiCad 3D model libraries
for footprint model references to resolve. The viewer bundles its browser
dependencies and does not require a reviewer harness or subscription inference.

[Native 3D still renders](pcb-renders.md) require `kicad-cli pcb render` with
the high-quality, floor and board-stackup-color options (tested with KiCad
10.0.7). They use the standard Python library and require no browser. Stock
component models may come from the installed libraries, a local `--models`
cache, or explicitly requested `--fetch-models` downloads.

Bubblewrap must actually be allowed to create the required namespaces and mount
view. An installed binary alone does not establish that. Native execution in
the [control demonstration](../evidence/rc-verified/control/REPORT.md) exercised
the boundary; the tests also attempt a forbidden candidate write.

KiBot, kicad-happy, document conversion tools, Herdr, Cairn and Gemini were
available to the builders. The normal review command does not require those
systems. Herdr is not the runtime scheduler: the CLI starts its own bounded
review subprocesses. Explicit profiles select Claude, Codex or Agy; see [profiles](reviewer-profiles.md).

## Checkout and links

For development, install the [Studio dependencies](studio.md#start-studio),
Git, a native linker and current stable Rust with Cargo. The build uses the
two committed Cargo lockfiles, compiles the engines and runs the placement
tests. The first build downloads Rust dependencies. Subsequent builds can
use `--offline`. On shared hosts use `mise run build:native` for admission.

```sh
git clone https://github.com/halbritt/agent-ee.git
cd agent-ee
/usr/bin/python3 scripts/build_native.py
./bin/agent-ee doctor --checks-only --router-checkout "$PWD/crates/kicad-route"
./studio
```

Use `./bin/agent-ee` directly to keep all changes local to the checkout. Run
`./scripts/install.sh` only if you also want CLI and agent skill links.

The link installer creates the following symlinks to your checkout.

| Destination | Target |
| --- | --- |
| `~/.local/bin/agent-ee` | `bin/agent-ee` |
| `~/.agents/skills/agent-ee` | `skills/agent-ee` |
| `${CODEX_HOME:-$HOME/.codex}/skills/agent-ee` | `skills/agent-ee` |
| `~/.claude/skills/agent-ee` | `skills/agent-ee` |

Ensure `~/.local/bin` is on your shell's `PATH`. The source launcher uses the
system Python and locates source relative to its resolved checkout. It also
propagates that source directory to fresh native Python subprocesses. You can
always invoke `./bin/agent-ee` from the checkout without installing links.

Running the installer again is harmless when the existing symlinks point to
this checkout. It refuses any unrelated existing file or link and exits 1.
An earlier link can have been created before a later conflict is encountered;
the installer is not a transactional rollback operation. Inspect a conflicting
destination before moving or removing it, then rerun the installer.

For the recognized uv agent-ee console-link case, the refusal names
`--migrate-uv-launcher`. After inspecting the link, rerun
`./scripts/install.sh --migrate-uv-launcher` to preserve it as
`~/.local/bin/agent-ee.uv-backup` and install the source-launcher link.
An existing backup, unrelated target or regular executable is refused. The
uv environment remains installed. See [captured runtime](recovery-runtime.md).

The skill links follow the checkout, but the skill text currently points users
to `~/git/agent-ee` for source examples. If installing elsewhere, use the actual
checkout path and the CLI reference rather than assuming that convenience path.
The source launcher works without a separate Python environment. The Python
console entry point alone lacks the native executables and runtime files.

## Rust placement engine

Placement uses the standalone Rust executable for the complete planning request.
Python retains KiCad capture, board writing and native checks, and remains the
independent parity reference. A missing or failed planner is an error; planning
does not compile an executable or fall back to the reference implementation.

The [image build](../Dockerfile) compiles and tests the planner with the existing
digest-pinned Rust 1.99.1 toolchain and committed
[Cargo.lock](../crates/placement-engine/Cargo.lock). It fetches locked dependencies
before running the Rust tests and release build offline. The CPU target is
portable `x86-64`, not the build host's CPU. The final image contains the binary
and its adjacent `.json` receipt, with no Rust compiler or Cargo installation.
The Linux Studio download contains the tested binary and the adjacent JSON
file. A Python wheel alone lacks both engines and the source-layout runtime
resources. The supported entry point is `bin/agent-ee`, which verifies the
local planner at `build/placement-engine/agent-ee-placement` and selects it
for child processes. For legacy development an explicit `AGENT_EE_RUST_PLANNER`
can override this. The link installer never needs elevated privileges.

[scripts/build_placement_engine.py](../scripts/build_placement_engine.py) separates
dependency acquisition (`fetch`), offline unit tests and compilation (`build`),
and compiler-free receipt validation (`verify`). Verification checks the binary,
Cargo lock, compiler identity, Rust sources, compiled locality data and build
script against the receipt. Rebuilding an updated checkout requires installing
the new binary and receipt together.

## Bundled router and Linux packages

The source tree includes the production native engine and its Python bridge
under `crates/kicad-route`. The [routing adapter](routing-adapter.md#result-compatibility)
documents discovery and explicit overrides. Building the application reads
only the in-tree sources and Cargo dependencies. It does not start, update or
consume any router development campaigns.

Maintainers can refresh the sources from a local checkout using
`/usr/bin/python3 scripts/import_router.py /path/to/kicad-route --ref REVISION`.
Choose the current committed revision at the start of the run. The script
reads a Git archive and writes the native source, tests, bridge, upstream
notice and revision under `crates/kicad-route`. Review the diff and rebuild.
Run `mise run test:router` and `mise run test:studio` after `mise run build:native`.
The latter selects both engines from the current checkout for a complete
offline starter build and the Studio checks. It requires KiCad and its libraries.
The Rust format parity case and the placement tests use synthetic projects
included with the source. To run those placement tests without a sibling
checkout, point the test runner at the bundled engine.

```sh
AGENT_EE_KICAD_ROUTE_CHECKOUT="$PWD/crates/kicad-route" \
  mise run test:strict -- --jobs=1 test_placement_job_ac_matching test_placement_job_bus
```

To reproduce the download, start from a clean committed checkout after
`build:native` and run `mise run package:linux` or
`/usr/bin/python3 scripts/package_release.py`. Use the same `--target-dir`
for both commands if you set a custom cache. The archive and `SHA256SUMS`
go to `build/release/` unless you set `--out`. Add `--deb` on an amd64 host with `dpkg-dev` for the application-menu package. The script collects license
notices from the local Cargo cache. Verify the extracted copy with the
[browser installation check](../TEST_INFRA.md#studio-in-a-browser). It clears
router and planner overrides and builds the first board from that copy.

## Container image

The [captured acquisition and esp_prog runtime procedure](recovery-runtime.md)
provides a pinned-image execution path, offline input inventory and native
checkpoint harness. It does not install host tools or claim release acceptance.

The [Dockerfile](../Dockerfile) pins the demonstrated toolchain: KiCad
10.0.7 with stock symbols, footprints, templates and `pcbnew` bindings, corrected
ngspice 47, Bubblewrap 0.9.0 and Python 3.12, the installed kicad-happy analyzer and
kicad-route with KRT at the head of its main branch when the image is built (recorded) for the routing stage, the Rust placement engine,
and this checkout
installed through the source launcher. It contains no reviewer harness or credential, so it supports
checks-only reviews and CI, not agent reviews. The
[container reference](container.md) explains how each pin is enforced.

```sh
docker build -t agent-ee:local .
docker run --rm --network none \
  --security-opt seccomp=unconfined --security-opt apparmor=unconfined \
  --security-opt systempaths=unconfined \
  agent-ee:local agent-ee doctor --checks-only
```

### Host privileges for Bubblewrap

Bubblewrap still isolates every native check inside the container. To create its
namespaces, the container needs three relaxations of Docker's default
confinement. The tool sandbox gets no network:

| Option | Grants |
| --- | --- |
| `--security-opt seccomp=unconfined` | Removes Docker's syscall filter so the non-root user can call `unshare` for a user namespace; kernel permission checks still apply |
| `--security-opt apparmor=unconfined` | Removes Docker's `docker-default` AppArmor profile, which denies the mounts Bubblewrap makes. The project ships and loads no AppArmor profile (owner direction 2026-10-23; see [security](security.md#outer-container-confinement)) |
| `--security-opt systempaths=unconfined` | Removes Docker's `/proc` masks so a fresh `proc` can be mounted in the new PID namespace; also exposes masked `/proc` entries to the container |

`apparmor=unconfined` is enough only where the host does not restrict
unprivileged user namespaces (`kernel.apparmor_restrict_unprivileged_userns=0`,
as on the project hosts). Where that sysctl is `1`, Bubblewrap fails with
`Failed RTM_NEWADDR: Operation not permitted`, as the first hosted CI run did;
project CI and the action set it to `0` on such a runner.

Run as a non-root user: the image's `agentee` user, or `--user "$(id -u):$(id -g)"
-e HOME=/tmp` when a mounted workspace must stay owned by you. `--privileged`,
`--cap-add SYS_ADMIN` and container root are not needed and grant more. Setting that sysctl needs `sudo` permission and affects every unconfined
application on the host, which is an explicit administrator decision on a
self-hosted machine. If the relaxations are missing, the native checks fail
and the run is incomplete; agent-ee never falls back to unsandboxed execution. See
[Bubblewrap inside the container](container.md#bubblewrap-inside-the-container)
for each failure message and what each option exposes.

### Sample consumer workflow

The reusable [action](../action.yml) runs a checks-only review in the image,
uploads the run directory as an artifact and writes the report to the job
summary. It judges the outcome from `result.json`: it fails only when a declared
check reports a defect, coverage is incomplete, or the result is missing,
malformed or refused by `agent-ee verify`. The expected exit 1 of a checks-only
review is not a failure. No model review runs.

A hosted sample run is not used. The owner answer (decision #13), owner-relayed
by agent-519 (class: owner-relayed, agent-drafted, unconfirmed; Plane AGENTEE-16 comment cf9e4e48-3e00-46da-9b4d-1d6f7eaac858, 2026-10-22T19:26:16Z), reads verbatim:
"I don't think we can use github CI for this, so c." No sample workflow is
committed. `scripts/consumer_sample.py run seeded` runs the RC fixture with the
seeded resistor defect locally and expects the `check_failed` verdict with the
`rc-step` row (`vout_1ms=0.0951625 outside [0.62, 0.65]`); `run control` expects
`checks_passed`. See [Sample consumer run](container.md#sample-consumer-run-local-only).
A consumer project uses the action in its own repository with its own scope, a
pinned reference to this repository and the triggers it chooses, for example
`pull_request:`:

```yaml
name: agent-ee checks
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  checks:
    runs-on: ubuntu-24.04
    timeout-minutes: 90
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
      - uses: halbritt/agent-ee@REF  # replace REF with a reviewed commit SHA
        with:
          scope: fixtures/rc/seeded.scope.json
          output-directory: build/agent-ee/rc-seeded
          max-seconds: "900"
          artifact-name: rc-seeded-run
```

Inside an agent-ee checkout, `uses: ./` runs the local copy, as an agent-ee
checkout's own workflow would. For a real board, use your own scope and requirements; the fixture's
limits apply only to that filter. agent-ee's own CI runs once a day (scheduled) and on
manual dispatch (owner decision 2026-10-22; see the [container reference](container.md#project-ci)). It runs the RC fixtures directly in the image and judges them
with the same gate, but it does not call the action and uploads no run directory.
A run directory of the seeded scope contains the captured stock KiCad library files, so keep it local.
Inputs, verdicts and the local evidence for this behavior
are listed in the [container reference](container.md#reusable-action).

## Subscription authentication

Studio needs no subscription to build the starter or local hand-assembly
designs. To generate designs from prose, run `./studio --allow-prose`.
Install the native Codex executable with its adjacent executable
`codex-code-mode-host` and use a signed-in ChatGPT profile. The standard
standalone location is detected automatically. If needed, point
`AGENT_EE_CODEX_BINARY` at the native binary and `AGENT_EE_CODEX_AUTH_HOME`
at the directory holding the signed-in profile. Otherwise the CLI uses
`CODEX_HOME` or `~/.codex`. The toolchain panel checks local prerequisites
without consuming subscription quota.

Authenticate each selected harness through its subscription workflow. Credential
paths, native executable discovery and overrides are documented in
[reviewer profiles](reviewer-profiles.md). No API key is required.

The credential file is mounted read-only during inference and is not copied
into retained evidence. The child receives a cleared environment; parent API
keys and alternate provider configuration are not passed through. An unavailable
credential, auth failure or exhausted quota leaves that review incomplete. There
is no API-key or OpenRouter fallback. Do not copy credential contents into a
scope, report, issue or archive.

`doctor` reports its actual Python interpreter, prefix, launcher and source;
its Python version and binding probes use that interpreter. It probes executable
versions and prints
the SHA-256 of each probed binary, including the resolved Rust planner. An
adjacent planner build receipt is hashed and checked against that binary when
present. `--router-checkout DIR` additionally records and verifies the checkout (a clean
commit; the image's own checkout must hold its install record's commit) and its
installed routing backend; failure makes doctor exit 1. Doctor does not
read the credential file, validate subscription access, run a real sandboxed
check, or perform inference. A passing doctor report is prerequisite evidence
only. Run the fixture described in the [operator guide](operator-guide.md) for
actual integration.

## Native libraries and models

Review does not expose the host's live user library configuration. Declare the
effective project tables, external libraries and stock libraries in the scope.
The provided fixture expects stock resources under `/usr/share/kicad`; adjust
the scope's source paths if your installation differs. Candidate destinations
are described in the [scope reference](scope-reference.md).

No general SPICE model bundle is installed by agent-ee. The existing generator
uses ideal populated passive values. Capturing an active-device model alone
does not make that generator understand or simulate it.

## Upgrade and removal

Commit or preserve local work before updating the checkout. Updating Python
implementation files changes the review policy fingerprints; prior results
must be rerun under the new implementation or inspected with their matching
historical source version. Updating a README alone does not change those Python
fingerprints. Native tool upgrades also invalidate runtime freshness.

To uninstall discovery, inspect each destination above with `readlink`, then
unlink only the links targeting this checkout. This does not require deleting
designs, captured evidence or the repository. Do not remove another installation's
files merely because their names match. After moving a checkout, recreate the
links from the new location.
