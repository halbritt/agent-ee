import { $, element, save } from './dom.js';

const limit = 128 * 1024;
const entries = (value) => value && typeof value === 'object' && !Array.isArray(value) ? Object.entries(value) : [];

function designFacts(board, partCount, netCount) {
  const size = Number.isFinite(board?.width_mm) && Number.isFinite(board?.height_mm)
    ? board.width_mm + ' × ' + board.height_mm + ' mm' : '—';
  const facts = element('dl', '', 'design-facts');
  const layers = Number.isFinite(board?.copper_layers) ? board.copper_layers : '—';
  const thickness = Number.isFinite(board?.thickness_mm) ? board.thickness_mm + ' mm' : '—';
  for (const [label, value] of [
    ['Board size', size], ['Nominal thickness', thickness], ['Layers', layers], ['Parts', partCount], ['Nets', netCount],
  ]) {
    const row = document.createElement('div');
    row.append(element('dt', label), element('dd', value));
    facts.append(row);
  }
  return facts;
}

// This is a reading aid for the original JSON. Only the compiler can validate
// the complete design. Never submit a re-serialized version of an edited file.
export function designSummary(design) {
  const parts = entries(design?.parts), nets = entries(design?.nets);
  const sections = [designFacts(design?.board, parts.length, nets.length)];
  for (const [heading, items] of [['Components', parts], ['Connections', nets]]) {
    if (!items.length) continue;
    const details = element('details', '', 'design-list');
    const summary = element('summary', heading);
    summary.append(' ', element('span', items.length.toLocaleString(), 'item-count'));
    details.append(summary);
    details.ontoggle = () => {
      if (!details.open || details.querySelector('dl')) return;
      const list = document.createElement('dl');
      list.tabIndex = 0;
      list.setAttribute('aria-label', heading);
      for (const [key, value] of items) {
        const row = document.createElement('div');
        const labels = items === parts ? [value?.value, value?.footprint] : Array.isArray(value) ? value : [];
        const text = labels.filter((label) => typeof label === 'string').join(' · ');
        row.append(element('dt', key), element('dd', text || '—'));
        list.append(row);
      }
      details.append(list);
    };
    sections.push(details);
  }
  return sections;
}

// Index only declarations in the original input. A pin is never inferred from
// the footprint, and explicit no-connects belong solely to the component.
export function declaredConnections(design) {
  const parts = new Map(), nets = new Map();
  for (const [name, part] of entries(design?.parts)) {
    parts.set(name, { name, value: part?.value, footprint: part?.footprint, pins: [] });
  }
  function addPins(net, terminals) {
    if (!Array.isArray(terminals)) return;
    for (const terminal of terminals) {
      if (typeof terminal !== 'string') continue;
      const ref = terminal.split('.', 1)[0];
      const pin = { terminal, ref, net, value: parts.get(ref)?.value };
      parts.get(ref)?.pins.push(pin);
      nets.get(net)?.pins.push(pin);
    }
  }
  for (const [name, terminals] of entries(design?.nets)) {
    nets.set(name, { name, pins: [] });
    addPins(name, terminals);
  }
  addPins(null, design?.no_connects);
  const order = new Intl.Collator('en', { numeric: true });
  for (const part of parts.values()) part.pins.sort((a, b) => order.compare(a.terminal, b.terminal));
  return { parts, nets };
}

export function matchingConnections(items, search) {
  const term = search.trim().toLowerCase();
  if (!term) return [...items.values()];
  const match = (text) => typeof text === 'string' && text.toLowerCase().includes(term);
  // A pin such as U1.1 must take precedence over a substring hit on U1.10.
  const exact = [], related = [];
  for (const item of items.values()) {
    if (item.name.toLowerCase() === term || item.pins.some((pin) => pin.terminal.toLowerCase() === term)) {
      exact.push(item);
    } else if (match(item.name) || match(item.value)
      || item.pins.some((pin) => match(pin.terminal) || match(pin.net) || match(pin.value))) {
      related.push(item);
    }
  }
  return exact.concat(related);
}

// The same control is a vertical list on desktop and a strip on phones.
// Keep the active item in view without scrolling the whole page away from
// the pin details. A resize can reset the list's scroll position.
function revealSelected() {
  const options = $('declared-options');
  if (!options.clientWidth) return;
  const selected = options.querySelector('[aria-pressed="true"]');
  if (!selected) return;
  const box = selected.getBoundingClientRect(), frame = options.getBoundingClientRect();
  options.scrollBy({
    left: box.left - frame.left + (box.width - options.clientWidth) / 2,
    top: box.top - frame.top + (box.height - options.clientHeight) / 2,
    behavior: 'instant',
  });
}

