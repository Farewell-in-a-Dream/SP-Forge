# SPDX-License-Identifier: GPL-3.0-or-later
"""In-place ZenPackage patchers for Silver Palace CharShow maps (4A) and CharShow BPs (4B).

Boundary 4A: Clears conflicting OverrideMaterials entries in CharShow_<Hero>_Role.umap
             without altering package length, header, import or export tables.
Boundary 4B: Clears bDisablePostProcessBlueprint (BoolProperty flag 0x10 -> 0x00)
             in BP_*_CharShow body components so ABP_CloakHost executes in CharShow/Team views.
"""
from __future__ import annotations

import hashlib
import re
import struct

import game_iostore

_HERO_RE = re.compile(r'^/Game/ArtRes/CharRes/Hero/([A-Z0-9_-]+)/', re.IGNORECASE)
_BODY_PKG_RE = re.compile(r'^/Game/ArtRes/CharRes/(Hero|Boss|NPC)/([A-Z0-9_-]+)/', re.IGNORECASE)
_BODY_RE = re.compile(r'(?:^|_)Body[0-9]*$', re.IGNORECASE)
_COMPONENT_SUFFIX = r'(?:_GEN_VARIABLE|_INST|_Component)?(?:_[0-9]+)?'
_MESH_FIELDS = ('SkeletalMesh', 'SkinnedAsset')
_CHARSHOW_BP_PREFIX = '/Game/ArtRes/LevelSequenceRes/CharShow/BP_CharShow/'
_STATIC_PP_PREFIXES = (
    '/Game/ArtRes/LevelSequenceRes/CharShow/BP_CharShow/',
    '/Game/ArtRes/Ultimate/',
    '/Game/ArtRes/GaCha/',
    '/Game/ArtRes/LevelSequenceRes/GaCha/',
    '/Game/ArtRes/SeqRes/',
    '/Game/InteractableObjectActor/',
)
_PKG_CONTAINS_MAP = 0x00020000
_CANDIDATE_LEAF_PREFIXES = ('BP_', 'ULTIMATE_', 'GACHA_', 'CHARSHOW_', 'LV_', 'L_')
_NULL_OBJECT_INDEX = (1 << 64) - 1
_SLOT_STEM_RE = re.compile(
    r'(?:^|_)(Skin\d+_[A-Z0-9]+|Body\d+_[A-Z0-9]+|Duct\d+_[A-Z0-9]+|Glass\d+_[A-Z0-9]+|'
    r'Mask\d+_[A-Z0-9]+|Saw\d+_[A-Z0-9]+|Shoes\d+_[A-Z0-9]+|Equip\d+_[A-Z0-9]+|Pistol\d+_[A-Z0-9]+)',
    re.IGNORECASE,
)


def _target_body(plan: dict) -> tuple[str, str] | None:
    """Static post-process patching applies to Hero, Boss, and NPC body meshes."""
    if plan.get('hair_profile') or plan.get('accessory_profile'):
        return None
    package = str(plan.get('package') or '')
    match = _BODY_PKG_RE.match(package)
    if not match or not re.fullmatch(r'/Game(?:/[A-Z0-9_-]+)+', package, re.IGNORECASE):
        return None
    category, owner = match.group(1), match.group(2)
    leaf = package.rsplit('/', 1)[-1]
    if not _BODY_RE.search(leaf) or str(plan.get('object', leaf)).casefold() != leaf.casefold():
        return None
    if category.casefold() == 'hero' and str(plan.get('character') or owner).casefold() != owner.casefold():
        return None
    return owner, package


def _hero_body(plan: dict) -> tuple[str, str] | None:
    """CharShow applies only to an actual Hero Body mesh package."""
    if plan.get('hair_profile') or plan.get('accessory_profile'):
        return None
    package = str(plan.get('package') or '')
    match = _HERO_RE.match(package)
    if not match or not re.fullmatch(r'/Game(?:/[A-Z0-9_-]+)+', package, re.IGNORECASE):
        return None
    hero = match.group(1)
    leaf = package.rsplit('/', 1)[-1]
    if (not _BODY_RE.search(leaf)
            or str(plan.get('object', leaf)).casefold() != leaf.casefold()
            or str(plan.get('character') or hero).casefold() != hero.casefold()):
        return None
    return hero, package


