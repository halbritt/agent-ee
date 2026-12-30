#!/usr/bin/python3
"""Pack the checked source-layout Linux runtime with both native engines and notices."""
import argparse
import gzip
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import build_native
import build_placement_engine as placement
import check_origins
from agent_ee import __version__

ROOT = build_native.ROOT
PLANNER = Path('build/placement-engine/agent-ee-placement')
ROUTER = Path('crates/kicad-route/rust-engine/target/release/kicad-route-engine')
SOURCES = (
    'studio', 'bin/agent-ee', 'deployment/agent-ee.desktop', 'src/agent_ee', 'crates/placement-engine',
    'crates/kicad-route', 'scripts/build_placement_engine.py', 'pyproject.toml',
    'LICENSE', 'docs/studio.md', 'docs/file-origins.json', 'docs/third-party-origins.md',
    'docs/design-compile.md', 'fixtures/design-examples', 'references/package-map',
    'fixtures/fab-export/jlc-bom-template.csv', 'fixtures/fab-export/jlc-cpl-template.csv',
    'fixtures/fab-export/jlc-templates.json',
)


def git(*args):
    return subprocess.check_output(['git', '--no-optional-locks', *args], cwd=ROOT, text=True).strip()


def release_files():
    # Leave the synthetic boards and the KiCad utilities used only in their
    # tests with the source checkout. The runtime bridge lives under tools/.
    names = git('ls-files', '-z', '--', *SOURCES, ':(exclude)crates/kicad-route/fixtures/',
                ':(exclude)crates/kicad-route/src/').strip('\0').split('\0')
    inv = json.loads((ROOT / 'docs/file-origins.json').read_bytes())
    assigned, _ = check_origins.classify(inv, names)
    for name in names:
        if name not in assigned or check_origins.status(inv, inv['rules'][assigned[name]]['origins']) not in (
                check_origins.CONFIRMED, check_origins.UPSTREAM_CONFIRMED):
            raise ValueError(f'No publication license recorded for {name}')
    for source in SOURCES:
        if not any(name == source or name.startswith(source + '/') for name in names):
            raise ValueError(f'Missing runtime source {source}')
    return [Path(name) for name in names] + [PLANNER, placement.receipt_path(PLANNER), ROUTER]


def dependency_notices():
    """Use metadata from the actual locked builds, including each available notice."""
    packages = {}
    for crate in (ROOT / placement.CRATE, build_native.CRATE):
        command = ['cargo', 'metadata', '--frozen', '--format-version=1', '--filter-platform',
                   placement.TARGET, '--manifest-path', str(crate / 'Cargo.toml')]
        for package in json.loads(subprocess.check_output(command, cwd=ROOT))['packages']:
            if package['source']:
                packages[package['id']] = package
    output = []
    for key in sorted(packages):
        package = packages[key]
        directory = Path(package['manifest_path']).parent
        files = sorted(p for p in directory.iterdir() if p.is_file() and p.name.upper().startswith(
            ('LICENSE', 'LICENCE', 'COPYING', 'NOTICE', 'COPYRIGHT')))
        if not files:
            raise ValueError(f'Missing upstream notice for {key}')
        title = f"{package['name']} {package['version']} ({package['license']})"
        output.extend([title, '-' * len(title), package.get('repository') or ''])
        for path in files:
            output.extend([path.name, path.read_text(encoding='utf-8').strip(), ''])
    return '\n'.join(output).encode('utf-8')


def guide_links(data, source, destination, files, revision):
    """Keep included guides offline and link omitted material to this source revision."""
    def relocate(match):
        href = match[0]
        link = urlsplit(href)
        if link.scheme or link.netloc or not link.path:
            return href
        target = Path(os.path.normpath(source.parent / unquote(link.path)))
        if target.is_absolute() or '..' in target.parts or not (ROOT / target).exists():
            raise ValueError(f'Missing documentation target {href} in {source}')
        if target in files or any(target in path.parents for path in files):
            path = quote(os.path.relpath(target, destination.parent))
        else:
            kind = 'tree' if (ROOT / target).is_dir() else 'blob'
            path = f'https://github.com/halbritt/agent-ee/{kind}/{revision}/{quote(str(target))}'
        return urlunsplit(('', '', path, link.query, link.fragment))

    return re.sub(r'(?<=\]\()[^()\s]+(?=\))', relocate, data.decode()).encode()


