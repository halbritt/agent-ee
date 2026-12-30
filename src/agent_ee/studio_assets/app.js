import { $, element, localURL, save } from './dom.js';
import { designEditor, showSubmitted } from './design.js';
import { showDraft, chooseCutoff, starterValue } from './draft.js';
import { showMedia, closeMedia, snapshot } from './preview.js';
import { renderReport } from './report.js';

const one = (selector) => document.querySelector(selector);
const editor = $('intent');
const titles = {
  running: 'Building', queued: 'Queued', cancelling: 'Cancelling',
  cancelled: 'Cancelled', failed: 'Build failed', complete: 'Build complete',
};
const active = (job) => ['queued', 'cancelling', 'running'].includes(job.state);
const submittedInput = (job) => job.mode === 'design' || job.mode === 'prose';
let config, current, timer, activeTimer, mode = 'starter', plan = 'outline';
let loading = false, posting = false, revision = 0;

function choose(group, selected) {
  for (const button of group.querySelectorAll('button')) {
    button.setAttribute('aria-pressed', String(selected === button));
  }
}

async function api(path, body) {
  const options = { cache: 'no-store', signal: AbortSignal.timeout(path === 'config' ? 150000 : 30000) };
  if (body) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json', 'X-Agent-EE': 'studio' };
    options.body = JSON.stringify(body);
  }
  let result, response;
  try {
    response = await fetch('api/' + path, options);
    result = await response.json();
  } catch {
    throw new Error('Lost contact with Studio. Check the local server, then try again.');
  }
  if (!response.ok) throw new Error(result.error || 'Studio returned HTTP ' + response.status);
  return result;
}

function message(id, text) {
  $(id).textContent = text || '';
  $(id).hidden = !text;
}

function live(text) {
  if ($('live').textContent !== text) $('live').textContent = text;
}

// Native dialogs keep focus inside, support Escape, and restore the opener.
function dialog(title, ...children) {
  $('dialog-title').textContent = title;
  $('dialog-body').replaceChildren(...children);
  if (!$('dialog').open) $('dialog').showModal();
}

$('dismiss').onclick = () => $('dialog').close();
$('dialog').onclick = (event) => {
  if (event.target !== $('dialog')) return;
  const rect = $('dialog').getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right ||
      event.clientY < rect.top || event.clientY > rect.bottom) $('dialog').close();
};

function subscriptionNote(node, enabledText) {
  const text = config.prose ? enabledText : config.prose_reason ||
    'Save your brief and restart Studio with --allow-prose and a signed-in Codex subscription.';
  // Keep the copied option intact on narrow screens, including the two dashes.
  node.replaceChildren(...text.split(/(--allow-prose)/g).map(
    (part) => part === '--allow-prose' ? element('code', part, 'cli-option') : part));
  return node;
}

function toolchain() {
  if (config.checking) {
    dialog('Local toolchain', element('p', 'Checking KiCad and local tools… You can keep editing.'));
    return;
  }
  const rows = config.tools.map((tool) => {
    const row = element('div', '', 'tool');
    const dot = element('span', '', 'dot');
    dot.dataset.ok = tool.ok;
    const detail = tool.ok ? (tool.version || 'Found') : (tool.required === false ? 'Optional' : 'Unavailable');
    row.append(dot, element('strong', tool.name), element('span', detail));
    if (tool.detail) row.append(element('p', tool.detail));
    return row;
  });
  const refresh = element('button', 'Refresh status', 'border');
  refresh.onclick = checkTools;
  if (config.probeError) rows.unshift(element('p', config.probeError, 'error'));
  dialog('Local toolchain', element('p', 'agent-ee ' + config.version),
    ...rows, subscriptionNote(element('p', ''), 'Prose generation is enabled.'), refresh);
}

function historyList() {
  const list = element('div', '', 'history');
  for (const job of config.jobs) {
    const link = element('a', '');
    link.href = '#build/' + encodeURIComponent(job.id);
    link.onclick = () => $('dialog').close();
    const name = element('strong', job.name);
    const state = element('span', titles[job.state] || job.state, 'state');
    state.dataset.state = job.state;
    link.append(name, state, element('small', new Date(job.created).toLocaleString()));
    list.append(link);
  }
  if (!list.childElementCount) list.append(element('p', 'Start a build to save it in this workspace.'));
  dialog('Recent builds', list);
}