def _parse_zen(data: bytes):
    """Parse minimal UE 5.4 versioned tagged ZenPackage header, names, imports, exports."""
    def u32(at: int) -> int:
        return struct.unpack_from('<I', data, at)[0]

    def read_names(at: int) -> list[str]:
        if at + 8 > header:
            raise ValueError('Truncated name batch')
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
            if p + ln > end:
                raise ValueError('Truncated name string')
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
        and (imports - h[6]) % 8 == 0
        and (exports - imports) % 8 == 0
        and (stop - exports) % 72 == 0
    ):
        raise ValueError('Unsupported ZenPackage layout')

    ns = read_names(72 + 20 * u32(68))
    packages = read_names(h[12]) if u32(h[12]) else []

    def fname(at: int) -> str:
        idx, num = struct.unpack_from('<II', data, at)
        if idx >= len(ns):
            raise ValueError('Invalid name index')
        return ns[idx] + (f'_{num - 1}' if num else '')

    def export_entry(index: int) -> int:
        if not 0 <= index < (stop - exports) // 72:
            raise ValueError('Invalid export index')
        return exports + index * 72

    def export_info(index: int) -> tuple[str, int, int]:
        ep = export_entry(index)
        off, ln = struct.unpack_from('<QQ', data, ep)
        s = header + off
        if s + ln > len(data):
            raise ValueError('Export out of bounds')
        return fname(ep + 16), s, s + ln

    def package_template(index: int) -> tuple[str, int] | None:
        (template,) = struct.unpack_from('<Q', data, export_entry(index) + 48)
        if template == _NULL_OBJECT_INDEX or template >> 62 == 1:
            return None
        if template >> 62 != 2:
            raise ValueError('Unsupported CharShow component template index')
        pkg_index = (template >> 32) & 0x3FFFFFFF
        hash_index = template & 0xFFFFFFFF
        hash_pos = h[6] + hash_index * 8
        if pkg_index >= len(packages) or hash_pos + 8 > imports:
            raise ValueError('Invalid CharShow imported template index')
        package = packages[pkg_index]
        (public_hash,) = struct.unpack_from('<Q', data, hash_pos)
        if not public_hash or sum(imp.casefold() == package.casefold() for imp in packages) != 1:
            raise ValueError('Ambiguous CharShow imported template')
        return package, public_hash

    def public_export_hash(index: int) -> int:
        return struct.unpack_from('<Q', data, export_entry(index) + 56)[0]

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
            pkg_index = hi & 0x3FFFFFFF
            if (hi >> 30) != 2 or pkg_index >= len(packages):
                return '', ''
            pkg = packages[pkg_index]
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
        'pkg': fname(8),
        'header': header,
        'imports': imports,
        'exports': exports,
        'stop': stop,
        'export_count': (stop - exports) // 72,
        'names': ns,
        'packages': packages,
        'export_info': export_info,
        'package_template': package_template,
        'public_export_hash': public_export_hash,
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


def _direct_body_binding(raw: bytes, zen: dict, props: list, mesh: str) -> bool | None:
    """None denotes an inherited mesh; False denotes an explicit nonmatching binding."""
    bindings = [prop for prop in props if prop[0] in _MESH_FIELDS]
    if not bindings:
        return None
    # An explicit null, different mesh, or unresolved binding takes precedence
    # over the component template and name. Negative indices are imported objects.
    for _key, types, at, plen, _pf, _fp in bindings:
        if types != ['ObjectProperty'] or plen != 4:
            return False
        (ref,) = struct.unpack_from('<i', raw, at)
        if ref >= 0 or zen['resolve_ref'](ref)[1].casefold() != mesh.casefold():
            return False
    return True


