"""Collect native project, inspection views and checked exports for the local Studio."""
import csv
import fcntl
import math
import shutil
import tempfile
from pathlib import Path

from . import fab_export, fab_package, native_run, retained_run
from . import studio_assembly, studio_inspection, studio_mechanics, studio_render
from .requirement_map import input_inventory
from .retained_run import retained_path
from .stage_receipts import tree_identity
from .storage import digest, read_json

_PROJECT = ('.kicad_pcb', '.kicad_pro', '.kicad_sch', '.kicad_dru', '.kicad_wks',
            '.kicad_sym', '.kicad_mod', '.step', '.stp', '.stepz', '.wrl', '.igs', '.iges')
_VIEWS = dict(perspective='Perspective', front='Front', back='Back', model='Interactive 3D model',
              nets='Routed net map', schematic='Schematic · page 1', copper_front='Front copper',
              copper_back='Back copper')
_ASSEMBLY = {'hand': 'Hand assembly. Choose parts with the specified values and footprints.',
             'jlcpcb': 'Check availability and confirm each part, orientation and polarity in the supplier preview.'}
_PHYSICAL = 'Supplier preview, mechanical fit, assembly inspection and bench tests remain open.'
_HAND_POSITIONS = (
    'Hand assembly uses KiCad footprint origins and angles. In cpl.csv, X is absolute and Y is negated (mm). '
    'The assembly guide measures right and down from the top left of the board bounds. '
    'Supplier rotation and centroid corrections do not apply.'
)


def _archive(target, root, files, *, include=()):
    """Preserve KiCad's relative library references and the fabrication manifest layout."""
    members = list(include)
    for name in sorted(files):
        if '\\' in name or ':' in name or any(ord(c) < 32 for c in name):
            raise ValueError(f'Unsafe ZIP path {name!r}')
        path = retained_path(root, name)
        if not path.is_file():
            raise ValueError(f'Missing package file {name}')
        members.append((name, path))
    fab_export.write_zip(target, members)


def _project(candidate, scope, files, out, scratch, *, accepted, fit_warnings=()):
    board = scope['board']
    project = str(Path(board).with_suffix('.kicad_pro'))
    for name, suffix in ((board, '.kicad_pcb'), (project, '.kicad_pro'), (scope['schematic'], '.kicad_sch')):
        if not name.endswith(suffix) or name not in files or not retained_path(candidate, name).stat().st_size:
            raise ValueError(f'Missing native KiCad file {name}')
    selected = [name for name in files if name.lower().endswith(_PROJECT)
                or Path(name).name in ('fp-lib-table', 'sym-lib-table')]
    # The library tables use paths relative to the project. Keep these
    # instructions with the archive when it leaves the Studio workspace.
    note = scratch / 'OPEN-ME.txt'
    instructions = [
        'KiCad project' if accepted else 'DRAFT PROJECT — for diagnosis only. Do not manufacture.',
        '',
        f'Extract the whole archive into a new folder, then open {project} in KiCad 10.',
        'Keep the library folders and files beside the project. Do not move the board by itself.',
    ]
    if any(name.startswith('lib3d/') for name in selected):
        instructions.append('Set KICAD10_3DMODEL_DIR to the full path of the extracted lib3d folder before starting KiCad.')
    if fit_warnings:
        instructions += ['', 'Check before ordering', *fit_warnings, '']
    instructions += [
        'See checks.txt in the Studio downloads for the inspection results and outstanding physical checks.',
        'Recheck the project and regenerate the manufacturing files after any edit.',
        '',
        'Library sources',
        'This project uses a selection of the locally installed symbols, footprints and models.',
        'Official KiCad libraries © KiCad library contributors. License CC BY-SA 4.0 with the KiCad exception.',
        'https://www.kicad.org/libraries/license/',
        'https://creativecommons.org/licenses/by-sa/4.0/',
        'Custom libraries and other supplier data retain their own terms.',
    ]
    note.write_text('\n'.join(instructions) + '\n', encoding='utf-8')
    _archive(out / 'kicad-project.zip', candidate, selected, include=[(note.name, note)])


