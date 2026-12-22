# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare sibling, same-look cross-directory, and retargeted variant mesh plans.

No temporary Blender objects are created in the user's scene.
"""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import re
import struct

from . import bridge
from .delivery import is_body_plan, profile, require, resolve_source, valid_pkg
from .sidecar import sidecar_stamp
from .variant_retarget import (
    build_ancestor_fold_map,
    build_retargeted_slots_and_controls,
    check_rest_pose_compatibility,
    extract_variant_profile,
    match_native_slots,
    resolve_variant_source,
    retarget_physics_chains,
)


_STATE_SEGMENT = re.compile(r'_State[0-9]+_', re.IGNORECASE)


def _same_bone_transform(x, y):
    import numpy as np

    return (
        np.linalg.norm(np.subtract(x.position, y.position)) <= 0.00002
        and np.allclose(x.rotation, y.rotation, atol=1e-6, rtol=0)
        and np.allclose(getattr(x, 'scale', (1., 1., 1.)), getattr(y, 'scale', (1., 1., 1.)), atol=1e-6, rtol=0)
    )


def _exact_rest_match(src_bones, dst_bones) -> bool:
    if len(src_bones) != len(dst_bones):
        return False
    if [(j.name, j.parent_index) for j in src_bones] != [(j.name, j.parent_index) for j in dst_bones]:
        return False
    return all(_same_bone_transform(x, y) for x, y in zip(src_bones, dst_bones))


def _source_model(plan: dict, src_cache: dict):
    root = Path(plan['root']).resolve(strict=True)
    path = (root / plan['character_path']).resolve(strict=True)
    require(path.is_relative_to(root), '变体的源网格超出角色目录')
    key = (path, plan['source_sha256'])
    if key not in src_cache:
        leaf, ver, model, digest = bridge.read_model(path, 0.01)
        require(leaf == path.stem == plan['object'] and model.lods and model.skeleton and model.skeleton.bones,
                '变体的源网格或骨架无效：' + path.name)
        require(digest == plan['source_sha256'], '变体的源网格已变化，请重新导入核对')
        bridge.validate(model.lods[0], model.skeleton)
        require(len(model.skeleton.bones) == plan.get('native_count', plan['bone_count']),
                '变体的源网格骨数与导出检查不符')
        src_cache[key] = (ver, model)
    return src_cache[key]


def _load_target_meta(other: Path, layout: dict, dst, digest: str):
    stamp = sidecar_stamp(other)
    candidate = bridge.read_sidecar(other, 0, layout['package'], include_record=True)
    require(not stamp or candidate['source'], '；'.join(candidate['warnings']))
    require(stamp == sidecar_stamp(other), '变体属性 JSON 正在变化，请待导出完成后重试')
    meta = dict(candidate, layout=layout, name=other.stem, sha256=digest)
    lod = dst.lods[0]
    bridge.apply_known_profile(meta, dst, digest, lod, 0)
    meta['package'] = meta.get('package') or layout['package']
    meta['slot_source'] = meta.get('slots', [])
    slots, _, basis = bridge.map_slots(lod, meta, [], strict=True)
    meta.update(slots=slots, slot_basis=basis)
    return candidate, meta, slots


def _same_look_candidates(plan: dict, state_stems: set[Path]) -> list[Path]:
    """Collect candidate .uemodel paths in the same Hero root and matching Boss/ sibling."""
    found: list[Path] = []
    seen: set[Path] = set()
    src_path = (Path(plan['root']) / plan['character_path']).resolve()
    part = src_path.stem.rsplit('_', 1)[-1].casefold()

    def _add(p: Path, root: Path):
        try:
            rp = p.resolve(strict=True)
        except (ValueError, OSError, RuntimeError):
            return
        if (not rp.is_relative_to(root) or rp.parent == src_path.parent or
                rp == src_path or rp in state_stems or rp in seen or not rp.is_file()):
            return
        if (_STATE_SEGMENT.search(rp.stem) or not is_body_plan(dict(object=rp.stem)) or
                rp.stem.rsplit('_', 1)[-1].casefold() != part):
            return
        seen.add(rp)
        found.append(rp)

    root = Path(plan['root']).resolve()
    if root.is_dir():
        for x in sorted(root.rglob('*.uemodel')):
            if 'meshes' in (part.casefold() for part in x.relative_to(root).parts[:-1]):
                _add(x, root)

    content = Path(plan['content']).resolve()
    boss_root = content / 'ArtRes' / 'CharRes' / 'Boss'
    char_prefix = str(plan.get('character') or '').casefold()
    if char_prefix and boss_root.is_dir():
        boss_root = boss_root.resolve()
        for folder in sorted(boss_root.iterdir()):
            if not folder.is_dir() or not folder.name.casefold().startswith(char_prefix):
                continue
            folder_root = folder.resolve()
            if not folder_root.is_relative_to(boss_root):
                continue
            for x in sorted(folder.rglob('*.uemodel')):
                if 'meshes' in (part.casefold() for part in x.relative_to(folder).parts[:-1]):
                    _add(x, folder_root)
    return found


def _same_look_geometry(src_lod, dst_lod) -> bool:
    """Conservatively require the same positions, triangle stream, UVs and color layer."""
    import numpy as np

    def close(a, b):
        return a.shape == b.shape and np.allclose(a, b, atol=1e-6, rtol=0)

    return (
        not src_lod.morphs and not dst_lod.morphs
        and close(src_lod.vertices, dst_lod.vertices)
        and np.array_equal(src_lod.indices, dst_lod.indices)
        and len(src_lod.uvs) == len(dst_lod.uvs)
        and all(close(a, b) for a, b in zip(src_lod.uvs, dst_lod.uvs))
        and len(src_lod.colors) == len(dst_lod.colors) == 1
        and np.array_equal(src_lod.colors[0].data, dst_lod.colors[0].data)
    )


def _same_look_sections(src_slots: list[dict], dst_slots: list[dict]) -> bool:
    if len(src_slots) != len(dst_slots):
        return False
    matches = match_native_slots([s['name'] for s in src_slots], [s['name'] for s in dst_slots])
    return len(matches) == len(src_slots) and all(
        sorted((start, count) for _, start, count in src_slots[i]['sections']) ==
        sorted((start, count) for _, start, count in dst_slots[j]['sections'])
        for i, j in matches.items()
    )


def _build_retarget_plan(
    base_plan: dict,
    layout: dict,
    leaf: str,
    digest: str,
    meta: dict,
    refs: dict,
    dst,
    dst_slots: list[dict],
    *,
    kind: str,
    fold_map: dict[str, str],
    rest_report: dict,
) -> dict:
    dst_bones = dst.skeleton.bones
    dst_bone_names = {b.name for b in dst_bones}
    variant_tag = hashlib.sha256(layout['package'].encode()).hexdigest()[:8]
    for row in dst_slots:
        valid_pkg(row['material_path'])

    new_slots, new_controls, new_orig, new_native, slot_remap = (
        build_retargeted_slots_and_controls(
            base_plan,
            dst_slots,
            variant_tag=variant_tag,
            target_character=layout['character'],
        )
    )
    chains, chain_notices = retarget_physics_chains(
        base_plan.get('physics_chains', ()), dst_bone_names, fold_map
    )
    base_native = int(base_plan.get('native_slots', base_plan['original_slots']))
    for i, j in slot_remap.items():
        if (i < base_native and j >= new_native and not new_slots[j].get('placeholder') and
                new_slots[j].get('visibility_source_index') is None):
            chain_notices.append(f"目标变体缺少槽 {new_slots[j]['slot']} 对应的原生显隐来源，请核对游戏内显隐")
    native_bones = [
        [b.name, dst_bones[b.parent_index].name if b.parent_index >= 0 else '']
        for b in dst_bones
    ]
    target_bone_count = len(dst_bones) + sum(len(c['bones']) for c in chains)

    q = copy.deepcopy(base_plan)
    q.update(
        root=layout['root'],
        content=layout['content'],
        character_path=layout['character_path'],
        character=layout['character'],
        package=layout['package'],
        **refs,
        object=leaf,
        source_sha256=digest,
        bone_count=target_bone_count,
        native_count=len(dst_bones),
        native_bones=native_bones,
        physics_chains=chains,
        slots=new_slots,
        original_slots=new_orig,
        native_slots=new_native,
        controls=new_controls,
        textures=[],
        skipped=[],
        notices=list(chain_notices),
        sidecar_source=meta['source'],
        sidecar_sha256=meta['sidecar_sha256'],
        namespace='/Game/SPForge/' + layout['character'] + '/M' + hashlib.sha256(layout['package'].encode()).hexdigest()[:12],
        variant=dict(
            mode='RETARGET',
            kind=kind,
            source=base_plan['character_path'],
            source_root=base_plan['root'],
            source_package=base_plan['package'],
            source_sha256=base_plan['source_sha256'],
            source_bone_count=int(base_plan['bone_count']),
            fold_map=fold_map,
            slot_remap={str(k): v for k, v in slot_remap.items()},
            rest_check=rest_report,
        ),
    )
    if kind == 'same_look':
        q['notices'].append(
            f"同款造型自动变体（{layout.get('category', 'Hero')}/{leaf} · {len(dst_bones)} 骨 · 复用主面板与存档）"
        )
    else:
        q['notices'].append(
            f"指定异骨架折叠变体（{layout.get('category', 'NPC')}/{leaf} · "
            f"{base_plan.get('native_count', base_plan['bone_count'])}→{len(dst_bones)} 骨 · "
            f"折叠 {len(fold_map)} 根子骨 · 核心静置误差 {rest_report['max_angle_deg']:.2f}°/{rest_report['max_pos_mm']:.2f}mm）"
        )
    return q


def _expand_state_siblings(p: dict, obj, mode: str, manual: set[str], plans: list[dict], targets: list, src_cache: dict):
    """Preserve exact existing same-directory _State[0-9]+_ sibling expansion."""
    path = Path(p['root']) / p['character_path']
    if _STATE_SEGMENT.search(path.stem) or 'variant' in p:
        return set()
    siblings = []
    for x in sorted(path.parent.glob('*.uemodel')):
        plain, n = _STATE_SEGMENT.subn('_', x.stem)
        if n == 1 and plain == path.stem:
            siblings.append(x)
    handled = {x.resolve() for x in siblings}
    for other in siblings:
        layout = resolve_source(other)
        if layout['package'].casefold() in manual:
            continue
        require(layout['root'] == p['root'], '变体文件超出已选择的角色文件夹')
        src_ver, src = _source_model(p, src_cache)
        require(mode != 'AUTO' or src_ver == 10, '自动映射 State 变体需要 UEFormat v10 源网格')
        leaf, ver, dst, digest = bridge.read_model(other, 0.01)
        require(ver == 10 and leaf == other.stem and dst.lods and dst.skeleton,
                '自动添加变体需要同名的 UEFormat v10 网格')
        a = src.skeleton.bones
        b = dst.skeleton.bones
        lod = dst.lods[0]
        bridge.validate(lod, dst.skeleton)
        require(
            len(a) == len(b) == p.get('native_count', p['bone_count'])
            and [(j.name, j.parent_index) for j in a] == [(j.name, j.parent_index) for j in b],
            '变体骨架名或父级不兼容，请分别制作',
        )
        for x, y in zip(a, b):
            require(
                _same_bone_transform(x, y),
                '变体静置姿势差异过大 ' + x.name,
            )
        candidate, meta, slots = _load_target_meta(other, layout, dst, digest)
        require(
            meta['package'] == layout['package']
            and len(slots) == len(lod.materials) == p['original_slots']
            and all(
                x['name'] == y['slot']
                and x['material_path'] == y['material']
                and len(x['sections']) == 1
                and x['sections'][0][0] == i
                for i, (x, y) in enumerate(zip(slots, p['slots']))
            ),
            '变体原始槽或材质绑定不匹配',
        )
        refs = profile(meta, candidate=candidate)
        require(all((key in refs) == (key in p) for key in ('hair_profile', 'accessory_profile')),
                '变体与当前网格的渲染属性结构不同，请分别核对')
        require(
            refs['skeleton'] == p['skeleton']
            and refs['post'] == p['post']
            and len(refs['screens']) == len(p['screens']),
            '变体骨架、后处理动画或 LOD 配置不匹配',
        )
        require(
            len(lod.uvs) == p['uv_count']
            and len(lod.colors) == 1
            and not lod.morphs
            and not src.lods[0].morphs,
            '变体 UV、顶点色或形态键不兼容',
        )
        q = copy.deepcopy(p)
        q.update(
            **layout,
            **refs,
            object=leaf,
            source_sha256=digest,
            textures=[],
            skipped=[],
            notices=[],
            sidecar_source=meta['source'],
            sidecar_sha256=meta['sidecar_sha256'],
            namespace='/Game/SPForge/' + p['character'] + '/M' + hashlib.sha256(layout['package'].encode()).hexdigest()[:12],
            variant=dict(mode=mode, source=p['character_path'], source_sha256=p['source_sha256']),
        )
        plans.append(q)
        targets.append(obj)
        manual.add(q['package'].casefold())
    return handled


def _expand_same_look_variants(p: dict, obj, state_handled: set[Path], manual: set[str], plans: list[dict], targets: list, src_cache: dict):
    """Auto-discover same-look variants under the Hero root or matching Boss/ sibling.

    Require identical mesh geometry, native parts and section bindings before
    accepting the target skeleton and its original material instances.
    """
    path = Path(p['root']) / p['character_path']
    candidates = _same_look_candidates(p, state_handled)
    if not candidates:
        return
    ver, src = _source_model(p, src_cache)
    if ver != 10:
        return
    src_lod = src.lods[0]
    if src_lod.morphs:
        return
    base_native = int(p.get('native_slots', p['original_slots']))
    _, source_meta, src_slots = _load_target_meta(path, resolve_source(path), src, p['source_sha256'])
    require(source_meta['package'] == p['package'] and len(src_slots) == base_native and
            all(x['name'] == y['slot'] and x['material_path'] == y['material']
                for x, y in zip(src_slots, p['slots'][:base_native])),
            '同款变体的源网格原生槽已变化，请重新检查')
    require(source_meta['sidecar_sha256'] == p.get('sidecar_sha256', ''),
            '同款变体的源网格属性 JSON 已变化，请重新检查')

    for other in candidates:
        try:
            layout = resolve_variant_source(other)
        except (OSError, ValueError):
            continue
        if layout['package'].casefold() in manual:
            continue
        try:
            leaf, ver, dst, digest = bridge.read_model(other, 0.01)
        except (ValueError, OSError, RuntimeError, ImportError, IndexError, struct.error):
            continue
        matched_geometry = False
        try:
            if ver != 10 or leaf != other.stem or not dst.lods or not dst.skeleton:
                continue
            dst_lod = dst.lods[0]
            if not _same_look_geometry(src_lod, dst_lod):
                continue
            if not _exact_rest_match(src.skeleton.bones, dst.skeleton.bones):
                continue
            bridge.validate(dst_lod, dst.skeleton)
            matched_geometry = True
            _, meta, dst_slots = _load_target_meta(other, layout, dst, digest)
            if meta['package'] != layout['package'] or not _same_look_sections(src_slots, dst_slots):
                continue
            refs = extract_variant_profile(meta, allow_empty_post=True)
            if not is_body_plan(dict(**layout, **refs, object=leaf)):
                continue
            if len(refs['screens']) != len(p['screens']):
                continue
            rest_report = check_rest_pose_compatibility(src.skeleton.bones, dst.skeleton.bones)
            q = _build_retarget_plan(
                p, layout, leaf, digest, meta, refs, dst, dst_slots,
                kind='same_look', fold_map={}, rest_report=rest_report,
            )
        except (ValueError, OSError) as exc:
            # Unrelated or invalid candidates must not block the primary mesh.
            if matched_geometry:
                p.setdefault('notices', []).append(f'同款候选 {layout["package"]} 已跳过：{exc}')
            continue
        plans.append(q)
        targets.append(obj)
        manual.add(q['package'].casefold())


def _expand_extra_variants(primary: tuple[dict, object], extra_variants, manual: set[str], plans: list[dict], targets: list, src_cache: dict):
    """Retarget explicitly requested cross-skeleton / cross-slot .uemodel variants."""
    p, obj = primary
    _, src = _source_model(p, src_cache)
    require(not src.lods[0].morphs, '源网格含原生形态键，暂不支持异骨架自动折叠')

    for raw_other in extra_variants:
        other = Path(raw_other).resolve()
        require(other.is_file(), f'找不到额外目标变体 .uemodel：{other}')
        layout = resolve_variant_source(other)
        if layout['package'].casefold() in manual:
            continue
        leaf, ver, dst, digest = bridge.read_model(other, 0.01)
        require(ver == 10 and leaf == other.stem and dst.lods and dst.skeleton,
                '额外目标变体需要同名的 UEFormat v10 网格：' + other.name)
        dst_lod = dst.lods[0]
        bridge.validate(dst_lod, dst.skeleton)
        require(
            len(dst_lod.uvs) == p['uv_count'] and len(dst_lod.colors) == 1 and not dst_lod.morphs,
            f'额外变体 {leaf} 的 UV 层数、顶点色或原生形态键与源网格不兼容',
        )
        rest_report = check_rest_pose_compatibility(src.skeleton.bones, dst.skeleton.bones)
        fold_map = build_ancestor_fold_map(src.skeleton.bones, dst.skeleton.bones)
        _, meta, dst_slots = _load_target_meta(other, layout, dst, digest)
        require(meta['package'] == layout['package'], f'额外变体 {leaf} 的属性 JSON 包名与路径不符')
        refs = extract_variant_profile(meta, allow_empty_post=True)
        q = _build_retarget_plan(
            p, layout, leaf, digest, meta, refs, dst, dst_slots,
            kind='extra_retarget', fold_map=fold_map, rest_report=rest_report,
        )
        plans.append(q)
        targets.append(obj)
        manual.add(q['package'].casefold())


def expand_variants(plans, targets, mode, *, extra_variants=(), search_cross_directory=False):
    """Expand State siblings and, on request, retarget other meshes from one Body."""
    if mode == 'OFF':
        return
    manual = {p['package'].casefold() for p in plans}
    base_pairs = list(zip(plans, targets))
    src_cache = {}
    require(len(plans) == len(targets), '变体网格与导出对象数量不一致')
    primary = None
    if extra_variants or search_cross_directory:
        candidates = [
            (p, obj) for p, obj in base_pairs
            if is_body_plan(p) and 'variant' not in p and
            not _STATE_SEGMENT.search(Path(p['character_path']).stem)
        ]
        require(len(candidates) <= 1, '跨目录变体只能选择一个主 Body 网格，请取消其他身体部件：' +
                '、'.join(p['character_path'] for p, _ in candidates))
        if candidates:
            primary = candidates[0]
        if extra_variants:
            require(primary is not None, '找不到可用于跨目录变体的主 Body 网格，请同时选中原生身体网格')
            # Explicit targets take precedence over the automatic search, even
            # when their file also happens to qualify as a State or same-look variant.
            _expand_extra_variants(primary, extra_variants, manual, plans, targets, src_cache)

    primary_states = set()
    for p, obj in base_pairs:
        state_handled = _expand_state_siblings(p, obj, mode, manual, plans, targets, src_cache)
        if primary is not None and p is primary[0]:
            primary_states = state_handled
    if search_cross_directory and primary is not None:
        _expand_same_look_variants(*primary, primary_states, manual, plans, targets, src_cache)
