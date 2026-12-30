"""Geometric Studio advisory on synthetic KiCad-style GLBs, no native tools."""
import json
import math
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from agent_ee import native_run, studio_fit, studio_probe, studio_render
from agent_ee.storage import read_json


def _row(ref='J1', number='1', at=(12, 27), hole=1.1, reason=''):
    return dict(ref=ref, number=number, footprint='Test:Header', at_mm=list(at), hole_mm=hole,
                state='unknown', reason=reason, gap_mm=None)


def _report(*rows):
    return dict(total=len(rows), checked=0, rows=list(rows), reason='')


def _geometry():
    return dict(origin_mm=[10, 20], size_mm=[20, 12], thickness_mm=2, other={})


class Model:
    """Indexed side walls of boxes in mm, serialized as interleaved glTF in metres."""
    def __init__(self, copper=(0, 2)):
        self.data = bytearray()
        self.doc = dict(asset={'version': '2.0'}, scene=0, scenes=[dict(nodes=[0])],
                        nodes=[dict(children=[])], meshes=[], accessors=[], bufferViews=[])
        self.box('board_PCB', 20, 26, 10, 6, (.05, 1.95))
        self.box('board_copper', 20, 26, 10, 6, copper)

    def _accessor(self, data, kind, count, code, **extra):
        index = len(self.doc['accessors'])
        self.doc['bufferViews'].append(dict(buffer=0, byteOffset=len(self.data), byteLength=4+len(data), **extra))
        self.doc['accessors'].append(dict(bufferView=index, byteOffset=4, type=kind, count=count, componentType=code))
        self.data.extend(b'\0'*4 + data)
        return index

    def part(self, ref='J1', **pose):
        index = len(self.doc['nodes'])
        self.doc['nodes'][0]['children'].append(index)
        self.doc['nodes'].append(dict(name=ref, children=[], **(pose or dict(translation=[.012, 0, .027]))))
        return index

    def box(self, name='pin', x=0, z=0, dx=.3, dz=.4, ys=(-1, 3), *, top=None, end_x=None, parent=0, **pose):
        vertices, indices = bytearray(), bytearray()
        for y, width, center in zip(ys, (dx, top if top is not None else dx), (x, x if end_x is None else end_x)):
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                vertices.extend(struct.pack('<3fI', (center + width*a)/1000, y/1000, (z + dz*b)/1000, 0))
        for i in range(4):
            j = (i + 1) % 4
            indices.extend(struct.pack('<6H', i, j, j+4, j+4, i+4, i))
        pos = self._accessor(vertices, 'VEC3', 8, 5126, byteStride=16)
        idx = self._accessor(indices, 'SCALAR', 24, 5123)
        primitive = dict(attributes=dict(POSITION=pos), indices=idx, mode=4)
        self.doc['nodes'][parent]['children'].append(len(self.doc['nodes']))
        self.doc['nodes'].append(dict(mesh=len(self.doc['meshes']), **pose))
        self.doc['meshes'].append(dict(name=name, primitives=[primitive]))

    def write(self, path):
        self.doc['buffers'] = [dict(byteLength=len(self.data))]
        raw = json.dumps(self.doc).encode()
        raw += b' ' * (-len(raw) % 4)
        header = struct.pack('<4sIII4s', b'glTF', 2, 28 + len(raw) + len(self.data), len(raw), b'JSON')
        path.write_bytes(header + raw + struct.pack('<I4s', len(self.data), b'BIN\0') + self.data)


class PinFitTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'board.glb'
        self.model, self.geometry = Model(), _geometry()

    def analyze(self, *rows):
        self.model.write(self.path)
        return studio_fit.analyze(self.path, _report(*rows), self.geometry)

    def test_clips_both_ends_and_measures_signed_radial_gap_on_saved_nominal_holes(self):
        ref = self.model.part()
        # None of the pin vertices lie inside the board. Only the side walls do.
        self.model.box(parent=ref)
        self.model.box(parent=ref, x=2, top=.7)
        self.model.box(parent=ref, x=4)
        self.model.box(parent=ref, dx=8, dz=3, ys=(2, 4))  # body rests on copper
        result = self.analyze(_row(), _row(number='2', at=(14, 27)), _row(number='3', at=(16, 27), hole=1))
        self.assertEqual(result['checked'], 3, result)
        first, second, third = result['rows']
        self.assertEqual([r['state'] for r in result['rows']], ['clear', 'interference', 'contact'])
        self.assertAlmostEqual(first['gap_mm'], .05, places=5)
        # At the top plane x half-width is .6. The upper .7 is above the board.
        self.assertAlmostEqual(second['gap_mm'], .55 - math.hypot(.6, .4), places=5)
        self.assertAlmostEqual(third['gap_mm'], 0, places=5)

    def test_single_routed_face_uses_both_copper_faces_for_lead_clearance(self):
        for copper in ((1.95, 2), (0, .05)):
            with self.subTest(copper=copper):
                self.geometry['stackup_mm'] = [.05, 1.9, .05]
                self.model = Model(copper)
                self.model.box('board_pad', 12, 27, 1, 1, (-.005, 2.005))
                ref = self.model.part()
                self.model.box(parent=ref, top=.7)
                self.model.box(parent=ref, x=2, ys=(.05, 3))
                result = self.analyze(_row(), _row(number='2', at=(14, 27)))
                self.assertEqual(result['checked'], 1, result)
                self.assertAlmostEqual(result['rows'][0]['gap_mm'], .55 - math.hypot(.6, .4), places=5)
                self.assertEqual(result['rows'][1]['state'], 'unknown')

    def test_single_routed_face_requires_matching_stackup_copper_and_pads(self):
        for stack, copper, pads in (
            (None, (1.95, 2), (-.005, 2.005)),
            ([.05, 1.9, .05], (1.95, 2), None),
            ([.05, 1.9, .05], (1.95, 2), (.01, 2.005)),
            ([.05, 1.9, .05], (1.95, 2), (-.005, 2.06)),
            ([.04, 1.9, .06], (1.95, 2), (-.005, 2.005)),
            ([.05, 1.8, .05], (0, .05), (-.005, 2.005)),
            ([.05, 1.9, .05], (0, .03), (-.005, 2.005)),
        ):
            with self.subTest(stack=stack, copper=copper, pads=pads):
                self.model = Model(copper)
                self.geometry['stackup_mm'] = stack
                if pads:
                    self.model.box('board_pad', 12, 27, 1, 1, pads)
                self.model.box(parent=self.model.part())
                result = self.analyze(_row())
                self.assertEqual(result['checked'], 0, result)
                self.assertTrue(result['reason'])

    def test_saved_front_and_back_foil_are_read_separately(self):
        data = b'''(kicad_pcb (general (thickness 1.6))
            (layers (0 "F.Cu" signal) (2 "B.Cu" signal))
            (setup (stackup
                (layer "F.Cu" (type "copper") (thickness 0.07))
                (layer "dielectric 1" (type "core") (thickness 1.495))
                (layer "B.Cu" (type "copper") (thickness 0.035)))))'''
        self.assertEqual(studio_probe._two_layer_stackup(data), [.07, 1.495, .035])
        self.assertIsNone(studio_probe._two_layer_stackup(data.replace(b'(thickness 0.035)', b'')))
        self.assertIsNone(studio_probe._two_layer_stackup(data.replace(b'"B.Cu"', b'"In1.Cu"')))

    def test_parent_rotation_child_matrix_back_side_and_scale(self):
        half = math.sqrt(.5)
        front = self.model.part(rotation=[0, half, 0, half], translation=[.012, 0, .027])
        self.model.box(parent=front, x=2)
        back = self.model.part('X3', matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, .012, .002, .027, 1])
        self.model.box(parent=back, x=1, z=1, dx=.15, rotation=[1, 0, 0, 0], scale=[2, 1, 1])
        result = self.analyze(_row(at=(12, 25)), _row('X3', at=(14, 26)))
        self.assertEqual(result['checked'], 2, result)
        for row in result['rows']:
            self.assertAlmostEqual(row['gap_mm'], .05, places=5)

    def test_partial_and_missing_geometry_leave_gaps_unknown_per_hole(self):
        ref = self.model.part()
        self.model.box(parent=ref)
        self.model.box(parent=ref, x=2, ys=(-1, .75))
        self.model.box(parent=ref, x=2, ys=(1.25, 3))
        self.model.box(parent=ref, x=4, dx=.8)  # non-plated boss
        self.geometry['other']['J1'] = [[16, 27]]
        result = self.analyze(_row(), _row(number='1', at=(14, 27)), _row('X3'),
                              _row('U1', hole=None, reason='Slotted drill.'))
        self.assertEqual((result['total'], result['checked']), (4, 1), result)
        self.assertEqual(result['rows'][0]['state'], 'clear')
        for row in result['rows'][1:]:
            self.assertEqual(row['state'], 'unknown')
            self.assertTrue(row['reason'])
            self.assertIsNone(row['gap_mm'])

    def test_no_clearance_for_duplicate_name_unassignable_model_or_ambiguous_hole(self):
        self.model.box(parent=self.model.part())
        self.model.box(parent=self.model.part())
        self.model.box(parent=self.model.part('K1'), x=5)
        self.model.box(parent=self.model.part('K2'))
        result = self.analyze(_row(), _row('K1'), _row('K2'), _row('K2', '2'))
        self.assertEqual(result['checked'], 0)
        self.assertTrue(all(row['reason'] for row in result['rows']))

    def test_unrelated_feature_and_invalid_diameter_cannot_produce_signed_gaps(self):
        ref = self.model.part()
        self.model.box(parent=ref)
        self.model.box(parent=ref, x=4)  # separate feature without a matching drill
        self.model.box(parent=self.model.part('K1'))
        result = self.analyze(_row(), _row('K1', hole=float('nan')))
        self.assertEqual(result['checked'], 0, result)
        self.assertIn('single pin', result['rows'][0]['reason'])
        self.assertIsNone(result['rows'][1]['hole_mm'])
        self.assertTrue(all(row['gap_mm'] is None for row in result['rows']))

    def test_degenerate_faces_across_the_bore_are_not_a_pin_surface(self):
        self.model.box(parent=self.model.part())
        self.model.data[-48:] = struct.pack('<3H', 0, 6, 0) * 8
        result = self.analyze(_row())
        self.assertEqual(result['checked'], 0)
        self.assertIsNone(result['rows'][0]['gap_mm'])

    def test_staggered_parallel_strips_with_overlapping_projections_are_not_a_pin(self):
        ref = self.model.part()
        rotation = [0, math.sin(math.pi / 8), 0, math.cos(math.pi / 8)]
        # Diagonal strips straddle both axes in projection, but they are 0.14 mm
        # apart and neither spans the thickness nor crosses the center.
        self.model.box(parent=ref, z=-.09, dz=.02, ys=(-1, 1.25), rotation=rotation)
        self.model.box(parent=ref, z=.09, dz=.02, ys=(.75, 3), rotation=rotation)
        self.model.box(parent=ref, x=2)
        result = self.analyze(_row(), _row(number='2', at=(14, 27)))
        self.assertEqual(result['checked'], 1, result)
        first, second = result['rows']
        self.assertEqual(first['state'], 'unknown')
        self.assertIsNone(first['gap_mm'])
        self.assertIn('connected', first['reason'])
        self.assertEqual(second['state'], 'clear')

    def test_point_contact_alone_does_not_establish_a_continuous_pin_surface(self):
        ref = self.model.part()
        self.model.box(parent=ref, x=-.1, z=-.1, dx=.1, dz=.1, ys=(-1, 1))
        self.model.box(parent=ref, x=.1, z=.1, dx=.1, dz=.1, ys=(1, 3))
        result = self.analyze(_row())
        self.assertEqual(result['checked'], 0, result)
        self.assertIn('connected', result['rows'][0]['reason'])

    def test_common_edges_outside_the_board_do_not_join_two_bore_surfaces(self):
        ref = self.model.part()
        rotation = [0, math.sin(math.pi / 8), 0, math.cos(math.pi / 8)]
        for x in (-.25, .25):
            # Both branches meet on the same rim at y = 3 mm. At the top
            # copper plane y = 2 mm a 0.065 mm gap still separates them.
            self.model.box(parent=ref, x=x, end_x=0, dx=.03, dz=.25, rotation=rotation)
        result = self.analyze(_row())
        self.assertEqual(result['checked'], 0, result)
        self.assertIn('connected', result['rows'][0]['reason'])

    def test_bent_lead_with_separately_rounded_mesh_edges_stays_measurable(self):
        ref = self.model.part()
        self.model.box(parent=ref, x=-.1, end_x=.1, ys=(-1, 1))
        # Same seam in a second primitive, displaced by one float32 step in metres.
        self.model.box(parent=ref, x=.1, end_x=-.1, ys=(.9999999, 3))
        result = self.analyze(_row())
        self.assertEqual(result['checked'], 1, result)
        self.assertEqual(result['rows'][0]['state'], 'interference')
        self.assertAlmostEqual(result['rows'][0]['gap_mm'], .55 - math.hypot(.4, .4), places=5)

    def test_outline_or_thickness_mismatch_does_not_certify_the_wrong_board(self):
        self.model.box(parent=self.model.part())
        for key, value in [('origin_mm', [10, -20]), ('size_mm', [20, 22]), ('thickness_mm', 1.2),
                           ('thickness_mm', None), ('thickness_mm', float('nan'))]:
            with self.subTest(key=key):
                self.geometry = {**_geometry(), key: value}
                result = self.analyze(_row())
                self.assertEqual(result['checked'], 0)
                self.assertTrue(result['reason'])

    def test_nonfinite_or_unsupported_primitive_cannot_leave_a_false_clearance(self):
        for bad in ('coordinates', 'offset', 'stride', 'index', 'sparse', 'mode'):
            with self.subTest(bad=bad):
                self.model = Model()
                ref = self.model.part()
                self.model.box(parent=ref)
                self.model.box(parent=ref, dx=float('nan') if bad == 'coordinates' else .3)
                doc = self.model.doc
                if bad == 'offset':
                    doc['accessors'][-2]['byteOffset'] = -1
                if bad == 'stride':
                    doc['bufferViews'][-2]['byteStride'] = 252
                if bad == 'index':
                    self.model.data[-2:] = b'\xff\xff'
                if bad == 'sparse':
                    doc['accessors'][-2]['sparse'] = {}
                if bad == 'mode':
                    doc['meshes'][-1]['primitives'][0]['mode'] = 1
                result = self.analyze(_row())
                self.assertEqual(result['rows'][0]['state'], 'unknown')
                self.assertEqual(result['checked'], 0)

    def test_malformed_or_oversized_scene_leaves_an_explanation(self):
        self.model.box(parent=self.model.part())
        self.path.write_bytes(b'glTF')
        self.assertTrue(studio_fit.analyze(self.path, _report(_row()), self.geometry)['reason'])
        for limit in ('_MAX_BYTES', '_MAX_JSON', '_MAX_TRIANGLES', '_MAX_VERTICES',
                      '_MAX_CROSSINGS', '_MAX_COMPARISONS'):
            with self.subTest(limit=limit), patch.object(studio_fit, limit, 1):
                result = self.analyze(_row())
                self.assertEqual(result['checked'], 0)
                self.assertTrue(result['reason'] or result['rows'][0]['reason'])
        self.model.doc['nodes'][0]['children'].append(0)
        self.assertTrue(self.analyze(_row())['reason'])


