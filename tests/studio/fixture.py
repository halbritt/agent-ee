"""Serve self-contained browser fixtures. No builds, subscriptions or user files."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import signal
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "src"))

from agent_ee.render3d import render_board
from agent_ee.studio_intent import starter
from agent_ee.viewer import build_viewer


def prepare(root):
    assets = ROOT / "src/agent_ee"
    public = root / "public"
    session = public / "fixture"
    jobs = session / "api/jobs"
    jobs.mkdir(parents=True)
    shutil.copytree(assets / "studio_assets", public, dirs_exist_ok=True)
    shutil.move(public / "index.html", session)
    shutil.copytree(assets / "viewer_assets/vendor", public / "vendor")

    board = ROOT / "fixtures/rc/control/rc_filter.kicad_pcb"
    build_viewer(board, root / "model")
    render_board(board, root / "renders", views=("isometric",), quality="basic", width=800, height=600, jobs=1)
    shutil.copyfile(root / "model/board.glb", session / "board.glb")
    shutil.copyfile(root / "renders/rc_filter-3d-isometric.png", session / "perspective.png")

    files = [dict(file=name, url="/fixture/" + name, label=label, group="inspection",
                  bytes=(session / name).stat().st_size)
             for name, label in [("board.glb", "3D model"), ("perspective.png", "Isometric")]]
    first = starter()
    common = dict(name="Browser fixture", mode="starter", created="2026-01-02T03:04:05Z",
                  values={field["id"]: field["default"] for field in first["fields"]})
    complete = dict(common, id="finished", state="complete",
                    stages=[dict(label="Render", state="complete", seconds=2)],
                    output=dict(files=files, views=dict(model="board.glb", perspective="perspective.png"),
                                warnings=["Test fixture. The model is for visual inspection only."],
                                checks=[dict(label="Electrical rules", state="unknown", detail="Not run")],
                                bom=[dict(references="R1", value="10k", quantity=1, footprint="0603")]))
    failed = dict(common, id="failed", state="failed", error="Fixture failure. Check toolchain settings.",
                  stages=[dict(label="Schematic", state="failed", detail="KiCad unavailable.")])
    for job in [complete, failed]:
        (jobs / job["id"]).write_text(json.dumps(job))
    config = dict(starter=first, ready=True, version="test", tools=[], jobs=[complete, failed],
                  prose=False, prose_reason="Start Studio with --allow-prose and sign in to Codex.")
    (session / "api/config").write_text(json.dumps(config))
    return public


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="studio-ui-") as root:
        site = prepare(Path(root))
        handler = partial(SimpleHTTPRequestHandler, directory=str(site))
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
            server.serve_forever()


if __name__ == "__main__":
    main()
