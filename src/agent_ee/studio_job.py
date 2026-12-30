"""One Studio build, using the CLI's compiler, native stages and output checks.

The UI never supplies directories, executables, tool flags or subscription details.
The worker also serves the headless starter command.
"""
from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
import zipfile

from . import __version__, build_workflow, design_generate, native_run
from .storage import digest, read_json, write_json

DEFAULT_AUTHOR = 'codex:gpt-6.2-sol:high'
DEADLINE_S = 3600
PENDING_DOWNLOADS = '.pending-downloads'
LABELS = {
    'intent': 'Design intent',
    'requirements': 'Requirements',
    'parts': 'Parts and footprints',
    'scaffold': 'Board outline',
    'schematic': 'Schematic and netlist',
    'placement-routing': 'Placement and routing',
    'artwork': 'Silkscreen',
    'package': 'Checks and fabrication',
    'inspect': 'Renders and downloads',
}
FILE_NAME = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}\Z')


def project_name(name):
    """Keep the label on one line in the workspace and plain-text downloads."""
    if not isinstance(name, str) or not name.isprintable() or not 1 <= len(name.strip()) <= 80:
        raise ValueError('Use a project name of 1 to 80 printable characters.')
    return name.strip()


def validate_request(data, *, prose):
    """Normalize just the editable intent, never a path or any host policy."""
    from .studio_intent import parse_local, validate_starter

    if not isinstance(data, dict) or set(data) - {'name', 'mode', 'values', 'requirements', 'design'}:
        raise ValueError('Use a project name, mode and design inputs.')
    name = project_name(data.get('name'))
    mode = data.get('mode')
    values = data.get('values', {})
    requirements = data.get('requirements', '')
    if mode == 'design':
        if values != {} or requirements != '':
            raise ValueError('Use one design input at a time.')
        parse_local(data.get('design'))
        return dict(name=name, mode=mode, design=data['design'])
    if 'design' in data:
        raise ValueError('Open Design JSON to edit a local statement.')
    if mode == 'starter':
        if requirements != '':
            raise ValueError('Choose the brief editor to build from text.')
        values = validate_starter(values)
    elif mode == 'prose':
        if not prose:
            raise ValueError('Generation is off. Start Studio with --allow-prose and a signed-in Codex subscription.')
        if values != {} or not isinstance(requirements, str) or '\0' in requirements:
            raise ValueError('Enter the brief as plain text.')
        if len(requirements.encode('utf-8')) > design_generate.MAX_REQUIREMENTS_BYTES:
            raise ValueError('The brief must fit in 32 KiB of UTF-8 text.')
        if not any(item for _, item in design_generate.requirement_items(requirements)):
            raise ValueError('Describe at least one requirement outside a heading.')
    else:
        raise ValueError('Choose a starter, a design brief or a local JSON design.')
    return dict(name=name, mode=mode, values=values, requirements=requirements)


def _generation_error(report):
    reason = report.get('reason') or report.get('error')
    last = (report.get('attempts') or [{}])[-1]
    if report['status'] == 'accepted_partial':
        return ('The generator could implement only part of the brief. No manufacturing download was released. '
                + last.get('reason', ''))
    return str(reason or last.get('reason') or f"Generation stopped ({report['status']}).")


def _build_versions(author):
    """Capture the worker's actual tools when building from a checkout or download."""
    from .studio import toolchain

    source = design_generate.code_identity()
    commit = source['git_commit'] or 'no revision available'
    if source['git_dirty']:
        commit += ' with local changes'
    lines = [f'agent-ee {__version__} ({commit})']
    if author:
        lines.append(f'Design author {author}')
    tools, _ = toolchain(full_revision=True)
    for row in tools:
        if row['version'] and row['ok']:
            binary = row.get('binary_sha256')
            lines.append(f"{row['name']} {row['version']}" + (f' (binary SHA-256 {binary})' if binary else ''))
    return '\n'.join(lines) + '\n'


