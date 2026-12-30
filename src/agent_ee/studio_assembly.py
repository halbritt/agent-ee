"""A printable, self-contained hand assembly guide derived from the saved PCB."""
from collections import defaultdict
from html import escape
import math
import re


_STYLE = """
* { box-sizing: border-box }
body { max-width: 960px; margin: 2em auto; padding: 0 20px; font: 15px/1.45 system-ui, sans-serif; color: #112d35 }
table { width: 100%; table-layout: fixed; border-collapse: collapse }
td { padding: 0 }
h1 { margin: 0; font-size: 1.8em; line-height: 1.2 }
h1, bdi { white-space: pre-wrap }
h2 { font-size: 1.15em; margin: 0 0 .25em }
header { border-bottom: 3px solid #146955 }
small { font-size: .9em; color: #355760 }
article { display: grid; grid-template-columns: 36% 1fr; gap: 1.25em; align-items: center;
          padding: .9em 0; border-bottom: 1px solid #a4c0bc; break-inside: avoid }
.maps { display: grid; grid-template-columns: 56% 44%; align-items: center }
figure { margin: 0; min-width: 0; text-align: center }
figure + figure { border-left: 1px solid #b5c9c8; padding-left: .6em }
figcaption { font-size: .82em; font-weight: 650; margin-top: .25em }
figure svg { display: block; width: 100%; height: 92px }
.pin { font-weight: 650; color: #154f46 }
.notice { border-left: 3px solid #ad4b1f; padding-left: .7em; color: #84340c; break-inside: avoid }
section, p, h1 { overflow-wrap: anywhere; min-width: 0 }
input { width: 1em; height: 1em; margin: 0 .6em 0 0; vertical-align: middle; accent-color: #146955 }
article:has(input:checked) h2 { color: #146955; text-decoration: line-through }
p { margin: .4em 0 .75em }
@media screen and (max-width: 620px) { article { grid-template-columns: 1fr; gap: .6em } }
@media print {
  body { margin: 0; padding: 0; font-size: 9pt }
  thead, tr { break-inside: avoid }
  h1 { font-size: 14pt }
  article { padding: .6em 0 }
  figure svg { height: 70px }
}
"""


def _number(value):
    if not math.isfinite(value):
        raise ValueError('Non-finite board coordinate')
    return f'{value:.6f}'.rstrip('0').rstrip('.')


def _contour(points):
    return 'M' + 'L'.join(f'{_number(x)} {_number(y)}' for x, y in points) + 'Z'


def _pin_order(text):
    return (0, int(text)) if text.isdecimal() else (1, text)


def _offset(at, origin, *, placement=False):
    """Front-view distances at native nm precision, including overhanging origins."""
    directions = []
    for position, base, positive, negative in zip(at, origin, ('right', 'down'), ('left', 'up')):
        delta = round(position - base, 6)
        if delta or placement:
            mm = f'{abs(delta):.3f}' if placement and delta == round(delta, 3) else _number(abs(delta))
            directions.append(f'{mm} mm {positive if delta >= 0 else negative}')
    if placement:
        return ' · '.join(directions)
    return 'from origin, ' + ' and '.join(directions) if directions else 'at the footprint origin'


def _pad_view(pins, side):
    """Enlarge the mounting face without mirroring or rotating bottom components."""
    if not pins:
        return ''
    xs, ys = zip(*(at for _, _, at in pins))
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    scale = 76 / span if span else 1
    radius = min(5, max(.65, 24 / max(1, len(set(xs)) - 1, len(set(ys)) - 1)))
    dots, first = [], []
    for number, _, (x, y) in pins:
        x, y = 68 + (x - x0) * scale, 50 + (y - y0) * scale
        if number == '1':
            first.append((x, y))
        else:
            dots.append(f'<circle cx="{_number(x)}" cy="{_number(y)}" r="{_number(radius)}"/>')
    # Keep the digit legible even for dense arrays. The leader ends at the
    # exact center. Repeated pad numbers have no unique pin to point at.
    leader = ''
    if len(first) == 1:
        x, y = first[0]
        end, start = (10, 8) if x <= 68 else (126, -8)
        leader = f"""
    <g transform="translate({end} {_number(y)})">
      <path d="M{start} 0H{_number(x - end)}" stroke="#142e38" stroke-width="1.8"/>
      <text y="7" text-anchor="middle" font-size="20" font-weight="700" fill="#142e38">1</text>
    </g>"""
    size = max(2, radius * 2.5)
    squares = ''.join(f'<rect x="{_number(x - size / 2)}" y="{_number(y - size / 2)}" '
                      f'width="{_number(size)}" height="{_number(size)}" fill="#142e38" '
                      f'stroke="white" stroke-width=".6"/>'
                      for x, y in first)
    return f"""<figure>
    <svg viewBox="0 0 136 100" role="img" aria-label="{side} pad centers viewed from the front">
      {leader}<g fill="#297969" stroke="white" stroke-width=".4">{''.join(dots)}</g>{squares}
    </svg><figcaption>{side} pads · front view</figcaption></figure>"""


