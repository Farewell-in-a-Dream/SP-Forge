# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-directory / cross-skeleton / cross-slot variant retargeting for Silver Palace.

Supports:
1. Resolving FModel .uemodel sources across Hero/, Boss/, and NPC/ folders.
2. Strict core-bone world rest-pose compatibility checking (blocking heel/flat-foot
   or incompatible rig mismatches with exact bone names and degree/mm deltas).
3. Ancestor-bone weight folding for missing child bones (preserving exact unit
   weight sums per vertex when retargeting onto a smaller target skeleton).
4. Cross-slot material, control, and physics-chain remapping.
5. Isolated Blender snapshot skeleton rebuild & vertex-group folding (never mutating
   user scene objects or shipping an overriding USkeleton).
"""
from __future__ import annotations

from collections import defaultdict
import copy
import hashlib
import math
from pathlib import Path
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

try:
    from .delivery import require, resolve_source, valid_pkg
except ImportError:
    from delivery import require, resolve_source, valid_pkg

_CHARRES_SUFFIX = ('silverpalace', 'content', 'artres', 'charres')
_SAFE_NAME_RE = re.compile(r'^[a-zA-Z0-9_-]+$')

# Core humanoid torso, limb, head, and foot bones checked by the rest-pose gate.
# Decorative cloth/hair/accessory chains (dyn_*, ik_*, vb_*, *_twist*, *_corrective*)
# are intentionally excluded so benign cloth rest-pose deltas do not trigger false
# rejections, while real body/foot mismatches (such as heel vs flat-foot rigs) are
# deterministically blocked.
_CORE_BONE_RE = re.compile(
    r'^(?:'
    r'root|pelvis|'
    r'spine_0[1-5]|'
    r'neck_0[1-2]|head|'
    r'(?:clavicle|upperarm|lowerarm|hand|thigh|calf|foot|ball|foot_fwd)_[lr]'
    r')$',
    re.IGNORECASE,
)

DEFAULT_MAX_CORE_ANGLE_DEG = 5.0
DEFAULT_MAX_CORE_POS_MM = 10.0


def is_core_humanoid_bone(name: str) -> bool:
    """Return True if *name* is a core humanoid torso/limb/foot/head bone."""
    return bool(name and _CORE_BONE_RE.match(name))


def resolve_variant_source(path: str | Path) -> dict:
    """Resolve a Silver Palace .uemodel under Hero/, Boss/, or NPC/ CharRes trees.

    Hero paths delegate to ``delivery.resolve_source`` so existing Hero invariants
    remain 100% identical. Boss and NPC paths under ``SilverPalace/Content/ArtRes/CharRes/``
    resolve their own character root, relative path, and long UE package path.
    """
    p = Path(path).resolve(strict=True)
    require(p.is_file() and p.suffix.casefold() == '.uemodel', '变体目标必须是现有的 .uemodel 文件')
    charres = next(
        (x for x in p.parents if len(x.parts) >= 4 and tuple(n.casefold() for n in x.parts[-4:]) == _CHARRES_SUFFIX),
        None,
    )
    require(charres is not None, '变体网格不在 SilverPalace/Content/ArtRes/CharRes/ 目录下')
    rel_charres = p.relative_to(charres)
    parts = rel_charres.parts
    require(len(parts) >= 4, '变体网格目录层级不完整：' + str(p))
    category = parts[0]
    cat_low = category.casefold()
    if cat_low == 'hero':
        layout = resolve_source(p)
        layout['category'] = 'Hero'
        return layout
    content = charres.parents[1]
    if cat_low == 'boss':
        require(_SAFE_NAME_RE.fullmatch(parts[1]), '无效的 Boss 目录名：' + parts[1])
        char_root = charres / parts[0] / parts[1]
        cat_label = 'Boss'
    elif cat_low == 'npc':
        # NPC assets live either under NPC/<Class_X>/<Name>/... or NPC/<Name>/...
        if len(parts) >= 5 and parts[1].casefold().startswith('class_'):
            require(_SAFE_NAME_RE.fullmatch(parts[2]), '无效的 NPC 目录名：' + parts[2])
            char_root = charres / parts[0] / parts[1] / parts[2]
        else:
            require(_SAFE_NAME_RE.fullmatch(parts[1]), '无效的 NPC 目录名：' + parts[1])
            char_root = charres / parts[0] / parts[1]
        cat_label = 'NPC'
    else:
        raise ValueError('仅支持 Hero / Boss / NPC 目录下的白银之城角色变体：' + str(p))
    rel = p.relative_to(char_root)
    require('meshes' in [s.casefold() for s in rel.parts[:-1]], '请选择目标变体 Meshes 目录下的 .uemodel')
    package = valid_pkg('/Game/' + p.relative_to(content).with_suffix('').as_posix())
    return dict(
        root=str(char_root),
        content=str(content),
        character_path=rel.as_posix(),
        character=char_root.name,
        package=package,
        category=cat_label,
    )


def parse_extra_variant_paths(raw: str, *, abspath_fn=None) -> list[Path]:
    """Parse semicolon/newline-separated extra .uemodel paths from scene settings."""
    if not raw or not str(raw).strip():
        return []
    out: list[Path] = []
    seen: set[str] = set()
    for token in re.split(r'[\r\n;]+', str(raw)):
        text = token.strip().strip('"').strip("'")
        if not text:
            continue
        if abspath_fn is not None:
            text = abspath_fn(text)
        p = Path(text).expanduser()
        key = str(p).casefold()
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _quat_to_rot3(q) -> np.ndarray:
    """Convert UEFormat/v10 quaternion (x, y, z, w) to a 3x3 rotation matrix."""
    import numpy as np

    x, y, z, w = (float(q[0]), float(q[1]), float(q[2]), float(q[3]))
    n = math.sqrt(x * x + y * y + z * z + w * w)
    require(math.isfinite(n) and n > 1e-7, '骨骼旋转四元数异常')
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([
        [1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)],
        [2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)],
        [2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)],
    ], dtype=np.float64)


def _rot_angle_deg(r1: np.ndarray, r2: np.ndarray) -> float:
    import numpy as np

    trace = float(np.trace(r1.T @ r2))
    cos_val = max(-1.0, min(1.0, (trace - 1.0) * 0.5))
    return math.degrees(math.acos(cos_val))


def compute_world_rest_transforms(bones) -> tuple[dict[str, np.ndarray], dict[str, np.ndarray]]:
    """Compute model-space rest-pose position (meters) and 3x3 rotation per bone."""
    import numpy as np

    positions: dict[str, np.ndarray] = {}
    rotations: dict[str, np.ndarray] = {}
    names: set[str] = set()
    for idx, bone in enumerate(bones):
        low = bone.name.casefold()
        require(low and low not in names, '目标或源骨架存在重复骨名：' + bone.name)
        names.add(low)
        local_rot = _quat_to_rot3(bone.rotation)
        local_pos = np.array(bone.position, dtype=np.float64)
        require(np.isfinite(local_pos).all(), '骨骼静置位移无效：' + bone.name)
        parent_idx = int(bone.parent_index)
        require(-1 <= parent_idx < idx, f'骨骼父级顺序异常：{bone.name} -> {parent_idx}')
        if parent_idx < 0:
            rotations[bone.name] = local_rot
            positions[bone.name] = local_pos
        else:
            parent_name = bones[parent_idx].name
            parent_rot = rotations[parent_name]
            # As in bridge.create_rig, v10 translations already include ancestor scales.
            rotations[bone.name] = parent_rot @ local_rot
            positions[bone.name] = positions[parent_name] + parent_rot @ local_pos
    return positions, rotations


def check_rest_pose_compatibility(
    src_bones,
    dst_bones,
    *,
    max_core_angle_deg: float = DEFAULT_MAX_CORE_ANGLE_DEG,
    max_core_pos_mm: float = DEFAULT_MAX_CORE_POS_MM,
) -> dict:
    """Verify core humanoid bones share compatible world rest pose before retargeting.

    Raises ValueError naming the exact offending bone(s), rotation diff (deg), and
    position diff (mm) when any core torso/limb/foot bone exceeds thresholds.
    """
    import numpy as np

    require(
        all(math.isfinite(x) and x > 0 for x in (max_core_angle_deg, max_core_pos_mm)),
        '核心骨骼静置姿势容差必须为正数',
    )
    src_pos, src_rot = compute_world_rest_transforms(src_bones)
    dst_pos, dst_rot = compute_world_rest_transforms(dst_bones)
    common_core = sorted(
        name for name in (src_pos.keys() & dst_pos.keys())
        if is_core_humanoid_bone(name)
    )
    require(bool(common_core), '目标变体与源网格没有共同的核心人体骨骼，无法自动折叠适配')
    if any(is_core_humanoid_bone(name) and name.casefold() != 'root' for name in src_pos):
        require(any(name.casefold() != 'root' for name in common_core),
                '目标变体与源网格缺少共同的人体关节，无法自动折叠适配')

    violations = []
    max_angle = 0.0
    max_pos_mm = 0.0
    worst_bone = common_core[0]
    worst_score = -1.0
    for name in common_core:
        angle = _rot_angle_deg(src_rot[name], dst_rot[name])
        pos_mm = float(np.linalg.norm(src_pos[name] - dst_pos[name])) * 1000.0
        max_angle = max(max_angle, angle)
        max_pos_mm = max(max_pos_mm, pos_mm)
        score = max(angle / max_core_angle_deg, pos_mm / max_core_pos_mm)
        if score > worst_score:
            worst_bone = name
            worst_score = score
        if angle > max_core_angle_deg or pos_mm > max_core_pos_mm:
            violations.append((angle, pos_mm, name))

    if violations:
        violations.sort(key=lambda item: (item[0] / max_core_angle_deg + item[1] / max_core_pos_mm), reverse=True)
        details = '、'.join(
            f'{name}（旋转差 {angle:.2f}°，位移差 {pos_mm:.2f} mm）'
            for angle, pos_mm, name in violations[:4]
        )
        raise ValueError(
            f'核心骨骼静置姿势差异过大（如高跟/平底脚踝或体型不匹配，上限 {max_core_angle_deg:.1f}° / '
            f'{max_core_pos_mm:.1f} mm）：{details}；已中止自动折叠以免关节/脚型扭曲'
        )
    return dict(
        checked_core_bones=len(common_core),
        max_angle_deg=round(max_angle, 4),
        max_pos_mm=round(max_pos_mm, 4),
        worst_bone=worst_bone,
    )


def build_ancestor_fold_map(src_bones, dst_bones) -> dict[str, str]:
    """Map every bone absent from *dst_bones* to its nearest valid ancestor in *dst_bones*."""
    dst_names = {b.name for b in dst_bones}
    fold_map: dict[str, str] = {}
    for bone in src_bones:
        if bone.name in dst_names:
            continue
        cur_parent = int(bone.parent_index)
        visited: set[int] = set()
        target_name = None
        while cur_parent >= 0:
            require(cur_parent not in visited and cur_parent < len(src_bones), '源骨架存在环状或越界父级：' + bone.name)
            visited.add(cur_parent)
            cand = src_bones[cur_parent]
            if cand.name in dst_names:
                target_name = cand.name
                break
            cur_parent = int(cand.parent_index)
        require(target_name is not None, f'缺失骨骼 {bone.name} 在目标骨架中找不到可折叠的有效祖先骨')
        fold_map[bone.name] = target_name
    return fold_map


def fold_vertex_weights(
    weight_rows: list[dict[str, float]],
    fold_map: dict[str, str],
    valid_dst_bones: set[str],
) -> tuple[list[dict[str, float]], dict]:
    """Fold missing bone weights onto their mapped ancestor bones, preserving unit sums."""
    folded: list[dict[str, float]] = []
    affected_vertices = 0
    folded_bones_used: set[str] = set()
    max_sum_error = 0.0
    for row in weight_rows:
        values = []
        merged: dict[str, float] = {}
        changed = False
        for bone_name, weight in row.items():
            w = float(weight)
            require(math.isfinite(w) and w >= 0.0, '顶点权重无效：' + bone_name)
            if not w:
                continue
            values.append(w)
            target = fold_map.get(bone_name, bone_name)
            if target != bone_name:
                changed = True
                folded_bones_used.add(bone_name)
            require(target in valid_dst_bones, f'顶点权重引用了目标骨架不存在的骨骼：{bone_name} -> {target}')
            merged[target] = merged.get(target, 0.0) + w
        before_sum = math.fsum(values)
        after_sum = math.fsum(merged.values())
        max_sum_error = max(max_sum_error, abs(after_sum - before_sum))
        if changed:
            affected_vertices += 1
        folded.append(merged)
    return folded, dict(
        folded_bone_count=len(fold_map),
        folded_bones_used=len(folded_bones_used),
        affected_vertices=affected_vertices,
        max_sum_error=round(max_sum_error, 12),
    )


def retarget_physics_chains(
    chains: list[dict],
    dst_bone_names: set[str],
    fold_map: dict[str, str],
) -> tuple[list[dict], list[str]]:
    """Remap custom physics chain parents and collision drivers to valid native bones."""
    retargeted = []
    notices = []
    reserved = {name.casefold() for name in dst_bone_names}
    for chain in chains or ():
        item = copy.deepcopy(chain)
        export_bones = item['bones']
        snapshot_bones = item.get('source_bones', export_bones)
        require(export_bones and len(snapshot_bones) == len(export_bones), '物理链骨名清单无效')
        for source, dest in zip(snapshot_bones, export_bones, strict=True):
            names = {source.casefold(), dest.casefold()}
            require(all(names) and names.isdisjoint(reserved),
                    '物理链自定义骨与目标原骨或其他链重名：' + source + ' / ' + dest)
            reserved.update(names)
        parent = item['parent']
        mapped = fold_map.get(parent, parent)
        require(mapped in dst_bone_names, f'物理链 {export_bones[0]} 的挂点 {parent} 无可用目标骨骼')
        item['parent'] = mapped
        if mapped != parent:
            notices.append(f'物理链 {export_bones[0]} 挂点 {parent} → 自动折叠至祖先骨 {mapped}')
        for sphere in item.get('spheres', ()):
            driver = sphere['bone']
            mapped = fold_map.get(driver, driver)
            require(mapped in dst_bone_names, f'物理链 {export_bones[0]} 的碰撞球跟随骨 {driver} 无可用目标骨骼')
            # center_cm is in component rest space. The UE commandlet computes the
            # target bone-local offset from the new bind pose, so keep this center.
            sphere['bone'] = mapped
            if mapped != driver:
                notices.append(f'物理链 {export_bones[0]} 碰撞球 {driver} → 自动折叠至祖先骨 {mapped}')
        retargeted.append(item)
    return retargeted, notices


def match_native_slots(base_names: list[str], dst_names: list[str]) -> dict[int, int]:
    """Match native slot names, reserving exact names before any suffix normalization."""
    base_names = [name.casefold() for name in base_names]
    dst_names = [name.casefold() for name in dst_names]
    require(len(set(base_names)) == len(base_names) and len(set(dst_names)) == len(dst_names),
            '源或目标变体存在重复的原生槽名')
    dst_by_name = {name: j for j, name in enumerate(dst_names)}
    matched = {i: dst_by_name[name] for i, name in enumerate(base_names) if name in dst_by_name}
    if len(base_names) == len(dst_names):
        # Some variants omit the trailing 01 from a slot name. Only use this
        # convention when both unmatched sides identify exactly one counterpart.
        base_stems = defaultdict(list)
        dst_stems = defaultdict(list)
        used_dst = set(matched.values())
        for i, name in enumerate(base_names):
            if i not in matched:
                base_stems[re.sub(r'01$', '', name)].append(i)
        for j, name in enumerate(dst_names):
            if j not in used_dst:
                dst_stems[re.sub(r'01$', '', name)].append(j)
        for stem, indices in base_stems.items():
            targets = dst_stems.get(stem, ())
            if len(indices) == len(targets) == 1:
                matched[indices[0]] = targets[0]
    return matched


def build_retargeted_slots_and_controls(
    base_plan: dict,
    dst_native_slots: list[dict],
    *,
    variant_tag: str = '',
    target_character: str | None = None,
) -> tuple[list[dict], list[dict], int, int, dict[int, int]]:
    """Map base plan's native + added slots and controls onto target slots.

    - Same-name target native slots inherit source face assignments with the target's own native MI.
    - Unused target native slots become 1-triangle placeholders (placeholder=True, tris=1).
    - Non-placeholder base native slots absent from target are preserved as extra slots using their
      original in-game MI so no authored geometry is silently dropped.
    - Added switchable slots are appended after target native slots with remapped
      visibility_source_index, target native MI where matched, and remapped control slot indices.
    """
    del target_character
    base_slots = base_plan['slots']
    base_native = int(base_plan.get('native_slots', base_plan['original_slots']))
    base_original = int(base_plan['original_slots'])
    dst_native_count = len(dst_native_slots)
    require(0 < base_native <= base_original <= len(base_slots), '源变体原槽数量无效')
    require(dst_native_count > 0, '目标变体缺少原生材质槽')
    native_matches = match_native_slots(
        [row['slot'] for row in base_slots[:base_native]],
        [row['name'] for row in dst_native_slots],
    )
    slot_remap = dict(native_matches)
    matched_base_for_dst = {j: i for i, j in native_matches.items()}

    def visibility_target(old_index):
        if old_index in native_matches:
            return native_matches[old_index]
        old_origin = base_slots[old_index].get('visibility_source_index')
        if old_origin in native_matches:
            return native_matches[old_origin]
        material = base_slots[old_index]['material'].casefold()
        candidates = {
            j for i, j in native_matches.items()
            if base_slots[i]['material'].casefold() == material
        }
        candidates.update(
            j for j, row in enumerate(dst_native_slots)
            if row['material_path'].casefold() == material
        )
        return next(iter(candidates)) if len(candidates) == 1 else None

    new_slots: list[dict] = []

    # 1) Emit all target native slots [0 .. dst_native_count - 1]
    for j, dst_row in enumerate(dst_native_slots):
        if j in matched_base_for_dst:
            src_idx = matched_base_for_dst[j]
            row = copy.deepcopy(base_slots[src_idx])
            row['slot'] = dst_row['name']
            row['material'] = dst_row['material_path']
        else:
            row = dict(
                slot=dst_row['name'],
                material=dst_row['material_path'],
                source_index=None,
                tris=1,
                placeholder=True,
            )
        new_slots.append(row)

    # 2) Preserve unmatched source geometry, keeping empty slots when they are
    # still needed by a palette or are a material origin for an added slot.
    referenced = {
        i for ctrl in base_plan.get('controls', ()) if ctrl.get('kind') == 'texture'
        for i in ctrl['slots']
    }
    added_materials = {row['material'].casefold() for row in base_slots[base_native:]}
    matched_materials = {base_slots[i]['material'].casefold() for i in native_matches}
    for row in base_slots[base_native:]:
        origin = row.get('visibility_source_index')
        if origin is not None:
            require(type(origin) is int and 0 <= origin < base_native,
                    '附加槽的源原生槽无效：' + row['slot'])
            referenced.add(origin)
    unmatched_native_extra = 0
    for i in range(base_native):
        if i in slot_remap:
            continue
        row = copy.deepcopy(base_slots[i])
        material = row['material'].casefold()
        if (row.get('placeholder') and i not in referenced and
                (material not in added_materials or material in matched_materials)):
            continue
        origin = visibility_target(i)
        if origin is None:
            row.pop('visibility_source_index', None)
        else:
            row['visibility_source_index'] = origin
        new_idx = len(new_slots)
        slot_remap[i] = new_idx
        new_slots.append(row)
        unmatched_native_extra += 1

    # 3) Append all added slots [base_native .. len(base_slots) - 1]
    material_targets = defaultdict(set)
    for i, j in slot_remap.items():
        material_targets[base_slots[i]['material'].casefold()].add(new_slots[j]['material'])
    for k in range(base_native, len(base_slots)):
        row = copy.deepcopy(base_slots[k])
        if k >= base_original and variant_tag:
            # The shared panel identifies switchable sections by their slot
            # names. A distinct target route needs distinct added slot names.
            identity = row.get('uid') or row['slot']
            suffix = hashlib.sha256(f'{variant_tag}:{identity}'.encode()).hexdigest()[:22]
            row['slot'] = 'SP_P' + suffix + 'X'
        new_idx = len(new_slots)
        slot_remap[k] = new_idx
        old_vis = row.get('visibility_source_index')
        if old_vis is not None:
            mapped_vis = visibility_target(old_vis)
            if mapped_vis is None:
                row.pop('visibility_source_index')
            else:
                row['visibility_source_index'] = mapped_vis
        material = row['material'].casefold()
        # Prefer the source native slot recorded for this added slot. Several
        # original slots may share one MI but map to different target MIs.
        if (old_vis in slot_remap and
                base_slots[old_vis]['material'].casefold() == material):
            row['material'] = new_slots[slot_remap[old_vis]]['material']
        else:
            materials = material_targets[material]
            require(len(materials) <= 1, '附加槽材质对应多个目标原槽，请指定唯一来源：' + row['slot'])
            if materials:
                row['material'] = next(iter(materials))
        new_slots.append(row)

    require(len({s['slot'].casefold() for s in new_slots}) == len(new_slots), '变体材质槽名重复')
    for idx, slot in enumerate(new_slots):
        slot['import_name'] = f'SPF_{idx:03d}X'

    # 4) Remap control slot indices
    new_controls: list[dict] = []
    for ctrl in base_plan.get('controls', ()):
        c = copy.deepcopy(ctrl)
        if 'slots' in c:
            require(c['slots'] and all(i in slot_remap for i in c['slots']),
                    '变体无法保留控件的所有槽位：' + c['key'])
            c['slots'] = [slot_remap[i] for i in c['slots']]
        if c.get('kind') == 'texture':
            materials = {new_slots[i]['material'] for i in c['slots']}
            require(len(materials) == 1, '同一配色对应多个目标材质实例，请拆分配色：' + c['key'])
            c['material'] = next(iter(materials))
        if 'choices' in c:
            for ch in c['choices']:
                if 'slots' in ch:
                    require(all(i in slot_remap for i in ch['slots']), '变体无法保留服装组槽位：' + c['key'])
                    ch['slots'] = [slot_remap[i] for i in ch['slots']]
        new_controls.append(c)

    new_native_slots = dst_native_count
    new_original_slots = dst_native_count + unmatched_native_extra + base_original - base_native
    original_materials = {s['material'] for s in new_slots[:new_original_slots]}
    require(all(s['material'] in original_materials for s in new_slots[new_original_slots:]),
            '变体新增槽缺少对应的原槽材质实例')

    return new_slots, new_controls, new_original_slots, new_native_slots, slot_remap


def extract_variant_profile(meta: dict, *, allow_empty_post: bool = False) -> dict:
    """Validate and extract target variant UE asset references from sidecar metadata.

    Mirrors ``delivery.profile`` strictness while permitting ``post == ''`` on native
    NPC/Boss meshes that legitimately have no native PostProcessAnimBlueprint.
    """
    require(
        meta.get('source') and meta.get('slot_source') and meta.get('slot_basis') != '仅导出段',
        '变体 .uemodel 旁缺少同名 SkeletalMesh 属性 JSON（.json、.props.json 或 .uasset.json）',
    )
    extra = meta.get('extra_refs') or {}
    refs = dict(
        skeleton=meta.get('skeleton') or '',
        phys=meta.get('physics') or '',
        shadow=extra.get('shadow') or '',
        rendering=extra.get('rendering') or '',
        post=meta.get('post_process') or '',
    )
    for k, val in refs.items():
        if k == 'post' and allow_empty_post and not val:
            continue
        require(bool(val), f'变体属性 JSON 缺少 {k}，不能猜测目标路径')
        valid_pkg(val)
    screens = extra.get('screens') or []
    require(
        1 <= len(screens) <= 12
        and all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in screens)
        and all(a > b for a, b in zip(screens, screens[1:])),
        '变体属性 JSON 缺少有效的 LODInfo.ScreenSize',
    )
    return dict(**refs, screens=list(screens))


def apply_retarget_to_snapshot(obj, rig, plan: dict, face_indices: np.ndarray) -> tuple[np.ndarray, dict]:
    """Fold missing bone weights and rebuild armature to match target variant skeleton.

    Called exclusively inside the disposable background Blender process (snapshot_fbx.py).
    Never modifies the user's scene .blend.
    """
    import bpy
    import numpy as np
    from mathutils import Matrix, Quaternion
    try:
        from .skin_weights import EPS
        from .v10 import read_v10
    except ImportError:
        from skin_weights import EPS
        from v10 import read_v10

    spec = plan['variant']
    require(spec.get('mode') == 'RETARGET', '仅 RETARGET 变体可调用骨架折叠适配')
    source_root = Path(spec['source_root']).resolve(strict=True)
    source_path = (source_root / spec['source']).resolve(strict=True)
    require(source_path.is_relative_to(source_root) and source_path.suffix.casefold() == '.uemodel',
            '变体源网格路径超出角色目录')
    with source_path.open('rb') as stream:
        require(hashlib.file_digest(stream, 'sha256').hexdigest() == spec['source_sha256'],
                '导出期间源网格 .uemodel 已变动')

    target_root = Path(plan['root']).resolve(strict=True)
    target_path = (target_root / plan['character_path']).resolve(strict=True)
    require(target_path.is_relative_to(target_root) and target_path.suffix.casefold() == '.uemodel',
            '目标变体路径超出角色目录')
    raw = target_path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == plan['source_sha256'], '导出期间目标变体 .uemodel 已变动')
    leaf, target = read_v10(raw, 0.01)
    require(leaf == plan['object'] and target.skeleton and target.skeleton.bones, '目标变体骨架无效')
    dst_bones = target.skeleton.bones
    dst_names = {b.name for b in dst_bones}
    native = [[b.name, dst_bones[b.parent_index].name if b.parent_index >= 0 else ''] for b in dst_bones]
    require(native == plan['native_bones'], '目标变体骨架与预检不一致')

    fold_map: dict[str, str] = dict(spec.get('fold_map') or {})
    # Preserve custom physics chain bone names (not native bones; appended after native rebuild)
    physics_chains = list(plan.get('physics_chains') or ())
    custom_bone_names: set[str] = set()
    for chain in physics_chains:
        custom_bone_names.update(chain.get('source_bones', chain.get('bones', ())))
    valid_target_groups = dst_names | custom_bone_names
    source_names = set(rig.data.bones.keys())
    require(custom_bone_names <= source_names and not (custom_bone_names & dst_names),
            '变体快照的新增物理骨缺失或与目标原骨重名')
    require(set(fold_map) == source_names - custom_bone_names - dst_names and set(fold_map.values()) <= dst_names,
            '变体源骨架与折叠映射不一致')

    # 1) Capture custom physics bones' world head/tail/roll before rebuilding native skeleton
    saved_custom_bones: dict[str, tuple[tuple[float, float, float], tuple[float, float, float], float, str]] = {}
    if custom_bone_names:
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode='EDIT')
        try:
            for chain in physics_chains:
                chain_src = chain.get('source_bones', chain.get('bones', ()))
                for idx, bname in enumerate(chain_src):
                    eb = rig.data.edit_bones.get(bname)
                    require(eb is not None, '变体快照缺少物理骨：' + bname)
                    parent_name = chain['parent'] if idx == 0 else chain_src[idx - 1]
                    saved_custom_bones[bname] = (
                        tuple(eb.head),
                        tuple(eb.tail),
                        float(eb.roll),
                        parent_name,
                    )
        finally:
            bpy.ops.object.mode_set(mode='OBJECT')
            bpy.context.view_layer.objects.active = obj

    # 2) Fold vertex group weights on obj from missing source bones onto nearest valid target ancestors
    mesh = obj.data
    # A helper group that happens to have a target-only bone name was not part
    # of the source skin. Do not give it a new influence during the rebuild.
    vg_names = {g.index: g.name for g in obj.vertex_groups if g.name in source_names}
    raw_rows: list[dict[str, float]] = []
    for v in mesh.vertices:
        row: dict[str, float] = {}
        for g in v.groups:
            if g.weight != 0.0 and g.group in vg_names:
                name = vg_names[g.group]
                row[name] = row.get(name, 0.0) + float(g.weight)
        raw_rows.append(row)

    folded_rows, fold_stats = fold_vertex_weights(raw_rows, fold_map, valid_target_groups)

    # Source face weights have already passed the paint cutoff and were repaired
    # before retargeting. Retain even small resulting weights and only normalize
    # the float rounding introduced by folding before storing them in Blender.
    used_vertices = np.empty(len(mesh.loops), dtype=np.int32)
    mesh.loops.foreach_get('vertex_index', used_vertices)
    used = set(np.unique(used_vertices).tolist())
    by_bone = defaultdict(lambda: defaultdict(list))
    for vi, row in enumerate(folded_rows):
        total = math.fsum(row.values())
        if vi in used:
            require(abs(total - 1.0) <= EPS, f'变体折叠后顶点 {vi} 的权重和无效：{total}')
        for bname, w in row.items():
            by_bone[bname][w / total].append(vi)
    obj.vertex_groups.clear()
    for bname, weights in by_bone.items():
        vg = obj.vertex_groups.new(name=bname)
        for weight, indices in weights.items():
            vg.add(indices, weight, 'REPLACE')

    # 3) Rebuild rig armature bones to match target .uemodel native skeleton (+ surviving custom chains)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for eb in list(rig.data.edit_bones):
            rig.data.edit_bones.remove(eb)
        created = {}
        for b in dst_bones:
            eb = rig.data.edit_bones.new(b.name)
            q = Quaternion((b.rotation[3], b.rotation[0], b.rotation[1], b.rotation[2]))
            require(q.magnitude > 1e-7, '目标变体骨骼旋转四元数异常：' + b.name)
            q.normalize()
            local_mat = Matrix.Translation(b.position) @ q.to_matrix().to_4x4()
            if b.parent_index >= 0:
                parent_eb = created[dst_bones[b.parent_index].name]
                eb.parent = parent_eb
                world_mat = parent_eb.matrix @ local_mat
            else:
                world_mat = local_mat
            eb.head = (0.0, 0.0, 0.0)
            eb.tail = (0.0, 0.04, 0.0)
            eb.use_connect = False
            eb.matrix = world_mat
            eb['sp_local_xyz'] = list(map(float, b.position))
            eb['sp_local_xyzw'] = list(map(float, b.rotation))
            eb['sp_rest_scale'] = list(map(float, getattr(b, 'scale', (1.0, 1.0, 1.0))))
            created[b.name] = eb
        # Re-attach surviving custom physics chains
        for chain in physics_chains:
            for bname in chain.get('source_bones', chain.get('bones', ())):
                head, tail, roll, parent_name = saved_custom_bones[bname]
                eb = rig.data.edit_bones.new(bname)
                require(parent_name in created, '目标变体缺少物理骨挂点：' + parent_name)
                eb.parent = created[parent_name]
                eb.use_connect = False
                eb.use_deform = True
                eb.head = head
                eb.tail = tail
                eb.roll = roll
                created[bname] = eb
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
        bpy.context.view_layer.objects.active = obj

    bpy.context.view_layer.update()
    expected_parents = dict(native)
    expected_parents.update((name, values[3]) for name, values in saved_custom_bones.items())
    actual_parents = {b.name: b.parent.name if b.parent else '' for b in rig.data.bones}
    require(len(actual_parents) == int(plan['bone_count']) and actual_parents == expected_parents,
            '重建目标骨架后骨名、父级或骨数与预检不符')

    # 4) Compute per-slot triangle counts on remapped face_indices
    n_slots = len(plan['slots'])
    require(len(face_indices) == len(mesh.polygons), '变体面索引数量与网格面数不一致')
    if len(face_indices):
        require(int(face_indices.min()) >= 0 and int(face_indices.max()) < n_slots, '变体槽位索引越界')
    loop_totals = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get('loop_total', loop_totals)
    tri_weights = loop_totals - 2
    triangles = np.bincount(face_indices, weights=tri_weights, minlength=n_slots).astype(int).tolist()

    report = dict(
        mode='RETARGET',
        kind=spec.get('kind', 'retarget'),
        source=spec.get('source', ''),
        source_package=spec.get('source_package', ''),
        target_package=plan['package'],
        native_faces=0,
        edited_faces=int(len(mesh.polygons)),
        triangles=triangles,
        source_bones=int(spec.get('source_bone_count', 0)),
        target_bones=len(rig.data.bones),
        rest_check=spec.get('rest_check', {}),
        weight_folding=fold_stats,
    )
    print('SP_RETARGET', report, flush=True)
    return face_indices, report
