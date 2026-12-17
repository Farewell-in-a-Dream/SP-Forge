# SPDX-License-Identifier: GPL-3.0-or-later
"""Attach confirmed SkeletalMesh metadata to an already edited Blender object."""
import hashlib
import json
from pathlib import Path
from time import monotonic

import bpy

from . import bridge
from .delivery import require, valid_pkg
from .pipeline.hair_profile import is_hair_name
from .sidecar import long_package, read_sidecar, sidecar_hash, sidecar_paths, sidecar_stamp


def _has_slots(meta):
    return meta.get('source') and meta.get('slot_source') and meta.get('slot_basis') != '仅导出段'


def _profile_refs(meta):
    extra = meta.get('extra_refs', {})
    return dict(skeleton=meta.get('skeleton'), physics=meta.get('physics'),
                post_process=meta.get('post_process'), shadow=extra.get('shadow'),
                rendering=extra.get('rendering'), screens=extra.get('screens'))


def _known_ref(key, value):
    if key != 'screens':
        return bool(long_package(value))
    return (isinstance(value, list) and 1 <= len(value) <= 12 and
            all(type(item) in (int, float) and 0 < item < float('inf') for item in value) and
            all(a > b for a, b in zip(value, value[1:])))


def pending(meta):
    if not _has_slots(meta):
        return True
    refs = _profile_refs(meta)
    # Rendering-only hair has no native post-process, physics or shadow reference.
    # The export check reads its source profile directly, including old .blends.
    if is_hair_name(meta['name']) and not any(refs[k] for k in ('physics','shadow','post_process')):
        return not all(_known_ref(k, refs[k]) for k in ('skeleton','rendering','screens'))
    return not all(_known_ref(key, value) for key, value in refs.items())


def _check_confirmed_refs(meta, candidate):
    before, after = _profile_refs(meta), _profile_refs(candidate)
    for key, old in before.items():
        if not _known_ref(key, old):
            continue
        new = after[key]
        same = old == new if key == 'screens' else long_package(old).casefold() == long_package(new).casefold()
        require(same, '新 JSON 中已有的资源引用或 LOD 属性发生变化 '+key)


def _pairs(previous, slots):
    section_slots = {tuple(section): slot['index'] for slot in slots for section in slot['sections']}
    empty = []
    covered = set()
    used = set()
    pairs = []
    require(len({slot['id'] for slot in previous}) == len(previous), '旧工程的原槽标识有重复')
    for old in previous:
        sections = {tuple(section) for section in old['sections']}
        if not sections:
            empty.append(old)
            continue
        require(sections <= section_slots.keys() and not sections & covered,
                '旧工程保存的原槽分段与源网格不一致')
        targets = {section_slots[section] for section in sections}
        require(len(targets) == 1 and not targets & used, '补读 JSON 需要拆分或合并已编辑的原槽，请检查分段导出')
        index = next(iter(targets))
        used.add(index)
        covered.update(sections)
        pairs.append((old, slots[index]))
    require(covered == section_slots.keys(), '旧工程缺少可验证的原槽分段记录')
    for old in empty:
        path = long_package(old['material_path']).casefold()
        available = [slot for slot in slots if slot['index'] not in used and
                     path and long_package(slot['material_path']).casefold() == path]
        require(len(available) == 1, '旧工程的空原槽无法唯一对应到属性 JSON')
        new = available[0]
        used.add(new['index'])
        pairs.append((old, new))
    for old, new in pairs:
        new['id'] = old['id']
    return pairs


