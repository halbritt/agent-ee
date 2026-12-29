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

function bounds(rings) {
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  for (const ring of rings) for (const [x, y] of ring) {
    left = Math.min(left, x);
    top = Math.min(top, y);
    right = Math.max(right, x);
    bottom = Math.max(bottom, y);
  }
  return { left, top, right, bottom };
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
      // Layer-specific copper can differ on opposite sides of a plated hole.
      // Older saved boards have pad centers only.
      const faces = [];
      for (const layer of pad.layers) {
        const rings = pad.outlines?.[layer];
        if (!rings?.length) continue;
        faces.push({ layer, rings, bounds: bounds(rings) });
      }
      const drillBounds = pad.holes?.length ? bounds(pad.holes) : null;
      const feature = { kind: 'Pad', label, item: pad, at: pad.at, net, layers: pad.layers, faces, drillBounds };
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
  // Draw the top traces last, followed by pads and vias.
  const features = [...layers].reverse().flatMap((layer) => traces.get(layer)).concat(markers);
  return { colors, features, w, h, center: [x + w / 2, y + h / 2] };
}

function distance([px, py], [x, y], [u, v]) {
  const dx = u - x, dy = v - y;
  const t = limit(((px - x) * dx + (py - y) * dy) / (dx * dx + dy * dy || 1), 0, 1);
  return Math.hypot(px - x - t * dx, py - y - t * dy);
}

// Use the same even-odd rule for pointer selection as for canvas fill, so a
// custom-pad cutout remains transparent even if the pad spans several layers.
function contains(rings, [x, y]) {
  let inside = false;
  for (const ring of rings) {
    let [u, v] = ring.at(-1);
    for (const [a, b] of ring) {
      if ((b > y) !== (v > y) && x < a + (u - a) * (y - b) / (v - b)) inside = !inside;
      u = a;
      v = b;
    }
  }
  return inside;
}