def _template_binds_target(store, cache: dict, template: tuple[str, int], mesh: str) -> bool:
    """Resolve a map's exact BP template by its imported public export hash."""
    package, public_hash = template
    pkg_low = package.casefold()
    if (not any(pkg_low.startswith(pref.casefold()) for pref in _STATIC_PP_PREFIXES)
            or not re.fullmatch(r'/Game(?:/[A-Z0-9_-]+)+', package, re.IGNORECASE)):
        return False
    if package not in cache:
        cache[package] = None
        try:
            raw = store.read_package(package)
            if raw:
                bp = _parse_zen(raw)
                if bp['pkg'].casefold() == package.casefold():
                    cache[package] = (raw, bp)
        except (OSError, ValueError, struct.error, IndexError):
            pass
    if cache[package] is None:
        return False
    raw, bp = cache[package]
    matches = [i for i in range(bp['export_count']) if bp['public_export_hash'](i) == public_hash]
    if len(matches) != 1:
        return False
    _, start, end = bp['export_info'](matches[0])
    props = list(bp['iter_props'](start, end))
    return _direct_body_binding(raw, bp, props, mesh) is True


def _binds_target_body(raw: bytes, zen: dict, index: int, name: str, props: list,
                       mesh: str, store=None, template_cache=None) -> bool:
    direct = _direct_body_binding(raw, zen, props, mesh)
    if direct is not None:
        return direct
    if store is not None:
        template = zen['package_template'](index)
        if template is not None:
            # An unresolved explicit template must not fall through to name matching.
            return _template_binds_target(store, template_cache, template, mesh)

    leaf = mesh.rsplit('/', 1)[-1]
    if (not leaf.casefold().startswith('sk_')
            or not re.fullmatch(re.escape(leaf) + _COMPONENT_SUFFIX, name, re.IGNORECASE)):
        return False
    # Two imported packages can contain meshes with the same leaf. A component
    # name alone cannot distinguish them, even if one matches this plan.
    candidates = {
        imp.casefold() for imp in zen['packages']
        if imp.rsplit('/', 1)[-1].casefold() == leaf.casefold()
    }
    return candidates == {mesh.casefold()}


def _body_components(raw: bytes, zen: dict, mesh: str, required_property: str,
                     store=None, template_cache=None):
    for i in range(zen['export_count']):
        try:
            name, s, e = zen['export_info'](i)
            props = list(zen['iter_props'](s, e))
            if (any(prop[0] == required_property for prop in props)
                    and _binds_target_body(raw, zen, i, name, props, mesh, store, template_cache)):
                yield i, name, props
        except (ValueError, struct.error, IndexError):
            # A map can also contain exports with unsupported/native serialization.
            # Skip any export whose complete property list could not be validated.
            continue


def _override_items(raw: bytes, props: list):
    for key, types, at, plen, _pf, _fp in props:
        if key != 'OverrideMaterials' or types != ['ArrayProperty', 'ObjectProperty'] or plen < 4:
            continue
        (cnt,) = struct.unpack_from('<I', raw, at)
        if plen != 4 + cnt * 4:
            continue
        for idx in range(cnt):
            pos = at + 4 + idx * 4
            (ref,) = struct.unpack_from('<i', raw, pos)
            yield idx, pos, ref


