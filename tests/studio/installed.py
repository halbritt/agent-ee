"""Exercise the installed launcher, a real offline build and its downloads in Chromium.

Run with a Python that has Playwright and an installed Chromium browser. The app
itself uses the system Python declared in its launcher. Pass an extracted bundle
and a fresh output directory. Use --thickness-mm 1.6 to select the thicker
filter, --oscillator to build the offline JSON example or --open to inspect a saved run.
"""
import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from urllib.parse import urlsplit
import zipfile

from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import expect, sync_playwright


@contextmanager
def launch(app, output, existing):
    # Keep the usual host and home, but a checkout override must never mask a
    # missing installation component. No model is enabled for this check.
    env = {key: value for key, value in os.environ.items() if key not in (
        'PYTHONPATH', 'AGENT_EE_RUST_PLANNER', 'AGENT_EE_KICAD_ROUTE_CHECKOUT',
        'AGENT_EE_KICAD_ROUTE_ENGINE', 'KICAD_ROUTE_ENGINE_BIN')}
    argv = [str(app / 'studio'), '--no-browser', '--workspace', str(output / 'New designs')]
    if existing:
        argv += ['--open', str(existing)]
    with subprocess.Popen(argv, cwd=output, stdout=subprocess.PIPE, text=True, env=env) as server:
        try:
            line = server.stdout.readline().strip()
            if not line.startswith('Agent-ee Studio ') or 'http://127.0.0.1:' not in line:
                raise RuntimeError('Studio did not print a local link.')
            yield line.split()[-1]
        finally:
            if server.poll() is None:
                server.send_signal(signal.SIGINT)
                try:
                    server.wait(30)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait()
                    raise


def download(page, locator, *, filename=None):
    expected = filename or locator.get_attribute('download')
    assert expected, 'Provide the expected name for an action that generates a file'
    # Blink throttles DownloadURL after ten downloads in one second
    # (LocalFrame::ShouldThrottleDownload). Pace repeated user clicks and
    # require a real browser download for every file, including snapshots.
    try:
        with page.expect_download() as pending:
            locator.click(delay=125)
    except PlaywrightTimeout as error:
        raise AssertionError(f'No browser download for {expected}') from error
    result = pending.value
    assert result.suggested_filename == expected, (result.suggested_filename, expected)
    return result.path().read_bytes()


def verify_files(page, project):
    page.locator('[data-tab="files"]').click()
    files = project['output']['files']
    data = {}
    for entry in files:
        name = entry['file']
        link = page.locator(f'#files a[download="{name}"]')
        result = download(page, link)
        assert len(result) == entry['bytes'] and hashlib.sha256(result).hexdigest() == entry['sha256'], name
        data[name] = result
        if name.endswith('.zip'):
            with zipfile.ZipFile(io.BytesIO(result)) as package:
                assert package.testzip() is None
                paths = [Path(p) for p in package.namelist()]
                assert all(not p.is_absolute() and '..' not in p.parts for p in paths)
                if name == 'kicad-project.zip':
                    assert {'.kicad_pro', '.kicad_sch', '.kicad_pcb', '.step'} <= {p.suffix.lower() for p in paths}
                    if 'OPEN-ME.txt' in package.namelist():
                        stem = 'rc_filter' if project['mode'] == 'starter' else 'timer555'
                        assert f'project/{stem}.kicad_pro' in package.read('OPEN-ME.txt').decode()
    required = {'kicad-project.zip', 'manufacturing.zip', 'gerbers.zip', 'bom.csv', 'cpl.csv',
                'drc.json', 'erc.json', 'checks.txt', 'design.json', 'versions.txt', 'schematic.pdf',
                'board.glb', 'nets.json'}
    if project['mode'] == 'starter':
        required.add('response.csv')
    else:
        assert 'response.csv' not in data
        assert json.loads(data['design.json']) == json.loads(project['design'])
    assert required <= data.keys(), sorted(required - data.keys())
    assert data['board.glb'].startswith(b'glTF')
    assert data['schematic.pdf'].startswith(b'%PDF-')
    for key in ('violations', 'unconnected_items', 'schematic_parity'):
        assert json.loads(data['drc.json'])[key] == []
    assert all(not sheet['violations'] for sheet in json.loads(data['erc.json'])['sheets'])
    with zipfile.ZipFile(io.BytesIO(data['manufacturing.zip'])) as package:
        for name in ('bom.csv', 'cpl.csv', 'gerbers.zip'):
            assert package.read(name) == data[name], name
        if 'bare-board.zip' in data:
            layers = [name for name in package.namelist() if name.startswith('gerbers/')]
            drills = [name for name in package.namelist() if name.startswith('drill/') and name.endswith('.drl')]
            assert len(layers) == 9 and len(drills) == 2
            with zipfile.ZipFile(io.BytesIO(data['bare-board.zip'])) as bare:
                assert sorted(bare.namelist()) == sorted(Path(name).name for name in layers + drills)
                for name in layers + drills:
                    assert bare.read(Path(name).name) == package.read(name), name
    if 'all-files.zip' in data:
        with zipfile.ZipFile(io.BytesIO(data['all-files.zip'])) as all_files:
            assert set(all_files.namelist()) == set(data) - {'all-files.zip'}
            assert all(all_files.read(name) == data[name] for name in all_files.namelist())
    print(f'Checked all {len(files)} downloads against their saved hashes.', flush=True)
    return data