def _artifacts(root, run, accepted, intent=None, *, progress=None, display_name=None):
    from .studio_outputs import collect_outputs

    # The supervising job publishes this directory only after the worker
    # finishes the entire export and the project can be saved.
    folder = root / PENDING_DOWNLOADS
    output = collect_outputs(run, folder, allow_fabrication=accepted, progress=progress, display_name=display_name)
    if progress:
        progress('Preparing downloads')
    sources = [('design.json', 'Design statement', root / 'design.json')]
    if (root / 'versions.txt').is_file():
        sources.append(('versions.txt', 'Build tool versions', root / 'versions.txt'))
    if intent is not None:
        output['intent'] = intent
        write_json(root / 'intent.json', intent)
        sources += [('requirements.txt', 'Original brief', root / 'requirements.md'),
                    ('intent.json', 'Requirements and choices', root / 'intent.json')]
    for name, label, source in sources:
        target = folder / name
        target.write_bytes(source.read_bytes())
        output['files'].append(dict(file=name, label=label, group='project', bytes=target.stat().st_size))
    files = {}
    for item in output['files']:
        name = item['file']
        if not FILE_NAME.fullmatch(name) or name in files:
            raise ValueError('Expected distinct, local output filenames.')
        path = folder / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != item['bytes']:
            raise ValueError(f'Output missing or changed during export: {name}')
        if item['group'] == 'fabrication' and not accepted:
            raise ValueError('Cannot release manufacturing files from an incomplete design.')
        files[name] = item
        item['sha256'] = digest(path)
    needed = {'kicad-project.zip'}
    if accepted:
        needed.update(('manufacturing.zip', 'bare-board.zip', 'gerbers.zip', 'bom.csv', 'cpl.csv'))
    if not needed <= files.keys() or not set(output['views'].values()) <= files.keys():
        raise ValueError('A required project, fabrication or preview file is missing.')
    if accepted:
        # Keep the same checked bytes and filenames as the individual links.
        # ZIPs, PNGs and GLBs can be large. Copy in chunks without recompression.
        target = folder / 'all-files.zip'
        with zipfile.ZipFile(target, 'x') as archive:
            for item in output['files']:
                native_run.checkpoint()
                info = zipfile.ZipInfo(item['file'])
                info.file_size = item['bytes']
                info.external_attr = 0o100644 << 16
                with (folder / info.filename).open('rb') as src, archive.open(info, 'w') as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
        output['files'].insert(0, dict(file=target.name, bytes=target.stat().st_size, sha256=digest(target),
                                       label='All files', group='project'))
    return output


def _brief(root, requirements, author):
    """Select only the current attempt, keeping partial work available as a draft."""
    brief = root / 'requirements.md'
    brief.write_text(requirements, encoding='utf-8')
    generated = design_generate.generate(brief, root / 'generation', author=author)
    if generated['status'] == 'interrupted':
        raise KeyboardInterrupt
    complete = generated['accepted'] is True and generated['status'] == 'accepted'
    reason = None if complete else _generation_error(generated)
    last = (generated.get('attempts') or [{}])[-1]
    number = generated.get('selected_attempt') or last.get('number')
    if not number:
        raise ValueError(reason or 'No design attempt was selected.')
    attempt = root / 'generation' / f'attempt-{number:03}'
    run = attempt / 'build'
    if not (run / 'build-report.json').is_file():
        raise ValueError(reason or 'The generator did not produce a build report.')
    statement = read_json(attempt / 'statement.json')
    intent = design_generate.brief_coverage(requirements, statement, read_json(attempt / 'provenance.json'))
    if not reason and any(row['unresolved'] for row in intent['requirements']):
        reason = 'Some brief requirements remain unresolved. Review the draft and design choices.'
    write_json(root / 'design.json', statement)
    return run, intent, reason


def build(root, inputs, *, author, on_inspect, on_draft=None):
    """A fresh directory per design. A partial generation is never a released board."""
    root = Path(root).resolve()
    intent = reason = None
    if inputs['mode'] == 'prose':
        if not author:
            raise ValueError('Prose generation requires explicit subscription access.')
        run, intent, reason = _brief(root, inputs['requirements'], author)
        report = read_json(run / 'build-report.json')
    elif inputs['mode'] == 'design':
        from .studio_intent import parse_local, prepare_local
        statement = parse_local(inputs['design'])
        write_json(root / 'design.json', statement)
        plan = prepare_local(statement, root / 'bundle')
        run = root / 'build'
        report = build_workflow.run(plan, run)
    else:
        from .studio_intent import prepare_starter, starter_design
        write_json(root / 'design.json', starter_design(inputs['values']))
        plan = prepare_starter(inputs['values'], root / 'bundle')
        run = root / 'build'
        report = build_workflow.run(plan, run)
    if report.get('status') == 'interrupted':
        raise KeyboardInterrupt
    checked = report.get('accepted') is True and report.get('status') == 'accepted'
    if reason or not checked:
        reason = reason or report.get('reason') or 'The board did not pass its required checks.'
        if any(row['stage'] == 'schematic' for row in report.get('completed', [])):
            # An incomplete board can still show where work stopped, never a fab ZIP.
            if on_draft:
                on_draft(reason, checked)
            try:
                output = _artifacts(root, run, False, intent, progress=on_inspect if on_draft else None,
                                    display_name=inputs.get('name'))
                return dict(error=reason, output=output)
            except (ValueError, OSError, KeyError) as exc:
                reason += f' Draft preview unavailable ({exc}).'
        raise ValueError(reason)
    on_inspect('Measuring the routed board')
    return dict(output=_artifacts(root, run, True, intent, progress=on_inspect, display_name=inputs.get('name')))


