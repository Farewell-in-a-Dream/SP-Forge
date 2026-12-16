# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan skin repairs read-only. Only the disposable FBX worker applies them."""
from collections import defaultdict
import hashlib
import math
from pathlib import Path
import numpy as np

# Keep valid imported float32 weights bit-for-bit intact.
EPS = 1.0e-7


def _indices(items, name):
    values = np.empty(len(items), dtype=np.int32)
    items.foreach_get(name, values)
    return values


def _unit(weights):
    total = math.fsum(weights.values())
    return {key: weight / total for key, weight in weights.items()}


def _restore_original(obj, missing, groups, source):
    """A Blender duplicate may inherit the original ID. Never trust the ID alone."""
    layer = obj.data.attributes.get('sp_source_vertex')
    if not source:
        return {}
    if layer and (layer.domain != 'POINT' or layer.data_type != 'INT'):
        return {}
    if __package__:
        from .v10 import read_v10
    else:
        from v10 import read_v10
    path, expected = source
    raw = Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('补权重时源网格已变化，请核对解包目录')
    model = read_v10(raw, .01)[1]
    lod = model.lods[0]
    if layer:
        ids = _indices(layer.data, 'value')
        unique, counts = np.unique(ids, return_counts=True)
        single = set(unique[(counts == 1) & (unique > 0)].tolist())
        wanted = {int(ids[i])-1: i for i in missing if ids[i] in single}
    else:
        # Before provenance attributes, only the exact original topology can
        # establish an index match. This also covers the shipped demo file.
        mesh = obj.data
        if (len(mesh.vertices) != len(lod.vertices) or len(mesh.polygons) != len(lod.indices)
                or not np.array_equal(_indices(mesh.loops, 'vertex_index'), lod.indices.ravel())):
            return {}
        wanted = {i:i for i in missing}
    vertices = obj.data.vertices
    wanted = {s: i for s,i in wanted.items() if s < len(lod.vertices) and
              math.dist(vertices[i].co, lod.vertices[s]) <= 1.e-7}
    by_name = {name: index for index, name in groups.items()}
    originals = defaultdict(lambda: defaultdict(float))
    for bone, vertex, weight in lod.weights:
        if vertex in wanted and weight > 0:
            group = by_name.get(model.skeleton.bones[bone].name)
            originals[wanted[vertex]][group] += weight
    # Do not recreate a deleted group or silently drop part of the source weights.
    return {i: _unit(row) for i, row in originals.items() if None not in row}


def _interpolate(mesh, loops, missing, known):
    """Multi-source, level-synchronous flood along polygon edges only.

    Each layer uses already resolved adjacent vertices. No loose edges, spatial
    nearest neighbours, root bone, or links between disconnected components.
    """
    starts = _indices(mesh.polygons, 'loop_start')
    ends = starts + _indices(mesh.polygons, 'loop_total') - 1
    following = np.roll(loops, -1)
    following[ends] = loops[starts]
    mask = np.zeros(len(mesh.vertices), dtype=bool)
    mask[list(missing)] = True
    relevant = mask[loops] | mask[following]
    adjacent = defaultdict(set)
    for a, b in zip(loops[relevant].tolist(), following[relevant].tolist()):
        if a != b:
            if a in missing: adjacent[a].add(b)
            if b in missing: adjacent[b].add(a)
    frontier = {i for i in missing if any(n in known for n in adjacent[i])}
    filled = {}
    while frontier:
        batch = {}
        following = set()
        for i in sorted(frontier):
            sums = defaultdict(float)
            point = mesh.vertices[i].co
            for n in sorted(adjacent[i]):
                if n in missing:
                    if n not in frontier: following.add(n)
                    continue
                factor = 1.0 / max(math.dist(point, mesh.vertices[n].co), 1.e-8)
                for group, value in known[n].items():
                    sums[group] += value * factor
            batch[i] = _unit(sums)
        known.update(batch)
        filled.update(batch)
        missing.difference_update(frontier)
        frontier = following
    return filled


def plan_weights(obj, source=None, *, allow_repair=True):
    """Return a serializable summary and sparse replacements without writing Blender data."""
    mesh = obj.data
    rig = obj.find_armature()
    if rig is None:
        raise ValueError('找不到绑定的骨架')
    # Same filter as our FBX export (use_armature_deform_only=False).
    groups = {g.index:g.name for g in obj.vertex_groups if g.name in rig.data.bones}
    loops = _indices(mesh.loops, 'vertex_index')
    used = np.unique(loops).tolist()
    vertices = mesh.vertices
    known, missing, changes = {}, set(), {}
    for i in used:
        vertex = vertices[i]
        if not all(map(math.isfinite, vertex.co)):
            raise ValueError(f'顶点 {i} 坐标异常')
        row = {}
        for item in vertex.groups:
            if item.group not in groups: continue
            value = item.weight
            if not math.isfinite(value) or value < 0:
                raise ValueError(f'顶点 {i} 的骨骼权重无效，请检查 {groups[item.group]}')
            if value > 0: row[item.group] = value
        if not row:
            missing.add(i)
            continue
        total = math.fsum(row.values())
        if abs(total - 1.0) > EPS:
            row = changes[i] = _unit(row)
        known[i] = row
    summary = dict(vertices=len(used), normalized=len(changes), restored=0, interpolated=0)
    if not allow_repair:
        if missing or changes:
            raise ValueError(f'导出副本权重复核失败，未绑定 {len(missing)}，未归一 {len(changes)}')
        return summary, {}
    if missing:
        restored = _restore_original(obj, missing, groups, source)
        summary['restored'] = len(restored)
        missing.difference_update(restored)
        known.update(restored)
        changes.update(restored)
    if missing:
        filled = _interpolate(mesh, loops, missing, known)
        summary['interpolated'] = len(filled)
        changes.update(filled)
    if missing:
        sample = '、'.join(map(str, sorted(missing)[:6]))
        raise ValueError(f'{obj.name} 有 {len(missing)} 个顶点所在网格岛没有可用骨骼权重（顶点 {sample}）。请先为该岛刷权重或传递权重')
    return summary, changes


def apply_snapshot_weights(obj, source=None):
    """Called exclusively on the background snapshot, never the live object."""
    summary, changes = plan_weights(obj, source)
    updates = defaultdict(list)
    for i, row in changes.items():
        for group, value in row.items():
            updates[group, value].append(i)
    for (group, value), indices in updates.items():
        obj.vertex_groups[group].add(indices, value, 'REPLACE')
    if updates: obj.data.update()
    return summary
