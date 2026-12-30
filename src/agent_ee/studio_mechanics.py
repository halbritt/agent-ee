"""Report physical observations separately from electrical and fabrication checks."""
from collections import defaultdict
from fractions import Fraction
import re

from .tht_thickness_fit import SCREENING_BAND


# General specifications, page 1 of the linked JST family data sheets
# (checked 2026-12-30). These are cues from stock KiCad footprint IDs.
# An explicit part declaration is checked independently by tht_thickness_fit.
# A single nominal is a screening reference, not a hard minimum or maximum.
_JST = {
    'PH': ('2.00', 0.8, 1.6),
    'VH': ('3.96', 1.6, 1.6),
    'XH': ('2.50', 1.6, 1.6),
}
_HEADER = re.compile(
    r'Connector_JST:JST_(PH|VH|XH)_([BS])(\d+)(?:B|PS?|P\d+)-\1(?:-[A-Z0-9]+)*'
    r'_1x(\d+)_P(\d+\.\d+)mm_(Vertical|Horizontal)')


def _family(footprint):
    match = _HEADER.fullmatch(footprint)
    if not match or '-SM' in footprint or _JST[match[1]][0] != match[5]:
        return None
    if match[3].lstrip('0') != match[4].lstrip('0'):
        return None
    return match[1]


def _thickness_notes(footprints, thickness):
    groups = defaultdict(list)
    for ref, footprint in sorted(footprints.items()):
        if family := _family(footprint):
            groups[family].append(ref)
    for family, refs in groups.items():
        _, lo, hi = _JST[family]
        names = ', '.join(refs[:8])
        if len(refs) > 8:
            names += f' and {len(refs) - 8} more'
        nominal = lo == hi
        size = f'{hi:g} mm' if nominal else f'{lo:g} to {hi:g} mm'
        sheet = f'https://www.jst-mfg.com/product/pdf/eng/e{family}.pdf'
        verb = 'uses a' if len(refs) == 1 else 'use'
        noun = 'footprint' if len(refs) == 1 else 'footprints'
        notice = f'{names} {verb} JST {family} {noun}. JST lists {size} board thickness for this family.'
        review = thickness is None
        if thickness is not None:
            actual = Fraction(str(thickness))
            band = SCREENING_BAND if nominal else 0
            review = not (Fraction(str(lo)) * (1 - band) <= actual <= Fraction(str(hi)) * (1 + band))
            notice += f' The saved board is {thickness:g} mm.'
        if review:
            notice += ' Verify thickness and finished holes for the exact connector before ordering.'
        yield notice, sheet, review


def describe(facts, bom):
    """Return optional pin details and any action needed in the assembly preview."""
    result = (facts or {}).get('pin_fit') or {}
    rows = []
    notes = []
    warnings = []
    footprints = {ref: item['footprint'] for item in bom
                  for ref in re.split(r'[,\s]+', item['references']) if ref}
    for row in result.get('rows', ()):
        if row.get('footprint'):
            footprints[row['ref']] = row['footprint']
        rows.append(dict(ref=row['ref'], pin=row['number'], state=row['state'],
                         hole_mm=row['hole_mm'], gap_mm=row['gap_mm'], detail=row['reason']))
    for message, sheet, review in _thickness_notes(footprints, (facts or {}).get('thickness_mm')):
        notes.append(f'{message} See page 1 of {sheet}')
        if review:
            warnings.append(message)
    if not result.get('total') and not result.get('reason') and not notes:
        return None, []
    checked, total = result.get('checked', 0), result.get('total', 0)
    summary = (f'Measured {checked} of {total} through-hole pins.' if total else
               'No pin clearance measurements available.')
    if checked:
        tightest = min((row for row in rows if row['gap_mm'] is not None), key=lambda r: r['gap_mm'])
        label = f"{tightest['ref']} pin {tightest['pin']}"
        gap = tightest['gap_mm']
        if tightest['state'] == 'interference':
            message = f'The model of {label} extends {abs(gap):.4g} mm beyond its nominal hole.'
        elif tightest['state'] == 'contact':
            message = f'The model of {label} touches its nominal hole wall.'
        else:
            message = f'Smallest modeled radial gap is {gap:.4g} mm at {label}.'
        summary += ' ' + message
        if tightest['state'] in ('contact', 'interference'):
            warnings.append(message + ' Check the finished hole, insertion method and whether the exact part '
                             'has a retention feature designed to flex.')
    if result.get('reason'):
        notes.append(result['reason'])
    if total > checked or result.get('reason'):
        warnings.append('Pin clearance could not be measured for every part. Check the hole sizes and models.')
    notes.append('Gaps use the exported 3D model and nominal drill sizes. Verify actual parts, plating, '
                 'tolerances and insertion clearance before assembly.')
    return dict(summary=summary, rows=rows, notes=notes, review=bool(warnings)), warnings


def text_lines(fit):
    """Keep individual pin measurements with the text and offline inspection reports."""
    yield fit['summary']
    for row in fit['rows']:
        hole = f"{row['hole_mm']:g} mm" if row['hole_mm'] is not None else 'unknown'
        gap = f"{row['gap_mm']:.5g} mm" if row['gap_mm'] is not None else 'unmeasured'
        yield (f"{row['ref']} pin {row['pin']} ({row['state']}) — hole {hole}, "
               f"radial gap {gap}. {row['detail']}").rstrip()
    yield from fit['notes']
