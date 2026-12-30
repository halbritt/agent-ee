// Starter sketches are derived from form values. Only saved KiCad exports use
// preview.js. Never treat these ideal calculations as measured or simulated.
const $ = (id) => document.getElementById(id);
const number = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 4, useGrouping: false });

// HTML select values are strings. Submit the choice with its original JSON type.
export function starterValue(field, input) {
  if (field.type === 'select') return field.options[input.selectedIndex]?.value ?? '';
  return field.type === 'number' ? input.valueAsNumber : input.value;
}

function units(value, unit) {
  const prefixes = [[1e6, 'M'], [1e3, 'k'], [1, ''], [1e-3, 'm'], [1e-6, 'µ'], [1e-9, 'n']];
  const [scale, prefix] = prefixes.find(([scale]) => value >= scale) || [1e-9, 'n'];
  return number.format(value / scale) + ' ' + prefix + unit;
}

// IEC 60063 nominal values, one decade. The chosen value is still a design
// parameter. Component availability, tolerance and loading are separate.
const E24 = [10,11,12,13,15,16,18,20,22,24,27,30,33,36,39,43,47,51,56,62,68,75,82,91];

// Suggest numbers in the input's own units. Rounding a lower bound down
// could give a user a frequency that the same dialog would then reject.
export function cutoffRange(nf, min, max) {
  const k = 1 / (2 * Math.PI * nf * 1e-9);
  function bound(hz, round) {
    const scale = 10 ** (5 - Math.floor(Math.log10(hz)));
    return round(hz * scale) / scale;
  }
  return [bound(k / max, Math.ceil), bound(k / min, Math.floor)];
}

export function resistorFor(hz, nf, min, max, series) {
  const k = 1 / (2 * Math.PI * nf * 1e-9);
  const ideal = k / hz;
  if (!(Number.isFinite(ideal) && Math.round(ideal) >= min && Math.round(ideal) <= max)) return null;
  const choices = [];
  if (series === 'E24') {
    for (let scale = 1; scale * 10 <= max; scale *= 10) {
      for (const value of E24) choices.push(value * scale);
    }
  } else choices.push(Math.round(ideal));
  let best = null;
  for (const r of choices) {
    if (r < min || r > max) continue;
    const error = (k / r / hz - 1) * 100;
    if (!best || Math.abs(error) < Math.abs(best.error)) best = { r, hz: k / r, error };
  }
  return best;
}

export function chooseCutoff(dialog) {
  const r = $('value-resistance_ohm'), c = $('value-capacitance_nf');
  if (!c.reportValidity()) return;
  const nf = c.valueAsNumber, min = Number(r.min), max = Number(r.max);
  const k = 1 / (2 * Math.PI * nf * 1e-9);
  dialog('Choose a cutoff', $('cutoff-form').content.cloneNode(true));
  const target = $('target-hz'), form = $('tune'), message = $('match');
  $('filter-info').textContent = 'Keep the ' + nf + ' nF capacitor and choose R1 for the ideal unloaded filter.';
  if (r.validity.valid) target.value = String(Number((k / r.valueAsNumber).toPrecision(8)));
  function update() {
    const value = resistorFor(target.valueAsNumber, nf, min, max, $('series').value);
    $('apply-cutoff').disabled = !value;
    message.classList.toggle('error', !value);
    if (!value) {
      const [low, high] = cutoffRange(nf, min, max);
      message.textContent = 'Try a cutoff between ' + low + ' Hz and ' + high +
        ' Hz or change the capacitance.';
      return null;
    }
    const delta = Math.abs(value.error) < .005 ? 'within 0.005% of target' :
      Math.abs(value.error).toFixed(2) + '% ' + (value.error > 0 ? 'above' : 'below') + ' target';
    message.textContent = 'R1 at ' + value.r.toLocaleString('en-US') + ' Ω gives ' +
      units(value.hz, 'Hz') + ', ' + delta + '.';
    return value.r;
  }
  form.oninput = update;
  form.onsubmit = (event) => {
    event.preventDefault();
    const resistance = update();
    if (!resistance) return;
    r.value = resistance;
    r.dispatchEvent(new Event('input', { bubbles: true }));
    $('dialog').close();
    r.focus();
  };
  update();
  target.focus();
  target.select();
}

