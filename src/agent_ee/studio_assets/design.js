import { $, element, save } from './dom.js';

const limit = 128 * 1024;
const entries = (value) => value && typeof value === 'object' && !Array.isArray(value) ? Object.entries(value) : [];

// This is a reading aid for the original JSON. Only the compiler can validate
// the complete design. Never submit a re-serialized version of an edited file.
export function designSummary(design) {
  const board = design?.board;
  const parts = entries(design?.parts), nets = entries(design?.nets);
  const size = Number.isFinite(board?.width_mm) && Number.isFinite(board?.height_mm)
    ? board.width_mm + ' × ' + board.height_mm + ' mm' : '—';
  const facts = element('dl', '', 'design-facts');
  const layers = Number.isFinite(board?.copper_layers) ? board.copper_layers : '—';
  for (const [label, value] of [['Board size', size], ['Layers', layers], ['Parts', parts.length], ['Nets', nets.length]]) {
    const row = document.createElement('div');
    row.append(element('dt', label), element('dd', value));
    facts.append(row);
  }
  const sections = [facts];
  for (const [heading, items] of [['Components', parts], ['Connections', nets]]) {
    if (!items.length) continue;
    const details = element('details', '', 'design-list');
    details.append(element('summary', heading));
    details.ontoggle = () => {
      if (!details.open || details.querySelector('dl')) return;
      const list = document.createElement('dl');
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

export function designEditor(readStarter, dialog, validityChanged) {
  const field = $('source');
  let raw = '', baseline = '', revision = 0, generated = false;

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
    set, load, replace,
    get value() { return raw; },
    invalidateStarter() { if (generated) set(''); },
    submitted(text) { if (text === raw) baseline = raw; },
  };
}
