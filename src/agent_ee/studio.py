"""Local design workspace for the browser and the headless starter command."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import tempfile
import threading
import time
from uuid import uuid4
import webbrowser

from . import __version__, harnesses, native_run, studio_job
from .storage import read_json, write_json

JOB_ID = re.compile('[0-9a-f]{32}')
ACTIVE = ('queued', 'running', 'cancelling')
SUMMARY = ('id', 'name', 'state', 'created', 'mode')


class Busy(ValueError):
    """A second build must wait until the current one stops."""


def configure_parser(sub):
    ui = sub.add_parser('studio', help='open the local KiCad design studio in a browser')
    ui.add_argument('--version', action='version', version=f'agent-ee Studio {__version__}')
    ui.add_argument('--workspace', type=Path, help='directory for builds (default: user data directory)')
    ui.add_argument('--open', type=Path, metavar='RUN', action='append',
                    help='inspect a Studio or starter output folder. Repeat to add more runs to Builds.')
    ui.add_argument('--port', type=int, default=0, help='loopback port (default: choose a free port)')
    ui.add_argument('--no-browser', action='store_true', help='print a private link without opening a browser')
    ui.add_argument('--check', action='store_true',
                    help='check the local tools and sandbox, then exit without opening a workspace')
    ui.add_argument('--allow-prose', action='store_true',
                    help='allow sending design briefs to a signed-in Codex subscription')
    ui.add_argument('--author', default=studio_job.DEFAULT_AUTHOR,
                    help='Codex subscription model and effort for briefs, e.g. %(default)s')
    example = sub.add_parser('starter', help='build and render an offline RC filter without opening a browser')
    example.add_argument('--out', required=True, type=Path, help='new directory for the design, build and downloads')
    from .studio_intent import starter
    for field in starter()['fields']:
        choices = [option['value'] for option in field.get('options', [])]
        example.add_argument('--' + field['id'].replace('_', '-'), type=type(field['default']),
                             choices=choices or None, default=field['default'],
                             help=f"{field['label']} in {field['unit']} (default: %(default)s)")


def prose_unavailable(author):
    """Check local availability without using the subscription or opening credentials."""
    if author is None:
        root = Path(__file__).resolve().parents[2]
        command = ('/usr/bin/agent-ee studio' if root == Path('/usr/lib/agent-ee')
                   else './studio' if (root / 'studio').is_file() else 'agent-ee studio')
        return ('Save your brief first. After active builds finish, press Ctrl+C in the Studio terminal. '
                f'Sign in with Codex, run {command} --allow-prose, then choose Describe → Open text file.')
    definition = studio_job.design_generate.author_definition(author)
    if definition['harness'] != 'codex':
        raise ValueError('Studio supports codex:MODEL:EFFORT with a signed-in subscription.')
    binary = harnesses.executable_for('codex')
    if not binary or not os.access(binary, os.X_OK) or not Path(binary).is_file():
        return 'Install the native Codex CLI to generate from a brief.'
    with open(binary, 'rb') as program:
        host = Path(binary).resolve().with_name('codex-code-mode-host')
        if program.read(4) != b'\x7fELF' or not host.is_file() or not os.access(host, os.X_OK):
            return 'Set AGENT_EE_CODEX_BINARY to the native Codex executable beside codex-code-mode-host.'
    if not (harnesses.codex_auth_home() / 'auth.json').is_file():
        return 'Use codex login with a ChatGPT subscription before starting a brief.'
    return ''


def _sandbox_tools():
    """Run imports and resolve programs in the same environment as the board tools."""
    probe = '''
import importlib, json, shutil
tools = {name: shutil.which(name) for name in ('ngspice', 'kicad-cli', 'pdftoppm')}
tools['router_cli'] = shutil.which('kicad-cli', path='/usr/bin:/bin')
for module in ('numpy', 'scipy', 'pcbnew'):
    try:
        lib = importlib.import_module(module)
        if module == 'scipy':
            from scipy.optimize import milp
        tools[module] = lib.GetBuildVersion() if module == 'pcbnew' else lib.__version__
    except Exception as exc:
        tools[module + '_error'] = str(exc)
print(json.dumps(tools))
'''
    with tempfile.TemporaryDirectory(prefix='studio-probe-') as tmp:
        folder = Path(tmp)
        (folder / 'empty').mkdir()
        test = native_run.run(native_run.Intent('studio_probe', ['/usr/bin/python3', '-I', '-B', '-c', probe],
                                               timeout=30), inputs=folder / 'empty', work=folder / 'work')
        if test.get('exit_code') != 0 or test['execution'] != 'ok':
            lines = test.stderr.decode(errors='replace').strip().splitlines()
            raise ValueError(lines[-1][:250] if lines else test['execution'])
        return json.loads(test.stdout)


def _open_browser(url):
    try:
        if webbrowser.open(url):
            return
    except (OSError, webbrowser.Error):
        pass
    print('Open the link above in a browser.', file=sys.stderr)


def toolchain(*, full_revision=False):
    """Use the same native version, integrity and router probes as doctor."""
    from .cli import tool_report
    from .kicad_route_attempt import resolve_kicad_route_checkout

    checks = tool_report(True, resolve_kicad_route_checkout())['prerequisites']
    rows = []
    missing = []
    try:
        sandbox, sandbox_error = _sandbox_tools(), ''
    except (ValueError, OSError) as exc:
        sandbox, sandbox_error = {}, str(exc)

    def add(name, ok, version, help_text, *, required=True):
        if not ok and required:
            missing.append(name)
        rows.append(dict(name=name, version=version, ok=bool(ok), required=required,
                         detail='' if ok else help_text))

    hints = {
        'kicad-cli': 'Install KiCad 10 with kicad-cli.',
        'pcbnew': 'Use the system Python with KiCad 10 bindings.',
        'ngspice': 'Install ngspice to simulate the filter.',
        'bwrap': 'Install Bubblewrap and enable unprivileged user namespaces.',
        'agent-ee-placement': 'Use a release bundle or run scripts/build_native.py.',
        'kicad-route': 'Use a release bundle or run scripts/build_native.py.',
        'python3': 'Use the system Python 3.12 or newer.',
    }
    for name, hint in hints.items():
        check = checks[name]
        version = check.get('version_output') or ''
        if name == 'kicad-route':
            version = check.get('commit') or ''
            if not full_revision:
                version = version[:12]
        if name == 'ngspice':
            version = next((s.strip('* ') for s in version.splitlines() if 'ngspice-' in s), '').split(' : ')[0]
        ok = check.get('exit_code') == 0 and check.get('sha256') and not check.get('error')
        if name in ('kicad-cli', 'pcbnew'):
            ok = ok and version.startswith('10.')
        if name == 'python3':
            ok = ok and sys.version_info >= (3, 12)
        error = check.get('error') or '; '.join(check.get('problems', []))
        if name == 'bwrap' and not sandbox:
            ok, error = False, sandbox_error
        if name in ('kicad-cli', 'ngspice') and ok and sandbox:
            inside = sandbox.get(name)
            if not inside or Path(inside).resolve() != Path(check['path']).resolve():
                ok, error = False, 'The sandbox must find the same executable as your terminal.'
            elif name == 'kicad-cli':
                router = sandbox.get('router_cli')
                if not router or Path(router).resolve() != Path(inside).resolve():
                    ok = False
                    error = (f'The router finds {router or "no kicad-cli"} on /usr/bin:/bin. '
                             f'The sandbox finds {inside}. Use the same system KiCad for both.')
        if name == 'pcbnew' and sandbox and version != sandbox.get('pcbnew'):
            ok, error = False, sandbox.get('pcbnew_error', 'KiCad Python versions differ inside the sandbox.')
        add(name, ok, version, f'{hint} {error}'.strip())
        if full_revision and name in ('agent-ee-placement', 'kicad-route'):
            rows[-1]['binary_sha256'] = check.get('engine_sha256' if name == 'kicad-route' else 'sha256')
    libraries = Path('/usr/share/kicad')
    for name, package in [('symbols', 'kicad-symbols'), ('footprints', 'kicad-footprints'), ('3dmodels', 'kicad-packages3d')]:
        add(f'KiCad {name}', (libraries / name).is_dir(), '', f'Install {package}.')
    for package in ('numpy', 'scipy'):
        version = sandbox.get(package, '')
        detail = sandbox.get(package + '_error', 'Check the sandbox.' if not sandbox else '')
        add(package, version, version, f'Install python3-{package} for placement. {detail}'.strip())
    add('pdftoppm', sandbox.get('pdftoppm'), '', 'Install poppler-utils for schematic and copper previews.',
        required=False)
    try:
        from PIL import Image
    except ImportError:
        add('Pillow', False, '', 'Install python3-pil for automatic camera framing.', required=False)
    else:
        add('Pillow', True, Image.__version__, '', required=False)
    return rows, missing


class Job:
    """A single bounded worker. Only the API thread requests cancellation."""
    def __init__(self, root, inputs, author):
        self.root = root
        self.inputs = inputs
        self.author = author
        self.cancel = native_run.Cancellation()
        self.saved = False
        self.lock = threading.Lock()
        self.attempt = 1
        self.stage = None
        self.draft_message = None
        self.started = self.next_poll = 0
        self.data = dict(inputs, id=root.name, created=datetime.now(timezone.utc).isoformat(),
                         version=__version__, state='queued', message='Preparing the design…', stages=[])
        self._reset_stages()
        self.thread = threading.Thread(target=self.run, name='agent-ee-builder')

    def _reset_stages(self):
        self.data['stages'] = [dict(id=key, label=label, state='pending')
                               for key, label in studio_job.LABELS.items()]

    def snapshot(self):
        with self.lock:
            data = deepcopy(self.data)
            for stage in data['stages']:
                if stage['state'] == 'running':
                    stage['seconds'] = round(time.monotonic() - self.started, 1)
            if self.cancel.cancelled.is_set() and data['state'] in ACTIVE:
                data.update(state='cancelling', message='Stopping the active tools…')
            return data

    def _advance(self, key, attempt, detail=''):
        message = self.draft_message or studio_job.LABELS[key]
        if detail:
            message += f' · {detail}'
        if self.inputs['mode'] == 'prose':
            message = f'Attempt {attempt} · {message}'
        if attempt == self.attempt and self.stage and self.stage['id'] == key:
            with self.lock:
                self.data['message'] = message
            return
        with self.lock:
            now = time.monotonic()
            if attempt != self.attempt:
                self._reset_stages()
                self.attempt = attempt
            for row in self.data['stages']:
                if row['id'] == key:
                    row['state'] = 'running'
                    self.stage = row
                    self.started = now
                    break
                if row['state'] == 'running':
                    row['seconds'] = round(now - self.started, 1)
                row['state'] = 'complete'
            self.data.update(state='running', message=message)

    def _tick(self, force=False):
        if self.stage['id'] == 'inspect' or not force and time.monotonic() < self.next_poll:
            return
        self.next_poll = time.monotonic() + .5
        attempt, key, detail = studio_job.current_stage(self.root, self.inputs['mode'])
        self._advance(key, attempt, detail)

    def _begin_draft(self, error, brief_only):
        # Advancing normally would mark the failed and skipped stages complete.
        self._tick(force=True)
        with self.lock:
            now = time.monotonic()
            self.stage['seconds'] = round(now - self.started, 1)
            stages = {row['id']: row for row in self.data['stages']}
            failed = self.stage
            if brief_only:
                # The board passed its checks but does not fulfill the brief.
                self.stage['state'] = 'complete'
                failed = stages['requirements']
            failed['state'] = 'failed'
            self.draft_message = f"Draft only · {failed['label']} blocked"
            self.stage = stages['inspect']
            self.stage.update(state='running', label='Draft previews')
            self.started = now
            self.data.update(message=self.draft_message + ' · Preparing previews', error=str(error)[:4000])

    def run(self):
        result = {}
        self._advance('intent', 1)

        def event(data):
            if data.get('stage') == 'draft':
                self._begin_draft(data['error'], data['brief_only'])
            elif data.get('stage') == 'inspect':
                self._tick(force=True)
                self._advance('inspect', self.attempt, data.get('detail'))
            else:
                result.update(data)

        try:
            execution = studio_job.run_worker(self.root, self.inputs, self.author, self.cancel, event, self._tick)
            self._tick(force=True)
            if execution['execution'] != 'ok' or 'output' not in result:
                reason = ('The build timed out.' if execution['execution'] == 'timeout' else
                          f"Build worker stopped ({execution['execution']}). See build.log.")
                if execution.returncode != 1 or not result.get('error'):
                    result.pop('output', None)
                result['error'] = result.get('error') or reason
        except Exception as exc:
            result = dict(error=f'{type(exc).__name__}: {exc}')
        with self.lock:
            self.stage['seconds'] = round(time.monotonic() - self.started, 1)
            if self.cancel.cancelled.is_set():
                self.data.update(state='cancelled', message='Build cancelled. The design inputs are saved.')
                self.stage['state'] = 'cancelled'
            else:
                if self.draft_message or result.get('error'):
                    error = str(result.get('error') or '')
                    if self.draft_message and not error.startswith(self.data['error']):
                        error = (self.data['error'] + '\n' + error).rstrip()
                    exported = self.draft_message and 'output' in result
                    message = (self.draft_message + ' · Files available for review' if exported
                               else f"{self.stage['label']} needs attention.")
                    self.data.update(state='failed', message=message, error=error[:4000])
                    self.stage['state'] = 'complete' if exported else 'failed'
                else:
                    self.data.update(state='complete', message='Project and fabrication files exported. Review the checks before ordering.')
                    self.stage['state'] = 'complete'
                if 'output' in result:
                    self.data['output'] = result['output']
            pending = self.root / studio_job.PENDING_DOWNLOADS
            publishing = False
            try:
                write_json(self.root / 'project.json', self.data)
                if 'output' in self.data:
                    publishing = True
                    pending.rename(self.root / 'downloads')
            except (OSError, ValueError, TypeError) as exc:
                previous = self.data.get('error')
                problem = (f'Could not publish downloads in {self.root}. {exc}' if publishing
                           else f'Could not save project.json in {self.root}. {exc}')
                self.data.update(state='failed', message='Could not save the project.',
                                 error=f'{problem}\n{previous}' if previous else problem)
                self.stage['state'] = 'failed'
                self.data.pop('output', None)
                if publishing:
                    try:
                        write_json(self.root / 'project.json', self.data)
                    except OSError as error:
                        self.data['error'] += f'\nCould not update project.json. {error}'
            else:
                self.saved = True
            finally:
                # In particular, discard the worker's unpublished files on
                # cancellation, a late ZIP error or a failed project save.
                if pending.is_dir():
                    shutil.rmtree(pending, ignore_errors=True)


class Workspace:
    """Retain builds between sessions. Only the current server may start a job here."""
    def __init__(self, directory, author):
        self.root = Path(directory).expanduser().resolve()
        self.author = author
        self.lock = threading.Lock()
        self.current = None
        self.attached = {}
        self.closed = False
        self.health = None
        self.probe_lock = threading.Lock()
        self.checked = 0

    @contextmanager
    def open(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.root, os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Busy('This workspace is open in another Studio. Choose a different --workspace.') from exc
            yield self
        finally:
            with self.lock:
                self.closed = True
                if self.current:
                    self.current.cancel.cancel()
            if self.current:
                self.current.thread.join()
            os.close(fd)

    def attach(self, directory):
        """Open a CLI run in place for this session. Requests never supply host paths."""
        folder = directory.expanduser().resolve(strict=True)
        path = folder / 'project.json'
        if path.is_symlink() or not path.is_file():
            raise ValueError('Choose the output directory of agent-ee starter or a saved Studio build.')
        data = read_json(path)
        if (not isinstance(data, dict) or not all(key in data for key in SUMMARY)
                or data['state'] not in ('complete', 'failed', 'cancelled')):
            raise ValueError('Choose a finished Studio build.')
        if folder.parent == self.root and JOB_ID.fullmatch(folder.name):
            self.get(folder.name)
            return folder.name
        # A local CLI run can have any directory name and may have been moved.
        job_id = uuid4().hex
        self.attached[job_id] = (folder, dict(data, id=job_id))
        return job_id

    def project_dir(self, job_id):
        if not JOB_ID.fullmatch(job_id):
            raise FileNotFoundError
        if job_id in self.attached:
            return self.attached[job_id][0]
        return self.root / job_id

    def get(self, job_id):
        if not JOB_ID.fullmatch(job_id):
            raise FileNotFoundError
        if job_id in self.attached:
            return deepcopy(self.attached[job_id][1])
        with self.lock:
            if self.current and self.current.root.name == job_id:
                return self.current.snapshot()
        root = self.project_dir(job_id)
        path = root / 'project.json'
        if root.is_symlink() or path.is_symlink() or not path.is_file():
            raise FileNotFoundError
        data = read_json(path)
        if data['id'] != job_id:
            raise ValueError('This project has an invalid directory.')
        if data['state'] in ACTIVE:
            data.update(state='failed', message='Interrupted build', error='Studio stopped before this build completed.')
            data.pop('output', None)
        return data

    def recent(self):
        rows = [{key: data[key] for key in SUMMARY} for _, data in self.attached.values()]
        for folder in self.root.iterdir():
            if not JOB_ID.fullmatch(folder.name):
                continue
            try:
                data = self.get(folder.name)
                rows.append({key: data[key] for key in SUMMARY})
            except (ValueError, OSError, KeyError, TypeError):
                continue
        return sorted(rows, key=lambda job: job['created'], reverse=True)

    def config(self, *, probe=True):
        from .studio_intent import starter
        requested = time.monotonic()
        if probe:
            # Coalesce simultaneous requests, but a deliberate refresh should
            # recheck an installation. Browsing and cancellation stay responsive.
            with self.probe_lock:
                if self.checked <= requested:
                    health = toolchain()
                    with self.lock:
                        self.health = health
                        self.checked = time.monotonic()
        with self.lock:
            checking = self.health is None or requested - self.checked > 10
            tools, missing = ([], []) if checking else self.health
        reason = prose_unavailable(self.author)
        return dict(version=__version__, ready=not checking and not missing, checking=checking,
                    tools=tools, prose=not reason,
                    prose_reason=reason, starter=starter(), jobs=self.recent())

    def submit(self, request):
        inputs = studio_job.validate_request(request, prose=self.author is not None)
        if self.health is None:
            self.config()
        with self.lock:
            if self.closed or self.current and self.current.thread.is_alive():
                raise Busy('A build is already running. Wait for it to finish or cancel it in Recent builds.')
            if inputs['mode'] == 'prose' and (reason := prose_unavailable(self.author)):
                raise ValueError(reason)
            if self.health and self.health[1]:
                raise ValueError('Missing tools: ' + ', '.join(self.health[1]))
            folder = self.root / uuid4().hex
            folder.mkdir(mode=0o700)
            job = Job(folder, inputs, self.author)
            write_json(folder / 'project.json', job.snapshot())
            self.current = job
            job.thread.start()
            return job.snapshot()

    def cancel(self, job_id):
        with self.lock:
            if self.current and self.current.root.name == job_id:
                self.current.cancel.cancel()
                return self.current.snapshot()
        return self.get(job_id)


def headless(args):
    from .studio_intent import starter

    template = starter()
    values = {field['id']: getattr(args, field['id']) for field in template['fields']}
    inputs = studio_job.validate_request(dict(name=template['title'], mode='starter', values=values), prose=False)
    out = args.out.expanduser().absolute()
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    job = Job(out, inputs, None)
    print(f'Building {template["title"]} in {out}', flush=True)
    job.thread.start()
    last_message = None
    try:
        while job.thread.is_alive():
            job.thread.join(.25)
            status = job.snapshot()
            if status['state'] == 'running' and status['message'] != last_message:
                last_message = status['message']
                print(last_message, flush=True)
    except KeyboardInterrupt:
        job.cancel.cancel()
        job.thread.join()
        return 130
    result = job.snapshot()
    if job.saved:
        print(f'Inspect in Studio with {shlex.join([sys.argv[0], "studio", "--open", str(out)])}', flush=True)
    if result['state'] != 'complete':
        print(result.get('error', result['message']), file=sys.stderr)
        return 1
    print(result['message'])
    for item in result['output']['files']:
        print(out / 'downloads' / item['file'])
    return 0


def check_setup(author):
    """Share the browser's tool checks and repair hints without starting a server."""
    print(f'agent-ee Studio {__version__}', flush=True)
    tools, missing = toolchain()
    for tool in tools:
        status = 'OK' if tool['ok'] else 'MISSING' if tool['required'] else 'OPTIONAL'
        detail = tool['version'] if tool['ok'] else tool['detail']
        print(f"{status:8}  {tool['name']:20}  {detail}".rstrip())
    if author:
        reason = prose_unavailable(author)
        if reason:
            print(f'MISSING   Codex                 {reason}')
            missing = [*missing, 'Codex']
        else:
            print('FOUND     Codex                 Local profile only. Subscription access was not tested.')
    if missing:
        print('Setup required for ' + ', '.join(missing) + '.', file=sys.stderr)
        return 1
    print('Ready for an offline build.')
    return 0


def execute(args):
    from .studio_http import serve

    with studio_job.design_generate.stop_signals():
        if args.command == 'starter':
            return headless(args)
        if not 0 <= args.port <= 65535:
            raise ValueError('Use a port from 0 to 65535.')
        author = args.author if args.allow_prose else None
        if args.check:
            return check_setup(author)
        prose_unavailable(author)
        directory = args.workspace or Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local/share') / 'agent-ee/studio'
        workspace = Workspace(directory, author)
        with workspace.open(), serve(workspace, args.port) as server:
            url = server.url
            if args.open:
                folders = dict.fromkeys(path.expanduser().resolve() for path in args.open)
                attached = [workspace.attach(folder) for folder in folders]
                url += '#build/' + attached[0]
            print(f'Agent-ee Studio   {url}\nWorkspace         {workspace.root}\n'
                  'Keep this URL private. Press Ctrl-C to stop.', flush=True)
            if not args.no_browser:
                threading.Thread(target=_open_browser, args=(url,), daemon=True).start()
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    return 0
