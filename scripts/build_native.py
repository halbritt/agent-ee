#!/usr/bin/python3
"""Build both native engines beside this checkout, without an external router or root access."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys

import build_placement_engine as placement

ROOT = Path(__file__).resolve().parents[1]
ROUTER = ROOT / 'crates/kicad-route'
CRATE = ROUTER / 'rust-engine'
ENGINE = 'kicad-route-engine'
sys.path.insert(0, str(ROOT / 'src'))
from agent_ee import kicad_route_attempt as router  # noqa: E402


def router_revision():
    record, problems = router.checkout_record(ROUTER)
    if problems:
        raise ValueError(', '.join(problems))
    return record['commit']


def router_environment():
    env = placement.environment(ROOT)
    # Cargo includes the workspace wrapper's name in crate metadata. Keep
    # machine-specific directory names out of it, even on a clean rebuild.
    env['PATH'] = str(ROOT / 'scripts') + os.pathsep + env.get('PATH', os.defpath)
    env['RUSTC_WORKSPACE_WRAPPER'] = 'router-rustc.sh'
    return env


def build_router(cache, offline=False):
    revision = router_revision()
    env = router_environment()
    tools = placement.toolchain(env)
    print(f"Building kicad-route {revision} with {tools['cargo']}", flush=True)

    def cargo(action, *flags):
        subprocess.run(['cargo', action, '--manifest-path', str(CRATE / 'Cargo.toml'),
                        '--target', placement.TARGET, *flags], cwd=ROOT, env=env, check=True)

    if not offline:
        cargo('fetch', '--locked')
    flags = ['--release', '--frozen', '--jobs', '1', '--target-dir', str(cache)]
    cargo('build', *flags)
    if router_revision() != revision:
        raise ValueError('kicad-route changed during compilation')
    binary = cache / placement.TARGET / 'release' / ENGINE
    output = CRATE / 'target' / 'release' / ENGINE
    placement.atomic_write(output, binary.read_bytes(), 0o755)
    print(f'Installed {output} (SHA-256 {placement.sha(output)})', flush=True)


def default_cache():
    key = hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:12]
    return Path.home() / '.cache/agent-ee' / key


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='use only the existing Cargo cache')
    parser.add_argument('--target-dir', type=Path, help='Cargo cache for this checkout')
    args = parser.parse_args()
    cache = (args.target_dir or default_cache()).resolve()
    build_router(cache / 'router', args.offline)
    if not args.offline:
        placement.fetch(ROOT)
    placement.build(ROOT, ROOT / 'build/placement-engine/agent-ee-placement', cache / 'placement')
    print('Ready. Run ./bin/agent-ee studio')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'Native build failed: {exc}')