// Draft diagrams interpolate only bounded numbers from the known starter and
// literal component labels. Never insert the project name or server text here.
function outline(width, height, thickness) {
  const w = width, h = height;
  const project = (x, y, z = 0) => [.90 * x - .67 * y, .35 * x + .51 * y - z];
  const point = (...coords) => project(...coords).join(',');
  const plane = (x, y, z = 0) => 'matrix(.90 .35 -.67 .51 ' + project(x, y, z).join(' ') + ')';
  const polygon = (fill, ...points) => '<polygon fill="' + fill + '" points="' + points.join(' ') + '"/>';
  const box = (x, y, z, length, depth, thickness, [top, front, side]) => {
    const a = point(x, y, z), b = point(x + length, y, z);
    const c = point(x + length, y + depth, z), d = point(x, y + depth, z);
    const e = point(x + length, y, z - thickness);
    const f = point(x + length, y + depth, z - thickness);
    const g = point(x, y + depth, z - thickness);
    return polygon(front, d, c, f, g) + polygon(side, c, b, e, f) + polygon(top, a, b, c, d);
  };
  const metal = ['url(#alloy)', '#829492', '#607781'];
  const terminal = (x) => {
    let result = `<g transform="${plane(x, h/2)}">
      <path d="M-1.45-2.72H1.45V2.72H-1.45Z" class="silk"/>
      <path d="M-1.25-2.5L${Math.min(4, w-x)} -3.5V1.5L1 2.6Z" fill="#012821" opacity=".4"/>
      </g>`;
    for (const y of [h/2 - 1.27, h/2 + 1.27]) {
      result += box(x - 1.18, y - 1.18, 2.5, 2.36, 2.36, 2.5, ['#303b40', '#111a21', '#202831']);
      result += box(x - .32, y - .32, 8.5, .64, .64, 6, ['#fff0c1', 'url(#pin)', '#bd8123']);
    }
    return result;
  };
  const passive = (x, y, rotate, body) => {
    const section = (offset, length, colors) => rotate
      ? box(x - .4, y + offset, .65, .8, length, .65, colors)
      : box(x + offset, y - .4, .65, length, .8, .65, colors);
    return `<g transform="${plane(x, y)} rotate(${rotate ? 90 : 0})">
       <rect x="-1.18" y="-.47" width=".9" height=".94" rx=".15" fill="url(#alloy)"/>
       <rect x=".28" y="-.47" width=".9" height=".94" rx=".15" fill="url(#alloy)"/>
      </g>` + section(-.8, .32, metal) + section(-.48, .96, body) + section(.48, .32, metal);
  };

  const spanX = w * .90 + h * .67, spanY = w * .35 + h * .51;
  // The taller input header, not the outline, can be the uppermost point.
  const top = Math.min(0, project(2.5 - .32, h/2 - 1.27 - .32, 8.5)[1]);
  const bottom = spanY + thickness;
  const scale = Math.min(630 / spanX, 352 / (bottom - top));
  const t = 1 / scale, inset = 38 * t;
  const a = point(0, h, -thickness), b = point(w, h, -thickness), c = point(w, 0, -thickness);
  const rx = w * .4, cx = w * .64;
  const signal = h/2 - 1.27, ground = h/2 + 1.27;
  const dim = (size, x, y, rotation) => {
    const [sx, sy] = project(x, y, -thickness);
    return `<text class="dimension" transform="translate(${sx},${sy}) scale(${t}) rotate(${rotation})">${size} mm</text>`;
  };
  return `<svg viewBox="0 0 840 458" role="img" aria-label="Concept sketch of a ${w} by ${h} mm board, ${thickness} mm thick, with two 2-pin headers, a resistor and a capacitor">
    <defs>
      <linearGradient id="mask" x2="94%" y2="100%"><stop stop-color="#14816c"/><stop offset=".53" stop-color="#087865"/><stop offset="1" stop-color="#095647"/></linearGradient>
      <linearGradient id="alloy" x2="5%" y2="100%"><stop stop-color="#708b93"/><stop offset=".6" stop-color="#fff"/><stop offset="1" stop-color="#96b5be"/></linearGradient>
      <linearGradient id="pin" x2="20%" y2="96%"><stop stop-color="#ffdd87"/><stop offset=".65" stop-color="#fff2c9"/><stop offset="1" stop-color="#ecac48"/></linearGradient>
      <filter id="shadow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="${15*t}"/></filter>
    </defs>
    <g transform="translate(${420-scale*(w*.90-h*.67)/2},${210-scale*(top+bottom)/2}) scale(${scale})">
      <polygon fill="#010e12" opacity=".65" filter="url(#shadow)" transform="translate(0,${24*t})" points="${point(0,0)} ${point(w,0)} ${b} ${a}"/>
      ${box(0, 0, 0, w, h, thickness, ['url(#mask)', '#b2a15e', '#8d804f'])}
      ${box(0, 0, 0, w, h, .17, ['url(#mask)', '#72d5b1', '#54a989'])}
      <g transform="${plane(0, 0)}">
        <g class="board-text" font-size="1">
          <text x="${w/2}" y="2.3">RC LPF</text>
          <text x="3" y="${signal - 3.7}">IN</text>
          <text x="${w-2}" y="${signal - 3.7}">OUT</text>
          <text x="2.5" y="${ground + 3.2}">GND</text>
          <text x="${w-2.5}" y="${ground + 3.2}">GND</text>
          <text x="2.5" y="${ground + 4.35}">J1</text>
          <text x="${w-2.5}" y="${ground + 4.35}">J2</text>
          <text x="${rx}" y="${signal-1.3}">R1</text>
          <text x="${cx+2}" y="${h/2}">C1</text>
        </g>
        <g fill="none" stroke="#a5efda" stroke-width=".08" stroke-dasharray=".32 .2">
          <path d="M2.5 ${signal}H${rx-.7}m1.4 0H${w-2.5}M${cx} ${signal}v.55M2.5 ${ground}H${w-2.5}M${cx} ${ground}v-.55"/>
        </g>
      </g>
      ${terminal(2.5)}
      ${passive(rx, signal, false, ['#26303c', '#b9c6c4', '#96afb0'])}
      ${passive(cx, h/2, true, ['#efd7a3', '#a1865d', '#7f6948'])}
      ${terminal(w - 2.5)}
      <g class="guides" stroke-width="${t * 1.2}">
        <path d="M${a}l${-inset} ${inset*.8}M${b}l${-inset} ${inset*.8}M${a}l${-inset} ${inset*.8}l${w*.9} ${w*.35}"/>
        <path d="M${c}l${inset} ${inset*.4}M${b}l${inset} ${inset*.4}M${c}l${inset} ${inset*.4}l${-h*.67} ${h*.51}"/>
      </g>
      <g transform="translate(${-inset},${inset*.8})">${dim(w, w/2, h, 21.25)}</g>
      <g transform="translate(${inset},${inset*.4})">${dim(h, w, h/2, -37.28)}</g>
    </g>
  </svg>`;
}

