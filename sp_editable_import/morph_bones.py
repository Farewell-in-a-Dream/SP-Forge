# SPDX-License-Identifier: GPL-3.0-or-later
"""Encode relative shape keys into parent-local auxiliary morph bones.

Silver Palace's cooked M_Skin master material lacks bUsedWithMorphTargets, so
UE 5.4's FSkeletalMeshSceneProxy::UpdateMorphMaterialUsage_GameThread falls
back to WorldGridMaterial whenever ActiveMorphTargets is non-empty.

Also, Silver Palace 1.0.0.36 ships with:
  r.GPUSkin.Support16BitBoneIndex=False   (<= 256 bones per section)
  r.GPUSkin.UnlimitedBoneInfluences=False (<= 8 bone influences per vertex)

Encoding each morph into parent-local auxiliary bones and stealing weight
exclusively from each bone's own parent preserves:
  - 0 UMorphTarget / 0 ActiveMorphTargets (100% native M_Skin + rain shader)
  - <= 8 bone influences per vertex and < 256 weighted bones per section
  - exact identity at t = 0 under any animation pose (0 tearing)
  - continuous 0..1 / ANIMATED / FOLLOW deformation in Shipping without
    modifying or packaging the game's native USkeleton.
"""
from __future__ import annotations

import math
from collections import defaultdict
import numpy as np

MAX_INFLUENCES = 8
MAX_SECTION_BONES = 256
PREFERRED_PARENT_MIN_WEIGHT = 0.20
STEAL_RATIO = 0.85
MIN_AXIS_WEIGHT = 1.0 / 512.0
DELTA_EPS = 1.0e-6
CLUSTER_MAX_K = 16
CLUSTER_TARGET_MM = 0.35

_AXES = (
    ('PX', np.array((1.0, 0.0, 0.0), dtype=np.float64)),
    ('NX', np.array((-1.0, 0.0, 0.0), dtype=np.float64)),
    ('PY', np.array((0.0, 1.0, 0.0), dtype=np.float64)),
    ('NY', np.array((0.0, -1.0, 0.0), dtype=np.float64)),
    ('PZ', np.array((0.0, 0.0, 1.0), dtype=np.float64)),
    ('NZ', np.array((0.0, 0.0, -1.0), dtype=np.float64)),
)


def blender_delta_to_ue_cm(delta_m) -> list[float]:
    """Convert a Blender-space meter vector to UE Component Space cm.

    Matches collision.py:146 and snapshot_fbx.py:174-200:
    FBX export scales by 100 and reflects Y once -> (100*dx, -100*dy, 100*dz).
    """
    dx, dy, dz = float(delta_m[0]), float(delta_m[1]), float(delta_m[2])
    return [100.0 * dx, -100.0 * dy, 100.0 * dz]


def _normalize_row(row: dict[str, float]) -> dict[str, float]:
    clean = {k: float(v) for k, v in row.items() if math.isfinite(v) and v > 0.0}
    total = math.fsum(clean.values())
    if total <= 0.0:
        return {}
    return {k: v / total for k, v in clean.items()}


def _quantize_row_8bit(row: dict[str, float]) -> dict[str, float]:
    if not row:
        return {}
    norm = _normalize_row(row)
    keys = list(norm.keys())
    vals = np.array([norm[k] for k in keys], dtype=np.float64)
    q = np.floor(vals * 255.0 + 0.5).astype(np.int64)
    diff = 255 - int(q.sum())
    if diff != 0 and len(q) > 0:
        idx = int(np.argmax(q))
        q[idx] = max(0, int(q[idx]) + diff)
    return {k: float(qv) / 255.0 for k, qv in zip(keys, q) if qv > 0}


