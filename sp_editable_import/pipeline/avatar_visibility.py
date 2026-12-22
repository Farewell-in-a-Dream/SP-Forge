# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve native PawnAvatar assets, extending only matching MainBody display groups."""
from __future__ import annotations

from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess

from sp_pack import expand_names, objecthash, _parse_name_batch, getbody, tags, check, U, u, q

ROOT = '/Game/LogicRes/Configs/SPCharacterDataDriven/InstanceCharacterData/'
_ZERO_AES = '0x' + '0' * 64
_CHUNK_RE = re.compile(r'\b([0-9a-fA-F]{16}00000001)\b')
_HERO_RE = re.compile(r'/ArtRes/CharRes/Hero/([^/]+)/', re.IGNORECASE)
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _fieldset(blob, offset):
    data, names = blob
    values, consumed = tags(b'\0' + data[offset:], names)
    return {
        key: (offset + v[0] - 1, offset + v[1] - 1, v[2], v[3], v[4], v[5])
        for key, v in values.items()
    }, offset + consumed - 1


def _read(raw):
    h, names, objects, data, name_end = getbody(raw)
    package = names[h[2]]
    check(
        package.startswith(ROOT)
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


def _hero_name(plan):
    hero = str(plan.get('character') or '').strip()
    if hero:
        return hero
    m = _HERO_RE.search(str(plan.get('package') or ''))
    return m.group(1) if m else ''


def _cache_dir(plan, cache_root=None):
    if cache_root is not None:
        base = Path(cache_root)
    elif os.environ.get('SP_VISIBILITY_CACHE_DIR'):
        base = Path(os.environ['SP_VISIBILITY_CACHE_DIR'])
    else:
        local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
        base = local / 'SPForge' / 'VisibilitySources'
    return base / plan['source_sha256']


def _find_retoc():
    env_retoc = os.environ.get('SP_RETOC') or os.environ.get('SPFORGE_RETOC')
    if env_retoc is not None:
        p = Path(env_retoc)
        return p if p.is_file() else None
    found = shutil.which('retoc')
    return Path(found) if found else None


def _read_fmodel_game_and_key():
    env_cfg = os.environ.get('SP_FMODEL_SETTINGS')
    if env_cfg is not None:
        cfg_path = Path(env_cfg)
    else:
        appdata = os.environ.get('APPDATA')
        if not appdata:
            return None, None
        cfg_path = Path(appdata) / 'FModel' / 'AppSettings.json'
    if not cfg_path.is_file():
        return None, None
    try:
        cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, None
    game_dir = None
    main_key = None
    per_dir = cfg.get('PerDirectory') or {}
    for key_path, entry in per_dir.items():
        if not isinstance(entry, dict):
            continue
        if 'silver' not in str(key_path).lower():
            continue
        aes = entry.get('AesKeys') or {}
        mk = str(aes.get('mainKey') or '').strip()
        if mk and not main_key:
            main_key = mk
            if Path(key_path).is_dir():
                game_dir = Path(key_path)
    if game_dir is None:
        for field in ('GameDirectory', 'PropertiesDirectory'):
            gd = str(cfg.get(field) or '').strip()
            if gd and 'silver' in gd.lower() and Path(gd).is_dir():
                game_dir = Path(gd)
                break
    return game_dir, main_key


def _find_game_and_key():
    fm_dir, fm_key = _read_fmodel_game_and_key()
    env_game = os.environ.get('SP_GAME_DIR')
    key = str(os.environ.get('SP_AES_KEY') or fm_key or _ZERO_AES).strip() or _ZERO_AES
    if env_game is not None:
        p = Path(env_game)
        return (p if p.is_dir() else None), key
    if fm_dir is not None and fm_dir.is_dir():
        return fm_dir, key
    return None, key


def _find_logic_utoc(game_dir):
    if not game_dir or not game_dir.is_dir():
        return None
    roots = []
    for sub in (
        game_dir / 'Saved' / 'PersistentDownloadDir' / 'Paks',
        game_dir / 'SilverPalace' / 'Saved' / 'PersistentDownloadDir' / 'Paks',
        game_dir / 'Silver Palace' / 'SilverPalace' / 'Saved' / 'PersistentDownloadDir' / 'Paks',
        game_dir / 'Content' / 'Paks',
        game_dir / 'SilverPalace' / 'Content' / 'Paks',
        game_dir / 'Silver Palace' / 'SilverPalace' / 'Content' / 'Paks',
    ):
        if sub.is_dir() and sub not in roots:
            roots.append(sub)
    if not roots:
        roots.append(game_dir)
    for r in roots:
        for p in sorted(r.rglob('pakchunk1-BaseLogicRes-WindowsClient.utoc')):
            if p.is_file():
                return p
    return None


def _matches_mesh(path, mesh):
    try:
        raw = path.read_bytes()
        if not 0 < len(raw) <= 8 * 1024**2:
            return False
        _, leader, *_ = _read(raw)
        return leader == mesh
    except Exception:
        return False


def _write_cache_atomic(cache_dir: Path, fname: str, raw: bytes) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    dest = cache_dir / fname
    tmp = cache_dir / f'.{fname}.{os.getpid()}.tmp'
    tmp.write_bytes(raw)
    os.replace(tmp, dest)
    return dest


def _extract_via_iostore(hero: str, mesh: str, cache_dir: Path, engine=None) -> list[Path] | None:
    try:
        import game_iostore
        store = game_iostore.open_default(engine=engine)
    except Exception:
        return None
    if store is None:
        return None
    prefix = f'{ROOT}{hero}/'
    pkgs = [p for p in store.list_packages(prefix) if p.rsplit('/', 1)[-1].startswith('CDA_PawnAvatar_')]
    if not pkgs:
        return []
    extracted: list[Path] = []
    for pkg in pkgs:
        try:
            raw = store.read_package(pkg)
            if not raw or not 0 < len(raw) <= 8 * 1024**2:
                continue
            _, leader, *_ = _read(raw)
            if leader != mesh:
                continue
            fname = pkg.rsplit('/', 1)[-1] + '.uasset'
            extracted.append(_write_cache_atomic(cache_dir, fname, raw))
        except Exception:
            continue
    return extracted


def _extract_from_game(plan, cache_dir, engine=None):
    mesh = plan.get('package')
    hero = _hero_name(plan)
    if not mesh or not hero:
        return []
    io_hits = _extract_via_iostore(hero, mesh, cache_dir, engine=engine)
    if io_hits is not None:
        return io_hits
    retoc = _find_retoc()
    game_dir, key = _find_game_and_key()
    utoc = _find_logic_utoc(game_dir)
    if not retoc or not utoc:
        return []
    try:
        listed = subprocess.run(
            [str(retoc), '-a', key, 'list', '--path', str(utoc)],
            capture_output=True, text=True, timeout=30, creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if listed.returncode != 0:
        return []
    prefix = f'instancecharacterdata/{hero.lower()}/'
    targets = []
    for line in listed.stdout.splitlines():
        low = line.lower()
        if prefix not in low or 'cda_pawnavatar_' not in low or not low.rstrip().endswith('.uasset'):
            continue
        m = _CHUNK_RE.search(line)
        if not m:
            continue
        fname = line.strip().replace('\\', '/').rsplit('/', 1)[-1]
        if not fname.startswith('CDA_PawnAvatar_'):
            continue
        targets.append((m.group(1), fname))
    if not targets:
        return []
    extracted = []
    for chunk_id, fname in targets:
        try:
            got = subprocess.run(
                [str(retoc), '-a', key, 'get', str(utoc), chunk_id],
                capture_output=True, timeout=30, creationflags=_NO_WINDOW,
            )
            if got.returncode != 0 or not 0 < len(got.stdout) <= 8 * 1024**2:
                continue
            raw = got.stdout
            _, leader, *_ = _read(raw)
            if leader != mesh:
                continue
            extracted.append(_write_cache_atomic(cache_dir, fname, raw))
        except Exception:
            continue
    return extracted


def candidates(plan, cache_root=None, engine=None):
    base = Path(plan['root'])
    cache_dir = _cache_dir(plan, cache_root=cache_root)
    paths = [base / 'SP_Actors', cache_dir]
    paths.extend(Path(item['path']).parent for item in plan.get('plot_sources', ()))
    if plan.get('avatar_source_folder'):
        paths.insert(0, Path(plan['avatar_source_folder']))
    seen = set()
    mesh = plan.get('package')
    matched = False
    for folder in dict.fromkeys(paths):
        for f in sorted(folder.glob('CDA_PawnAvatar_*.uasset')):
            if not f.is_file() or f.resolve().parent != folder.resolve() or not 0 < f.stat().st_size <= 8 * 1024**2:
                continue
            resolved = f.resolve()
            if resolved not in seen:
                seen.add(resolved)
                if mesh and _matches_mesh(f, mesh):
                    matched = True
                yield f
    if mesh and not matched:
        for f in _extract_from_game(plan, cache_dir, engine=engine):
            resolved = f.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield f


def find_and_extract_avatar_cdas(plan: dict, cache_root=None, engine=None) -> list[Path]:
    """Return local or auto-extracted CDA_PawnAvatar_*.uasset files for *plan*."""
    return list(candidates(plan, cache_root=cache_root, engine=engine))


def auto_patch_avatar_visibility(
    plan: dict,
    cache_root=None,
    engine=None,
) -> list[tuple[str, bytes, list[str], dict]]:
    """Compute visibility bindings for *plan* and patch all matching CDA_PawnAvatar assets."""
    bindings = avatar_visibility_bindings(plan)
    if not bindings:
        return []
    patched: list[tuple[str, bytes, list[str], dict]] = []
    for src in find_and_extract_avatar_cdas(plan, cache_root=cache_root, engine=engine):
        hit = patch(src.read_bytes(), plan['package'], bindings)
        if hit is not None:
            patched.append(hit)
    return patched
