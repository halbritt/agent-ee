import { $, element, localURL } from './dom.js';
import { designSummary } from './design.js';
import { hasNets, inspectNet } from './preview.js';

const tabs = document.querySelectorAll('[data-tab]');
const tab = (name) => document.querySelector('[data-tab="' + name + '"]');

function select(name) {
  for (const button of tabs) {
    const active = button.dataset.tab === name;
    button.setAttribute('aria-pressed', String(active));
    $(button.dataset.tab).hidden = !active;
  }
}

for (const button of tabs) button.onclick = () => select(button.dataset.tab);

function metricList(data) {
  const list = element('dl', '', 'metrics');
  for (const { label, value } of data) {
    const group = document.createElement('div');
    group.append(element('dt', label), element('dd', value));
    list.append(group);
  }
  return list;
}

function linkTo(file, compact = false) {
  const url = localURL(file);
  if (!url) return element('span', file.label + ' unavailable', 'error');
  const link = element('a', '', compact ? 'border' : 'file');
  link.href = url;
  link.download = file.file;
  link.title = file.file;
  link.append(element('strong', file.label));
  if (!compact) {
    link.append(element('small', file.file));
    if (file.bytes != null) {
      const bytes = file.bytes;
      const size = bytes >= 1048576 ? (bytes/1048576).toFixed(1) + ' MiB'
        : bytes > 1024 ? (bytes/1024).toFixed(1) + ' KiB' : bytes + ' B';
      link.append(element('span', size));
    }
  }
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  const use = document.createElementNS(icon.namespaceURI, 'use');
  use.setAttribute('href', '#get');
  icon.append(use);
  icon.setAttribute('aria-hidden', 'true');
  link.append(icon);
  return link;
}

function overview(job, output, files, checks) {
  const { models, metrics = [], warnings = [], physical_obligations: pending = [] } = output;
  const section = $('summary');
  section.replaceChildren();
  const unresolved = output.intent?.requirements?.filter((r) => r.unresolved?.length).length || 0;
  // Keep actionable results next to the build status even on short screens.
  const shortcuts = $('review-links');
  shortcuts.replaceChildren();
  function jump(label, destination, focus, controls = destination) {
    const link = element('button', label, 'attention');
    link.setAttribute('aria-controls', controls);
    link.onclick = () => {
      select(destination);
      const target = focus?.() || tab(destination);
      target.focus({ preventScroll: true });
      target.scrollIntoView({ block: 'start' });
    };
    shortcuts.append(link);
  }
  if (unresolved) jump(unresolved + (unresolved === 1 ? ' unresolved requirement' : ' unresolved requirements'), 'inputs');
  const hasBareBoard = files.some((file) => file.file === 'bare-board.zip');
  const downloads = files.filter((f) => f.file === 'inspection.html' ||
    (f.file.toLowerCase().endsWith('.zip') && !(hasBareBoard && f.file === 'gerbers.zip')));
  if (downloads.length) {
    const actions = element('div', '', 'archives');
    actions.append(...downloads.map((file) => linkTo(file, true)));
    section.append(actions);
    if (hasBareBoard) {
      const hint = output.ordering
        ? output.ordering + ' See ORDERING.txt in the manufacturing package.'
        : 'The manufacturing package also includes assembly files and via instructions.';
      section.append(element('p', 'Preview Bare board in a Gerber viewer. ' + hint));
    }
    if (downloads.some((f) => f.file === 'all-files.zip') && job.mode === 'prose') {
      section.append(element('p', 'The All files archive includes your original brief. Share only the files your manufacturer needs.'));
    }
  }
  if (metrics.length) section.append(metricList(metrics));
  if (output.placement_search) section.append(element('p', output.placement_search));
  const open = checks.filter((check) => check.state !== 'pass').length;
  if (open) jump(open + (open === 1 ? ' check needs review' : ' checks need review'), 'checks');
  if (output.fit?.review) {
    jump('Review pin fit', 'checks', () => {
      const report = $('pin-fit');
      report.open = true;
      return report.querySelector('summary');
    }, 'pin-fit');
  }
  if (pending.length) {
    jump(pending.length + (pending.length === 1 ? ' physical check pending' : ' physical checks pending'),
      'checks', () => $('checks').querySelector('.physical'));
  }
  if (models) {
    const note = models.present + ' of ' + models.total + ' footprints have model files available.';
    section.append(element('p', note, models.present < models.total ? 'warning' : ''));
  }
  if (warnings.length) {
    const notes = element('section', '', 'build-notes');
    notes.tabIndex = -1;
    notes.append(element('h2', 'Build notes'));
    for (const warning of warnings) notes.append(element('p', warning, 'warning'));
    section.append(notes);
    jump(warnings.length + (warnings.length === 1 ? ' build note' : ' build notes'), 'summary', () => notes);
  }
  shortcuts.hidden = !shortcuts.childElementCount;
  if (job.state === 'complete') {
    const assembly = output.assembly === 'hand' ? 'Designed for hand assembly. ' : '';
    section.append(element('p', assembly + 'Review checks, parts, fit and manufacturer requirements before ordering.'));
  } else if (job.state === 'failed' || job.state === 'cancelled') {
    section.append(element('p', 'This build stopped early. Any available files are for diagnosis only.', 'notice'));
  } else if (!section.childElementCount) {
    section.append(element('p', 'The build is running locally. Results will appear here as they become available.'));
  }
}

