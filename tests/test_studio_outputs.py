"""Studio exports preserve the build's native files and cannot upgrade a draft."""
import csv
import fcntl
import shutil
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from agent_ee import fab_package, retained_run, studio_outputs, studio_render
from agent_ee.requirement_map import input_inventory
from agent_ee.storage import digest, write_json

FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/rc/control'
SCOPE = dict(board='project/rc_filter.kicad_pcb', schematic='project/rc_filter.kicad_sch')


class StudioOutputTests(unittest.TestCase):
    """Exercise the file handoff using temporary stage data and the real snapshot reader."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / 'build'
        self.out = self.root / 'files'
        source = self.run / 'source'
        source.mkdir(parents=True)
        (self.run / '.lock').touch()
        self.report = retained_run.initialize(self.run, dict(source={}, runtime={}, plan_sha256='a' * 64))
        self.render = self.enterContext(patch.object(studio_render, 'inspect', return_value=(None, {}, [], {})))
        for name in retained_run.STAGES[:4]:
            attempt = retained_run.begin_stage(self.run, name)
            self.candidate = attempt.capture(source)
            if name == 'scaffold':
                (attempt.directory / 'product').mkdir()
                write_json(attempt.directory / 'product/scope.json', SCOPE)
            if name == 'schematic':
                shutil.copytree(FIXTURE, self.candidate / 'project')
                for rel in ('project/3dmodels/R.3dshapes/model.step', 'Device.kicad_sym',
                            'Resistors.pretty/R.kicad_mod', 'project/rc_filter.kicad_dru',
                            'project/rc_filter.kicad_prl', 'datasheets/sample.pdf', 'private.json'):
                    path = self.candidate / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('fixture')
            retained_run.record_completion(self.run, self.report, attempt, self.candidate)
        self.report.update(status='checkpoint')
        retained_run.write_report(self.run, self.report)

    def test_checkpoint_archives_native_files_and_relative_dependencies_only(self):
        job = studio_outputs.collect_outputs(self.run, self.out)
        self.assertIn('Draft', job['warnings'][0])
        self.assertFalse(job['views'])
        self.assertEqual({entry['file'] for entry in job['files']}, {'checks.txt', 'kicad-project.zip'})
        self.assertEqual({c['state'] for c in job['checks']}, {'unknown'})
        with zipfile.ZipFile(self.out / 'kicad-project.zip') as archive:
            self.assertEqual(set(archive.namelist()), {
                'project/rc_filter.kicad_pcb', 'project/rc_filter.kicad_pro', 'project/rc_filter.kicad_sch',
                'project/rc_filter.kicad_dru', 'project/3dmodels/R.3dshapes/model.step', 'Device.kicad_sym',
                'Resistors.pretty/R.kicad_mod', 'project/fp-lib-table', 'project/sym-lib-table'})
            self.assertEqual(archive.read(SCOPE['board']), (self.candidate / SCOPE['board']).read_bytes())
        for entry in job['files']:
            self.assertEqual(entry['bytes'], (self.out / entry['file']).stat().st_size)

    def test_forged_acceptance_without_package_and_modified_board_fail_closed(self):
        self.report.update(status='accepted', accepted=True)
        retained_run.write_report(self.run, self.report)
        with self.assertRaisesRegex(ValueError, 'lacks a completed package'):
            studio_outputs.collect_outputs(self.run, self.out)
        (self.candidate / SCOPE['board']).write_text('modified')
        with self.assertRaisesRegex(ValueError, 'stage identity changed'):
            studio_outputs.collect_outputs(self.run, self.out)
        self.assertFalse(self.out.exists())
        self.render.assert_not_called()

    def test_change_during_render_loses_all_downloads(self):
        def change(*args):
            (self.candidate / SCOPE['board']).write_text('changed after rendering')
            return None, {}, [], {}
        self.render.side_effect = change
        with self.assertRaisesRegex(ValueError, 'changed during Studio export'):
            studio_outputs.collect_outputs(self.run, self.out)
        self.assertFalse(self.out.exists())

    def test_lock_existing_path_and_link_refused(self):
        with (self.run / '.lock').open('rb') as locked:
            fcntl.flock(locked, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                studio_outputs.collect_outputs(self.run, self.out)
        linked = self.root / 'link'
        linked.symlink_to(self.run / 'missing')
        for path in (linked, self.run, self.run / 'new-dir', self.root):
            with self.subTest(path=path), self.assertRaises(ValueError):
                studio_outputs.collect_outputs(self.run, path)
        (self.candidate / 'linked.step').symlink_to(self.run / 'build-report.json')
        for rel in ('linked.step', '../build-report.json', '..\\build-report.json'):
            with self.subTest(rel=rel), self.assertRaises(ValueError):
                studio_outputs._archive(self.out, self.candidate, [rel])
        self.assertFalse(self.out.exists())

    def _package(self):
        attempt = retained_run.begin_stage(self.run, 'package')
        stage = retained_run.CompletedStage('package', attempt.directory, self.candidate, {})
        fab = stage.directory / 'review/work/assembly/fab'
        (fab / 'drill').mkdir(parents=True)
        (fab / 'bom.csv').write_text('Designator,Footprint,Quantity,Comment,Manufacturer,Partnumber,LCSC Part #\n'
                                     '"R1,R2",R0603,2,100k,,,\n')
        (fab / 'cpl.csv').write_text('checked placement file')
        (fab / 'drill/test.drl').write_text('checked drill file')
        (fab / 'gerbers.zip').write_bytes(b'checked gerber file')
        write_json(fab / 'manifest.json', dict(files=input_inventory(fab)))
        files = input_inventory(self.candidate)
        artifacts = dict(board_path=SCOPE['board'], board_sha256=files[SCOPE['board']])
        write_json(stage.directory / 'accepted-package.json', dict(artifacts=artifacts, native_files=files))
        retained_run.write_qualification(self.run, dict(accepted=True))
        self.report['qualification'] = dict(sha256=retained_run.qualification_digest(self.run),
                                            dimensions=dict(file_release='pass'))
        check = dict(id='assembly', kind='fab_package', details=dict(artifacts=artifacts))
        self.enterContext(patch.object(fab_package, 'artifact_record', return_value=artifacts))
        self.out.mkdir()
        return stage, files, [check]

    def test_downloads_match_final_package_bytes_and_unpriced_bom(self):
        stage, files, checks = self._package()
        bom = studio_outputs._manufacturing(self.run, self.report, stage, SCOPE, files, checks, self.out)
        self.assertEqual(bom, [dict(references='R1,R2', footprint='R0603', quantity=2, value='100k',
                                    manufacturer='', part_number='', supplier_code='')])
        with zipfile.ZipFile(self.out / 'manufacturing.zip') as archive:
            self.assertIn('drill/test.drl', archive.namelist())
            for path in ('gerbers.zip', 'bom.csv', 'cpl.csv'):
                self.assertEqual(archive.read(path), (self.out / path).read_bytes())
        self.assertEqual((self.out / 'cpl.csv').read_text(), 'checked placement file')

    def test_unrelated_board_or_pending_qualification_never_produces_manufacturing_files(self):
        stage, files, checks = self._package()
        files[SCOPE['board']] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'do not match'):
            studio_outputs._manufacturing(self.run, self.report, stage, SCOPE, files, checks, self.out)
        retained_run.write_qualification(self.run, dict(accepted=False))
        with self.assertRaisesRegex(ValueError, 'no current file release'):
            studio_outputs._manufacturing(self.run, self.report, stage, SCOPE, files, checks, self.out)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_failed_projection_cannot_replace_final_drc_and_waivers_are_visible(self):
        rows = [dict(kind='drc', outcome='pass', execution='ok', details=dict(
            violations=1, schematic_parity=0, unconnected_items=1, waived=['issue'])),
                dict(kind='drc', outcome='pass', execution='ok', details=dict(
                    projection='silk', violations=0, schematic_parity=0, unconnected_items=0)),
                dict(kind='erc', outcome='unknown', execution='failed', details=dict(violations=0))]
        checks, metrics, warnings = studio_outputs._summary(rows, None, True)
        self.assertEqual(checks[0]['state'], 'fail')
        self.assertEqual(checks[1]['state'], 'warning')
        self.assertIn(dict(label='Open connections', value='1'), metrics)
        self.assertIn('2 issues', warnings[0])

    def test_final_coverage_distinguishes_measured_placement_and_omitted_checks(self):
        connector = dict(reference='J2', edge='east', measured=dict(inset_mm=3.1, distance_to_anchor_mm=0.02))
        rows = [dict(kind='placement', outcome='pass', execution='ok',
                     details=dict(criterion='connector-edge/1', connectors=[connector])),
                dict(kind='rc_transient', outcome='pass', execution='ok', details={})]
        coverage = list(studio_outputs._coverage(rows))
        self.assertIn('Simulation — pass', coverage)
        self.assertIn('Connector edges — pass', coverage)
        self.assertIn('J2 — 3.1 mm inset from east, 0.02 mm from anchor', coverage)
        self.assertIn('Topology rules — no dedicated final check', coverage)
        self.assertIn('Keep-outs — no dedicated final check', coverage)

    def test_retained_erc_coordinate_correction_is_preserved_in_studio(self):
        coordinates = dict(status='trusted', scale=100, coordinate_units='mm')
        row = dict(id='erc', kind='erc', execution='ok', outcome='pass', summary='One waived violation',
                   details=dict(erc_coordinates=coordinates, violations=1))

        def reports(stage, files, scope, out):
            for kind in ('erc', 'drc'):
                write_json(out / f'{kind}.json', dict(violations=[]))
            return [row], [], None

        with patch.object(studio_outputs, '_native_reports', side_effect=reports):
            job = studio_outputs.collect_outputs(self.run, self.out)
        self.assertEqual(job['erc_coordinates'], coordinates)
        self.assertIn('scale factor of 100', (self.out / 'checks.txt').read_text())

    def test_missing_or_stale_native_report_refuses_publication(self):
        stage, files, checks = self._package()
        review = stage.directory / 'review'
        write_json(review / 'candidate.json', dict(files=files))
        reports = {}
        for name in ('erc', 'drc'):
            rel = f'work/{name}/{name}.json'
            path = review / rel
            path.parent.mkdir()
            write_json(path, dict(violations=[]))
            reports[rel] = digest(path)
            checks.append(dict(id=name, kind=name, execution='ok', details={}))
        write_json(review / 'result.json', dict(checks=checks, artifact_hashes=reports))
        write_json(review / 'work/drc/drc.json', dict(violations=['new finding']))
        with self.assertRaisesRegex(ValueError, 'DRC report changed'):
            studio_outputs._native_reports(stage, files, SCOPE, self.out)

    def test_step_response_uses_output_node_and_preserves_full_csv(self):
        path = self.root / 'result.raw'
        n = 3001
        raw = b'Binary:\n' + b''.join(struct.pack('ddd', i / 1000, i / 100, 9.0) for i in range(n))
        path.write_bytes(raw)
        details = dict(raw=dict(variables=['time', 'v(out)', 'v(in)'], points=n),
                       node_map={'/OUT': 'OUT'}, step_v=9, measurements={'first': dict(at_ms=1, measured=0.01)})
        curve = studio_outputs._response(path, details, '/OUT', self.root)
        self.assertEqual(len(curve['samples']), 2000)
        self.assertEqual(curve['samples'][0], [0, 0])
        self.assertEqual(curve['samples'][-1], [3000, 30])
        self.assertEqual(curve['measurements'][0]['measured'], 0.01)
        with (self.root / 'response.csv').open() as stream:
            self.assertEqual(len(list(csv.reader(stream))), n + 1)
        path.write_bytes(raw[:-1])
        with self.assertRaisesRegex(ValueError, 'simulation dimensions'):
            studio_outputs._response(path, details, '/OUT', self.root)
