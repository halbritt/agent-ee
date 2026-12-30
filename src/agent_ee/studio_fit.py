"""Compare KiCad's assembled GLB surface with nominal round plated holes.

Run in a separate Studio preview sandbox. The measurements describe a rigid
tessellated model at its installed position. They say nothing about insertion,
flexible retainers, plating, tolerances or the supplier's intended board.
"""
from collections import defaultdict
from itertools import product
import json
import math
from pathlib import Path
import struct

import numpy as np

from .storage import read_json, write_json


# Also limit expanded work: a small GLB can instance a mesh many times.
_MAX_BYTES = 128 * 1024 * 1024
_MAX_JSON = 12 * 1024 * 1024
_MAX_VERTICES = 3_000_000
_MAX_TRIANGLES = 2_000_000
_MAX_CROSSINGS = 100_000
_MAX_COMPARISONS = 12_000_000
_BAD_DATA = (ValueError, KeyError, IndexError, TypeError, ArithmeticError, AttributeError, struct.error)


def _integer(value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError('Invalid GLB index, count or offset.')
    return value


def _vector(values, length):
    array = np.asarray(values, dtype=float)
    if array.shape != (length,) or not np.isfinite(array).all():
        raise ValueError('Invalid coordinates.')
    return array


def _transform(node):
    """glTF local affine matrix in metres, acting on column vectors."""
    if any(k in node for k in ('skin', 'weights', 'extensions')):
        raise ValueError('Unsupported GLB transform.')
    if 'matrix' in node:
        if any(key in node for key in ('translation', 'rotation', 'scale')):
            raise ValueError('Ambiguous node transform.')
        transform = _vector(node['matrix'], 16).reshape(4, 4).T
        if not np.array_equal(transform[3], [0, 0, 0, 1]):
            raise ValueError('Non-affine node transform.')
    else:
        transform = np.eye(4)
        q = _vector(node.get('rotation', [0, 0, 0, 1]), 4)
        norm = np.linalg.norm(q)
        if abs(norm - 1) > 1e-5:
            raise ValueError('Invalid rotation.')
        x, y, z, w = q / norm
        rotation = np.array([
            [1 - 2*(y*y + z*z), 2*(x*y - w*z), 2*(x*z + w*y)],
            [2*(x*y + w*z), 1 - 2*(x*x + z*z), 2*(y*z - w*x)],
            [2*(x*z - w*y), 2*(y*z + w*x), 1 - 2*(x*x + y*y)]])
        transform[:3, :3] = rotation * _vector(node.get('scale', [1, 1, 1]), 3)
        transform[:3, 3] = _vector(node.get('translation', [0, 0, 0]), 3)
    if np.linalg.det(transform[:3, :3]) == 0:
        raise ValueError('Singular transform.')
    return transform


class _Scene:
    """Read only embedded, static KiCad glTF triangle data. Never resolve URIs."""

    def __init__(self, path):
        length = path.stat().st_size
        with path.open('rb') as stream:
            magic, version, size, count, tag = struct.unpack('<4sIII4s', stream.read(20))
            if (magic, version, size, tag) != (b'glTF', 2, length, b'JSON') or length > _MAX_BYTES:
                raise ValueError('Invalid or oversized KiCad model.')
            if count > _MAX_JSON or count + 28 > length:
                raise ValueError('Invalid or oversized GLB document.')
            self.doc = json.loads(stream.read(count))
            size, tag = struct.unpack('<I4s', stream.read(8))
            if tag != b'BIN\0' or count + 28 + size != length:
                raise ValueError('Invalid binary chunk.')
            buffer, = self.doc['buffers']
            used = _integer(buffer['byteLength'], size)
            if 'uri' in buffer or size - used > 3 or self.doc.get('animations') or self.doc.get('extensionsRequired'):
                raise ValueError('Unsupported GLB format.')
            self.data = stream.read(used)
            if len(self.data) != used:
                raise ValueError('Incomplete binary chunk.')
        self.vertices = self.triangles = self.crossings = self.comparisons = 0

    def _item(self, key, index):
        items = self.doc[key]
        return items[_integer(index, len(items) - 1)]

    def _array(self, index, *, positions):
        accessor = self._item('accessors', index)
        view = self._item('bufferViews', accessor['bufferView'])
        if ('sparse' in accessor or accessor.get('normalized') or view['buffer'] != 0
                or 'extensions' in view or 'extensions' in accessor):
            raise ValueError('Unsupported accessor.')
        if positions:
            if accessor['type'] != 'VEC3' or accessor['componentType'] != 5126:
                raise ValueError('Expected float32 positions.')
            dtype, width = np.dtype('<f4'), 3
        else:
            if accessor['type'] != 'SCALAR':
                raise ValueError('Expected triangle indices.')
            dtype = np.dtype({5121: 'u1', 5123: '<u2', 5125: '<u4'}[accessor['componentType']])
            width = 1
        count = _integer(accessor['count'], _MAX_VERTICES if positions else 3 * _MAX_TRIANGLES)
        length = _integer(view['byteLength'], len(self.data))
        base = _integer(view.get('byteOffset', 0), len(self.data) - length)
        offset = _integer(accessor.get('byteOffset', 0), length)
        item = dtype.itemsize * width
        stride = _integer(view.get('byteStride', item), 252)
        if (not count or stride < item or stride % dtype.itemsize or (base + offset) % dtype.itemsize
                or offset + (count - 1) * stride + item > length):
            raise ValueError('Accessor extends outside its buffer view.')
        return np.ndarray((count, width), dtype=dtype, buffer=self.data, offset=base + offset,
                          strides=(stride, dtype.itemsize))

    def groups(self, refs):
        """Use exact component node names, never shared library mesh names."""
        roots = self._item('scenes', self.doc.get('scene', 0))['nodes']
        if len(roots) > 32_768 or len(self.doc['nodes']) > 32_768:
            raise ValueError('Oversized GLB hierarchy.')
        stack = [(node, np.eye(4), None, 0) for node in roots]
        seen, named, duplicate = set(), set(), set()
        parts, board = defaultdict(list), defaultdict(list)
        while stack:
            index, parent, ref, depth = stack.pop()
            node = self._item('nodes', index)
            if index in seen or depth > 64 or len(seen) >= 32_768:
                raise ValueError('Ambiguous or oversized GLB hierarchy.')
            seen.add(index)
            transform = parent @ _transform(node)
            if not np.isfinite(transform).all():
                raise ValueError('Nonfinite transform.')
            name = node.get('name')
            if name in refs:
                if ref is not None:
                    raise ValueError('Nested footprint references.')
                ref = name
                if ref in named:
                    duplicate.add(ref)
                named.add(ref)
            if 'mesh' in node:
                mesh = self._item('meshes', node['mesh'])
                if ref is not None:
                    parts[ref].append((mesh, transform))
                else:
                    layer = mesh.get('name', '').rsplit('_', 1)[-1]
                    if layer in ('PCB', 'copper', 'pad'):
                        board[layer].append((mesh, transform))
            children = node.get('children', [])
            if len(stack) + len(children) + len(seen) > len(self.doc['nodes']):
                raise ValueError('Ambiguous GLB hierarchy.')
            stack.extend((child, transform, ref, depth + 1) for child in children)
        for ref in duplicate:
            parts.pop(ref, None)
        return board, parts

    def faces(self, entries):
        for mesh, transform in entries:
            if not mesh['primitives']:
                raise ValueError('Empty mesh.')
            for primitive in mesh['primitives']:
                if primitive.get('mode', 4) != 4 or 'targets' in primitive or 'extensions' in primitive:
                    raise ValueError('Unsupported mesh primitive.')
                points = self._array(primitive['attributes']['POSITION'], positions=True)
                self.vertices += len(points)
                indices = self._array(primitive['indices'], positions=False) if 'indices' in primitive else None
                count = len(points) if indices is None else len(indices)
                self.triangles += count // 3
                if count % 3 or self.triangles > _MAX_TRIANGLES or self.vertices > _MAX_VERTICES:
                    raise ValueError('Invalid or oversized triangle mesh.')
                if not np.isfinite(points).all() or (indices is not None and indices.max() >= len(points)):
                    raise ValueError('Invalid triangle vertices.')
                # Index and transform in chunks to avoid materializing the whole scene.
                for start in range(0, count, 3 * 8192):
                    segment = slice(start, start + 3 * 8192)
                    data = points[segment] if indices is None else points[indices[segment, 0]]
                    xyz = (data @ transform[:3, :3].T + transform[:3, 3]) * 1000
                    if not np.isfinite(xyz).all():
                        raise ValueError('Nonfinite transformed geometry.')
                    yield xyz.reshape(-1, 3, 3)

    def bounds(self, entries):
        if len(entries) != 1:
            raise ValueError('Missing or ambiguous board geometry.')
        low, high = np.full(3, np.inf), np.full(3, -np.inf)
        for batch in self.faces(entries):
            low = np.minimum(low, batch.min(axis=(0, 1)))
            high = np.maximum(high, batch.max(axis=(0, 1)))
        return low, high


def _slab(scene, board, geometry):
    """Check X/Z alignment and actual outer copper planes against saved KiCad dimensions."""
    p, q = scene.bounds(board['PCB'])
    a, b = scene.bounds(board['copper'])
    xy = _vector(geometry['origin_mm'], 2)
    size = _vector(geometry['size_mm'], 2)
    thickness = geometry['thickness_mm']
    # Guard against float32 export rounding, not a physical allowance.
    eps = max(1e-6, 8 * np.finfo('float32').eps * max(abs(p).max(), abs(q).max()))
    low, high = a[1], b[1]
    if low >= q[1] - eps or high <= p[1] + eps:
        # KiCad exports exposed pads separately. When every track and fill is
        # on one side, the copper mesh alone only spans that side's foil.
        front, core, back = _vector(geometry.get('stackup_mm'), 3)
        low, high = p[1] - back, q[1] + front
        front_only = abs(a[1] - q[1]) <= eps and abs(b[1] - high) <= eps
        back_only = abs(a[1] - low) <= eps and abs(b[1] - p[1]) <= eps
        if (min(front, core, back) <= eps or abs(q[1] - p[1] - core) > eps or
                not (front_only or back_only)):
            raise ValueError('The core and visible copper do not match the saved stackup.')
        # Pad finishes protrude slightly beyond both copper faces. Verify
        # that span independently, but clip leads at the actual copper.
        start, end = scene.bounds(board['pad'])
        bottom, top = low - start[1], end[1] - high
        if min(bottom, top) < -eps or abs(bottom - top) > eps:
            raise ValueError('Pad geometry does not span both copper faces.')
    if not (np.allclose(p[[0, 2]], xy, atol=eps, rtol=0) and
            np.allclose(q[[0, 2]], xy + size, atol=eps, rtol=0) and
            low - eps <= p[1] < q[1] <= high + eps and
            thickness > 2 * eps and abs((high - low) - thickness) <= eps):
        raise ValueError('The GLB does not match the board outline or thickness.')
    return low, high, eps


def _clipped(face, low, high):
    """Walk the perimeter in order so shared edges survive slab clipping."""
    points = []
    for i, b in enumerate(face):
        a = face[i - 1]
        for plane in ((low, high) if a[1] < b[1] else (high, low)):
            if min(a[1], b[1]) < plane < max(a[1], b[1]):
                points.append(a + (b - a) * ((plane - a[1]) / (b[1] - a[1])))
        if low <= b[1] <= high:
            points.append(b)
    return np.asarray(points)


_NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))