def _bare_board(fab, manifest, out):
    """Flat preview of the checked layers and Excellon only. Drill drawings
    can include legends outside the board, so keep them in the full package."""
    files = manifest['files']
    layers = sorted(name for name in files if name.startswith('gerbers/'))
    drills = ['drill/' + manifest['drill'][role] for role in ('pth', 'npth')]
    members = [(Path(name).name, retained_path(fab, name)) for name in layers + drills]
    if (not layers or len(layers) != len(manifest['enabled_fab_layers'])
            or any(name not in files or not name.endswith('.drl') for name in drills)
            or len({name for name, _ in members}) != len(members)):
        raise ValueError('Bare-board export needs distinct layer plots and both Excellon files')
    fab_export.write_zip(out / 'bare-board.zip', members)


def _manufacturing(run, report, stage, scope, files, rows, out):
    """Use the package stage and its final, possibly rotation-corrected CPL only."""
    summary = report.get('qualification', {})
    if summary.get('dimensions', {}).get('file_release') != 'pass' or (
            digest(retained_path(run, 'qualification.json')) != summary.get('sha256')
            or retained_run.qualification(run).get('accepted') is not True):
        raise ValueError('Build has no current file release')
    package = read_json(retained_path(stage.directory, 'accepted-package.json'))
    review = retained_path(stage.directory, 'review')
    checks = [row for row in rows if row['kind'] == 'fab_package']
    if len(checks) != 1:
        raise ValueError('Expected one final fabrication package')
    check = checks[0]
    fab = retained_path(review, f'work/{check["id"]}/fab')
    artifacts = fab_package.artifact_record(review, check)
    board = scope['board']
    if (artifacts != package['artifacts'] or artifacts != check['details']['artifacts']
            or artifacts['board_path'] != board or artifacts['board_sha256'] != files[board]
            or any(files.get(name) != pin for name, pin in package['native_files'].items())):
        raise ValueError('Fabrication files do not match the checked KiCad project')
    manifest = read_json(fab / 'manifest.json')
    _bare_board(fab, manifest, out)
    for name in fab_package.REQUIRED_FILES:
        shutil.copyfile(fab / name, out / name)
    with (out / 'bom.csv').open(encoding='utf-8', newline='') as stream:
        bom = [dict(references=row['Designator'], footprint=row['Footprint'], quantity=int(row['Quantity']),
                    value=row['Comment'], manufacturer=row['Manufacturer'], part_number=row['Partnumber'],
                    supplier_code=row['LCSC Part #']) for row in csv.DictReader(stream)]
    return fab, manifest, bom


def _order_settings(facts, fit=None):
    review = fit and fit.get('review')
    if not facts or facts.get('thickness_mm') is None or not facts.get('layers'):
        prefix = 'Review pin fit first. ' if review else ''
        return prefix + 'Confirm the thickness and layer count in KiCad before choosing supplier settings.'
    stack = f'{facts["thickness_mm"]:g} mm nominal thickness and {facts["layers"]} copper layers'
    if review:
        return f'Resolve the pin fit warnings before ordering. The saved board uses {stack}.'
    return f'Select {stack} on the supplier form.'


def _manufacturing_archive(fab, manifest, job, board_filename, profiles, scratch, out):
    """Keep the setup note outside the original manifest and flat CAM import."""
    lines = [f'Ordering checks for {board_filename}', '', job['ordering']]
    for label in dict.fromkeys(profiles.values()):
        if label:
            lines.append(label)
    dimensions = next((m['value'] for m in job['metrics'] if m['label'] == 'Board size'), None)
    if dimensions:
        lines.append('Outline ' + dimensions)
    lines.extend(['', _ASSEMBLY[job['assembly']], _PHYSICAL, '',
                  'Preview the Gerbers and both Excellon files together. Check the outline, layer order,',
                  'plated and unplated hole alignment and via-treatment.txt. Drill maps are for reference.',
                  'Confirm copper weight, finished thickness, tolerances and hole sizes with your supplier.',
                  'Compare the BOM and placement angles with the assembly preview. Check part ratings and stock.'])
    if job.get('fit'):
        lines.extend(['', 'Through-hole fit review', *studio_mechanics.text_lines(job['fit'])])
    note = scratch / 'ORDERING.txt'
    note.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    _archive(out / 'manufacturing.zip', fab, [*manifest['files'], 'manifest.json'], include=[(note.name, note)])


def _final_check(rows, kind):
    """A projected DRC can exclude opens from grading. Always use the last full check."""
    return next((row for row in reversed(rows)
                 if row['kind'] == kind and not row['details'].get('projection')), None)


