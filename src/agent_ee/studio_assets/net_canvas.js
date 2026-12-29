// Draw and hit-test saved copper in board coordinates. KiCad and the canvas
// both increase Y downwards. Viewing B.Cu here never mirrors the coordinates.
const limit = (n, low, high) => Math.max(low, Math.min(high, n));
const palette = ['#f8c454', '#b597ff', '#64e4bd', '#ec97d4'];

function trackCenter(points) {
  // Pick a point on a segment rather than centering a long bend in empty space.
  const i = Math.floor(points.length / 2);
  const [a, b] = points.slice(i - 1, i + 1);
  return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
}

export function prepare(board) {
  const { origin: [x, y], width_mm: w, height_mm: h, nets, layers } = board;
  if (![x, y, w, h].every(Number.isFinite) || w <= 0 || h <= 0 || !board.outlines.length) {
    throw new Error('Missing board geometry');
  }
  const colors = new Map(layers.map((layer, i) => [layer, layer === 'F.Cu' ? '#ff896b'
    : layer === 'B.Cu' ? '#6fb9ff' : palette[i % palette.length]]));
  const traces = new Map(layers.map((layer) => [layer, []]));
  const markers = [];
  for (const net of nets) {
    net.title = net.name || 'Unassigned copper';
    net.features = [];
    for (const pad of net.pads) {
      const label = pad.ref + '.' + pad.number;
      const feature = { kind: 'Pad', label, item: pad, at: pad.at, net, layers: pad.layers };
      markers.push(feature);
      net.features.push(feature);
    }
    net.tracks.forEach((item, i) => {
      const label = 'Track ' + (i + 1) + ' · ' + item.layer;
      const feature = { kind: 'Track', label, item, at: trackCenter(item.points), net, layers: [item.layer] };
      traces.get(item.layer).push(feature);
      net.features.push(feature);
    });
    net.vias.forEach((item, i) => {
      const feature = { kind: 'Via', label: 'Via ' + (i + 1), item, at: item.at, net, layers: item.layers };
      markers.push(feature);
      net.features.push(feature);
    });
  }
  // Draw the top layer last. Plates are markers on both sides.
  const features = [...layers].reverse().flatMap((layer) => traces.get(layer)).concat(markers);
  return { colors, features, w, h, center: [x + w / 2, y + h / 2] };
}

function distance([px, py], [x, y], [u, v]) {
  const dx = u - x, dy = v - y;
  const t = limit(((px - x) * dx + (py - y) * dy) / (dx * dx + dy * dy || 1), 0, 1);
  return Math.hypot(px - x - t * dx, py - y - t * dy);
}

export function closest(features, point, tolerance, ratio) {
  let nearest, marker, best = tolerance, bestMarker = Infinity;
  for (const feature of features) {
    const { item, kind } = feature;
    if (kind !== 'Track') {
      const d = Math.hypot(point[0] - item.at[0], point[1] - item.at[1]);
      // A pad center usually lies on a trace. Prefer visible markers within
      // the pointer target, then the nearest trace beyond it.
      const r = kind === 'Via' ? item.diameter_mm / 2 : limit(.34 * ratio, 3.6, 9) / ratio;
      if (d <= Math.max(r, tolerance * .8) && d < bestMarker) {
        bestMarker = d;
        marker = feature;
      }
      continue;
    }
    for (let i = 1; i < item.points.length; i++) {
      const d = Math.max(0, distance(point, item.points[i - 1], item.points[i]) - item.width_mm / 2);
      if (d <= best) {
        best = d;
        nearest = feature;
      }
    }
  }
  return marker || nearest;
}

