# SPDX-License-Identifier: GPL-3.0-or-later
"""In-place ZenPackage patchers for Silver Palace CharShow maps (4A) and CharShow BPs (4B).

Boundary 4A: Clears conflicting OverrideMaterials entries in CharShow_<Hero>_Role.umap
             without altering package length, header, imports, or exports.
Boundary 4B: Clears bDisablePostProcessBlueprint (BoolProperty flag 0x10 -> 0x00)
             in BP_*_CharShow body components so ABP_CloakHost executes in CharShow/Team views.
"""
from __future__ import annotations

import hashlib
import re
import struct

import game_iostore

_HERO_RE = re.compile(r'/ArtRes/CharRes/Hero/([^/]+)/', re.IGNORECASE)
_CHARSHOW_BP_PREFIX = '/Game/ArtRes/LevelSequenceRes/CharShow/BP_CharShow/'
_SLOT_STEM_RE = re.compile(
    r'(?:^|_)(Skin\d+_[A-Z0-9]+|Body\d+_[A-Z0-9]+|Duct\d+_[A-Z0-9]+|Glass\d+_[A-Z0-9]+|'
    r'Mask\d+_[A-Z0-9]+|Saw\d+_[A-Z0-9]+|Shoes\d+_[A-Z0-9]+|Equip\d+_[A-Z0-9]+|Pistol\d+_[A-Z0-9]+)',
    re.IGNORECASE,
)


def _hero_name(plan: dict) -> str:
    hero = str(plan.get('character') or '').strip()
    if hero:
        return hero
    m = _HERO_RE.search(str(plan.get('package') or ''))
    return m.group(1) if m else ''


def _parse_zen(data: bytes):
    """Parse minimal UE 5.4 versioned tagged ZenPackage header, names, imports, exports."""
    def u32(at: int) -> int:
        return struct.unpack_from('<I', data, at)[0]

    def read_names(at: int) -> list[str]:
        count, size = struct.unpack_from('<II', data, at)
        sizes = at + 16 + 8 * count
        p = sizes + 2 * count
        end = p + size
        if end > header:
            raise ValueError('Name batch exceeds header')
        res: list[str] = []
        for i in range(count):
            (n,) = struct.unpack_from('>H', data, sizes + 2 * i)
            wide = n >= 0x8000
            ln = (n & 0x7FFF) * (2 if wide else 1)
            res.append(data[p : p + ln].decode('utf-16-le' if wide else 'utf-8'))
            p += ln
        if p != end:
            raise ValueError('Name batch length mismatch')
        return res

    if len(data) < 72 or data[-4:] != bytes.fromhex('c1832a9e'):
        raise ValueError('Not a UE 5.4 ZenPackage')
    h = struct.unpack_from('<13I', data)
    header, imports, exports, stop = h[1], h[7], h[8], h[9]
    if not (
        h[0] == 1
        and not (h[4] & 0x2000)
        and 72 <= h[6] <= header <= len(data)
        and list(h[6:]) == sorted(h[6:])
        and h[12] < header
        and (exports - imports) % 8 == 0
        and (stop - exports) % 72 == 0
    ):
        raise ValueError('Unsupported ZenPackage layout')

    ns = read_names(72 + 20 * u32(68))
    packages = read_names(h[12]) if u32(h[12]) else []

    def fname(at: int) -> str:
        idx, num = struct.unpack_from('<II', data, at)
        return ns[idx] + (f'_{num - 1}' if num else '')

    def export_info(index: int) -> tuple[str, int, int]:
        ep = exports + index * 72
        off, ln = struct.unpack_from('<QQ', data, ep)
        s = header + off
        if s + ln > len(data):
            raise ValueError('Export out of bounds')
        return fname(ep + 16), s, s + ln

    def iter_props(start: int, end: int):
        p = start + 1
        while p + 8 <= end:
            key = fname(p)
            p += 8
            if key == 'None':
                return
            todo, types = 1, []
            while todo:
                if p + 12 > end:
                    raise ValueError('Truncated property type')
                types.append(fname(p))
                todo += u32(p + 8) - 1
                p += 12
            if p + 5 > end:
                raise ValueError('Truncated property tag')
            plen, pflags = struct.unpack_from('<IB', data, p)
            if pflags & 0xE4:
                raise ValueError('Unsupported property tag flags')
            flag_pos = p + 4
            p += 5 + (4 if pflags & 1 else 0) + (16 if pflags & 2 else 0)
            if p + plen > end:
                raise ValueError('Truncated property payload')
            yield key, types, p, plen, pflags, flag_pos
            p += plen
        raise ValueError('Missing property terminator')

    def resolve_ref(ref: int, seen: tuple[int, ...] = ()) -> tuple[str, str]:
        """Return (label, imported_package_or_empty)."""
        if ref == 0:
            return '', ''
        if ref < 0:
            ip = imports + (-ref - 1) * 8
            if ip + 8 > exports:
                return '', ''
            hi = u32(ip + 4)
            if (hi >> 30) != 2:
                return '', ''
            pkg = packages[hi & 0x3FFFFFFF]
            return pkg.rsplit('/', 1)[-1], pkg
        if ref in seen or len(seen) >= 16:
            return '', ''
        name, s, e = export_info(ref - 1)
        for key, types, at, plen, _pf, _fp in iter_props(s, e):
            if key == 'Parent' and types == ['ObjectProperty'] and plen == 4:
                (parent,) = struct.unpack_from('<i', data, at)
                if parent:
                    plabel, ppkg = resolve_ref(parent, (*seen, ref))
                    return f'{name} -> {plabel}', ppkg
        return name, ''

    return {
        'pkg': ns[h[2]],
        'header': header,
        'imports': imports,
        'exports': exports,
        'stop': stop,
        'export_count': (stop - exports) // 72,
        'names': ns,
        'packages': packages,
        'export_info': export_info,
        'iter_props': iter_props,
        'resolve_ref': resolve_ref,
    }


