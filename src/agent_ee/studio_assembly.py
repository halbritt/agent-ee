"""A printable, self-contained hand assembly guide derived from the saved PCB."""
from collections import defaultdict
from html import escape
import math
import re


_STYLE = """
* { box-sizing: border-box }
body { max-width: 880px; margin: 2em auto; padding: 0 20px; font: 15px/1.5 system-ui, sans-serif; color: #112d35 }
h1 { margin: 0; font-size: 1.8em }
h2 { font-size: 1.15em; margin: 0 0 .25em }
header { border-bottom: 3px solid #146955 }
small { font-size: .9em; color: #355760 }
article { display: grid; grid-template-columns: 28% 1fr; gap: 1.4em; align-items: center;
          padding: 1em 0; border-bottom: 1px solid #a4c0bc; break-inside: avoid }
svg { width: 100%; max-height: 125px }
section, p, h1 { overflow-wrap: anywhere; min-width: 0 }
input { width: 1em; height: 1em; margin: 0 .6em 0 0; vertical-align: middle; accent-color: #146955 }
article:has(input:checked) h2 { color: #146955; text-decoration: line-through }
p { margin: .4em 0 .75em }
@media screen and (max-width: 480px) { article { grid-template-columns: 1fr } }
@media print { body { margin: 0; padding: 0; font-size: 10pt } }
"""


def _number(value):
    if not math.isfinite(value):
        raise ValueError('Non-finite board coordinate')
    return f'{value:.6g}'


def _contour(points):
    return 'M' + 'L'.join(f'{_number(x)} {_number(y)}' for x, y in points) + 'Z'


def _pin_order(text):
    return (0, int(text)) if text.isdecimal() else (1, text)


def guide(board, bom, name, thickness):
    """Keep both faces in KiCad's front view, independent of fabrication origins."""
    x0, y0 = board['origin']
    w, h = board['width_mm'], board['height_mm']
    if min(w, h) <= 0 or not board['outlines']:
        raise ValueError('No measurable outline')
    scale = max(w, h) / 100
    margin = 5 * scale
    view = ' '.join(map(_number, (x0 - margin, y0 - margin, w + 2 * margin, h + 2 * margin)))
    outline = ''.join(_contour(ring) for ring in board['outlines'] if ring)
    placements, pins = defaultdict(list), defaultdict(list)
    for item in board['placements']:
        placements[item['ref']].append(item)
    pads = []
    for net in board['nets']:
        for pad in net['pads']:
            pins[pad['ref']].append((pad['number'], net['name'] or 'unnamed', pad['at']))
            x, y = pad['at']
            pads.append(f'<circle cx="{_number(x)}" cy="{_number(y)}" r="{_number(scale)}"/>')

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
            pos = f'{x - x0:.3f} mm right · {y - y0:.3f} mm down'
            pin_list = sorted(pins[ref], key=lambda p: _pin_order(p[0]))
            labels = ' · '.join(f'{escape(n or "—")} → {escape(net)}' for n, net, _ in pin_list)
            highlights = ''.join(f'<circle cx="{_number(px)}" cy="{_number(py)}" r="{_number(1.55 * scale)}"/>'
                                 for _, _, (px, py) in pin_list)
            parts.append(f"""
<article>
  <svg viewBox="{view}" role="img" aria-label="{escape(ref)} location from the front">
    <use href="#board"/>
    <g fill="#126c59">{highlights}</g>
    <circle cx="{_number(x)}" cy="{_number(y)}" r="{_number(3.5 * scale)}"
            fill="none" stroke="#b13b11" stroke-width="{_number(1.1 * scale)}"/>
  </svg>
  <section>
    <h2><label><input type="checkbox">{escape(ref)} · {escape(row['value'])}</label></h2>
    <div>{escape(row['footprint'])}</div>
    <div><b>{side}</b> · {pos} · {_number(item['angle'])}°</div>
    <small>{labels or "No numbered copper pads"}</small>
  </section>
</article>""")
    if not parts:
        raise ValueError('The hand assembly BOM is empty')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>{escape(name)} · Hand assembly</title><style>{_STYLE}</style></head>
<body><header><small>agent-ee Studio · Hand assembly</small>
<h1>{escape(name)}</h1><p>{size} · {len(parts)} placements</p>
<p>All locations use the front view, including parts on the bottom. The ring marks the footprint origin.
Dots mark pad centers. Distances start at the top left of the board bounds. Angles use KiCad conventions.</p>
<p>Check exact parts, polarity and pin 1 against the schematic and KiCad fabrication layers.
Print a copy to mark as you go. Screen checkboxes reset when you close the page.</p></header>
<svg width="0" height="0" aria-hidden="true"><defs><g id="board">
<path d="{outline}" fill="#edf4f1" fill-rule="evenodd" stroke="#294449" stroke-width="{_number(.65 * scale)}"/>
<g fill="#91a6aa">{''.join(pads)}</g></g></defs></svg>
<main>{''.join(parts)}</main></body></html>"""