def _minimax_cluster_directions(deltas: np.ndarray, max_k: int = CLUSTER_MAX_K, target_mm: float = CLUSTER_TARGET_MM):
    """Farthest-first minimax direction clustering (1 auxiliary bone per vertex).

    Starts from the largest-magnitude displacement direction and iteratively
    splits at the vertex with the highest millimeter residual error until
    either max_k clusters are reached or max residual <= target_mm.
    """
    mags = np.linalg.norm(deltas, axis=1)
    dirs = deltas / np.where(mags[:, None] > 1e-12, mags[:, None], 1.0)
    centers = [dirs[int(np.argmax(mags))].copy()]

    while True:
        mat = np.array(centers, dtype=np.float64)
        projs = np.maximum(0.0, deltas @ mat.T)
        best_k = np.argmax(projs, axis=1)
        best_proj = projs[np.arange(len(deltas)), best_k]

        for _ in range(4):
            for k in range(len(centers)):
                sel = (best_k == k) & (best_proj > 0.0)
                if np.any(sel):
                    vec = (deltas[sel] * mags[sel, None]).sum(axis=0)
                    nrm = float(np.linalg.norm(vec))
                    if nrm > 1e-12:
                        centers[k] = vec / nrm
            mat = np.array(centers, dtype=np.float64)
            projs = np.maximum(0.0, deltas @ mat.T)
            best_k = np.argmax(projs, axis=1)
            best_proj = projs[np.arange(len(deltas)), best_k]

        recon = best_proj[:, None] * mat[best_k]
        err_mm = np.linalg.norm(deltas - recon, axis=1) * 1000.0
        worst_i = int(np.argmax(err_mm))
        if len(centers) >= max_k or float(err_mm[worst_i]) <= target_mm:
            break
        centers.append(dirs[worst_i].copy())

    return np.array(centers, dtype=np.float64), best_k, best_proj