def _rejected_reports(run, report, stage, files, scope, scratch, out, notices):
    """A failed package did not become a completed stage. Show its verified findings
    only for the exact saved project that the operator can inspect and download.
    """
    if report['status'] not in ('failed', 'interrupted'):
        return [], [], None
    attempt = report['attempts'][-1] if report['attempts'] else {}
    if (attempt.get('stage') != 'package' or attempt.get('status') not in ('failed', 'interrupted')
            or attempt.get('identity') != report['identity']):
        return [], [], None
    try:
        directory = retained_path(run, attempt['directory'])
        if not retained_path(directory, 'review/result.json').is_file():
            return [], [], None
        checked = retained_run.checked_review(run, report)
        if (checked is None or checked.directory != directory or checked.binding['stage'] != 'package'
                or checked.binding['board_sha256'] != files[scope['board']]
                or input_inventory(retained_path(directory, 'candidate'), checkpoint=native_run.checkpoint) != files):
            raise ValueError('Rejected project differs from the saved artwork')
        # Discard partial copies if one of the reports is stale.
        folder = scratch / 'diagnostics'
        folder.mkdir()
        reports = _native_reports(stage, files, scope, folder, rejected=checked)
    except (ValueError, OSError, KeyError) as exc:
        notices.append(f'Final check reports unavailable. {exc}')
        return [], [], None
    for path in folder.iterdir():
        path.rename(out / path.name)
    return reports


def _native_reports(stage, files, scope, out, *, rejected=None):
    """Show all native issues, including waived and advisory issues."""
    if rejected is None:
        if stage.name != 'package':
            return [], [], None
        review = retained_path(stage.directory, 'review')
        result = read_json(retained_path(review, 'result.json'))
    else:
        review = retained_path(rejected.directory, 'review')
        result = rejected.result
    captured = read_json(retained_path(review, 'candidate.json'))
    for name in (scope['board'], scope['schematic']):
        if captured['files'].get(name) != files[name]:
            raise ValueError(f'Final checks refer to a different {name}')
    rows = result['checks']
    for kind in ('erc', 'drc'):
        check = _final_check(rows, kind)
        if check is None or check['execution'] != 'ok':
            if rejected is not None:
                continue
            raise ValueError(f'Missing final {kind.upper()}')
        name = f'work/{check["id"]}/{kind}.json'
        raw = retained_path(review, name)
        copied = out / f'{kind}.json'
        shutil.copyfile(raw, copied)
        if digest(copied) != result['artifact_hashes'].get(name):
            raise ValueError(f'Final {kind.upper()} report changed')
    transient = next((row for row in rows if row['kind'] == 'rc_transient' and row['execution'] == 'ok'), None)
    response = None
    if transient:
        params = {item['id']: item.get('params', {}) for item in scope['checks']}[transient['id']]
        name = f'work/{transient["id"]}/result.raw'
        raw = retained_path(review, name)
        if digest(raw) != result['artifact_hashes'].get(name):
            raise ValueError('Simulation trace changed')
        response = _response(raw, transient['details'], params['output_net'], out)
    return rows, result.get('limitations', []), response


def _response(path, details, output_net, out):
    """Read the voltage vector identified by the RC check from the same ngspice trace."""
    names = [name.lower() for name in details['raw']['variables']]
    points = details['raw']['points']
    node = details['node_map'][output_net]
    index = names.index(f'v({node})'.lower())
    # The RC check has already validated the binary float64 data and reported its shape.
    data = path.read_bytes()
    offset = data.index(b'Binary:\n') + len(b'Binary:\n')
    if names[0] != 'time' or points < 2 or len(data) - offset != 8 * points * len(names):
        raise ValueError('Unexpected transient simulation dimensions')
    trace = memoryview(data)[offset:].cast('d')
    samples = []
    previous = -math.inf
    with (out / 'response.csv').open('w', encoding='ascii', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('time_ms', 'output_v'))
        for i in range(points):
            start = i * len(names)
            time_ms, volts = trace[start] * 1000, trace[start + index]
            if not math.isfinite(time_ms) or not math.isfinite(volts) or time_ms < 0 or time_ms <= previous:
                raise ValueError('Invalid transient sample or time axis')
            previous = time_ms
            writer.writerow((time_ms, volts))
            # Keep both endpoints. The downloadable CSV always carries the full trace.
            if points <= 2000 or i == round(len(samples) * (points - 1) / 1999):
                samples.append([time_ms, volts])
    readings = [dict(name=name, **value) for name, value in details['measurements'].items()]
    return dict(output_net=output_net, step_v=details['step_v'], samples=samples,
                measurements=sorted(readings, key=lambda reading: reading['at_ms']))