// Large boards can have thousands of pins or rule findings. Keep the list
// searchable and render only one page at a time.
function addFindings(section, entries, label, placeholder, render) {
  const search = document.createElement('input');
  search.type = 'search';
  search.placeholder = placeholder;
  search.setAttribute('aria-label', label);
  const list = element('ol', '');
  const more = element('button', 'Show more findings', 'border');
  const count = element('p', '');
  count.setAttribute('role', 'status');
  let matches = entries;
  function showNext() {
    const offset = list.childElementCount;
    for (const entry of matches.slice(offset, offset + 40)) list.append(render(entry));
    count.textContent = 'Showing ' + list.childElementCount + ' of ' + matches.length;
    more.hidden = list.childElementCount === matches.length;
  }
  search.oninput = () => {
    const query = search.value.toLowerCase().trim();
    matches = entries.filter((item) => item.text.includes(query));
    list.replaceChildren();
    showNext();
  };
  more.onclick = showNext;
  section.append(search, count, list, more);
  showNext();
}

function nativeFindings(kind, raw, coordinates) {
  const erc = kind === 'erc';
  const groups = erc
    ? raw.sheets.map((sheet) => ['Sheet ' + sheet.path, sheet.violations])
    : [['Board rules', raw.violations], ['Open connections', raw.unconnected_items],
       ['Schematic parity', raw.schematic_parity]];
  const scale = erc ? (coordinates?.status === 'trusted' ? coordinates.scale : null) : 1;
  const located = raw.coordinate_units === 'mm' && Number.isFinite(scale) && scale > 0;
  const findings = groups.flatMap(([group, rows]) => rows.map((row) => {
    const items = (row.items || []).map((item) => {
      const pos = item.pos;
      let detail = item.description || item.uuid || 'Unnamed item';
      if (located && Number.isFinite(pos?.x) && Number.isFinite(pos?.y)) {
        const mm = (v) => Number((v * scale).toFixed(6));
        detail += ' · X ' + mm(pos.x) + ' mm, Y ' + mm(pos.y) + ' mm';
      }
      const at = !erc && located && Number.isFinite(pos?.x) && Number.isFinite(pos?.y) ? [pos.x, pos.y] : null;
      return { detail, at, itemLabel: item.description };
    });
    const text = [group, row.severity, row.type, row.description, ...items.map((item) => item.detail)].join(' ').toLowerCase();
    return { group, row, items, text };
  }));
  const section = element('div', '', 'findings');
  section.append(element('p', 'KiCad ' + (raw.kicad_version || '') + ' · ' + findings.length +
    (findings.length === 1 ? ' finding' : ' findings') + ', including any waivers.'));
  if (!located && findings.length) {
    section.append(element('p', 'Item positions unavailable. ' +
      (coordinates?.reason || 'The coordinate scale could not be verified.'), 'warning'));
  }
  if (coordinates?.limitation) section.append(element('p', coordinates.limitation, 'warning'));
  if (findings.length) {
    const label = 'Filter ' + kind.toUpperCase() + ' findings';
    addFindings(section, findings, label, 'Filter by reference, rule or severity', ({ group, row, items }) => {
      const line = element('li', '', 'check');
      const severity = element('span', row.severity || 'Unknown', 'state');
      severity.dataset.state = row.severity === 'error' ? 'fail' : 'warning';
      line.append(element('strong', row.description || row.type), severity,
        element('small', group + (row.type ? ' · ' + row.type : '')));
      for (const { detail, at, itemLabel } of items) {
        const description = element('p', detail);
        if (at && hasNets()) {
          const locate = element('button', 'Locate on board', 'net-link');
          locate.onclick = () => inspectNet({ at, reason: row.description || row.type, itemLabel });
          description.append(' ', locate);
        }
        line.append(description);
      }
      return line;
    });
  }
  if (raw.ignored_checks?.length) {
    const omitted = element('details', '');
    omitted.append(element('summary', 'Ignored by KiCad (' + raw.ignored_checks.length + ')'));
    for (const rule of raw.ignored_checks) omitted.append(element('p', rule.description || rule.key));
    section.append(omitted);
  }
  return section;
}