function circuit(r, c) {
  return `<svg viewBox="0 0 780 370" class="schematic" role="img" aria-label="Low-pass circuit. A ${r} resistor connects input to output. A ${c} capacitor connects output to the common ground.">
    <g fill="none" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">
      <path class="wire" d="M90 118H230m120 0H690M470 118v68m0 20v66M90 272H690m-300 0v32"/>
      <path class="part" d="M230 118h10l10-19 17 38 16-38 16 38 16-38 16 38 9-19h10M432 186h76m-76 20h76M366 304h48m-40 10h32m-24 10h16"/>
      <g class="terminal"><rect x="78" y="106" width="24" height="24" rx="2"/><circle cx="90" cy="272" r="12"/>
        <rect x="678" y="106" width="24" height="24" rx="2"/><circle cx="690" cy="272" r="12"/></g>
      <path class="boundary" d="M65 86H44v218h21M715 86h21v218h-21"/>
    </g>
    <g class="node"><circle cx="470" cy="118" r="6"/><circle cx="470" cy="272" r="6"/><circle cx="390" cy="272" r="6"/></g>
    <text x="90" y="64">J1</text><text x="690" y="64">J2</text>
    <g class="pins">
      <text x="90" y="125">1</text><text x="690" y="125">1</text>
      <text x="90" y="279">2</text><text x="690" y="279">2</text>
    </g>
    <text x="154" y="102">IN</text><text x="609" y="102">OUT</text>
    <text x="287" y="68">R1 · ${r}</text><text x="594" y="205">C1 · ${c}</text>
    <text x="390" y="356">GND</text>
  </svg>`;
}

