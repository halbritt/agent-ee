"""Ordinary Studio use and failures, without launching native tools or signing in."""
from contextlib import ExitStack
from http.client import HTTPConnection
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch

from agent_ee import cli, harnesses, native_run, studio, studio_http, studio_job
from agent_ee.storage import digest, write_json

REQUEST = dict(mode='starter', name='Input filter', values={'resistance_ohm': 4700})
POST = {'Content-Type': 'application/json', 'X-Agent-EE': 'studio'}


class StudioDisplayNameTests(unittest.TestCase):
    def test_starter_exports_the_validated_project_name(self):
        inputs = studio_job.validate_request(dict(REQUEST, name='  R&D / 4.7 kΩ  '), prose=False)
        with tempfile.TemporaryDirectory() as tmp, \
                patch('agent_ee.studio_intent.prepare_starter'), \
                patch.object(studio_job.build_workflow, 'run', return_value=dict(accepted=True, status='accepted')), \
                patch.object(studio_job, '_artifacts', return_value={}) as exporter:
            studio_job.build(tmp, inputs, author=None, on_inspect=lambda _: None)
        self.assertEqual(exporter.call_args.kwargs['display_name'], 'R&D / 4.7 kΩ')


class StudioCase(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(studio, 'toolchain', return_value=([], [])))
        self.workspace = stack.enter_context(studio.Workspace(self.root, None).open())
        self.server = stack.enter_context(studio_http.serve(self.workspace))
        self.address = self.server.server_address
        self.prefix = self.server.prefix
        self.server_thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01})
        self.server_thread.start()
        stack.callback(self.server_thread.join, 5)
        stack.callback(self.server.shutdown)

    def request(self, path, body=None, *, method=None, headers=None, absolute=False):
        connection = HTTPConnection(*self.address, timeout=10)
        try:
            payload = json.dumps(body) if body is not None and not isinstance(body, bytes) else body
            if headers is None:
                headers = POST if body is not None else {}
            connection.request(method or ('POST' if body is not None else 'GET'),
                               path if absolute else self.prefix + path, payload, headers)
            response = connection.getresponse()
            header = dict(response.getheaders())
            data = response.read()
            if header.get('Content-Type') == 'application/json' and data:
                data = json.loads(data)
            return response.status, data, header
        finally:
            connection.close()

    @staticmethod
    def fake(root, inputs, author, cancel, event, tick):
        (root / 'build').mkdir()
        write_json(root / 'build/build-report.json', {'attempts': [{'stage': 'schematic'}]})
        tick()
        event({'stage': 'inspect'})
        path = root / studio_job.PENDING_DOWNLOADS / 'fab.zip'
        path.parent.mkdir()
        path.write_bytes(b'export')
        event({'output': {'files': [dict(file='fab.zip', bytes=6, group='fabrication', sha256=digest(path))]}})
        return native_run.Execution({'execution': 'ok'}, returncode=0)

    def start_job(self, runner=None):
        with patch.object(studio_job, 'run_worker', runner or self.fake):
            status, job, _ = self.request('api/jobs', REQUEST)
            self.assertEqual(status, 202, job)
            self.workspace.current.thread.join(3)
            self.assertFalse(self.workspace.current.thread.is_alive())
        return self.request('api/jobs/' + job['id'])[1]

    def test_local_ui_uses_relative_api_and_bundled_javascript(self):
        status, html, header = self.request('')
        self.assertEqual(status, 200)
        self.assertIn(b'agent-ee', html)
        self.assertIn("frame-ancestors 'none'", header['Content-Security-Policy'])
        self.assertNotIn('unsafe-inline', header['Content-Security-Policy'])
        self.assertEqual(header['Referrer-Policy'], 'no-referrer')
        for path in ('/style.css', '/app.js', '/vendor/three.module.js', '/agent-ee.svg'):
            self.assertEqual(self.request(path, absolute=True)[0], 200)
        status, data, _ = self.request('api/config')
        self.assertEqual(status, 200)
        self.assertEqual(data['jobs'], [])
        self.assertFalse(data['prose'])
        self.assertTrue(data['starter']['fields'])

    def test_opening_the_editor_or_history_does_not_wait_for_native_probes(self):
        entered, release = threading.Event(), threading.Event()

        def slow_probe():
            entered.set()
            self.assertTrue(release.wait(5))
            return [], ['ngspice']

        with patch.object(studio, 'toolchain', side_effect=slow_probe) as probe:
            settings = self.request('api/workspace')[1]
            self.assertTrue(settings['checking'])
            self.assertFalse(settings['ready'])
            self.assertTrue(settings['starter']['fields'])
            probe.assert_not_called()
            thread = threading.Thread(target=self.workspace.config)
            thread.start()
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.request('api/workspace')[1]['jobs'], [])
            finally:
                release.set()
                thread.join(5)
            self.assertFalse(self.request('api/workspace')[1]['checking'])
            self.assertEqual(self.request('api/jobs', REQUEST)[0], 400)
            probe.assert_called_once_with()
        self.assertTrue(self.request('api/config')[1]['ready'])

    def test_session_url_required_and_other_origins_refused(self):
        for path in ('/', '/api/config', '/another/api/config', '/index.html', '/vendor/../studio.py'):
            self.assertEqual(self.request(path, absolute=True)[0], 404)
        for headers in ({'Host': 'unrelated.invalid'}, {'Origin': 'null'},
                        {'Sec-Fetch-Site': 'cross-site'}, {'Origin': 'https://other.invalid'}):
            self.assertEqual(self.request('api/config', headers=headers)[0], 403)
        self.assertEqual(self.request('api/jobs', REQUEST, headers={'Content-Type': 'application/json'})[0], 403)
        self.assertEqual(self.request('api/jobs', REQUEST, headers={'X-Agent-EE': 'studio'})[0], 400)
        self.assertEqual(self.workspace.recent(), [])

    def test_invalid_or_oversized_inputs_never_reach_workers(self):
        with patch.object(studio_job, 'run_worker', side_effect=AssertionError('worker started')):
            for body in (b'{"name":"x","name":"y"}', b'[' * 2000, b'a' * (studio_http.LIMIT + 1),
                         dict(REQUEST, name=' '), dict(REQUEST, name='x\n'), dict(REQUEST, name='z' * 81),
                         dict(REQUEST, mode='prose'), dict(REQUEST, out='/'), dict(REQUEST, values=[]),
                         dict(REQUEST, values={'width_mm': False}), dict(REQUEST, mode='design'),
                         dict(REQUEST, values={'width_mm': 10**7}), dict(REQUEST, requirements='unexpected')):
                with self.subTest(kind=str(body)[:60]):
                    self.assertEqual(self.request('api/jobs', body)[0], 400)
        self.assertEqual(self.workspace.recent(), [])

    def test_offline_examples_use_local_parts_and_accept_no_file_parameter(self):
        status, examples, _ = self.request('api/examples')
        self.assertEqual(status, 200)
        self.assertEqual(examples[0]['design']['assembly'], 'hand')
        self.assertEqual(examples[0]['design']['parts']['U1']['value'], 'NE555')
        self.assertEqual(self.request('api/examples', {'path': '/'})[0], 404)

    def test_json_editor_round_trip_is_local_and_preserves_user_text(self):
        status, design, _ = self.request('api/starter', {'values': REQUEST['values']})
        self.assertEqual(status, 200)
        self.assertEqual(design['parts']['R1']['value'], '4700')
        self.assertEqual(self.request('api/starter', {'values': {}, 'path': '/'})[0], 400)
        self.assertEqual(self.request('api/starter', {'values': {'width_mm': 0}})[0], 400)
        design['board']['width_mm'] = 36
        raw = json.dumps(design, indent=2)
        request = dict(mode='design', name='My filter', design=raw)
        with patch.object(studio_job, 'run_worker', self.fake):
            status, job, _ = self.request('api/jobs', request)
            self.assertEqual(status, 202, job)
            self.workspace.current.thread.join(3)
        reopened = self.request('api/jobs/' + job['id'])[1]
        self.assertEqual(reopened['design'], raw)
        self.assertEqual(reopened['state'], 'complete')
        with patch.object(studio_job, 'run_worker', side_effect=AssertionError('unexpected worker')):
            for invalid in ('[]', '', raw + ' ' * 131072, '{"assembly":"hand","assembly":"hand"}',
                            json.dumps(dict(design, assembly='supplier')),
                            json.dumps(dict(design, name='../../outside'))):
                self.assertEqual(self.request('api/jobs', dict(request, design=invalid))[0], 400)
            self.assertEqual(self.request('api/jobs', dict(REQUEST, design=raw))[0], 400)
            self.assertEqual(self.request('api/jobs', dict(request, requirements='also this'))[0], 400)

    def test_progress_counts_reports_without_calling_them_passes_or_restarting_the_stage(self):
        job = studio.Job(self.root, REQUEST, None)
        job._advance('intent', 1)
        run = self.root / 'build'
        stage = dict(stage='package', directory='stages/07-package-board')
        checks = run / stage['directory'] / 'review/checks'
        checks.mkdir(parents=True)
        write_json(run / 'build-report.json', dict(attempts=[stage]))
        job._tick(force=True)
        started = job.started
        self.assertEqual(job.snapshot()['message'], 'Checks and fabrication')
        write_json(checks / 'drc.json', dict(outcome='fail'))
        (checks / 'writing.json.part').touch()
        (checks / 'alias.json').symlink_to('drc.json')
        job._tick(force=True)
        self.assertEqual(job.snapshot()['message'], 'Checks and fabrication · 1 check report recorded')
        write_json(checks / 'erc.json', dict(outcome='pass'))
        job._tick(force=True)
        self.assertIn('2 check reports recorded', job.snapshot()['message'])
        self.assertEqual(job.started, started)
        self.assertEqual(job.stage['state'], 'running')
        self.assertNotIn('output', job.snapshot())
        # A report outside the run cannot supply progress.
        self.assertEqual(studio_job._check_count(run, dict(directory='../build/' + stage['directory'])), '')

    def test_build_reopen_and_changed_download(self):
        job = self.start_job()
        self.assertEqual(job['state'], 'complete', job)
        self.assertEqual(job['values']['resistance_ohm'], 4700)
        self.assertTrue(all(stage['state'] == 'complete' for stage in job['stages']))
        self.assertEqual(self.request('api/config')[1]['jobs'][0]['id'], job['id'])
        item = job['output']['files'][0]
        url = item['url']
        self.assertTrue(url.startswith(self.prefix))
        status, content, headers = self.request(url, absolute=True)
        self.assertEqual((status, content), (200, b'export'))
        self.assertIn('attachment', headers['Content-Disposition'])
        self.assertEqual(self.request(url, absolute=True, method='HEAD')[1], b'')
        folder = self.root / job['id']
        self.assertNotIn(self.prefix, (folder / 'project.json').read_text())
        self.assertNotIn('url', studio.Workspace(self.root, None).get(job['id'])['output']['files'][0])
        path = folder / 'downloads/fab.zip'
        path.write_bytes(b'change')
        self.assertEqual(self.request(url, absolute=True)[0], 409)
        path.unlink()
        path.symlink_to(folder / 'project.json')
        self.assertNotEqual(self.request(url, absolute=True)[0], 200)
        path.unlink()
        path.parent.rename(folder / 'real')
        path.parent.symlink_to(folder / 'real')
        (folder / 'real/fab.zip').write_bytes(b'export')
        self.assertNotEqual(self.request(url, absolute=True)[0], 200)
        for name in ('project.json', 'build.log', '../project.json', '%2e%2e%2fproject.json'):
            self.assertEqual(self.request(url.replace('fab.zip', name), absolute=True)[0], 404)

    def test_draft_progress_preserves_the_failed_stage_during_rendering_and_on_reopen(self):
        reason = 'Could not route the board.'
        live = []

        def draft(root, inputs, author, cancel, event, tick):
            (root / 'build').mkdir()
            write_json(root / 'build/build-report.json', dict(attempts=[dict(stage='placement-routing')]))
            event(dict(stage='draft', error=reason, brief_only=False))
            live.append(self.workspace.current.snapshot())
            for detail in ('Rendering the front', 'Plotting the schematic'):
                event(dict(stage='inspect', detail=detail))
                tick(force=True)
                live.append(self.workspace.current.snapshot())
            path = root / studio_job.PENDING_DOWNLOADS / 'kicad-project.zip'
            path.parent.mkdir()
            path.write_bytes(b'zip')
            item = dict(file=path.name, bytes=3, group='project', sha256=digest(path))
            event(dict(error=reason, output=dict(files=[item])))
            return native_run.Execution({'execution': 'failed'}, returncode=1)

        saved = self.start_job(draft)
        reopened = studio.Workspace(self.root, None).get(saved['id'])
        for snapshot, detail in zip(live, ('Preparing previews', 'Rendering the front', 'Plotting the schematic'),
                                    strict=True):
            self.assertEqual(snapshot['state'], 'running')
            self.assertIn(detail, snapshot['message'])
            self.assertNotIn('output', snapshot)
            self.assertEqual(snapshot['stages'][-1]['state'], 'running')
        for snapshot in [*live, saved, reopened]:
            self.assertIn('Draft only', snapshot['message'])
            self.assertEqual(snapshot['error'], reason)
            stages = {row['id']: row['state'] for row in snapshot['stages']}
            self.assertEqual(stages['placement-routing'], 'failed')
            self.assertEqual(stages['artwork'], 'pending')
            self.assertEqual(stages['package'], 'pending')
        self.assertEqual(reopened['state'], 'failed')
        self.assertEqual(reopened['stages'][-1]['state'], 'complete')
        self.assertEqual(reopened['output']['files'][0]['group'], 'project')

    def test_draft_interruption_keeps_the_original_error_and_withholds_files(self):
        for stop in ('cancel', 'timeout'):
            with self.subTest(stop=stop):
                cancelling = {}

                def draft(root, inputs, author, cancel, event, tick):
                    (root / 'build').mkdir()
                    write_json(root / 'build/build-report.json', dict(attempts=[dict(stage='package')]))
                    event(dict(stage='draft', error='DRC failed.', brief_only=False))
                    event(dict(stage='inspect', detail='Rendering the back'))
                    (root / studio_job.PENDING_DOWNLOADS).mkdir()
                    if stop == 'cancel':
                        cancel.cancel()
                        cancelling.update(self.workspace.current.snapshot())
                    return native_run.Execution({'execution': stop}, returncode=-9)

                job = self.start_job(draft)
                self.assertEqual(job['state'], 'cancelled' if stop == 'cancel' else 'failed')
                self.assertIn('DRC failed.', job['error'])
                if stop == 'timeout':
                    self.assertIn('timed out', job['error'])
                else:
                    self.assertEqual(cancelling['state'], 'cancelling')
                    self.assertEqual(cancelling['stages'][-2]['state'], 'failed')
                    self.assertNotIn('output', cancelling)
                self.assertEqual(job['stages'][-2]['state'], 'failed')
                self.assertEqual(job['stages'][-1]['state'], job['state'])
                self.assertNotIn('output', job)
                self.assertFalse((self.root / job['id'] / studio_job.PENDING_DOWNLOADS).exists())

    def test_brief_only_draft_keeps_passed_package_and_flags_requirements(self):
        job = studio.Job(self.root, dict(REQUEST, mode='prose'), None)
        job._advance('intent', 1)
        with patch.object(studio_job, 'current_stage', return_value=(1, 'package', '')):
            job._begin_draft('Some brief requirements remain unresolved.', True)
        stages = {row['id']: row['state'] for row in job.snapshot()['stages']}
        self.assertEqual(stages['requirements'], 'failed')
        self.assertEqual(stages['package'], 'complete')
        self.assertEqual(stages['inspect'], 'running')

    def test_final_save_failure_withholds_browser_downloads_and_cli_success(self):
        def save(path, data):
            if data['state'] == 'complete':
                raise OSError('No space left on device')
            write_json(path, data)

        with patch.object(studio, 'write_json', save):
            job = self.start_job()
            self.assertEqual(job['state'], 'failed')
            self.assertEqual(job['stages'][-1]['state'], 'failed')
            self.assertIn('No space left', job['error'])
            self.assertNotIn('output', job)
            self.assertFalse((self.root / job['id'] / 'downloads').exists())
            self.assertFalse((self.root / job['id'] / studio_job.PENDING_DOWNLOADS).exists())
            self.assertEqual(studio.Workspace(self.root, None).get(job['id'])['state'], 'failed')
            with patch.object(studio_job, 'run_worker', self.fake), \
                    patch('sys.stdout', new_callable=StringIO) as out, \
                    patch('sys.stderr', new_callable=StringIO) as err:
                self.assertEqual(cli.main(['starter', '--out', str(self.root / 'board')]), 1)
                self.assertNotIn('--open', out.getvalue())
                self.assertIn('Could not save project.json', err.getvalue())
                self.assertIn('No space left', err.getvalue())

    def test_unfinished_downloads_stay_private_on_failure_or_cancellation(self):
        for reason in ('cancel', 'zip error', 'missing folder'):
            with self.subTest(reason=reason):
                def stop(root, inputs, author, cancel, event, tick):
                    result = self.fake(root, inputs, author, cancel, event, tick)
                    pending = root / studio_job.PENDING_DOWNLOADS
                    self.assertFalse((root / 'downloads').exists())
                    if reason == 'cancel':
                        cancel.cancel()
                    elif reason == 'zip error':
                        raise OSError('disk full while writing ZIP')
                    else:
                        (pending / 'fab.zip').unlink()
                        pending.rmdir()
                    return result
                job = self.start_job(stop)
                folder = self.root / job['id']
                self.assertEqual(job['state'], 'cancelled' if reason == 'cancel' else 'failed')
                self.assertEqual(json.loads((folder / 'project.json').read_text())['state'], job['state'])
                self.assertNotIn('output', job)
                self.assertFalse((folder / 'downloads').exists())
                self.assertFalse((folder / studio_job.PENDING_DOWNLOADS).exists())
                if reason == 'missing folder':
                    self.assertIn('publish downloads', job['error'])

    def test_open_a_moved_cli_run_read_only_and_recheck_its_downloads(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'Moved CLI build'
        files = outside / 'downloads'
        files.mkdir(parents=True)
        project = files / 'kicad-project.zip'
        project.write_bytes(b'zip')
        original = dict(REQUEST, id='Old name', created='2026-01-01T00:00:00Z', state='complete',
                        output=dict(files=[dict(file=project.name, bytes=3, group='project', sha256=digest(project))]))
        write_json(outside / 'project.json', original)
        key = self.workspace.attach(outside)
        self.assertIn(key, [job['id'] for job in self.workspace.recent()])
        record = self.request('api/jobs/' + key)[1]
        url = record['output']['files'][0]['url']
        self.assertEqual(self.request(url, absolute=True)[:2], (200, b'zip'))
        self.assertFalse((self.root / key).exists())
        self.assertEqual(json.loads((outside / 'project.json').read_bytes()), original)
        project.write_bytes(b'new')
        self.assertEqual(self.request(url, absolute=True)[0], 409)
        with self.assertRaises(ValueError):
            self.workspace.attach(files)

    def test_cancellation_one_job_and_workspace_at_a_time(self):
        def slow(root, inputs, author, cancel, event, tick):
            cancel.cancelled.wait(4)
            return native_run.Execution({'execution': 'interrupted'}, returncode=-15)

        with self.assertRaises(studio.Busy), studio.Workspace(self.root, None).open():
            self.fail('Two owners of the same workspace')
        with patch.object(studio_job, 'run_worker', slow):
            status, job, _ = self.request('api/jobs', REQUEST)
            self.assertEqual(status, 202)
            self.assertEqual(self.request('api/jobs', REQUEST)[0], 409)
            self.assertEqual(self.request(f"api/jobs/{job['id']}/cancel", {})[0], 200)
            self.workspace.current.thread.join(3)
        self.assertEqual(self.workspace.get(job['id'])['state'], 'cancelled')
        self.assertEqual(self.start_job()['state'], 'complete')
        self.assertEqual(len(self.workspace.recent()), 2)

    def test_worker_failure_timeout_and_interrupted_workspace(self):
        def broken(root, inputs, author, cancel, event, tick):
            event({'output': {'files': []}})
            return native_run.Execution({'execution': 'timeout'}, returncode=-9)
        job = self.start_job(broken)
        self.assertEqual(job['state'], 'failed')
        self.assertNotIn('output', job)
        self.assertIn('timed out', job['error'])
        path = self.root / job['id'] / 'project.json'
        write_json(path, dict(job, state='running'))
        recovered = studio.Workspace(self.root, None).get(job['id'])
        self.assertEqual(recovered['state'], 'failed')
        self.assertIn('stopped', recovered['error'])

    def test_file_release_requires_accepted_build(self):
        updates = []

        def export(run, folder, *, allow_fabrication, progress, display_name):
            self.assertFalse(allow_fabrication)
            progress('Rendering the front')
            return {'files': [{'file': 'fab.zip', 'group': 'fabrication', 'bytes': 0}], 'views': {}}

        with patch('agent_ee.studio_intent.prepare_starter', return_value=self.root / 'plan'), \
                patch.object(studio_job.build_workflow, 'run', return_value=dict(accepted=False, status='failed',
                    reason='ERC failed', completed=[{'stage': 'schematic'}])), \
                patch('agent_ee.studio_outputs.collect_outputs', export):
            (self.root / studio_job.PENDING_DOWNLOADS).mkdir()
            (self.root / studio_job.PENDING_DOWNLOADS / 'fab.zip').touch()
            with self.assertRaisesRegex(ValueError, 'ERC failed.*incomplete design'):
                studio_job.build(self.root, REQUEST, author=None, on_inspect=updates.append,
                                 on_draft=lambda reason, checked: updates.append((reason, checked)))
        self.assertEqual(updates, [('ERC failed', False), 'Rendering the front', 'Preparing downloads'])

    def test_prose_requires_explicit_subscription_and_all_requirements(self):
        data = dict(name='Brief', mode='prose', requirements='Filter the signal.')
        with self.assertRaises(ValueError):
            studio_job.validate_request(data, prose=False)
        inputs = studio_job.validate_request(data, prose=True)
        self.assertEqual(inputs['requirements'], data['requirements'])
        for text in ('', '# Title only', '€' * 12000, 'a\0b'):
            with self.assertRaises(ValueError):
                studio_job.validate_request(dict(data, requirements=text), prose=True)
        with patch.object(studio_job.design_generate, 'generate', return_value={
                'status': 'accepted_partial', 'accepted': False, 'attempts': [{'reason': 'Unsupported item'}]}) as model, \
                patch.object(studio_job, '_artifacts', side_effect=AssertionError('published partial board')):
            with self.assertRaisesRegex(ValueError, 'Unsupported item'):
                studio_job.build(self.root, inputs, author=studio_job.DEFAULT_AUTHOR, on_inspect=self.fail)
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.kwargs['author'], studio_job.DEFAULT_AUTHOR)

    def test_unresolved_brief_projects_a_checked_draft_without_fabrication(self):
        from agent_ee.studio_intent import starter_design
        attempt = self.root / 'generation/attempt-001'
        run = attempt / 'build'
        run.mkdir(parents=True)
        write_json(attempt / 'statement.json', starter_design({}))
        quote = 'Use four copper layers'
        write_json(attempt / 'provenance.json', dict(trace=[dict(field='intent', quote=quote)], untraced=[],
                                                    agent_selected=['Hand assembly']))
        write_json(run / 'build-report.json', dict(accepted=True, status='accepted', completed=[{'stage': 'schematic'}]))
        pending = self.root / studio_job.PENDING_DOWNLOADS
        pending.mkdir()
        (pending / 'kicad-project.zip').write_bytes(b'zip')
        draft = dict(files=[dict(file='kicad-project.zip', bytes=3, group='project')], views={})
        with patch.object(studio_job.design_generate, 'generate', return_value={
                'status': 'accepted', 'accepted': True, 'selected_attempt': 1}), \
                patch('agent_ee.studio_outputs.collect_outputs', return_value=draft) as exporter:
            result = studio_job.build(self.root, dict(mode='prose', name='Draft board', requirements=quote),
                                      author=studio_job.DEFAULT_AUTHOR, on_inspect=self.fail)
        exporter.assert_called_once_with(run, pending, allow_fabrication=False, progress=None,
                                         display_name='Draft board')
        self.assertIn('unresolved', result['error'])
        self.assertTrue(result['output']['intent']['requirements'][0]['unresolved'])
        self.assertCountEqual([item['file'] for item in result['output']['files']],
                              ['kicad-project.zip', 'design.json', 'requirements.txt', 'intent.json'])

    def test_all_files_contains_only_the_approved_studio_downloads(self):
        folder = self.root / studio_job.PENDING_DOWNLOADS
        folder.mkdir()
        (self.root / 'design.json').write_text('{"assembly":"hand"}')
        (self.root / 'build.log').write_text('test internal trace')
        (folder / 'scratch.txt').write_text('not a download')
        names = ['kicad-project.zip', 'manufacturing.zip', 'bare-board.zip', 'gerbers.zip',
                 'bom.csv', 'cpl.csv', 'board.glb']
        files = []
        for name in names:
            data = (name + ' checked').encode()
            (folder / name).write_bytes(data)
            files.append(dict(file=name, bytes=len(data), group='fabrication'))
        with patch('agent_ee.studio_outputs.collect_outputs', return_value=dict(files=files, views={'model':'board.glb'})):
            output = studio_job._artifacts(self.root, self.root / 'build', True)
        first = output['files'][0]
        self.assertEqual(first['file'], 'all-files.zip')
        self.assertEqual(first['sha256'], digest(folder / first['file']))
        with zipfile.ZipFile(folder / first['file']) as archive:
            self.assertCountEqual(archive.namelist(), [*names, 'design.json'])
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (folder / name).read_bytes())

    def test_selected_subscription_and_standalone_executable(self):
        with patch.dict(os.environ, {'CODEX_HOME': str(self.root)}, clear=True), patch.object(Path, 'home', return_value=self.root):
            self.assertEqual(harnesses.codex_auth_home(), self.root)
            binary = self.root / '.codex/packages/standalone/current/bin/codex'
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b'\x7fELF')
            binary.chmod(0o755)
            self.assertEqual(harnesses.executable_for('codex'), str(binary))
            self.assertIn('AGENT_EE_CODEX_BINARY', studio.prose_unavailable(studio_job.DEFAULT_AUTHOR))
            binary.with_name('codex-code-mode-host').touch()
            self.assertIn('AGENT_EE_CODEX_BINARY', studio.prose_unavailable(studio_job.DEFAULT_AUTHOR))
            binary.with_name('codex-code-mode-host').chmod(0o755)
            self.assertIn('codex login', studio.prose_unavailable(studio_job.DEFAULT_AUTHOR))
            (self.root / 'auth.json').touch()
            self.assertEqual(studio.prose_unavailable(studio_job.DEFAULT_AUTHOR), '')
            with patch.dict(os.environ, {'AGENT_EE_CODEX_AUTH_HOME': '/elsewhere'}):
                self.assertEqual(harnesses.codex_auth_home(), Path('/elsewhere'))

    def test_subscription_path_symlink_uses_the_native_tool_directory(self):
        program = self.root / 'cli with spaces/codex'
        program.parent.mkdir()
        program.write_bytes(b'\x7fELF')
        host = program.with_name('codex-code-mode-host')
        host.touch()
        host.chmod(0o755)
        program.chmod(0o755)
        (self.root / 'codex').symlink_to(program)
        (self.root / 'auth.json').touch()
        env = {'PATH': str(self.root), 'CODEX_HOME': os.path.relpath(self.root)}
        with patch.dict(os.environ, env, clear=True), patch.object(Path, 'home', return_value=self.root):
            self.assertEqual(harnesses.executable_for('codex'), str(program))
            self.assertEqual(harnesses.codex_auth_home(), self.root)
            self.assertEqual(studio.prose_unavailable(studio_job.DEFAULT_AUTHOR), '')

    def test_cli_rejects_invalid_port_and_starter_inputs(self):
        with patch('sys.stderr'):
            self.assertEqual(cli.main(['studio', '--port', '65536']), 2)
            self.assertEqual(cli.main(['starter', '--out', str(self.root / 'new'), '--width-mm', '-1']), 2)
        self.assertFalse((self.root / 'new').exists())


