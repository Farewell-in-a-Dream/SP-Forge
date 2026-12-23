# SPDX-License-Identifier: GPL-3.0-or-later
"""Standalone bone-driven shape key authoring, validation, and snapshot prep."""
from __future__ import annotations

import hashlib
import math
from collections import defaultdict

import numpy as np

try:
    from .delivery import require
except ImportError:
    from delivery import require

MODES = ('BAKE', 'MANUAL', 'FOLLOW', 'ANIMATED')
GROUP_MODES = ('SYNC', 'SEQUENCE')
DELTA_EPS = 1.0e-7


def identifier(obj_name: str, key_name: str) -> str:
    """Return a deterministic ASCII morph identifier for UE / FBX naming."""
    digest = hashlib.sha256((obj_name + '\0' + key_name).encode('utf-8')).hexdigest()[:16]
    return 'SPMK_' + digest


def _coords(key) -> np.ndarray:
    arr = np.empty((len(key.data), 3), dtype=np.float32)
    key.data.foreach_get('co', arr.ravel())
    return arr


def _key_delta(obj, key) -> np.ndarray:
    rel = key.relative_key or obj.data.shape_keys.reference_key
    delta = _coords(key) - _coords(rel)
    if key.vertex_group:
        vg = obj.vertex_groups.get(key.vertex_group)
        if vg is not None:
            mask = np.zeros(len(delta), dtype=np.float32)
            for v in obj.data.vertices:
                for g in v.groups:
                    if g.group == vg.index:
                        mask[v.index] = g.weight
                        break
            delta *= mask[:, None]
    return delta


def sync_object_morphs(obj) -> int:
    """Synchronize obj.sp_morphs with relative non-Basis shape keys on obj."""
    if not obj or obj.type != 'MESH' or not obj.data:
        return 0
    items = obj.sp_morphs
    keys = obj.data.shape_keys
    if not keys or not keys.use_relative:
        removed = len(items)
        items.clear()
        obj.sp_morph_index = 0
        return removed

    ref = keys.reference_key
    live_names = [kb.name for kb in keys.key_blocks if kb != ref]
    live_set = set(live_names)

    for idx in range(len(items) - 1, -1, -1):
        if items[idx].key_name not in live_set:
            items.remove(idx)

    existing = {item.key_name for item in items}
    for name in live_names:
        if name not in existing:
            row = items.add()
            row.key_name = name
            row.mode = 'BAKE'
            row.label = ''

    # Keep collection ordered identically to Blender's key_blocks list.
    for target_idx, name in enumerate(live_names):
        cur_idx = next(i for i, item in enumerate(items) if item.key_name == name)
        if cur_idx != target_idx:
            items.move(cur_idx, target_idx)

    if len(items) == 0:
        obj.sp_morph_index = 0
    elif obj.sp_morph_index >= len(items):
        obj.sp_morph_index = len(items) - 1
    return len(items)


def _find_slot_indices(slot_ref: str, slots: list[dict], slot_materials: dict[int, str] | None = None) -> list[int]:
    needle = slot_ref.strip()
    if not needle:
        return []
    folded = needle.casefold()
    exact = []
    fuzzy = []
    for idx, s in enumerate(slots):
        names = [str(s.get('slot') or ''), str(s.get('title') or '')]
        if slot_materials and idx in slot_materials:
            names.append(slot_materials[idx])
        if any(n == needle for n in names if n):
            exact.append(idx)
        elif any(n.casefold() == folded for n in names if n):
            fuzzy.append(idx)
    return exact or fuzzy


def _slot_visibility_tests(slot_indices: list[int], controls: list[dict], label: str) -> list[dict]:
    """Derive SP-Forge native control tests matching R.Visibility for a slot."""
    tests: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for s_idx in slot_indices:
        for ctrl in controls:
            if ctrl.get('kind') == 'texture':
                continue
            choices = ctrl.get('choices')
            if choices:
                matched_choices = [ci for ci, ch in enumerate(choices) if s_idx in ch.get('slots', ())]
                if not matched_choices:
                    continue
                require(len(matched_choices) == 1, f'形态键 {label} 跟随的槽位在服装组 {ctrl["key"]} 中出现多次')
                pair = (ctrl['key'], matched_choices[0])
                if pair not in seen:
                    seen.add(pair)
                    tests.append({'control_key': ctrl['key'], 'choice': matched_choices[0]})
            elif s_idx in ctrl.get('slots', ()):
                pair = (ctrl['key'], -1)
                if pair not in seen:
                    seen.add(pair)
                    tests.append({'control_key': ctrl['key'], 'choice': -1})
    return tests