def _connected(polygons, eps):
    """Require one edge-connected surface within this hole's clipped slab."""
    # Different CAD faces can have separate float32 copies of a common edge.
    # Use one fixed representative per cell and check neighboring cells too.
    # Two points sharing a representative differ by at most eps on each axis.
    step = eps / 2
    vertices = {}

    def vertex(x, y, z):
        i, j, k = key = math.floor(x / step), math.floor(y / step), math.floor(z / step)
        if key in vertices:
            return vertices[key][0]
        for dx, dy, dz in _NEIGHBORS:
            match = vertices.get((i + dx, j + dy, k + dz))
            if match is not None:
                number, a, b, c = match
                if max(abs(a - x), abs(b - y), abs(c - z)) <= step:
                    return number
        number = len(vertices)
        vertices[key] = number, x, y, z
        return number

    # At most five corners per crossing. Union by size avoids a quadratic
    # search even for many coincident faces, including across GLB primitives.
    parents = [-1] * len(polygons)

    def root(i):
        while parents[i] >= 0:
            i = parents[i]
        return i

    edges = {}
    for i, polygon in enumerate(polygons):
        ids = [vertex(*point) for point in polygon.tolist()]
        for j, a in enumerate(ids):
            b = ids[j - 1]
            if a == b:
                continue
            edge = (a, b) if a < b else (b, a)
            other = edges.setdefault(edge, i)
            if other == i:
                continue
            u, v = root(i), root(other)
            if u != v:
                if parents[u] > parents[v]:
                    u, v = v, u
                parents[u] += parents[v]
                parents[v] = u
    return parents[root(0)] == -len(polygons)