def check_extracted_project(app, output, data):
    """Reopen the actual download in a fresh, read-only KiCad sandbox."""
    sys.path.insert(0, str(app / 'src'))
    try:
        from agent_ee import checks, native_run
    finally:
        sys.path.pop(0)
    assert Path(native_run.__file__).resolve().is_relative_to(app / 'src')
    folder = output / 'Reopened board'
    folder.mkdir()
    with zipfile.ZipFile(io.BytesIO(data['kicad-project.zip'])) as project:
        project.extractall(folder)
    (pro,) = folder.rglob('*.kicad_pro')
    stem = Path('/candidate') / pro.relative_to(folder)
    commands = {
        'erc': ['kicad-cli', 'sch', 'erc', '--format', 'json', '--severity-all', '--units', 'mm',
                '-o', '/work/erc.json', str(stem.with_suffix('.kicad_sch'))],
        'drc': native_run.drc_argv(stem.with_suffix('.kicad_pcb'), '/work/drc.json',
                                   parity=True, refill=True, units='mm'),
    }
    for kind, command in commands.items():
        work = output / ('reopened-' + kind)
        execution = native_run.run(native_run.Intent(kind, command, timeout=180, log_bytes=4 * 1024 * 1024),
                                   inputs=folder, work=work)
        console = (execution.stdout + execution.stderr).decode(errors='replace')
        assert execution['execution'] == 'ok' and execution['exit_code'] == 0, (kind, console[-500:])
        report = json.loads((work / (kind + '.json')).read_text())
        assert report['kicad_version'] == json.loads(data[kind + '.json'])['kicad_version']
        if kind == 'erc':
            assert len(report['sheets']) == 1 and not report['sheets'][0]['violations'], report
        else:
            assert not checks.PARITY_SKIP_RE.search(console), console
            for key in ('violations', 'unconnected_items', 'schematic_parity'):
                assert report[key] == [], report[key]
    print('Extracted project passed fresh ERC, zone refill, DRC and schematic parity.', flush=True)


