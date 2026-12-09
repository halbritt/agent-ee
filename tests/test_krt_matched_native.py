"""Host benchmark paths survive collection, and failures remain failures."""
import importlib.util
import json
import os
import shutil
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('matched_bench', ROOT / 'benchmarks/krt-matched/bench.py')
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


class EngineSourceTests(unittest.TestCase):
    def test_receipt_from_another_source_tree_cannot_qualify_a_binary(self):
        spec = importlib.util.spec_from_file_location('engine_build', ROOT / 'scripts/build_placement_engine.py')
        builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(builder)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for relative in builder.sources(ROOT):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / relative, target)
            binary = root / 'planner'
            binary.write_text('#!/bin/sh\nexit 0\n')
            binary.chmod(0o755)
            sources = builder.sources(root)
            receipt = dict(schema=builder.SCHEMA, source_sha256=sources,
                cargo_lock_sha256=sources['crates/placement-engine/Cargo.lock'],
                binary_sha256=builder.sha(binary), rust_unit_tests='passed',
                build=dict(profile='release', frozen=True),
                toolchain=dict(rustc=builder.RUSTC + '\nhost: ' + builder.TARGET,
                    cargo=builder.CARGO, target=builder.TARGET, cpu='x86-64', source_path_remap='/opt/agent-ee'))
            builder.receipt_path(binary).write_text(json.dumps(receipt))
            with patch.object(bench, 'REPO', root), \
                 patch('agent_ee.placement_job.rust_executable', return_value=binary):
                self.assertTrue(bench.verify_engine()['verified'])
                source = next((root / 'crates/placement-engine/src').glob('*.rs'))
                source.write_text(source.read_text() + '\n// changed source\n')
                self.assertFalse(bench.verify_engine()['verified'])


class NativeBenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(bench, 'verify_engine', return_value={'verified': True}))
        self.enterContext(patch.object(bench, 'host_snapshot', return_value={}))

    def test_mismatched_engine_refuses_before_job_and_has_no_scored_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / 'source.kicad_pcb'
            board.write_text('input')
            board.with_suffix('.kicad_pro').write_text('{}')
            with patch.object(bench, 'router_checkout', return_value='/router'), \
                 patch.object(bench, 'intent_for', return_value={}), \
                 patch.object(bench, 'verify_engine', return_value={'verified': False, 'error': 'source differs'}), \
                 patch.object(bench, 'run') as run:
                result = bench.agent_ee_job(board, board, {}, 'tag', root / 'out')
            run.assert_not_called()
            self.assertEqual(result['job_status'], 'runtime_refused')
            self.assertIsNone(result['output'])
            self.assertIn('source differs', Path(result['log']).read_text())
            with patch.object(bench, 'agent_ee_job', return_value=result), \
                 patch.object(bench, 'groups_for', return_value={}), \
                 patch.object(bench, 'result', return_value={'score': None}), \
                 patch.object(bench, 'direct_router') as direct:
                bench.route_arm(SimpleNamespace(name='source', no_pours=False, tools=['agent-ee']))
            direct.assert_not_called()

    def test_reuse_refuses_rule_revision_or_project_mismatch_before_copying(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old = root / 'old/boards/board'
            bench.write_json(old / 'prep.json', {'stated_fab_rules': {
                'revision': 2, 'values': {'hole_clearance': 0.20}}})
            bench.write_json(old / 'norm/board.kicad_pro', {
                'board': {'design_settings': {'rules': {'min_hole_clearance': 0.25}}}})
            with patch.object(bench, 'RUNS', root / 'new'):
                for revision, message in ((1, 'requested fab-rule revision'), (2, 'project differs')):
                    with self.subTest(revision=revision), self.assertRaisesRegex(SystemExit, message):
                        bench.reuse(SimpleNamespace(name='board', source=str(root / 'old'), fab_rules_revision=revision))
            self.assertFalse((root / 'new').exists())

    def test_direct_router_uses_adapter_environment_and_preserves_rule_bytes(self):
        spec = importlib.util.spec_from_file_location('direct_route', ROOT / 'benchmarks/krt-matched/direct_route.py')
        direct = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(direct)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / 'input.kicad_pcb'
            board.write_text('board')
            board.with_suffix('.kicad_pro').write_text('{"rules": "original"}')
            out = root / 'out'
            with patch.object(direct.sys, 'argv', ['direct_route.py', str(board), str(out), '30', '/router']), \
                 patch.object(direct.subprocess, 'run', return_value=SimpleNamespace(returncode=2, stdout='', stderr='failed')) as run:
                direct.main()
            env = run.call_args.kwargs['env']
            self.assertEqual(env, direct.routing_adapter.board_route_env('/router', out / 'home'))
            self.assertNotIn('PYTHONPATH', env)
            self.assertEqual((out / 'candidate/input/board.kicad_pro').read_bytes(), board.with_suffix('.kicad_pro').read_bytes())
            self.assertEqual(json.loads((out / 'direct-route.json').read_text())['exit_code'], 2)

    def test_job_retains_native_outputs_and_original_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / 'source.kicad_pcb'
            board.write_text('input board')
            board.with_suffix('.kicad_pro').write_text('{"original": true}')
            board.with_suffix('.kicad_dru').write_text('(version 1)')
            out = root / 'cell with spaces'

            def execute(argv, log, **options):
                config = json.loads(Path(argv[3]).read_text())
                self.assertEqual(options['env']['HOME'], os.environ['HOME'])
                self.assertEqual(config['router']['checkout'], '/explicit/router')
                for row in config['inputs'].values():
                    self.assertEqual(bench.sha256(row['path']), row['sha256'])
                job = Path(argv[5])
                job.mkdir()
                candidate = job / 'candidate.kicad_pcb'
                candidate.write_text('saved candidate')
                bench.write_json(job / 'job-report.json', {'status': 'completed', 'final': {'board': str(candidate)}})
                bench.write_json(job / 'incumbent.json', {'board': str(candidate)})
                Path(log).write_text('native job')
                return {'exit_code': 0, 'wall_s': 1}

            with patch.object(bench, 'router_checkout', return_value='/explicit/router'), \
                 patch.object(bench, 'intent_for', return_value={}), patch.object(bench, 'run', side_effect=execute):
                record = bench.agent_ee_job(board, board, {}, 'tag', out)
            self.assertEqual(Path(record['output']).read_text(), 'saved candidate')
            self.assertEqual(record['placement'], record['output'])
            self.assertEqual((out / 'inputs/source.kicad_pro').read_bytes(), board.with_suffix('.kicad_pro').read_bytes())
            self.assertEqual((out / 'inputs/source.kicad_dru').read_bytes(), board.with_suffix('.kicad_dru').read_bytes())
            self.assertEqual(record['execution_environment'], 'host')

    def test_failed_native_job_has_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / 'source.kicad_pcb'
            board.write_text('input')
            board.with_suffix('.kicad_pro').write_text('{}')
            with patch.object(bench, 'router_checkout', return_value='/explicit/router'), \
                 patch.object(bench, 'intent_for', return_value={}), \
                 patch.object(bench, 'run', return_value={'exit_code': 2, 'wall_s': 1}):
                record = bench.agent_ee_job(board, board, {}, 'tag', root / 'out')
            self.assertEqual(record['exit_code'], 2)
            self.assertIsNone(record['output'])
            self.assertIsNone(record['placement'])

    def test_native_environment_keeps_host_context(self):
        with patch.dict(os.environ, {'PYTHONPATH': '/existing', 'CODEX_HOME': '/configured'}):
            env = bench.native_env()
        self.assertEqual(env['CODEX_HOME'], '/configured')
        self.assertEqual(env['PYTHONPATH'], str(ROOT / 'src') + os.pathsep + '/existing')

    def test_direct_route_creates_native_parent_and_reads_operation_result(self):
        spec = importlib.util.spec_from_file_location('direct_route', ROOT / 'benchmarks/krt-matched/direct_route.py')
        direct = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(direct)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            checkout = root / 'router'
            (checkout / 'tools').mkdir(parents=True)
            (checkout / 'tools/rust_engine_kicad.py').write_text('# bridge\n')
            engine = checkout / 'rust-engine/target/release/kicad-route-engine'
            engine.parent.mkdir(parents=True)
            engine.write_text('#!/bin/sh\nexit 0\n')
            engine.chmod(0o755)
            board = root / 'input.kicad_pcb'
            board.write_text('board')
            board.with_suffix('.kicad_pro').write_text('{}')
            out = root / 'out'
            published = out / 'out/native/board.kicad_pcb'
            op_result = {
                'status': 'complete',
                'reason': None,
                'budgets': {'wall_elapsed_ms': 950},
                'phases': [
                    {'phase': 'native_export', 'status': 'ok', 'elapsed_ms': 120, 'detail': None, 'child': None},
                    {'phase': 'rust_route', 'status': 'ok', 'elapsed_ms': 400, 'detail': None, 'child': None},
                    {'phase': 'native_apply_validate', 'status': 'ok', 'elapsed_ms': 380, 'detail': None, 'child': None},
                    {'phase': 'final_publish', 'status': 'ok', 'elapsed_ms': 50, 'detail': None, 'child': None},
                ],
                'export_backend': 'rust',
                'apply_backend': 'rust',
                'export_fallback_reason': None,
                'apply_fallback_reason': None,
                'threads_used': 8,
                'winning_arm': 'arm_1',
                'routing': {'expanded_states': 1234, 'work_used': 567890, 'added_track_count': 42, 'added_via_count': 3},
                'publication': {'destination_path': str(published), 'published': True},
            }

            def fake_run(argv, **_kwargs):
                self.assertTrue((out / 'out/native').is_dir())
                published.write_text('routed board')
                (out / 'out/operation-result.json').write_text(json.dumps(op_result))
                return SimpleNamespace(returncode=0, stdout='ok', stderr='')

            with patch.object(direct.sys, 'argv', ['direct_route.py', str(board), str(out), '30', str(checkout)]), \
                 patch.object(direct.subprocess, 'run', side_effect=fake_run):
                direct.main()

            saved = json.loads((out / 'direct-route.json').read_text())
            self.assertEqual(saved['exit_code'], 0)
            self.assertEqual(saved['board'], str(published.resolve()))
            self.assertEqual(saved['export_backend'], 'rust')
            self.assertEqual(saved['apply_backend'], 'rust')
            self.assertEqual(saved['threads_used'], 8)
            self.assertEqual(saved['winning_arm'], 'arm_1')
            self.assertEqual(saved['expanded_states'], 1234)
            self.assertEqual(saved['work_used'], 567890)
            self.assertEqual(saved['rust_route_s'], 0.4)
            self.assertEqual(saved['export_apply_s'], 0.55)
            self.assertEqual(saved['phase_ms']['rust_route'], 400)

    def test_score_records_drc_wall_s_and_direct_router_forwards_telemetry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            board = root / 'b.kicad_pcb'
            board.write_text('pcb')
            board.with_suffix('.kicad_pro').write_text('{}')

            def fake_subproc(argv, **_kwargs):
                Path(argv[argv.index('--output') + 1]).write_text(json.dumps({'violations': [], 'unconnected_items': []}))
                return SimpleNamespace(returncode=0, stdout='', stderr='')

            with patch.object(bench.subprocess, 'run', side_effect=fake_subproc), \
                 patch.object(bench, 'copper', return_value={'vias': 1, 'track_segments': 2, 'track_length_mm': 3.4}):
                scored = bench.score(board, board, root / 'score')
            self.assertIn('drc_wall_s', scored)
            self.assertGreaterEqual(scored['drc_wall_s'], 0.0)

            out = root / 'direct'

            def fake_run(_argv, log, **_kwargs):
                job = out / 'job'
                job.mkdir(parents=True, exist_ok=True)
                routed = job / 'routed.kicad_pcb'
                routed.write_text('routed')
                bench.write_json(job / 'direct-route.json', {
                    'exit_code': 0, 'elapsed_s': 1.2, 'board': str(routed),
                    'export_backend': 'python', 'apply_backend': 'rust',
                    'export_fallback_reason': 'copper_text', 'apply_fallback_reason': None,
                    'threads_used': 8, 'winning_arm': 'arm_0',
                    'rust_route_s': 0.3, 'export_apply_s': 0.8,
                    'expanded_states': 500, 'work_used': 9000, 'phases': [], 'phase_ms': {},
                })
                Path(log).write_text('done')
                return {'exit_code': 0, 'wall_s': 1.3}

            with patch.object(bench, 'router_checkout', return_value='/router'), \
                 patch.object(bench, 'run', side_effect=fake_run):
                rec = bench.direct_router(board, board, 'tag', out)
            self.assertEqual(rec['export_backend'], 'python')
            self.assertEqual(rec['apply_backend'], 'rust')
            self.assertEqual(rec['export_fallback_reason'], 'copper_text')
            self.assertEqual(rec['threads_used'], 8)
            self.assertEqual(rec['winning_arm'], 'arm_0')
            self.assertEqual(rec['rust_route_s'], 0.3)
            self.assertEqual(rec['export_apply_s'], 0.8)


if __name__ == '__main__':
    unittest.main()