function nativeReport(file, kind, coordinates) {
  const details = element('details', '', 'native check-detail');
  const body = element('div', '');
  const title = kind === 'erc' ? 'Schematic findings (ERC)' : 'Board findings (DRC)';
  details.append(element('summary', title), body);
  details.ontoggle = async () => {
    if (!details.open || details.dataset.loaded) return;
    details.dataset.loaded = 'true';
    body.textContent = 'Reading ' + file.file + '…';
    try {
      const response = await fetch(localURL(file), { cache: 'no-store', signal: AbortSignal.timeout(30000) });
      if (!response.ok) throw new Error();
      body.replaceChildren(nativeFindings(kind, await response.json(), coordinates), linkTo(file, true));
    } catch {
      delete details.dataset.loaded;
      body.replaceChildren(element('p', 'Could not read ' + file.file +
        '. Reopen this section to retry or rebuild the board to update the report.', 'error'));
    }
  };
  return details;
}

function pinReport(fit) {
  const details = element('details', '', 'check-detail');
  details.id = 'pin-fit';
  details.append(element('summary', 'Pin clearance and board thickness'), element('p', fit.summary));
  for (const note of fit.notes || []) details.append(element('p', note));
  const rows = fit.rows || [];
  if (!rows.length) return details;
  details.append(element('p', 'A negative radial gap means the modeled pin overlaps the nominal hole wall.'));
  const pins = rows.map((pin) => {
    const name = (pin.ref || 'Unlabeled part') + ' pin ' + (pin.pin || '—');
    const text = [name, pin.ref + '.' + pin.pin, pin.state, pin.detail].join(' ').toLowerCase();
    return { pin, name, text };
  });
  function render({ pin, name }) {
    const line = element('li', '', 'check');
    const state = element('span', pin.state, 'state');
    if (pin.state !== 'clear') state.dataset.state = 'warning';
    const hole = Number.isFinite(pin.hole_mm) ? pin.hole_mm + ' mm' : 'unknown';
    const gap = Number.isFinite(pin.gap_mm) ? pin.gap_mm + ' mm' : 'unmeasured';
    line.append(element('strong', name), state, element('p', 'Nominal drill ' + hole + ' · Radial gap ' + gap));
    if (pin.detail) line.append(element('p', pin.detail));
    return line;
  }
  if (pins.length > 8) {
    addFindings(details, pins, 'Filter pins', 'Filter by reference, pin or state', render);
  } else {
    const list = element('ol', '');
    list.append(...pins.map(render));
    details.append(list);
  }
  return details;
}

function checkList(checks, files, coordinates, pending = [], fit) {
  const labels = { pass: 'Passed', fail: 'Failed', warning: 'Warning', unknown: 'Unknown' };
  $('checks').replaceChildren();
  for (const check of checks) {
    const row = element('div', '', 'check');
    const state = element('span', labels[check.state] || 'Unknown', 'state');
    state.dataset.state = check.state;
    row.append(element('strong', check.label), state);
    if (check.detail) row.append(element('p', check.detail));
    $('checks').append(row);
  }
  if (!checks.length) $('checks').append(element('p', 'No checks have been reported.'));
  for (const kind of ['erc', 'drc']) {
    const file = files.find((item) => item.file === kind + '.json');
    if (localURL(file)) $('checks').append(nativeReport(file, kind, kind === 'erc' ? coordinates : null));
  }
  if (fit) $('checks').append(pinReport(fit));
  const report = files.find((item) => item.file === 'checks.txt');
  if (report) $('checks').append(linkTo(report));
  if (pending.length) {
    const section = element('section', '', 'physical');
    section.tabIndex = -1;
    section.append(element('h2', 'Physical checks to plan'));
    for (const test of pending) {
      const row = element('div', '', 'check');
      row.append(element('strong', test.criterion || test.id), element('span', 'Pending', 'state'));
      if (test.procedure) row.append(element('p', test.procedure));
      section.append(row);
    }
    $('checks').append(section);
  }
}