// A log frequency axis spanning two decades either side of the cutoff.
function graph(cutoff) {
  const x = (fraction) => 54 + 478 * fraction;
  const gain = (fraction) => -10 * Math.log10(1 + 10 ** (8 * fraction - 4));
  const y = (fraction) => 27 - 2.25 * gain(fraction);
  const line = Array.from({ length: 161 }, (_, i) =>
    x(i/160).toFixed(2) + ',' + y(i/160).toFixed(2)).join(' ');
  const labels = [0, .25, .5, .75, 1].map((f) => `
      <path d="M${x(f)} 15V120" class="${f === .5 ? 'marker' : 'axis'}"/>
      <text class="${f === 0 ? 'first-tick' : f === 1 ? 'last-tick' : f === .5 ? 'center-tick' : 'mid-tick'}"
        x="${x(f)}" y="145">${units(cutoff * 10 ** (f*4 - 2), 'Hz')}</text>`).join('');
  $('chart').innerHTML = `<svg viewBox="0 0 584 154" role="img" aria-label="Ideal low-pass magnitude. Minus three decibels at ${units(cutoff, 'Hz')}, with a high-frequency slope of minus twenty decibels per decade.">
    <defs><linearGradient id="wash" x2="0" y2="100%"><stop stop-color="#27ac89" stop-opacity=".22"/><stop offset="1" stop-color="#27ac89" stop-opacity="0"/></linearGradient></defs>
    <path class="axis" d="M54 27H532M54 72H532M54 117H532"/>
    <text x="26" y="32">0 dB</text><text x="26" y="77">−20</text><text x="26" y="122">−40</text>
    ${labels}
    <polygon points="54,118 ${line} 532,118" fill="url(#wash)"/>
    <polyline points="${line}" stroke="currentColor" fill="none" stroke-width="3"/>
    <circle cx="${x(.5)}" cy="${y(.5)}" r="5" fill="currentColor"/>
    <text x="${x(.5)+45}" y="23" class="annotation">−3 dB</text>
  </svg>`;
}

export function showDraft(starter, values, mode, plan, valid, building = false) {
  const rc = mode === 'starter' && starter.id === 'rc-low-pass';
  const brief = mode === 'prose' && !building;
  $('draft').hidden = false;
  $('draft').querySelector('.eyebrow').textContent = brief ? 'Design brief' : 'Design preview';
  $('brief-guide').hidden = !brief;
  $('drawing').hidden = brief;
  $('plans').hidden = !rc;
  $('response').hidden = !rc || !valid;
  $('advice').hidden = rc;
  const drawing = $('drawing');
  const parameters = ['width_mm', 'height_mm', 'capacitance_nf', 'resistance_ohm'];
  // Older starter builds were always 1.2 mm and have no saved thickness.
  const thickness = values?.thickness_mm ?? 1.2;
  if (!rc || !valid || !Number.isFinite(thickness) || thickness <= 0 ||
      !parameters.every((key) => Number.isFinite(values[key]) && values[key] > 0)) {
    $('response').hidden = true;
    drawing.textContent = rc ? 'Enter valid component values and dimensions to update the preview.'
      : 'Board images come from the saved KiCad project.';
    $('legend').textContent = '';
    return;
  }
  const { width_mm: w, height_mm: h, resistance_ohm: r, capacitance_nf: nf } = values;
  const c = nf * 1e-9, tau = r * c, cutoff = 1 / (2 * Math.PI * tau);
  drawing.innerHTML = plan === 'outline' ? outline(w, h, thickness) : circuit(units(r, 'Ω'), units(c, 'F'));
  $('legend').textContent = plan === 'outline'
    ? 'Concept only · ' + thickness + ' mm nominal thickness · Build for placement and routing.'
    : 'Circuit intent · Build to generate the KiCad schematic.';
  $('cutoff').textContent = units(cutoff, 'Hz');
  $('tau').textContent = units(tau, 's');
  graph(cutoff);
}
