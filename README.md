# agent-ee

**Design a small board in a local browser, inspect the routed result and open it in KiCad.** Start offline with the editable RC filter, bring your own design JSON or let a subscribed model turn a short brief into a design you can check.

[Download Studio for Linux](https://github.com/halbritt/agent-ee/releases/tag/v0.2.0-rc.1) · [First board](docs/studio.md) · [Manual](docs/README.md) · [CLI](docs/cli-reference.md)

![Studio's editable RC filter with a 30 × 20 mm concept sketch and the ideal response curve](docs/studio-preview.png)

## Try it

Use Linux x86-64 with glibc 2.39+, Python 3.12+, KiCad 10, its Python bindings and stock libraries, NumPy, SciPy, Pillow, ngspice, Bubblewrap and Poppler. The [setup guide](docs/studio.md#start-studio) lists the packages. If your Debian or Ubuntu repositories provide KiCad 10, download the amd64 package and `SHA256SUMS` into the same folder.

```sh
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./agent-ee-0.2.0rc1-amd64.deb
agent-ee studio
```

Prefer to run from a folder? Download the portable tarball and `SHA256SUMS`, check the SHA-256 as above, then run

```sh
tar -xzf agent-ee-0.2.0rc1-linux-x86_64.tar.gz
cd agent-ee-0.2.0rc1-linux-x86_64
./studio
```

Select **Build board**. The starter takes a signal through a resistor to a capacitor and an output header. Change the values or enter a target cutoff, then compare the calculated response with the ngspice result. The result view includes the saved schematic, copper, KiCad renders, a rotatable 3D model and the actual check findings.

For setup help, open **Toolchain** in Studio or run `agent-ee studio --check` (`./studio --check` in the portable folder). Both test the native tools and sandbox without building a board.

Studio serves the workspace on loopback. The starter and the hand-assembly JSON editor work without network access or a model. To send a brief to a signed-in Codex subscription, start with `./studio --allow-prose`. Review the proposed design choices, requirement links and unsupported items before relying on the result.

### Use the CLI

```sh
./bin/agent-ee starter --out "$HOME/first-filter"
./studio --open "$HOME/first-filter"
./bin/agent-ee starter --out "$HOME/wider-filter" --resistance-ohm 4700 --width-mm 38
```

These commands use the extracted directory. For a system installation replace `./bin/agent-ee` with `agent-ee` and `./studio` with `agent-ee studio`. Each run creates a new directory. Open `downloads/` for the KiCad project, inspection files and any manufacturing package. The [quickstart](docs/quickstart.md) covers editing the circuit and rerunning the compiler.

### Build from source

Use a checkout for development and commands that use repository test boards, benchmark inputs or campaign profiles. The Linux packages omit those files.

```sh
git clone https://github.com/halbritt/agent-ee.git
cd agent-ee
/usr/bin/python3 scripts/build_native.py
./studio
```

The build uses Rust and Cargo to install both engines inside this checkout. [kicad-route](crates/kicad-route/) is included with its KiCad bridge. The release works without a second checkout, a Python router environment or a system-wide engine installation. See [installation](docs/installation.md) for development and container options.

## How a build works

| Step | What you can inspect |
| --- | --- |
| [Describe the circuit](docs/design-compile.md) | Parts, pins, values, exact nets, board outline, groups, connector edges and electrical checks. [Prose generation](docs/design-generate.md) also records quotes and model choices. |
| [Compile the design](docs/build-workflow.md) | Resolved KiCad symbols, footprints and models. The hand-assembly profile uses local parts. The supplier path uses captured sourcing data. |
| [Place](docs/placement-job.md) and [route](docs/routing-adapter.md) | The saved native board, placement measurements, track length, vias and remaining connections. |
| [Check and export](docs/fab-package.md) | Native ERC and DRC, parity, topology, declared functional or simulation checks, fabrication geometry and the package for that board. |

**Inspect offline** with `inspection.html`. It embeds the available renders, drawings, measurements and check results in one printable file. Anyone with a browser can read it.

**Open the project** by extracting `kicad-project.zip` and opening the `.kicad_pro` file. **Inspect fabrication** by loading `bare-board.zip` in a Gerber viewer. Check assembly positions, the BOM and via requirements in `manufacturing.zip`. Drafts keep the available findings and withhold manufacturing downloads. Edits in KiCad need fresh checks and exports.

## What the checks cover

The compiler supports two copper layers and a nominal thickness of 1.2 or 1.6 mm. For round plated holes, Studio compares modeled pins with the saved drills. Read the [fit notes](docs/studio.md#check-through-hole-parts) before choosing parts. The starter checks its pin assignments, passive topology and an ideal unloaded step response. `checks.txt` describes the actual coverage, remaining warnings, net-class size comparisons and bench work for each build. A hand-assembly BOM leaves purchasing fields blank. Check ratings, package fit, assembly orientation and supplier rules before ordering. No board is ordered or physically tested by Studio.

### Qualification designs

The [system acceptance report](docs/system-acceptance.md) describes a 17-part acquisition board built through the seven stages. Earlier [requirements benchmarks](docs/design-generate.md#benchmark) exposed omissions even in designs that passed their automated checks. Treat a model's interpretation as a proposal.

In the [six-board routing benchmark](docs/benchmarks/krt-matched-2026-11-09.md#studios-bundled-router-on-the-original-six-placements-2026-12-29), the [bundled router](crates/kicad-route/UPSTREAM) passed three boards at their original placements. Archived stock KiCadRoutingTools outputs passed two when checked again with KiCad 10.0.9. Both passed Complex Hierarchy and Flat Hierarchy, with 9 vias in total for the bundled router and 50 for stock. Flat Hierarchy retained two clearance errors. The bundled router also closed all 128 open connections on StickHub with zero DRC errors.

## The review workflow

Existing KiCad projects can use [review and inspection](docs/cli-reference.md#review-and-resume), [campaigns](docs/cli-reference.md#campaign-and-verify-campaign) and the [operator runbook](docs/operator-runbook.md). These workflows support additional engineering review. The default Studio build runs automated checks only.

## Repository map

- [Design and build code](src/agent_ee/), [placement engine](crates/placement-engine/) and [router](crates/kicad-route/)
- [CLI reference](docs/cli-reference.md), [manual](docs/README.md) and [glossary](GLOSSARY.md)
- [Test commands](TEST_INFRA.md), [contributor instructions](AGENTS.md) and [benchmarking](docs/benchmarking-guide.md)

## License

Agent-ee uses the [MIT license](LICENSE) for its own code. The router, adapted placement methods and three.js retain their upstream MIT notices. The Linux bundle includes Rust dependency notices. See [third-party origins](docs/third-party-origins.md) and the [file inventory](docs/file-origins.json) for scope. Historical captures, design files, libraries and supplier materials have separate terms. They are excluded from the Linux runtime download.
