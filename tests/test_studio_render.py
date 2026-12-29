"""Studio previews use the saved geometry and survive partial tool availability."""
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from agent_ee import native_run, render3d, schematic_render, studio_probe, studio_render, viewer
from agent_ee.requirement_map import input_inventory
from agent_ee.storage import write_json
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
        with native_run.using(recorded):
            facts, views, warnings, versions = self.inspect()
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

    def test_no_previews_when_native_tools_are_unavailable(self):
        recorded = native_run.Recorded(lambda call: native_run.Outcome(exit_code=127))
        with native_run.using(recorded):
            facts, views, warnings, versions = self.inspect()
        self.assertEqual((facts, views, versions), (None, {}, {}))
        self.assertEqual(len(warnings), 2)
        self.assertEqual(list(self.out.iterdir()), [])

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
        self.assertEqual(facts['model_counts']['footprints'], 3)
        self.assertEqual(facts['footprints'], 3)
        self.assertEqual(facts['grouping'][0]['max_span_mm'], 5)
        route = facts['routing']
        self.assertEqual((route['tracks'], route['vias']), (5, 1))
        self.assertAlmostEqual(route['length_mm'], 19.315, places=4)
        self.assertEqual(set(views), {'perspective', 'front', 'back', 'model', 'schematic',
                                     'copper_front', 'copper_back'}, warnings)
        self.assertEqual(set(versions), {'KiCad', 'pcbnew', 'Poppler'})
        viewer._validate_glb(self.out / views['model'])
        self.assertTrue((self.out / 'schematic.pdf').read_bytes().startswith(b'%PDF-'))
        for key, value in views.items():
            if key != 'model':
                info = render3d._png_info(self.out / value)
                self.assertGreater(min(info['width'], info['height']), 50, key)


class CopperMetricsTests(unittest.TestCase):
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