function applyHealth() {
  one('#tools .dot').dataset.ok = config.checking ? 'checking' : config.ready;
  $('tools').setAttribute('aria-label', config.checking ? 'Checking toolchain'
    : config.ready ? 'Toolchain ready' : 'Toolchain needs attention');
  $('tools').title = $('tools').getAttribute('aria-label');
  const badge = one('#builds .count');
  badge.textContent = config.jobs.length;
  badge.hidden = !config.jobs.length;
  subscriptionNote($('subscription'), 'Building sends this brief to your signed-in Codex subscription.');
  $('blocking').hidden = config.ready;
  $('blocking').replaceChildren();
  if (config.checking) {
    $('blocking').textContent = 'Checking KiCad and local tools…';
  } else if (!config.ready) {
    const link = element('button', 'Check toolchain', 'quiet');
    link.type = 'button';
    link.onclick = toolchain;
    $('blocking').append(config.probeError ? 'Tool check failed. ' : 'Setup is incomplete. ', link);
  }
  const busy = config.jobs.find(active);
  $('busy').hidden = !busy;
  clearTimeout(activeTimer);
  if (busy && !$('editor').hidden) {
    const link = element('a', 'View progress', 'quiet');
    link.href = '#build/' + encodeURIComponent(busy.id);
    $('busy').replaceChildren('Building ' + busy.name + '. ', link);
    // Let the user prepare the next design while the single worker is busy.
    activeTimer = setTimeout(async () => {
      const request = revision;
      try {
        const job = await api('jobs/' + encodeURIComponent(busy.id));
        if (request === revision) remember(job);
      } catch {
        if (request === revision) message('form-error', 'Could not check the running build. Open Builds to refresh.');
      }
    }, 4000);
  }
  updateStart();
}

function updateStart() {
  if (!config) return;
  const invalid = mode === 'design' && !$('source').validity.valid;
  $('start').disabled = posting || config.jobs.some(active) || !config.ready ||
    (mode === 'prose' && !config.prose) || invalid;
  $('privacy').textContent = mode === 'prose'
    ? config.prose ? 'Uses your Codex subscription' : 'Generation is off · You can save the brief'
    : invalid ? 'Fix the design JSON before building' : 'Runs locally without a model';
}

async function checkTools() {
  config.checking = true;
  config.ready = false;
  applyHealth();
  const showingTools = () => $('dialog').open && $('dialog-title').textContent === 'Local toolchain';
  if (showingTools()) toolchain();
  try {
    const { ready, tools, prose, prose_reason } = await api('config');
    Object.assign(config, { ready, tools, prose, prose_reason, probeError: '' });
  } catch (error) {
    config.probeError = error.message;
    config.tools = [];
  }
  config.checking = false;
  applyHealth();
  if (showingTools()) toolchain();
}

async function openHistory() {
  try {
    config.jobs = (await api('workspace')).jobs;
    applyHealth();
    historyList();
  } catch (error) {
    dialog('Workspace unavailable', element('p', error.message));
  }
}

$('tools').onclick = toolchain;
$('builds').onclick = openHistory;

// Form controls come from the local starter definition, including its bounds.
function configure() {
  one('#starter h2').textContent = config.starter.title;
  one('#starter p').textContent = config.starter.description;
  const fields = config.starter.fields.map((spec) => {
    const label = element('label', spec.label, 'field');
    const group = element('span', '', 'control');
    const control = document.createElement(spec.type === 'select' ? 'select' : 'input');
    control.id = 'value-' + spec.id;
    control.name = spec.id;
    control.required = true;
    if (spec.type === 'select') {
      for (const choice of spec.options) control.add(new Option(choice.label, choice.value));
    } else {
      control.type = spec.type;
      for (const key of ['step', 'min', 'max']) {
        if (spec[key] !== undefined) control[key] = spec[key];
      }
    }
    group.append(control);
    if (spec.unit && spec.type !== 'select') group.append(element('span', spec.unit));
    label.append(group);
    if (spec.help) label.append(element('small', spec.help));
    else if (spec.min != null && spec.max != null) {
      const format = (n) => n.toLocaleString('en-US');
      const range = format(spec.min) + '–' + format(spec.max) + ' ' + (spec.unit || '');
      control.title = range;
      control.setAttribute('aria-description', 'Range ' + range);
    }
    return label;
  });
  $('parameters').replaceChildren(...fields);
  api('examples').then((examples) => source.examples(examples, config.starter.title))
    .catch(() => message('design-examples', 'Could not read the bundled examples.'));
  reset();
}