def inspect(page, project, output):
    def shot(name):
        assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1'), name
        page.screenshot(path=output / (name + '.png'), full_page=True)

    def view(name):
        page.locator(f'[data-view="{name}"]').click()
        page.locator('#media[data-ready=true]').wait_for()

    page.locator('#media[data-ready=true]').wait_for()
    summary, stages = page.locator('#progress summary'), page.locator('#stages')
    expect(stages).to_be_visible()
    summary.click()
    expect(stages).to_be_hidden()
    summary.click()
    expect(stages).to_be_visible()
    for name in ('perspective', 'front', 'back', 'schematic', 'copper_front', 'copper_back'):
        view(name)
        assert page.locator('#scene img').evaluate('e => e.complete && e.naturalWidth > 100')
        if name == 'schematic':
            assert page.locator('#scene img').evaluate('e => Math.max(e.naturalWidth, e.naturalHeight) < 3900')
        elif name in ('perspective', 'front', 'back'):
            assert page.locator('#scene img').evaluate("""img => {
                const sheet = document.createElement('canvas')
                const w = sheet.width = img.naturalWidth, h = sheet.height = img.naturalHeight
                const ctx = sheet.getContext('2d')
                ctx.drawImage(img, 0, 0)
                const pixels = ctx.getImageData(0, 0, w, h).data
                const solid = (x, y) => pixels[4 * (y * w + x) + 3] > 127
                for (let x = 0; x < w; x++) if (solid(x, 0) || solid(x, h-1)) return false
                for (let y = 0; y < h; y++) if (solid(0, y) || solid(w-1, y)) return false
                return pixels.some((p, i) => i % 4 === 3 && p > 127)
            }"""), f'Empty or clipped {name} render'
        shot(name)
    view('model')
    page.locator('#scene canvas').wait_for()
    viewport = page.locator('#viewport')
    viewport.press('ArrowRight')
    viewport.press('+')
    shot('model-zoom')
    viewport.press('f')
    picture = download(page, page.locator('#snapshot'), filename='board-view.png')
    assert picture.startswith(b'\x89PNG')
    (output / 'snapshot.png').write_bytes(picture)
    shot('model')
    for _ in range(7):
        viewport.press('ArrowDown')
    underside = download(page, page.locator('#snapshot'), filename='board-view.png')
    assert underside.startswith(b'\x89PNG') and underside != picture
    (output / 'underside.png').write_bytes(underside)
    shot('model-back')
    view('nets')
    metrics = {row['label']: row['value'] for row in project['output']['metrics']}
    assert page.locator('#net-length').inner_text() == metrics['Track length']
    assert page.locator('#net-vias').inner_text() == str(metrics['Vias'])
    page.locator('#net-search').fill('R1')
    expect(page.locator('#net-note')).to_contain_text('R1')
    page.locator('#net-layers button').last.click()
    expect(page.locator('#net-note')).to_contain_text('hidden layers')
    shot('selected-net')
    page.locator('#net-reset').click()
    page.set_viewport_size({'width': 390, 'height': 844})
    expect(stages).to_be_hidden()
    summary.click()
    expect(stages).to_be_visible()
    summary.click()
    expect(stages).to_be_hidden()
    shot('nets-phone')
    page.set_viewport_size({'width': 1440, 'height': 960})
    for tab in ('parts', 'checks', 'inputs'):
        page.locator(f'[data-tab="{tab}"]').click()
        shot(tab)
        if tab == 'checks' and project['output'].get('fit'):
            page.locator('#pin-fit > summary').click()
            fit = project['output']['fit']
            expect(page.locator('#pin-fit')).to_contain_text(fit['summary'])
            shot('fit')
            page.set_viewport_size({'width': 390, 'height': 844})
            shot('fit-phone')
            page.set_viewport_size({'width': 1440, 'height': 960})
    if project['mode'] == 'starter':
        page.locator('[data-tab="signal"]').click()
        shot('signal')
        check_signal(page, project)
    else:
        expect(page.locator('[data-tab="signal"]')).to_be_hidden()
        expect(page.locator('#submitted')).to_be_hidden()
    data = verify_files(page, project)
    shot('files')
    return data