def _material_updates(obj, pairs):
    present = {slot.material for slot in obj.material_slots if slot.material}
    updates = []
    touched = set()
    keys = ('sp_slot_name', 'sp_material_path', 'sp_original_index')
    fields = ('name', 'material_path', 'index')
    for old, new in pairs:
        uid = old['id']
        mat = obj.get('sp_base_' + uid)
        if mat is None:
            candidates = [m for m in present if m.get('sp_uid') == uid]
            require(len(candidates) <= 1, '有多个材质球使用同一个旧原槽标识 '+old['name'])
            if not candidates:
                continue
            mat = candidates[0]
            require(not mat.get('sp_part'), '无法确认旧工程的原始材质球 '+old['name'])
        require(isinstance(mat, bpy.types.Material) and mat.get('sp_uid') == uid,
                '旧工程的原始材质球标识已变化 '+old['name'])
        changes = []
        for key, field in zip(keys, fields):
            require(mat.get(key, old[field]) == old[field], '旧工程的原始材质绑定已变化 '+old['name'])
            if mat.get(key) != new[field]:
                changes.append((mat, key, new[field]))
        if changes:
            require(not mat.library and not mat.override_library, '原始材质球为外链数据 '+mat.name)
            touched.add(mat)
            updates.extend(changes)
    if touched:
        for other in bpy.data.objects:
            if other == obj or other.type != 'MESH' or not other.get('sp_origin'):
                continue
            used = any(slot.material in touched for slot in other.material_slots)
            pinned = any(other.get('sp_base_' + mat['sp_uid']) == mat for mat in touched)
            require(not used and not pinned, '原始材质球同时用于另一个 SP Forge 网格 '+other.name)
    return updates


def _instance_updates(obj, pairs, slots):
    from .graph import MI, TREE

    tree = obj.get('sp_tree')
    if not tree or tree.bl_idname != TREE:
        return []
    destinations = {}
    for old, new in pairs:
        destinations.setdefault(old['material_path'], set()).add(new['material_path'])
    scopes = {obj['sp_id']} if tree.get('board_v1') else {obj['sp_id'], None}
    paths = {slot['material_path'] for slot in slots}
    represented = set()
    updates = []
    for node in tree.nodes:
        if node.bl_idname != MI or node.get('scope') not in scopes:
            continue
        path = node.get('path')
        targets = destinations.get(path, {path})
        require(len(targets) == 1 and targets <= paths and not targets & represented,
                '旧蓝图中的材质实例无法唯一对应到属性 JSON，请检查已有连线和材质路径')
        represented.update(targets)
        new = next(iter(targets))
        if new != path:
            updates.append((node, 'path', new))
    return updates


def _write(updates):
    missing = object()
    applied = []
    try:
        for data, key, value in updates:
            applied.append((data, key, data.get(key, missing)))
            data[key] = value
    except Exception:
        for data, key, value in reversed(applied):
            if value is missing:
                if key in data:
                    del data[key]
            elif data.get(key) != value:
                data[key] = value
        raise


