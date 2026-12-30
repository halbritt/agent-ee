"""Measure the saved Studio board in a read-only KiCad sandbox."""
from collections import Counter, defaultdict
import math
import os
import sys
from pathlib import Path

from . import geometry_probe, models3d
from .storage import digest, read_json, write_json

NM = 1_000_000
_MAX_HOLES = 4096


def _thickness_mm(board, path):
    # pcbnew supplies a default even when the saved board has no thickness.
    stored, _ = geometry_probe.saved_thickness(path)
    native = board.GetDesignSettings().GetBoardThickness()
    return native / NM if native > 0 and native == stored else None


def _two_layer_stackup(data):
    """Return the saved front copper, dielectric and back copper thicknesses."""
    from .envelope_check import saved_structure

    try:
        saved = saved_structure(data)
        front, core, back = saved['stackup']['layers']
        if ([layer['name'] for layer in saved['layers']['copper']] == ['F.Cu', 'B.Cu'] and
                front['name'] == 'F.Cu' and back['name'] == 'B.Cu' and
                [layer['kind'] for layer in (front, core, back)] == ['copper', 'dielectric', 'copper']):
            return [float(layer['thickness_mm']) for layer in (front, core, back)]
    except (KeyError, ValueError, TypeError, IndexError, ArithmeticError):
        pass
    return None


def _pos(point):
    return [point.x / NM, point.y / NM]


def _round_hole(pad, pcbnew):
    """A round plated bore, independent of copper flash and pad shape."""
    drill = geometry_probe.pad_vec(pad, pad.GetDrillSize)
    if not pad.HasHole() or min(drill.x, drill.y) <= 0:
        return None, 'Missing nominal drill diameter.'
    if pad.GetDrillShape() != pcbnew.PAD_DRILL_SHAPE_CIRCLE or drill.x != drill.y:
        return None, 'Slotted or non-circular drill.'
    offset = geometry_probe.pad_vec(pad, pad.GetOffset)
    if offset.x or offset.y:
        return None, 'Offset pad geometry.'
    if (any(d.x or d.y for d in (pad.GetSecondaryDrillSize(), pad.GetTertiaryDrillSize()))
            or (hasattr(pad, 'IsBackdrilledOrPostMachined') and
                any(pad.IsBackdrilledOrPostMachined(side) for side in (pcbnew.F_Cu, pcbnew.B_Cu)))):
        return None, 'Stepped or post-machined drill.'
    return drill.x / NM, ''


def _pin_inventory(footprints, missing_models, pcbnew):
    """Keep every PTH in the denominator. NPTH bosses are separate from pins."""
    refs = Counter(fp.GetReference() for fp in footprints)
    rows, other = [], defaultdict(list)
    total = holes = 0
    for fp in footprints:
        ref = fp.GetReference()
        for pad in fp.Pads():
            plated = pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH
            if not plated and not pad.HasHole():
                continue
            total += int(plated)
            holes += 1
            if holes > _MAX_HOLES:
                continue
            at = _pos(pad.GetPosition())
            if not plated:
                other[ref].append(at)
                continue
            try:
                diameter, reason = _round_hole(pad, pcbnew)
            except (AttributeError, RuntimeError, TypeError, ValueError):
                diameter, reason = None, 'KiCad did not report a simple drill geometry.'
            if not ref or refs[ref] != 1:
                reason = 'Missing or ambiguous footprint reference.'
            elif fp.IsDNP():
                reason = 'Footprint marked do not populate.'
            elif ref in missing_models:
                reason = reason or 'Missing or unresolved footprint model.'
            rows.append(dict(ref=ref, footprint=fp.GetFPIDAsString(), number=pad.GetNumber(),
                             at_mm=at, hole_mm=diameter, gap_mm=None, state='unknown', reason=reason))
    reason = 'Too many footprint holes for 3D inspection.' if total and holes > _MAX_HOLES else ''
    return dict(total=total, checked=0, rows=rows, reason=reason), other


def _rings(poly):
    """Native board coordinates, including inner contours for even-odd fills."""
    def ring(chain):
        return [_pos(chain.CPoint(i)) for i in range(chain.PointCount())]

    rings = []
    for index in range(poly.OutlineCount()):
        rings.append(ring(poly.Outline(index)))
        rings.extend(ring(poly.Hole(index, hole)) for hole in range(poly.HoleCount(index)))
    return rings