def check_signal(page, project):
    probe = page.locator('.trace svg')
    probe.press('End')
    samples = project['output']['response']['samples']
    expect(probe).to_have_attribute('aria-valuenow', str(len(samples) - 1))
    probe.press('Home')
    expect(probe).to_have_attribute('aria-valuenow', '0')
    probe.press('ArrowRight')
    expect(probe).to_have_attribute('aria-valuenow', '1')
    probe.click()
    assert 1 < int(probe.get_attribute('aria-valuenow')) < len(samples) - 1


def check_inspection(browser, output, data, *, transient):
    """Read the downloaded file without Studio, a workspace or any network access."""
    report = output / 'inspection.html'
    report.write_bytes(data)
    page = browser.new_page(offline=True)
    requested = []
    page.on('request', lambda request: requested.append(request.url))
    page.goto(report.resolve().as_uri())
    expect(page.locator('img')).to_have_count(6)
    expect(page.locator('main')).to_contain_text('Check results')
    expect(page.locator('h3', has_text='Physical checks to plan')).to_be_visible()
    if transient:
        expect(page.locator('main')).to_contain_text('Simulated step response')
        expect(page.locator('figcaption', has_text='ngspice')).to_contain_text('unloaded')
    else:
        expect(page.locator('main')).not_to_contain_text('Simulated step response')
    assert page.locator('img').evaluate_all(
        'items => items.every(i => i.src.startsWith("data:image/png;base64,") && i.naturalWidth > 0)')
    for width in (390, 1180):
        page.set_viewport_size({'width': width, 'height': 820})
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        page.screenshot(path=output / f'inspection-{width}.png', full_page=True)
    page.pdf(path=output / 'inspection.pdf', prefer_css_page_size=True, print_background=True)
    page.locator('summary').click()
    expect(page.locator('pre')).to_be_visible()
    expect(page.locator('pre')).to_contain_text('Placement search ran')
    assert requested == [report.resolve().as_uri()], requested
    page.close()


def start_oscillator(page, output):
    page.locator('[data-mode="design"]').click()
    page.get_by_role('button', name='Try 555 oscillator').click()
    for heading in ('Components', 'Connections'):
        summary = page.locator('#design-info summary', has_text=heading)
        summary.focus()
        page.keyboard.press('Enter')
        listing = page.locator('#design-info details[open] dl')
        listing.wait_for()
        page.keyboard.press('Tab')
        expect(listing).to_be_focused()
        page.keyboard.press('End')
        page.wait_for_function("""() => {
            const list = document.querySelector('#design-info details[open] dl');
            return list.scrollTop > 0 && list.scrollHeight - list.clientHeight - list.scrollTop < 2;
        }""")
        expect(listing.locator('div').last).to_be_in_viewport()
        summary.focus()
        page.keyboard.press('Enter')
        expect(listing).to_be_hidden()
    page.locator('#start').click(timeout=160000)
    search = page.locator('#declared-search')
    search.fill('output')
    expect(page.locator('#declared-detail')).to_contain_text('U1.3')
    # A real status poll must not recreate the controls or reset the selection.
    key = urlsplit(page.url).fragment.split('/')[-1]
    page.wait_for_event('response', predicate=lambda response: response.url.endswith('/api/jobs/' + key))
    expect(search).to_be_focused()
    expect(search).to_have_value('output')
    page.locator('#declared-detail [data-part="U1"]').click()
    expect(page.locator('#declared-detail')).to_contain_text('NE555')
    # Keep a linked part selected across layout changes, including phone rotation.
    initial = page.viewport_size
    for size in (dict(width=390, height=844), dict(width=844, height=390),
                 dict(width=320, height=730), initial):
        page.set_viewport_size(size)
        page.wait_for_function("""() => {
            const selected = document.querySelector('#declared-options [data-part="U1"][aria-pressed=true]');
            if (!selected) return false;
            const box = selected.getBoundingClientRect();
            const list = selected.parentElement.getBoundingClientRect();
            return box.width > 0 && box.height > 0 &&
              box.left >= list.left - 1 && box.right <= list.right + 1 &&
              box.top >= list.top - 1 && box.bottom <= list.bottom + 1;
        }""")
    page.screenshot(path=output / 'building.png', full_page=True)
    page.locator('#declared-detail [data-net="CONTROL"]').click()
    expect(page.locator('#declared-detail')).to_contain_text('C3.1')