function explore(design) {
  const index = declaredConnections(design);
  $('declared-facts').replaceChildren(designFacts(design.board, index.parts.size, index.nets.size));
  const modes = $('declared-modes'), search = $('declared-search');
  const options = $('declared-options'), detail = $('declared-detail');
  let kind = 'nets', selected;

  function select(button, item) {
    if (selected) {
      selected.setAttribute('aria-pressed', 'false');
      selected.tabIndex = -1;
    }
    selected = button;
    selected.tabIndex = 0;
    selected.setAttribute('aria-pressed', 'true');
    const net = kind === 'nets';
    const title = (net ? 'Net ' : 'Component ') + item.name;
    const count = item.pins.length + (item.pins.length === 1 ? ' pin' : ' pins');
    const heading = element('div', '', 'declared-heading');
    heading.append(element('h3', title), element('span', count));
    $('declared-current').textContent = title + ', ' + count;
    detail.setAttribute('aria-label', title);
    detail.replaceChildren(heading);
    if (!net) detail.append(element('p', [item.value, item.footprint].filter(Boolean).join(' · ')));
    const pins = element('ol', '', net ? 'declared-net' : 'declared-part');
    for (const pin of item.pins) {
      const target = net ? pin.ref : pin.net;
      const next = net ? 'parts' : 'nets';
      const link = index[next].has(target);
      const row = element('li', '');
      const node = element(link ? 'button' : 'span', '');
      const label = net ? pin.value || pin.ref : pin.net ?? 'No connect';
      node.append(element('strong', pin.terminal), element('span', label));
      if (link) {
        node.dataset[net ? 'part' : 'net'] = target;
        node.onclick = () => browse(next, target);
      }
      row.append(node);
      pins.append(row);
    }
    detail.append(pins);
    detail.scrollTop = 0;
  }

  function filter(preferred) {
    const items = matchingConnections(index[kind], search.value);
    options.replaceChildren();
    selected = null;
    if (!items.length) {
      $('declared-current').textContent = 'No matches';
      detail.setAttribute('aria-label', 'Selected connections');
      detail.replaceChildren(element('p', 'No matches. Try another net, component or pin.'));
      return;
    }
    for (const item of items) {
      const button = element('button', '');
      button.tabIndex = -1;
      button.dataset[kind === 'nets' ? 'net' : 'part'] = item.name;
      button.setAttribute('aria-pressed', 'false');
      const info = kind === 'nets' ? item.pins.length + ' pins' : item.value;
      button.append(element('strong', item.name), element('span', info || ''));
      button.onclick = () => select(button, item);
      options.append(button);
      if (item.name === preferred || (preferred == null && item === items[0])) select(button, item);
    }
    if (preferred != null) {
      revealSelected();
      detail.focus({ preventScroll: true });
    } else options.scrollLeft = options.scrollTop = 0;
  }

  function browse(next, preferred) {
    kind = next;
    for (const button of modes.children) button.setAttribute('aria-pressed', String(button.dataset.kind === kind));
    search.value = '';
    filter(preferred);
  }

  // Tab skips the rest of the list, even on large designs.
  options.onkeydown = (event) => {
    if (!selected || event.altKey || event.ctrlKey || event.metaKey) return;
    const target = {
      ArrowDown: selected.nextElementSibling, ArrowRight: selected.nextElementSibling,
      ArrowUp: selected.previousElementSibling, ArrowLeft: selected.previousElementSibling,
      Home: options.firstElementChild, End: options.lastElementChild,
    }[event.key];
    if (!target) return;
    event.preventDefault();
    target.click();
    target.focus();
  };
  for (const button of modes.children) button.onclick = () => browse(button.dataset.kind);
  search.oninput = () => filter();
  browse('nets');
}

// Input is immutable during a build. Only the current stage changes on a poll.
export function showSubmitted(job, fresh) {
  const stage = job.stages.find((item) => item.state === 'running');
  $('submitted-stage').textContent = job.state === 'cancelling' ? 'Cancelling…'
    : stage?.label || job.message || 'Queued';
  if (!fresh) return;
  const prose = job.mode === 'prose';
  $('submitted-source').textContent = prose ? 'Submitted brief' : 'Submitted JSON';
  let design;
  if (!prose) {
    try { design = JSON.parse(job.design); } catch { /* Preserve progress for an unreadable input. */ }
  }
  $('declared').hidden = !design;
  $('submitted-text').hidden = !!design;
  if (design) return explore(design);
  $('submitted-title').textContent = prose ? 'Board requirements' : 'Design input unavailable';
  $('submitted-brief').textContent = prose ? job.requirements || 'No saved brief.' : 'Could not read the submitted JSON.';
  $('submitted-brief').scrollTop = 0;
  $('submitted-advice').textContent = prose
    ? 'After the build, open Inputs to review any recorded design choices and unresolved requirements.'
    : 'Check the build stages for progress and open Inputs to inspect the original text.';
}

