# agent-ee Studio for Linux

Design a small two-layer board in your browser, open the result in KiCad and inspect the files for fabrication. The first build works offline with installed KiCad libraries. The optional brief editor uses a signed-in Codex subscription.

## Start Studio

Use the [Linux x86-64 downloads](https://github.com/halbritt/agent-ee/releases/tag/v0.2.0-rc.1). Download `SHA256SUMS` alongside the package you choose and run the commands in that folder. Stop if the filename and digest do not check out.

Check `apt-cache policy kicad` before installing. Look for a **10.x** candidate. If your repositories offer a different major version, see KiCad's [Linux distribution packages](https://www.kicad.org/download/linux-distros/) or its [Ubuntu installation guide](https://www.kicad.org/download/details/ubuntu/). Studio needs the system command-line tools, Python bindings and libraries. Installing only a desktop app in a separate sandbox leaves those dependencies missing.

The router looks for `kicad-cli` on `/usr/bin:/bin`. If Toolchain reports two different KiCad executables, check for an older local installation ahead of the system package on your search path.

### With the package manager

On Debian or Ubuntu with KiCad 10 available, use the amd64 package. It declares the required libraries and installs both native engines and an application-menu entry. Check the proposed packages before approving the installation.

```sh
sha256sum --check --ignore-missing SHA256SUMS
sudo apt install ./agent-ee-0.2.0rc1-amd64.deb
agent-ee studio
```

You can launch **agent-ee Studio** from the desktop after installation. In the examples below use `agent-ee` wherever you see `./bin/agent-ee` and `agent-ee studio` wherever you see `./studio`.

If your shell cannot find the `studio` command, check `command -v agent-ee` and `agent-ee --version`. An older installation under `~/.local/bin` can take precedence. Run `/usr/bin/agent-ee studio` to open the desktop package directly. The portable folder always uses its own installation. Check it with `./studio --version`.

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

The Linux downloads include the CLI, the editable examples and both native engines. Use the [source checkout](https://github.com/halbritt/agent-ee#build-from-source) for commands that depend on repository test boards, benchmark inputs or campaign profiles. Those files stay out of the application packages.

## Make a board

1. On **New board**, start with the RC low-pass filter. Choose **Board thickness** to match the parts, or keep the 1.2 mm default. The starter makes a 30 × 20 mm board with two headers, a 10 kΩ resistor and a 100 nF capacitor. Try other values or dimensions. The sketch shows the idea before placement.
2. Select **Build board**. The local tools resolve parts, draw the schematic, place components, route copper, check the saved project and generate output files. A failed build shows where it stopped. If a schematic exists, inspect the draft and available diagnostics.
3. Compare the schematic, copper layers and 3D views. Check that square pin 1 carries IN on J1 and OUT on J2. Pin 2 on each header is ground. The default ideal filter has a 1 ms time constant. Its response to a 1 V step should reach about 0.632 V after 1 ms and 0.993 V after 5 ms. The simulation assumes ideal components with no output load.
4. Open **Nets**, search for a net or pin and select a pad, trace or via. Hide either copper layer to follow connections. The map shows trace centerlines, pad outlines and holes. Where KiCad cannot supply a pad outline, the map marks its center. Check the copper plots and Gerbers for the final shapes and filled zones.
5. Choose **All files** to save a complete local copy, including any original brief. To open the board in KiCad, extract the whole `kicad-project.zip` and open the `.kicad_pro` file named in `OPEN-ME.txt`. Keep the model and library folders beside it. **Build tool versions** lists the program and router revisions used. Use **Builds** to return to a design or start another version.

Allow several minutes for a first build. On the shared Linux test host, the two examples below took about six minutes each. Native checks, manufacturing exports and rendering took most of that time. Open **Build stages** to follow progress.

The placement search tries different starting layouts within a time budget. A busy machine can complete fewer steps, so identical inputs can produce different component positions, routes and track lengths. **Overview** and `checks.txt` show the completed steps and flag a shortened search when the planner records one. Judge each result by its own saved board and check reports.

**Schematic and netlist** creates the drawing and transfers its connections to the board. KiCad runs the final electrical and board rule checks (ERC and DRC) during **Checks and fabrication**. Studio and the starter CLI show how many reports have arrived and which view is rendering. The count includes both passing and failing checks. See **Checks** for the results.

In **3D**, drag to orbit, scroll to zoom and drag with the right mouse button to pan. Select the camera button to save your current angle as a PNG. With the view focused, use the arrow keys to rotate, `+` and `-` to zoom and `F` to fit the board again. **Render**, **Top** and **Bottom** are still images generated by KiCad.

To start with a frequency, select **Set resistance from cutoff**. Keep your capacitor value and enter a target in hertz. Studio compares the resulting ideal cutoff for the [standard E24 resistor values](https://www.vishay.com/docs/28372/e-series.pdf) or rounds the calculated resistance to whole ohms. Read the predicted frequency and difference from your target, then choose **Apply resistance**. The estimate uses `1 / (2πRC)`. Actual parts have tolerance, and attached circuits can change the response.

To build from a terminal, choose a new output directory each time.

```sh
./bin/agent-ee starter --out "$HOME/first-filter"
./bin/agent-ee starter --out "$HOME/another-filter" \
    --resistance-ohm 4700 --capacitance-nf 47 --width-mm 34 --height-mm 22
```

Use **Edit as new board** on a result to return to its original inputs. For a completed hand-assembly starter or generated board, **Edit local JSON copy** opens the saved circuit in the offline editor. This creates a new design when you build. The previous result and any comparisons against the original brief stay with the original build.

Open a finished command-line run with `./studio --open "$HOME/first-filter"`. It appears in **Builds** for the current session. You can edit a copy without modifying the original. The `downloads/` directory contains the same project, previews and reports as Studio. Keep the enclosing directory for the design inputs, intermediate stages and logs. Builds opened through the browser live under `$XDG_DATA_HOME/agent-ee/studio` (normally `~/.local/share/agent-ee/studio`). Use `./studio --workspace DIR` to choose another location. Studio runs one build per workspace at a time.

To inspect several finished designs side by side in separate tabs, repeat `--open`. Studio opens the first. Select the others in **Builds** or open their links in new tabs. The original directories stay in place.

```sh
./studio --open "$HOME/first-filter" --open "$HOME/another-filter"
```

## Change the circuit

**Design JSON** opens an editable `agent-ee.design/1` statement. Start from the current filter, paste a design or open a saved `design.json`. Supply the connections, witness checks, parts, footprints and physical requirements together. Use `"assembly": "hand"` for this local path. Keep the checks aligned with the circuit you intend to build. The [design format guide](https://github.com/halbritt/agent-ee/blob/v0.2.0-rc.1/docs/design-compile.md) covers supported components and constraints. The compiler supports two copper layers. Set `board.thickness_mm` to 1.2 or 1.6 to select the matching [fabrication profile](design-compile.md).

For a second offline circuit, choose **Design JSON → Try 555 oscillator**. The editor opens a hand-assembly copy of the bundled eight-part timer without supplier codes. Expand **Connections** to see which pins belong to each net. While the board builds, select a net and follow a pin to its component. The design checks include the timer connections and the distances from the bypass capacitor to the supply and return pins. Frequency, duty cycle and output drive still need bench measurements.

**Prose generation** is off by default. If Studio is already open, choose **Save brief** to keep your text. Wait for any build to finish and press **Ctrl+C** in the Studio terminal to release the workspace. Install the native Codex CLI and sign in with your ChatGPT subscription. From the extracted folder, run

```sh
./studio --allow-prose
```

For the Debian package, run `/usr/bin/agent-ee studio --allow-prose`. In the new session choose **Describe → Open text file** to restore your saved brief.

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
| `inspection.html` | Open **Inspection report** in any local browser or print to PDF. The file embeds the available KiCad images, check results, parts and simulation readings. Expand the full notes before printing to include the limitations and detailed findings. |
| `checks.txt`, `erc.json`, `drc.json` | Check the scope, native findings, model coverage, routing sizes and outstanding bench work. |
| `schematic.pdf`, PNG views, `board.glb` | Inspect the geometry. If WebGL is unavailable use the static images. |
| `response.csv` | Drag on the **Signal** chart or use the arrow keys to inspect plotted ngspice samples. The CSV contains the full trace. |
| `bare-board.zip` | Open this flat archive in a bare-board preview. It has the checked Gerber layers and two Excellon drill files, one for plated holes and one for unplated holes. |
| `manufacturing.zip` | Read `ORDERING.txt` for thickness, layers, the checked fabrication profile and any through-hole fit notes. The package also includes the individual layers, drills, maps, the original plot archive, BOM, positions, via instructions and manifest. |
| `gerbers.zip` | Use the original plot archive when you also want the reference drill drawings. The legends in `*-drl_map.gbr` may extend past the board outline. The hole coordinates come from the `.drl` files. |
| `bom.csv`, `cpl.csv` | Review the bill of materials and component positions against the board and your assembly process. |
| `all-files.zip` | Save the individual downloads together. Keep this archive private and share only the manufacturing files your supplier asks for. |
| `assembly.html` | Choose **Parts → Hand assembly guide**. Open the downloaded file offline or print it. Both maps look from the front, even for bottom parts. The cross marks the footprint origin. In the detail view, squares mark pads numbered 1. Check polarity against the part data. |

### Check through-hole parts

Open **Checks → Pin clearance and board thickness** when the board has through-hole pins. Studio measures the widest part of each modeled lead inside the board, relative to its own hole center. The **radial gap** is the nominal drill radius minus that distance. A negative number means the rigid model overlaps the nominal hole. Check whether a retention feature is designed to flex. Do not change drill sizes based on the model alone.

The comparison uses the exported KiCad assembly and round plated through-holes. Within each hole the model must show one connected surface spanning the board. Slots, missing models, mismatched mesh edges and ambiguous geometry can leave pins unmeasured. A positive gap describes the modeled position only. Check the exact part, insertion path, plating, tolerance and finished hole with your supplier. Select **Review pin fit** when a warning appears. Studio also includes fit notes in the inspection and manufacturing downloads and carries warnings into the hand assembly guide and the project archive’s `OPEN-ME.txt`.

For recognized KiCad through-hole footprints from the [JST XH](https://www.jst-mfg.com/product/pdf/eng/eXH.pdf), [VH](https://www.jst-mfg.com/product/pdf/eng/eVH.pdf) and [PH](https://www.jst-mfg.com/product/pdf/eng/ePH.pdf) families, Studio also compares nominal board thickness with the family data sheet. A single listed thickness uses the project’s ±10% screening band. A published range is compared directly. This is a reminder based on the footprint. Confirm the exact component and use the design’s `thickness_fit` declaration for specific part limits.

If all traces and pours are on one side, KiCad can export copper on just that face and show the plated pads separately. Studio uses the two saved copper thicknesses to locate both faces. The core, visible copper and pads must agree with the saved stackup or the pin clearance stays unknown.

**Oscillator example.** The timer declares a 1.2 mm board. JST lists 1.6 mm for XH headers, and the library models have bent leads. Review the board thickness and pin geometry before considering fabrication. Changing the thickness does not resolve a lead overlap by itself. The [XH drawing](https://www.jst-mfg.com/product/pdf/eng/eXH.pdf#page=2) treats the hole dimensions as reference values.

### Before ordering

Load **Bare board** first. Compare the edge cuts, drill alignment and copper layers with the saved KiCad project. Resolve any pin fit warnings before choosing supplier settings. If you need a different board thickness, rebuild and recheck the design. Matching only the supplier form to the connector would leave the saved project and its checks out of date.

For the verified design, enter the nominal thickness and copper settings on the supplier form. The flat layer and drill files alone do not select them. Check the outline dimensions against `ORDERING.txt` and read `via-treatment.txt` inside `manufacturing.zip` for any via-in-pad requirements. Check which files and process options your supplier expects. Store each build in a separate folder. The project name and KiCad board filename appear on the inspection report and hand assembly guide.

Hand-assembly designs refer to models relative to the extracted project. For a supplier project with a `lib3d` folder, launch KiCad with `KICAD10_3DMODEL_DIR` set to that folder’s absolute path to use the same models as the checks and renders.

Read every warning and check the widths and drills against your net classes and manufacturer rules. Open **Checks → Manufacturing rules** to find the captured fabrication profile, its date and the copper weight when available. For example, the starter uses a two-layer profile for 1 oz copper. A passing profile check covers only the selected limits. Read the individual results in `checks.txt` and confirm that your supplier's current process, stackup and limits match the design.

For hand assembly the BOM gives values and footprints. Manufacturer and ordering fields are blank. Choose the exact parts, voltage and power ratings, tolerances and package variants. Check pin 1, mating orientation, enclosure clearance and the plotted layers.

The hand-assembly `cpl.csv` uses each footprint's KiCad origin and angle. Positions are absolute millimetres with the sign of Y reversed. The printable guide measures right and down from the top left of the board bounds. For example, with the board starting at (100, 100) mm in KiCad, a CPL position of (125, −110) mm appears 25 mm right and 10 mm down in the guide. Studio applies no supplier-specific rotation or centroid corrections for hand assembly. Confirm the assembler's convention before using this file for machine placement.

Recheck the board if you edit the KiCad files. The exports and check results refer to the version that produced them. Neither software checks nor a rendering prove electrical correctness, physical fit, supplier acceptance or operation on a bench. Studio does not order boards.

## More help

- If a build stops, expand **Build stages** and read the error. Keep the run folder for diagnosis. A draft can help you find the problem. Rebuild from **Edit as new board** after correcting the inputs or the toolchain.
- The internal review report in `build.log` can say `incomplete` even after export. Studio requests automated checks only. A full engineering review also needs the independent reviews and decisions described in the [build workflow](https://github.com/halbritt/agent-ee/blob/v0.2.0-rc.1/docs/build-workflow.md). Use **Checks** and `checks.txt` to see which tests actually passed and what remains open.
- To print a private link without opening a browser, use `./studio --no-browser`.
- Run `./studio --check` from the extracted folder or `agent-ee studio --check` after package installation. This tests the same tools and sandbox as Studio, prints setup advice and exits. A missing required tool returns a nonzero status. Add `--allow-prose` to check for the local Codex executable and profile without calling a model.
- Keep the extracted directory intact. Extract updates into a fresh directory and reopen the same workspace.
- [Manual](https://github.com/halbritt/agent-ee/blob/v0.2.0-rc.1/docs/README.md) · [Source and installation](https://github.com/halbritt/agent-ee/tree/v0.2.0-rc.1) · [Report an issue](https://github.com/halbritt/agent-ee/issues)

Use `RELEASE.json` for the compiled versions and source revision. Read `LICENSE` for the MIT license and scope, `docs/third-party-origins.md` for upstream sources and `RUST-NOTICES.txt` for native dependency licenses.
