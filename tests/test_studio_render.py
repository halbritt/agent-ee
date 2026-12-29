"""Studio previews use the saved geometry and survive partial tool availability."""
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent_ee import native_run, render3d, schematic_render, studio_probe, studio_render, viewer
from agent_ee.requirement_map import input_inventory
from agent_ee.storage import read_json, write_json
from toolchain import enable_visuals_for_module, native_board_render_test, require_toolchain

setUpModule = enable_visuals_for_module

FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/rc/control'
SCOPE = dict(board='project/rc_filter.kicad_pcb', schematic='project/rc_filter.kicad_sch')


class StudioRenderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.candidate = self.root / 'candidate'
        self.out = self.root / 'downloads'
        self.out.mkdir()
        shutil.copytree(FIXTURE, self.candidate / 'project')

    def inspect(self):
        return studio_render.inspect(self.candidate, SCOPE, None, self.root, self.out)

    def test_reframe_clipped_render_once_with_fresh_sandbox_and_check_the_new_output(self):
        image = schematic_render.png_bytes(2, 2, bytes(12))
        for framed in (False, True):
            recorded = native_run.Recorded(lambda call: native_run.Outcome(files={'perspective.png': image}))
            work = self.root / f'angle-{framed}'
            with self.subTest(framed=framed), native_run.using(recorded), \
                    patch.object(studio_render, '_in_frame', side_effect=[False, framed]):
                args = (self.candidate, work, '/candidate/board.kicad_pcb', 'perspective', [])
                if framed:
                    result = studio_render._render(*args)
                    self.assertEqual(result.parent, recorded.calls[-1].work)
                    self.assertEqual(result.read_bytes(), image)
                else:
                    with self.assertRaisesRegex(ValueError, 'wider camera'):
                        studio_render._render(*args)
            self.assertEqual(len(recorded.calls), 2)
            first, second = recorded.calls
            self.assertNotEqual(first.work, second.work)
            zooms = [float(argv[argv.index('--zoom') + 1]) for argv in (first.intent.argv, second.intent.argv)]
            self.assertLess(zooms[1], zooms[0])

    def test_partial_exports_warn_and_never_use_a_failed_output(self):
        image = schematic_render.png_bytes(2, 2, bytes(12))

        def simulate(call):
            return {
                'measure': native_run.Outcome(exit_code=1, stderr=b'pcbnew missing'),
                'kicad': native_run.Outcome(stdout=b'10.0.9\n'),
                'front': native_run.Outcome(files={'front.png': image}, stderr=b'Warning: model missing\n'),
                'back': native_run.Outcome(exit_code=3, files={'back.png': image}),
                'perspective': native_run.Outcome(files={'perspective.png': image[:-1]}),
                'model': native_run.Outcome(files={'board.glb': b'incomplete'}),
                'poppler': native_run.Outcome(exit_code=127),
                'schematic': native_run.Outcome(files={'plot.pdf': b'%PDF-1.4'}),
            }[call.work.name]

        recorded = native_run.Recorded(simulate)
        progress = []
        with native_run.using(recorded):
            facts, views, warnings, versions = studio_render.inspect(
                self.candidate, SCOPE, None, self.root, self.out, progress=progress.append)
        self.assertEqual(progress, [
            'Rendering the assembled board', 'Rendering the front', 'Rendering the back',
            'Exporting the 3D model', 'Plotting the schematic'])
        self.assertIsNone(facts)
        self.assertEqual(views, dict(front='front.png'))
        self.assertEqual(versions, dict(KiCad='10.0.9'))
        self.assertEqual({file.name for file in self.out.iterdir()}, {'front.png', 'schematic.pdf'})
        self.assertIn('Warning: model missing', warnings)
        for label in ('Board measurements', 'Back', 'Perspective', 'Model', 'Install poppler-utils'):
            self.assertTrue(any(w.startswith(label) for w in warnings), (label, warnings))
        for call in recorded.calls:
            self.assertEqual(call.inputs, self.candidate)
            self.assertEqual(call.intent.isolation, 'sandbox')
            self.assertFalse(call.intent.network)
            self.assertTrue(0 < call.timeout <= 180)
        self.assertEqual(len(recorded.calls), len({call.work for call in recorded.calls}))
        schematic = next(call for call in recorded.calls if call.work.name == 'schematic')
        self.assertIn('--no-background-color', schematic.intent.argv)

    def test_no_previews_when_native_tools_are_unavailable(self):
        recorded = native_run.Recorded(lambda call: native_run.Outcome(exit_code=127))
        with native_run.using(recorded):
            facts, views, warnings, versions = self.inspect()
        self.assertEqual((facts, views, versions), (None, {}, {}))
        self.assertEqual(len(warnings), 2)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_supplier_model_inventory_and_previews_use_the_same_captured_library(self):
        write_json(self.candidate / 'lib3d/.agent-ee-models.json', {})
        recorded = native_run.Recorded(lambda call: native_run.Outcome(exit_code=1))
        with native_run.using(recorded):
            self.inspect()
        self.assertEqual({call.work.name for call in recorded.calls}, {'measure', 'kicad'})
        for call in recorded.calls:
            self.assertEqual(list(call.intent.argv[:2]), ['/usr/bin/env', 'KICAD10_3DMODEL_DIR=/candidate/lib3d'])
            self.assertEqual(call.intent.isolation, 'sandbox')
            self.assertFalse(call.intent.network)

    def test_crop_keeps_single_channel_ink_on_both_edges_and_rejects_blank_plots(self):
        ppm = self.root / 'plot.ppm'
        header = b'P6\n100 100\n255\n'
        pixels = bytearray(b'\xff' * 30_000)
        ppm.write_bytes(header + pixels)
        with self.assertRaisesRegex(ValueError, 'no visible geometry'):
            studio_render._crop(ppm)
        pixels[(30 * 100 + 20) * 3 + 2] = 0
        pixels[(40 * 100 + 50) * 3] = 0
        ppm.write_bytes(header + pixels)
        png = self.root / 'crop.png'
        png.write_bytes(studio_render._crop(ppm))
        info = render3d._png_info(png)
        self.assertEqual((info['width'], info['height']), (47, 27))

    @native_board_render_test
    def test_native_previews_include_saved_copper_geometry_and_schematic(self):
        require_toolchain(native=True, tools=('pdftoppm',))
        group = dict(name='passives', anchor='R1', refs=['R1', 'C1'])
        write_json(self.candidate / 'groups.json', dict(groups=[group]))
        before = input_inventory(self.candidate)
        facts, views, warnings, versions = studio_render.inspect(
            self.candidate, SCOPE, 'groups.json', self.root, self.out)
        self.assertEqual(input_inventory(self.candidate), before)
        self.assertIsNotNone(facts, warnings)
        self.assertEqual(facts['board_sha256'], before[SCOPE['board']])
        self.assertEqual(facts['layers'], 2)
        self.assertAlmostEqual(facts['width_mm'], 20, places=4)
        self.assertAlmostEqual(facts['height_mm'], 12, places=4)
        self.assertEqual(facts['thickness_mm'], 1.6)
        self.assertEqual(facts['model_counts']['footprints'], 3)
        self.assertEqual(facts['footprints'], 3)
        self.assertEqual(facts['grouping'][0]['max_span_mm'], 5)
        route = facts['routing']
        self.assertEqual((route['tracks'], route['vias']), (5, 1))
        self.assertAlmostEqual(route['length_mm'], 19.315, places=4)
        self.assertEqual(set(views), {'perspective', 'front', 'back', 'model', 'schematic', 'nets',
                                     'copper_front', 'copper_back'}, warnings)
        net_map = read_json(self.out / views['nets'])
        self.assertCountEqual(net_map['layers'], ['F.Cu', 'B.Cu'])
        self.assertTrue(net_map['outlines'])
        self.assertEqual({p['ref'] for p in net_map['placements']}, {'J1', 'R1', 'C1'})
        self.assertAlmostEqual(sum(n['length_mm'] for n in net_map['nets']), route['length_mm'])
        self.assertEqual(sum(len(n['tracks']) for n in net_map['nets']), 5)
        self.assertEqual(sum(len(n['vias']) for n in net_map['nets']), 1)
        self.assertEqual(len({p['ref'] for n in net_map['nets'] for p in n['pads']}), 3)
        pads = {(p['ref'], p['number']): p for n in net_map['nets'] for p in n['pads']}
        self.assertEqual(set(pads['R1', '1']['outlines']), {'F.Cu'})
        self.assertNotIn('holes', pads['R1', '1'])
        header = pads['J1', '1']
        self.assertEqual(set(header['outlines']), {'F.Cu', 'B.Cu'})
        for rings in header['outlines'].values():
            self.assertEqual({tuple(p) for p in rings[0]}, {(x, y) for x in (99.15, 100.85) for y in (99.15, 100.85)})
        hole, = header['holes']
        self.assertAlmostEqual(max(x for x, _ in hole), 100.5, delta=.002)
        self.assertEqual(set(versions), {'KiCad', 'pcbnew', 'Poppler'})
        viewer._validate_glb(self.out / views['model'])
        self.assertTrue((self.out / 'schematic.pdf').read_bytes().startswith(b'%PDF-'))
        for key, value in views.items():
            if key not in ('model', 'nets'):
                info = render3d._png_info(self.out / value)
                self.assertGreater(min(info['width'], info['height']), 50, key)
                if key in ('perspective', 'front', 'back'):
                    self.assertTrue(studio_render._in_frame(self.out / value), key)
                elif key == 'schematic':
                    self.assertLess(max(info['width'], info['height']), 3900, 'blank page margins retained')


