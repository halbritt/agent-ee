"""Test-only native prerequisites; check results and assertions are never caught."""
import functools
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from agent_ee.executor import sandbox_argv


# Native placement/review fixtures need no incidental ray tracing. Imaging tests
# temporarily force 0; preserve explicit values so invalid flags still fail.
os.environ.setdefault('AGENT_EE_SKIP_VISUALS', '1')


def enable_visuals_for_module():
    """Keep visual evidence tests imaging-on, then restore the caller's flag."""
    from unittest.mock import patch
    unittest.enterModuleContext(patch.dict(os.environ, {'AGENT_EE_SKIP_VISUALS': '0'}))


def native_board_render_test(test):
    """Mark a regression that launches KiCad's native 3D board renderer."""
    test._agent_ee_native_board_render = True
    return test


def is_container_environment():
    """Positive evidence that execution is confined inside the container image."""
    if os.environ.get('AE_CONTAINER') == '1' or os.environ.get('AE_CI_CONTAINER') == '1':
        return True
    for path in (
        '/etc/ae-ci-container',
        '/.dockerenv',
        '/usr/local/share/agent-ee/image-context.json',
        '/opt/kicad.install.json',
    ):
        if Path(path).exists():
            return True
    return False


@functools.lru_cache(maxsize=None)
def prerequisite_problem(native=False, tools=()):
    if shutil.which('bwrap') is None:
        return 'bwrap not found on PATH'
    with tempfile.TemporaryDirectory(prefix='agent-ee-prerequisites-') as tmp:
        root = Path(tmp)
        (root / 'inputs').mkdir()
        (root / 'work').mkdir()
        command = sandbox_argv(root / 'inputs', root / 'work', ['/usr/bin/true'])
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        if result.returncode:
            diagnostic = result.stderr.strip()
            if result.returncode == 1 and diagnostic in (
                'bwrap: Creating new namespace failed: Operation not permitted',
                'bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted',
                'bwrap: No permissions to create new namespace, likely because the kernel '
                'does not allow non-privileged user namespaces. See '
                '<https://deb.li/bubblewrap> or <file:///usr/share/doc/bubblewrap/README.Debian.gz>.',
            ):
                return 'Bubblewrap/user namespaces unavailable: ' + diagnostic
            raise AssertionError(f'Bubblewrap prerequisite probe failed ({result.returncode}): '
                                 + diagnostic)
        if native or tools:
            # The sandbox has a fixed PATH, independent of the launching shell.
            for tool in (('kicad-cli', 'ngspice') + tools if native else tools):
                result = subprocess.run(sandbox_argv(root / 'inputs', root / 'work',
                    ['/bin/sh', '-c', f'command -v {tool} >/dev/null; status=$?; '
                     'if [ "$status" -eq 1 ] || [ "$status" -eq 127 ]; then exit 42; fi; exit "$status"']),
                    capture_output=True, text=True, timeout=15)
                if result.returncode == 42 and not result.stderr:
                    return f'{tool} not found in native sandbox'
                if result.returncode:
                    raise AssertionError(f'{tool} prerequisite probe failed ({result.returncode}): '
                                         + result.stderr)
        if native:
            result = subprocess.run(sandbox_argv(root / 'inputs', root / 'work',
                ['/usr/bin/python3', '-c', 'import importlib.util; '
                 'raise SystemExit(0 if importlib.util.find_spec("pcbnew") else 42)']),
                capture_output=True, text=True, timeout=15)
            if result.returncode == 42:
                return 'pcbnew not installed for sandbox /usr/bin/python3'
            if result.returncode:
                raise AssertionError('pcbnew prerequisite probe failed: ' + result.stderr)
            from agent_ee.kicad_install import line_release, read_install_record
            installed = read_install_record()
            result = subprocess.run(sandbox_argv(root / 'inputs', root / 'work', ['kicad-cli', 'version']),
                                    capture_output=True, text=True, timeout=15)
            if result.returncode:
                raise AssertionError(f'kicad-cli version prerequisite probe failed ({result.returncode}): '
                                     + result.stderr.strip())
            version = result.stdout.strip()
            if line_release(version) is None:
                return f'kicad-cli reports non-10.x KiCad release: {version!r}'
            if installed is not None and installed['record']['version'] != version:
                raise AssertionError(f"kicad-cli version {version!r} disagrees with install record "
                                     f"{installed['record']['version']!r}")
            result = subprocess.run(sandbox_argv(root / 'inputs', root / 'work',
                ['/usr/bin/python3', '-c', 'import pcbnew; print(pcbnew.GetBuildVersion())']),
                capture_output=True, text=True, timeout=15)
            if result.returncode:
                raise AssertionError('pcbnew import prerequisite probe failed: ' + result.stderr.strip())
            build = result.stdout.strip()
            if build != version and not build.startswith(version + '-'):
                return f'pcbnew build version {build!r} does not match kicad-cli release {version!r}'
            scope = Path(__file__).resolve().parents[1] / 'fixtures/rc/control.scope.json'
            for item in json.loads(scope.read_text())['inputs']:
                source = Path(item['path'])
                if source.is_absolute():
                    for pattern in item.get('include', []):
                        if not any(source.glob(pattern)):
                            return f'KiCad fixture library missing: {source / pattern}'
    return None