def check_stack(project, data, nominal):
    """Cross-check the actual files from the browser, independent of the Studio renderer."""
    assert json.loads(data['design.json'])['board']['thickness_mm'] == nominal
    measurements = {m['label']: m['value'] for m in project['output']['metrics']}
    assert measurements['Nominal thickness'] == f'{nominal:g} mm'
    with zipfile.ZipFile(io.BytesIO(data['kicad-project.zip'])) as z:
        board, = [name for name in z.namelist() if name.endswith('.kicad_pcb')]
        saved = z.read(board)
        assert float(re.search(rb'\(general\s+\(thickness\s+([0-9.]+)\)', saved)[1]) == nominal
    with zipfile.ZipFile(io.BytesIO(data['manufacturing.zip'])) as z:
        assert json.loads(z.read('manifest.json'))['board_sha256'] == hashlib.sha256(saved).hexdigest()
        assert float(json.loads(z.read('pcb_summary.json'))['board']['board_thickness'].split()[0]) == nominal
        note = z.read('ORDERING.txt').decode()
        assert f'{nominal:g} mm nominal thickness and 2 copper layers' in note
        assert Path(board).name in note and '1 oz copper' in note
        assert project['output']['ordering'] in note and 'via-treatment.txt' in note
        if project['mode'] == 'design':
            assert 'JST lists 1.6 mm' in note
            assert 'Resolve the pin fit warnings before ordering.' in note
            assert 'Select 1.2 mm' not in note
        else:
            assert f'Select {nominal:g} mm' in note
    # KiCad exports the board in metres, with Y through the substrate. The copper
    # position bounds include both outside faces, unlike the bare core mesh.
    model = data['board.glb']
    assert model[16:20] == b'JSON'
    scene = json.loads(model[20:20 + int.from_bytes(model[12:16], 'little')])
    copper, = [m for m in scene['meshes'] if m.get('name', '').endswith('_copper')]
    bounds = [scene['accessors'][p['attributes']['POSITION']] for p in copper['primitives']]
    span = 1000 * (max(b['max'][1] for b in bounds) - min(b['min'][1] for b in bounds))
    assert abs(span - nominal) < 0.00002, (span, nominal)
    print(f'{nominal:g} mm in the design, saved PCB, fabrication package and model.', flush=True)


