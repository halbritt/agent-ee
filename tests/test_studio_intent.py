"""Offline intent, local CAD and the contract for hand assembly."""

import argparse
import copy
from decimal import Decimal
import json
from pathlib import Path
import shutil
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from agent_ee import (
    build_plan, design, design_capture, design_compile, fab_consistency, fab_export,
    fab_package, hand_assembly, native_run, parts_manifest, parts_stage, parts_subset,
    qualification, studio, studio_intent,
)
from agent_ee.storage import read_json, write_json
from tests.test_design_compile import design_fixture
from tests.test_footprint_rules import hole_finding, recorded
from tests.test_parts_subset import comparison_fixture


class StarterTests(unittest.TestCase):
    def test_offline_copy_preserves_the_circuit_and_checks_without_supplier_choices(self):
        examples = studio_intent.offline_examples()
        self.assertEqual(examples[0]["title"], "555 oscillator")
        local = studio_intent.parse_local(json.dumps(examples[0]["design"]))
        original = read_json(Path(__file__).resolve().parents[1] / "fixtures/design-examples/555-oscillator.json")
        self.assertEqual(local.pop("assembly"), "hand")
        for part in original["parts"].values():
            del part["lcsc"]
        self.assertEqual(local, original)

    def test_controls_change_the_circuit_and_the_transient_criteria(self):
        defaults = {f["id"]: f["default"] for f in studio_intent.starter()["fields"]}
        self.assertEqual(studio_intent.validate_starter({}), defaults)
        first = studio_intent.starter_design({})
        design.validate(first)
        self.assertEqual(first["rc_transient"]["measurements"][0]["at_ms"], 1)
        self.assertEqual(first["parts"]["R1"]["value"], "10k")
        changed = studio_intent.starter_design(dict(
            resistance_ohm=4700, capacitance_nf=220, width_mm=44, height_mm=26))
        design.validate(changed)
        self.assertEqual(changed["parts"]["R1"]["value"], "4700")
        self.assertEqual(changed["parts"]["C1"]["value"], "220n")
        self.assertEqual(changed["board"]["width_mm"], 44)
        self.assertEqual(changed["connectors"][0]["position_mm"], 14.27)
        self.assertAlmostEqual(changed["rc_transient"]["measurements"][0]["at_ms"], 1.034)
        text = design_compile.spec(changed)
        self.assertIn("1.034 ms", text)
        self.assertNotIn("JLCPCB stock", text)

    def test_refuses_ambiguous_or_unbounded_parameters(self):
        for values in ([], {"x": 1}, {"width_mm": True}, {"height_mm": 12.5},
                       {"resistance_ohm": float("inf")}, {"resistance_ohm": 0},
                       {"width_mm": "30"}, {"capacitance_nf": float("nan")},
                       {"height_mm": 10**400}, {"thickness_mm": "1.2"}, {"thickness_mm": 1.20001},
                       {"thickness_mm": float("nan")}, {"thickness_mm": True}, {"thickness_mm": {}}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                studio_intent.validate_starter(values)

    def test_nominal_thickness_is_explicit_in_the_editor_and_cli(self):
        parser = argparse.ArgumentParser()
        studio.configure_parser(parser.add_subparsers())
        options, = [f["options"] for f in studio_intent.starter()["fields"] if f["id"] == "thickness_mm"]
        self.assertEqual([item["value"] for item in options], [1.2, 1.6])
        for args, thickness in (([], 1.2), (["--thickness-mm", "1.6"], 1.6)):
            parsed = parser.parse_args(["starter", "--out", "filter", *args])
            self.assertEqual(parsed.thickness_mm, thickness)
            statement = studio_intent.starter_design({"thickness_mm": parsed.thickness_mm})
            self.assertEqual(statement["board"]["thickness_mm"], thickness)
            design.validate(statement)
        self.assertEqual(studio_intent.starter_design({})["board"]["thickness_mm"], 1.2)

    def test_transient_must_be_a_bounded_measurement_on_declared_nets(self):
        for change in (dict(input_net="absent"), dict(output_net="GND"), dict(output_net="IN"),
                       dict(step_v=True), dict(step_v=10**400), dict(stop_ms=0.5), dict(measurements=[]),
                       dict(measurements=[dict(name="a", at_ms=1, min=2, max=1)]),
                       dict(measurements=[dict(name="a", at_ms=1, min=1)])):
            value = studio_intent.starter_design({})
            value["rc_transient"].update(change)
            with self.subTest(change=change), self.assertRaisesRegex(design.DesignError, "rc_transient"):
                design.validate(value)

    def test_shipping_path_still_requires_supplier_parts(self):
        value = studio_intent.starter_design({})
        del value["assembly"]
        with self.assertRaisesRegex(design.DesignError, "lcsc"):
            design.validate(value)
        value["assembly"] = "hand"
        value["parts"]["R1"]["lcsc"] = "C1"
        with self.assertRaisesRegex(design.DesignError, "lcsc"):
            design.validate(value)

    def test_existing_directory_is_never_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileExistsError):
                studio_intent.prepare_starter({}, Path(tmp))