class ToolchainTests(unittest.TestCase):
    def test_open_multiple_runs_starts_with_the_first_and_leaves_the_workspace_empty(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        workspace = root / 'scratch'
        argv = ['studio', '--no-browser', '--workspace', str(workspace)]
        for i, name in enumerate(['Divider', 'Filter']):
            folder = root / name
            folder.mkdir()
            write_json(folder / 'project.json', dict(REQUEST, name=name, id=name, state='complete',
                                                     created=f'2026-01-0{i+1}T00:00:00Z'))
            argv.extend(['--open', str(folder)])
        argv.extend(['--open', str(root / 'Divider')])
        with patch.object(studio_http, 'serve') as serve, patch('sys.stdout', new_callable=StringIO) as output:
            serve.return_value.__enter__.return_value.url = 'http://127.0.0.1/'
            self.assertEqual(cli.main(argv), 0)
        active = serve.call_args.args[0]
        self.assertEqual([job['name'] for job in active.recent()], ['Filter', 'Divider'])
        start_id = output.getvalue().split('#build/')[1].splitlines()[0]
        self.assertEqual(active.get(start_id)['name'], 'Divider')
        self.assertEqual(list(workspace.iterdir()), [])

    def test_brief_hint_uses_the_installed_launcher_and_preserves_unsaved_work(self):
        hint = studio.prose_unavailable(None)
        self.assertIn('Save your brief', hint)
        self.assertIn('./studio --allow-prose', hint)
        with patch.object(studio, '__file__', '/usr/lib/agent-ee/src/agent_ee/studio.py'):
            self.assertIn('/usr/bin/agent-ee studio --allow-prose', studio.prose_unavailable(None))

    def test_studio_launcher_reports_its_own_version_without_probing(self):
        with patch.object(studio, 'toolchain', side_effect=AssertionError('tools probed')), \
                patch('sys.stdout', new_callable=StringIO) as out, self.assertRaises(SystemExit) as exit:
            cli.main(['studio', '--version'])
        self.assertEqual(exit.exception.code, 0)
        self.assertEqual(out.getvalue().strip(), f'agent-ee Studio {studio.__version__}')

    def test_check_setup_starts_neither_workspace_nor_server_and_gives_repair_hints(self):
        optional = dict(name='Pillow', ok=False, required=False, detail='Install python3-pil.')
        needed = dict(name='ngspice', ok=False, required=True, detail='Install ngspice.')
        found = dict(name='kicad-cli', ok=True, required=True, version='10.0.9')
        with patch.object(studio, 'Workspace', side_effect=AssertionError('workspace opened')), \
                patch.object(studio_http, 'serve', side_effect=AssertionError('server opened')), \
                patch.object(studio, 'toolchain') as probe, \
                patch('sys.stdout', new_callable=StringIO) as out, \
                patch('sys.stderr', new_callable=StringIO) as err:
            probe.return_value = [optional, found], []
            self.assertEqual(cli.main(['studio', '--check']), 0)
            self.assertIn('10.0.9', out.getvalue())
            self.assertIn('OPTIONAL', out.getvalue())
            self.assertIn('Install python3-pil.', out.getvalue())
            self.assertEqual(err.getvalue(), '')
            with patch.object(studio, 'prose_unavailable', return_value='Sign in to Codex.'):
                self.assertEqual(cli.main(['studio', '--check', '--allow-prose']), 1)
                self.assertIn('Sign in to Codex.', out.getvalue())
            probe.return_value = [optional, needed], ['ngspice']
            self.assertEqual(cli.main(['studio', '--check']), 1)
            self.assertIn('Install ngspice.', out.getvalue())
            self.assertIn('ngspice', err.getvalue())
            self.assertNotIn('Pillow', err.getvalue())

    def test_release_and_checkout_revisions_in_directories_with_spaces(self):
        generate = studio_job.design_generate
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'Studio App'
        package = root / 'src' / 'agent_ee'
        package.mkdir(parents=True)
        self.enterContext(patch.object(generate, '__file__', str(package / 'design_generate.py')))
        # Each worker has a fresh in-process source snapshot.
        self.enterContext(patch.object(generate, 'code_identity', generate.code_identity.__wrapped__))
        commit = 'a' * 40
        router = 'b' * 40
        write_json(root / 'RELEASE.json', {'commit': commit})
        tools = [dict(name='kicad-route', ok=True, version=router, binary_sha256='f' * 64),
                 dict(name='scipy', ok=False, version='error')]
        with patch.object(generate.subprocess, 'run', side_effect=FileNotFoundError), \
                patch.object(studio, 'toolchain', return_value=(tools, [])) as probe:
            text = studio_job._build_versions(None)
            probe.assert_called_once_with(full_revision=True)
            self.assertIn(commit, text)
            self.assertIn('kicad-route ' + router, text)
            self.assertIn('binary SHA-256 ' + 'f' * 64, text)
            self.assertNotIn('scipy', text)
            self.assertNotIn('author', text)
            write_json(root / 'RELEASE.json', {'commit': 'invalid'})
            self.assertIsNone(generate.code_identity()['git_commit'])
        head = generate.subprocess.CompletedProcess([], 0, str(root) + '\n' + commit + '\n')
        status = generate.subprocess.CompletedProcess([], 0, ' M file.py')
        with patch.object(generate.subprocess, 'run', side_effect=[head, status]):
            source = generate.code_identity()
            self.assertTrue(source['git_dirty'])
            self.assertEqual(source['git_commit'], commit)

    def test_toolchain_checks_the_actual_native_environment(self):
        host = {name: dict(path='/usr/bin/' + name, sha256='abc', version_output='10.0.9', exit_code=0)
                for name in ('kicad-cli', 'pcbnew', 'python3', 'ngspice', 'bwrap', 'kicad-route', 'agent-ee-placement')}
        sandbox = dict(ngspice='/usr/bin/ngspice', pcbnew='10.0.9', numpy='2.2', scipy_error='missing solver')
        host['kicad-route']['engine_sha256'] = 'f' * 64
        with patch.object(cli, 'tool_report', return_value=dict(prerequisites=host)), \
                patch.object(studio, '_sandbox_tools', return_value=sandbox):
            rows, missing = studio.toolchain(full_revision=True)
        hashes = {r['name']: r['binary_sha256'] for r in rows if 'binary_sha256' in r}
        self.assertEqual(hashes, {'agent-ee-placement': 'abc', 'kicad-route': 'f' * 64})
        self.assertIn('kicad-cli', missing)
        self.assertIn('scipy', missing)
        self.assertNotIn('numpy', missing)
        self.assertNotIn('ngspice', missing)
        self.assertIn('missing solver', next(row['detail'] for row in rows if row['name'] == 'scipy'))
        local = '/usr/local/bin/kicad-cli'
        host['kicad-cli']['path'] = sandbox['kicad-cli'] = local
        with patch.object(cli, 'tool_report', return_value=dict(prerequisites=host)), \
                patch.object(studio, '_sandbox_tools', return_value=sandbox):
            for router in (None, '/other/kicad-cli', local):
                sandbox['router_cli'] = router
                rows, missing = studio.toolchain()
                self.assertEqual('kicad-cli' in missing, router != local)
                if router != local:
                    detail = next(r['detail'] for r in rows if r['name'] == 'kicad-cli')
                    self.assertIn('router finds', detail)
                    self.assertIn(local, detail)