class PinInputsTests(unittest.TestCase):
    def test_missing_model_or_thickness_keeps_unmeasured_pins_visible(self):
        for model, thickness, reason in [(False, 2, '3D model'), (True, None, 'thickness')]:
            facts = dict(pin_fit=_report(_row()), pin_geometry={**_geometry(), 'thickness_mm': thickness})
            with self.subTest(model=model, thickness=thickness), patch.object(studio_render, '_run') as run:
                studio_render._pin_fit(facts, None, model, None)
                run.assert_not_called()
                self.assertEqual(facts['pin_fit']['rows'], [_row()])
                self.assertIn(reason, facts['pin_fit']['reason'])

    def test_native_pth_only_inventory_preserves_unmeasured_drills_and_nonplated_bosses(self):
        pcbnew = SimpleNamespace(PAD_ATTRIB_PTH=1, PAD_DRILL_SHAPE_CIRCLE=8, F_Cu=0, B_Cu=31)
        point = lambda x, y: SimpleNamespace(x=x, y=y)
        fp = Mock()
        fp.GetReference.return_value = 'P2'
        fp.GetFPIDAsString.return_value = 'Test:Header'
        fp.IsDNP.return_value = False
        pads = [Mock() for _ in range(5)]
        fp.Pads.return_value = pads
        for i, pad in enumerate(pads):
            pad.GetAttribute.return_value = 1 if i < 3 else 2
            pad.HasHole.return_value = i != 4
            pad.GetDrillSize.return_value = point(850000, 850000)
            pad.GetDrillShape.return_value = 8
            pad.GetNumber.return_value = str(i + 1)
            pad.GetPosition.return_value = point(12345678, (i + 1)*1_000_000)
            pad.GetOffset.return_value = point(0, 0)
            pad.GetSecondaryDrillSize.return_value = point(0, 0)
            pad.GetTertiaryDrillSize.return_value = point(0, 0)
            pad.IsBackdrilledOrPostMachined.return_value = False
        pads[1].GetDrillSize.return_value = point(850000, 1500000)
        pads[2].IsBackdrilledOrPostMachined.return_value = True
        with patch.object(studio_probe.geometry_probe, 'pad_vec', side_effect=lambda p, getter: getter()):
            report, other = studio_probe._pin_inventory([fp], set(), pcbnew)
            missing, _ = studio_probe._pin_inventory([fp], {'P2'}, pcbnew)
        self.assertEqual(report['total'], 3)
        self.assertEqual(report['rows'][0], _row('P2', at=(12.345678, 1), hole=.85))
        self.assertEqual(other['P2'], [[12.345678, 4]])
        for row in report['rows'][1:]:
            self.assertIsNone(row['hole_mm'])
            self.assertTrue(row['reason'])
        self.assertTrue(missing['rows'][0]['reason'])

    def test_preview_failure_preserves_model_and_native_inventory_without_promoting_a_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp)
            (scratch / 'model').mkdir()
            model = scratch / 'model/board.glb'
            model.write_bytes(b'example')
            facts = dict(pin_fit=_report(_row()), pin_geometry=_geometry())
            recorded = native_run.Recorded(lambda call: native_run.Outcome(exit_code=3, stderr=b'cannot inspect'))
            with native_run.using(recorded):
                studio_render._pin_fit(facts, scratch, True, None)
            call, = recorded.calls
            self.assertEqual(call.intent.isolation, 'sandbox')
            self.assertFalse(call.intent.network)
            self.assertEqual(call.inputs, scratch / 'model')
            self.assertLessEqual(call.timeout, 20)
            self.assertEqual(model.read_bytes(), b'example')
            self.assertEqual(read_json(call.inputs / 'pin-holes.json')['geometry'], _geometry())
            self.assertEqual(facts['pin_fit']['checked'], 0)
            self.assertIn('cannot inspect', facts['pin_fit']['reason'])
