"""Studio exports preserve the build's native files and cannot upgrade a draft."""
import csv
import fcntl
import shutil
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from html import escape
from pathlib import Path
from unittest.mock import patch

from agent_ee import fab_package, retained_run, studio_assembly, studio_job, studio_outputs, studio_render
from agent_ee.requirement_map import input_inventory
from agent_ee.storage import digest, read_json, write_json

FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures/rc/control'
SCOPE = dict(board='project/rc_filter.kicad_pcb', schematic='project/rc_filter.kicad_sch')
DISPLAY_NAME = '<script>&"Ω / '.ljust(80, 'W')


class PlacementSearchTests(unittest.TestCase):
    def test_counts_actual_steps_and_reports_deadline_without_turning_it_into_a_violation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            stage = retained_run.CompletedStage('placement-routing', base, base / 'candidate', {})
            self.assertIsNone(studio_outputs._placement_search([stage]))
            (base / 'placement').mkdir()
            path = base / 'placement/job-report.json'
            engine = dict(budget=dict(limited=False), seeds=[dict(steps=1570), dict(steps=4400)])
            write_json(path, dict(engine=engine))
            self.assertEqual(studio_outputs._placement_search([stage]),
                             'Placement search ran 5,970 steps across 2 starts.')
            engine['budget']['limited'] = True
            engine['seeds'][1] = dict(status='not_run_budget')
            write_json(path, dict(engine=engine))
            text = studio_outputs._placement_search([stage])
            self.assertIn('1,570 steps across one start', text)
            self.assertIn('time limit', text)
            engine['seeds'] = [dict(status='completed')]
            write_json(path, dict(engine=engine))
            self.assertIsNone(studio_outputs._placement_search([stage]))


