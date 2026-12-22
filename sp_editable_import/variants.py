# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare sibling, same-look cross-directory, and retargeted variant mesh plans.

No temporary Blender objects are created in the user's scene.
"""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path
import re

import numpy as np

from . import bridge
from .delivery import profile, require, resolve_source
from .sidecar import sidecar_stamp
from .variant_retarget import (
    build_ancestor_fold_map,
    build_retargeted_slots_and_controls,
    check_rest_pose_compatibility,
    extract_variant_profile,
    resolve_variant_source,
    retarget_physics_chains,
)


def _exact_rest_match(src_bones, dst_bones) -> bool:
    if len(src_bones) != len(dst_bones):
        return False
    if [(j.name, j.parent_index) for j in src_bones] != [(j.name, j.parent_index) for j in dst_bones]:
        return False
    for x, y in zip(src_bones, dst_bones):
        if (
            np.linalg.norm(np.subtract(x.position, y.position)) > 0.00002
            or not np.allclose(x.rotation, y.rotation, atol=1e-6, rtol=0)
            or not np.allclose(x.scale, y.scale, atol=1e-6, rtol=0)
        ):
            return False
    return True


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
    slots, _, basis = bridge.map_slots(lod, meta, [])
    meta.update(slots=slots, slot_basis=basis)
    return candidate, meta, slots


def _same_look_candidates(plan: dict, state_stems: set[Path]) -> list[Path]:
    """Collect candidate .uemodel paths in the same Hero root and matching Boss/ sibling."""
    found: list[Path] = []
    seen: set[Path] = set()
    src_path = (Path(plan['root']) / plan['character_path']).resolve()

    def _add(p: Path):
        rp = p.resolve()
        if rp == src_path or rp in state_stems or rp in seen or not rp.is_file():
            return
        if re.search(r'_State[0-9]+_', rp.stem):
            return
        seen.add(rp)
        found.append(rp)

    root = Path(plan['root'])
    if root.is_dir():
        for x in sorted(root.rglob('*.uemodel')):
            if 'meshes' in (part.casefold() for part in x.relative_to(root).parts[:-1]):
                _add(x)

    content = Path(plan.get('content') or '')
    boss_root = content / 'ArtRes' / 'CharRes' / 'Boss'
    char_prefix = str(plan.get('character') or '').casefold()
    if char_prefix and boss_root.is_dir():
        for folder in sorted(boss_root.iterdir()):
            if not folder.is_dir() or not folder.name.casefold().startswith(char_prefix):
                continue
            for x in sorted(folder.rglob('*.uemodel')):
                if 'meshes' in (part.casefold() for part in x.relative_to(folder).parts[:-1]):
                    _add(x)
    return found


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
            f"异骨架自动折叠变体（{layout.get('category', 'NPC')}/{leaf} · "
            f"{base_plan.get('native_count', base_plan['bone_count'])}→{len(dst_bones)} 骨 · "
            f"折叠 {len(fold_map)} 根子骨 · 核心静置误差 {rest_report['max_angle_deg']:.2f}°/{rest_report['max_pos_mm']:.2f}mm）"
        )
    return q


def _expand_state_siblings(p: dict, obj, mode: str, manual: set[str], plans: list[dict], targets: list, src_cache: dict):
    """Preserve exact existing same-directory _State[0-9]+_ sibling expansion."""
    path = Path(p['root']) / p['character_path']
    if re.search(r'_State[0-9]+_', path.stem):
        return set()
    siblings = []
    for x in sorted(path.parent.glob('*.uemodel')):
        plain, n = re.subn(r'_State[0-9]+_', '_', x.stem)
        if n == 1 and plain == path.stem:
            siblings.append(x)
    handled = {x.resolve() for x in siblings}
    for other in siblings:
        layout = resolve_source(other)
        if layout['package'] in manual:
            continue
        require(layout['root'] == p['root'], '变体文件超出已选择的角色文件夹')
        if path not in src_cache:
            src_cache[path] = bridge.read_model(path, 0.01)[2]
        src = src_cache[path]
        leaf, ver, dst, digest = bridge.read_model(other, 0.01)
        require(ver == 10 and leaf == other.stem and dst.lods, '自动添加变体需要同名的 UEFormat v10 网格')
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
                np.linalg.norm(np.subtract(x.position, y.position)) <= 0.00002
                and np.allclose(x.rotation, y.rotation, atol=1e-6, rtol=0)
                and np.allclose(x.scale, y.scale, atol=1e-6, rtol=0),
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
        require(('hair_profile' in refs) == ('hair_profile' in p), '变体与当前网格的头发属性结构不同，请分别核对')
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
        manual.add(q['package'])
    return handled


def _expand_same_look_variants(p: dict, obj, state_handled: set[Path], manual: set[str], plans: list[dict], targets: list, src_cache: dict):
    """Auto-discover same-look variants under the Hero root or matching Boss/ sibling.

    Strict hard gates prevent false positives on different outfits: exact bone
    count/names/parents/rest pose + exact LOD0 vertex & triangle count + matching slots.
    """
    if p.get('hair_profile') or p.get('variant'):
        return
    path = Path(p['root']) / p['character_path']
    if re.search(r'_State[0-9]+_', path.stem):
        return
    candidates = _same_look_candidates(p, state_handled)
    if not candidates:
        return
    if path not in src_cache:
        src_cache[path] = bridge.read_model(path, 0.01)[2]
    src = src_cache[path]
    src_lod = src.lods[0]
    if src_lod.morphs:
        return
    base_native = int(p.get('native_slots', p['original_slots']))

    for other in candidates:
        try:
            layout = resolve_variant_source(other)
        except ValueError:
            continue
        if layout['package'] in manual:
            continue
        try:
            leaf, ver, dst, digest = bridge.read_model(other, 0.01)
            if ver != 10 or leaf != other.stem or not dst.lods:
                continue
            dst_lod = dst.lods[0]
            if (
                len(dst_lod.vertices) != len(src_lod.vertices)
                or len(dst_lod.indices) != len(src_lod.indices)
                or len(dst_lod.uvs) != p['uv_count']
                or len(dst_lod.colors) != 1
                or dst_lod.morphs
            ):
                continue
            if not _exact_rest_match(src.skeleton.bones, dst.skeleton.bones):
                continue
            bridge.validate(dst_lod, dst.skeleton)
            _, meta, dst_slots = _load_target_meta(other, layout, dst, digest)
            if meta['package'] != layout['package'] or len(dst_slots) != base_native:
                continue
            refs = extract_variant_profile(meta, allow_empty_post=True)
            if len(refs['screens']) != len(p['screens']):
                continue
            rest_report = check_rest_pose_compatibility(src.skeleton.bones, dst.skeleton.bones)
        except ValueError as exc:
            # Auto-discovery must never block the primary mesh if an unrelated or sidecar-less
            # sibling .uemodel sits in the folder; record a notice only when geometry matched.
            if '属性 JSON' in str(exc):
                p.setdefault('notices', []).append(f'发现同款候选 {other.stem}，但缺少有效属性 JSON 已跳过：{exc}')
            continue
        q = _build_retarget_plan(
            p, layout, leaf, digest, meta, refs, dst, dst_slots,
            kind='same_look', fold_map={}, rest_report=rest_report,
        )
        plans.append(q)
        targets.append(obj)
        manual.add(q['package'])


def _expand_extra_variants(base_pairs: list[tuple[dict, object]], extra_variants, manual: set[str], plans: list[dict], targets: list, src_cache: dict):
    """Retarget explicitly requested cross-skeleton / cross-slot .uemodel variants."""
    if not extra_variants:
        return
    primary = next(
        ((p, o) for p, o in base_pairs if not p.get('hair_profile') and not p.get('variant')),
        None,
    )
    require(primary is not None, '找不到可用于异骨架折叠的主身体网格计划')
    p, obj = primary
    src_path = Path(p['root']) / p['character_path']
    if src_path not in src_cache:
        src_cache[src_path] = bridge.read_model(src_path, 0.01)[2]
    src = src_cache[src_path]
    require(not src.lods[0].morphs, '源网格含原生形态键，暂不支持异骨架自动折叠')

    for raw_other in extra_variants:
        other = Path(raw_other).resolve()
        require(other.is_file(), f'找不到额外目标变体 .uemodel：{other}')
        layout = resolve_variant_source(other)
        if layout['package'] in manual:
            continue
        leaf, ver, dst, digest = bridge.read_model(other, 0.01)
        require(ver == 10 and leaf == other.stem and dst.lods, '额外目标变体需要同名的 UEFormat v10 网格：' + other.name)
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
        manual.add(q['package'])


def expand_variants(plans, targets, mode, *, extra_variants=()):
    """Expand State siblings, same-look cross-directory variants, and explicit extra variants."""
    manual = {p['package'] for p in plans}
    base_pairs = list(zip(plans, targets))
    src_cache = {}
    if mode != 'OFF':
        for p, obj in base_pairs:
            state_handled = _expand_state_siblings(p, obj, mode, manual, plans, targets, src_cache)
            _expand_same_look_variants(p, obj, state_handled, manual, plans, targets, src_cache)
    if extra_variants:
        _expand_extra_variants(base_pairs, extra_variants, manual, plans, targets, src_cache)