def _covers(spans, axis, low, high, eps):
    """A continuous pin must have connected projections along every axis."""
    if not spans:
        return False
    ranges = sorted((a[axis], b[axis]) for a, b in spans)
    start, reached = ranges[0]
    if start > low:
        return False
    for start, stop in ranges[1:]:
        if start > reached + eps:
            return False
        reached = max(reached, stop)
    return reached >= high


def _measure(scene, entries, rows, other, slab):
    low, high, eps = slab
    centers = np.array([_vector(row['at_mm'], 2) for row in rows] + [_vector(at, 2) for at in other])
    surfaces = [[] for _ in rows]
    extents = np.zeros(len(rows))
    for faces in scene.faces(entries):
        heights = faces[:, :, 1]
        # Ignore bodies resting on a board face without penetrating the slab.
        inside = (heights.min(axis=1) < high - eps) & (heights.max(axis=1) > low + eps)
        faces = faces[inside]
        # Zero-area triangles (including repeated indices) cannot establish a pin surface.
        normals = np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0])
        for face in faces[normals.any(axis=1)]:
            scene.crossings += 1
            scene.comparisons += 5 * len(centers)  # at most five vertices after clipping
            if scene.crossings > _MAX_CROSSINGS or scene.comparisons > _MAX_COMPARISONS:
                raise ValueError('Model exceeds inspection limits.')
            xyz = _clipped(face, low, high)
            xy = xyz[:, [0, 2]]
            distances = np.linalg.norm(xy[:, None, :] - centers, axis=2)
            # Only associate a face with a hole if its whole projection belongs
            # unambiguously to the same nearest centre. This also excludes bosses.
            index = distances[0].argmin()
            radius = distances[:, index].copy()
            distances[:, index] = np.inf
            if np.any(distances <= radius[:, None] + eps):
                raise ValueError('Ambiguous pin geometry.')
            if index >= len(rows) or rows[index]['reason']:
                continue
            surfaces[index].append(xyz)
            # A cylinder is convex. The farthest projected point of each
            # clipped polygon occurs at a vertex, including new edge crossings.
            extents[index] = max(extents[index], radius.max())

    for index, row in enumerate(rows):
        if row['reason']:
            continue
        polygons = surfaces[index]
        spans = [(p.min(axis=0), p.max(axis=0)) for p in polygons]
        diameter = row['hole_mm']
        if type(diameter) not in (int, float) or not math.isfinite(diameter) or diameter <= 0:
            row.update(hole_mm=None, reason='Invalid nominal hole diameter.')
        elif not _covers(spans, 1, low + eps, high - eps, eps):
            row['reason'] = 'Model does not cover the full board thickness at this hole.'
        elif any(not _covers(spans, axis, at - eps, at + eps, eps)
                 for axis, at in zip((0, 2), centers[index])):
            row['reason'] = 'Could not identify a single pin around this hole center.'
        elif not _connected(polygons, eps):
            row['reason'] = 'Could not identify one connected pin surface through this hole.'
        else:
            gap = diameter / 2 - extents[index]
            row['gap_mm'] = round(float(gap), 6)
            row['state'] = 'contact' if abs(gap) <= eps else 'interference' if gap < 0 else 'clear'