def patch_charshow_map(
    plan: dict,
    store: game_iostore.GameIoStore | None = None,
    engine=None,
):
    """Boundary 4A: Clear conflicting OverrideMaterials in CharShow_<Hero>_Role.umap.

    Returns (package_path, patched_bytes, imported_packages, report) or None if no conflict.
    """
    target = _hero_body(plan)
    if target is None:
        return None
    hero, mesh_pkg = target
    slots = plan.get('slots') or ()
    if not slots:
        return None
    native_slots = int(plan.get('native_slots', plan.get('original_slots', len(slots))))
    if not 0 <= native_slots <= len(slots):
        raise ValueError('Invalid CharShow native slot count')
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
    except (ValueError, struct.error, IndexError):
        return None
    if zen['pkg'].casefold() != map_pkg.casefold() or 'OverrideMaterials' not in zen['names']:
        return None

    out = bytearray(raw)
    cleared_records: list[dict] = []
    template_cache: dict = {}

    for i, cname, props in _body_components(raw, zen, mesh_pkg, 'OverrideMaterials', store, template_cache):
        for idx, pos, ref in _override_items(raw, props):
            if ref == 0 or idx >= len(slots):
                continue
            slot_info = slots[idx]
            if isinstance(slot_info, dict) and slot_info.get('placeholder'):
                continue
            try:
                label, opkg = zen['resolve_ref'](ref)
            except (ValueError, struct.error, IndexError):
                label, opkg = '', ''
            reason = None
            if idx >= native_slots:
                reason = 'added_slot'
            elif isinstance(slot_info, dict):
                mat_pkg = str(slot_info.get('material') or '')
                slot_name = str(slot_info.get('slot') or '')
                if mat_pkg.casefold().startswith('/game/spforge/'):
                    reason = 'custom_material'
                elif opkg and mat_pkg and mat_pkg.casefold() != opkg.casefold():
                    reason = 'material_mismatch'
                elif slot_name and not _stems_compatible(slot_name, label, opkg):
                    reason = 'stem_mismatch'
            if reason:
                struct.pack_into('<i', out, pos, 0)
                cleared_records.append(dict(
                    component=cname, export_index=i, mesh=mesh_pkg, index=idx,
                    offset=pos, old_ref=ref, old_override=label, reason=reason,
                ))

    if not cleared_records:
        return None

    patched = bytes(out)
    if len(patched) != len(raw):
        raise ValueError('In-place CharShow map patch changed byte length')

    verify = _parse_zen(patched)
    cleared_indices = sorted({r['index'] for r in cleared_records})
    unverified = {(r['export_index'], r['component'], r['index'], r['offset']) for r in cleared_records}
    for i, cname, props in _body_components(patched, verify, mesh_pkg, 'OverrideMaterials', store, template_cache):
        for idx, pos, ref in _override_items(patched, props):
            if ref == 0:
                unverified.discard((i, cname, idx, pos))
    if unverified or verify['pkg'] != zen['pkg'] or verify['packages'] != zen['packages']:
        raise ValueError('Failed to verify all patched CharShow components')

    components = list(dict.fromkeys(r['component'] for r in cleared_records))
    report = dict(
        package=verify['pkg'],
        is_umap=True,
        mesh=mesh_pkg,
        meshes=[mesh_pkg],
        component=components[0],
        components=components,
        cleared_indices=cleared_indices,
        cleared=cleared_records,
        source_sha256=hashlib.sha256(raw).hexdigest(),
        patched_sha256=hashlib.sha256(patched).hexdigest(),
    )
    return verify['pkg'], patched, verify['packages'], report


def _is_pp_candidate_path(pkg: str) -> bool:
    if not pkg.isascii():
        return False
    low = pkg.lower()
    leaf_up = pkg.rsplit('/', 1)[-1].upper()
    return (
        leaf_up.startswith(_CANDIDATE_LEAF_PREFIXES)
        or '/level/' in low
        or '/bp/' in low
        or '/bp_char/' in low
    )


def _get_pp_candidates(store: game_iostore.GameIoStore) -> list[str]:
    cached = getattr(store, '_sp_pp_candidates_cache', None)
    if cached is not None:
        return cached
    seen: set[str] = set()
    out: list[str] = []
    for pref in _STATIC_PP_PREFIXES:
        for pkg in store.list_packages(pref):
            if pkg not in seen and _is_pp_candidate_path(pkg):
                seen.add(pkg)
                out.append(pkg)
    try:
        setattr(store, '_sp_pp_candidates_cache', out)
    except Exception:
        pass
    return out