def encode_morph_bones(
    verts: np.ndarray,
    weight_rows: list[dict[str, float]],
    morph_deltas: list[tuple[str, np.ndarray]],
    *,
    native_bones: set[str] | None = None,
    section_vertex_sets: list[set[int]] | None = None,
    reserved_names: set[str] | None = None,
    steal_ratio: float = STEAL_RATIO,
    max_influences: int = MAX_INFLUENCES,
    cluster_max_k: int = CLUSTER_MAX_K,
) -> dict:
    """Encode morph vertex deltas into parent-exclusive auxiliary bones (<= 8 influences/vert)."""
    n_verts = len(verts)
    if len(weight_rows) != n_verts:
        raise ValueError('顶点权重数量与网格顶点数不一致')
    if not morph_deltas:
        return dict(
            weights=[_normalize_row(r) for r in weight_rows],
            morphs=[],
            added_bones=[],
            stats=dict(total_bones_added=0, max_influences=0, clipped_vertices=0,
                       max_error_mm=0.0, mean_error_mm=0.0),
        )

    norm_weights = [_normalize_row(r) for r in weight_rows]
    if native_bones is None:
        allowed_parents = {b for row in norm_weights for b in row}
    else:
        allowed_parents = set(native_bones)

    reserved_folded = {n.casefold() for n in (reserved_names or ())}
    for row in norm_weights:
        for b in row:
            reserved_folded.add(b.casefold())

    # Validate morph deltas and compute union of moved vertices
    validated_deltas: list[tuple[str, np.ndarray, np.ndarray]] = []
    moved_union = np.zeros(n_verts, dtype=bool)
    overlap_count = np.zeros(n_verts, dtype=np.int32)
    for m_name, raw_delta in morph_deltas:
        delta = np.asarray(raw_delta, dtype=np.float64)
        if delta.shape != (n_verts, 3) or not np.isfinite(delta).all():
            raise ValueError('形态键位移数组维度或数值无效 ' + m_name)
        mask = np.max(np.abs(delta), axis=1) > DELTA_EPS
        if not np.any(mask):
            raise ValueError('形态键没有有效顶点位移 ' + m_name)
        moved_union |= mask
        overlap_count += mask.astype(np.int32)
        validated_deltas.append((m_name, delta, mask))

    moved_ids = np.where(moved_union)[0].tolist()

    # 1. Greedy parent-bone cover (prefer native bones with w >= 0.20, fallback to argmax native bone)
    uncovered = set(moved_ids)
    assigned_parent: dict[int, str] = {}
    selected_parents: list[str] = []

    while uncovered:
        counts: dict[str, list[int]] = defaultdict(list)
        for vi in uncovered:
            row = norm_weights[vi]
            for b, w in row.items():
                if b in allowed_parents and w >= PREFERRED_PARENT_MIN_WEIGHT:
                    counts[b].append(vi)
        if not counts:
            break
        best_bone = min(counts.keys(), key=lambda b: (-len(counts[b]), b))
        selected_parents.append(best_bone)
        for vi in counts[best_bone]:
            assigned_parent[vi] = best_bone
            uncovered.remove(vi)

    for vi in sorted(uncovered):
        row = norm_weights[vi]
        candidates = [(w, b) for b, w in row.items() if b in allowed_parents and w > 1.0e-4]
        if not candidates:
            raise ValueError(f'形态顶点 {vi} 缺少可用的原骨权重，无法挂载辅助形变骨')
        candidates.sort(key=lambda pair: (-pair[0], pair[1]))
        best_bone = candidates[0][1]
        if best_bone not in selected_parents:
            selected_parents.append(best_bone)
        assigned_parent[vi] = best_bone

    parent_index = {b: idx for idx, b in enumerate(selected_parents)}

    # 2. L1-proportional multi-morph weight budget per vertex
    n_morphs = len(validated_deltas)
    l1_per_morph = np.zeros((n_verts, n_morphs), dtype=np.float64)
    for mi, (_, delta, mask) in enumerate(validated_deltas):
        l1_per_morph[mask, mi] = np.sum(np.abs(delta[mask]), axis=1)
    l1_total = np.sum(l1_per_morph, axis=1)

    # 3. Choose encoding mode per morph:
    #    - If every vertex moved by morph mi fits 3-axis budget without exceeding max_influences (8),
    #      use exact 6-axis basis (<= 6 bones, 3/vert).
    #    - Otherwise (multi-morph overlap or high native influence count), use Minimax Farthest-First
    #      Direction Clustering (1 aux bone/vert/morph) so total influences stay <= 8 with 0 clipping.
    vert_aux: dict[int, list[tuple[str, float, str]]] = defaultdict(list)
    bone_records: dict[str, dict] = {}
    morph_bone_lists: list[list[str]] = [[] for _ in range(n_morphs)]
    morph_modes: list[str] = []

    for mi, (m_name, delta, mask) in enumerate(validated_deltas):
        m_verts = np.where(mask)[0].tolist()
        can_use_axis6 = all(
            len(norm_weights[vi]) + 3 * int(overlap_count[vi]) <= max_influences
            for vi in m_verts
        )
        mode = 'AXIS6' if can_use_axis6 else 'CLUSTER'
        morph_modes.append(mode)

        by_parent: dict[str, list[int]] = defaultdict(list)
        for vi in m_verts:
            by_parent[assigned_parent[vi]].append(vi)

        for p_bone in selected_parents:
            p_verts = by_parent.get(p_bone)
            if not p_verts:
                continue
            p_idx = parent_index[p_bone]

            if mode == 'AXIS6':
                req_d = 0.0
                for vi in p_verts:
                    w_p = norm_weights[vi][p_bone]
                    avail = steal_ratio * w_p * (l1_per_morph[vi, mi] / l1_total[vi])
                    if avail <= 1.0e-9:
                        continue
                    req_d = max(req_d, float(l1_per_morph[vi, mi] / avail))
                if req_d <= DELTA_EPS:
                    continue

                for axis_tag, axis_vec in _AXES:
                    axis_idx = 0 if axis_tag[1] == 'X' else (1 if axis_tag[1] == 'Y' else 2)
                    sign = 1.0 if axis_tag[0] == 'P' else -1.0
                    hits: list[tuple[int, float]] = []
                    for vi in p_verts:
                        comp = delta[vi, axis_idx] * sign
                        if comp <= DELTA_EPS:
                            continue
                        alpha = comp / req_d
                        if alpha >= MIN_AXIS_WEIGHT:
                            hits.append((vi, float(alpha)))
                    if not hits:
                        continue

                    b_name = f'SP_MB_{mi}_{p_idx}_{axis_tag}'
                    if b_name.casefold() in reserved_folded:
                        raise ValueError('辅助形态骨名称与现有骨骼冲突 ' + b_name)
                    reserved_folded.add(b_name.casefold())
                    blender_delta = axis_vec * req_d
                    bone_records[b_name] = dict(
                        bone=b_name,
                        parent=p_bone,
                        morph_index=mi,
                        morph_name=m_name,
                        blender_delta=blender_delta,
                        component_delta=blender_delta_to_ue_cm(blender_delta),
                    )
                    morph_bone_lists[mi].append(b_name)
                    for vi, alpha in hits:
                        vert_aux[vi].append((b_name, alpha, p_bone))
            else:
                p_arr = np.array(p_verts, dtype=np.int64)
                p_deltas = delta[p_arr]
                centers, best_k, best_proj = _minimax_cluster_directions(p_deltas, max_k=cluster_max_k)
                for k in range(len(centers)):
                    sel = np.where((best_k == k) & (best_proj > DELTA_EPS))[0]
                    if len(sel) == 0:
                        continue
                    req_d = 0.0
                    for local_i in sel:
                        vi = int(p_arr[local_i])
                        w_p = norm_weights[vi][p_bone]
                        avail = steal_ratio * w_p * (l1_per_morph[vi, mi] / l1_total[vi])
                        if avail <= 1.0e-9:
                            continue
                        req_d = max(req_d, float(best_proj[local_i] / avail))
                    if req_d <= DELTA_EPS:
                        continue
                    hits = []
                    for local_i in sel:
                        vi = int(p_arr[local_i])
                        alpha = float(best_proj[local_i] / req_d)
                        if alpha >= MIN_AXIS_WEIGHT:
                            hits.append((vi, alpha))
                    if not hits:
                        continue
                    b_name = f'SP_MB_{mi}_{p_idx}_C{k:02d}'
                    if b_name.casefold() in reserved_folded:
                        raise ValueError('辅助形态骨名称与现有骨骼冲突 ' + b_name)
                    reserved_folded.add(b_name.casefold())
                    blender_delta = centers[k] * req_d
                    bone_records[b_name] = dict(
                        bone=b_name,
                        parent=p_bone,
                        morph_index=mi,
                        morph_name=m_name,
                        blender_delta=blender_delta,
                        component_delta=blender_delta_to_ue_cm(blender_delta),
                    )
                    morph_bone_lists[mi].append(b_name)
                    for vi, alpha in hits:
                        vert_aux[vi].append((b_name, alpha, p_bone))

    # 4. Parent-exclusive weight stealing + hard MAX_INFLUENCES (8) cap with exact weight conservation
    updated_weights: list[dict[str, float]] = [dict(r) for r in norm_weights]
    used_aux_bones: set[str] = set()
    clipped_vertices = 0
    max_inf_seen = 0

    for vi in range(n_verts):
        aux_list = vert_aux.get(vi)
        if not aux_list:
            max_inf_seen = max(max_inf_seen, len(updated_weights[vi]))
            continue
        row = dict(norm_weights[vi])
        p_bone = assigned_parent[vi]
        p_avail = row.get(p_bone, 0.0)

        aux_map: dict[str, float] = {}
        total_take = 0.0
        for b_name, alpha, _ in aux_list:
            aux_map[b_name] = aux_map.get(b_name, 0.0) + alpha
            total_take += alpha
        if total_take > p_avail and total_take > 0.0:
            scale = p_avail / total_take
            aux_map = {k: v * scale for k, v in aux_map.items()}
            total_take = p_avail

        rem_parent = max(0.0, p_avail - total_take)
        if rem_parent > 1.0e-9:
            row[p_bone] = rem_parent
        else:
            row.pop(p_bone, None)

        base_other_count = len(row) - (1 if p_bone in row else 0)
        if base_other_count + (1 if p_bone in row else 0) + len(aux_map) > max_influences:
            clipped_vertices += 1
            allowed_aux = max(0, max_influences - base_other_count - 1)
            ordered_aux = sorted(aux_map.items(), key=lambda kv: (-kv[1], kv[0]))
            kept = dict(ordered_aux[:allowed_aux])
            returned = math.fsum(v for _, v in ordered_aux[allowed_aux:])
            aux_map = kept
            row[p_bone] = row.get(p_bone, 0.0) + returned

        for b_name, w in aux_map.items():
            if w > 1.0e-9:
                row[b_name] = w
                used_aux_bones.add(b_name)

        updated_weights[vi] = _normalize_row(row)
        if len(updated_weights[vi]) > max_influences:
            raise ValueError(f'顶点 {vi} 权重骨数 {len(updated_weights[vi])} 超过客户端上限 {max_influences}')
        max_inf_seen = max(max_inf_seen, len(updated_weights[vi]))

    # 5. Prune unused aux bones and compute 8-bit quantized rest-pose reconstruction errors
    added_bones: list[dict] = []
    morph_reports: list[dict] = []
    q_weights = [_quantize_row_8bit(r) for r in updated_weights]

    overall_max_mm = 0.0
    overall_mean_sum = 0.0
    overall_moved_total = 0

    for mi, (m_name, delta, mask) in enumerate(validated_deltas):
        active_names = [b for b in morph_bone_lists[mi] if b in used_aux_bones]
        if not active_names:
            raise ValueError('形态键在骨骼权重编码后未保留有效辅助骨 ' + m_name)
        m_bones_out = []
        for b_name in active_names:
            rec = bone_records[b_name]
            entry = dict(
                bone=rec['bone'],
                parent=rec['parent'],
                component_delta=rec['component_delta'],
            )
            m_bones_out.append(entry)
            added_bones.append(dict(entry, morph_name=m_name))

        m_ids = np.where(mask)[0]
        recon = np.zeros((len(m_ids), 3), dtype=np.float64)
        for idx_local, vi in enumerate(m_ids):
            qw = q_weights[vi]
            for b_name in active_names:
                w = qw.get(b_name)
                if w:
                    recon[idx_local] += w * bone_records[b_name]['blender_delta']
        err_mm = np.linalg.norm(recon - delta[m_ids], axis=1) * 1000.0
        max_mm = float(err_mm.max()) if len(err_mm) else 0.0
        mean_mm = float(err_mm.mean()) if len(err_mm) else 0.0
        overall_max_mm = max(overall_max_mm, max_mm)
        overall_mean_sum += float(err_mm.sum())
        overall_moved_total += len(err_mm)
        morph_reports.append(dict(
            name=m_name,
            mode=morph_modes[mi],
            bones=m_bones_out,
            bone_count=len(m_bones_out),
            max_error_mm=round(max_mm, 4),
            mean_error_mm=round(mean_mm, 4),
        ))

    # 6. Verify per-section bone budget (< 256)
    if section_vertex_sets is not None:
        for sec_idx, vset in enumerate(section_vertex_sets):
            sec_bones = {b for vi in vset for b in updated_weights[vi]}
            if len(sec_bones) >= MAX_SECTION_BONES:
                raise ValueError(
                    f'分段 {sec_idx} 辅助形态骨注入后总权重骨数 {len(sec_bones)} 达到 UE 8-bit 上限 {MAX_SECTION_BONES}'
                )
    else:
        all_bones = {b for row in updated_weights for b in row}
        if len(all_bones) >= MAX_SECTION_BONES:
            raise ValueError(
                f'网格辅助形态骨注入后总权重骨数 {len(all_bones)} 达到 UE 8-bit 上限 {MAX_SECTION_BONES}'
            )

    return dict(
        weights=updated_weights,
        morphs=morph_reports,
        added_bones=added_bones,
        stats=dict(
            total_bones_added=len(added_bones),
            max_influences=max_inf_seen,
            clipped_vertices=clipped_vertices,
            max_error_mm=round(overall_max_mm, 4),
            mean_error_mm=round(overall_mean_sum / max(overall_moved_total, 1), 4),
        ),
    )