def _state(rows):
    if any(row['execution'] != 'ok' or row['outcome'] == 'defect' for row in rows):
        return 'fail'
    if not rows or any(row['outcome'] not in ('pass', 'info') for row in rows):
        return 'unknown'
    if any(row['details'].get('warnings') or any(
            not isinstance(item, dict) or item.get('exceeded', True)
            for item in row['details'].get('advisories', [])) for row in rows):
        return 'warning'
    return 'pass' if all(row['outcome'] == 'pass' for row in rows) else 'unknown'


def _profile_label(candidate, files, row):
    """Describe only the profile the final rules check actually used."""
    source = row['details'].get('source') or {}
    path = source.get('path')
    if path not in files or files[path] != source.get('sha256'):
        return None
    profile = read_json(retained_path(candidate, path))
    layers = profile.get('stackup', {}).get('layers', [])
    copper = [layer for layer in layers if layer['kind'] == 'copper']
    weights = {layer.get('copper_weight_oz') for layer in copper}
    scope = [f'Fabrication profile {profile["name"]}', f'as of {profile["as_of"]}']
    if len(weights) == 1 and None not in weights:
        scope.append(f'{next(iter(weights))} oz copper')
    elif weights and None not in weights:
        scope.extend(f'{layer["name"]} {layer["copper_weight_oz"]} oz' for layer in copper)
    count = len(profile['limits'])
    scope.append(f'{count} selected limit' if count == 1 else f'{count} selected limits')
    return ', '.join(scope)


