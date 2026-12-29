"""Measure the saved Studio board in a read-only KiCad sandbox."""
import math
import os
import sys
from pathlib import Path

from . import geometry_probe, models3d
from .storage import digest, read_json, write_json

NM = 1_000_000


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
                  layers=board.GetCopperLayerCount(), footprints=len(footprints),
                  grouping=list(_group_spans(groups, footprints)), routing=_routing(board, pcbnew),
                  model_counts=models['summary'],
                  missing_models=[fp['reference'] for fp in models['footprints'] if fp['status'] != 'resolved'])
    geometry_probe.verify_unchanged(path, before, 'Studio inspection')
    return result


if __name__ == '__main__':
    groups = read_json(Path(sys.argv[2]))['groups'] if len(sys.argv) > 2 else []
    write_json('/work/board.json', inspect(Path(sys.argv[1]), groups))