class CopperMetricsTests(unittest.TestCase):
    def test_native_thickness_requires_matching_saved_value(self):
        board = Mock()
        board.GetDesignSettings().GetBoardThickness.return_value = 1_600_000
        self.assertEqual(studio_probe._thickness_mm(board, FIXTURE / 'rc_filter.kicad_pcb'), 1.6)
        with tempfile.TemporaryDirectory() as directory:
            board_path = Path(directory) / 'tiny.kicad_pcb'
            for general in ('', '(thickness 1.2)'):
                board_path.write_text(f'(kicad_pcb (general {general}))')
                self.assertIsNone(studio_probe._thickness_mm(board, board_path))

    def test_native_pad_geometry_keeps_per_layer_offsets_cutouts_and_drill_contours(self):
        def polygon(points, cutout=()):
            def chain(coords):
                return SimpleNamespace(PointCount=lambda: len(coords), CPoint=lambda i: SimpleNamespace(
                    x=coords[i][0] * 1_000_000, y=coords[i][1] * 1_000_000))
            return SimpleNamespace(OutlineCount=lambda: 1, Outline=lambda i: chain(points),
                                   HoleCount=lambda i: int(bool(cutout)), Hole=lambda i, h: chain(cutout))

        front = [[-2, 1], [3, 1], [3, 3], [-2, 3]]
        back = [[1, 1], [2, 1], [2, 4], [1, 4]]
        cutout = [[-1, 1.5], [0, 1.5], [-1, 2]]
        slot = [[1.3, 1.4], [1.7, 1.4], [1.7, 2.4], [1.3, 2.4]]
        pad, pcbnew = Mock(), Mock()
        pad.GetEffectivePolygon.side_effect = [polygon(front, cutout), RuntimeError('no shape'), polygon(back)]
        pad.HasHole.return_value = True
        pcbnew.SHAPE_POLY_SET.return_value = polygon(slot)
        pad.TransformHoleToPolygon.return_value = True
        shape = studio_probe._pad_geometry(pad, {0: 'F.Cu', 1: 'In1.Cu', 2: 'B.Cu'}, pcbnew)
        self.assertEqual(shape, dict(outlines={'F.Cu': [front, cutout], 'B.Cu': [back]}, holes=[slot]))
        pad.GetEffectivePolygon.side_effect = [polygon([])]
        pad.TransformHoleToPolygon.return_value = False
        self.assertEqual(studio_probe._pad_geometry(pad, {0: 'F.Cu'}, pcbnew), {})

    def test_net_inspector_keeps_absolute_coordinates_turns_and_native_lengths(self):
        def point(x, y):
            return SimpleNamespace(x=x * 1_000_000, y=y * 1_000_000)

        board, outline = Mock(), Mock()
        board.GetEnabledLayers().CuStack.return_value = [0, 31]
        board.GetLayerName.side_effect = {0: 'F.Cu', 31: 'B.Cu'}.__getitem__
        outline.OutlineCount.return_value = 1
        outline.HoleCount.return_value = 1
        outline.BBox().GetX.return_value, outline.BBox().GetY.return_value = -5_000_000, 8_000_000
        outline.BBox().GetWidth.return_value, outline.BBox().GetHeight.return_value = 18_000_000, 15_000_000
        for chain in (outline.Outline(), outline.Hole()):
            chain.PointCount.return_value = 4
            chain.CPoint.side_effect = [point(-5, 8), point(13, 8), point(13, 23), point(-5, 23)]
        fp, pad, hole, arc, via = (Mock() for _ in range(5))
        fp.GetReference.return_value = 'J3'
        fp.Pads.return_value = [pad, hole]
        board.GetFootprints.return_value = [fp]
        board.GetTracks.return_value = [arc, via]
        hole.GetAttribute.return_value = 9
        pad.GetAttribute.return_value = 1
        pad.GetPosition.return_value = point(-2, 10)
        pad.GetEffectivePolygon.side_effect = RuntimeError('no polygon')
        pad.HasHole.return_value = False
        pad.GetNumber.return_value = '1'
        pad.FlashLayer.return_value = True
        pad.IsOnLayer.side_effect = lambda layer: layer == 0
        for item in (arc, pad, via):
            item.GetNetname.return_value = 'SENSE'
        via.GetClass.return_value = 'PCB_VIA'
        via.GetPosition.return_value = point(2, 10)
        via.GetWidth.return_value = 600_000
        via.GetDrillValue.return_value = 300_000
        via.FlashLayer.return_value = True
        arc.GetClass.return_value = 'PCB_ARC'
        arc.GetLength.return_value = 6_283_185
        arc.GetWidth.return_value = 200_000
        arc.GetLayer.return_value = 0
        arc.GetStart.return_value, arc.GetMid.return_value, arc.GetEnd.return_value = (
            point(-2, 10), point(0, 12), point(2, 10))
        with patch.object(studio_probe.geometry_probe, 'pad_vec', return_value=point(0, 0)):
            result = studio_probe._net_map(board, outline, SimpleNamespace(PAD_ATTRIB_NPTH=9))
        self.assertEqual(result['origin'], [-5, 8])
        self.assertEqual(len(result['outlines']), 2)
        net, = result['nets']
        self.assertEqual(net['name'], 'SENSE')
        self.assertAlmostEqual(net['length_mm'], 6.283185)
        self.assertEqual(net['pads'], [dict(ref='J3', number='1', at=[-2, 10], layers=['F.Cu'], drill_mm=0)])
        self.assertEqual(net['vias'][0]['layers'], ['F.Cu', 'B.Cu'])
        points = net['tracks'][0]['points']
        self.assertEqual((points[0], points[-1]), ([-2, 10], [2, 10]))
        self.assertAlmostEqual(max(p[1] for p in points), 12, places=2)

    def test_compare_tracks_arcs_and_smallest_flashed_via_layer_to_effective_net_class(self):
        board = Mock()
        net_class = board.GetDesignSettings().m_NetSettings.GetEffectiveNetClass.return_value
        net_class.GetName.return_value = 'Power'
        net_class.GetTrackWidth.return_value = 250_000
        net_class.GetViaDiameter.return_value = 600_000
        net_class.GetViaDrill.return_value = 300_000
        net_class.GetuViaDiameter.return_value = 400_000
        net_class.GetuViaDrill.return_value = 150_000
        board.GetEnabledLayers().CuStack.return_value = [0, 1, 2]

        def feature(name, width):
            item = Mock()
            item.GetClass.return_value = name
            item.GetWidth.return_value = width
            item.GetNetname.return_value = 'VDD'
            item.GetLength.return_value = 4_000_000
            item.GetStart.return_value = SimpleNamespace(x=500_000, y=300_000)
            item.m_Uuid.AsString.return_value = name
            return item

        via = feature('PCB_VIA', 600_000)
        via.GetWidth.side_effect = lambda layer: [600_000, 0, 500_000][layer]
        via.GetViaType.return_value = 'through'
        via.GetDrillValue.return_value = 250_000
        via.FlashLayer.side_effect = lambda layer: layer != 1
        micro = feature('PCB_VIA', 400_000)
        micro.GetViaType.return_value = 'micro'
        micro.GetDrillValue.return_value = 150_000
        board.GetTracks.return_value = [feature('PCB_ARC', 200_000), feature('PCB_TRACK', 250_000), via, micro]
        route = studio_probe._routing(board, SimpleNamespace(VIATYPE_MICROVIA='micro'))
        self.assertEqual((route['length_mm'], route['vias'], route['tracks']), (8, 2, 2))
        arc, small_via = route['below_class']
        self.assertEqual(arc['below']['width'], dict(actual_mm=0.2, class_mm=0.25))
        self.assertEqual(small_via['below']['diameter'], dict(actual_mm=0.5, class_mm=0.6))
        self.assertEqual(small_via['below']['drill'], dict(actual_mm=0.25, class_mm=0.3))