function inputValues() {
  return Object.fromEntries(config.starter.fields.map((field) => {
    const input = $('value-' + field.id);
    return [field.id, starterValue(field, input)];
  }));
}

const source = designEditor(() => api('starter', { values: inputValues() }), dialog, updateStart);
$('parameters').addEventListener('input', () => source.invalidateStarter());
$('choose-cutoff').onclick = () => chooseCutoff(dialog);

function reset(job) {
  for (const field of config.starter.fields) {
    $('value-' + field.id).value = job?.values?.[field.id] ?? field.default;
  }
  $('name').value = job?.name || config.starter.title;
  $('requirements').value = job?.requirements || '';
  source.set(job?.design || '');
  switchMode(job?.mode || 'starter');
}

function switchMode(nextMode) {
  if (nextMode !== mode) {
    const name = $('name');
    if (nextMode === 'prose' && name.value === config.starter.title) name.value = 'Untitled board';
    if (nextMode === 'starter' && ['Untitled board', 'Signal divider'].includes(name.value)) name.value = config.starter.title;
    if (source.exampleTitle) {
      if (nextMode === 'starter' && name.value === source.exampleTitle) name.value = config.starter.title;
      if (nextMode === 'design' && name.value === config.starter.title) name.value = source.exampleTitle;
    }
  }
  mode = nextMode;
  const prose = mode === 'prose', design = mode === 'design';
  $('editor').classList.toggle('editing', design);
  $('workspace').hidden = design;
  $('design-summary').hidden = $('designer').hidden = $('source').disabled = !design;
  $('starter').hidden = mode !== 'starter';
  $('prose').hidden = $('requirements').disabled = !prose;
  for (const field of config.starter.fields) $('value-' + field.id).disabled = mode !== 'starter';
  choose($('modes'), one('[data-mode="' + mode + '"]'));
  applyHealth();
  updateDesign();
}

function updateDesign() {
  message('form-error', '');
  const brief = $('requirements');
  const size = new TextEncoder().encode(brief.value).length;
  const oversize = size > 32768;
  $('save-brief').disabled = !size;
  $('use-example').hidden = !!brief.value.trim();
  $('bytes').textContent = (size / 1024).toFixed(1) + ' / 32 KiB';
  $('bytes').classList.toggle('error', oversize);
  brief.setCustomValidity(oversize ? 'Shorten the brief to 32 KiB or less.'
    : brief.value.trim() ? '' : 'Describe the circuit to build.');
  $('name').setCustomValidity($('name').value.trim() ? '' : 'Enter a board name.');
  if (mode === 'design') return;
  const valid = config.starter.fields.every(({id}) => $('value-' + id).validity.valid);
  showDraft(config.starter, inputValues(), mode, plan, valid);
}

editor.oninput = updateDesign;
$('defaults').onclick = () => source.replace(() => reset());
$('modes').onclick = (event) => {
  const button = event.target.closest('[data-mode]');
  if (!button) return;
  switchMode(button.dataset.mode);
  if (mode === 'design' && !source.value) source.load();
};
$('plans').onclick = (event) => {
  const button = event.target.closest('[data-plan]');
  if (button) {
    plan = button.dataset.plan;
    choose($('plans'), button);
    if (current) {
      showDraft(config.starter, current.values, current.mode, plan, true, true);
      $('response').hidden = $('advice').hidden = true;
    } else updateDesign();
  }
};
$('use-example').onclick = () => {
  if ($('requirements').value.trim()) return;
  const paragraphs = [...document.querySelectorAll('#example dd')];
  $('requirements').value = paragraphs.map((p) => p.textContent).join('\n\n');
  if ($('name').value === 'Untitled board') $('name').value = 'Signal divider';
  updateDesign();
  $('requirements').focus();
};
$('snapshot').onclick = async () => {
  try {
    const image = await snapshot();
    if (!image) throw new Error();
    save(image, 'board-view.png');
    live('Saved the current 3D view as a PNG.');
  } catch {
    dialog('Snapshot unavailable', element('p', 'Reopen the 3D view and try again.'));
  }
};

$('save-brief').onclick = () => save(new Blob([$('requirements').value],
  { type: 'text/plain;charset=utf-8' }), 'REQUIREMENTS.md');