def _summary(rows, facts, accepted, *, profiles=None, hand=False):
    """Short Studio summary. Preserve full check summaries in the downloadable text."""
    checks, metrics, warnings = [], [], []

    def check(label, state, detail):
        checks.append(dict(label=label, state=state, detail=detail))

    def metric(label, value):
        metrics.append(dict(label=label, value=str(value)))

    def count(n, term):
        return f'{n} {term}' if n == 1 else f'{n} {term}s'

    if facts:
        route = facts['routing']
        metric('Board size', f'{facts["width_mm"]:g} × {facts["height_mm"]:g} mm')
        if facts.get('thickness_mm') is not None:
            metric('Nominal thickness', f'{facts["thickness_mm"]:g} mm')
        else:
            metric('Nominal thickness', 'Unconfirmed')
            warnings.append('Could not confirm the saved board thickness. Check the stackup in KiCad before ordering.')
        metric('Copper layers', facts['layers'])
        metric('Footprints', facts['footprints'])
        # Use the same mm precision as the saved copper map. Short routes
        # commonly include half a hundredth from the centers of SMD pads.
        length = f'{route["length_mm"]:.6f}'.rstrip('0').rstrip('.')
        metric('Track length', f'{length} mm')
        metric('Vias', route['vias'])
    for kind, label in (('erc', 'Electrical rules'), ('drc', 'Board rules')):
        row = _final_check(rows, kind)
        if not row:
            check(label, 'unknown', f'No final {kind.upper()} report')
            continue
        if row['execution'] != 'ok':
            check(label, 'fail', row.get('summary') or f'{kind.upper()} could not finish')
            continue
        details = row['details']
        issues = details['violations']
        text = [count(issues, 'violation')]
        if kind == 'drc':
            opens, mismatches = details['unconnected_items'], details['schematic_parity']
            issues += opens + mismatches
            metric('Open connections', opens)
            text.extend([count(opens, 'open'), count(mismatches, 'parity issue')])
        if issues:
            warnings.append(f'{kind.upper()} reports {count(issues, "issue")}, including any waivers. See {kind}.json.')
        state = _state([row])
        check(label, 'warning' if issues and state == 'pass' else state, ' · '.join(text))

    for label, kinds in (
            ('Netlist parity', {'netlist_parity': 'Circuit intent against schematic'}),
            ('Circuit checks', {'topology_rules': 'Topology', 'active_spice': 'SPICE', 'rc_transient': 'RC transient',
                                'interval_assertions': 'Intervals', 'design_rules': 'Design rules'}),
            ('Measurements', {'measurements': 'Measured limits', 'coupled_margins': 'Coupled margins'}),
            ('Placement', {'placement': 'Placement', 'decoupling_loops': 'Decoupling loops'}),
            ('Manufacturing rules', {'fab_profile': 'Fabrication profile', 'dfm_geometry': 'Geometry',
                                      'geometry': 'Copper width', 'board_envelope': 'Board envelope'}),
            ('Fabrication files', {'fab_package': 'Package consistency', 'fab_roundtrip': 'Round trip'})):
        selected = [row for row in rows if row['kind'] in kinds]
        if not selected:
            continue
        names = []
        state = _state(selected)
        for row in selected:
            kind = row['kind']
            if kind == 'placement' and row['details'].get('criterion'):
                names.append(row['details']['criterion'].split('/')[0].replace('-', ' ').capitalize())
            elif kind == 'fab_profile' and row['execution'] == 'ok':
                profile = (profiles or {}).get(row['id'])
                names.append(profile or 'Fabrication profile unavailable')
                if not profile:
                    warnings.append('Could not identify the checked fabrication profile. Verify the supplier limits.')
                    if state == 'pass':
                        state = 'warning'
            else:
                names.append(kinds[kind])
        if state == 'fail':
            names.extend(row['summary'] for row in selected if row.get('summary') and
                         (row['execution'] != 'ok' or row['outcome'] == 'defect'))
        if accepted and 'fab_package' in kinds:
            names.append('Preview bare-board.zip for layers and drills. Check the outline, thickness and '
                         'drill alignment. Read via-treatment.txt in manufacturing.zip before ordering. '
                         'The extra drill maps in gerbers.zip are reference drawings.')
            if hand:
                names.append(_HAND_POSITIONS)
        check(label, state, ' · '.join(dict.fromkeys(names)))

    # A corrected CPL can pass the file checks while every placement still needs
    # confirmation. Preserve the operator action and sides from the final package.
    package = _final_check(rows, 'fab_package')
    if package:
        rotation = package['details'].get('artifacts', {}).get('rotation', {})
        preview = rotation.get('preview_obligations')
        if preview:
            placements = ', '.join(f'{p["designator"]} ({p["side"]})' for p in preview['designators'])
            check('Supplier placement preview', 'warning', f'Pending — {preview["action"]}. {placements}.')
            warnings.append('Check component orientation and polarity in the supplier placement preview before ordering.')

    if facts:
        below = len(route['below_class'])
        status = 'warning' if below else 'pass' if route['tracks'] or route['vias'] else 'unknown'
        segments = '1 segment or arc' if route['tracks'] == 1 else f'{route["tracks"]} segments and arcs'
        check('Net-class sizes', status, f'{segments} · {count(route["vias"], "via")} · {below} below class size')
        if below:
            warnings.append(f'{count(below, "copper feature")} below the preferred net-class size. See checks.txt.')
    else:
        check('Net-class sizes', 'unknown', 'Could not measure the saved copper')
    if not accepted:
        warnings.insert(0, 'Draft project only. Manufacturing downloads are withheld.')
    return checks, metrics, warnings


def _coverage(rows):
    """Separate unmeasured checks from successful requirements on the final board."""
    for label, kinds in (
            ('Netlist parity', {'netlist_parity'}), ('Topology rules', {'topology_rules'}),
            ('Simulation', {'active_spice', 'rc_transient'}), ('Group constraints', {'placement-groups/1'}),
            ('Connector edges', {'connector-edge/1'}), ('Keep-outs', {'footprint-keepout/1', 'keepouts/1'}),
            ('Pad distances', {'electrical-locality/1'}), ('Decoupling loops', {'decoupling_loops'})):
        matched = [row for row in rows if row['kind'] in kinds or row['details'].get('criterion') in kinds]
        yield f'{label} — ' + (_state(matched) if matched else 'no dedicated final check')
    observations = []
    for row in rows:
        details = row['details']
        if row['execution'] != 'ok':
            continue
        if details.get('criterion') == 'connector-edge/1':
            for connector in details['connectors']:
                measured = connector['measured']
                if 'inset_mm' in measured:
                    observations.append(f'{connector["reference"]} — {measured["inset_mm"]:g} mm inset from '
                                        f'{connector["edge"]}, {measured["distance_to_anchor_mm"]:g} mm from anchor')
        if details.get('criterion') == 'electrical-locality/1':
            for pair in details['measured']:
                observations.append(f'{pair["obligation"]} ({" to ".join(pair["refs"])}) — '
                                    f'{pair["distance_mm"]:.3f} mm between pad centres')
        if row['kind'] == 'decoupling_loops':
            for loop in details['records']:
                if loop.get('loop_length_mm') is not None:
                    observations.append(f'{loop["id"]} — {loop["loop_length_mm"]:.3f} mm loop')
    yield from dict.fromkeys(observations)