def _find_control(control_ref: str, controls: list[dict]) -> dict | None:
    needle = control_ref.strip()
    if not needle:
        return None
    folded = needle.casefold()
    non_tex = [c for c in controls if c.get('kind') != 'texture']
    for c in non_tex:
        if str(c.get('key', '')).casefold() == folded:
            return c
    matches = [c for c in non_tex if str(c.get('label', '')).strip().casefold() == folded]
    if len(matches) == 1:
        return matches[0]
    require(len(matches) <= 1, f'控件名称「{needle}」存在多个重名开关，请改用快捷键指定')
    return None


def resolve_predicate(
    slot_ref: str,
    control_ref: str,
    choice: int,
    slot_scopes: list[tuple[list[dict], list[dict], dict[int, str] | None]],
    *,
    label: str,
    required: bool = False,
) -> list[dict]:
    """Resolve optional slot / control references into native SP-Forge control tests.

    Each returned item is {'control_key': <key>, 'choice': <int>} where choice == -1
    denotes a boolean toggle (visible when !bSPHidden) and choice >= 0 denotes an
    outfit choice index (visible when SPOutfit == choice).
    """
    tests: list[dict] = []
    seen: set[tuple[str, int]] = set()
    slot_ref = (slot_ref or '').strip()
    control_ref = (control_ref or '').strip()

    if slot_ref:
        matched_tests = None
        for slots, controls, slot_mats in slot_scopes:
            indices = _find_slot_indices(slot_ref, slots, slot_mats)
            if not indices:
                continue
            found = _slot_visibility_tests(indices, controls, label)
            if found:
                matched_tests = found
                break
        require(matched_tests, f'形态键「{label}」指定的材质槽「{slot_ref}」未连接任何开关或服装组')
        for item in matched_tests:
            pair = (item['control_key'], item['choice'])
            if pair not in seen:
                seen.add(pair)
                tests.append(item)

    if control_ref:
        ctrl = None
        for _, controls, _ in slot_scopes:
            ctrl = _find_control(control_ref, controls)
            if ctrl is not None:
                break
        require(ctrl is not None, f'形态键「{label}」找不到对应的开关控件「{control_ref}」')
        choices = ctrl.get('choices')
        if choices:
            idx = 0 if choice < 0 else int(choice)
            require(0 <= idx < len(choices), f'形态键「{label}」的档位 {idx} 超出控件「{ctrl["key"]}」范围（0..{len(choices) - 1}）')
            pair = (ctrl['key'], idx)
        else:
            require(choice in (-1, 0), f'形态键「{label}」引用的「{ctrl["key"]}」是普通开关，请将档位设为 -1 或 0')
            pair = (ctrl['key'], -1)
        if pair not in seen:
            seen.add(pair)
            tests.append({'control_key': pair[0], 'choice': pair[1]})

    if required:
        require(bool(tests), f'联动形态键「{label}」请指定跟随材质槽或跟随控件热键')
    return tests