def write_archive(target, prefix, epoch, files, extra, *, revision=None):
    """Only regular files with normalized timestamps, modes and ownership."""
    with target.open('wb') as stream, gzip.GzipFile(fileobj=stream, filename='', mode='wb', mtime=epoch) as gz:
        with tarfile.open(fileobj=gz, mode='w|') as archive:
            def add(name, data, mode):
                info = tarfile.TarInfo(f'{prefix}/{name}')
                info.size, info.mtime, info.mode = len(data), epoch, mode
                archive.addfile(info, io.BytesIO(data))
            for rel in sorted(files):
                path = ROOT / rel
                if not path.is_file() or path.is_symlink() or path.resolve() != path:
                    raise ValueError(f'Expected a regular file at {rel}')
                data = path.read_bytes()
                if revision and rel.suffix == '.md' and rel.parent in (Path('docs'), Path('crates/placement-engine')):
                    if rel == Path('docs/studio.md'):
                        add('README.md', guide_links(data, rel, Path('README.md'), files, revision), 0o644)
                    data = guide_links(data, rel, rel, files, revision)
                if rel in (PLANNER, ROUTER):
                    for directory in (ROOT, Path.home()):
                        if directory.parent != directory and os.fsencode(directory) + b'/' in data:
                            raise ValueError(f'Rebuild {rel.name} to remove local build paths before packaging.')
                add(rel, data, 0o755 if path.stat().st_mode & 0o111 else 0o644)
            for name, data in sorted(extra.items()):
                add(name, data, 0o644)


def debian_tree(staging, archive, prefix):
    """Use exactly the same distribution as the tarball. Install only under /usr."""
    usr = staging / 'usr'
    app = usr / 'lib/agent-ee'
    icon = usr / 'share/icons/hicolor/scalable/apps'
    docs = usr / 'share/doc/agent-ee'
    for folder in (usr / 'lib', usr / 'bin', usr / 'share/applications', icon, docs, staging / 'DEBIAN'):
        folder.mkdir(parents=True)
    with tarfile.open(archive) as files:
        files.extractall(usr / 'lib', filter='data')
    (usr / 'lib' / prefix).rename(app)
    (usr / 'bin/agent-ee').symlink_to('../lib/agent-ee/bin/agent-ee')
    shutil.copyfile(app / 'deployment/agent-ee.desktop', usr / 'share/applications/agent-ee.desktop')
    shutil.copyfile(app / 'src/agent_ee/studio_assets/agent-ee.svg', icon / 'agent-ee.svg')
    placer = (app / 'crates/placement-engine/src/job.rs').read_text()
    start = placer.index('//! Copyright')
    krt = placer[start:placer.index('//! SOFTWARE.', start) + len('//! SOFTWARE.')].replace('//!', '').strip()
    terms = [(app / path).read_text() for path in ('LICENSE', 'crates/kicad-route/LICENSE',
             'src/agent_ee/viewer_assets/vendor/LICENSE', 'RUST-NOTICES.txt')]
    (docs / 'copyright').write_text('\n\n'.join(terms + [krt]) + '\n')
    return app


