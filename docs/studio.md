# agent-ee Studio for Linux

Design a small two-layer board in your browser, open the result in KiCad and inspect the files for fabrication. The first build works offline with installed KiCad libraries. The optional brief editor uses a signed-in Codex subscription.

## Start Studio

Use the [Linux x86-64 downloads](https://github.com/halbritt/agent-ee/releases/tag/v0.2.0-rc.1). Download `SHA256SUMS` alongside the package you choose and run the commands in that folder. Stop if the filename and digest do not check out.

### With the package manager

On Debian or Ubuntu with KiCad 10 available, use the amd64 package. It declares the required libraries and installs both native engines and an application-menu entry. Check the proposed packages before approving the installation.

```sh
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./agent-ee-0.2.0rc1-amd64.deb
agent-ee studio
```

You can launch **agent-ee Studio** from the desktop after installation. In the examples below use `agent-ee` wherever you see `./bin/agent-ee` and `agent-ee studio` wherever you see `./studio`.

### Run from a folder

The tarball contains the same program, placement engine and router. It uses your installed electronics tools. The native engines need x86-64 Linux with glibc 2.39 or newer. Run `getconf GNU_LIBC_VERSION` to check your system.

On a Linux system with KiCad **10** packages available, install the following dependencies. On Ubuntu the package names are

```sh
sudo apt install kicad kicad-symbols kicad-footprints kicad-packages3d \
    python3-numpy python3-scipy python3-pil ngspice bubblewrap poppler-utils
kicad-cli version
/usr/bin/python3 -c 'import pcbnew, numpy, scipy; print(pcbnew.GetBuildVersion())'
```

Both KiCad versions must start with `10.`. The system Python must be 3.12 or newer. The local KiCad libraries live in `/usr/share/kicad`. On distributions where the CLI and Python bindings are separate packages, install both. The native checks use unprivileged user namespaces with Bubblewrap. A sandbox failure stops the build. Check the **Toolchain** panel for missing dependencies.

```sh
sha256sum --check --ignore-missing SHA256SUMS
tar -xzf agent-ee-0.2.0rc1-linux-x86_64.tar.gz
cd agent-ee-0.2.0rc1-linux-x86_64
./studio
```

Leave the terminal open. If the browser does not open, copy the private loopback link from the terminal. It changes each time you start Studio. Press Ctrl+C to stop the server. There is no separate frontend build, router checkout, account or compiler required for the starter.

## Make a board

1. On **New board**, start with the RC low-pass filter. Keep the defaults for a 30 × 20 mm board with two headers, a 10 kΩ resistor and a 100 nF capacitor. Try other values or dimensions. The sketch shows the idea before placement.
2. Select **Build board**. The local tools resolve parts, draw the schematic, place components, route copper, check the saved project and generate output files. A failed build shows where it stopped. If a schematic exists, inspect the draft and available diagnostics.
3. Compare the schematic, copper layers and 3D views. Check that square pin 1 carries IN on J1 and OUT on J2. Pin 2 on each header is ground. The default ideal filter has a 1 ms time constant. Its response to a 1 V step should reach about 0.632 V after 1 ms and 0.993 V after 5 ms. The simulation assumes ideal components with no output load.
4. Open **Nets**, search for a net or pin and select a pad, trace or via. Hide either copper layer to follow connections. The map shows trace centerlines, pad outlines and holes. Where KiCad cannot supply a pad outline, the map marks its center. Check the copper plots and Gerbers for the final shapes and filled zones.
5. Choose **All files** to save a complete local copy, including any original brief. To open the board in KiCad, extract the whole `kicad-project.zip` and open the `.kicad_pro` file named in `OPEN-ME.txt`. Keep the model and library folders beside it. **Build tool versions** lists the program and router revisions used. Use **Builds** to return to a design or start another version.

To start with a frequency, select **Set resistance from cutoff**. Keep your capacitor value and enter a target in hertz. Studio compares the resulting ideal cutoff for the [standard E24 resistor values](https://www.vishay.com/docs/28372/e-series.pdf) or rounds the calculated resistance to whole ohms. Read the predicted frequency and difference from your target, then choose **Apply resistance**. The estimate uses `1 / (2πRC)`. Actual parts have tolerance, and attached circuits can change the response.

To build from a terminal, choose a new output directory each time.

```sh
./bin/agent-ee starter --out "$HOME/first-filter"
./bin/agent-ee starter --out "$HOME/another-filter" \
    --resistance-ohm 4700 --capacitance-nf 47 --width-mm 34 --height-mm 22
```

Use **Edit as new board** on a result to return to its original inputs. For a completed hand-assembly starter or generated board, **Edit local JSON copy** opens the saved circuit in the offline editor. This creates a new design when you build. The previous result and any comparisons against the original brief stay with the original build.

Open a finished command-line run with `./studio --open "$HOME/first-filter"`. It appears in **Builds** for the current session. You can edit a copy without modifying the original. The `downloads/` directory contains the same project, previews and reports as Studio. Keep the enclosing directory for the design inputs, intermediate stages and logs. Builds opened through the browser live under `$XDG_DATA_HOME/agent-ee/studio` (normally `~/.local/share/agent-ee/studio`). Use `./studio --workspace DIR` to choose another location. Studio runs one build per workspace at a time.

## Change the circuit

**Design JSON** opens an editable `agent-ee.design/1` statement. Start from the current filter, paste a design or open a saved `design.json`. Supply the connections, witness checks, parts, footprints and physical requirements together. Use `"assembly": "hand"` for this local path. Keep the checks aligned with the circuit you intend to build. The [design format guide](https://github.com/halbritt/agent-ee/blob/v0.2.0-rc.1/docs/design-compile.md) covers supported components and constraints. The compiler currently supports two copper layers and a 1.2 mm nominal board.

**Prose generation** is off by default. To enable it, install the native Codex CLI, sign in with your ChatGPT subscription, then run

```sh
./studio --allow-prose
```

The brief goes to the selected subscription model. The author can inspect stock CAD and, for supplier designs, look up parts and download supplier data. Only submit text you want the provider to process. The subscription must support the model you select. Use `--author codex:MODEL:EFFORT` to choose another available Codex model. Authentication or quota errors stop generation. Studio never falls back to an API key. An example brief is

> Design a two-layer, hand-assembled 3.3 V signal divider with a 10 kΩ upper resistor and a 10 kΩ lower resistor. Use two vertical 2-pin headers with signal on pin 1 and common ground on pin 2. Label the input and output. Use stock KiCad parts.

Check the choices and requirement links. A quotation shows where an idea came from. It cannot establish whether the design fulfills the requirement. Studio withholds the manufacturing download for incomplete requests, including untraced required items. Explicit assembly modes, layer counts and some metric board specifications are compared to the design. Review everything else yourself, especially the electrical behavior, component limits and placement.

## Read the outputs

| File | What to do with it |
| --- | --- |
| `kicad-project.zip` | Extract and open in KiCad. A draft may contain unfinished work. |
| `design.json` | Review or edit the exact design inputs. Prose projects also include the original brief and requirement mapping. |
| `versions.txt` | Identify the software versions and the agent-ee and kicad-route revisions that built the project. |
| `nets.json` | Inspect net names, pad locations, track paths and vias. The copper plots show the actual copper shapes. |
| `checks.txt`, `erc.json`, `drc.json` | Check the scope, native findings, model coverage, routing sizes and outstanding bench work. |
| `schematic.pdf`, PNG views, `board.glb` | Inspect the geometry. If WebGL is unavailable use the static images. |
| `response.csv` | Drag on the **Signal** chart or use the arrow keys to inspect plotted ngspice samples. The CSV contains the full trace. |
| `manufacturing.zip` | Collect the fabrication files and manifest for a checked build. |
| `gerbers.zip` | Inspect the actual copper, mask, silkscreen, outline and drills in a Gerber viewer. |
| `bom.csv`, `cpl.csv` | Review the bill of materials and component positions against the board and your assembly process. |
| `all-files.zip` | Save the individual downloads together. Keep this archive private and share only the manufacturing files your supplier asks for. |
| `assembly.html` | For hand assembly, choose **Parts → Hand assembly guide**. Open the downloaded file offline or print it. Each row maps one component to the front view, even for parts mounted on the bottom. |

### Before ordering

Hand-assembly designs refer to models relative to the extracted project. For a supplier project with a `lib3d` folder, launch KiCad with `KICAD10_3DMODEL_DIR` set to that folder’s absolute path to use the same models as the checks and renders.

Read every warning and check the widths and drills against your net classes and manufacturer rules. For hand assembly the BOM gives values and footprints. Manufacturer and ordering fields are blank. Choose the exact parts, voltage and power ratings, tolerances and package variants. Check pin 1, mating orientation, enclosure clearance, the supplier's stackup and the plotted layers. The position file uses native KiCad placement angles. Confirm the assembler's convention before using it.

Recheck the board if you edit the KiCad files. The exports and check results refer to the version that produced them. Neither software checks nor a rendering prove electrical correctness, physical fit, supplier acceptance or operation on a bench. Studio does not order boards.

## More help

- To print a private link without opening a browser, use `./studio --no-browser`.
- Check the native tools with `./bin/agent-ee doctor --checks-only --router-checkout "$PWD/crates/kicad-route"` from the extracted folder. For the Debian package, run `agent-ee doctor --checks-only --router-checkout /usr/lib/agent-ee/crates/kicad-route`.
- Keep the extracted directory intact. Extract updates into a fresh directory and reopen the same workspace.
- [Manual](https://github.com/halbritt/agent-ee/blob/v0.2.0-rc.1/docs/README.md) · [Source and installation](https://github.com/halbritt/agent-ee/tree/v0.2.0-rc.1) · [Report an issue](https://github.com/halbritt/agent-ee/issues)

Use `RELEASE.json` for the compiled versions and source revision. Read `LICENSE` for the MIT license and scope, `docs/third-party-origins.md` for upstream sources and `RUST-NOTICES.txt` for native dependency licenses.