@functools.lru_cache(maxsize=None)
def recorded_kicad_version():
    """The KiCad release this toolchain records: the image install record's version.

    Native tests compare the release a report, binding or save names with it, never
    with a fixed version (docs/container.md "KiCad"). A host install has no record; the
    sandboxed kicad-cli's own report is used instead. Call after require_toolchain."""
    from agent_ee.kicad_install import line_release, read_install_record
    installed = read_install_record()
    if installed is not None:
        return installed['record']['version']
    with tempfile.TemporaryDirectory(prefix='agent-ee-kicad-version-') as tmp:
        root = Path(tmp)
        (root / 'inputs').mkdir()
        (root / 'work').mkdir()
        result = subprocess.run(sandbox_argv(root / 'inputs', root / 'work', ['kicad-cli', 'version']),
                                capture_output=True, text=True, timeout=30)
    version = result.stdout.strip()
    if result.returncode or line_release(version) is None:
        raise AssertionError(f'kicad-cli reports no release of the KiCad 10.x line: {version!r} {result.stderr}')
    return version


def require_toolchain(*, native=False, tools=()):
    problem = prerequisite_problem(native, tuple(tools))
    if problem:
        reason = 'toolchain prerequisite: ' + problem
        if os.environ.get('AGENT_EE_REQUIRE_TOOLCHAIN') == '1':
            raise AssertionError('AGENT_EE_REQUIRE_TOOLCHAIN=1: ' + reason)
        raise unittest.SkipTest(reason)


# Named partitions of required inputs that this repository does not carry.
# Under AGENT_EE_REQUIRE_TOOLCHAIN=1 an absent one always fails the test; the
# strict runner names those failures, and no setting turns them into a pass.
REQUIRED_INPUTS = ('fome-mc-store', 'pcbschemagen-verifier')
MISSING_INPUT = 'AGENT_EE_REQUIRE_TOOLCHAIN=1: required input {gap} missing: '


def unavailable(gap, reason):
    """An absent required input of the named partition: a skip, or a failure
    under AGENT_EE_REQUIRE_TOOLCHAIN=1 whose message names the partition so the
    strict runner reports it as not executed (docs/container.md). Never a pass."""
    if gap not in REQUIRED_INPUTS:
        raise ValueError(f'unknown required-input partition: {gap}')
    if os.environ.get('AGENT_EE_REQUIRE_TOOLCHAIN') != '1':
        raise unittest.SkipTest(reason)
    raise AssertionError(MISSING_INPUT.format(gap=gap) + reason)


def require_pcbschemagen():
    """External verifier integrations require a clean verifier checkout (any commit, recorded)."""
    from agent_ee.pcbschemagen_gate1 import (
        DEFAULT_PCBSCHEMAGEN_ROOT, PCBSchemaGenUnavailable, check_pcbschemagen_checkout)
    try:
        return check_pcbschemagen_checkout(DEFAULT_PCBSCHEMAGEN_ROOT)
    except PCBSchemaGenUnavailable as exc:
        unavailable('pcbschemagen-verifier', str(exc))


def fome_mc_store(repository, *revisions):
    """The local fome-mc Git object store holding every pinned revision (HEAD if none).

    fome-mc design material is read from the owner's store, never committed or
    fetched here; an absent store or revision is the fome-mc-store gap."""
    repository = Path(repository)
    missing = [rev for rev in revisions or ('HEAD',) if not repository.is_dir() or subprocess.run(
        ['git', '-C', str(repository), 'cat-file', '-e', rev + '^{commit}'], capture_output=True).returncode]
    if missing:
        unavailable('fome-mc-store', f'fome-mc object store with {", ".join(r[:12] for r in missing)} '
                                     f'not available at {repository}')
    return repository


# The fome-mc commit project CI checks out (.github/workflows/ci.yml FOME_MC_COMMIT,
# kept equal by tests/test_strict_suite.py). A test that reads the store as a
# checkout reads it at this commit, never at whatever the store's HEAD is.
FOME_MC_COMMIT = '1289f3149d2bcaa83a3b490a0bfbd11ed8a17589'


def fome_mc_checkout(repository, destination, commit=FOME_MC_COMMIT):
    """A scratch clone at destination whose detached HEAD is the pinned commit.

    It shares the store's objects and has no working tree; the store itself is
    only read. An absent store or commit is the fome-mc-store gap."""
    fome_mc_store(repository, commit)
    def git(*args):
        return subprocess.run(['git', *args], capture_output=True, text=True, check=True).stdout.strip()
    full = git('-C', str(repository), 'rev-parse', '--verify', commit + '^{commit}')
    git('clone', '--quiet', '--shared', '--no-checkout', str(repository), str(destination))
    git('-C', str(destination), 'update-ref', '--no-deref', 'HEAD', full)
    return Path(destination)


