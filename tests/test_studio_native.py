"""First-run path with installed KiCad libraries and the normal native toolchain."""

import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent_ee import build_workflow, checks, native_run, retained_run, studio_intent
from agent_ee.storage import read_json
from tests.toolchain import require_toolchain


class NativeStarterTests(unittest.TestCase):
    def test_transient_time_units_across_the_parameter_range(self):
        require_toolchain(native=True, tools=('ngspice',))
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for r, c, source, output in ((100, 1, 'IN', 'OUT'), (1592, 100, 'IN', 'OUT'),
                                     (1_000_000, 1000, 'IN', 'OUT'), (10_000, 100, '/SIG+', '/sig-'),
                                     (2200, 100, 'IN', '/GND-')):
            with self.subTest(ohms=r, nanofarads=c, source=source, output=output):
                design = studio_intent.starter_design(dict(resistance_ohm=r, capacitance_nf=c))
                components = {}
                for ref, part in design['parts'].items():
                    lib, symbol = part['lib_id'].split(':')
                    components[ref] = dict(libsource=dict(lib=lib, part=symbol), value=part['value'], dnp=False)
                params = dict(design['rc_transient'], ground_net=design['ground'],
                              input_net=source, output_net=output)
                names = {'IN': source, 'OUT': output}
                nets = {names.get(net, net): pins for net, pins in design['nets'].items()}
                deck, *_, wanted = checks.build_deck(dict(nets=nets, components=components), params)
                inputs, work = root / f'in-{r}', root / f'out-{r}'
                inputs.mkdir()
                (inputs / 'deck.cir').write_text(deck)
                (inputs / 'control.sp').write_text(
                    '* RC time unit check\n.control\nsource /candidate/deck.cir\n'
                    'run\nwrite /work/result.raw\nquit\n.endc\n.end\n')
                command = ['ngspice', '-n', '-b', '-o', '/work/ngspice.log', '/candidate/control.sp']
                execution = native_run.run(native_run.Intent('check', command, timeout=60),
                                           inputs=inputs, work=work)
                self.assertEqual(execution['execution'], 'ok', execution)
                measured, failures, _ = checks.analyze_sim(work, wanted)
                self.assertFalse(failures)
                self.assertAlmostEqual(measured['one_tau']['measured'], 0.63212, delta=.003)
                self.assertAlmostEqual(measured['five_tau']['measured'], 0.99326, delta=.001)

    def test_offline_rc_starter_produces_checked_kicad_and_hand_assembly_files(self):
        require_toolchain(native=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Board builder's bench – 基板 ")))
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