function fileList(files, ordering) {
  const labels = {
    project: 'KiCad project', fabrication: 'Manufacturing',
    inspection: 'Inspection', reports: 'Reports',
  };
  $('files').replaceChildren();
  for (const key of new Set([...Object.keys(labels), ...files.map((file) => file.group)])) {
    const group = files.filter((file) => file.group === key);
    if (!group.length) continue;
    const list = element('div', '', 'downloads');
    list.append(element('h2', labels[key] || 'Other files'));
    if (group.some((item) => item.file === 'bare-board.zip')) {
      if (ordering) list.append(element('p', ordering + ' See ORDERING.txt in manufacturing.zip.'));
      list.append(element('p', 'For the board outline, layers and drills, use bare-board.zip. The drill maps in gerbers.zip can extend past the outline. Read via-treatment.txt in manufacturing.zip before ordering.'));
    }
    for (const file of group) list.append(linkTo(file));
    $('files').append(list);
  }
  if (!files.length) $('files').append(element('p', 'No files are available for this build yet.'));
}

// A transient sweep has nonuniform timesteps. Snap to a plotted pair, including
// either endpoint, so every readout has a corresponding row in the simulator CSV.
function traceCursor(chart, samples, x, y, end, initial) {
  const svg = chart.querySelector('svg');
  const cursor = svg.querySelector('.cursor');
  const readout = element('strong', '');
  const caption = element('div', '', 'probe');
  caption.append(readout, element('span', 'Drag or use ← → to inspect samples'));
  chart.append(caption);
  const last = samples.length - 1;
  let index = 0;
  function select(value) {
    index = Math.min(last, Math.max(0, value));
    const [t, v] = samples[index];
    const digits = (n) => Number(n.toPrecision(6));
    const text = digits(t) + ' ms · ' + digits(v) + ' V';
    readout.textContent = text;
    svg.setAttribute('aria-valuenow', String(index));
    svg.setAttribute('aria-valuetext', text);
    cursor.setAttribute('transform', 'translate(' + x(t) + ' 0)');
    cursor.querySelector('circle').setAttribute('cy', y(v));
  }
  function nearest(time) {
    let lo = 0, hi = last;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (samples[mid][0] < time) lo = mid + 1;
      else hi = mid;
    }
    if (lo && time - samples[lo - 1][0] <= samples[lo][0] - time) lo--;
    select(lo);
  }
  function point(event) {
    const matrix = svg.getScreenCTM();
    if (!matrix) return;
    const pos = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
    nearest(end * (pos.x - x(0)) / (x(end) - x(0)));
  }
  svg.addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || !event.isPrimary) return;
    svg.setPointerCapture(event.pointerId);
    point(event);
  });
  svg.addEventListener('pointermove', (event) => {
    if (svg.hasPointerCapture(event.pointerId)) point(event);
  });
  svg.addEventListener('keydown', (event) => {
    const delta = Math.max(1, Math.round(last / 10));
    const positions = {
      ArrowLeft: index - 1, ArrowDown: index - 1, ArrowRight: index + 1, ArrowUp: index + 1,
      Home: 0, End: last, PageUp: index + delta, PageDown: index - delta,
    };
    if (!Object.hasOwn(positions, event.key)) return;
    event.preventDefault();
    select(positions[event.key]);
  });
  nearest(initial);
}