def collect_object_morph_specs(obj) -> tuple[list[dict], set[str]]:
    """Inspect obj.sp_morphs and obj.data.shape_keys without resolving batch controls yet.

    Returns (configured_specs, explicit_key_names).
    Keys not in explicit_key_names may inherit FOLLOW/group rules from sibling objects
    in the same batch when their shape key names match (1 -> N split-mesh sync).
    """
    keys = obj.data.shape_keys if obj and obj.type == 'MESH' and obj.data else None
    raw_items = list(getattr(obj, 'sp_morphs', ()))
    active_items = [row for row in raw_items if getattr(row, 'mode', 'BAKE') != 'BAKE']
    explicit_names = {row.key_name for row in raw_items if getattr(row, 'key_name', '')}

    if not active_items:
        return [], explicit_names

    require(keys is not None and keys.use_relative, obj.name + ' 配置了动态形态键，但网格缺少相对形态键')
    ref = keys.reference_key
    specs: list[dict] = []
    seen_keys: set[str] = set()
    for row in active_items:
        kname = row.key_name.strip()
        require(bool(kname) and kname not in seen_keys, f'{obj.name} 形态键名称无效或重复：{kname}')
        seen_keys.add(kname)
        kb = keys.key_blocks.get(kname)
        require(kb is not None and kb != ref, f'{obj.name} 缺少已配置的形态键：{kname}')
        require(not kb.mute, f'{obj.name} 已配置的形态键被静音：{kname}')
        mode = row.mode
        require(mode in ('MANUAL', 'FOLLOW', 'ANIMATED'), f'{obj.name} 不支持的形态模式：{mode}')
        delta = _key_delta(obj, kb)
        require(np.isfinite(delta).all(), f'{obj.name} 形态键含非法坐标值：{kname}')
        delta_count = int(np.count_nonzero(np.max(np.abs(delta), axis=1) > DELTA_EPS))
        require(delta_count > 0, f'{obj.name} 形态键没有有效顶点位移：{kname}')
        specs.append(dict(
            source_object=obj.name,
            source_key=kname,
            mode=mode,
            label=(row.label.strip() or row.group.strip() or kname),
            default=float(row.default_value),
            group=row.group.strip(),
            group_mode=row.group_mode if row.group.strip() else '',
            order=int(row.order),
            speed=float(row.speed),
            playing=bool(row.playing) if mode == 'ANIMATED' else False,
            follow_slot=row.follow_slot.strip(),
            follow_control=row.follow_control.strip(),
            follow_choice=int(row.follow_choice),
            invert=bool(row.invert) if mode == 'FOLLOW' else False,
            condition_slot=row.condition_slot.strip(),
            condition_control=row.condition_control.strip(),
            condition_choice=int(row.condition_choice),
            condition_invert=bool(row.condition_invert),
            vertex_count=len(kb.data),
            delta_count=delta_count,
        ))
    return specs, explicit_names


def _slot_material_names(obj, slots: list[dict]) -> dict[int, str]:
    out: dict[int, str] = {}
    mats = obj.material_slots if obj and obj.type == 'MESH' else ()
    for idx, s in enumerate(slots):
        src_idx = s.get('source_index')
        if src_idx is not None and 0 <= src_idx < len(mats) and mats[src_idx].material:
            out[idx] = mats[src_idx].material.name
    return out