def _physical_obligations(run, report, stage):
    if stage.name == 'package':
        package = read_json(retained_path(stage.directory, 'accepted-package.json'))
        items = package.get('physical_obligations', [])
    else:
        items = retained_run.accounting(run, report)['requirements']
    return [dict(id=item['id'], criterion=item['mapping']['criterion'], procedure=item['mapping']['procedure'],
                 status='pending') for item in items if item['mode'] == 'bench']


def _placement_search(stages):
    """Explain variation between layouts without treating search effort as a design check."""
    stage = next((s for s in stages if s.name == 'placement-routing'), None)
    if stage is None:
        return None
    path = retained_path(stage.directory, 'placement/job-report.json')
    if not path.is_file():
        return None
    engine = read_json(path).get('engine')
    if not isinstance(engine, dict) or not isinstance(engine.get('seeds'), list):
        return None
    seeds = engine['seeds']
    if not all(isinstance(seed, dict) for seed in seeds):
        return None
    # Older reports can lack search statistics. An unstarted seed has no step count.
    active = [s for s in seeds if s.get('status') != 'not_run_budget']
    if not active or not all(type(s.get('steps')) is int and s['steps'] >= 0 for s in active):
        return None
    steps = sum(s['steps'] for s in active)
    runs = 'one start' if len(active) == 1 else f'{len(active)} starts'
    summary = f'Placement search ran {steps:,} {"step" if steps == 1 else "steps"} across {runs}.'
    budget = engine.get('budget')
    if (isinstance(budget, dict) and budget.get('limited')) or any(s.get('refinement_stopped_by_time') for s in active):
        summary += ' The time limit shortened the search. Another build may place and route parts differently.'
    return summary