def refresh_metadata(obj, meta):
    """Called after verification of the existing manifest and UEModel source."""
    has_slots = _has_slots(meta)
    path = Path(meta['file'])
    stamp = sidecar_stamp(path)
    if not stamp:
        require(not has_slots, '已绑定的 SkeletalMesh 属性 JSON 已丢失，请恢复该文件')
        return meta

    candidate = read_sidecar(path, meta['lod_index'], meta['package'], include_record=True)
    require(candidate['source'], '；'.join(candidate['warnings']))
    source = Path(candidate['source'])
    if has_slots:
        require(source == Path(meta['source']), '已绑定的 SkeletalMesh 属性 JSON 已丢失或读取优先级发生变化')
    fingerprint = candidate['sidecar_sha256']
    require(stamp == sidecar_stamp(path), 'SkeletalMesh 属性 JSON 正在变化，请待导出完成后重试')
    if has_slots and meta.get('sidecar_sha256') == fingerprint:
        return meta

    require(obj.mode == 'OBJECT' and not obj.library and not obj.override_library,
            '请在可编辑网格的物体模式下刷新 SkeletalMesh 属性 JSON')
    name, version, model, digest = bridge.read_model(path, meta['scale'])
    require((name, version, digest) == (meta['name'], meta['ueformat'], meta['sha256']),
            '原始 uemodel 已变化，无法安全补读 SkeletalMesh JSON')
    index = meta['lod_index']
    require(0 <= index < len(model.lods) and len(model.lods[index].indices) == meta['triangles'],
            '原始网格 LOD 或三角面记录与旧工程不一致')
    skeleton = long_package(getattr(getattr(model.skeleton, 'metadata', None), 'skeleton_path', ''))
    require(not skeleton or not candidate['skeleton'] or skeleton.casefold() == candidate['skeleton'].casefold(),
            'SkeletalMesh 属性 JSON 的骨架与源网格不一致')

    warnings = list(candidate['warnings'])
    slots, _, basis = bridge.map_slots(model.lods[index], candidate, warnings, strict=True)
    for slot in slots:
        valid_pkg(slot['material_path'])
    updates = []
    if has_slots or meta.get('slot_basis') == '按已核对的源文件匹配':
        require(len(meta['slots']) == len(slots) and all(
            all(old[field] == new[field] for field in ('index', 'name', 'sections')) and
            old['material_path'].casefold() == new['material_path'].casefold()
            for old, new in zip(meta['slots'], slots)), '新 JSON 改变了已确认的原槽，无法安全刷新')
        slots = meta['slots']
    else:
        pairs = _pairs(meta['slots'], slots)
        updates = _material_updates(obj, pairs) + _instance_updates(obj, pairs, slots)
    prior_json_messages = ('没有找到同名属性', '属性 JSON', '属性槽和导出段', 'SkeletalMesh 属性 JSON',
                           '存在重复材质引用', *(p.name+'：' for p in sidecar_paths(path)))
    warnings += [w for w in meta['warnings'] if not w.startswith(prior_json_messages)]
    refreshed = dict(meta, source=candidate['source'], sidecar_sha256=fingerprint,
                     skeleton=candidate['skeleton'] or skeleton,
                     physics=candidate['physics'], post_process=candidate['post_process'],
                     extra_refs=candidate['extra_refs'], warnings=warnings,
                     slot_source=candidate['slots'], slots=slots, slot_basis=basis)
    if has_slots:
        _check_confirmed_refs(meta, refreshed)
    if not pending(refreshed):
        from .delivery import profile
        profile(refreshed, candidate=candidate)
    manifest = json.dumps(refreshed, ensure_ascii=False, separators=(',', ':'))
    require(sidecar_hash(source) == fingerprint and stamp == sidecar_stamp(path),
            'SkeletalMesh 属性 JSON 正在变化，请待导出完成后重试')
    updates.extend([(obj, 'sp_origin', manifest),
                    (obj, 'sp_manifest_digest', hashlib.sha256(manifest.encode()).hexdigest())])
    _write(updates)
    return refreshed


_observed = {}


def warning_for(obj):
    if not obj:
        return ''
    record = _observed.get(obj.as_pointer())
    return record[2] if record and record[1] and record[1][0] == obj.get('sp_manifest_digest') else ''


def observe(obj, *, force=False):
    """Check for late or changed sidecars when their file metadata changes."""
    from .delivery import validate_source

    manifest_id = obj.get('sp_manifest_digest')
    if not manifest_id or obj.mode != 'OBJECT' or obj.library or obj.override_library:
        return ''
    key = obj.as_pointer()
    now = monotonic()
    last, previous, warning = _observed.get(key, (0, (), ''))
    if not force and previous and previous[0] == manifest_id and now - last < 2:
        return warning
    signature = (manifest_id, ())
    try:
        meta = json.loads(obj['sp_origin'])
        stamp = sidecar_stamp(Path(meta['file']))
        signature = (manifest_id, stamp)
        if force or ((stamp or meta.get('source')) and signature != previous):
            validate_source(obj)
            signature = (obj.get('sp_manifest_digest'), stamp)
            warning = ''
        elif not stamp and not meta.get('source'):
            warning = ''
    except (ValueError, RuntimeError, TypeError, AttributeError, KeyError, ReferenceError, OSError) as exc:
        warning = str(exc)
    _observed[key] = now, signature, warning
    return warning


def forget_unwatched(keys):
    for key in _observed.keys() - keys:
        del _observed[key]
