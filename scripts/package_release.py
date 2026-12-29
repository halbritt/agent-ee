#!/usr/bin/python3
"""Pack the checked source-layout Linux runtime with both native engines and notices."""
import argparse
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import tomllib

import build_native
import build_placement_engine as placement
import check_origins
from agent_ee import __version__

ROOT = build_native.ROOT
PLANNER = Path('build/placement-engine/agent-ee-placement')
ROUTER = Path('crates/kicad-route/rust-engine/target/release/kicad-route-engine')
SOURCES = (
    'studio', 'bin/agent-ee', 'src/agent_ee', 'crates/placement-engine',
    'crates/kicad-route', 'scripts/build_placement_engine.py', 'pyproject.toml',
    'LICENSE', 'docs/studio.md', 'docs/file-origins.json', 'docs/third-party-origins.md',
    'docs/design-compile.md', 'fixtures/design-examples',
    'fixtures/fab-export/jlc-bom-template.csv', 'fixtures/fab-export/jlc-cpl-template.csv',
    'fixtures/fab-export/jlc-templates.json',
)


def git(*args):
    return subprocess.check_output(['git', '--no-optional-locks', *args], cwd=ROOT, text=True).strip()


def release_files():
    names = git('ls-files', '-z', '--', *SOURCES).strip('\0').split('\0')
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


def write_archive(target, prefix, epoch, files, extra):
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
                add(rel, path.read_bytes(), 0o755 if path.stat().st_mode & 0o111 else 0o644)
            for name, data in sorted(extra.items()):
                add(name, data, 0o644)


def package(out, cache):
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
        'README.md': (ROOT / 'docs/studio.md').read_bytes(),
        'RUST-NOTICES.txt': dependency_notices(),
    }
    prefix = f'agent-ee-{__version__}-linux-x86_64'
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        artifact = Path(tmp) / f'{prefix}.tar.gz'
        write_archive(artifact, prefix, epoch, release_files(), extra)
        if git('status', '--porcelain') or git('rev-parse', 'HEAD') != head:
            raise ValueError('Checkout changed during packaging.')
        checksum = f'{placement.sha(artifact)}  {artifact.name}\n'
        artifact.replace(out / artifact.name)
        placement.atomic_write(out / 'SHA256SUMS', checksum.encode(), 0o644)
    print(checksum, end='')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'build/release')
    parser.add_argument('--target-dir', type=Path, default=build_native.default_cache(),
                        help='same cache root used for scripts/build_native.py')
    args = parser.parse_args()
    try:
        package(args.out.resolve(), args.target_dir.resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'Packaging failed: {exc}')