// Markers use a fixed minimum size for legibility. Only the saved tracks and
// via rings have copper dimensions. Pads show their centers, never their shape.
export function mapCanvas(canvas, board, geometry, state, onSelect, signal) {
  const ctx = canvas.getContext('2d');
  const { w, h, colors, center } = geometry;
  let width, height, ratio, cx, cy, scale = 1;
  const point = ([x, y]) => [width / 2 + (x - cx) * ratio, height / 2 + (y - cy) * ratio];
  const inverse = ([x, y]) => [cx + (x - width / 2) / ratio, cy + (y - height / 2) / ratio];

  function line(points) {
    ctx.moveTo(...point(points[0]));
    for (let i = 1; i < points.length; i++) ctx.lineTo(...point(points[i]));
  }

  function paint() {
    const dpr = Math.min(devicePixelRatio, 2);
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    if (width < 1 || height < 1) return;
    if (canvas.width !== Math.round(width * dpr)) canvas.width = Math.round(width * dpr);
    if (canvas.height !== Math.round(height * dpr)) canvas.height = Math.round(height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ratio = Math.max(.001, Math.min((width - 40) / w, (height - 66) / h)) * scale;
    const focusPoint = state.target || state.active?.at || center;
    cx = limit(cx, Math.min(focusPoint[0], center[0] - w / 2), Math.max(focusPoint[0], center[0] + w / 2));
    cy = limit(cy, Math.min(focusPoint[1], center[1] - h / 2), Math.max(focusPoint[1], center[1] + h / 2));
    ctx.beginPath();
    for (const ring of board.outlines) {
      line(ring);
      ctx.closePath();
    }
    ctx.fillStyle = '#10252e';
    ctx.fill('evenodd');
    ctx.strokeStyle = '#8eb2bb';
    ctx.lineWidth = 1.5;
    ctx.lineCap = ctx.lineJoin = 'round';
    ctx.stroke();

    const labels = [];
    const { selected, active, target, visible } = state;
    function draw({ item, kind, at, label, net }) {
      if (kind === 'Track') {
        ctx.beginPath();
        line(item.points);
        ctx.strokeStyle = colors.get(item.layer);
        ctx.lineWidth = Math.max(1, item.width_mm * ratio);
        ctx.stroke();
        return;
      }
      const [x, y] = point(at);
      const via = kind === 'Via';
      const r = via ? Math.max(2.5, item.diameter_mm * ratio / 2) : limit(.34 * ratio, 3.6, 9);
      if (x < -r || x > width + r || y < -r || y > height + r) return;
      ctx.fillStyle = via ? '#74e4ca' : '#ffda8a';
      ctx.beginPath();
      ctx.arc(x, y, r, 0, 2 * Math.PI);
      ctx.fill();
      ctx.strokeStyle = '#081a21';
      ctx.lineWidth = 1.2;
      ctx.stroke();
      if (item.drill_mm) {
        ctx.fillStyle = '#07171e';
        ctx.beginPath();
        ctx.arc(x, y, via ? Math.max(1, item.drill_mm * ratio / 2) : r * .46, 0, 2 * Math.PI);
        ctx.fill();
      }
      if (!via && (selected ? selected === net : visible.length < 65 || scale > 3)) {
        labels.push({ x, y, r, label });
      }
    }
    if (selected) {
      ctx.globalAlpha = .22;
      for (const feature of visible) if (feature.net !== selected) draw(feature);
      ctx.globalAlpha = 1;
      for (const feature of visible) if (feature.net === selected) draw(feature);
    } else {
      for (const feature of visible) draw(feature);
    }
    ctx.font = '12px monospace';
    const occupied = [];
    for (const { x, y, r, label } of labels) {
      const span = ctx.measureText(label).width + 8;
      const left = limit(x - span / 2, 2, width - span - 2);
      const top = y - r - 22;
      if (top < 0 || left + span > width ||
          occupied.some(([l, t, right]) => Math.abs(top - t) < 19 && left < right && left + span > l)) continue;
      occupied.push([left, top, left + span]);
      ctx.fillStyle = '#081b24db';
      ctx.fillRect(left, top, span, 17);
      ctx.fillStyle = '#ffe5ab';
      ctx.fillText(label, left + 4, top + 13);
      if (occupied.length >= 80) break;
    }
    const focus = target || (active && visible.includes(active) && active.at);
    if (focus) {
      const [x, y] = point(focus);
      ctx.strokeStyle = target ? '#ffbd62' : '#fff';
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      ctx.arc(x, y, 14, 0, 2 * Math.PI);
      ctx.stroke();
      ctx.beginPath();
      for (const [dx, dy] of [[1,0], [-1,0], [0,1], [0,-1]]) {
        ctx.moveTo(x + dx * 9, y + dy * 9);
        ctx.lineTo(x + dx * 21, y + dy * 21);
      }
      ctx.stroke();
    }
    const mm = 10 ** Math.floor(Math.log10(86 / ratio));
    const bar = 5 * mm * ratio < 86 ? 5 * mm : 2 * mm * ratio < 86 ? 2 * mm : mm;
    const size = w + ' × ' + h + ' mm';
    ctx.fillStyle = '#d5ebee';
    ctx.shadowColor = '#001315';
    ctx.shadowBlur = 4;
    if (ctx.measureText(size).width < width - 140) ctx.fillText(size, 8, height - 8);
    ctx.textAlign = 'right';
    ctx.fillText(Number(bar.toPrecision(2)) + ' mm', width - 8, height - 14);
    ctx.fillRect(width - 8 - ratio * bar, height - 9, ratio * bar, 2);
    ctx.textAlign = 'left';
    ctx.shadowBlur = 0;
  }

  function frame(at = center, factor = 1) {
    [cx, cy] = at;
    scale = factor;
    paint();
  }
  function zoom(factor, anchor = [width / 2, height / 2]) {
    const [x, y] = inverse(anchor);
    const next = limit(scale * factor, 1, 80);
    if (next === 1) return frame();
    frame([x - (x - cx) * scale / next, y - (y - cy) * scale / next], next);
  }
  function move(dx, dy) {
    if (scale <= 1) return false;
    frame([cx + dx * 44 / ratio, cy + dy * 44 / ratio], scale);
    return true;
  }
  function position(event) {
    const bounds = canvas.getBoundingClientRect();
    return [event.clientX - bounds.left, event.clientY - bounds.top];
  }
  canvas.onwheel = (event) => {
    if (event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    zoom(event.deltaY < 0 ? 1.2 : 1 / 1.2, position(event));
  };
  const pointers = new Map();
  let dragged = false;
  canvas.onpointerdown = (event) => {
    if (event.button !== 0) return;
    canvas.setPointerCapture(event.pointerId);
    if (!pointers.size) dragged = false;
    pointers.set(event.pointerId, position(event));
  };
  canvas.onpointermove = (event) => {
    const prev = pointers.get(event.pointerId);
    if (!prev) return;
    const now = position(event);
    const dx = now[0] - prev[0], dy = now[1] - prev[1];
    if (!dragged && Math.hypot(dx, dy) < 4) return;
    dragged = true;
    pointers.set(event.pointerId, now);
    if (pointers.size === 2) {
      const [x, y] = [...pointers.values()].find((p) => p !== now);
      const before = Math.hypot(prev[0] - x, prev[1] - y);
      if (before > 1) zoom(Math.hypot(now[0] - x, now[1] - y) / before, [(x + now[0])/2, (y + now[1])/2]);
    } else if (scale > 1) frame([cx - dx / ratio, cy - dy / ratio], scale);
  };
  canvas.onlostpointercapture = (event) => pointers.delete(event.pointerId);
  canvas.onpointerup = (event) => {
    if (dragged || pointers.size !== 1) return;
    const point = inverse(position(event));
    const radius = event.pointerType === 'touch' ? 15 : 8;
    onSelect(closest(state.visible, point, radius / ratio, ratio));
  };
  const observer = new ResizeObserver(paint);
  observer.observe(canvas);
  signal.addEventListener('abort', () => observer.disconnect(), { once: true });
  frame();
  return { fit: () => frame(), center: (at) => frame(at, 4), move, zoom, paint };
}