class AssemblyGuideTests(unittest.TestCase):
    def setUp(self):
        self.board = dict(origin=[100, 75], width_mm=30, height_mm=20, layers=['F.Cu', 'B.Cu'],
                          outlines=[[[100, 75], [130, 75], [130, 95], [100, 95]]],
                          placements=[dict(ref='J1', at=[103, 82], back=False, angle=90),
                                      dict(ref='J2', at=[125, 84], back=True, angle=-90)],
                          nets=[dict(name='VIN&<test>', pads=[
                              dict(ref='J1', at=[103, 82], number='1', layers=['F.Cu', 'B.Cu']),
                              dict(ref='J1', at=[103, 85], number='10', layers=['F.Cu']),
                              dict(ref='J1', at=[103, 83], number='2', layers=['F.Cu'])])])
        self.bom = [dict(references='J1,J2', value='<script>alert(0)</script>', quantity=2, footprint='Header')]

    def test_assembly_printout_preserves_fit_warnings_as_text(self):
        html = studio_assembly.guide(self.board, self.bom, 'pcb', 1.2,
                                     fit_warnings=['J1 <check> & J2. Confirm thickness.'])
        self.assertIn('J1 &lt;check&gt; &amp; J2. Confirm thickness.', html)
        self.assertNotIn('<check>', html)

    def test_assembly_print_header_names_the_project_and_saved_board(self):
        html = studio_assembly.guide(self.board, self.bom, 'R&D.kicad_pcb', 1.2, display_name=DISPLAY_NAME)
        header = html.split('<thead>')[1].split('</thead>')[0]
        self.assertIn(escape(DISPLAY_NAME), header)
        self.assertIn('R&amp;D.kicad_pcb', header)
        self.assertNotIn('<script', html)
        unnamed = studio_assembly.guide(self.board, self.bom, 'R&D.kicad_pcb', 1.2)
        self.assertIn('>R&amp;D.kicad_pcb</h1>', unnamed)

    def test_prints_each_placement_in_board_coordinates_and_escapes_source_text(self):
        html = studio_assembly.guide(self.board, self.bom, 'R&D', 1.2)
        self.assertIn('R&amp;D', html)
        self.assertNotIn('<script>', html)
        self.assertIn('1.2 mm nominal thickness', html)
        self.assertIn('Top</b> · 3.000 mm right · 7.000 mm down · 90°', html)
        self.assertIn('Bottom</b> · 25.000 mm right · 9.000 mm down · -90°', html)
        self.assertEqual(html.count('<article>'), 2)
        self.assertIn('2 → VIN&amp;&lt;test&gt; · 10 →', html)
        self.assertEqual(html.count('<use href="#board"/>'), 2)
        self.assertIn('Pad 1 → VIN&amp;&lt;test&gt; · at the footprint origin', html)
        self.assertIn('No numbered copper pads shown on this face', html)
        self.assertEqual(html.count('>1</text>'), 1)
        self.assertIn('Footprint origin', html)
        self.assertNotIn('<script', html)

    def test_only_mounted_face_with_saved_front_view_offset_on_either_side(self):
        self.board['nets'] = [
            dict(name='GND', pads=[
                dict(ref='J1', number='1', layers=['F.Cu'], at=[105.475, 83.905]),
                dict(ref='J1', number='2', layers=['F.Cu'], at=[100.525, 80.095]),
                dict(ref='J2', number='1', layers=['B.Cu'], at=[124.587125, 83.5]),
                dict(ref='J2', number='2', layers=['F.Cu', 'B.Cu'], at=[125.412875, 84.5])]),
            dict(name='HIDDEN', pads=[dict(ref='J2', number='1', layers=['F.Cu'], at=[119, 87])])]
        html = studio_assembly.guide(self.board, self.bom, 'Rotated', None)
        _, top, bottom = html.split('<article>')
        self.assertIn('Top pads · front view', top)
        self.assertIn('Pad 1 → GND · from origin, 2.475 mm right and 1.905 mm down', top)
        self.assertIn('Bottom pads · front view', bottom)
        self.assertIn('Pad 1 → GND · from origin, 0.412875 mm left and 0.5 mm up', bottom)
        self.assertIn('2 → GND', bottom)
        self.assertNotIn('HIDDEN', bottom)
        self.assertIn('Some pads are outside this face', bottom)
        self.assertEqual(html.count('>1</text>'), 2)
        for item, direction in ((top, 1), (bottom, -1)):
            detail = ET.fromstring('<svg ' + item.split('<svg ')[2].split('</svg>')[0] + '</svg>')
            first, second = detail.find('rect'), detail.find('g/circle')
            for axis in ('x', 'y'):
                center = float(first.get(axis)) + float(first.get('width')) / 2
                self.assertGreater(direction * (center - float(second.get('c' + axis))), 0)

    def test_overhanging_footprint_origin_remains_on_the_locator(self):
        self.board['placements'][0]['at'] = [95.6254, 72]
        html = studio_assembly.guide(self.board, self.bom, 'Connector', None)
        self.assertIn('4.3746 mm left · 3.000 mm up', html)
        locator = ET.fromstring('<svg ' + html.split('<article>')[1].split('<svg ')[1].split('</svg>')[0] + '</svg>')
        x, y, _, _ = map(float, locator.get('viewBox').split())
        self.assertLess(x, 95.6254)
        self.assertLess(y, 72)

    def test_no_invented_pin_one_from_alphanumeric_hidden_or_unnumbered_pads(self):
        self.board['nets'] = [dict(name='/SENSE', pads=[
            dict(ref='J1', number=n, layers=['F.Cu'], at=[103, 82 + i])
            for i, n in enumerate(('A1', '01', '1A', ''))] + [
            dict(ref='J1', number='1', layers=['B.Cu'], at=[103, 88]),
            dict(ref='J2', number='1', at=[121, 88]),
            dict(ref='J2', number='', layers=['B.Cu'], at=[125, 84])])]
        html = studio_assembly.guide(self.board, self.bom, 'Sockets', None)
        self.assertNotIn('>1</text>', html)
        self.assertNotIn('Pad 1 →', html)
        self.assertIn('A1 → /SENSE', html)
        self.assertIn('No pad numbered 1 shown on this face.', html)
        self.assertIn('No numbered copper pads shown on this face.', html)
        self.assertNotIn('cx="121"', html)

    def test_dense_and_duplicate_pads_do_not_choose_an_arbitrary_pin_one(self):
        self.board['nets'] = [dict(name='GND', pads=[
            dict(ref='J1', number=str(i + 1), layers=['F.Cu'], at=[102 + i / 10, 84])
            for i in range(48)] + [
            dict(ref='J2', number='1', layers=['B.Cu'], at=[125, y]) for y in (83, 85)])]
        _, dense, repeated = studio_assembly.guide(self.board, self.bom, 'Fine pitch', None).split('<article>')
        self.assertIn('31 more in Studio', dense)
        self.assertEqual(dense.count('>1</text>'), 1)
        self.assertEqual(dense.count('<circle '), 47)
        self.assertIn('2 pads numbered 1', repeated)
        self.assertEqual(repeated.count('<rect '), 2)
        self.assertNotIn('>1</text>', repeated)


    def test_no_guide_for_an_ambiguous_or_missing_location(self):
        for locations in (self.board['placements'][:1], self.board['placements'] * 2):
            with self.assertRaisesRegex(ValueError, 'one board location'):
                studio_assembly.guide(dict(self.board, placements=locations), self.bom, 'demo', None)
        with self.assertRaisesRegex(ValueError, 'quantity'):
            studio_assembly.guide(self.board, [dict(self.bom[0], quantity=3)], 'demo', None)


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
            if name == 'requirements':
                retained_run.write_accounting(attempt.directory, dict(requirements=[]))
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
        self.assertEqual(studio_job.LABELS['schematic'], 'Schematic and netlist')
        notes = (self.out / 'checks.txt').read_text()
        self.assertIn('No final ERC report', notes)
        self.assertIn('KiCad board — rc_filter.kicad_pcb', notes)
        self.assertNotIn('Project — ', notes)
        self.assertIn('Draft', job['warnings'][0])
        self.assertFalse(job['views'])
        self.assertEqual({entry['file'] for entry in job['files']}, {'checks.txt', 'kicad-project.zip'})
        self.assertEqual({c['state'] for c in job['checks']}, {'unknown'})
        with zipfile.ZipFile(self.out / 'kicad-project.zip') as archive:
            self.assertEqual(set(archive.namelist()), {
                'OPEN-ME.txt',
                'project/rc_filter.kicad_pcb', 'project/rc_filter.kicad_pro', 'project/rc_filter.kicad_sch',
                'project/rc_filter.kicad_dru', 'project/3dmodels/R.3dshapes/model.step', 'Device.kicad_sym',
                'Resistors.pretty/R.kicad_mod', 'project/fp-lib-table', 'project/sym-lib-table'})
            self.assertEqual(archive.read(SCOPE['board']), (self.candidate / SCOPE['board']).read_bytes())
            note = archive.read('OPEN-ME.txt').decode()
            self.assertIn('project/rc_filter.kicad_pro', note)
            self.assertIn('DRAFT PROJECT', note)
            self.assertIn('https://www.kicad.org/libraries/license/', note)
        for entry in job['files']:
            self.assertEqual(entry['bytes'], (self.out / entry['file']).stat().st_size)

    def test_rejects_labels_that_could_change_the_plain_text_report(self):
        for name in ('Fake\nCheck passed', 'W' * 81, '   '):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'project name'):
                studio_outputs.collect_outputs(self.run, self.out, display_name=name)
        self.assertFalse(self.out.exists())

    def test_standalone_report_embeds_only_local_views_and_preserves_draft_status(self):
        def inspect(candidate, scope, groups, scratch, out, *, progress=None):
            (out / 'front.png').write_bytes(b'png')
            return None, {'front': 'front.png'}, ['Missing <script>alert(1)</script>'], {}

        self.render.side_effect = inspect
        job = studio_outputs.collect_outputs(self.run, self.out, display_name=DISPLAY_NAME)
        notes = (self.out / 'checks.txt').read_text()
        self.assertIn(f'Project — {DISPLAY_NAME}\nKiCad board — rc_filter.kicad_pcb', notes)
        self.assertIn('inspection.html', {entry['file'] for entry in job['files']})
        html = (self.out / 'inspection.html').read_text()
        self.assertIn(f'>{escape(DISPLAY_NAME)}</h1>', html)
        self.assertIn('rc_filter.kicad_pcb', html.split('<details>')[0])
        self.assertIn('Draft · fabrication files withheld', html)
        self.assertIn('data:image/png;base64,cG5n', html)
        self.assertIn('Missing &lt;script&gt;', html)
        self.assertIn('No final ERC report', html)
        self.assertIn("img-src data:", html)
        self.assertNotIn('<script', html)
        self.assertNotIn(str(self.root), html)
        self.assertNotIn('manufacturing.zip', html)

    def test_native_thickness_in_studio_and_downloads_without_assuming_a_default(self):
        facts = dict(width_mm=20, height_mm=12, thickness_mm=1.6, layers=2, footprints=3, grouping=[],
                     routing=dict(length_mm=19.315, tracks=5, vias=1, below_class=[]),
                     model_counts=dict(footprints=3, footprints_fully_resolved=3), missing_models=[])
        self.render.return_value = facts, {}, [], {}
        job = studio_outputs.collect_outputs(self.run, self.out)
        self.assertIn(dict(label='Nominal thickness', value='1.6 mm'), job['metrics'])
        self.assertIn(dict(label='Track length', value='19.315 mm'), job['metrics'])
        self.assertIn('Track length — 19.315 mm', (self.out / 'checks.txt').read_text())
        self.assertIn('Nominal thickness — 1.6 mm', (self.out / 'checks.txt').read_text())
        facts['thickness_mm'] = None
        _, metrics, warnings = studio_outputs._summary([], facts, True)
        self.assertIn(dict(label='Nominal thickness', value='Unconfirmed'), metrics)
        self.assertTrue(any('board thickness' in warning for warning in warnings))

    def test_model_fit_notice_travels_with_a_draft_project_and_report(self):
        pin = dict(ref='J8', number='2', hole_mm=1, gap_mm=-.075, state='interference',
                   footprint='Connector_JST:JST_XH_B3B-XH-A_1x03_P2.50mm_Vertical',
                   reason='Check the lead.')
        facts = dict(width_mm=20, height_mm=12, thickness_mm=1.2, layers=2, footprints=3, grouping=[],
                     routing=dict(length_mm=19.315, tracks=5, vias=1, below_class=[]),
                     model_counts=dict(footprints=3, footprints_fully_resolved=3), missing_models=[],
                     pin_fit=dict(total=1, checked=1, rows=[pin], reason=''))
        self.render.return_value = facts, {}, [], {}
        job = studio_outputs.collect_outputs(self.run, self.out)
        self.assertEqual(job['fit']['rows'][0]['gap_mm'], -.075)
        self.assertIn('Draft', job['warnings'][0])
        with zipfile.ZipFile(self.out / 'kicad-project.zip') as archive:
            guide = archive.read('OPEN-ME.txt').decode()
        for text in (guide, (self.out / 'checks.txt').read_text()):
            self.assertIn('J8 pin 2', text)
            self.assertIn('0.075 mm', text)
            self.assertIn('JST lists 1.6 mm', text)
            self.assertIn('1.2 mm', text)

    def test_net_class_counts_use_singular_and_plural(self):
        for count, wording in ((1, '1 segment or arc · 1 via ·'), (2, '2 segments and arcs · 2 vias ·')):
            route = dict(tracks=count, vias=count, length_mm=25, below_class=[{}])
            facts = dict(width_mm=30, height_mm=20, thickness_mm=1.2, layers=2, footprints=3, routing=route)
            checks, _, warnings = studio_outputs._summary([], facts, True)
            self.assertIn(wording, next(row['detail'] for row in checks if row['label'] == 'Net-class sizes'))
            self.assertIn('1 copper feature below', warnings[0])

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
        def change(*args, progress=None):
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

    def _final_attempt(self, *, completed=False, incomplete=False, profile=None):
        for name in ('placement-routing', 'artwork'):
            attempt = retained_run.begin_stage(self.run, name)
            self.candidate = attempt.capture(self.candidate)
            if profile and name == 'artwork':
                write_json(self.candidate / 'line.json', profile)
            retained_run.record_completion(self.run, self.report, attempt, self.candidate)
        attempt = retained_run.begin_stage(self.run, 'package')
        candidate = attempt.capture(self.candidate)
        review = attempt.directory / 'review'
        review.mkdir()
        write_json(review / 'candidate.json', dict(files=input_inventory(candidate), scope=SCOPE))
        issues = [] if completed else [dict(type='pin_not_connected', severity='error')]
        erc = dict(sheets=[dict(path='/', violations=issues)])
        drc = dict(violations=[], unconnected_items=issues, schematic_parity=[])
        artifacts, rows = {}, []
        for kind, raw in [('erc', erc), ('drc', drc)]:
            if incomplete and kind == 'drc':
                rows.append(dict(kind=kind, id=kind, outcome='unknown', execution='not_run',
                                 summary='DRC prerequisite failed', details={}))
                continue
            name = f'work/{kind}/{kind}.json'
            (review / name).parent.mkdir(parents=True)
            write_json(review / name, raw)
            artifacts[name] = digest(review / name)
            details = (dict(violations=len(issues), erc_coordinates=dict(status='trusted', scale=1))
                       if kind == 'erc' else dict(violations=0, unconnected_items=len(issues), schematic_parity=0))
            rows.append(dict(kind=kind, id=kind, outcome='pass' if completed else 'defect',
                             execution='ok', summary=f'{len(issues)} issues', details=details))
        rows.append(dict(kind='measurements', id='geometry', execution='ok',
                         outcome='pass' if completed else 'defect',
                         summary='limits met' if completed else 'trace exceeds length budget',
                         details=dict(metrics=dict(trace=dict(value=40, unit='mm', condition='routed')))))
        if profile:
            source = dict(path='line.json', sha256=digest(candidate / 'line.json'))
            constraints = [dict(id=str(i), expected=limit, status='satisfied')
                           for i, limit in enumerate(profile['limits'])]
            rows.append(dict(kind='fab_profile', id='process', execution='ok', outcome='pass',
                             summary='No violations', details=dict(source=source, constraints=constraints)))
        write_json(review / 'result.json', dict(checks=rows, artifact_hashes=artifacts))
        if completed:
            mapping = dict(criterion='Confirm actual header fit.', procedure='Measure the assembled board.')
            write_json(attempt.directory / 'accepted-package.json',
                       dict(physical_obligations=[dict(id='bench-1', mode='bench', mapping=mapping)]))
            retained_run.record_completion(self.run, self.report, attempt, candidate)
            self.report.update(status='accepted', accepted=True)
        else:
            self.report.update(status='failed', accepted=False)
        self.report['attempts'].append(dict(stage='package', identity=self.report['identity'],
                                             status='completed' if completed else 'failed',
                                             directory=str(attempt.directory.relative_to(self.run))))
        retained_run.write_report(self.run, self.report)
        # Use the repository's own rejected-attempt lookup. Substitute only the
        # external review verifier, which normally requires a full native run.
        self.verify = self.enterContext(patch.object(retained_run, 'verify_stage_review',
            side_effect=lambda directory: read_json(directory / 'review/result.json')))
        return review

    def test_checks_show_the_profile_captured_by_the_build(self):
        profile = dict(name='local-2oz', as_of='2026-09-07',
                       limits=[dict(key='min_trace_mm', value=.15, unit='mm'),
                               dict(key='max_board_mm', value=[220, 140], unit='mm')],
                       stackup=dict(layers=[dict(kind='copper', name=side, copper_weight_oz=2)
                                            for side in ('F.Cu', 'B.Cu')]))
        self._final_attempt(completed=True, profile=profile)
        job = studio_outputs.collect_outputs(self.run, self.out, allow_fabrication=False)
        check = next(row for row in job['checks'] if row['label'] == 'Manufacturing rules')
        self.assertEqual(check['state'], 'pass')
        self.assertIn('local-2oz, as of 2026-09-07, 2 oz copper, 2 selected limits', check['detail'])
        text = (self.out / 'checks.txt').read_text()
        self.assertIn(check['detail'], text)
        self.assertIn('min trace 0.15 mm — satisfied', text)
        self.assertIn('max board 220 × 140 mm — satisfied', text)

    def test_unmatched_profile_does_not_claim_a_fabrication_process(self):
        review = self._final_attempt(profile=dict(name='wrong-process', as_of='2026-09-07', limits=[{}]))
        result = read_json(review / 'result.json')
        result['checks'][-1]['details']['source']['sha256'] = 'f' * 64
        write_json(review / 'result.json', result)
        job = studio_outputs.collect_outputs(self.run, self.out)
        check = next(row for row in job['checks'] if row['label'] == 'Manufacturing rules')
        self.assertEqual(check['state'], 'warning')
        self.assertNotIn('wrong-process', (self.out / 'checks.txt').read_text())
        self.assertTrue(any('fabrication profile' in warning for warning in job['warnings']))

    def test_rejected_package_reports_the_same_saved_board_without_fabrication(self):
        review = self._final_attempt()
        job = studio_outputs.collect_outputs(self.run, self.out)
        self.verify.assert_called_once_with(review.parent)
        checks = {row['label']: row for row in job['checks']}
        self.assertEqual(checks['Electrical rules']['state'], 'fail')
        self.assertEqual(checks['Board rules']['state'], 'fail')
        self.assertEqual(checks['Measurements']['state'], 'fail')
        self.assertIn('trace exceeds length budget', checks['Measurements']['detail'])
        self.assertIn('trace — 40 mm (routed)', (self.out / 'checks.txt').read_text())
        self.assertIn(dict(label='Open connections', value='1'), job['metrics'])
        self.assertTrue(any('Draft' in text for text in job['warnings']))
        self.assertEqual({item['file'] for item in job['files']},
                         {'kicad-project.zip', 'checks.txt', 'erc.json', 'drc.json'})
        for kind in ('erc', 'drc'):
            self.assertEqual((self.out / f'{kind}.json').read_bytes(),
                             (review / f'work/{kind}/{kind}.json').read_bytes())
        self.assertEqual(job['erc_coordinates']['scale'], 1)

    def test_rejected_review_preserves_verified_erc_when_drc_never_ran(self):
        self._final_attempt(incomplete=True)
        job = studio_outputs.collect_outputs(self.run, self.out)
        self.assertTrue((self.out / 'erc.json').exists())
        self.assertFalse((self.out / 'drc.json').exists())
        self.assertFalse(any(row['label'] == 'Open connections' for row in job['metrics']))
        self.assertIn('DRC prerequisite failed', (self.out / 'checks.txt').read_text())

    def test_unverified_or_mismatched_rejected_reports_leave_only_the_draft(self):
        review = self._final_attempt()
        verifier = self.verify.side_effect
        self.verify.side_effect = ValueError('review changed')
        for mode in ('refusal', 'stale-report', 'different-project'):
            with self.subTest(mode=mode):
                if mode == 'stale-report':
                    self.verify.side_effect = verifier
                    write_json(review / 'work/drc/drc.json', dict(violations=[]))
                if mode == 'different-project':
                    (review.parent / 'candidate/project/rc_filter.kicad_dru').write_text('changed rules')
                out = self.root / mode
                job = studio_outputs.collect_outputs(self.run, out)
                self.assertEqual({p.name for p in out.iterdir()}, {'kicad-project.zip', 'checks.txt'})
                self.assertTrue(any('Final check reports unavailable' in warning for warning in job['warnings']))
                self.assertEqual({check['state'] for check in job['checks']}, {'unknown'})

    def test_partial_brief_suppresses_manufacturing_even_after_technical_acceptance(self):
        self._final_attempt(completed=True)
        with patch.object(studio_outputs, '_manufacturing') as manufacture:
            job = studio_outputs.collect_outputs(self.run, self.out, allow_fabrication=False)
        manufacture.assert_not_called()
        self.verify.assert_not_called()
        self.assertFalse(job['bom'])
        self.assertTrue(any('Draft' in row['label'] for row in job['files']))
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {'kicad-project.zip', 'checks.txt', 'erc.json', 'drc.json'})
        self.assertEqual(job['physical_obligations'], [dict(
            id='bench-1', status='pending', criterion='Confirm actual header fit.',
            procedure='Measure the assembled board.')])
        text = (self.out / 'checks.txt').read_text()
        self.assertIn('bench-1 (pending) — Confirm actual header fit.', text)
        self.assertIn('Measure the assembled board.', text)

    def _package(self):
        attempt = retained_run.begin_stage(self.run, 'package')
        stage = retained_run.CompletedStage('package', attempt.directory, self.candidate, {})
        fab = stage.directory / 'review/work/assembly/fab'
        (fab / 'drill').mkdir(parents=True)
        (fab / 'bom.csv').write_text('Designator,Footprint,Quantity,Comment,Manufacturer,Partnumber,LCSC Part #\n'
                                     '"R1,R2",R0603,2,100k,,,\n')
        (fab / 'cpl.csv').write_text('checked placement file')
        (fab / 'drill/test.drl').write_text('checked drill file')
        (fab / 'drill/nonplated.drl').write_text('checked NPTH')
        (fab / 'drill/test-drl_map.gbr').write_text('reference drawing')
        (fab / 'gerbers').mkdir()
        (fab / 'gerbers/board.gtl').write_text('checked copper')
        (fab / 'gerbers/board.gm1').write_text('checked outline')
        (fab / 'gerbers.zip').write_bytes(b'checked gerber file')
        write_json(fab / 'manifest.json', dict(files=input_inventory(fab),
                   drill=dict(pth='test.drl', npth='nonplated.drl'), enabled_fab_layers=['F.Cu', 'Edge.Cuts']))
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
        fab, manifest, bom = studio_outputs._manufacturing(self.run, self.report, stage, SCOPE, files, checks, self.out)
        self.assertEqual(bom, [dict(references='R1,R2', footprint='R0603', quantity=2, value='100k',
                                    manufacturer='', part_number='', supplier_code='')])
        settings = studio_outputs._order_settings(dict(thickness_mm=1.6, layers=2))
        job = dict(ordering=settings, assembly='hand', metrics=[dict(label='Board size', value='20 × 30 mm')],
                   fit=dict(summary='One pin needs review.', rows=[], notes=['Verify pin diameter.']))
        studio_outputs._manufacturing_archive(fab, manifest, job, 'test.kicad_pcb', {'profile': '1 oz copper'},
                                              self.root, self.out)
        with zipfile.ZipFile(self.out / 'manufacturing.zip') as archive:
            note = archive.read('ORDERING.txt').decode()
            self.assertIn('1.6 mm nominal thickness and 2 copper layers', note)
            self.assertIn('test.kicad_pcb', note)
            self.assertIn('20 × 30 mm', note)
            self.assertIn('1 oz copper', note)
            self.assertIn('Verify pin diameter.', note)
            self.assertEqual(archive.read('manifest.json'), (fab / 'manifest.json').read_bytes())
            self.assertIn('drill/test.drl', archive.namelist())
            self.assertIn('drill/test-drl_map.gbr', archive.namelist())
            for path in ('gerbers.zip', 'bom.csv', 'cpl.csv'):
                self.assertEqual(archive.read(path), (self.out / path).read_bytes())
            with zipfile.ZipFile(self.out / 'bare-board.zip') as bare:
                members = ['gerbers/board.gtl', 'gerbers/board.gm1', 'drill/test.drl', 'drill/nonplated.drl']
                self.assertCountEqual(bare.namelist(), [Path(name).name for name in members])
                for name in members:
                    self.assertEqual(bare.read(Path(name).name), archive.read(name))
        self.assertEqual((self.out / 'cpl.csv').read_text(), 'checked placement file')

    def test_missing_native_thickness_never_assumes_a_default_in_order_instructions(self):
        for facts in (None, {'layers': 2}, {'layers': 2, 'thickness_mm': None}):
            self.assertIn('Confirm the thickness', studio_outputs._order_settings(facts))

    def test_fit_warnings_take_priority_over_proposing_supplier_settings(self):
        facts = dict(thickness_mm=1.2, layers=2)
        self.assertIn('Select 1.2 mm', studio_outputs._order_settings(facts, dict(review=False)))
        message = studio_outputs._order_settings(facts, dict(review=True))
        self.assertTrue(message.startswith('Resolve the pin fit warnings before ordering.'))
        self.assertIn('1.2 mm nominal thickness and 2 copper layers', message)
        self.assertNotIn('Select', message)
        self.assertIn('Review pin fit', studio_outputs._order_settings(None, dict(review=True)))

    def test_bare_board_needs_every_approved_layer_and_both_drills(self):
        stage, _, _ = self._package()
        fab = stage.directory / 'review/work/assembly/fab'
        for name in ('drill/nonplated.drl', 'gerbers/board.gtl'):
            manifest = read_json(fab / 'manifest.json')
            del manifest['files'][name]
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Bare-board'):
                studio_outputs._bare_board(fab, manifest, self.out)
            self.assertFalse((self.out / 'bare-board.zip').exists())

    def test_passing_package_shows_pending_supplier_placement_action_and_each_side(self):
        stage, _, rows = self._package()
        cpl = 'Designator,Mid X,Mid Y,Layer,Rotation\nU1,8,12,Top,90\nJ2,4,10,Bottom,180\n'
        report = dict(designators=[dict(designator='U1', layer='Top'), dict(designator='J2', layer='Bottom')])
        preview = fab_package.preview_obligations('PREVIEW_REQUIRED', 'a' * 64, report, cpl)
        rows[0].update(execution='ok', outcome='pass', summary='Corrected CPL')
        rows[0]['details']['artifacts']['rotation'] = dict(status='PREVIEW_REQUIRED', preview_obligations=preview)
        checks, metrics, warnings = studio_outputs._summary(rows, None, True)
        states = {row['label']: row['state'] for row in checks}
        self.assertEqual(states['Fabrication files'], 'pass')
        self.assertEqual(states['Supplier placement preview'], 'warning')
        self.assertTrue(any('orientation and polarity' in message for message in warnings))
        job = dict(checks=checks, metrics=metrics, warnings=warnings, assembly='jlcpcb', physical_obligations=[])
        text = studio_outputs._report(job, stage, self.report, rows, [], None, {})
        detail = next(row['detail'] for row in checks if row['label'] == 'Supplier placement preview')
        self.assertIn(fab_package.PREVIEW_ACTION, detail)
        self.assertIn('J2 (Bottom), U1 (Top)', detail)
        self.assertIn(detail, text)
        self.assertNotIn('Y is negated', text)

    def test_hand_positions_explain_both_coordinate_frames_only_when_released(self):
        stage, _, rows = self._package()
        rows[0].update(execution='ok', outcome='pass', summary='Hand assembly')
        for accepted in (True, False):
            checks, metrics, warnings = studio_outputs._summary(rows, None, accepted, hand=True)
            job = dict(checks=checks, metrics=metrics, warnings=warnings, assembly='hand', physical_obligations=[])
            text = studio_outputs._report(job, stage, self.report, rows, [], None, {})
            detail = next(row['detail'] for row in checks if row['label'] == 'Fabrication files')
            for term in ('KiCad footprint origins', 'Y is negated', 'top left', 'Supplier rotation'):
                self.assertEqual(term in detail, accepted)
                self.assertEqual(term in text, accepted)

    def test_no_supplier_preview_without_an_operator_obligation(self):
        for rotation in (dict(status='not_declared'), dict(status='ok', preview_obligations=None)):
            with self.subTest(rotation=rotation):
                package = dict(kind='fab_package', execution='ok', outcome='pass',
                               details=dict(artifacts=dict(rotation=rotation)))
                checks, _, warnings = studio_outputs._summary([package], None, True)
                self.assertNotIn('Supplier placement preview', [row['label'] for row in checks])
                self.assertEqual(warnings, [])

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