def _report(job, stage, report, rows, limitations, facts, versions, *, display_name=None, board_filename=None):
    lines = ['KiCad project inspection']
    if display_name:
        lines.append(f'Project — {display_name}')
    if board_filename:
        lines.append(f'KiCad board — {board_filename}')
    lines += [f'Saved build stage — {stage.name}',
              f'Build KiCad version — {report["inputs"]["runtime"].get("kicad_version", "unavailable")}']
    lines.extend(f'{name} for inspection — {version}' for name, version in versions.items())
    lines += ['', _ASSEMBLY[job['assembly']], _PHYSICAL]
    if job.get('ordering'):
        lines += [job['ordering'], 'Read ORDERING.txt and via-treatment.txt in manufacturing.zip.']
    for obligation in job['physical_obligations']:
        lines += [f'{obligation["id"]} ({obligation["status"]}) — {obligation["criterion"]}',
                  f'  Procedure — {obligation["procedure"]}']
    lines += [*job['warnings'], '']
    lines.extend(f'{row["label"]} — {row["value"]}' for row in job['metrics'])
    if job.get('placement_search'):
        lines.append(job['placement_search'])
    if job.get('fit'):
        lines += ['', 'Through-hole fit review', *studio_mechanics.text_lines(job['fit'])]
    lines += ['', 'Final software checks']
    lines.extend(f'{row["label"]} ({row["state"]}) — {row["detail"]}' for row in job['checks'])
    lines += ['', 'Electrical and placement coverage', *_coverage(rows)]
    if facts:
        lines += ['', 'Farthest member from the group anchor on saved footprint origins']
        if not facts['grouping']:
            lines.append('No group measurements available.')
        for group in facts['grouping']:
            span = group['max_span_mm']
            value = 'unknown' if span is None else f'{span:.3f} mm'
            lines.append(f'{group["name"]} at {group["anchor"]} — {value}')
        lines += ['', 'Copper smaller than the net-class track width, via diameter or drill',
                  'These comparisons use preferred class sizes. Native DRC applies separate rules.']
        if not facts['routing']['below_class']:
            lines.append('None found.')
        for item in facts['routing']['below_class']:
            sizes = ', '.join(f'{label} {size["actual_mm"]:g} mm vs {size["class_mm"]:g} mm'
                              for label, size in item['below'].items())
            lines.append(f'{item["kind"]} {item["net"]} ({item["net_class"]}) at {item["start_mm"]} mm, '
                         f'{sizes} [{item["uuid"]}]')
        lines += ['', 'Model coverage measures local file availability. Inspect the geometry for missing parts.']
        if facts['missing_models']:
            lines.append('Unresolved model references — ' + ', '.join(facts['missing_models']))
    if response := job.get('response'):
        lines += ['', f'Ideal unloaded response of {response["output_net"]} to a {response["step_v"]:g} V step']
        for value in response['measurements']:
            lines.append(f'{value["at_ms"]:g} ms — {value["measured"]:g} V')
        lines.append('The simulation excludes loading, tolerance, temperature and hardware effects.')
    if rows:
        lines += ['', 'Recorded checks on the final candidate']
        for row in rows:
            lines.append(f'{row["id"]} ({row["kind"]}, {row["outcome"]}) — {row["summary"]}')
            if row['kind'] == 'measurements' and row['execution'] == 'ok':
                for name, metric in row['details'].get('metrics', {}).items():
                    lines.append(f'  {name} — {metric["value"]} {metric["unit"]} ({metric["condition"]})')
            if row['kind'] == 'fab_profile' and row['execution'] == 'ok':
                for record in row['details'].get('constraints', []):
                    limit = record['expected']
                    name = limit.get('key', record['id']).removesuffix('_mm').replace('_', ' ')
                    value = limit.get('value')
                    if isinstance(value, list):
                        value = ' × '.join(map(str, value))
                    unit = ' mm' if limit.get('unit') == 'mm' else ''
                    target = f' {value}{unit}' if value is not None else ''
                    lines.append(f'  {name}{target} — {record["status"].replace("_", " ")}')
            ignored = row.get('details', {}).get('ignored_checks')
            if ignored:
                lines.append('  Ignored by KiCad — ' + ', '.join(map(str, ignored)))
        lines += ['', 'See available ERC and DRC JSON reports for native findings and locations.']
    if coordinates := job.get('erc_coordinates'):
        if coordinates.get('status') == 'trusted':
            lines.append(f'ERC item positions in erc.json use a scale factor of {coordinates["scale"]} for mm.')
        else:
            lines.append('Do not use raw ERC coordinates. ' + coordinates.get('reason', 'Unverified scale.'))
    if limitations:
        lines += ['', 'Coverage limits', *limitations]
    return '\n'.join(lines) + '\n'


