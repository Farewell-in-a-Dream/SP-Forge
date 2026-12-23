# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve native PawnAvatar assets, extending only matching MainBody display groups."""
from __future__ import annotations

from pathlib import Path
import hashlib
import struct

from sp_pack import expand_names, objecthash, _parse_name_batch, getbody, tags, check, U, u, q

ROOT = '/Game/LogicRes/Configs/SPCharacterDataDriven/InstanceCharacterData/'
PLOT_PROXY_ROOT = '/Game/LogicRes/Configs/SPCharacterDataDriven/PlotProxy/Character/'
ROOTS = (ROOT, PLOT_PROXY_ROOT)


def _fieldset(blob, offset):
    data, names = blob
    values, consumed = tags(b'\0' + data[offset:], names)
    return {
        key: (offset + v[0] - 1, offset + v[1] - 1, v[2], v[3], v[4], v[5])
        for key, v in values.items()
    }, offset + consumed - 1


class NoMaterialGroups(ValueError):
    # Some world/assistant configs contain only mesh or part visibility.
    # They have no section list to extend.
    pass


def _read(raw):
    h, names, objects, data, name_end = getbody(raw)
    package = names[h[2]]
    check(
        package.startswith(ROOTS)
        and len(objects) == 1
        and package.rsplit('/', 1)[-1].startswith('CDA_PawnAvatar_')
        and objects[0] == (package.rsplit('/', 1)[-1], 0, len(data))
        and h[1] + len(data) + 4 == len(raw)
        and raw[-4:] == bytes.fromhex('c1832a9e'),
        '不是受支持的角色配置',
    )
    fields, end = tags(data, names)
    check(end + 4 == len(data) and data[end:] == bytes(4), '角色配置存在不支持的附加数据')
    deps, _ = _parse_name_batch(raw[h[12]:h[1]])

    def read_name(pos):
        idx, number = U('<II', data, pos)
        check(idx < len(names), '角色配置名称越界')
        return names[idx] + ('_' + str(number - 1) if number else '')

    def nested(pos):
        return _fieldset((data, names), pos)

    leader = fields.get('CharacterDefaultMeshConfig')
    check(leader is not None, '缺少角色主网格配置')
    obj = nested(leader[1])[0]['LeaderMeshAsset']
    check(obj[3] == ['ObjectProperty'] and obj[2] == 4, '无法确认角色主网格')
    ref = U('<i', obj[5])[0]
    check(0 < -ref <= (h[8] - h[7]) // 8, '主网格引用越界')
    imp = U('<Q', raw, h[7] + 8 * (-ref - 1))[0]
    idx = (imp >> 32) & 0x3FFFFFFF
    cls = imp & 0xFFFFFFFF
    check(imp >> 62 == 2 and idx < len(deps) and cls < (h[7] - h[6]) // 8, '无效主网格引用')
    mesh = deps[idx]
    check(U('<Q', raw, h[6] + cls * 8)[0] == objecthash(mesh.rsplit('/', 1)[-1]), '主网格对象不匹配')
    if 'PawnPartMaterialVisibilityGroupConfig' not in fields:
        raise NoMaterialGroups('此配置没有材质显隐分组')
    root = fields['PawnPartMaterialVisibilityGroupConfig']
    check(
        root[3][:4] == ['MapProperty', 'NameProperty', 'StructProperty', 'MaterialVisibilityGroupConfig']
        and U('<I', root[5])[0] == 0,
        '不支持的部件可见性表',
    )
    pos = root[1] + 8
    parts = {}
    main = None
    arrays = {}
    for _ in range(U('<I', root[5], 4)[0]):
        part = read_name(pos)
        start = pos
        props, pos = nested(pos + 8)
        check(part not in parts, '重复的角色部位')
        parts[part] = data[start:pos]
        if part != 'MainBody':
            continue
        main = props['MaterialGroupMap']
        check(
            main[3][:3] == ['ArrayProperty', 'StructProperty', 'MaterialVisibilityGroupNode'],
            '未知的身体分组结构',
        )
        row = main[1] + 4
        for _ in range(U('<I', main[5])[0]):
            values, row = nested(row)
            name = read_name(values['GroupName'][1])
            slots = values['MaterialSlotNameArray']
            count = U('<I', slots[5])[0]
            check(
                name not in arrays
                and slots[2] == 4 + count * 8
                and slots[3] == ['ArrayProperty', 'NameProperty'],
                '无效的材质槽数组 ' + name,
            )
            arrays[name] = (slots, [read_name(slots[1] + 4 + i * 8) for i in range(count)])
        check(row == main[1] + main[2], '身体显示表长度不一致')
    check(pos == root[1] + root[2] and main and arrays, '找不到完整的主身体显示表')
    return package, mesh, deps, h, names, name_end, data, fields, root, main, arrays, parts


def patch(raw, mesh, bindings):
    (pkg, leader, deps, h, names, name_end, data, fields, root, main, arrays, parts) = _read(raw)
    if mesh != leader:
        return None
    new = []
    expected = {}
    edits = []
    delta = 0
    for name, (slot, items) in arrays.items():
        additions = []
        for source, target in bindings:
            if (source in (None, '*') or source in items) and target not in items and target not in additions:
                additions.append(target)
                if target not in names and target not in new:
                    new.append(target)
        expected[name] = items + additions
        if additions:
            change = b''.join(u((names + new).index(t)) + u(0) for t in additions)
            edits.append((slot, change))
            delta += len(change)
    if not edits:
        return None
    out = bytearray(data)

    def grow(tag, extra):
        check(not tag[4] and U('<I', data, tag[1] - 5)[0] == tag[2], '不支持带额外标记的材质表')
        struct.pack_into('<I', out, tag[1] - 5, tag[2] + extra)

    grow(root, delta)
    grow(main, delta)
    for slot, change in reversed(edits):
        grow(slot, len(change))
        pos = slot[1]
        end = pos + slot[2]
        struct.pack_into('<I', out, pos, U('<I', data, pos)[0] + len(change) // 8)
        out[end:end] = change
    name_start = 72 + 20 * U('<I', raw, 68)[0]
    check(
        name_end + 8 + U('<Q', raw, name_end)[0] + 8 == h[6] and U('<Q', raw, h[6] - 8)[0] == 0,
        '角色配置包含外部大数据',
    )
    header = bytearray(raw[:name_start] + expand_names(raw[name_start:name_end], new))
    pad = (-len(header)) % 8
    header += q(pad) + bytes(pad) + q(0)
    add = len(header) - h[6]
    newh = list(h)
    header += raw[h[6]:h[1]]
    for i in [1, *range(6, 13)]:
        newh[i] += add
    struct.pack_into('<13I', header, 0, *newh)
    struct.pack_into('<Q', header, newh[8] + 8, len(out))
    payload = bytes(header + out + raw[-4:])
    prop, base, imports, _, _, _, _, again, _, _, actual, peers = _read(payload)
    check((prop, base, imports) == (pkg, mesh, deps), '改写意外改变了角色引用')
    check(
        all(
            again[k] == fields[k] or again[k][-1] == fields[k][-1]
            for k in fields
            if k != 'PawnPartMaterialVisibilityGroupConfig'
        ),
        '角色配置含额外变化',
    )
    check(all(parts[k] == peers[k] for k in parts if k != 'MainBody'), '其他部件显示表被改写')
    check({k: v[1] for k, v in actual.items()} == expected, '身体显示槽名单回读失败')
    report = dict(
        package=pkg,
        mesh=mesh,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        groups=expected,
        added={k: rows[len(arrays[k][1]):] for k, rows in expected.items() if rows != arrays[k][1]},
    )
    return pkg, payload, deps, report


def visibility_sync(plan: dict) -> list[dict]:
    """Return validated added-slot -> native-slot visibility mirrors."""
    slots = plan['slots']
    count = int(plan.get('original_slots', len(slots)))
    native = int(plan.get('native_slots', count))
    check(
        0 <= native <= count <= len(slots),
        'original_slots/native_slots 越界',
    )
    controls = plan.get('controls', ())
    controlled_slots: set[int] = set()
    for control in controls:
        if control.get('kind') == 'texture':
            continue
        choices = control.get('choices')
        if choices:
            for choice in choices:
                controlled_slots.update(choice.get('slots', ()))
        else:
            controlled_slots.update(control.get('slots', ()))

    out: list[dict] = []
    for i, slot in enumerate(slots):
        if i < native or slot.get('placeholder'):
            continue
        if 'visibility_source_index' not in slot or slot['visibility_source_index'] is None:
            continue
        if i in controlled_slots:
            continue
        src = slot['visibility_source_index']
        check(
            isinstance(src, int) and not isinstance(src, bool) and 0 <= src < native and src != i,
            '显隐来源槽无效 ' + str(i),
        )
        out.append(dict(slot_index=i, source_index=src, slot=slot['slot'], source_slot=slots[src]['slot']))
    return out


def avatar_visibility_bindings(plan: dict) -> list[tuple[str, str]]:
    """Return (source_slot, target_slot) bindings for CDA_PawnAvatar MainBody patching.

    Resident added slots (from visibility_sync) mirror their exact native source slot.
    Default-visible switchable added slots (from toggle / outfit controls) use wildcard
    '*' so they are included in every MainBody visibility group, while default-hidden
    alternate slots are excluded.
    """
    bindings = [(m['source_slot'], m['slot']) for m in visibility_sync(plan)]
    seen = {target for _, target in bindings}
    slots = plan['slots']
    native = int(plan.get('native_slots', plan.get('original_slots', len(slots))))
    controls = plan.get('controls', ())

    for i, slot in enumerate(slots):
        if i < native or slot.get('placeholder'):
            continue
        target = slot['slot']
        if target in seen:
            continue
        controlling = []
        for control in controls:
            if control.get('kind') == 'texture':
                continue
            choices = control.get('choices')
            if choices:
                if any(i in choice.get('slots', ()) for choice in choices):
                    controlling.append((control, choices))
            elif i in control.get('slots', ()):
                controlling.append((control, None))
        if not controlling:
            continue
        visible = True
        for control, choices in controlling:
            if choices:
                default_idx = int(control.get('default', 0))
                if not (0 <= default_idx < len(choices)) or i not in choices[default_idx].get('slots', ()):
                    visible = False
                    break
            elif control.get('default') is False:
                visible = False
                break
        if visible:
            bindings.append(('*', target))
            seen.add(target)
    return bindings


def matching_avatars(plan, store, warn):
    """Use explicitly supplied overrides first, then the current native configs.

    Never select a previous game's cached asset by mesh hash. A user folder
    may contain other characters or unrelated versions of the same CDA.
    """
    root = Path(plan.get('avatar_source_folder') or Path(plan['root']) / 'SP_Actors').resolve()
    mesh = plan['package']
    found = set()
    if root.is_dir():
        for path in sorted(root.glob('CDA_PawnAvatar_*.uasset')):
            if not path.is_file() or path.resolve().parent != root or not 0 < path.stat().st_size <= 8*1024**2:
                continue
            data = path.read_bytes()
            try:
                pkg, leader, *_ = _read(data)
            except NoMaterialGroups:
                continue
            except (AssertionError, ValueError, IndexError, KeyError, struct.error, UnicodeError):
                warn('跳过格式不匹配的编队配置 '+path.name)
                continue
            if leader == mesh:
                check(pkg.casefold() not in found, '同一编队配置存在多个本地来源 '+pkg)
                found.add(pkg.casefold())
                yield pkg, data
    if store is None:
        return
    prefixes = (
        ROOT + plan['character'] + '/',
        PLOT_PROXY_ROOT + plan['character'] + '/',
        PLOT_PROXY_ROOT,
    )
    for prefix in prefixes:
        for pkg in store.list_packages(prefix):
            if not pkg.rsplit('/',1)[-1].startswith('CDA_PawnAvatar_') or pkg.casefold() in found:
                continue
            found.add(pkg.casefold())
            data = store.read_package(pkg)
            if not data or len(data) > 8*1024**2:
                warn('无法读取编队配置 '+pkg)
                continue
            try:
                name, leader, *_ = _read(data)
            except NoMaterialGroups:
                continue
            except (AssertionError, ValueError, IndexError, KeyError, struct.error, UnicodeError):
                warn('跳过不支持的编队配置 '+pkg)
                continue
            if leader == mesh:
                check(name == pkg, '编队配置包名不一致 '+pkg)
                yield pkg, data
