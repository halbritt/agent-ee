"""The Linux download must survive relocation and exclude local scratch and old captures."""
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'scripts'), *sys.path]):
    import package_release as release


class ReleaseTests(unittest.TestCase):
    def test_manifest_covers_the_runtime_without_private_work_or_benchmark_inputs(self):
        files = {p.as_posix() for p in release.release_files()}
        self.assertTrue({'studio', 'bin/agent-ee', 'src/agent_ee/studio_assets/index.html',
                         'src/agent_ee/viewer_assets/vendor/LICENSE', 'docs/design-compile.md',
                         'docs/file-origins.json', 'crates/kicad-route/UPSTREAM',
                         'scripts/build_placement_engine.py', str(release.PLANNER), str(release.ROUTER),
                         'fixtures/fab-export/jlc-templates.json'} <= files)
        self.assertFalse(any(p.startswith(('evidence/', 'references/', 'benchmarks/', 'profiles/'))
                             or p.endswith(('.log', '.pyc', '.pdf', '.kicad_pcb', '.kicad_sch'))
                             or Path(p).name in ('auth.json', 'project.json')
                             for p in files))
        self.assertTrue(all(p.startswith(('fixtures/fab-export/jlc-', 'fixtures/design-examples/'))
                            for p in files if p.startswith('fixtures/')))

    def test_writes_only_requested_regular_files_with_reproducible_metadata(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prefix = 'agent-ee-linux'
        checkout = base / 'new location'
        checkout.mkdir()
        (checkout / 'studio').write_bytes(b'launch')
        (checkout / 'studio').chmod(0o755)
        (checkout / 'auth.json').write_text('private')
        (checkout / 'log').symlink_to(checkout / 'auth.json')
        archive = base / 'a.tar.gz'
        other = base / 'b.tar.gz'
        with patch.object(release, 'ROOT', checkout):
            for filename in (archive, other):
                (checkout / 'studio').touch()
                release.write_archive(filename, prefix, 1700000000, [Path('studio')], {'README.md': b'read me'})
            self.assertEqual(archive.read_bytes(), other.read_bytes())
            with self.assertRaisesRegex(ValueError, 'regular file'):
                release.write_archive(base / 'link.tar.gz', prefix, 1700000000, [Path('log')], {})
        with tarfile.open(archive) as tree:
            self.assertCountEqual(tree.getnames(), [prefix + '/studio', prefix + '/README.md'])
            self.assertEqual(tree.getmember(prefix + '/studio').mode, 0o755)
            self.assertEqual(tree.getmember(prefix + '/README.md').mode, 0o644)
            self.assertTrue(all(item.isfile() and not item.uid and not item.gid for item in tree))

    def test_notices_deduplicate_shared_versions_and_keep_all_terms(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        package = dict(name='example', version='1.0', license='MIT', source='registry', id='one',
                       manifest_path=str(base / 'Cargo.toml'))
        data = json.dumps(dict(packages=[package, dict(source=None)]))
        with patch.object(release.subprocess, 'check_output', return_value=data):
            with self.assertRaisesRegex(ValueError, 'Missing upstream notice'):
                release.dependency_notices()
            (base / 'LICENSE-MIT').write_text('example permission')
            (base / 'NOTICE').write_text('example notice')
            notices = release.dependency_notices().decode()
            self.assertEqual(notices.count('example 1.0'), 1)
            self.assertIn('example permission', notices)
            self.assertIn('example notice', notices)