def make_deb(tmp, archive, prefix, epoch):
    stage = tmp / 'stage'
    app = debian_tree(stage, archive, prefix)
    version = re.sub(r'(a|b|rc)(\d+)$', r'~\1\2', __version__)
    (tmp / 'debian').mkdir()
    (tmp / 'debian/control').write_text('Source: agent-ee\n\nPackage: agent-ee\nArchitecture: amd64\n')
    deps = subprocess.check_output(['dpkg-shlibdeps', '-O', str(app / PLANNER), str(app / ROUTER)],
                                   cwd=tmp, text=True)
    native = next((s.removeprefix('shlibs:Depends=') for s in deps.splitlines() if s.startswith('shlibs:Depends=')), '')
    if not native:
        raise ValueError('Could not identify shared libraries for the native engines')
    size = sum((file.stat().st_size + 1023) // 1024 if file.is_file() else 1 for file in stage.rglob('*'))
    dependencies = ', '.join([native, 'python3 (>= 3.12)', 'kicad (>= 10)', 'kicad (<< 11)',
                              'kicad-symbols (>= 10)', 'kicad-footprints (>= 10)', 'kicad-packages3d (>= 10)',
                              'ngspice', 'bubblewrap', 'poppler-utils', 'python3-numpy', 'python3-scipy', 'python3-pil'])
    (stage / 'DEBIAN/control').write_text(
        f'Package: agent-ee\nVersion: {version}\nArchitecture: amd64\nSection: electronics\nPriority: optional\n'
        f'Maintainer: agent-ee maintainers <halbritt@users.noreply.github.com>\nInstalled-Size: {size}\n'
        f'Depends: {dependencies}\nHomepage: https://github.com/halbritt/agent-ee\n'
        'Description: Local board design studio for KiCad\n'
        ' Create schematics, place and route boards, inspect the results and export fabrication files.\n')
    for path in (stage, *stage.rglob('*')):
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode & 0o111 else 0o644)
    deb = tmp / f'agent-ee-{__version__}-amd64.deb'
    subprocess.run(['dpkg-deb', '--build', '--threads-max=1', '--root-owner-group', '-Zgzip', str(stage), str(deb)],
                   env={**os.environ, 'SOURCE_DATE_EPOCH': str(epoch)}, check=True)
    return deb


def package(out, cache, *, deb=False):
    if git('status', '--porcelain'):
        raise ValueError('Commit the release files before packaging.')
    head = git('rev-parse', 'HEAD')
    epoch = int(git('log', '-1', '--format=%ct'))
    if tomllib.loads((ROOT / 'pyproject.toml').read_text())['project']['version'] != __version__:
        raise ValueError('CLI and project versions differ.')
    info = placement.verify(ROOT, ROOT / PLANNER)
    # Refresh incrementally from the bundled crate. Never use a sibling or PATH engine.
    build_native.build_router(cache / 'router', offline=True)
    tools = placement.toolchain(placement.environment(ROOT))
    release = dict(version=__version__, commit=head, target=placement.TARGET,
                   kicad_route=build_native.router_revision(), router_build=tools,
                   placement_build=info['toolchain'], engines={p.name: placement.sha(ROOT / p) for p in (PLANNER, ROUTER)})
    extra = {
        'RELEASE.json': (json.dumps(release, indent=2, sort_keys=True) + '\n').encode(),
        'RUST-NOTICES.txt': dependency_notices(),
    }
    prefix = f'agent-ee-{__version__}-linux-x86_64'
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        artifact = Path(tmp) / f'{prefix}.tar.gz'
        write_archive(artifact, prefix, epoch, release_files(), extra, revision=head)
        artifacts = [artifact]
        if deb:
            artifacts.append(make_deb(Path(tmp), artifact, prefix, epoch))
        if git('status', '--porcelain') or git('rev-parse', 'HEAD') != head:
            raise ValueError('Checkout changed during packaging.')
        checksum = ''.join(f'{placement.sha(item)}  {item.name}\n' for item in artifacts)
        for item in artifacts:
            item.replace(out / item.name)
        placement.atomic_write(out / 'SHA256SUMS', checksum.encode(), 0o644)
    print(checksum, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'build/release')
    parser.add_argument('--deb', action='store_true', help='also build an amd64 desktop package with dpkg-dev')
    parser.add_argument('--target-dir', type=Path, default=build_native.default_cache(),
                        help='same cache root used for scripts/build_native.py')
    args = parser.parse_args()
    try:
        package(args.out.resolve(), args.target_dir.resolve(), deb=args.deb)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'Packaging failed: {exc}')