def worker(root, request, author):
    """Emit only UI events to stdout. Keep the native tool logs in the workspace."""
    def emit(data):
        print(json.dumps(data, allow_nan=False), file=sys.__stdout__, flush=True)

    try:
        with contextlib.redirect_stdout(sys.stderr), design_generate.stop_signals(), \
                native_run.using(deadline=time.monotonic() + DEADLINE_S):
            versions = _build_versions(author if request['mode'] == 'prose' else None)
            (root / 'versions.txt').write_text(versions, encoding='utf-8')
            result = build(root, request, author=author,
                           on_draft=lambda reason, checked: emit(dict(stage='draft', error=str(reason)[:4000],
                                                                     brief_only=checked)),
                           on_inspect=lambda detail: emit({'stage': 'inspect', 'detail': detail}))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        import traceback
        traceback.print_exc(file=sys.stderr)
        result = dict(error=str(exc) or type(exc).__name__)
    emit(result)
    return int('error' in result)


def run_worker(root, inputs, author, cancel, on_event, tick):
    """Run in a fresh process so KiCad state and signals cannot leak into the web server."""
    env = os.environ.copy()
    env['PYTHONPATH'] = str(Path(__file__).resolve().parent.parent)
    cmd = [sys.executable, '-P', '-B', '-m', 'agent_ee.studio_job', str(root)]
    if author and inputs['mode'] == 'prose':
        # Resolve relative overrides before the worker switches to the project directory.
        from .harnesses import codex_auth_home, executable_for
        env['AGENT_EE_CODEX_AUTH_HOME'] = str(codex_auth_home())
        if binary := executable_for('codex'):
            env['AGENT_EE_CODEX_BINARY'] = binary
        cmd.append(author)
    intent = native_run.Intent('studio', cmd, isolation='host', cwd=root, env=env,
                               stdin=json.dumps(inputs, allow_nan=False), timeout=DEADLINE_S,
                               stop_grace_s=10, log_bytes=8 * 1024 * 1024)
    with (root / 'build.log').open('xb') as log:
        result = native_run.run(intent, work=None, cancel=cancel, on_tick=tick,
                                on_line=lambda line: on_event(json.loads(line)), stderr_sink=log)
    return result


def _check_count(run, stage):
    """Summarize progress only. The package stage still decides which checks passed."""
    from .retained_run import retained_path

    directory = stage.get('directory')
    if not directory:
        return ''
    try:
        checks = retained_path(run.resolve(), f'{directory}/review/checks')
        count = sum(1 for p in checks.iterdir() if p.suffix == '.json' and not p.is_symlink() and p.is_file())
    except (OSError, ValueError):
        return ''
    if not count:
        return ''
    return f'{count} check report{"s" if count != 1 else ""} recorded'


def current_stage(root, mode):
    """Project existing build reports into one progress view, including generation retries."""
    attempt = 1
    if mode == 'prose':
        folder = root / 'generation'
        report = folder / 'generate-report.json'
        if not report.exists():
            return attempt, 'intent', ''
        generation = read_json(report)
        attempt = generation.get('selected_attempt') or len(generation['attempts']) or 1
        root = folder / f'attempt-{attempt:03}'
    report = root / 'build/build-report.json'
    if not report.exists():
        return attempt, 'intent', ''
    attempts = read_json(report).get('attempts')
    if not attempts:
        return attempt, 'requirements', ''
    stage = attempts[-1]
    detail = _check_count(report.parent, stage) if stage['stage'] == 'package' else ''
    return attempt, stage['stage'], detail


if __name__ == '__main__':
    raise SystemExit(worker(Path(sys.argv[1]), json.load(sys.stdin), sys.argv[2] if len(sys.argv) > 2 else None))