// The server checks the file again on every download. Handle a changed or
// missing file here so its error response can never masquerade as a ZIP.
document.addEventListener('click', async (event) => {
  const link = event.target.closest('a[download]');
  if (!link || !link.href) return;
  event.preventDefault();
  if (link.hasAttribute('aria-busy')) return;
  const filename = link.download;
  link.setAttribute('aria-busy', 'true');
  try {
    const response = await fetch(link.href, { cache: 'no-store', signal: AbortSignal.timeout(120000) });
    if (!response.ok) {
      const error = await response.json();
      dialog('Download unavailable', element('p', error.error || 'Could not download ' + filename + '.'));
      return;
    }
    save(await response.blob(), filename);
    live('Downloaded ' + filename);
  } catch {
    dialog('Download unavailable', element('p', 'Could not download ' + filename + '. Check the local server, then retry.'));
  } finally {
    link.removeAttribute('aria-busy');
  }
});
$('choose').onclick = () => $('import').click();
$('import').onchange = async () => {
  const file = $('import').files[0];
  if (!file) return;
  $('import').value = '';
  if (file.size > 32768) return message('form-error', 'Choose a text file of 32 KiB or less.');
  try {
    const text = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer());
    $('requirements').value = text;
    updateDesign();
    $('requirements').focus();
  } catch {
    message('form-error', 'Choose a readable UTF-8 text file.');
  }
};

editor.onsubmit = async (event) => {
  event.preventDefault();
  if ($('start').disabled || posting) return;
  const data = { name: $('name').value.trim(), mode };
  if (mode === 'prose') data.requirements = $('requirements').value;
  else if (mode === 'design') data.design = source.value;
  else data.values = inputValues();
  posting = true;
  editor.setAttribute('aria-busy', 'true');
  applyHealth();
  message('form-error', '');
  try {
    const job = await api('jobs', data);
    if (data.mode === 'design') source.submitted(data.design);
    remember(job);
    location.hash = 'build/' + encodeURIComponent(job.id);
  } catch (error) {
    message('form-error', error.message);
  } finally {
    posting = false;
    editor.removeAttribute('aria-busy');
    applyHealth();
  }
};

function remember(job) {
  config.jobs = [job, ...config.jobs.filter(({id}) => id !== job.id)];
  applyHealth();
}

const compact = matchMedia('(max-width: 760px)');
function setProgressOpen() {
  if (!current) return;
  const collapse = current.state === 'complete' || (active(current) && submittedInput(current));
  $('progress').open = !compact.matches || !collapse;
}
compact.addEventListener('change', setProgressOpen);

function showJob(job, fresh) {
  const changed = current?.state !== job.state;
  current = job;
  $('loading').hidden = $('editor').hidden = true;
  $('workspace').hidden = $('job').hidden = $('new').hidden = false;
  $('state').textContent = titles[job.state] || job.state;
  $('state').dataset.state = job.state;
  if (fresh) {
    document.title = job.name + ' · agent-ee Studio';
    one('#job h1').textContent = job.name;
    one('#job h1').focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }
  $('description').textContent = job.message || '';
  message('job-error', job.error);
  $('cancel').hidden = !active(job);
  $('cancel').disabled = job.state === 'cancelling';
  $('cancel').textContent = job.state === 'cancelling' ? 'Cancelling…' : 'Cancel build';
  $('edit').hidden = active(job);
  $('edit-json').hidden = job.state !== 'complete' || job.mode === 'design' ||
    job.output?.assembly !== 'hand' || !job.output.files?.some((item) => item.file === 'design.json');
  $('progress').hidden = !job.stages.length;
  // Leave the disclosure alone while polling so a reader can keep it open.
  if (fresh || (changed && !active(job))) setProgressOpen();
  const completed = job.stages.filter((s) => s.state === 'complete').length;
  $('stage-count').textContent = completed + ' of ' + job.stages.length + ' complete';
  // Update each stage in place so polling preserves keyboard focus.
  if (fresh) $('stages').replaceChildren();
  job.stages.forEach((stage, index) => {
    let row = $('stages').children[index];
    if (!row) {
      row = element('li', '');
      row.append(element('span', '', 'step'), element('strong', ''), element('span', '', 'duration'), element('p', ''));
      $('stages').append(row);
    }
    row.dataset.state = stage.state;
    const [marker, name, time, detail] = row.children;
    marker.textContent = ({ complete: '✓', failed: '!', cancelled: '×' })[stage.state] || index + 1;
    name.textContent = stage.label;
    time.textContent = stage.seconds != null ? Math.round(stage.seconds * 10) / 10 + ' s' : '';
    detail.textContent = stage.detail || '';
    detail.hidden = !stage.detail;
    row.setAttribute('aria-label', stage.label + ', ' + stage.state + ', ' + time.textContent + ' ' + detail.textContent);
  });
  live(titles[job.state] + ' ' + job.name + ' ' + $('description').textContent);
  const media = showMedia(job.output);
  const building = !media && active(job);
  const submitted = $('submitted');
  const showInputs = building && submittedInput(job);
  if (showInputs) showSubmitted(job, fresh || submitted.hidden);
  else if (submitted.contains(document.activeElement)) one('#job h1').focus({ preventScroll: true });
  submitted.hidden = !showInputs;
  if (building && !showInputs) {
    if (fresh || $('draft').hidden) {
      showDraft(config.starter, job.values || {}, job.mode, plan, true, true);
      $('response').hidden = $('advice').hidden = true;
    }
  } else $('draft').hidden = $('response').hidden = $('advice').hidden = true;
  renderReport(job, config.starter, fresh);
}