def _pin_notes(pins, origin, hidden):
    first = [(net, at) for number, net, at in pins if number == '1']
    others = [(number, net) for number, net, _ in pins if number and number != '1']
    if len(first) == 1:
        net, at = first[0]
        note = f'Pad 1 → {escape(net)} · {_offset(at, origin)}'
    elif first:
        note = f'{len(first)} pads numbered 1. Check the footprint in KiCad.'
        others = [('1', net) for net, _ in first] + others
    elif others:
        note = 'No pad numbered 1 shown on this face.'
    else:
        note = 'No numbered copper pads shown on this face.'
    labels = [f'{escape(n)} → {escape(net)}' for n, net in others[:16]]
    if len(others) > 16:
        labels.append(f'{len(others) - 16} more in Studio’s Nets view')
    if hidden:
        labels.append('Some pads are outside this face or have no layer data. Check KiCad.')
    return f'<div class="pin">{note}</div><small>{" · ".join(labels)}</small>'


def guide(board, bom, name, thickness, *, display_name=None, fit_warnings=()):
    """Keep both faces in KiCad's front view, independent of fabrication origins."""
    x0, y0 = board['origin']
    w, h = board['width_mm'], board['height_mm']
    if min(w, h) <= 0 or not board['outlines']:
        raise ValueError('No measurable outline')
    xs, ys = zip((x0, y0), (x0 + w, y0 + h), *(item['at'] for item in board['placements']))
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    scale = max(width, height) / 100
    margin = 6 * scale
    view = ' '.join(map(_number, (min(xs) - margin, min(ys) - margin, width + 2 * margin, height + 2 * margin)))
    outline = ''.join(_contour(ring) for ring in board['outlines'] if ring)
    placements, pins = defaultdict(list), defaultdict(list)
    for item in board['placements']:
        placements[item['ref']].append(item)
    layers = board.get('layers') or ['F.Cu', 'B.Cu']
    faces = {'Top': layers[0], 'Bottom': layers[-1]}
    pads = defaultdict(list)
    for net in board['nets']:
        for pad in net['pads']:
            pins[pad['ref']].append((pad, net['name'] or 'unnamed net'))
            x, y = pad['at']
            for side, layer in faces.items():
                if layer in pad.get('layers', []):
                    pads[side].append(f'<circle cx="{_number(x)}" cy="{_number(y)}" r="{_number(scale * .75)}"/>')
    context = ''.join(f'<g id="{side}" fill="#91a6aa">{"".join(dots)}</g>' for side, dots in pads.items())

    size = f'{_number(w)} × {_number(h)} mm'
    if thickness is not None:
        size += f' · {_number(thickness)} mm nominal thickness'
    parts = []
    seen = set()
    for row in bom:
        refs = re.findall(r'[^,\s]+', row['references'])
        if len(refs) != row['quantity']:
            raise ValueError('BOM quantity differs from reference count')
        for ref in refs:
            if ref in seen or len(placements[ref]) != 1:
                raise ValueError(f'Expected one board location for {ref}')
            seen.add(ref)
            item = placements[ref][0]
            side = 'Bottom' if item['back'] else 'Top'
            x, y = item['at']
            pos = _offset(item['at'], board['origin'], placement=True)
            visible = [(pad['number'], net, pad['at']) for pad, net in pins[ref]
                       if faces[side] in pad.get('layers', [])]
            visible.sort(key=lambda p: _pin_order(p[0]))
            marks = f'<use href="#{side}"/>' if pads.get(side) else ''
            notes = _pin_notes(visible, item['at'], len(visible) != len(pins[ref]))
            parts.append(f"""
<article>
  <div class="maps">
    <figure><svg viewBox="{view}" role="img" aria-label="{escape(ref)} origin from the front">
      <use href="#board"/>{marks}
      <g transform="translate({_number(x)} {_number(y)}) scale({_number(scale)})">
        <path d="M-5 0H5M0 -5V5" stroke="white" stroke-width="3"/>
        <path d="M-5 0H5M0 -5V5" stroke="#a0320e" stroke-width="1.7"/>
      </g>
    </svg><figcaption>Footprint origin</figcaption></figure>
    {_pad_view(visible, side)}
  </div>
  <section>
    <h2><label><input type="checkbox">{escape(ref)} · {escape(row['value'])}</label></h2>
    <div>{escape(row['footprint'])}</div>
    <div><b>{side}</b> · {pos} · {_number(item['angle'])}°</div>
    {notes}
  </section>
</article>""")
    if not parts:
        raise ValueError('The hand assembly BOM is empty')
    title = escape(display_name or name)
    filename = f'<bdi>{escape(name)}</bdi> · ' if display_name and display_name != name else ''
    # A table header repeats the project and board on multi-page printouts.
    rows = ''.join(f'<tr><td>{part}</td></tr>' for part in parts)
    warnings = ''.join(f'<p class="notice">{escape(text)}</p>' for text in fit_warnings)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{title} · Hand assembly</title><style>{_STYLE}</style></head>
<body><main><table role="presentation"><thead><tr><td><header><small>agent-ee Studio · Hand assembly</small>
<h1 dir="auto">{title}</h1><p>{filename}{size} · {len(parts)} {"placement" if len(parts) == 1 else "placements"}</p>
</header></td></tr></thead><tbody><tr><td>
{warnings}
<p>Both diagrams look from the front, even for bottom parts. The cross marks the footprint origin
measured from the top left of the board bounds. Angles follow KiCad conventions.</p>
<p>The detail shows pad centers on the mounting face. Squares mark pads numbered 1.
Check polarity and orientation against the component data and KiCad fabrication layers.
Print to keep your checkmarks.</p>
<svg width="0" height="0" aria-hidden="true"><defs><g id="board">
<path d="{outline}" fill="#edf4f1" fill-rule="evenodd" stroke="#294449" stroke-width="{_number(.65 * scale)}"/>
</g>{context}</defs></svg>
</td></tr>{rows}</tbody></table></main></body></html>"""
