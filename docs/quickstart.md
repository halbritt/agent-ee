# Your first KiCad project

The quickest route is [Studio](studio.md). Install the native dependencies, extract the Linux bundle, run `./studio` and select **Build board**. Choose **Design JSON** to change the circuit itself or start with `./studio --allow-prose` to describe another board.

The same build is available from a terminal. The following commands run from the extracted directory or a [built checkout](installation.md#checkout-and-links).

## Build offline

Choose a new folder for each run. All dimensions are in millimeters. The starter uses a 1.2 mm board. Use `--thickness-mm 1.6` when your parts require that profile.

```sh
./bin/agent-ee doctor --checks-only --router-checkout "$PWD/crates/kicad-route"
./bin/agent-ee starter --out "$HOME/rc-low-pass" \
    --resistance-ohm 10000 --capacitance-nf 100 --width-mm 30 --height-mm 20
./studio --open "$HOME/rc-low-pass"
```

Look in `$HOME/rc-low-pass/downloads/`. Read `checks.txt`, extract the KiCad project with its libraries and inspect the native schematic and routed PCB. Compare the actual board with the rendered PNGs and the 3D model. The ideal RC filter reaches about 63% of the input voltage after one time constant. Look for that value at 1 ms in `response.csv`.

A failed build returns a nonzero exit code. Look at `build.log`, `project.json` and the stage results under `build/`. If enough of the board exists to inspect, you can still open a draft. The [troubleshooting guide](troubleshooting-faq.md) covers individual stages.

## Change the design

Use the downloadable `design.json` with Studio's local editor. The design ties real KiCad symbols and footprints to pins, nets, physical constraints and checks. To run the lower-level steps yourself, copy the statement, edit the circuit and its checks together and compile into fresh directories.

```sh
mkdir -p "$HOME/board-lab"
cp "$HOME/rc-low-pass/design.json" "$HOME/board-lab/design.json"
./bin/agent-ee design capture "$HOME/board-lab/design.json" --out "$HOME/board-lab/captures"
./bin/agent-ee design compile "$HOME/board-lab/design.json" \
    --captures "$HOME/board-lab/captures" --out "$HOME/board-lab/bundle"
./bin/agent-ee build run "$HOME/board-lab/bundle/build-plan.json" --out "$HOME/board-lab/run"
```

The hand-assembly design uses local KiCad libraries. Supplier-captured designs need separate sourcing information. See the [design format](design-compile.md) and [build stages](build-workflow.md) for the differences.

## Inspect before ordering

Use the [Studio output guide](studio.md#read-the-outputs) to check fabrication files and remaining physical work. A complete route can still violate design rules. Passing software checks also leaves electrical and physical questions for engineering review. Inspect the actual Gerber and drill layers and confirm all parts, orientations and dimensions with the intended supplier.

For a standalone interactive 3D inspection of a saved board, use [view3d](cli-reference.md#view3d). For scripted builds see the [CLI reference](cli-reference.md).
