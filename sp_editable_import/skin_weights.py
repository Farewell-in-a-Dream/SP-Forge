# SPDX-License-Identifier: GPL-3.0-or-later
"""Plan weights from the current mesh. Only the background FBX copy is edited."""
from collections import defaultdict
import math
import numpy as np

EPS = 1.0e-7
# Match the value actually stored when the user types 0.02 into Blender.
MIN_WEIGHT = float(np.float32(0.02))


def check_armature(obj):
    """Return the single armature accepted by the snapshot exporter."""
    object_id = obj.get('sp_id')
    mods = [m for m in obj.modifiers if not (m.type == 'NODES' and m.node_group
            and object_id and m.node_group.get('sp_preview_for') == object_id)]
    armatures = [m for m in mods if m.type == 'ARMATURE']
    if len(armatures) != 1:
        raise ValueError(f'需要恰好一个骨架修改器，当前有 {len(armatures)} 个')
    if len(mods) != 1:
        raise ValueError('请先应用除骨架和 SP 预览以外的修改器')
    modifier = armatures[0]
    rig = modifier.object
    if rig is None or rig.type != 'ARMATURE' or rig != obj.find_armature():
        raise ValueError('骨架修改器未指定正确的绑定骨架')
    if not modifier.use_vertex_groups:
        raise ValueError('请在骨架修改器中启用顶点组绑定，否则 FBX 不会写入蒙皮权重')
    return rig


def _indices(items, name):
    values = np.empty(len(items), dtype=np.int32)
    items.foreach_get(name, values)
    return values


def _unit(weights):
    total = math.fsum(weights.values())
    return {key: weight / total for key, weight in weights.items()}


def filtered_row(row):
    """Filter painted bone influences once, before computing their relative weights."""
    kept = {g: w for g, w in row.items() if math.isfinite(w) and w >= MIN_WEIGHT}
    if kept and abs(math.fsum(kept.values()) - 1.0) > EPS:
        return _unit(kept)
    return kept


def _interpolate(mesh, loops, missing, known):
    """Propagate resolved rows one layer at a time along real polygon edges."""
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


def _nearest(mesh, missing, anchors):
    """A disconnected piece may have no usable paint. Borrow only within this mesh."""
    from mathutils.kdtree import KDTree
    tree = KDTree(len(anchors))
    for i in sorted(anchors):
        tree.insert(mesh.vertices[i].co, i)
    tree.balance()
    result = {}
    for i in sorted(missing):
        co = mesh.vertices[i].co
        _, donor, distance = tree.find(co)
        # Duplicate positions at UV seams can carry different weights.
        # Resolve equal distances by vertex index, independent of KD-tree order.
        if len(anchors) > 1:
            hits = tree.find_range(co, distance * 1.000001 + 1.e-8)
            if len(hits) > 1:
                _, donor = min((d, index) for _, index, d in hits)
        result[i] = anchors[donor]
    return result


def _paint(vertex, groups):
    return {item.group: item.weight for item in vertex.groups
            if item.group in groups and item.weight != 0.0}


def plan_weights(obj, *, native_indices=None):
    """Read-only export plan. In AUTO only native State weights still need filtering."""
    mesh = obj.data
    rig = obj.find_armature()
    if rig is None:
        raise ValueError('找不到绑定的骨架')
    groups = {g.index for g in obj.vertex_groups if g.name in rig.data.bones}
    loops = _indices(mesh.loops, 'vertex_index')
    used = np.unique(loops).tolist()
    vertices = mesh.vertices
    known, missing, changes = {}, set(), {}
    dropped = trimmed = normalized = 0
    for i in used:
        vertex = vertices[i]
        if not all(map(math.isfinite, vertex.co)):
            raise ValueError(f'顶点 {i} 坐标异常')
        paint = _paint(vertex, groups)
        if native_indices is not None and i not in native_indices:
            # A valid 0.02 can become <0.02 when the painted sum exceeded one.
            # Copied edits and projected paint were processed before mapping.
            known[i] = paint
            continue
        row = filtered_row(paint)
        if len(row) != len(paint):
            dropped += len(paint) - len(row)
            trimmed += 1
        if not row:
            missing.add(i)
            continue
        known[i] = row
        if row != paint:
            changes[i] = row
            if any(w != paint[g] for g, w in row.items()):
                normalized += 1
    summary = dict(vertices=len(used), cutoff=0.02, filtered_influences=dropped,
                   filtered_vertices=trimmed, normalized=normalized, interpolated=0, nearest=0)
    if missing:
        # Prefer painted face vertices. A loose vertex is still paint on this
        # mesh and may be its only valid anchor. Never read the source model.
        anchors = known.copy()
        if not anchors:
            for v in vertices:
                if v.index in missing or not all(map(math.isfinite, v.co)):
                    continue
                row = filtered_row(_paint(v, groups))
                if row:
                    anchors[v.index] = row
        if not anchors:
            raise ValueError('整个网格没有达到 0.02 的骨骼权重，无法自动补齐')
        if known:
            filled = _interpolate(mesh, loops, missing, known)
            summary['interpolated'] = len(filled)
            changes.update(filled)
        if missing:
            summary['nearest'] = len(missing)
            changes.update(_nearest(mesh, missing, anchors))
    return summary, changes


def verify_snapshot_weights(obj):
    """Validate final sums without applying the paint cutoff a second time."""
    groups = {g.index for g in obj.vertex_groups if g.name in obj.find_armature().data.bones}
    used = np.unique(_indices(obj.data.loops, 'vertex_index')).tolist()
    for i in used:
        row = _paint(obj.data.vertices[i], groups)
        if (not all(math.isfinite(w) and w > 0 for w in row.values()) or
                abs(math.fsum(row.values()) - 1.0) > EPS):
            raise ValueError(f'{obj.name} 导出副本权重写入失败，顶点 {i}')
    return len(used)


def apply_snapshot_weights(obj, *, native_indices=None):
    """Called exclusively on the background snapshot, never the live object."""
    summary, changes = plan_weights(obj, native_indices=native_indices)
    if not changes:
        return summary
    bones = obj.find_armature().data.bones
    bone_groups = {g.index for g in obj.vertex_groups if g.name in bones}
    stale = defaultdict(list)
    updates = defaultdict(list)
    for i, row in changes.items():
        for item in obj.data.vertices[i].groups:
            if item.group in bone_groups and item.group not in row:
                stale[item.group].append(i)
        for group, value in row.items():
            updates[group, value].append(i)
    for group, indices in stale.items():
        obj.vertex_groups[group].remove(indices)
    for (group, value), indices in updates.items():
        obj.vertex_groups[group].add(indices, value, 'REPLACE')
    obj.data.update()
    return summary