export function closest(features, point, tolerance, ratio, shown) {
  let nearest, marker, hit, best = tolerance, bestMarker = Infinity, bestHit = Infinity;
  for (const feature of features) {
    if (shown && !feature.layers.some((layer) => shown.has(layer))) continue;
    const { item, kind } = feature;
    if (kind !== 'Track') {
      const d = Math.hypot(point[0] - item.at[0], point[1] - item.at[1]);
      // A routed segment may terminate anywhere on the pad. The visible pad
      // takes priority over the trace underneath, even far from the center.
      const faces = feature.faces?.filter((f) => !shown || shown.has(f.layer));
      const r = kind === 'Via' ? item.diameter_mm / 2 : limit(.34 * ratio, 3.6, 9) / ratio;
      const direct = faces?.length ? faces.some((f) => contains(f.rings, point)) : d <= r;
      if (direct && d <= bestHit) {
        bestHit = d;
        hit = feature;
      } else if (!faces?.length && d <= tolerance * .8 && d < bestMarker) {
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
  return hit || marker || nearest;
}

// Index occupied screen cells so testing a label depends only on its pixel
// size. Include all visible copper, even when a different net is selected.
function labelSpace(width, height) {
  const cell = 3;
  const columns = Math.ceil(width / cell), rows = Math.ceil(height / cell);
  const taken = new Uint8Array(columns * rows);

  function reserve(left, top, right, bottom) {
    const first = Math.max(0, Math.floor(left / cell));
    const last = Math.min(columns, Math.ceil(right / cell));
    if (first >= last) return;
    const end = Math.min(rows, Math.ceil(bottom / cell));
    for (let row = Math.max(0, Math.floor(top / cell)); row < end; row++) {
      taken.fill(1, row * columns + first, row * columns + last);
    }
  }

  // Cover only the strip crossed by a diagonal trace, clipped to the viewport.
  function segment([x, y], [u, v], radius) {
    if (Math.max(x, u) + radius < 0 || Math.min(x, u) - radius > width) return;
    const start = Math.max(0, Math.floor((Math.min(y, v) - radius) / cell));
    const end = Math.min(rows, Math.ceil((Math.max(y, v) + radius) / cell));
    const at = (h) => x + (u - x) * limit((h - y) / (v - y), 0, 1);
    for (let row = start; row < end; row++) {
      const a = y === v ? x : at(row * cell - radius);
      const b = y === v ? u : at((row + 1) * cell + radius);
      reserve(Math.min(a, b) - radius, row * cell, Math.max(a, b) + radius, (row + 1) * cell);
    }
  }

  function place({ x, top, bottom }, span) {
    if (span + 4 > width) return;
    const shift = Math.min(12, span / 3);
    for (const y of [top - 22, bottom + 5]) {
      if (y < 2 || y + 17 > height - 28) continue;
      for (const dx of [0, -shift, shift]) {
        const left = limit(x - span / 2 + dx, 2, width - span - 2);
        const right = left + span;
        const first = Math.floor((left - 1) / cell), last = Math.ceil((right + 1) / cell);
        let free = true;
        for (let row = Math.floor((y - 1) / cell); free && row * cell < y + 18; row++) {
          for (let col = first; col < last; col++) {
            if (taken[row * columns + col]) { free = false; break; }
          }
        }
        if (!free) continue;
        reserve(left, y, right, y + 17);
        return [left, y];
      }
    }
  }

  return { reserve, segment, place };
}

// Cache each native contour in millimeters. Zooming and panning change only
// the transform, so curves or slots don't need to be rebuilt for every frame.
export function mapCanvas(canvas, board, geometry, state, onSelect, signal) {
  const ctx = canvas.getContext('2d');
  const { w, h, colors, center } = geometry;
  const paths = new WeakMap();
  let width, height, ratio, cx, cy, scale = 1;
  const point = ([x, y]) => [width / 2 + (x - cx) * ratio, height / 2 + (y - cy) * ratio];
  const inverse = ([x, y]) => [cx + (x - width / 2) / ratio, cy + (y - height / 2) / ratio];

  function line(points) {
    ctx.moveTo(...point(points[0]));
    for (let i = 1; i < points.length; i++) ctx.lineTo(...point(points[i]));
  }

  function fillContours(rings) {
    let path = paths.get(rings);
    if (!path) {
      path = new Path2D();
      for (const ring of rings) {
        path.moveTo(...ring[0]);
        for (let i = 1; i < ring.length; i++) path.lineTo(...ring[i]);
        path.closePath();
      }
      paths.set(rings, path);
    }
    ctx.save();
    ctx.translate(width / 2, height / 2);
    ctx.scale(ratio, ratio);
    ctx.translate(-cx, -cy);
    ctx.fill(path, 'evenodd');
    ctx.restore();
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
    const { selected, active, target, visible, shown } = state;
    const focusAt = target || (active && visible.includes(active) && active.at);
    const focus = focusAt && point(focusAt);
    const space = (selected || visible.length < 65 || scale >= 3) && labelSpace(width, height);
    if (space && focus) space.reserve(focus[0] - 24, focus[1] - 24, focus[0] + 24, focus[1] + 24);
    function draw({ item, kind, at, label, net, faces, drillBounds }) {
      if (kind === 'Track') {
        ctx.beginPath();
        line(item.points);
        ctx.strokeStyle = colors.get(item.layer);
        ctx.lineWidth = Math.max(1, item.width_mm * ratio);
        ctx.stroke();
        if (space) for (let i = 1; i < item.points.length; i++) {
          space.segment(point(item.points[i - 1]), point(item.points[i]), ctx.lineWidth / 2);
        }
        return;
      }
      const [x, y] = point(at);
      const via = kind === 'Via';
      const copper = faces?.filter((f) => shown.has(f.layer));
      const r = via ? Math.max(2.5, item.diameter_mm * ratio / 2) : limit(.34 * ratio, 3.6, 9);
      let top = y - r, bottom = y + r;
      function reserveContour(box) {
        const [l, t] = point([box.left, box.top]);
        const [u, b] = point([box.right, box.bottom]);
        space.reserve(l, t, u, b);
        top = Math.min(top, t);
        bottom = Math.max(bottom, b);
      }
      ctx.fillStyle = via ? '#74e4ca' : '#ffda8a';
      if (copper?.length) {
        for (const face of copper) {
          fillContours(face.rings);
          if (space) reserveContour(face.bounds);
        }
      } else {
        if (x < -r || x > width + r || y < -r || y > height + r) return;
        if (space) space.reserve(x - r - 1, top - 1, x + r + 1, bottom + 1);
        ctx.beginPath();
        ctx.arc(x, y, r, 0, 2 * Math.PI);
        ctx.fill();
        ctx.strokeStyle = '#081a21';
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
      ctx.fillStyle = '#07171e';
      if (item.holes?.length) {
        fillContours(item.holes);
        if (space) reserveContour(drillBounds);
      } else if (item.drill_mm) {
        ctx.beginPath();
        const drill = Math.max(1, via || copper?.length ? item.drill_mm * ratio / 2 : r * .46);
        if (space) space.reserve(x - drill, y - drill, x + drill, y + drill);
        ctx.arc(x, y, drill, 0, 2 * Math.PI);
        ctx.fill();
      }
      if (space && !via && (!selected || selected === net) && x >= 0 && x <= width && y >= 0 && y <= height) {
        if (focus && Math.abs(x - focus[0]) < 24 && Math.abs(y - focus[1]) < 24) {
          top = Math.min(top, focus[1] - 24);
          bottom = Math.max(bottom, focus[1] + 24);
        }
        labels.push({ x, top, bottom, label });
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
    let drawn = 0;
    for (const candidate of labels) {
      const { label } = candidate;
      const span = ctx.measureText(label).width + 8;
      const position = space.place(candidate, span);
      if (!position) continue;
      const [left, top] = position;
      ctx.fillStyle = '#081b24db';
      ctx.fillRect(left, top, span, 17);
      ctx.fillStyle = '#ffe5ab';
      ctx.fillText(label, left + 4, top + 13);
      if (++drawn >= 80) break;
    }
    if (focus) {
      const [x, y] = focus;
      ctx.beginPath();
      ctx.arc(x, y, 14, 0, 2 * Math.PI);
      for (const [dx, dy] of [[1,0], [-1,0], [0,1], [0,-1]]) {
        ctx.moveTo(x + dx * 9, y + dy * 9);
        ctx.lineTo(x + dx * 21, y + dy * 21);
      }
      ctx.lineWidth = 4.5;
      ctx.strokeStyle = '#061921';
      ctx.stroke();
      ctx.lineWidth = 2;
      ctx.strokeStyle = target ? '#ffbd62' : '#fff';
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
    onSelect(closest(state.visible, point, radius / ratio, ratio, state.shown));
  };
  const observer = new ResizeObserver(paint);
  observer.observe(canvas);
  signal.addEventListener('abort', () => observer.disconnect(), { once: true });
  frame();
  return { fit: () => frame(), center: (at) => frame(at, 3), move, zoom, paint };
}