def apply_morph_bones_to_snapshot(obj, rig, morphs: list[dict], *, native_bones: set[str] | None = None) -> dict:
    """Inject auxiliary morph bones into an isolated Blender export snapshot and clear shape keys."""
    import bpy

    mesh = obj.data
    keys = mesh.shape_keys
    if not keys:
        raise ValueError('导出快照缺少形态键数据')
    ref = keys.reference_key
    n_verts = len(mesh.vertices)
    ref_co = np.empty((n_verts, 3), dtype=np.float64)
    ref.data.foreach_get('co', ref_co.ravel())

    morph_deltas = []
    for row in morphs:
        kb = keys.key_blocks.get(row['name'])
        if kb is None:
            raise ValueError('导出快照缺少已配置的形态键 ' + row['name'])
        co = np.empty((n_verts, 3), dtype=np.float64)
        kb.data.foreach_get('co', co.ravel())
        morph_deltas.append((row['name'], co - ref_co))

    rig_bone_names = set(rig.data.bones.keys())
    if native_bones is None:
        native_set = {b for b in rig_bone_names if not b.startswith('SP_Dyn_')}
    else:
        native_set = set(native_bones) & rig_bone_names

    idx_to_name = {g.index: g.name for g in obj.vertex_groups if g.name in rig_bone_names}
    weight_rows: list[dict[str, float]] = []
    for v in mesh.vertices:
        row_w: dict[str, float] = {}
        for g in v.groups:
            name = idx_to_name.get(g.group)
            if name and g.weight > 0.0:
                row_w[name] = float(g.weight)
        weight_rows.append(row_w)

    sec_sets: dict[int, set[int]] = defaultdict(set)
    for poly in mesh.polygons:
        sec_sets[int(poly.material_index)].update(poly.vertices)
    section_vertex_sets = [sec_sets[k] for k in sorted(sec_sets)]

    encoded = encode_morph_bones(
        ref_co,
        weight_rows,
        morph_deltas,
        native_bones=native_set,
        section_vertex_sets=section_vertex_sets,
        reserved_names=rig_bone_names | {g.name for g in obj.vertex_groups},
    )

    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for spec in encoded['added_bones']:
            pb = rig.data.edit_bones.get(spec['parent'])
            if pb is None:
                raise ValueError('辅助形态骨父骨缺失 ' + spec['parent'])
            eb = rig.data.edit_bones.new(spec['bone'])
            eb.parent = pb
            eb.use_connect = False
            eb.use_deform = True
            eb.head = pb.head.copy()
            eb.tail = pb.tail.copy()
            eb.roll = pb.roll
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.view_layer.objects.active = obj
    bpy.context.view_layer.update()

    vg_by_name = {g.name: g for g in obj.vertex_groups}
    for spec in encoded['added_bones']:
        vg_by_name[spec['bone']] = obj.vertex_groups.new(name=spec['bone'])

    new_weights = encoded['weights']
    for vi in range(n_verts):
        old_w = weight_rows[vi]
        new_w = new_weights[vi]
        if old_w == new_w:
            continue
        for b_name in list(old_w.keys()):
            if b_name not in new_w:
                vg_by_name[b_name].remove([vi])
        for b_name, w in new_w.items():
            vg_by_name[b_name].add([vi], float(w), 'REPLACE')

    # Hard assertion on Blender mesh before FBX export: every vertex <= 8 non-zero rig groups
    for vi, v in enumerate(mesh.vertices):
        active_groups = [g for g in v.groups if obj.vertex_groups[g.group].name in rig.data.bones and g.weight > 1e-9]
        if len(active_groups) > MAX_INFLUENCES:
            raise ValueError(f'快照顶点 {vi} 权重骨数 {len(active_groups)} 超过客户端上限 {MAX_INFLUENCES}')

    obj.shape_key_clear()
    mesh.vertices.foreach_set('co', np.ascontiguousarray(ref_co, dtype=np.float32).ravel())
    mesh.update()

    return dict(
        morphs=encoded['morphs'],
        added_bones=encoded['added_bones'],
        stats=encoded['stats'],
    )