def _collect(run, scratch, out, *, allow_fabrication, progress, display_name):
    report = retained_run.snapshot(run, checkpoint=native_run.checkpoint)
    plan = retained_run.read_plan(run, report) or {}
    stages = retained_run.completed(run, report)
    if not any(stage.name == 'schematic' for stage in stages):
        raise ValueError('No completed native schematic to inspect')
    stage = stages[-1]
    scope = retained_run.scope(run, report).document
    board_filename = Path(scope['board']).name
    files = input_inventory(stage.candidate, checkpoint=native_run.checkpoint)
    accepted = allow_fabrication is True and report['accepted'] is True and report['status'] == 'accepted'
    diagnostics = []
    if stage.name == 'artwork':
        rows, limitations, response = _rejected_reports(run, report, stage, files, scope, scratch, out, diagnostics)
    else:
        rows, limitations, response = _native_reports(stage, files, scope, out)
    released = []
    assembly = 'hand' if plan.get('assembly') == 'hand' else 'jlcpcb'
    if accepted:
        if stage.name != 'package':
            raise ValueError('Accepted build lacks a completed package')
        fab, manifest, released = _manufacturing(run, report, stage, scope, files, rows, out)
    groups = plan.get('placement', {}).get('groups')
    facts, views, notices, versions = studio_render.inspect(
        stage.candidate, scope, groups, scratch, out, progress=progress)
    profiles = {row['id']: _profile_label(stage.candidate, files, row)
                for row in rows if row['kind'] == 'fab_profile' and row['execution'] == 'ok'}
    checks, metrics, warnings = _summary(rows, facts, accepted, profiles=profiles, hand=assembly == 'hand')
    job = dict(files=[], views=views, checks=checks, metrics=metrics, warnings=warnings + diagnostics + notices,
               assembly=assembly, bom=released, physical_obligations=_physical_obligations(run, report, stage))
    fit, fit_warnings = studio_mechanics.describe(facts, released)
    if fit:
        job['fit'] = fit
        job['warnings'].extend(fit_warnings)
    if accepted:
        job['ordering'] = _order_settings(facts, fit)
        _manufacturing_archive(fab, manifest, job, board_filename, profiles, scratch, out)
    _project(stage.candidate, scope, files, out, scratch, accepted=accepted, fit_warnings=fit_warnings)
    if search := _placement_search(stages):
        job['placement_search'] = search
    if response:
        job['response'] = response
    erc = _final_check(rows, 'erc')
    if erc and 'erc_coordinates' in erc['details']:
        job['erc_coordinates'] = erc['details']['erc_coordinates']
    if facts:
        counts = facts['model_counts']
        job['models'] = dict(total=counts['footprints'], present=counts['footprints_fully_resolved'])
        if facts['missing_models']:
            job['warnings'].append('Some 3D models could not be resolved. See checks.txt for details.')
    if accepted and assembly == 'hand' and facts and 'nets' in views:
        try:
            board = read_json(out / views['nets'])
            guide = studio_assembly.guide(board, released, board_filename, facts.get('thickness_mm'),
                                          display_name=display_name, fit_warnings=fit_warnings)
        except (ValueError, KeyError, TypeError) as error:
            job['warnings'].append(f'Hand assembly guide unavailable. {error}')
        else:
            (out / 'assembly.html').write_text(guide, encoding='utf-8')
    notes = _report(job, stage, report, rows, limitations, facts, versions,
                    display_name=display_name, board_filename=board_filename)
    (out / 'checks.txt').write_text(notes, encoding='utf-8')
    inspection = studio_inspection.render(out, job, board_filename, accepted=accepted, display_name=display_name,
                                          assembly_note=_ASSEMBLY[assembly], physical_note=_PHYSICAL)

    def include(name, label, group):
        path = retained_path(out, name)
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f'Missing Studio file {name}')
        job['files'].append(dict(file=name, label=label, group=group, bytes=path.stat().st_size))

    include('kicad-project.zip', 'KiCad project' if accepted else 'Draft KiCad project', 'project')
    if inspection:
        (out / 'inspection.html').write_text(inspection, encoding='utf-8')
        include('inspection.html', 'Inspection report', 'inspection')
    if accepted:
        include('bare-board.zip', 'Bare board', 'fabrication')
        include('manufacturing.zip', 'Manufacturing package', 'fabrication')
        include('gerbers.zip', 'Gerbers, drills and maps', 'fabrication')
        include('bom.csv', 'Bill of materials', 'fabrication')
        include('cpl.csv', 'Component positions', 'fabrication')
        if (out / 'assembly.html').is_file():
            include('assembly.html', 'Hand assembly guide', 'inspection')
    if (out / 'schematic.pdf').is_file():
        include('schematic.pdf', 'Full schematic', 'inspection')
    for key, name in views.items():
        include(name, _VIEWS[key], 'inspection')
    if response:
        include('response.csv', 'Simulated step response', 'reports')
    include('checks.txt', 'Board inspection and checks', 'reports')
    for kind in ('erc', 'drc'):
        if (out / f'{kind}.json').is_file():
            include(f'{kind}.json', f'KiCad {kind.upper()} report', 'reports')
    if (tree_identity(stage.directory, checkpoint=native_run.checkpoint) != stage.record['tree']
            or retained_run.load_report(run) != report):
        raise ValueError('Build changed during Studio export')
    return job


def collect_outputs(run: Path, out: Path, *, allow_fabrication: bool = True, progress=None, display_name=None) -> dict:
    """Export into a new directory. A partially covered brief must set allow_fabrication=False."""
    if display_name is not None:
        from .studio_job import project_name
        display_name = project_name(display_name)
    run, out = Path(run).resolve(), Path(out).absolute()
    if out.is_symlink() or out.exists() or out.resolve().is_relative_to(run):
        raise ValueError('Use a new Studio output directory outside the build')
    with retained_path(run, '.lock').open('rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=out.parent, prefix='.studio-') as tmp:
            scratch = Path(tmp)
            staged = scratch / 'downloads'
            staged.mkdir()
            result = _collect(run, scratch, staged, allow_fabrication=allow_fabrication, progress=progress,
                              display_name=display_name)
            native_run.checkpoint()
            staged.rename(out)
            return result
