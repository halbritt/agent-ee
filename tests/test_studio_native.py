"""First-run path with installed KiCad libraries and the normal native toolchain."""

import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_ee import build_workflow, retained_run, studio_intent
from agent_ee.storage import read_json
from tests.toolchain import require_toolchain


class NativeStarterTests(unittest.TestCase):
    def test_offline_rc_starter_produces_checked_kicad_and_hand_assembly_files(self):
        require_toolchain(native=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        job = root / "job"
        with patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network request")):
            plan = studio_intent.prepare_starter({}, root / "bundle")
            report = build_workflow.run(plan, job)
        if not report["accepted"]:
            failures = []
            for result in job.glob("**/review/result.json"):
                failures.extend(
                    f"{check['id']} {check['summary']}"
                    for check in read_json(result)["checks"]
                    if check["execution"] != "ok" or check["outcome"] not in ("pass", "info")
                )
            self.fail("\n".join([report.get("reason", report["status"]), *failures]))

        package = retained_run.completed_stage(job, "package", report)
        project = package.candidate / "project"
        for suffix in ("kicad_pro", "kicad_sch", "kicad_pcb"):
            self.assertGreater((project / f"rc_filter.{suffix}").stat().st_size, 0)
        self.assertIn("${KIPRJMOD}/3dmodels/", (project / "rc_filter.kicad_pcb").read_text())
        self.assertTrue(list((project / "3dmodels").rglob("*.step")))

        review = package.directory / "review"
        checks = {row["id"]: row for row in read_json(review / "result.json")["checks"]}
        for cid in ("erc", "drc", "topology", "functional-rules", "parts", "rc-step",
                    "fab", "fab-roundtrip"):
            with self.subTest(cid=cid):
                self.assertEqual((checks[cid]["execution"], checks[cid]["outcome"]), ("ok", "pass"))
        sim = checks["rc-step"]["details"]
        self.assertEqual(sim["producer"]["tool"], "ngspice")
        self.assertAlmostEqual(sim["measurements"]["one_tau"]["measured"], 0.632, delta=0.01)
        self.assertAlmostEqual(sim["measurements"]["five_tau"]["measured"], 0.993, delta=0.01)

        files = review / "work/fab/fab"
        self.assertEqual(read_json(files / "manifest.json")["assembly"], "hand")
        self.assertGreater((files / "gerbers.zip").stat().st_size, 0)
        with (files / "bom.csv").open(newline="") as stream:
            bom = list(csv.DictReader(stream))
        for row in bom:
            self.assertFalse(any(row[key] for key in ("LCSC Part #", "Manufacturer", "Partnumber")))
        self.assertEqual({ref: row["Comment"] for row in bom for ref in row["Designator"].split(",")},
                         {"J1": "1x02 2.54mm", "J2": "1x02 2.54mm", "R1": "10k", "C1": "100n"})
        with (files / "cpl.csv").open(newline="") as stream:
            self.assertCountEqual([row["Designator"] for row in csv.DictReader(stream)],
                                  ["J1", "J2", "R1", "C1"])
