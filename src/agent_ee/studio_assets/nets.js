import { $, element } from './dom.js';
import { mapCanvas, prepare } from './net_canvas.js';

const xy = ([x, y]) => 'X ' + x + ' · Y ' + y + ' mm';
const mm = (v) => v + ' mm';

function featureDetail(feature) {
  const { kind, item, layers } = feature;
  if (kind === 'Track') {
    const { points, width_mm: width } = item;
    let length = 0;
    for (let i = 1; i < points.length; i++) {
      length += Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]);
    }
    return ['Width ' + mm(width) + ' · Path ≈ ' + mm(Number(length.toFixed(6))),
      xy(points[0]) + ' to ' + xy(points.at(-1))];
  }
  const drill = item.drill_mm ? (kind === 'Pad' ? 'Drill width ' : 'Drill ') + mm(item.drill_mm) : 'Surface mount';
  const size = kind === 'Via' ? 'Ø ' + mm(item.diameter_mm) + ' · ' + drill : drill;
  return [layers.join(' · '), size, xy(item.at)];
}

export async function display(scene, url, signal, target) {
  const response = await fetch(url, { cache: 'no-store', signal: AbortSignal.any([signal, AbortSignal.timeout(30000)]) });
  if (!response.ok) throw new Error('Cannot load nets');
  const board = await response.json();
  signal.throwIfAborted();
  const geometry = prepare(board);
  const { nets, layers } = board;
  const shown = new Set(layers);
  const search = $('net-search'), names = $('net-names'), features = $('net-features');
  const state = { visible: geometry.features, shown };
  const pads = geometry.features.filter((feature) => feature.kind === 'Pad');
  const anyShapes = pads.some((pad) => pad.faces.length);
  const anyMarkers = pads.some((pad) => pad.faces.length < pad.layers.length);
  const padView = anyShapes ? (anyMarkers ? 'Pads or center markers' : 'Pads') : 'Pad centers';
  const matches = new Map();
  const canvas = element('canvas', 'Use the net and feature menus to inspect the saved board.');
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', 'Top view of the saved board. Choose a net or pad in the net inspector.');
  $('media').classList.add('nets');
  $('net-panel').hidden = false;
  $('net-panel').scrollTop = 0;
  scene.append(canvas);

  const map = mapCanvas(canvas, board, geometry, state, (feature) => {
    if (search.value) filter('');
    select(feature?.net, feature);
  }, signal);

  // Dimensions always describe the saved board or the entire selected net.
  // Layer toggles affect visibility alone. A plane need not have any tracks.
  function metrics(net) {
    const source = net ? [net] : nets;
    for (const kind of ['pads', 'tracks', 'vias']) {
      $('net-' + kind).textContent = source.reduce((n, row) => n + row[kind].length, 0);
    }
    const total = source.reduce((n, row) => n + row.length_mm, 0);
    $('net-length').textContent = mm(net ? net.length_mm : Number(total.toFixed(6)));
  }

  function refresh() {
    const { selected, active, target } = state;
    const visible = (feature) => feature.layers.some((layer) => shown.has(layer));
    state.visible = geometry.features.filter(visible);
    for (const button of $('net-layers').children) {
      button.setAttribute('aria-pressed', String(shown.has(button.dataset.layer)));
    }
    const note = $('net-note');
    note.replaceChildren();
    const hint = (text) => note.append(element('p', text));
    if (target) {
      note.append(element('strong', 'Reported DRC position'));
      hint(xy(target));
      if (state.reason) hint(state.reason);
      if (state.itemLabel) hint(state.itemLabel);
    } else if (active) {
      note.append(element('strong', active.label + ' · ' + selected.title));
      for (const detail of featureDetail(active)) hint(detail);
      if (!visible(active)) hint('Hidden on the visible layers.');
      else if (active.kind === 'Pad' && !active.faces.some((f) => shown.has(f.layer))) {
        hint('Center marker only. Pad outline unavailable.');
      }
    } else if (selected) {
      note.append(element('strong', selected.title));
      if (!selected.features.some(visible)) hint('No markers or tracks on the visible layers.');
      else hint('Choose a pad, track or via to locate it.');
    } else if (search.value.trim()) {
      hint('No matching net or pin. Showing the whole board.');
    } else if (!nets.length) {
      hint('No nets in this board.');
    } else {
      hint('Select a pad, trace or via to inspect its net. Pinch or scroll to zoom. Drag to pan.');
    }
    if (!shown.size) hint('Turn on a layer to show copper.');
    if (shown.size < layers.length) hint('Totals include hidden layers.');
    map.paint();
  }

  function select(net, feature, point) {
    state.selected = net;
    state.active = feature;
    state.target = point;
    names.value = net ? String(nets.indexOf(net)) : '';
    features.hidden = !net?.features.length;
    if (!features.hidden) {
      const options = net.features.map((f, i) => new Option(f.label, String(i)));
      features.replaceChildren(new Option('Locate pad, track or via', ''), ...options);
      features.value = feature ? String(net.features.indexOf(feature)) : '';
    }
    metrics(net);
    refresh();
  }

  function filter(text, ref) {
    search.value = text;
    const key = text.trim().toLowerCase();
    const options = [];
    matches.clear();
    if (!key) options.push(new Option('All nets (' + nets.length + ')', ''));
    let first, firstPad;
    nets.forEach((net, index) => {
      const pad = key && net.features.find((f) => f.kind === 'Pad' &&
        (ref ? f.item.ref === ref : f.label.toLowerCase().includes(key)));
      if (!pad && (ref || !net.title.toLowerCase().includes(key))) return;
      if (pad) matches.set(net, pad);
      if (!first) {
        first = net;
        firstPad = pad;
      }
      options.push(new Option(net.title + ' (' + net.pads.length + ' pads)', String(index)));
    });
    names.disabled = !options.length;
    if (!options.length) options.push(new Option('No matching nets', ''));
    names.replaceChildren(...options);
    select(key ? first : null, firstPad || null);
  }

  function locate({ ref, at, reason, itemLabel } = {}) {
    for (const layer of layers) shown.add(layer);
    filter(ref || '', ref);
    if (at) {
      state.reason = reason;
      state.itemLabel = itemLabel;
      select(null, null, at);
      map.center(at);
    } else if (state.active) map.center(state.active.at);
    else map.fit();
  }

  $('net-layers').replaceChildren(...layers.map((layer) => {
    const button = element('button', layer);
    button.dataset.layer = layer;
    button.setAttribute('aria-label', 'Show ' + layer);
    button.style.setProperty('--layer', geometry.colors.get(layer));
    button.onclick = () => {
      if (shown.has(layer)) shown.delete(layer);
      else shown.add(layer);
      refresh();
    };
    return button;
  }));
  search.addEventListener('input', () => {
    filter(search.value);
    map.fit();
  }, { signal });
  names.addEventListener('change', () => {
    const net = nets[names.value];
    const pin = matches.get(net);
    select(net, pin);
    if (pin) map.center(pin.at);
    else map.fit();
  }, { signal });
  features.addEventListener('change', () => {
    const chosen = state.selected.features[features.value];
    state.active = chosen;
    if (chosen) {
      if (!chosen.layers.some((layer) => shown.has(layer))) shown.add(chosen.layers[0]);
      map.center(chosen.at);
    } else map.fit();
    refresh();
  }, { signal });
  $('net-reset').addEventListener('click', () => locate(), { signal });
  signal.addEventListener('abort', () => {
    $('net-layers').replaceChildren();
    names.replaceChildren();
    features.replaceChildren();
  }, { once: true });
  locate(target);
  const guide = 'Top view · ' + padView + ', traces and vias · Pours hidden';
  return { ...map, locate, guide };
}