def patch_charshow_bps(
    plan: dict,
    store: game_iostore.GameIoStore | None = None,
    engine=None,
) -> list[tuple[str, bytes, list[str], dict]]:
    """Boundary 4B: Clear bDisablePostProcessBlueprint in CharShow/Ultimate/GaCha/SeqRes/Interactable assets.

    Covers both direct Blueprints (.uasset) and Level maps (.umap) under _STATIC_PP_PREFIXES,
    clearing ONLY exports that bind the target body mesh.
    Returns list of (package_path, patched_bytes, imported_packages, report).
    """
    target = _target_body(plan)
    if target is None:
        return []
    _owner, mesh_pkg = target
    if store is None:
        store = game_iostore.open_default(engine=engine)
    if store is None:
        return []

    mesh_low = mesh_pkg.lower()
    bp_candidates = _get_pp_candidates(store)
    template_cache: dict = {}
    results: list[tuple[str, bytes, list[str], dict]] = []

    for bp_pkg in bp_candidates:
        try:
            raw = store.read_package(bp_pkg)
        except Exception:
            continue
        if not raw or b'bDisablePostProcessBlueprint' not in raw:
            continue
        try:
            zen = _parse_zen(raw)
        except (ValueError, struct.error, IndexError):
            continue
        if (zen['pkg'].casefold() != bp_pkg.casefold()
                or 'bDisablePostProcessBlueprint' not in zen['names']):
            continue
        is_umap = bool(struct.unpack_from('<13I', raw)[4] & _PKG_CONTAINS_MAP)
        direct_import = any(imp.lower() == mesh_low for imp in zen['packages'])
        if not direct_import and not is_umap:
            continue

        out = bytearray(raw)
        patched_exports: list[dict] = []

        for i, cname, props in _body_components(
            raw, zen, mesh_pkg, 'bDisablePostProcessBlueprint',
            store=store if is_umap else None,
            template_cache=template_cache if is_umap else None,
        ):
            for key, types, _at, plen, pflags, flag_pos in props:
                if key == 'bDisablePostProcessBlueprint' and types == ['BoolProperty'] and plen == 0:
                    if pflags & 0x10:
                        out[flag_pos] = pflags & ~0x10
                        patched_exports.append(
                            dict(export=cname, export_index=i, mesh=mesh_pkg, flag_offset=flag_pos,
                                 old_flags=pflags, new_flags=out[flag_pos])
                        )

        if not patched_exports:
            continue

        patched = bytes(out)
        if len(patched) != len(raw):
            raise ValueError('In-place CharShow BP patch changed byte length')

        verify = _parse_zen(patched)
        unverified = {(r['export_index'], r['export'], r['flag_offset'], r['new_flags']) for r in patched_exports}
        for i, cname, props in _body_components(
            patched, verify, mesh_pkg, 'bDisablePostProcessBlueprint',
            store=store if is_umap else None,
            template_cache=template_cache if is_umap else None,
        ):
            for key, types, _at, plen, pflags, flag_pos in props:
                if key == 'bDisablePostProcessBlueprint' and types == ['BoolProperty'] and plen == 0:
                    unverified.discard((i, cname, flag_pos, pflags))
        if unverified or verify['pkg'] != zen['pkg'] or verify['packages'] != zen['packages']:
            raise ValueError('Failed to verify all patched CharShow BP exports')

        report = dict(
            package=verify['pkg'],
            is_umap=is_umap,
            mesh=mesh_pkg,
            meshes=[mesh_pkg],
            patched_exports=patched_exports,
            source_sha256=hashlib.sha256(raw).hexdigest(),
            patched_sha256=hashlib.sha256(patched).hexdigest(),
        )
        results.append((verify['pkg'], patched, verify['packages'], report))

    return results


_Patch = tuple[bytes, list[str], dict]
_Edits = dict[int, tuple[bytes, bytes]]


def _apply_edits(raw: bytes, edits: _Edits, *, reverse=False) -> bytes:
    out = bytearray(raw)
    last_end = 0
    for offset, (old, new) in sorted(edits.items()):
        before, after = (new, old) if reverse else (old, new)
        end = offset + len(before)
        if offset < last_end or end > len(raw) or raw[offset:end] != before:
            raise ValueError('Invalid or overlapping CharShow patch offsets')
        out[offset:end] = after
        last_end = end
    return bytes(out)