def _pad_geometry(pad, mounted, pcbnew):
    """Keep center markers usable even if a layer or slot cannot be polygonized."""
    def contours(layer=None):
        try:
            if layer is None:
                if not pad.HasHole():
                    return []
                poly = pcbnew.SHAPE_POLY_SET()
                if not pad.TransformHoleToPolygon(poly, 0, 1000):
                    return []
            else:
                poly = pad.GetEffectivePolygon(layer)
            rings = _rings(poly)
            return rings if all(len(ring) >= 3 for ring in rings) else []
        except (AttributeError, RuntimeError, TypeError, ValueError):
            return []

    geometry = {}
    outlines = {name: rings for layer, name in mounted.items() if (rings := contours(layer))}
    if outlines:
        geometry['outlines'] = outlines
    # Drill voids also cross tracks ending on the pad. Draw them separately
    # after the copper so an incoming track cannot obscure a slot.
    if holes := contours():
        geometry['holes'] = holes
    return geometry


def _net_map(board, outline, pcbnew):
    """Net inspector on saved pad shapes and track centerlines. Pours appear in the plots."""
    from .rf_geometry import arc_polyline

    layers = list(board.GetEnabledLayers().CuStack())
    nets = {}

    def net(item):
        name = item.GetNetname()
        return nets.setdefault(name, dict(name=name, pads=[], tracks=[], vias=[], length_mm=0.0))

    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                continue
            mounted = {layer: board.GetLayerName(layer) for layer in layers
                       if pad.IsOnLayer(layer) and pad.FlashLayer(layer)}
            if not mounted:
                continue
            drill = geometry_probe.pad_vec(pad, pad.GetDrillSize)
            net(pad)['pads'].append(dict(ref=fp.GetReference(), number=pad.GetNumber(), at=_pos(pad.GetPosition()),
                                         layers=list(mounted.values()), drill_mm=max(0, min(drill.x, drill.y)) / NM,
                                         **_pad_geometry(pad, mounted, pcbnew)))
    for track in board.GetTracks():
        entry = net(track)
        if track.GetClass() == 'PCB_VIA':
            flashed = [layer for layer in layers if track.FlashLayer(layer)]
            sizes = [track.GetWidth(layer) for layer in flashed or [pcbnew.PADSTACK.ALL_LAYERS]]
            entry['vias'].append(dict(at=_pos(track.GetPosition()), layers=list(map(board.GetLayerName, flashed)),
                                      diameter_mm=min(sizes) / NM, drill_mm=track.GetDrillValue() / NM))
            continue
        if track.GetClass() == 'PCB_ARC':
            points_nm, _ = arc_polyline(*(geometry_probe.nm(p) for p in
                                         (track.GetStart(), track.GetMid(), track.GetEnd())))
            points = [[round(x / NM, 6), round(y / NM, 6)] for x, y in points_nm]
        else:
            points = [_pos(track.GetStart()), _pos(track.GetEnd())]
        entry['tracks'].append(dict(layer=board.GetLayerName(track.GetLayer()), width_mm=track.GetWidth() / NM,
                                    points=points))
        entry['length_mm'] += track.GetLength() / NM
    box = outline.BBox()
    return dict(origin=[box.GetX() / NM, box.GetY() / NM], width_mm=box.GetWidth() / NM,
                height_mm=box.GetHeight() / NM, outlines=_rings(outline), layers=list(map(board.GetLayerName, layers)),
                nets=[nets[name] for name in sorted(nets)])


