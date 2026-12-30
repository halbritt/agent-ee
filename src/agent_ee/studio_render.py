"""Local Studio previews from a saved KiCad candidate, never from design intent."""
import re
import shutil
import struct
from pathlib import Path

from . import native_run, render3d, schematic_render, viewer
from .candidate import safe_relative
from .storage import digest, read_json, write_json


def _run(root, work, argv, *, timeout=90):
    """Each native tool sees read-only inputs at /candidate and an empty private /work."""
    # Supplier designs reference stock model paths. Use the captured library
    # checked by the height and fabrication checks for both inventory and images.
    if (root / 'lib3d/.agent-ee-models.json').is_file() and (
            argv[0] == 'kicad-cli' or 'agent_ee.studio_probe' in argv):
        argv = ['/usr/bin/env', 'KICAD10_3DMODEL_DIR=/candidate/lib3d', *argv]
    execution = native_run.run(
        native_run.Intent('studio_preview', argv, timeout=timeout, log_bytes=4 * 1024 * 1024),
        inputs=root, work=work)
    if execution['execution'] != 'ok' or execution.get('exit_code') != 0:
        detail = (execution.stderr or execution.stdout).decode(errors='replace').strip().splitlines()
        cause = detail[-1][:240] if detail else execution['execution']
        raise ValueError(f'{argv[0]} {execution["execution"]} ({cause})')
    return (execution.stdout + execution.stderr).decode(errors='replace')


def _file(work, filename):
    path = work / filename
    if path.is_symlink() or not path.is_file() or not path.stat().st_size:
        raise ValueError(f'The renderer produced no regular {filename}')
    return path


def _check_png(path):
    # Bound decoded bytes even when a native process returns a corrupt header.
    with path.open('rb') as image:
        header = image.read(24)
    if len(header) != 24 or max(struct.unpack('>II', header[16:])) > 4096:
        raise ValueError('Invalid image size')
    render3d._png_info(path)


def _in_frame(path):
    """Check the solid board and component silhouettes, ignoring soft shadows."""
    try:
        from PIL import Image
    except ImportError:
        return None
    with Image.open(path, formats=['PNG']) as image:
        if 'A' not in image.getbands():
            return None
        bounds = image.getchannel('A').point([0] * 128 + [255] * 128).getbbox()
        if not bounds:
            raise ValueError('The 3D render contains no visible board')
        left, top, right, bottom = bounds
        return min(left, top, image.width - right, image.height - bottom) > 0