def _material_stem(name: str) -> str:
    m = _SLOT_STEM_RE.search(name or '')
    return m.group(1).lower() if m else ''


def _stems_compatible(slot_name: str, override_label: str, override_pkg: str) -> bool:
    s_stem = _material_stem(slot_name)
    o_stem = _material_stem(override_pkg.rsplit('/', 1)[-1] if override_pkg else override_label)
    if not s_stem or not o_stem:
        return True
    if s_stem == o_stem:
        return True
    # Allow e.g. Body01_B01 matching Body01_B (shared base material for B01..B04)
    if s_stem.startswith(o_stem) or o_stem.startswith(s_stem):
        return True
    return False


def _is_hero_body_export(name: str, hero: str) -> bool:
    low = name.lower()
    h = hero.lower()
    return 'body' in low and (h in low) and low.startswith('sk_')


def patch_charshow_map(
    plan: dict,
    store: game_iostore.GameIoStore | None = None,
    engine=None,
):
    """Boundary 4A: Clear conflicting OverrideMaterials in CharShow_<Hero>_Role.umap.

    Returns (package_path, patched_bytes, imported_packages, report) or None if no conflict.
    """
    if plan.get('hair_profile'):
        return None
    hero = _hero_name(plan)
    if not hero:
        return None
    if store is None:
        store = game_iostore.open_default(engine=engine)
    if store is None:
        return None

    map_pkg = f'/Game/ArtRes/LevelSequenceRes/CharShow/{hero}/Level/CharShow_{hero}_Role'
    raw = store.read_package(map_pkg)
    if not raw:
        return None

    try:
        zen = _parse_zen(raw)
    except ValueError:
        return None
    if 'OverrideMaterials' not in zen['names']:
        return None

    slots = plan.get('slots') or ()
    native_slots = int(plan.get('native_slots', plan.get('original_slots', len(slots))))

    out = bytearray(raw)
    cleared_records: list[dict] = []
    matched_comp = None

    for i in range(zen['export_count']):
        cname, s, e = zen['export_info'](i)
        if not _is_hero_body_export(cname, hero):
            continue
        for key, types, at, plen, _pf, _fp in zen['iter_props'](s, e):
            if key != 'OverrideMaterials' or types != ['ArrayProperty', 'ObjectProperty'] or plen < 4:
                continue
            (cnt,) = struct.unpack_from('<I', raw, at)
            if plen != 4 + cnt * 4:
                continue
            matched_comp = cname
            for idx in range(min(cnt, len(slots))):
                pos = at + 4 + idx * 4
                (ref,) = struct.unpack_from('<i', raw, pos)
                if ref == 0:
                    continue
                slot_info = slots[idx]
                if isinstance(slot_info, dict) and slot_info.get('placeholder'):
                    continue
                label, opkg = zen['resolve_ref'](ref)
                reason = None
                if idx >= native_slots:
                    reason = 'added_slot'
                elif isinstance(slot_info, dict):
                    mat_pkg = str(slot_info.get('material') or '')
                    slot_name = str(slot_info.get('slot') or '')
                    mat_base = mat_pkg.rsplit('/', 1)[-1].lower()
                    opkg_base = opkg.rsplit('/', 1)[-1].lower()
                    if mat_pkg.startswith('/Game/SPForge/'):
                        reason = 'custom_material'
                    elif opkg_base and mat_base and mat_base != opkg_base:
                        reason = 'material_mismatch'
                    elif slot_name and not _stems_compatible(slot_name, label, opkg):
                        reason = 'stem_mismatch'
                if reason:
                    struct.pack_into('<i', out, pos, 0)
                    cleared_records.append(
                        dict(index=idx, old_ref=ref, old_override=label, reason=reason)
                    )

    if not cleared_records:
        return None

    patched = bytes(out)
    if len(patched) != len(raw):
        raise ValueError('In-place CharShow map patch changed byte length')

    verify = _parse_zen(patched)
    cleared_indices = sorted({r['index'] for r in cleared_records})
    verified_comp = False
    for i in range(verify['export_count']):
        cname, s, e = verify['export_info'](i)
        if cname != matched_comp:
            continue
        for key, types, at, plen, _pf, _fp in verify['iter_props'](s, e):
            if key == 'OverrideMaterials' and types == ['ArrayProperty', 'ObjectProperty']:
                for idx in cleared_indices:
                    (val,) = struct.unpack_from('<i', patched, at + 4 + idx * 4)
                    if val != 0:
                        raise ValueError(f'CharShow override slot {idx} failed to clear')
                verified_comp = True
    if not verified_comp:
        raise ValueError('Failed to verify patched CharShow component')

    report = dict(
        package=verify['pkg'],
        is_umap=True,
        component=matched_comp,
        cleared_indices=cleared_indices,
        cleared=cleared_records,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        patched_sha256=hashlib.sha256(patched).hexdigest(),
    )
    return verify['pkg'], patched, verify['packages'], report