export function designEditor(readStarter, dialog, validityChanged) {
  const field = $('source');
  window.addEventListener('resize', revealSelected);
  let raw = '', baseline = '', revision = 0, generated = false;
  let exampleTitle, starterTitle;

  function cursor() {
    const lines = field.value.slice(0, field.selectionStart).split('\n');
    $('source-cursor').textContent = 'Ln ' + lines.length + ' · Col ' + (lines.at(-1).length + 1);
  }

  function update() {
    const size = new TextEncoder().encode(raw).length;
    $('source-size').textContent = (size / 1024).toFixed(1) + ' / 128 KiB';
    $('save-design').disabled = !raw;
    cursor();
    const info = $('design-info');
    const previous = [...info.querySelectorAll('details')].map((item) => item.open);
    info.replaceChildren();
    let issue = '';
    try {
      if (!raw.trim()) throw new Error('Paste a design, open JSON or use the starter.');
      if (size > limit) throw new Error('Shorten the design to 128 KiB or less.');
      const design = JSON.parse(raw);
      if (design?.schema !== 'agent-ee.design/1') throw new Error('Use the agent-ee.design/1 format.');
      if (design.assembly !== 'hand') throw new Error('Studio requires "assembly" set to "hand" for local designs.');
      info.append(...designSummary(design));
      info.querySelectorAll('details').forEach((item, i) => { item.open = !!previous[i]; });
    } catch (error) {
      issue = error.message;
    }
    field.setCustomValidity(issue);
    field.setAttribute('aria-invalid', String(!!issue));
    $('source-status').textContent = issue || 'JSON parsed · Build to validate';
    $('source-status').classList.toggle('error', !!issue);
    validityChanged();
  }

  function set(text, fromStarter = false) {
    revision++;
    if (fromStarter && exampleTitle && $('name').value === exampleTitle) $('name').value = starterTitle;
    exampleTitle = undefined;
    generated = fromStarter;
    field.value = raw = baseline = text;
    field.scrollTop = field.scrollLeft = 0;
    field.setSelectionRange(0, 0);
    update();
  }

  async function load() {
    const request = ++revision;
    const hadStarter = generated;
    if (!raw) generated = true;
    $('use-starter').disabled = true;
    $('source-status').textContent = 'Reading starter settings…';
    try {
      const design = await readStarter();
      if (request === revision) set(JSON.stringify(design, null, 2) + '\n', true);
    } catch (error) {
      if (request === revision) {
        generated = hadStarter;
        update();
        $('source-status').textContent = error.message;
        $('source-status').classList.add('error');
      }
    } finally {
      $('use-starter').disabled = false;
    }
  }

  function replace(action) {
    if (!raw || raw === baseline) return action();
    const confirm = element('button', 'Replace JSON', 'primary');
    confirm.onclick = () => {
      $('dialog').close();
      action();
    };
    dialog('Replace your edits?', element('p', 'Save a local copy first if you want to keep these changes.'), confirm);
  }

  function examples(items, title) {
    starterTitle = title;
    const buttons = items.map(({title, design}) => {
      const button = element('button', 'Try ' + title, 'border');
      button.type = 'button';
      button.onclick = () => replace(() => {
        set(JSON.stringify(design, null, 2) + '\n');
        $('name').value = exampleTitle = title;
        $('name').dispatchEvent(new Event('input', { bubbles: true }));
        field.focus();
      });
      return button;
    });
    $('design-examples').replaceChildren(...buttons);
  }

  $('use-starter').onclick = () => replace(load);
  $('open-design').onclick = () => $('import-design').click();
  $('import-design').onchange = async () => {
    const file = $('import-design').files[0];
    if (!file) return;
    $('import-design').value = '';
    if (file.size > limit) return dialog('File too large', element('p', 'Use a JSON file of 128 KiB or less.'));
    try {
      const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
      replace(() => {
        set(text);
        const name = file.name.replace(/\.json$/i, '').trim();
        if (name) {
          $('name').value = name.slice(0, 80);
          $('name').dispatchEvent(new Event('input', { bubbles: true }));
        }
        field.focus();
      });
    } catch {
      dialog('Could not open design', element('p', 'Choose a readable UTF-8 JSON file.'));
    }
  };
  field.oninput = () => {
    revision++;
    generated = false;
    raw = field.value;
    update();
  };
  field.onkeyup = field.onclick = field.onselect = cursor;
  field.onkeydown = (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') {
      event.preventDefault();
      $('save-design').click();
    }
  };
  $('save-design').onclick = () => save(new Blob([raw], { type: 'application/json' }), 'design.json');
  return {
    set, load, replace, examples,
    get exampleTitle() { return exampleTitle; },
    get value() { return raw; },
    invalidateStarter() { if (generated) set(''); },
    submitted(text) { if (text === raw) baseline = raw; },
  };
}
