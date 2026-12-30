"""Exercise Studio's HTTP and browser code without user workspaces or model calls."""

import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import signal
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agent_ee import studio, studio_http, studio_intent, studio_job, studio_render  # noqa: E402
from agent_ee.storage import digest  # noqa: E402


def net_map():
    """Test hit detection at the viewport center and at nonzero board offsets."""
    front, back = "F.Cu", "B.Cu"
    both = [front, back]

    def pad(ref, number, xy, through=False):
        return dict(ref=ref, number=number, at=xy, layers=both if through else [front],
                    drill_mm=1 if through else 0)

    def trace(layer, points):
        return dict(layer=layer, width_mm=.3, points=points)

    return dict(width_mm=30, height_mm=16, origin=[-5, -6], layers=both,
                outlines=[[[-5, -6], [25, -6], [25, 10], [-5, 10], [-5, -6]]],
                nets=[
                    dict(name="IN", length_mm=4, vias=[],
                         pads=[pad("J1", "1", [-3, 2], True), pad("R1", "1", [1, 2])],
                         tracks=[trace(front, [[-3, 2], [1, 2]])]),
                    dict(name="OUT", length_mm=18,
                         pads=[pad("R1", "2", [4, 2]), pad("J2", "1", [22, 2], True)],
                         tracks=[trace(front, [[4, 2], [16, 2]]), trace(back, [[16, 2], [22, 2]])],
                         vias=[dict(at=[16, 2], layers=both, diameter_mm=.6, drill_mm=.3)]),
                    dict(name="GND", length_mm=0, vias=[], tracks=[],
                         pads=[pad("J1", "2", [-3, 4.54], True), pad("J2", "2", [22, 4.54], True)]),
                ])


class Fixture:
    """Synthetic build states with real native previews from the RC test fixture."""

    def __init__(self, root):
        self.root = root
        self.starter = studio_intent.starter()
        common = dict(name="Browser fixture", mode="starter", created="2026-01-02T03:04:05Z",
                      values={field["id"]: field["default"] for field in self.starter["fields"]})
        complete = dict(common, id="1" * 32, state="complete",
                        stages=[dict(label=label, state="complete", seconds=1)
                                for label in studio_job.LABELS.values()])
        failed = dict(common, id="2" * 32, state="failed", error="Fixture failure. Check toolchain settings.",
                      stages=[dict(label="Schematic", state="failed", detail="KiCad unavailable.")])
        self.jobs = {job["id"]: job for job in (complete, failed)}
        folder = root / complete["id"] / "downloads"
        folder.mkdir(parents=True)
        board = Path("/candidate/rc_filter.kicad_pcb")
        views = {"nets": "nets.json"}
        (folder / "nets.json").write_text(json.dumps(net_map()))
        for view in ("model", "perspective"):
            path = studio_render._render(ROOT / "fixtures/rc/control", root / view, board, view, [])
            shutil.copyfile(path, folder / path.name)
            views[view] = path.name
        drc = dict(coordinate_units="mm", kicad_version="fixture", violations=[], schematic_parity=[],
                   unconnected_items=[dict(description="Missing connection", severity="error",
                                           items=[dict(description="R1 pad 1", pos=dict(x=1, y=2))])])
        (folder / "drc.json").write_text(json.dumps(drc))
        files = [dict(file=path.name, label=path.stem.title(), bytes=path.stat().st_size,
                      group="reports" if path.name == "drc.json" else "inspection", sha256=digest(path))
                 for path in sorted(folder.iterdir())]
        complete["output"] = dict(
            files=files, views=views, warnings=["Test fixture with synthetic check data."],
            checks=[dict(label="Board rules", state="warning", detail="One example issue")],
            fit=dict(summary="Synthetic example with three of four pins measured.", review=True,
                     notes=["Test data only. Check actual parts, plating and insertion clearance."],
                     rows=[dict(ref="J1", pin="1", hole_mm=1, gap_mm=.043, state="clear", detail=""),
                           dict(ref="J1", pin="2", hole_mm=1, gap_mm=0, state="contact", detail=""),
                           dict(ref="J2", pin="1", hole_mm=1, gap_mm=-.012, state="interference", detail=""),
                           dict(ref="J2", pin="2", hole_mm=None, gap_mm=None, state="unknown",
                                detail="Slotted or non-circular drill.")]),
            bom=[dict(references="R1", value="10k", quantity=1, footprint="0603")],
            response=dict(step_v=1, output_net="OUT", samples=[[0, 0], [1, .63], [3, .95]],
                          measurements=[dict(at_ms=1, measured=.63, min=.62, max=.64, within_limits=True)]))

    def config(self, *, probe=True):
        return dict(starter=self.starter, ready=True, version="test", tools=[], jobs=list(self.jobs.values()),
                    prose=False, prose_reason=studio.prose_unavailable(None))

    def project_dir(self, key):
        return self.root / key

    def get(self, key):
        # Open directly by URL. These immutable progress snapshots never block
        # other tests' submissions or involve a subscription.
        if key in ("4" * 32, "5" * 32):
            if key.startswith("4"):
                example = studio_intent.offline_examples()[0]
                request = dict(name=example["title"], mode="design", design=json.dumps(example["design"]))
                current = "placement-routing"
            else:
                request = dict(name="Voltage divider", mode="prose",
                               requirements="Make a 3.3 V voltage divider for hand assembly.\n"
                                            "Use two 10 kΩ resistors and 2.54 mm headers.")
                current = "intent"
            inputs = studio_job.validate_request(request, prose=True)
            stages, state = [], "complete"
            for step, label in studio_job.LABELS.items():
                stages.append(dict(id=step, label=label, state="running" if step == current else state))
                if step == current:
                    state = "pending"
            return dict(inputs, id=key, state="running", message=studio_job.LABELS[current],
                        created="2026-01-02T03:04:05Z", stages=stages)
        return deepcopy(self.jobs[key])

    def submit(self, data):
        inputs = studio_job.validate_request(data, prose=False)
        key = "3" * 32
        self.jobs[key] = dict(inputs, id=key, state="running", created="2026-01-02T03:04:05Z",
                              stages=[dict(label="Schematic", state="running")])
        return self.get(key)

    def cancel(self, key):
        job = self.jobs[key]
        job["state"] = job["stages"][0]["state"] = "cancelled"
        return self.get(key)


class FixtureHandler(studio_http.Handler):
    """Provide same-origin paths for the runner to open a build's hash route."""

    def do_GET(self):
        key = {"/fixture/timer": "4" * 32, "/fixture/brief": "5" * 32}.get(self.path)
        if key is None:
            return super().do_GET()
        self.send_response(302)
        self.send_header("Location", f"/fixture/#build/{key}")
        self.send_header("Content-Length", "0")
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    studio_http.ASSETS = ROOT / "src/agent_ee/studio_assets"
    with tempfile.TemporaryDirectory(prefix="studio-ui-") as root:
        with studio_http.serve(Fixture(Path(root)), args.port) as server:
            server.prefix = "/fixture/"
            server.RequestHandlerClass = FixtureHandler
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
            server.serve_forever()


if __name__ == "__main__":
    main()
