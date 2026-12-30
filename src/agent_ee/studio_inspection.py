"""An offline, printable view of the same KiCad previews and measurements as Studio."""
from base64 import b64encode
from html import escape
from pathlib import Path

from .retained_run import retained_path


def _image(out, views, key, caption):
    if key not in views:
        return ''
    image = retained_path(out, views[key])
    if image.suffix != '.png':
        raise ValueError(f'Expected a PNG for the {caption} view')
    data = b64encode(image.read_bytes()).decode('ascii')
    return (f'<figure><img src="data:image/png;base64,{data}" alt="{caption}">'
            f'<figcaption>{caption}</figcaption></figure>')


def _transient(response):
    """Plot the sampled trace in physical time, including the adaptive early steps."""
    if not response:
        return ''
    samples = response['samples']
    start, stop = samples[0][0], samples[-1][0]
    low = min(0, response['step_v'], min(y for _, y in samples))
    high = max(0, response['step_v'], max(y for _, y in samples))
    if high == low:
        high = low + 1
    points = ' '.join(f'{85 + (x - start) / (stop - start) * 560:.2f},'
                      f'{134 - (y - low) / (high - low) * 112:.2f}' for x, y in samples)
    readings = ' · '.join(f'{item["measured"]:.6g} V at {item["at_ms"]:g} ms'
                          for item in response['measurements'])
    net = escape(response['output_net'])
    return f"""<figure><h3>Simulated step response · {net}</h3>
<svg role="img" aria-label="Simulated voltage at {net} over time" viewBox="0 0 660 170">
<path d="M85 22H645 M85 78H645 M85 134H645 M85 22V134 M645 22V134" fill="none" stroke="#bdcdcf"/>
<polyline points="{points}" fill="none" stroke="#006e5d" stroke-width="3"/>
<g fill="#324f57" font-size="16" text-anchor="end">
<text x="76" y="27">{high:.3g} V</text><text x="76" y="139">{low:.3g} V</text>
<text x="85" y="160" text-anchor="start">{start:g} ms</text><text x="645" y="160">{stop:.5g} ms</text></g>
</svg><figcaption>ngspice · unloaded · {response['step_v']:g} V step · {readings}</figcaption></figure>"""


def _table(headings, entries, *, checks=False):
    if not entries:
        return ''
    head = ''.join(f'<th scope="col">{title}</th>' for title in headings)
    body = []
    for label, value, detail in entries:
        style = f' class="{escape(value)}"' if checks else ''
        text = escape(detail)
        if not checks:
            text = text.replace('_', '_<wbr>').replace(':', ':<wbr>')
        body.append(f'<tr><th scope="row">{escape(label)}</th><td{style}>{escape(value)}</td>'
                    f'<td>{text}</td></tr>')
    return f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def _pin_fit(fit):
    if not fit:
        return ''
    pins = []
    for item in fit['rows']:
        name = f"{item['ref']} · {item['pin']}"
        hole = f"{item['hole_mm']:g} mm" if item['hole_mm'] is not None else 'Unknown'
        gap = f"{item['gap_mm']:.5g} mm" if item['gap_mm'] is not None else 'Unmeasured'
        pins.append((name, hole, f"{gap} · {item['state']}. {item['detail']}".strip()))
    table = _table(('Pin', 'Hole', 'Modeled radial gap'), pins)
    notes = ''.join(f'<p>{escape(text)}</p>' for text in fit['notes'])
    return f'<h3>Through-hole fit</h3><p>{escape(fit["summary"])}</p>{table}{notes}'


def render(out, job, board, *, accepted, assembly_note, physical_note, display_name=None):
    views = job['views']
    photos = _image(out, views, 'front', 'Front') + _image(out, views, 'back', 'Back')
    drawing = _image(out, views, 'schematic', 'Schematic · page 1')
    copper = (_image(out, views, 'copper_front', 'Front copper') +
              _image(out, views, 'copper_back', 'Back copper'))
    perspective = _image(out, views, 'perspective', 'KiCad perspective')
    if not (photos or drawing or copper or perspective):
        return None
    metrics = ''.join(f'<div><dt>{escape(m["label"])}</dt><dd>{escape(m["value"])}</dd></div>'
                      for m in job['metrics'])
    warnings = ''.join(f'<p class="note warning">{escape(text)}</p>' for text in job['warnings'])
    filename = Path(board).name
    title = escape(display_name or filename)
    board_label = f'<small><bdi>{escape(filename)}</bdi></small>' if display_name and display_name != filename else ''
    status = 'Board inspection' if accepted else 'Draft · fabrication files withheld'
    heading = (f'<header><div><strong><bdi>{title}</bdi></strong>{board_label}</div>'
               f'<span>{status}</span></header>')
    drawings = ''
    if drawing or copper or job.get('response'):
        drawings = f"""<section>{heading}<h2>Design views</h2>{drawing}
<div class="pair">{copper}</div>{_transient(job.get('response'))}</section>"""
    checks = _table(('Check', 'Result', 'Details'),
                    [(c['label'], c['state'], c['detail']) for c in job['checks']], checks=True)
    parts = _table(('References', 'Value', 'Footprint'),
                   [(p['references'], p['value'], p['footprint']) for p in job['bom']])
    actions = ''.join(f'<li>{escape(item["criterion"])} ({escape(item["status"])})</li>'
                      for item in job['physical_obligations'])
    style = Path(__file__).with_name('studio_assets').joinpath('inspection.css').read_text(encoding='utf-8')
    notes = escape((out / 'checks.txt').read_text(encoding='utf-8'))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'">
<title>{title} · {status}</title><style>{style}</style></head><body><main>
<section><header><strong>agent-ee Studio</strong><span>{status}</span></header>
<h1 dir="auto">{title}</h1>{board_label}
<div class="{'cover' if perspective and metrics else 'single'}">{perspective}<dl>{metrics}</dl></div>
<div class="pair">{photos}</div>
<p class="note">{escape(assembly_note)} {escape(physical_note)}</p>{warnings}</section>
{drawings}
<section>{heading}<h2>Check results</h2>{checks}
{_pin_fit(job.get('fit'))}
{'<h3>Parts</h3>' + parts if parts else ''}
<h3>Physical checks to plan</h3><p>{escape(physical_note)} Recheck any edits in KiCad.</p>
{'<ul>' + actions + '</ul>' if actions else ''}
<details><summary>Full inspection notes and limitations</summary><pre>{notes}</pre></details>
</section></main></body></html>"""
