"""The Linux download must survive relocation and exclude local scratch and old captures."""
import json
import re
import shutil
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, 'path', [str(ROOT / 'scripts'), *sys.path]):
    import package_release as release


class ReleaseTests(unittest.TestCase):
    def test_download_guides_link_to_bundled_files_or_the_matching_revision(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        files = [path for path in release.release_files() if path.suffix == '.md']
        revision = release.git('rev-parse', 'HEAD')
        archive = base / 'manual.tar.gz'
        release.write_archive(archive, 'app', 1700000000, files, {}, revision=revision)
        with tarfile.open(archive) as bundle:
            bundle.extractall(base, filter='data')
        app = base / 'app'
        self.assertIn('](docs/design-compile.md)', (app / 'README.md').read_text())
        self.assertIn('](design-compile.md)', (app / 'docs/studio.md').read_text())
        compiler = (app / 'docs/design-compile.md').read_text()
        self.assertIn(f'/blob/{revision}/docs/fab-export.md#hand-assembly)', compiler)
        self.assertIn('](#hand-assembly)', compiler)
        for page in app.rglob('*.md'):
            for href in re.findall(r'\]\(([^()\s]+)\)', page.read_text()):
                url = urlsplit(href)
                if not url.scheme and url.path:
                    target = (page.parent / unquote(url.path)).resolve()
                    self.assertTrue(target.is_relative_to(app) and target.exists(), (page, href))

    def test_download_does_not_mask_a_missing_source_link(self):
        source = Path('docs/studio.md')
        for href in ('missing-design-guide.md', '../../private.md'):
            with self.subTest(href=href), self.assertRaisesRegex(ValueError, 'Missing documentation target'):
                release.guide_links(f'[guide]({href})'.encode(), source, source, [], 'HEAD')

    def test_router_wrapper_identity_does_not_depend_on_checkout_location(self):
        env = release.build_native.router_environment()
        wrapper = env['RUSTC_WORKSPACE_WRAPPER']
        self.assertEqual(wrapper, 'router-rustc.sh')
        self.assertEqual(shutil.which(wrapper, path=env['PATH']), str(ROOT / 'scripts' / wrapper))

    def test_local_paths_in_engine_binaries_block_a_public_archive(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        with patch.object(release, 'ROOT', root):
            for rel in (release.PLANNER, release.ROUTER):
                path = root / rel
                path.parent.mkdir(parents=True)
                path.write_bytes(str(root / 'local/file.rs').encode())
                with self.assertRaisesRegex(ValueError, 'local build paths'):
                    release.write_archive(root / 'app.tar.gz', 'app', 0, [rel], {})

    def test_manifest_covers_the_runtime_without_private_work_or_benchmark_inputs(self):
        files = {p.as_posix() for p in release.release_files()}
        self.assertTrue({'studio', 'bin/agent-ee', 'src/agent_ee/studio_assets/index.html',
                         'src/agent_ee/viewer_assets/vendor/LICENSE', 'docs/design-compile.md',
                         'docs/file-origins.json', 'crates/kicad-route/UPSTREAM',
                         'scripts/build_placement_engine.py', str(release.PLANNER), str(release.ROUTER),
                         'fixtures/fab-export/jlc-templates.json'} <= files)
        maps = {p for p in files if p.startswith('references/')}
        self.assertIn('references/package-map/kicad-10.0.9-lcsc-1.json', maps)
        for path in maps:
            self.assertRegex(path, r'^references/package-map/(generate\.py|kicad-\d+\.\d+\.\d+-lcsc-1\.json)$')
        self.assertFalse(any(p.startswith(('evidence/', 'benchmarks/', 'profiles/'))
                             or p.endswith(('.log', '.pyc', '.pdf', '.kicad_pcb', '.kicad_sch'))
                             or Path(p).name in ('auth.json', 'project.json')
                             for p in files))
        self.assertTrue(all(p.startswith(('fixtures/fab-export/jlc-', 'fixtures/design-examples/'))
                            for p in files if p.startswith('fixtures/')))
        self.assertFalse(any(p.startswith(('crates/kicad-route/fixtures/', 'crates/kicad-route/src/'))
                             for p in files))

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

    def test_desktop_package_uses_a_relocatable_launcher_and_the_same_notices(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        archive = base / 'portable.tar.gz'
        sources = ['bin/agent-ee', 'LICENSE', 'deployment/agent-ee.desktop', 'crates/kicad-route/LICENSE',
                   'crates/placement-engine/src/job.rs', 'src/agent_ee/viewer_assets/vendor/LICENSE',
                   'src/agent_ee/studio_assets/agent-ee.svg']
        release.write_archive(archive, 'runtime', 1700000000, list(map(Path, sources)), {'RUST-NOTICES.txt': b'rust'})
        stage = base / 'Extracted application'
        app = release.debian_tree(stage, archive, 'runtime')
        launcher = stage / 'usr/bin/agent-ee'
        self.assertEqual(launcher.resolve(), app / 'bin/agent-ee')
        self.assertTrue(launcher.stat().st_mode & 0o111)
        desktop = (stage / 'usr/share/applications/agent-ee.desktop').read_text()
        self.assertIn('Exec=/usr/bin/agent-ee studio', desktop)
        self.assertTrue((stage / 'usr/share/icons/hicolor/scalable/apps/agent-ee.svg').is_file())
        notices = (stage / 'usr/share/doc/agent-ee/copyright').read_text()
        for attribution in ('drandyhaas', 'halbritt', 'three.js', 'rust'):
            self.assertIn(attribution, notices)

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