def patch_charshow_bps(
    plan: dict,
    store: game_iostore.GameIoStore | None = None,
    engine=None,
) -> list[tuple[str, bytes, list[str], dict]]:
    """Boundary 4B: Clear bDisablePostProcessBlueprint in BP_*_CharShow body components.

    Returns list of (bp_package_path, patched_bytes, imported_packages, report).
    """
    if plan.get('hair_profile'):
        return []
    hero = _hero_name(plan)
    mesh_pkg = str(plan.get('package') or '')
    if not hero or not mesh_pkg:
        return []
    if store is None:
        store = game_iostore.open_default(engine=engine)
    if store is None:
        return []

    hero_low = hero.lower()
    mesh_low = mesh_pkg.lower()
    bp_candidates = [
        p for p in store.list_packages(_CHARSHOW_BP_PREFIX)
        if hero_low in p.lower() and 'charshow' in p.rsplit('/', 1)[-1].lower()
    ]
    results: list[tuple[str, bytes, list[str], dict]] = []

    for bp_pkg in bp_candidates:
        raw = store.read_package(bp_pkg)
        if not raw:
            continue
        try:
            zen = _parse_zen(raw)
        except ValueError:
            continue
        if 'bDisablePostProcessBlueprint' not in zen['names']:
            continue
        if not any(imp.lower() == mesh_low for imp in zen['packages']):
            continue

        out = bytearray(raw)
        patched_exports: list[dict] = []

        for i in range(zen['export_count']):
            cname, s, e = zen['export_info'](i)
            props = list(zen['iter_props'](s, e))
            binds_target = _is_hero_body_export(cname, hero)
            if not binds_target:
                for key, types, at, plen, _pf, _fp in props:
                    if key in ('SkeletalMesh', 'SkinnedAsset') and types == ['ObjectProperty'] and plen == 4:
                        (ref,) = struct.unpack_from('<i', raw, at)
                        _, rpkg = zen['resolve_ref'](ref)
                        if rpkg.lower() == mesh_low:
                            binds_target = True
                            break
            if not binds_target:
                continue
            for key, types, _at, plen, pflags, flag_pos in props:
                if key == 'bDisablePostProcessBlueprint' and types == ['BoolProperty'] and plen == 0:
                    if pflags & 0x10:
                        out[flag_pos] = pflags & ~0x10
                        patched_exports.append(
                            dict(export=cname, flag_offset=flag_pos, old_flags=pflags, new_flags=out[flag_pos])
                        )

        if not patched_exports:
            continue

        patched = bytes(out)
        if len(patched) != len(raw):
            raise ValueError('In-place CharShow BP patch changed byte length')

        verify = _parse_zen(patched)
        for rec in patched_exports:
            if patched[rec['flag_offset']] & 0x10:
                raise ValueError(f"bDisablePostProcessBlueprint still set on {rec['export']}")

        report = dict(
            package=verify['pkg'],
            is_umap=False,
            mesh=mesh_pkg,
            patched_exports=patched_exports,
            source_sha256=hashlib.sha256(raw).hexdigest(),
            patched_sha256=hashlib.sha256(patched).hexdigest(),
        )
        results.append((verify['pkg'], patched, verify['packages'], report))

    return results