class LocalCaptureTests(unittest.TestCase):
    """Run the compiler on original test libraries, without a system CAD dependency."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        original = self.root / "original"
        self.purchased = design_fixture(original)
        self.value = copy.deepcopy(self.purchased)
        self.value["assembly"] = "hand"
        for part in self.value["parts"].values():
            del part["lcsc"]
        self.kicad = self.root / "kicad"
        self.captures = self.root / "captured"
        shutil.copytree(original / "cad", self.kicad / "symbols")
        shutil.copytree(original / "cad/Owned.pretty", self.kicad / "footprints/Owned.pretty")
        self.model = Path("Owned.3dshapes/R2.step")
        target = self.kicad / "3dmodels" / self.model
        target.parent.mkdir(parents=True)
        target.write_bytes(b"unit test model")
        fp = self.kicad / "footprints/Owned.pretty/R2.kicad_mod"
        fp.write_text(fp.read_text().rstrip()[:-1] +
                      ' (model "${KICAD10_3DMODEL_DIR}/Owned.3dshapes/R2.step"))\n')
        self.findings = {}
        self.enterContext(native_run.using(recorded(self.findings)))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("network")))
        self.enterContext(patch("agent_ee.kicad_route_attempt.resolve_kicad_route_checkout",
                                return_value=self.root / "router"))

    def capture(self):
        design_capture.capture_design(self.value, self.captures, kicad_root=self.kicad)

    def compile(self):
        self.capture()
        return design_compile.compile_design(self.value, self.captures, self.root / "bundle")

    def test_hand_assembly_compiles_without_an_http_request_or_purchasing_claims(self):
        plan_path = self.compile()
        plan = read_json(plan_path)
        self.assertEqual(plan["assembly"], "hand")
        self.assertNotIn("ratings", plan["parts"])
        self.assertTrue((self.captures / "footprint-rules/report.json").is_file())
        inputs = plan_path.parent / plan["source"]
        self.assertEqual((inputs / "project/3dmodels" / self.model).read_bytes(), b"unit test model")
        self.assertIn("${KIPRJMOD}/3dmodels/", (inputs / "Owned.pretty/R2.kicad_mod").read_text())
        self.assertTrue(all(not (inputs / path).exists() for path in
                            ("supplier", "stock", "named", "datasheets", "ratings.json")))
        mapping = read_json(inputs / "requirement-map.json")
        checks = {c["kind"]: c for req in mapping["requirements"] for c in req.get("checks", [])}
        self.assertLessEqual(qualification.HAND_MANDATORY, checks.keys())
        self.assertFalse({"cpl_rotation", "assembly_readiness"} & checks.keys())
        self.assertEqual(checks["fab_package"]["params"]["hand_assembly"], "parts.json")
        manifest = read_json(inputs / "parts.json")
        self.assertEqual(manifest["assembly"], "hand")
        for part in manifest["parts"]:
            self.assertEqual(part["value"], "10k")
            self.assertFalse({"lcsc", "mpn", "manufacturer", "stock"} & part.keys())
        inputs.joinpath("requirements-map").mkdir()
        shutil.copyfile(inputs / "spec.md", inputs / "requirements-map/spec.md")
        circuit = read_json(inputs / "circuit.json")
        circuit["components"][0]["value"] = "1k"
        write_json(inputs / "circuit.json", circuit)
        with self.assertRaisesRegex(ValueError, "declared value"):
            parts_stage.compile_parts(inputs, **plan["parts"])

    def test_changed_model_is_refused_before_publication(self):
        self.capture()
        (self.captures / "lib3d" / self.model).write_bytes(b"changed model")
        with self.assertRaisesRegex(design.DesignError, "R2.step"):
            design_compile.compile_design(self.value, self.captures, self.root / "bundle")
        self.assertFalse((self.root / "bundle").exists())

    def test_missing_models_have_install_guidance(self):
        (self.kicad / "3dmodels" / self.model).unlink()
        with self.assertRaisesRegex(design.DesignError, "install the KiCad 3D models"):
            self.capture()

    def test_no_height_source_is_refused_at_capture(self):
        fp = self.kicad / "footprints/Owned.pretty/R2.kicad_mod"
        fp.write_text(fp.read_text().split(" (model ")[0] + ")\n")
        with self.assertRaisesRegex(design.DesignError, "STEP model"):
            self.capture()

    def test_project_rewrites_only_model_nodes_and_supports_repeat_placements(self):
        from agent_ee.symbol_library import children, parse_sexpr

        path = "${KICAD10_3DMODEL_DIR}/Owned.3dshapes/R2.step"
        local = "${KIPRJMOD}/3dmodels/Owned.3dshapes/R2.step"
        raw = f'(footprint "Pair" (descr "{path}") (model "{path}") (model "{path}"))'.encode()
        footprint = parse_sexpr(design_compile._project_models(raw))
        self.assertEqual(children(footprint, "descr"), [["descr", path]])
        self.assertEqual(children(footprint, "model"), [["model", local], ["model", local]])

    def test_footprint_rule_failure_still_blocks_hand_assembly(self):
        self.findings["R1"] = [hole_finding("R1")]
        with self.assertRaisesRegex(design.DesignError, "native DRC"):
            self.capture()

    def test_hand_selection_cannot_hide_a_catalog_or_required_purchase(self):
        root = self.compile().parent / "inputs"
        original = read_json(root / "parts.json")
        for key, value in (("lcsc", "C1"), ("required", False), ("selection", {"kind": "named"})):
            changed = copy.deepcopy(original)
            changed["parts"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                parts_manifest.validate_manifest(changed)
        with self.assertRaises(ValueError):
            parts_manifest.validate_manifest(dict(original, catalog={}))
        supplier_plan = design_compile.compile_design(
            self.purchased, self.root / "original", self.root / "purchased")
        self.assertNotIn("assembly", read_json(supplier_plan))
        supplier_inputs = supplier_plan.parent / "inputs"
        checks = {c["kind"] for req in read_json(supplier_inputs / "requirement-map.json")["requirements"]
                  for c in req.get("checks", [])}
        self.assertLessEqual(qualification.TYPED_MANDATORY, checks)
        with self.assertRaisesRegex(ValueError, "hand"):
            hand_assembly.declared_parts(supplier_inputs, "parts.json")

    def test_manual_bom_groups_equal_parts_without_implying_a_supplier(self):
        root = self.compile().parent / "inputs"
        spec = dict(kind="parts_subset", id="parts",
                    params=dict(manifest="parts.json", netlist_check="netlist"))
        ctx = SimpleNamespace(scope=dict(checks=[spec]), inputs=root,
                              params=dict(hand_assembly="parts.json", netlist_check="netlist"))
        report = root / "parts-subset.json"
        write_json(report, dict(outcome="pass", coverage="complete"))
        parts = {r: dict(value="10k", footprint="Owned:R2", lcsc="", manufacturer="", partnumber="")
                 for r in ("R1", "R2")}
        components = {r: dict(orderable=[]) for r in parts}
        with patch("agent_ee.datasheet_facts.prerequisite", return_value=report):
            self.assertEqual(hand_assembly.bom_rows(ctx, components, parts),
                             [["R1,R2", "Owned:R2", "2", "10k", "", "", ""]])
            components["R1"]["orderable"] = ["MPN"]
            with self.assertRaisesRegex(ValueError, "purchasing"):
                hand_assembly.bom_rows(ctx, components, parts)
            components["R1"]["orderable"] = []
            parts["R1"]["value"] = "1k"
            with self.assertRaisesRegex(ValueError, "native value"):
                hand_assembly.bom_rows(ctx, components, parts)
            write_json(report, dict(outcome="defect", coverage="complete"))
            with self.assertRaisesRegex(ValueError, "passing native"):
                hand_assembly.bom_rows(ctx, components, parts)


class HandAssemblyTests(unittest.TestCase):
    def test_values_checked_in_native_inventory(self):
        document, native = comparison_fixture()
        document.update(assembly="hand")
        resistor = native["components"]["R1"]
        document["parts"][0]["value"] = resistor["value"]
        self.assertEqual(parts_subset.compare_inventory(document, native, [])["outcome"], "pass")
        for key, value in (("value", "different"), ("in_bom", False)):
            changed = copy.deepcopy(native)
            changed["components"]["R1"][key] = value
            self.assertEqual(parts_subset.compare_inventory(document, changed, [])["outcome"], "defect")

    def test_supplier_coverage_is_still_required_by_default(self):
        common = [dict(kind=k, params={}) for k in qualification.HAND_MANDATORY]
        scope = dict(checks=common)
        with self.assertRaisesRegex(ValueError, "assembly_readiness.*cpl_rotation"):
            qualification.manufacturing_coverage(dict(schema=build_plan.TYPED_SCHEMA), scope, [])
        plan = dict(schema=build_plan.TYPED_SCHEMA, assembly="hand", parts=dict(manifest="parts.json"))
        with self.assertRaisesRegex(ValueError, "bind"):
            qualification.manufacturing_coverage(plan, scope, [])
        with self.assertRaisesRegex(ValueError, "typed"):
            qualification.manufacturing_coverage(dict(plan, schema=build_plan.SCHEMA), scope, [])

    def test_no_mix_of_machine_and_hand_assembly(self):
        params = dict(hand_assembly="parts.json", netlist_check="netlist")
        for key in ("assembly_exclusion", "probe_manifest", "bom_variant", "copper_features"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                fab_export.validate_params(dict(params, **{key: "invalid"}))
        with self.assertRaises(ValueError):
            fab_package.validate_params(dict(params, assembly_profile="profile.json"))
        with self.assertRaises(ValueError):
            fab_package.validate_params(dict(params, hand_assembly="../parts.json"))
        with self.assertRaisesRegex(ValueError, "complete parts check"):
            hand_assembly._membership(params, {"checks": []})

    def test_unsourced_bom_requires_explicit_hand_assembly(self):
        row = ["R1", "Test:R", "1", "10k", "", "", ""]
        defects = []
        fab_consistency.check_bom([row], defects)
        self.assertEqual(defects[0]["code"], "empty_lcsc")
        defects.clear()
        fab_consistency.check_bom([row], defects, hand=True)
        self.assertEqual(defects, [])
        row[-1] = "C1"
        fab_consistency.check_bom([row], defects, hand=True)
        self.assertEqual(defects[0]["code"], "hand_assembly_supplier")

    def test_board_value_footprint_and_native_angle_are_all_checked(self):
        fp = dict(ref="R1", value="10k", fpid="Test:R", orientation_deg=-90)
        bom = [["R1", "Test:R", "1", "10k", "", "", ""]]
        cpl = {"R1": {"rotation": Decimal("270")}}

        def codes(footprint=fp, rows=bom, positions=cpl):
            defects = []
            hand_assembly.verify({"R1": ("Test:R", "10k")}, [footprint], rows, positions, defects)
            return {d["code"] for d in defects}

        self.assertFalse(codes())
        self.assertIn("hand_assembly_part", codes(dict(fp, value="1k")))
        self.assertIn("hand_assembly_part", codes(dict(fp, fpid="Other:R")))
        self.assertIn("hand_assembly_bom", codes(rows=[["R1", "Test:R", "1", "100k", "", "", ""]]))
        self.assertIn("hand_assembly_rotation", codes(dict(fp, orientation_deg=90)))
        self.assertIn("hand_assembly_inventory", codes(positions={}))