def toolchain_test(test):
    @functools.wraps(test)
    def gated(*args, **kwargs):
        require_toolchain()
        return test(*args, **kwargs)
    return gated


def require_kicad_route():
    """The configured kicad-route checkout, qualified for route-native or legacy.

    An unset AGENT_EE_KICAD_ROUTE_CHECKOUT is an absent optional tool: a skip,
    or a failure under AGENT_EE_REQUIRE_TOOLCHAIN=1."""
    from agent_ee import routing_adapter
    configured = os.environ.get('AGENT_EE_KICAD_ROUTE_CHECKOUT')
    if not configured:
        reason = 'toolchain prerequisite: AGENT_EE_KICAD_ROUTE_CHECKOUT is unset (no pinned kicad-route checkout)'
        if os.environ.get('AGENT_EE_REQUIRE_TOOLCHAIN') == '1':
            raise AssertionError('AGENT_EE_REQUIRE_TOOLCHAIN=1: ' + reason)
        raise unittest.SkipTest(reason)
    checkout = routing_adapter.resolve_kicad_route_checkout(configured)
    check = routing_adapter.preflight(checkout)
    if check['problems']:
        raise AssertionError(f'kicad-route checkout {checkout} does not qualify: '
                             + '; '.join(check['problems']))
    if routing_adapter.is_rust_capable_checkout(check['checkout']):
        engine = routing_adapter.resolve_kicad_route_engine(check['checkout'])
        bridge = routing_adapter.resolve_native_bridge(check['checkout'])
        if engine is None or not engine.is_file() or bridge is None:
            raise AssertionError(f'kicad-route checkout {checkout} lacks kicad-route-engine or tools/rust_engine_kicad.py')
        manifest_path = Path(check['checkout']) / 'manifest.json'
        if manifest_path.is_file() and not manifest_path.is_symlink():
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as exc:
                raise AssertionError(f'kicad-route checkout {checkout} has unreadable manifest.json: {exc}') from exc
            rust_engine = manifest.get('rust_engine') if isinstance(manifest, dict) else None
            if rust_engine is not None:
                if not isinstance(rust_engine, dict):
                    raise AssertionError(f'kicad-route checkout {checkout} manifest.json rust_engine must be an object')
                threads_default = rust_engine.get('threads_default')
                if 'threads_default' in rust_engine and (type(threads_default) is not int or threads_default < 1):
                    raise AssertionError(
                        f'kicad-route checkout {checkout} manifest.json rust_engine.threads_default '
                        f'must be a positive integer: {threads_default!r}'
                    )
                rust_bridge_supported = rust_engine.get('rust_bridge_supported')
                if 'rust_bridge_supported' in rust_engine and not isinstance(rust_bridge_supported, bool):
                    raise AssertionError(
                        f'kicad-route checkout {checkout} manifest.json rust_engine.rust_bridge_supported '
                        f'must be a boolean: {rust_bridge_supported!r}'
                    )
                manifest_sha = rust_engine.get('binary_sha256')
                if manifest_sha is not None and not isinstance(manifest_sha, str):
                    raise AssertionError(
                        f'kicad-route checkout {checkout} manifest.json rust_engine.binary_sha256 '
                        f'must be a string: {manifest_sha!r}'
                    )
                engine_in_checkout = Path(engine).resolve().is_relative_to(Path(check['checkout']).resolve())
                if engine_in_checkout and manifest_sha is not None and check.get('engine_sha256') != manifest_sha:
                    raise AssertionError(
                        f'kicad-route checkout {checkout} kicad-route-engine sha256 '
                        f'({check.get("engine_sha256")}) differs from manifest.json '
                        f'rust_engine.binary_sha256 ({manifest_sha})'
                    )
        probe = subprocess.run([str(engine), 'route-native', '--help'], capture_output=True, text=True, timeout=30)
        if probe.returncode != 0:
            raise AssertionError(f'kicad-route-engine route-native --help failed: {probe.stderr.strip()[-2000:]}')
        return Path(check['checkout'])
    from agent_ee import kicad_route_attempt
    state = Path(check['state'])
    # Legacy fallback (non-Rust checkout): qualify .venv-krt and KRT runtime imports.
    generation, _ = kicad_route_attempt.state_generation(state)
    venv, router = ((state / generation / 'venv', state / generation / 'router') if generation else
                    (state / '.venv-krt', Path(check['checkout']) / 'src/kicad_route/router'))
    result = subprocess.run([str(venv / 'bin/python'), '-I', '-B', '-c',
                             'import sys; sys.path.insert(0, "rust_router"); import grid_router, numpy; '
                             'from scipy.optimize import linear_sum_assignment; '
                             'from shapely.geometry import Polygon'],
                            cwd=router, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise AssertionError(f'kicad-route checkout {checkout}: KRT runtime import failed: '
                             + result.stderr.strip()[-2000:])
    return Path(check['checkout'])