def compile_specs(
    specs_by_plan: list[list[dict]],
    plans: list[dict],
    slot_materials_by_plan: list[dict[int, str]] | None = None,
) -> list[list[dict]]:
    """Compile and validate raw morph specs across one or more plans (pure Python)."""
    if slot_materials_by_plan is None:
        slot_materials_by_plan = [{} for _ in plans]

    all_scopes = [
        (p['slots'], p['controls'], slot_materials_by_plan[i])
        for i, p in enumerate(plans)
    ]

    # First compute per-group metadata (mode consistency, sequence counts) across the job.
    group_members: dict[str, list[dict]] = defaultdict(list)
    for specs in specs_by_plan:
        for spec in specs:
            if spec.get('group'):
                group_members[spec['group']].append(spec)

    group_info: dict[str, tuple[str, str, int]] = {}
    for gname, members in group_members.items():
        modes = {m['mode'] for m in members}
        require(len(modes) == 1, f'同一形态联动组「{gname}」的模式必须一致')
        mode = next(iter(modes))
        gmodes = {m.get('group_mode') or 'SYNC' for m in members}
        require(len(gmodes) == 1, f'同一形态联动组「{gname}」的组模式（同步/顺序分段）必须一致')
        gmode = next(iter(gmodes))
        if gmode == 'SEQUENCE':
            orders = [int(m.get('order', 0)) for m in members]
            count = len(set(orders))
            require(min(orders) == 0 and max(orders) == count - 1 and count >= 1,
                    f'顺序分段形态组「{gname}」的顺序编号必须从 0 连续递增')
        else:
            count = 1
        group_info[gname] = (mode, gmode, count)

    compiled_per_plan: list[list[dict]] = []
    for p_idx, (plan, specs) in enumerate(zip(plans, specs_by_plan)):
        if not specs:
            compiled_per_plan.append([])
            continue
        local_scope = [all_scopes[p_idx]] + [s for j, s in enumerate(all_scopes) if j != p_idx]
        out: list[dict] = []
        used_names: set[str] = set()
        for spec in specs:
            mode = spec['mode']
            require(mode in ('MANUAL', 'FOLLOW', 'ANIMATED'), f'不支持的形态模式：{mode}')
            label = (spec.get('label') or spec['source_key']).strip()
            require(bool(label), '形态键面板名称不能为空')
            default = float(spec.get('default', 0.0))
            speed = float(spec.get('speed', 0.75))
            require(math.isfinite(default) and 0.0 <= default <= 1.0, f'形态键「{label}」初始值必须在 0..1 之间')
            require(math.isfinite(speed) and 0.1 <= speed <= 2.0, f'形态键「{label}」速度必须在 0.1..2.0 之间')
            group = (spec.get('group') or '').strip()
            if group:
                _, gmode, count = group_info[group]
                order = int(spec.get('order', 0)) if gmode == 'SEQUENCE' else 0
                if gmode == 'SEQUENCE':
                    default = 0.0
            else:
                gmode = ''
                order = 0
                count = 1
            cond_tests = resolve_predicate(
                spec.get('condition_slot', ''),
                spec.get('condition_control', ''),
                int(spec.get('condition_choice', -1)),
                local_scope,
                label=label,
                required=False,
            )
            follow_tests = resolve_predicate(
                spec.get('follow_slot', ''),
                spec.get('follow_control', ''),
                int(spec.get('follow_choice', -1)),
                local_scope,
                label=label,
                required=(mode == 'FOLLOW'),
            ) if mode == 'FOLLOW' else []
            m_name = identifier(spec['source_object'], spec['source_key'])
            require(m_name not in used_names, f'形态键标识符冲突：{spec["source_key"]}')
            used_names.add(m_name)
            out.append(dict(
                name=m_name,
                source_object=spec['source_object'],
                source_key=spec['source_key'],
                mode=mode,
                label=label,
                group=group,
                group_mode=gmode,
                order=order,
                count=count,
                default=default,
                speed=speed,
                playing=bool(spec.get('playing', False)) if mode == 'ANIMATED' else False,
                invert=bool(spec.get('invert', False)) if mode == 'FOLLOW' else False,
                condition_invert=bool(spec.get('condition_invert', False)) if cond_tests else False,
                condition_tests=cond_tests,
                follow_tests=follow_tests,
                vertex_count=int(spec['vertex_count']),
                delta_count=int(spec['delta_count']),
            ))
        compiled_per_plan.append(out)
    return compiled_per_plan