def _routing(board, pcbnew):
    """Compare against effective class sizes, including features native DRC can allow."""
    settings = board.GetDesignSettings().m_NetSettings
    layers = list(board.GetEnabledLayers().CuStack())
    findings = []
    tracks = vias = 0
    length = 0.0
    for item in board.GetTracks():
        net = item.GetNetname()
        rule = settings.GetEffectiveNetClass(net)
        kind = item.GetClass()
        if kind == 'PCB_VIA':
            vias += 1
            micro = item.GetViaType() == pcbnew.VIATYPE_MICROVIA
            diameter = rule.GetuViaDiameter() if micro else rule.GetViaDiameter()
            drill = rule.GetuViaDrill() if micro else rule.GetViaDrill()
            # Custom padstacks may have a smaller annulus on one copper layer.
            flashed = [layer for layer in layers if item.FlashLayer(layer)]
            width = min(item.GetWidth(layer) for layer in flashed or [pcbnew.PADSTACK.ALL_LAYERS])
            sizes = [('diameter', width, diameter), ('drill', item.GetDrillValue(), drill)]
        elif kind in ('PCB_TRACK', 'PCB_ARC'):
            tracks += 1
            length += item.GetLength()
            sizes = [('width', item.GetWidth(), rule.GetTrackWidth())]
        else:
            raise ValueError(f'Unsupported copper primitive {kind}')
        smaller = {key: dict(actual_mm=actual / NM, class_mm=target / NM)
                   for key, actual, target in sizes if actual < target}
        if smaller:
            start = item.GetStart()
            findings.append(dict(kind=kind, net=net, net_class=rule.GetName(),
                                 uuid=item.m_Uuid.AsString(), start_mm=[start.x / NM, start.y / NM],
                                 below=smaller))
    return dict(tracks=tracks, length_mm=length / NM, vias=vias, below_class=findings)


def _group_spans(groups, footprints):
    """Farthest footprint origin from each declared group anchor on the final board."""
    positions = {}
    for fp in footprints:
        pos = fp.GetPosition()
        ref = fp.GetReference()
        positions[ref] = (pos.x, pos.y) if ref not in positions else None
    for group in groups:
        anchor = positions.get(group['anchor'])
        members = [positions.get(ref) for ref in group['refs']]
        if anchor and members and all(members):
            span = max(math.dist(anchor, point) for point in members) / NM
        else:
            span = None
        yield dict(name=group['name'], anchor=group['anchor'], max_span_mm=span)


def inspect(path, groups):
    import pcbnew

    board, before = geometry_probe.load_readonly_board(path)
    footprints = list(board.GetFootprints())
    outline = pcbnew.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(outline, False) or not outline.OutlineCount():
        raise ValueError('Cannot measure an open or absent board outline')
    box = outline.BBox()
    models = models3d.inspect_models(path, dict(os.environ))
    result = dict(board_sha256=digest(path), pcbnew_version=pcbnew.Version(),
                  width_mm=box.GetWidth() / NM, height_mm=box.GetHeight() / NM,
                  thickness_mm=_thickness_mm(board, path),
                  layers=board.GetCopperLayerCount(), footprints=len(footprints),
                  grouping=list(_group_spans(groups, footprints)), routing=_routing(board, pcbnew),
                  model_counts=models['summary'],
                  missing_models=[fp['reference'] for fp in models['footprints'] if fp['status'] != 'resolved'])
    try:
        result['pin_fit'], other = _pin_inventory(footprints, set(result['missing_models']), pcbnew)
        result['pin_geometry'] = dict(origin_mm=[box.GetX() / NM, box.GetY() / NM],
                                      size_mm=[result['width_mm'], result['height_mm']],
                                      thickness_mm=result['thickness_mm'], other=other)
        if result['layers'] == 2 and result['pin_fit']['rows']:
            result['pin_geometry']['stackup_mm'] = _two_layer_stackup(path.read_bytes())
    except (ValueError, RuntimeError, TypeError, AttributeError, ArithmeticError):
        result['pin_fit'] = dict(total=0, checked=0, rows=[], reason='Native plated hole inventory unavailable.')
    try:
        result['net_map'] = _net_map(board, outline, pcbnew)
        result['net_map']['placements'] = [
            dict(ref=fp.GetReference(), at=_pos(fp.GetPosition()), back=fp.IsFlipped(),
                 angle=fp.GetOrientationDegrees()) for fp in footprints
        ]
    except (ValueError, RuntimeError, TypeError, AttributeError, ArithmeticError) as exc:
        result['net_map_error'] = str(exc)
    geometry_probe.verify_unchanged(path, before, 'Studio inspection')
    return result


if __name__ == '__main__':
    groups = read_json(Path(sys.argv[2]))['groups'] if len(sys.argv) > 2 else []
    write_json('/work/board.json', inspect(Path(sys.argv[1]), groups))