def exercise(app, output, existing, oscillator, thickness_mm=None):
    output.mkdir(mode=0o700, parents=True)
    release = json.loads((app / 'RELEASE.json').read_text())
    for binary in (app / 'build/placement-engine/agent-ee-placement',
                   app / 'crates/kicad-route/rust-engine/target/release/kicad-route-engine'):
        assert os.access(binary, os.X_OK) and not binary.is_symlink(), binary
        assert hashlib.sha256(binary.read_bytes()).hexdigest() == release['engines'][binary.name], binary
    errors, external = [], []
    with launch(app, output, existing) as url, sync_playwright() as driver:
        browser = driver.chromium.launch()
        print('Chromium', browser.version, 'agent-ee', release['version'], release['commit'], flush=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 960}, reduced_motion='reduce')
        page.set_default_timeout(60000)
        expect.set_options(timeout=60000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('request', lambda req: external.append(urlsplit(req.url).hostname)
                if urlsplit(req.url).scheme in ('http', 'https') and urlsplit(req.url).netloc != urlsplit(url).netloc
                else None)
        page.goto(url)
        if oscillator:
            start_oscillator(page, output)
        elif not existing:
            page.locator('#drawing svg').wait_for()
            page.locator('#tools .dot[data-ok=true], #tools .dot[data-ok=false]').wait_for(timeout=160000)
            page.locator('#tools').click()
            page.locator('dialog[open]').wait_for()
            page.screenshot(path=output / 'toolchain.png', full_page=True)
            page.keyboard.press('Escape')
            expect(page.locator('#start')).to_be_enabled()
            page.locator('#choose-cutoff').click()
            page.locator('#target-hz').fill('1e9')
            expect(page.locator('#apply-cutoff')).to_be_disabled()
            page.locator('#target-hz').fill('1000')
            expect(page.locator('#match')).to_contain_text('1,600 Ω')
            page.locator('#series').select_option('integer')
            expect(page.locator('#match')).to_contain_text('1,592 Ω')
            page.locator('#apply-cutoff').click()
            expect(page.locator('#value-resistance_ohm')).to_have_value('1592')
            page.locator('#defaults').click()
            expect(page.locator('#value-resistance_ohm')).to_have_value('10000')
            page.locator('[data-mode="design"]').click()
            page.locator('#design-info .design-facts').wait_for()
            page.get_by_role('button', name='Try 555 oscillator').click()
            expect(page.locator('#name')).to_have_value('555 oscillator')
            timer = json.loads(page.locator('#source').input_value())
            assert timer['assembly'] == 'hand' and timer['parts']['U1']['value'] == 'NE555'
            assert all('lcsc' not in part for part in timer['parts'].values())
            expect(page.locator('#start')).to_be_enabled()
            page.locator('#source').fill('{"missing": }')
            expect(page.locator('#start')).to_be_disabled()
            page.get_by_role('button', name='Try 555 oscillator').click()
            page.get_by_role('button', name='Replace JSON').wait_for()
            page.keyboard.press('Escape')
            expect(page.locator('#source')).to_have_value('{"missing": }')
            page.locator('#use-starter').click()
            page.get_by_role('button', name='Replace JSON').click()
            expect(page.locator('#start')).to_be_enabled()
            expect(page.locator('#name')).to_have_value('RC low-pass filter')
            page.locator('[data-mode="starter"]').click()
            page.locator('#value-resistance_ohm').fill('22000')
            page.locator('#value-thickness_mm').select_option('1.6')
            expect(page.locator('#legend')).to_contain_text('1.6 mm')
            page.locator('[data-mode="design"]').click()
            page.locator('#design-info .design-facts').wait_for()
            parsed = json.loads(page.locator('#source').input_value())
            assert parsed['parts']['R1']['value'] == '22k'
            assert parsed['board']['thickness_mm'] == 1.6
            expect(page.locator('#design-info .design-facts')).to_contain_text('1.6 mm')
            page.locator('#defaults').click()
            expect(page.locator('#value-thickness_mm')).to_have_value('1.2')
            if thickness_mm is not None:
                page.locator('#value-thickness_mm').select_option(str(thickness_mm))
            page.locator('#name').fill('Signal filter')
            page.screenshot(path=output / 'starter.png', full_page=True)
            page.locator('#start').click()
            page.locator('#cancel').wait_for()
            page.screenshot(path=output / 'building.png', full_page=True)
        page.locator('#edit').wait_for(timeout=3_630_000)
        root = existing or (output / 'New designs' / urlsplit(page.url).fragment.split('/')[-1])
        project = json.loads((root / 'project.json').read_text())
        if project['state'] != 'complete':
            raise AssertionError(project.get('error', project['state']))
        print('Inspecting', root, flush=True)
        timer = project['mode'] == 'design'
        if not existing:
            assert project['mode'] == ('design' if oscillator else 'starter')
        data = inspect(page, project, output)
        if not existing:
            assert 'all-files.zip' in data
            assert 'bare-board.zip' in data
            check_stack(project, data, thickness_mm or 1.2)
            assert project['name'] in data['checks.txt'].decode()
            fit = project['output']['fit']
            assert len(fit['rows']) == 4
            assert 'Through-hole fit review' in data['checks.txt'].decode()
            assert 'Through-hole fit' in data['inspection.html'].decode()
            if timer:
                page.locator('#review-links [aria-controls="pin-fit"]').focus()
                page.keyboard.press('Enter')
                expect(page.locator('#pin-fit[open] > summary')).to_be_focused()
                for name in ('checks.txt', 'inspection.html', 'assembly.html'):
                    assert 'JST lists 1.6 mm' in data[name].decode()
            else:
                assert all(r['state'] == 'clear' and r['gap_mm'] > 0 for r in fit['rows'])
            for key in ('commit', 'kicad_route'):
                assert release[key] in data['versions.txt'].decode(), key
            for binary, checksum in release['engines'].items():
                assert checksum in data['versions.txt'].decode(), binary
            page.locator('[data-tab="files"]').click()
            expect(page.locator('#files')).to_contain_text(project['output']['ordering'])
            page.locator('[data-tab="summary"]').click()
            expect(page.locator('#summary')).to_contain_text(project['output']['ordering'])
            expect(page.locator('#summary')).to_contain_text(project['output']['placement_search'])
            assert download(page, page.locator('#summary a[download="bare-board.zip"]')) == data['bare-board.zip']
            assert download(page, page.locator('#summary a[download="inspection.html"]')) == data['inspection.html']
            check_inspection(browser, output, data['inspection.html'], transient=not timer)
            page.locator('[data-tab="parts"]').click()
            assert download(page, page.locator('#parts a[download="assembly.html"]')) == data['assembly.html']
            guide = browser.new_page(viewport={'width': 930, 'height': 1040})
            guide.set_content(data['assembly.html'].decode())
            expect(guide.locator('article')).to_have_count(8 if timer else 4)
            expect(guide.locator('main')).to_contain_text('R1 · 10k')
            expect(guide.locator('article .pin', has_text='Pad 1 →')).to_have_count(8 if timer else 4)
            if timer:
                expect(guide.locator('article', has_text='U1 · NE555')).to_contain_text('Pad 1 → GND')
            assert all(guide.locator('use').evaluate_all('items => items.map(item => item.getBBox().width > 0)'))
            guide.locator('input').first.check()
            guide.screenshot(path=output / 'assembly.png', full_page=True)
            guide.pdf(path=output / 'assembly.pdf', format='A4')
            guide.set_viewport_size({'width': 390, 'height': 844})
            assert guide.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
            guide.screenshot(path=output / 'assembly-phone.png', full_page=True)
            guide.close()
        page.reload()
        page.locator('#media[data-ready=true]').wait_for()
        if not existing and not timer:
            page.locator('#edit-json').click()
            page.locator('#source').wait_for()
            assert json.loads(page.locator('#source').input_value()) == json.loads(data['design.json'])
            page.go_back()
            page.locator('#media[data-ready=true]').wait_for()
        page.locator('#edit').click()
        if timer:
            expect(page.locator('#source')).to_have_value(project['design'])
        else:
            page.locator('#drawing svg').wait_for()
            if not existing:
                expect(page.locator('#value-thickness_mm')).to_have_value(str(thickness_mm or 1.2))
        assert not external, external
        assert not errors, errors
        browser.close()
    print('The board reopened after refresh and the page made only local requests.', flush=True)
    check_extracted_project(app, output, data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path)
    parser.add_argument('output', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--open', type=Path, dest='existing')
    mode.add_argument('--oscillator', action='store_true')
    mode.add_argument('--thickness-mm', type=float, choices=(1.2, 1.6))
    args = parser.parse_args()
    exercise(args.app.resolve(), args.output.resolve(), args.existing and args.existing.resolve(),
             args.oscillator, args.thickness_mm)
