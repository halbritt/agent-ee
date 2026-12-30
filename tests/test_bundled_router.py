"""The release uses its own router without Git or a sibling checkout."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from agent_ee import kicad_route_attempt as router
from agent_ee import pose_milp, routing_adapter
from agent_ee.acquisition import placement as legacy

ROOT = Path(__file__).resolve().parents[1]
ROUTER = ROOT / 'crates/kicad-route'


class BundledRouter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.router = self.base / 'app/crates/kicad-route'
        self.engine = self.router / 'rust-engine/target/release/kicad-route-engine'
        self.engine.parent.mkdir(parents=True)
        self.engine.write_bytes(b'not executed')
        self.engine.chmod(0o755)
        for name in ('rust-engine/Cargo.toml', 'rust-engine/Cargo.lock', 'rust-engine/build.rs',
                     'rust-engine/src/main.rs', 'tools/rust_engine_kicad.py', 'LICENSE', 'UPSTREAM'):
            file = self.router / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('test')
        files, problems = router.code_files(self.router)
        self.assertFalse(problems)
        (self.router / 'UPSTREAM').write_text('a' * 40 + ' ' + router.canonical_identity(files))
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch.object(router, '_agent_ee_repo_root', return_value=self.base / 'app'))
        self.enterContext(patch.dict(router.SANDBOX, checkout=str(self.base / 'sandbox')))

    def test_real_import_includes_the_matching_bridge_and_engine(self):
        revision, sha = (ROUTER / 'UPSTREAM').read_text().split()
        record, problems = router.checkout_record(ROUTER)
        self.assertEqual(problems, [])
        self.assertTrue(record['clean'])
        self.assertEqual(record['commit'], revision)
        self.assertEqual(record['code_sha256'], sha)
        files, problems = router.code_files(ROUTER)
        self.assertEqual(problems, [])
        self.assertTrue({'rust-engine/src/lib.rs', 'rust-engine/Cargo.lock', 'rust-engine/build.rs',
                         'tools/rust_engine_kicad.py', 'LICENSE'} <= files.keys())
        self.assertFalse((ROUTER / 'lab').exists())

    def test_placement_jobs_and_rust_parity_have_their_original_native_inputs(self):
        # The Rust parity test would quietly return if the demo were absent.
        for name in ('ac_matching/chain', 'bus_routing/bus', 'delay_matching/delay',
                     'group_matching/group', 'inter_pair_matching/pairs', 'pair_impedance/board',
                     'pair_stripline/board', 'route_demo/route_demo'):
            board = ROUTER / 'fixtures' / name
            for suffix in ('.kicad_pcb', '.kicad_pro', '.kicad_dru'):
                with self.subTest(project=name, suffix=suffix):
                    self.assertTrue(board.with_suffix(suffix).is_file())
        for utility in ('rename_nets.py', 'pour.py', 'facts.py'):
            self.assertTrue((ROUTER / 'src/kicad_route/kicad' / utility).is_file(), utility)

    def test_no_checkout_or_legacy_python_required(self):
        (self.base / 'kicad-route').mkdir()
        with patch.object(router, 'tree_status', side_effect=AssertionError('Git required')):
            self.assertEqual(router.resolve_kicad_route_checkout(), self.router)
            self.assertEqual(router.resolve_kicad_route_engine(), self.engine)
            self.assertEqual(routing_adapter.preflight()['problems'], [])
            argv = routing_adapter.board_route_argv(self.router, self.base, self.base / 'out', budget_s=30)
            self.assertEqual(argv[:2], [str(self.engine), 'route-native'])
            self.assertEqual(argv[argv.index('--native-bridge') + 1], str(self.router / 'tools/rust_engine_kicad.py'))
            spec = routing_adapter.step(project='design', board='filter.kicad_pcb', schematic='filter.kicad_sch',
                                        label='build', name='filter')
            self.assertTrue(spec['source'].endswith('/rust-engine/src'))
        for module in (pose_milp, legacy):
            self.assertEqual(module.child_argv(self.router)[:2], ['/usr/bin/python3', '-I'])
            self.assertTrue(module.child_argv(self.base)[0].endswith('/.venv-krt/bin/python'))

    def test_built_bundle_wins_over_a_stale_opt_install(self):
        stale = self.base / 'sandbox'
        stale.mkdir()
        self.assertEqual(router.resolve_kicad_route_checkout(), self.router)
        self.engine.unlink()
        self.assertEqual(router.resolve_kicad_route_checkout(), stale)

    def test_release_engine_must_match_the_download_after_an_overlay(self):
        release = self.base / 'app/RELEASE.json'
        release.write_text(json.dumps({'engines': {self.engine.name: router.digest(self.engine)}}))
        self.assertEqual(routing_adapter.preflight()['problems'], [])
        self.engine.write_bytes(b'executable from earlier download')
        self.assertIn('differs from RELEASE.json', ' '.join(routing_adapter.preflight()['problems']))
        override = self.base / 'custom-router'
        override.write_bytes(b'explicit developer build')
        override.chmod(0o755)
        with patch.dict(os.environ, AGENT_EE_KICAD_ROUTE_ENGINE=str(override)):
            probe = routing_adapter.preflight()
            self.assertEqual(probe['problems'], [])
            self.assertEqual(probe['engine_sha256'], router.digest(override))
        release.write_text('{}')
        self.assertIn('RELEASE.json', ' '.join(routing_adapter.preflight()['problems']))
        self.engine.unlink()
        (self.base / 'sandbox').mkdir()
        self.assertEqual(router.resolve_kicad_route_checkout(), self.router)
        self.assertIn('missing executable', ' '.join(routing_adapter.preflight()['problems']))

    def test_no_mixing_with_external_or_sandbox_engine(self):
        external = self.base / 'external'
        os.environ['AGENT_EE_KICAD_ROUTE_CHECKOUT'] = str(external)
        self.assertEqual(router.resolve_kicad_route_checkout(), external)
        self.assertEqual(router.resolve_kicad_route_checkout(self.router), self.router)
        self.assertIsNone(router.resolve_kicad_route_engine())
        del os.environ['AGENT_EE_KICAD_ROUTE_CHECKOUT']
        self.engine.unlink()
        with patch.object(shutil, 'which', return_value='/elsewhere/kicad-route-engine'):
            self.assertIsNone(router.resolve_kicad_route_engine())
            self.assertTrue(routing_adapter.preflight()['problems'])

    def test_modified_implementation_and_bad_metadata_are_refused(self):
        for name in ('rust-engine/build.rs', 'rust-engine/src/main.rs', 'tools/rust_engine_kicad.py',
                     'rust-engine/Cargo.lock', 'UPSTREAM'):
            with self.subTest(name=name):
                path = self.router / name
                original = path.read_bytes()
                path.write_bytes(b'different')
                self.assertTrue(routing_adapter.preflight()['problems'])
                path.write_bytes(original)
        (self.router / 'tools/another.py').symlink_to(self.engine)
        self.assertTrue(routing_adapter.preflight()['problems'])

    def test_debian_packages_without_record_are_still_fingerprinted(self):
        import importlib.metadata
        from types import SimpleNamespace
        for name in ('numpy', 'scipy'):
            folder = self.base / name
            folder.mkdir()
            (folder / '__init__.py').write_text('')
            (folder / 'solver.so').write_text('library')
        pkg = SimpleNamespace(files=None, version='1.0', locate_file=lambda entry: self.base / entry)
        with patch.object(importlib.metadata, 'distribution', return_value=pkg), \
                patch('sys.prefix', str(self.base)):
            original = pose_milp.runtime_identity()
            (self.base / 'numpy/solver.so').write_text('replacement')
            self.assertNotEqual(original['files_sha256'], pose_milp.runtime_identity()['files_sha256'])
            (self.base / 'scipy/__init__.py').unlink()
            with self.assertRaisesRegex(ValueError, 'cannot locate'):
                pose_milp.runtime_identity()
