#!/usr/bin/python3
"""Import the native router at one committed revision. Never write to the donor."""
import argparse
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'crates/kicad-route'
sys.path.insert(0, str(ROOT / 'src'))
from agent_ee.kicad_route_attempt import canonical_identity, code_files  # noqa: E402

PATHS = (
    'LICENSE', 'tools/rust_engine_kicad.py', 'rust-engine/Cargo.toml', 'rust-engine/Cargo.lock',
    'rust-engine/build.rs', 'rust-engine/src', 'rust-engine/tests', 'rust-engine/examples',
    'rust-engine/.gitignore',
    # These synthetic inputs exercise the public placement jobs and the native
    # format parity test. Keep their rule files, local libraries and notices.
    'fixtures/ac_matching', 'fixtures/bus_routing', 'fixtures/delay_matching',
    'fixtures/group_matching', 'fixtures/inter_pair_matching', 'fixtures/pair_impedance',
    'fixtures/pair_stripline', 'fixtures/route_demo/route_demo.kicad_pcb',
    'fixtures/route_demo/route_demo.kicad_pro', 'fixtures/route_demo/route_demo.kicad_dru',
    # KiCad test utilities. The length-group and pour tests call these scripts
    # directly to rename nets and independently measure the saved copper.
    'src/kicad_route/kicad/rename_nets.py', 'src/kicad_route/kicad/pour.py',
    'src/kicad_route/kicad/facts.py',
)


def export(source, ref, out):
    git = ['git', '--no-optional-locks', '-C', str(source)]
    revision = subprocess.check_output(
        [*git, 'rev-parse', '--verify', '--end-of-options', ref + '^{commit}'], text=True).strip()
    with tempfile.TemporaryFile() as archive:
        subprocess.run([*git, 'archive', revision, '--', *PATHS], stdout=archive, check=True)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as tree:
            if any(not (p.isfile() or p.isdir()) for p in tree):
                raise ValueError('router export must contain only files and directories')
            tree.extractall(out, filter='data')
    (out / 'UPSTREAM').touch()
    files, errors = code_files(out)
    if errors:
        raise ValueError(', '.join(errors))
    (out / 'UPSTREAM').write_text(f'{revision} {canonical_identity(files)}\n')
    return revision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='local kicad-route Git repository')
    parser.add_argument('--ref', default='HEAD', help='revision to merge (default HEAD)')
    args = parser.parse_args()
    if subprocess.check_output(['git', '-C', str(ROOT), 'status', '--porcelain', '--', str(DEST)]):
        sys.exit(f'Please save local router changes before replacing {DEST}.')
    with tempfile.TemporaryDirectory(dir=DEST.parent) as tmp:
        staged = Path(tmp) / 'new'
        revision = export(args.source.resolve(), args.ref, staged)
        # Changing sources invalidates the previous build in the ignored target directory.
        backup = Path(tmp) / 'old'
        if DEST.exists():
            DEST.rename(backup)
        try:
            staged.rename(DEST)
        except OSError:
            if backup.exists():
                backup.rename(DEST)
            raise
    print(f'Imported kicad-route {revision}. Review the diff, then run scripts/build_native.py.')


if __name__ == '__main__':
    main()