def _is_override_report(report: dict) -> bool:
    has_cleared = 'cleared' in report
    has_flags = 'patched_exports' in report
    if has_cleared == has_flags:
        raise ValueError('Invalid CharShow patch report')
    return has_cleared


def _checked_patch(payload: bytes, report: dict) -> tuple[bytes, _Edits]:
    """Recover the exact source and permitted edits from a generated report."""
    edits: _Edits = {}
    try:
        is_map = report['is_umap']
        if type(is_map) is not bool:
            raise ValueError('Invalid CharShow patch type')
        is_override = _is_override_report(report)
        for record in report['cleared' if is_override else 'patched_exports']:
            if is_override:
                offset = record['offset']
                old = struct.pack('<i', record['old_ref'])
                new = bytes(4)
                if old == new:
                    raise ValueError('CharShow map edit did not clear a reference')
            else:
                offset = record['flag_offset']
                old = bytes([record['old_flags']])
                new = bytes([record['new_flags']])
                if not (old[0] & 0x10) or new[0] != (old[0] & ~0x10):
                    raise ValueError('CharShow BP edit changed unexpected flag bits')
            if type(offset) is not int or offset < 0:
                raise ValueError('Invalid CharShow patch offset')
            change = (old, new)
            if offset in edits and edits[offset] != change:
                raise ValueError('Conflicting CharShow edits at the same offset')
            edits[offset] = change
    except (KeyError, TypeError, struct.error) as exc:
        raise ValueError('Invalid CharShow patch report') from exc

    raw = _apply_edits(payload, edits, reverse=True)
    if (not edits or report.get('patched_sha256') != hashlib.sha256(payload).hexdigest()
            or report.get('source_sha256') != hashlib.sha256(raw).hexdigest()):
        raise ValueError('CharShow patch does not reproduce its reported source')
    return raw, edits


def merge_charshow_patches(previous: _Patch | None, incoming: _Patch) -> _Patch:
    """Combine independently cleared fields in the same original CharShow package.

    Each patch is (payload, imported_packages, report). The reports identify
    exactly which references or BoolProperty bits may be cleared. Source bytes,
    hashes and dependencies must agree, and both sets of edits must be compatible.
    """
    data, imports, report = incoming
    raw, edits = _checked_patch(data, report)
    if previous is None:
        return incoming

    previous_data, previous_imports, previous_report = previous
    previous_raw, combined = _checked_patch(previous_data, previous_report)
    is_override = _is_override_report(report)
    if (previous_report['package'] != report['package']
            or previous_report['is_umap'] != report['is_umap']
            or _is_override_report(previous_report) != is_override
            or previous_imports != imports or previous_raw != raw):
        raise ValueError('CharShow patches do not share the same original package and dependencies')

    for offset, change in edits.items():
        if offset in combined and combined[offset] != change:
            raise ValueError('Conflicting CharShow edits at the same offset')
        combined[offset] = change
    patched = _apply_edits(raw, combined)

    record_field = 'cleared' if is_override else 'patched_exports'
    offset_field = 'offset' if is_override else 'flag_offset'
    records: list[dict] = []
    for record in previous_report[record_field] + report[record_field]:
        if record not in records:
            records.append(dict(record))
    records.sort(key=lambda record: (record[offset_field], record['mesh'], record.get('reason', '')))
    meshes = list(dict.fromkeys(r['mesh'] for r in records))
    merged_report = dict(previous_report)
    merged_report.update(mesh=meshes[0], meshes=meshes,
                         patched_sha256=hashlib.sha256(patched).hexdigest())
    merged_report[record_field] = records
    if is_override:
        components = list(dict.fromkeys(r['component'] for r in records))
        merged_report.update(component=components[0], components=components,
                             cleared_indices=sorted({r['index'] for r in records}))

    return patched, list(imports), merged_report