// Plot exported simulator samples without fitting an ideal curve to the data.
function simulation(response) {
  const { step_v, output_net, samples, measurements = [] } = response;
  const times = samples.map(([t]) => t), volts = samples.map(([,v]) => v);
  const end = Math.max(...times);
  const lower = Math.min(0, ...volts), upper = Math.max(step_v, ...volts);
  if (!(end > 0 && upper > lower)) return;
  const x = (time) => 78 + 530 * time / end;
  const y = (voltage) => 186 - 162 * (voltage - lower) / (upper - lower);
  const digits = (value) => Number(value.toPrecision(4));
  const marks = [0, .25, .5, .75, 1].map((f) => {
    const time = f * end, v = lower + f * (upper - lower);
    const minor = f === .25 || f === .75;
    const voltage = digits(v) + ' V';
    const fitLabel = voltage.length > 7 ? 'textLength="64" lengthAdjust="spacingAndGlyphs"' : '';
    const labelClass = voltage.length === 6 ? 'six' : voltage.length === 7 ? 'seven' : '';
    return `<g class="${minor ? 'minor-mark' : 'major-mark'}">
      <path class="axis" d="M${x(time)} 24V186M78 ${y(v)}H608"/>
      <text x="${x(time)}" y="215" class="${f === 1 ? 'end-time' : 'time'}">${digits(time)} ms</text>
      <text x="68" y="${y(v)+5}" class="voltage ${labelClass}" ${fitLabel}>${voltage}</text>
    </g>`;
  });
  const points = samples.map(([t, v]) => x(t).toFixed(2) + ',' + y(v).toFixed(2)).join(' ');
  const probes = measurements.map((m) =>
    `<circle cx="${x(m.at_ms)}" cy="${y(m.measured)}" r="5" fill="currentColor"/>`);
  const chart = element('div', '', 'trace');
  chart.innerHTML = `<svg role="slider" tabindex="0" viewBox="0 0 660 230"
    aria-label="Simulated voltage sample over time" aria-valuemin="0" aria-valuemax="${samples.length - 1}">
    ${marks.join('')}
    <polyline points="${points}" fill="none" stroke="currentColor" stroke-width="3"/>
    ${probes.join('')}
    <g class="cursor" stroke="#984d03" stroke-width="2.5" fill="white">
      <path d="M0 24 V186" stroke-dasharray="4 3"/><circle r="7"/>
    </g>
  </svg>`;
  traceCursor(chart, samples, x, y, end, measurements[0]?.at_ms ?? end / 2);
  $('signal').replaceChildren(element('h2', 'ngspice step response'),
    element('p', 'Input step ' + step_v + ' V · Output net ' + output_net), chart);
  for (const m of measurements) {
    const row = element('div', '', 'check');
    row.append(element('strong', digits(m.measured) + ' V at ' + digits(m.at_ms) + ' ms'));
    if (typeof m.within_limits === 'boolean') {
      const status = element('span', m.within_limits ? 'Within limits' : 'Outside limits', 'state');
      status.dataset.state = m.within_limits ? 'pass' : 'fail';
      row.append(status);
    }
    const limits = [];
    if (m.min != null) limits.push('min ' + m.min + ' V');
    if (m.max != null) limits.push('max ' + m.max + ' V');
    if (limits.length) row.append(element('p', limits.join(' · ')));
    $('signal').append(row);
  }
  $('signal').append(element('p', 'Unloaded simulation. Check real source impedance, load, tolerances and temperature on hardware.'));
}

function partsList(bom, files) {
  if (!bom.length) return;
  const fields = {
    references: 'References', quantity: 'Qty', value: 'Value', footprint: 'Footprint',
    manufacturer: 'Manufacturer', part_number: 'Part number', supplier_code: 'Supplier code',
  };
  const columns = Object.keys(fields).filter((key) => bom.some((part) => part[key]));
  const search = document.createElement('input');
  search.type = 'search';
  search.placeholder = 'Find a reference, value or footprint';
  search.setAttribute('aria-label', 'Filter parts');
  const scroll = element('div', '', 'table-scroll');
  const table = document.createElement('table');
  const heading = table.createTHead().insertRow();
  for (const key of columns) heading.append(element('th', fields[key]));
  const body = table.createTBody();
  const empty = element('p', 'No parts match this filter.');
  empty.hidden = true;
  const rows = bom.map((part) => {
    const row = body.insertRow();
    const text = columns.map((key) => part[key] || '—');
    for (const [index, value] of text.entries()) {
      const cell = row.insertCell();
      if (columns[index] === 'references' && part.references && hasNets()) {
        for (const ref of part.references.split(/[,\s]+/).filter(Boolean)) {
          const link = element('button', ref, 'net-link');
          link.title = 'Locate ' + ref + ' on the board';
          link.setAttribute('aria-label', link.title);
          link.onclick = () => inspectNet({ ref });
          cell.append(link, ' ');
        }
      } else cell.textContent = value;
    }
    return { row, search: text.join(' ').toLowerCase() };
  });
  search.oninput = () => {
    const query = search.value.trim().toLowerCase();
    for (const item of rows) item.row.hidden = !item.search.includes(query);
    empty.hidden = rows.some((item) => !item.row.hidden);
  };
  scroll.append(table);
  const guide = files.find(item => item.file === 'assembly.html');
  const controls = element('div', '', 'parts-tools');
  controls.append(search);
  if (guide) controls.append(linkTo(guide, true));
  const hint = element('p', (hasNets() ? 'Select a reference to locate its pads. ' : '') +
    'For parts without a silkscreen label, check F.Fab or B.Fab in KiCad.');
  $('parts').replaceChildren(controls, hint, scroll, empty);
}

