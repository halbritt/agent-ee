import { $, localURL } from './dom.js';

const scene = $('scene');
const status = $('media-status');
const labels = {
  model: '3D', perspective: 'Render', nets: 'Nets', front: 'Top', back: 'Bottom',
  schematic: 'Schematic', copper_front: 'Front copper', copper_back: 'Back copper',
};
let selected, controller, controls, netView;
export const hasNets = () => !!netView;

// Both BOM references and DRC coordinates resolve against the saved PCB.
export function inspectNet(target) {
  if (!netView) return;
  if (selected === netView.url && controls?.locate) controls.locate(target);
  else inspect(netView, target);
  $('viewport').focus({ preventScroll: true });
  $('media').scrollIntoView({ block: 'start' });
}
const zoom = (factor) => controls?.zoom(factor);
const fit = () => controls?.fit();
export const snapshot = () => controls?.snapshot?.();
$('zoom-out').onclick = () => zoom(.8);
$('zoom-in').onclick = () => zoom(1.25);
$('fit-view').onclick = fit;
$('viewport').onkeydown = (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
  if (move) {
    if (!controls?.move(...move)) return;
  } else if (event.key === 'f' || event.key === 'F') fit();
  else if (event.key === '+' || event.key === '=') zoom(1.25);
  else if (event.key === '-') zoom(.8);
  else return;
  event.preventDefault();
};

function expand(enabled) {
  $('media').classList.toggle('expanded', enabled);
  document.body.classList.toggle('inspecting', enabled);
  for (const node of document.querySelectorAll('.mast, main > aside, #results')) node.inert = enabled;
  const label = enabled ? 'Restore view' : 'Expand view';
  $('expand-view').title = label;
  $('expand-view').setAttribute('aria-label', label);
  $('expand-view').setAttribute('aria-pressed', String(enabled));
  $('expand-view').querySelector('use').setAttribute('href', enabled ? '#shrink' : '#expand');
}

$('expand-view').onclick = () => expand(!$('media').classList.contains('expanded'));
$('media').onkeydown = (event) => {
  if (event.key === 'Escape' && $('media').classList.contains('expanded')) {
    expand(false);
    $('expand-view').focus();
  }
};

async function picture(view, signal) {
  const image = new Image();
  image.alt = view.file.label;
  image.draggable = false;
  image.src = view.url;
  await image.decode();
  signal.throwIfAborted();
  let scale = 1, x = 0, y = 0, drag;
  function paint() {
    const w = scene.clientWidth, h = scene.clientHeight;
    const ratio = Math.min(w / image.naturalWidth, h / image.naturalHeight) * scale;
    const limitX = Math.max(0, image.naturalWidth * ratio - w) / 2;
    const limitY = Math.max(0, image.naturalHeight * ratio - h) / 2;
    x = Math.max(-limitX, Math.min(limitX, x));
    y = Math.max(-limitY, Math.min(limitY, y));
    image.classList.toggle('zoomed', scale > 1);
    image.style.transform = 'translate(' + x + 'px, ' + y + 'px) scale(' + scale + ')';
  }
  function zoom(factor) {
    scale = Math.min(12, Math.max(1, scale * factor));
    paint();
  }
  image.onpointerdown = (event) => {
    if (event.button !== 0 || scale <= 1) return;
    image.setPointerCapture(event.pointerId);
    drag = { x: event.clientX - x, y: event.clientY - y };
  };
  image.onpointermove = (event) => {
    if (!drag) return;
    x = event.clientX - drag.x;
    y = event.clientY - drag.y;
    paint();
  };
  image.onlostpointercapture = () => { drag = undefined; };
  image.ondblclick = () => zoom(scale > 1 ? 0 : 2);
  function move(dx, dy) {
    if (scale <= 1) return false;
    x -= dx * 40;
    y -= dy * 40;
    paint();
    return true;
  }
  scene.append(image);
  const observer = new ResizeObserver(paint);
  observer.observe(scene);
  signal.addEventListener('abort', () => observer.disconnect(), { once: true });
  return { zoom, move, fit: () => zoom(0) };
}

function reset() {
  controller?.abort();
  scene.replaceChildren();
  controls = undefined;
  $('snapshot').hidden = $('net-panel').hidden = true;
  $('media').classList.remove('nets');
  for (const id of ['zoom-in', 'zoom-out', 'fit-view']) $(id).disabled = true;
  $('guide').textContent = '';
  $('media').dataset.ready = 'false';
}

async function inspect(view, target) {
  reset();
  selected = view.url;
  controller = new AbortController();
  const { signal } = controller;
  const model = view.key === 'model', nets = view.key === 'nets';
  for (const button of $('views').children) {
    button.setAttribute('aria-pressed', String(button.dataset.view === view.key));
  }
  $('download-view').href = view.url;
  $('download-view').download = view.file.file;
  status.hidden = false;
  status.textContent = model ? 'Loading KiCad geometry…' : 'Loading view…';
  function fail(message) {
    if (signal.aborted) return;
    reset();
    status.hidden = false;
    status.textContent = message;
  }
  try {
    let viewer;
    if (model) {
      const { display } = await import('./model.js');
      if (signal.aborted) return;
      viewer = await display(scene, view.url, signal, fail);
    } else if (nets) {
      const { display } = await import('./nets.js');
      if (signal.aborted) return;
      viewer = await display(scene, view.url, signal, target);
    } else {
      viewer = await picture(view, signal);
    }
    if (signal.aborted) return;
    controls = viewer;
    $('snapshot').hidden = !model;
    status.hidden = true;
    if (model) {
      const touch = matchMedia('(pointer: coarse), (max-width: 550px)');
      function guide() {
        $('guide').textContent = touch.matches ? 'Drag to orbit · Pinch to zoom · Pan with two fingers'
          : 'Drag to orbit · Scroll to zoom · Right-drag to pan';
      }
      touch.addEventListener('change', guide, { signal });
      guide();
    } else {
      $('guide').textContent = nets ? viewer.guide
        : view.key.startsWith('copper') ? 'Board coordinates, viewed from above' : 'Zoom in, then drag to pan';
    }
    for (const id of ['zoom-in', 'zoom-out', 'fit-view']) $(id).disabled = false;
    $('media').dataset.ready = 'true';
  } catch (error) {
    fail(model ? '3D view unavailable. ' + error.message
      : nets ? 'Net geometry unavailable. Try another view or download the saved board.'
      : 'This image could not load. Try another view or download the file.');
  }
}

export function closeMedia() {
  expand(false);
  reset();
  selected = netView = undefined;
  $('views').replaceChildren();
  $('media').hidden = true;
}

export function showMedia(output) {
  const views = [];
  if (output?.views) for (const [key, label] of Object.entries(labels)) {
    const file = output.files?.find((item) => item.file === output.views[key]);
    const url = localURL(file);
    if (url) views.push({ key, label, file, url });
  }
  netView = views.find((v) => v.key === 'nets');
  if (!views.length) {
    if (selected) closeMedia();
    return false;
  }
  $('media').hidden = false;
  if (views.map((v) => v.key).join() !== [...$('views').children].map((b) => b.dataset.view).join()) {
    $('views').replaceChildren(...views.map((view) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = view.label;
      button.dataset.view = view.key;
      button.setAttribute('aria-pressed', String(selected === view.url));
      button.onclick = () => inspect(view);
      return button;
    }));
  }
  if (!views.some((v) => v.url === selected)) inspect(views.find((v) => v.key === 'perspective') || views[0]);
  return true;
}