async function poll(id, fresh) {
  const request = ++revision;
  try {
    const job = await api('jobs/' + encodeURIComponent(id));
    if (request !== revision) return;
    showJob(job, fresh);
    if (active(job)) timer = setTimeout(() => poll(id, false), 1600);
    else remember(job);
  } catch (error) {
    if (request !== revision) return;
    if (fresh) loadError(error);
    else {
      message('job-error', error.message + ' Retrying…');
      timer = setTimeout(() => poll(id, false), 5000);
    }
  }
}

$('cancel').onclick = async () => {
  $('cancel').disabled = true;
  clearTimeout(timer);
  const request = ++revision;
  const id = current.id;
  try {
    const job = await api('jobs/' + encodeURIComponent(id) + '/cancel', {});
    if (request !== revision) return;
    showJob(job, false);
  } catch (error) {
    if (request !== revision) return;
    message('job-error', error.message);
    $('cancel').disabled = false;
  }
  timer = setTimeout(() => poll(id, false), 1600);
};

$('edit').onclick = () => source.replace(() => {
  reset(current);
  location.hash = '';
});
$('edit-json').onclick = () => source.replace(async () => {
  const request = revision;
  const file = current.output.files.find((item) => item.file === 'design.json');
  const url = localURL(file);
  $('edit-json').disabled = true;
  try {
    if (!url) throw new Error();
    const result = await fetch(url, {cache: 'no-store', signal: AbortSignal.timeout(30000)});
    if (!result.ok) throw new Error();
    const design = await result.text();
    if (request !== revision) return;
    reset({name: current.name, mode: 'design', design});
    location.hash = '';
  } catch {
    if (request === revision) dialog('Design unavailable', element('p',
      'Studio could not open the saved design. Check that the original download is still available.'));
  } finally {
    $('edit-json').disabled = false;
  }
});
$('new').onclick = () => source.replace(() => {
  reset();
  location.hash = '';
});

function loadError(error) {
  $('loading').hidden = false;
  one('#loading p').textContent = error.message;
  one('#loading .spinner').hidden = true;
  one('#loading button').hidden = false;
  one('#loading button').onclick = () => location.reload();
}

function navigate() {
  if (!config) return;
  clearTimeout(timer);
  clearTimeout(activeTimer);
  revision++;
  closeMedia();
  $('submitted').hidden = true;
  current = undefined;
  $('dialog').close();
  const hash = location.hash.slice(1);
  $('loading').hidden = true;
  $('job').hidden = true;
  if (hash.startsWith('build/')) {
    $('editor').hidden = $('workspace').hidden = true;
    $('new').hidden = false;
    $('loading').hidden = false;
    one('#loading p').textContent = 'Opening build…';
    one('#loading .spinner').hidden = false;
    one('#loading button').hidden = true;
    try {
      poll(decodeURIComponent(hash.slice(6)), true);
    } catch (error) {
      loadError(error);
    }
  } else {
    $('new').hidden = true;
    $('editor').hidden = false;
    $('workspace').hidden = mode === 'design';
    $('results').hidden = true;
    document.title = 'Studio · agent-ee';
    applyHealth();
    updateDesign();
    window.scrollTo(0, 0);
  }
}

async function start() {
  if (loading) return;
  loading = true;
  try {
    config = await api('workspace');
    $('builds').disabled = $('tools').disabled = $('new').disabled = false;
    configure();
    navigate();
    if (config.checking) checkTools();
    window.addEventListener('hashchange', navigate);
  } catch (error) {
    loadError(error);
  } finally {
    loading = false;
  }
}

start();