def compile_job_morphs(plans: list[dict], targets: list) -> None:
    """Resolve morph specs across all selected Blender targets, including 1->N shared-key inheritance."""
    specs_by_plan: list[list[dict]] = []
    explicit_by_plan: list[set[str]] = []
    slot_mats_by_plan: list[dict[int, str]] = []

    for plan, obj in zip(plans, targets):
        specs = plan.pop('_morph_specs', None)
        explicit = plan.pop('_morph_explicit', None)
        if specs is None:
            specs, explicit = collect_object_morph_specs(obj)
        specs_by_plan.append(list(specs))
        explicit_by_plan.append(set(explicit or ()))
        slot_mats_by_plan.append(_slot_material_names(obj, plan['slots']))

    # 1 -> N shared shape-key inheritance: if a mesh explicitly configures a FOLLOW or grouped
    # shape key, sibling meshes in the same batch that carry the exact same relative shape key
    # name (without an explicit per-object sp_morphs override) automatically inherit it.
    shared_templates: dict[str, dict] = {}
    for specs in specs_by_plan:
        for spec in specs:
            if spec['mode'] == 'FOLLOW' or spec.get('group'):
                shared_templates.setdefault(spec['source_key'], spec)

    if shared_templates:
        for p_idx, (obj, specs, explicit) in enumerate(zip(targets, specs_by_plan, explicit_by_plan)):
            keys = obj.data.shape_keys if obj and obj.type == 'MESH' and obj.data else None
            if not keys or not keys.use_relative:
                continue
            ref = keys.reference_key
            configured = {s['source_key'] for s in specs}
            for kb in keys.key_blocks:
                if kb == ref or kb.mute or kb.name in configured or kb.name in explicit:
                    continue
                tmpl = shared_templates.get(kb.name)
                if tmpl is None:
                    continue
                delta = _key_delta(obj, kb)
                if not np.isfinite(delta).all():
                    continue
                delta_count = int(np.count_nonzero(np.max(np.abs(delta), axis=1) > DELTA_EPS))
                if delta_count <= 0:
                    continue
                inherited = dict(tmpl)
                inherited['source_object'] = obj.name
                inherited['vertex_count'] = len(kb.data)
                inherited['delta_count'] = delta_count
                if not inherited.get('group') and inherited['mode'] != 'FOLLOW':
                    inherited['group'] = tmpl['source_key']
                    inherited['group_mode'] = 'SYNC'
                specs.append(inherited)
                plans[p_idx].setdefault('notices', []).append(
                    f'形态键「{kb.name}」自动继承自 {tmpl["source_object"]}（{inherited["mode"]}）'
                )

    compiled = compile_specs(specs_by_plan, plans, slot_mats_by_plan)
    for plan, rows in zip(plans, compiled):
        if rows:
            plan['morphs'] = rows
            plan.setdefault('notices', []).append(f'骨骼驱动形态键 {len(rows)} 个（0 原生 MorphTarget）')


def prepare_snapshot_morphs(obj, morphs: list[dict]) -> None:
    """Materialize configured morphs on an isolated export snapshot, baking unconfigured keys."""
    keys = obj.data.shape_keys
    require(keys is not None and keys.use_relative, '导出快照缺少相对形态键数据')
    ref = keys.reference_key
    selected = {row['source_key']: row for row in morphs}
    selected_by_id = {row['name']: row for row in morphs}

    base = _coords(ref)
    deltas: list[tuple[dict, np.ndarray]] = []
    seen_ids: set[str] = set()
    for kb in keys.key_blocks:
        if kb == ref or kb.mute:
            continue
        row = selected.get(kb.name) or selected_by_id.get(kb.name)
        if row is None:
            if kb.value:
                base = base + _key_delta(obj, kb) * float(kb.value)
            continue
        require(row['name'] not in seen_ids, '导出快照中存在重复形态键 ' + kb.name)
        seen_ids.add(row['name'])
        delta = _key_delta(obj, kb)
        count = int(np.count_nonzero(np.max(np.abs(delta), axis=1) > DELTA_EPS))
        require(count > 0 and np.isfinite(delta).all(), '形态键没有有效顶点位移 ' + kb.name)
        row['delta_count'] = count
        deltas.append((row, delta))

    require(len(deltas) == len(morphs), '导出快照缺少已配置的形态键')
    obj.shape_key_clear()
    obj.data.vertices.foreach_set('co', np.ascontiguousarray(base, dtype=np.float32).ravel())
    obj.data.update()

    new_ref = obj.shape_key_add(name='Basis', from_mix=False)
    new_ref.data.foreach_set('co', np.ascontiguousarray(base, dtype=np.float32).ravel())
    for row, delta in deltas:
        block = obj.shape_key_add(name=row['name'], from_mix=False)
        block.data.foreach_set('co', np.ascontiguousarray(base + delta, dtype=np.float32).ravel())
        block.value = 0.0
        block.relative_key = new_ref
    obj.show_only_shape_key = False
    obj.active_shape_key_index = 0