def _crop(ppm):
    """Remove only blank sheet margins. Keep a small border and all nonwhite pixels."""
    width, height, pixels = schematic_render.read_ppm(ppm)
    left, right, top, bottom = width, 0, height, 0
    stride = width * 3
    for y in range(height):
        row = pixels[y * stride:(y + 1) * stride]
        end = len(row.rstrip(b'\xff'))
        if end:
            left = min(left, (stride - len(row.lstrip(b'\xff'))) // 3)
            right = max(right, (end + 2) // 3)
            top, bottom = min(top, y), y + 1
    if right == 0:
        raise ValueError('The plot contains no visible geometry')
    pad = max(8, max(right - left, bottom - top) // 24)
    left, right = max(0, left - pad), min(width, right + pad)
    top, bottom = max(0, top - pad), min(height, bottom + pad)
    image = b''.join(pixels[y * stride + left * 3:y * stride + right * 3] for y in range(top, bottom))
    return schematic_render.png_bytes(right - left, bottom - top, image)


def _plot(candidate, work, source, side):
    if side:
        opts = ['pcb', 'export', 'pdf', '--mode-single', '--layers', side + '.Cu,Edge.Cuts',
                '--scale', '0', '--no-property-popups']
    else:
        opts = ['sch', 'export', 'pdf', '--exclude-drawing-sheet', '--no-background-color', '--exclude-pdf-metadata',
                '--exclude-pdf-hierarchical-links', '--exclude-pdf-property-popups']
    _run(candidate, work, ['kicad-cli', *opts, '--output', '/work/plot.pdf', source])
    path = _file(work, 'plot.pdf')
    with path.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            raise ValueError('KiCad produced an invalid PDF')
    return path


def _render(candidate, work, source, view, warnings, *, wide=False):
    if view == 'model':
        args = ['pcb', 'export', 'glb', *viewer._FLAGS]
        filename = 'board.glb'
    else:
        side = 'bottom' if view == 'back' else 'top'
        args = ['pcb', 'render', '--width', '1600', '--height', '1200', '--side', side,
                '--background', 'transparent', '--quality', 'high', '--use-board-stackup-colors']
        # The default framing only accounts for the unrotated board. Leave room
        # for the projected corners and for components above the solder mask.
        zoom = 0.78 if view == 'perspective' else 1.0
        args += ['--zoom', str(zoom * 0.65 if wide else zoom)]
        if view == 'perspective':
            args += ['--rotate', '326,0,25', '--perspective']
        filename = view + '.png'
    console = _run(candidate, work, ['kicad-cli', *args, '--output', '/work/' + filename, source],
                   timeout=180)
    path = _file(work, filename)
    for line in console.splitlines():
        if re.search(r'\b(?:warning|error|failed|not found|missing|could not|unable)\b', line, re.I):
            warning = line.strip()[:240]
            if warning not in warnings:
                warnings.append(warning)
    if view == 'model':
        viewer._validate_glb(path)
    else:
        _check_png(path)
        framed = _in_frame(path)
        if framed is False:
            if wide:
                raise ValueError('The board still extends outside the wider camera view. Inspect the 3D model.')
            return _render(candidate, work.with_name(work.name + '-wide'), source, view, warnings, wide=True)
        if framed is None:
            warning = 'Could not check 3D image margins. Use python3-pil with transparent KiCad renders.'
            if warning not in warnings:
                warnings.append(warning)
    return path


def _pin_fit(facts, scratch, model, progress):
    """Use the exact exported GLB and saved holes. Never gate other previews on fit."""
    if not facts:
        return
    geometry = facts.pop('pin_geometry', None)
    report = facts.get('pin_fit')
    if not report or report['reason'] or not any(not pin['reason'] for pin in report['rows']):
        return
    if not geometry or not geometry.get('thickness_mm'):
        report['reason'] = 'Cannot confirm the native board thickness.'
        return
    if not model:
        report['reason'] = 'No assembled 3D model available.'
        return
    if progress:
        progress('Comparing modeled pins with plated holes')
    try:
        root, work = scratch / 'model', scratch / 'pin-fit'
        write_json(root / 'pin-holes.json', dict(report=report, geometry=geometry))
        _run(root, work, native_run.python_module_argv('agent_ee.studio_fit'), timeout=20)
        facts['pin_fit'] = read_json(_file(work, 'fit.json'))
    except (ValueError, OSError, KeyError, TypeError) as error:
        report['reason'] = f'3D pin inspection unavailable. {error}'


def inspect(candidate, scope, groups, scratch, out, *, progress=None):
    """Keep each successful export, reporting unavailable views independently."""
    board = Path('/candidate') / safe_relative(scope['board'])
    schematic = Path('/candidate') / safe_relative(scope['schematic'])
    versions = {}
    warnings, views = [], {}
    facts = None
    try:
        args = [board]
        if groups:
            args.append(Path('/candidate') / safe_relative(groups))
        work = scratch / 'measure'
        _run(candidate, work, native_run.python_module_argv('agent_ee.studio_probe', *args))
        result = read_json(_file(work, 'board.json'))
        if result['board_sha256'] != digest(candidate / scope['board']):
            raise ValueError('Board changed during inspection')
        facts = result
        versions['pcbnew'] = result['pcbnew_version']
        if 'net_map' in facts:
            write_json(out / 'nets.json', facts.pop('net_map'))
            views['nets'] = 'nets.json'
        elif 'net_map_error' in facts:
            warnings.append('Net map unavailable. ' + facts['net_map_error'])
    except (ValueError, OSError, KeyError) as error:
        warnings.append(f'Board measurements unavailable. {error}')

    try:
        versions['KiCad'] = _run(candidate, scratch / 'kicad', ['kicad-cli', 'version'], timeout=20).strip()
    except (ValueError, OSError) as error:
        warnings.append(f'Previews unavailable. {error}')
        _pin_fit(facts, scratch, False, progress)
        return facts, views, warnings, versions

    for view, detail in (('perspective', 'Rendering the assembled board'),
                         ('front', 'Rendering the front'), ('back', 'Rendering the back'),
                         ('model', 'Exporting the 3D model')):
        if progress:
            progress(detail)
        try:
            path = _render(candidate, scratch / view, board, view, warnings)
            shutil.copyfile(path, out / path.name)
            views[view] = path.name
        except (ValueError, OSError) as error:
            warnings.append(f'{view.capitalize()} preview unavailable. {error}')

    _pin_fit(facts, scratch, 'model' in views, progress)

    try:
        version = _run(candidate, scratch / 'poppler', ['pdftoppm', '-v'], timeout=20)
        versions['Poppler'] = version.splitlines()[0]
    except (ValueError, OSError, IndexError) as error:
        warnings.append(f'Install poppler-utils for schematic and copper previews. {error}')
    for view, side in (('schematic', None), ('copper_front', 'F'), ('copper_back', 'B')):
        if side and 'Poppler' not in versions:
            continue
        if progress:
            progress('Plotting the ' + {None: 'schematic', 'F': 'front copper layer', 'B': 'back copper layer'}[side])
        try:
            pdf = _plot(candidate, scratch / view, board if side else schematic, side)
            if not side:
                shutil.copyfile(pdf, out / 'schematic.pdf')
            if 'Poppler' in versions:
                work = scratch / (view + '-raster')
                _run(pdf.parent, work, ['pdftoppm', '-singlefile', '-scale-to', '3900',
                                        '/candidate/plot.pdf', '/work/sheet'])
                filename = view.replace('_', '-') + '.png'
                (out / filename).write_bytes(_crop(_file(work, 'sheet.ppm')))
                views[view] = filename
        except (ValueError, OSError) as error:
            warnings.append(f'{view.replace("_", " ").capitalize()} preview unavailable. {error}')
    return facts, views, warnings, versions