function inputs(job, starter) {
  const intent = job.output?.intent;
  const panel = $('inputs');
  if (job.mode === 'design') {
    panel.replaceChildren(element('h2', 'Local design'));
    try {
      panel.append(...designSummary(JSON.parse(job.design)));
    } catch {
      panel.append(element('p', 'Could not read the saved JSON.', 'warning'));
    }
    const raw = element('details', '', 'design-list');
    const payload = element('pre', job.design);
    payload.tabIndex = 0;
    raw.append(element('summary', 'Design JSON'), payload);
    panel.append(raw);
    return;
  }
  panel.replaceChildren(element('h2', job.mode === 'prose' ? 'Design brief' : starter.title));
  if (job.mode === 'prose') {
    const brief = element('p', job.requirements, 'brief');
    if (!intent) {
      panel.append(brief);
      return;
    }
    const original = element('details', '', 'native check-detail');
    original.append(element('summary', 'Original text'), brief);
    panel.append(original);
    if (intent.requirements?.length) {
      panel.append(element('p', 'Quotes link requirements to design fields. Check the circuit separately for electrical correctness.'));
      for (const requirement of intent.requirements) {
        const row = element('details', '', 'requirement');
        row.append(element('summary', requirement.text));
        for (const path of requirement.fields || []) row.append(element('code', path));
        for (const detail of requirement.unresolved || []) {
          row.open = true;
          row.append(element('p', 'Unresolved · ' + detail, 'warning'));
        }
        if (!row.querySelector('code, p')) row.append(element('p', 'No design field linked.'));
        panel.append(row);
      }
    }
    if (intent.choices?.length) {
      const choices = element('details', '', 'native check-detail');
      choices.append(element('summary', 'Choices made during generation (' + intent.choices.length + ')'));
      for (const choice of intent.choices) choices.append(element('p', choice));
      panel.append(choices);
    }
    return;
  }
  const fields = starter.fields.map(({ id, label, unit, options, default: fallback }) => {
    const value = job.values[id] ?? (id === 'thickness_mm' ? fallback : undefined);
    const option = options?.find((o) => String(o.value) === String(value));
    return { label, value: option?.label || (value != null ? value + ' ' + (unit || '') : '—') };
  });
  $('inputs').append(metricList(fields));
}

let previous;
export function renderReport(job, starter, fresh) {
  $('results').hidden = false;
  if (fresh) select('summary');
  // Suppress duplicate DOM updates from the status poll during a build.
  const key = JSON.stringify([job.state, job.output]);
  if (!fresh && previous === key) return;
  previous = key;
  if (fresh || job.output?.intent) inputs(job, starter);
  const output = job.output || {};
  const { checks = [], files = [], bom = [] } = output;
  const signal = output.response;
  const showSignal = signal?.samples?.length > 1;
  tab('signal').hidden = !showSignal;
  if (showSignal) simulation(signal);
  else if (!$('signal').hidden) select('summary');
  const showParts = bom.length > 0;
  if (!showParts && !$('parts').hidden) select('summary');
  tab('parts').hidden = !showParts;
  tab('files').textContent = files.length ? 'Files (' + files.length + ')' : 'Files';
  overview(job, output, files, checks);
  checkList(checks, files, output.erc_coordinates, output.physical_obligations, output.fit);
  partsList(bom, files);
  fileList(files, output.ordering);
}