def analyze(model, report, geometry):
    """Keep unsupported pads and incomplete components visible in the coverage."""
    groups = defaultdict(list)
    for row in report['rows']:
        groups[row['ref']].append(row)
    with np.errstate(over='raise', invalid='raise', divide='raise'):
        try:
            scene = _Scene(model)
            board, parts = scene.groups(groups)
            slab = _slab(scene, board, geometry)
        except (*_BAD_DATA, OSError, RecursionError):
            report['reason'] = 'Cannot verify KiCad model geometry, board alignment or thickness.'
            return report
        for ref, rows in groups.items():
            if all(row['reason'] for row in rows):
                continue
            if not parts.get(ref):
                reason = 'Missing or ambiguous reference in the assembled 3D model.'
            else:
                try:
                    _measure(scene, parts[ref], rows, geometry['other'].get(ref, []), slab)
                except _BAD_DATA:
                    reason = 'Unsupported, ambiguous or oversized component geometry.'
                else:
                    continue
            for row in rows:
                if not row['reason']:
                    row.update(state='unknown', gap_mm=None, reason=reason)
    report['checked'] = sum(row['state'] != 'unknown' for row in report['rows'])
    return report


if __name__ == '__main__':
    inputs = read_json('/candidate/pin-holes.json')
    report = analyze(Path('/candidate/board.glb'), inputs['report'], inputs['geometry'])
    write_json('/work/fit.json', report)
