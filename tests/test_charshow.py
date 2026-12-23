# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline CharShow regression tests using synthetic tagged ZenPackage exports."""

import copy
import hashlib
import importlib.util
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


def _default_store(**_unused):
    raise AssertionError('Offline tests must not open a game store')


_path = Path(__file__).resolve().parents[1] / 'sp_editable_import/pipeline/charshow_patch.py'
_spec = importlib.util.spec_from_file_location('charshow_patch_test_module', _path)
charshow = importlib.util.module_from_spec(_spec)
with patch.dict(sys.modules, {'game_iostore': SimpleNamespace(GameIoStore=object, open_default=_default_store)}):
    _spec.loader.exec_module(charshow)


HERO = 'Example'
ROOT = f'/Game/ArtRes/CharRes/Hero/{HERO}'
BODY = ROOT + '/Default/Role/Meshes/SK_ExampleDefault_C_Body01'
STATE = ROOT + '/Default/Role/Meshes/SK_ExampleDefault_C_State01_Body01'
OTHER_BODY = ROOT + '/Alternate/Role/Meshes/SK_ExampleDefault_C_Body01'
HAT = ROOT + '/Default/Role/Meshes/SK_ExampleDefault_C_Hat01'
HAIR = ROOT + '/Default/Role/Meshes/SK_ExampleDefault_C_Hair01'
MATERIAL = ROOT + '/Default/Role/Materials/MI_ExampleDefault_Body01_A01'
OTHER_MATERIAL = ROOT + '/Alternate/Role/Materials/MI_ExampleDefault_Body01_A01'
CUSTOM_MATERIAL = '/Game/SPForge/Example/CustomMaterial'
MAP = f'/Game/ArtRes/LevelSequenceRes/CharShow/{HERO}/Level/CharShow_{HERO}_Role'
BP = f'/Game/ArtRes/LevelSequenceRes/CharShow/BP_CharShow/BP_{HERO}_CharShow'
LEAF = BODY.rsplit('/', 1)[-1]


def _plan(mesh=BODY, slots=None, native=None, **extra):
    slots = [dict(slot='Body01_A01', material=CUSTOM_MATERIAL)] if slots is None else slots
    return dict(character=HERO, package=mesh, object=mesh.rsplit('/', 1)[-1],
                slots=slots, native_slots=len(slots) if native is None else native, **extra)


def _mesh(ref, key='SkeletalMesh'):
    return key, ['ObjectProperty'], struct.pack('<i', ref), 0


def _overrides(*refs):
    return 'OverrideMaterials', ['ArrayProperty', 'ObjectProperty'], struct.pack('<I' + 'i' * len(refs), len(refs), *refs), 0


def _disabled(flags=0x10):
    return 'bDisablePostProcessBlueprint', ['BoolProperty'], b'', flags


def _name_batch(names):
    encoded = [name.encode('utf-8') for name in names]
    return (struct.pack('<IIQ', len(encoded), sum(map(len, encoded)), 0)
            + bytes(8 * len(encoded))
            + b''.join(struct.pack('>H', len(value)) for value in encoded)
            + b''.join(encoded))


def _zen(package, imports, exports, *, imported_hashes=None, templates=None, export_hashes=None, package_flags=0):
    """Write a minimal valid header and tagged payloads for the patcher's parser."""
    names = [package, 'None']
    for name, props in exports:
        names.append(name)
        for key, types, _, _ in props or ():
            names.extend([key, *types])
    names = list(dict.fromkeys(names))

    def fname(name):
        return struct.pack('<II', names.index(name), 0)

    def serialize(props):
        if props is None:
            return b'\xff'  # Simulate a native/unrecognized export alongside the components.
        data = bytearray(b'\0')
        for key, types, value, flags in props:
            data += fname(key)
            for i, kind in enumerate(types):
                data += fname(kind) + struct.pack('<I', int(i + 1 < len(types)))
            data += struct.pack('<IB', len(value), flags)
            data += bytes((4 if flags & 1 else 0) + (16 if flags & 2 else 0))
            data += value
        return bytes(data + fname('None'))

    header = bytearray(72) + _name_batch(names)
    hashes_at = len(header)
    imported_hashes = [0] * len(imports) if imported_hashes is None else imported_hashes
    header += b''.join(struct.pack('<Q', public_hash) for public_hash in imported_hashes)
    imports_at = len(header)
    for i, _ in enumerate(imports):
        header += struct.pack('<II', i, 0x80000000 | i)
    exports_at = len(header)
    payload = bytearray()
    for i, (name, props) in enumerate(exports):
        serial = serialize(props)
        entry = bytearray(struct.pack('<QQII', len(payload), len(serial), names.index(name), 0) + bytes(48))
        template = (templates or {}).get(i, (1 << 64) - 1)
        struct.pack_into('<QQ', entry, 48, template, (export_hashes or {}).get(i, 0))
        header += entry
        payload += serial
    stop = len(header)
    header += _name_batch(imports)
    struct.pack_into('<13I', header, 0, 1, len(header), 0, 0, package_flags, 0,
                     hashes_at, imports_at, exports_at, stop, stop, stop, stop)
    return bytes(header + payload + bytes.fromhex('c1832a9e'))


def _template(package_index, hash_index):
    return (2 << 62) | (package_index << 32) | hash_index


class FakeStore:
    def __init__(self, packages):
        self.packages = packages
        self.reads = []
        self.listed = []

    def read_package(self, package):
        self.reads.append(package)
        return self.packages.get(package)

    def list_packages(self, prefix):
        self.listed.append(prefix)
        return [package for package in self.packages if package.startswith(prefix)]


def _properties(raw, index):
    parsed = charshow._parse_zen(raw)
    _, start, end = parsed['export_info'](index)
    return list(parsed['iter_props'](start, end))


def _refs(raw, index):
    prop = next(row for row in _properties(raw, index) if row[0] == 'OverrideMaterials')
    count = struct.unpack_from('<I', raw, prop[2])[0]
    return struct.unpack_from('<' + 'i' * count, raw, prop[2] + 4)


def _flags(raw, index):
    prop = next(row for row in _properties(raw, index) if row[0] == 'bDisablePostProcessBlueprint')
    return prop[4]


class CharShowTests(unittest.TestCase):
    def test_non_body_plans_are_ignored_before_store_access(self):
        store = FakeStore({MAP: _zen(MAP, [BODY, MATERIAL], [(LEAF, [_overrides(-2)])])})
        for plan in (_plan(HAT), _plan(HAT, accessory_profile={'sampling': None}), _plan(HAIR),
                     _plan(BODY, accessory_profile={'sampling': None})):
            with self.subTest(package=plan['package']):
                self.assertIsNone(charshow.patch_charshow_map(plan, store=store))
                self.assertEqual(charshow.patch_charshow_bps(plan, store=store), [])
        plan = _plan()
        plan['object'] = HAT.rsplit('/', 1)[-1]
        self.assertIsNone(charshow.patch_charshow_map(plan, store=store))
        self.assertEqual(store.reads, [])
        self.assertEqual(store.listed, [])

    def test_map_targets_exact_mesh_and_checks_all_modified_components(self):
        imports = [BODY, STATE, HAT, MATERIAL, OTHER_MATERIAL]
        slots = [dict(slot='Body01_A01', material=MATERIAL),
                 dict(slot='Body01_A01', material=MATERIAL),
                 dict(slot='Body01_A01', material=CUSTOM_MATERIAL, placeholder=True),
                 dict(slot='Body01_A01', material=CUSTOM_MATERIAL),
                 dict(slot='NewPart', material=MATERIAL)]
        before = (-4, -5, -4, -4, -4, -4)
        after = (-4, 0, -4, 0, 0, -4)
        raw = _zen(MAP, imports, [
            (LEAF, [_mesh(-2), _overrides(*before)]),  # Exact name, wrong bound mesh.
            ('MeshComponent', [_mesh(-1, 'SkinnedAsset'), _overrides(*before)]),
            (LEAF + '_GEN_VARIABLE_2', [_overrides(-4, -5)]),  # Inherited, unique full package.
            (LEAF + '_INST', [_mesh(-1), _overrides(-4, -5, -4, -4)]),
            (LEAF + '_Hat01', [_overrides(*before)]),
            (LEAF + '_3', [_mesh(0), _overrides(*before)]),
            ('HatComponent', [_mesh(-3), _overrides(*before)]),
            ('OtherExport', None),
        ])
        package, patched, deps, report = charshow.patch_charshow_map(_plan(slots=slots, native=4), FakeStore({MAP: raw}))
        self.assertEqual(package, MAP)
        self.assertEqual(deps, imports)
        self.assertEqual(len(patched), len(raw))
        header = charshow._parse_zen(raw)['header']
        self.assertEqual(patched[:header], raw[:header])
        for index in (0, 4, 5, 6):
            self.assertEqual(_refs(patched, index), before)
        self.assertEqual(_refs(patched, 1), after)
        self.assertEqual(_refs(patched, 2), (-4, 0))
        self.assertEqual(_refs(patched, 3), (-4, 0, -4, 0))
        self.assertEqual(report['cleared_indices'], [1, 3, 4])
        self.assertEqual(set(report['components']), {'MeshComponent', LEAF + '_GEN_VARIABLE_2', LEAF + '_INST'})
        self.assertEqual({r['reason'] for r in report['cleared']}, {'added_slot', 'custom_material', 'material_mismatch'})
        self.assertEqual(report['patched_sha256'], hashlib.sha256(patched).hexdigest())

    def test_map_inherited_binding_requires_unique_matching_import(self):
        imports = [BODY, OTHER_BODY, MATERIAL]
        raw = _zen(MAP, imports, [
            (LEAF + '_GEN_VARIABLE', [_overrides(-3)]),  # Same leaf is imported from two packages.
            (LEAF, [_mesh(-2), _overrides(-3)]),
            ('BodyComponent', [_mesh(-1), _overrides(-3)]),
        ])
        _, patched, _, _ = charshow.patch_charshow_map(_plan(), FakeStore({MAP: raw}))
        self.assertEqual([_refs(patched, i) for i in range(3)], [(-3,), (-3,), (0,)])

        raw = _zen(MAP, [OTHER_BODY, MATERIAL], [(LEAF, [_overrides(-2)])])
        self.assertIsNone(charshow.patch_charshow_map(_plan(), FakeStore({MAP: raw})))

    def test_map_resolves_inherited_bp_template_through_public_export_hash(self):
        # The map has a differently named instance of the Body template and never
        # imports the mesh itself. Hash-table order need not match BP export order.
        instance = LEAF.replace('_C_', '_U_')
        target_hash, state_hash, hat_hash, unbound_hash, missing_hash = (0xB01, 0xB02, 0xA01, 0xB03, 0xFFFF)
        bp_raw = _zen(BP, [BODY, STATE, HAT], [
            (LEAF + '_GEN_VARIABLE', [_mesh(-2)]),
            (instance + '_GEN_VARIABLE', [_mesh(-1), _mesh(-1, 'SkinnedAsset')]),
            ('Hat_GEN_VARIABLE', [_mesh(-3)]),
            (LEAF + '_GEN_VARIABLE_2', []),
        ], export_hashes={0: state_hash, 1: target_hash, 2: hat_hash, 3: unbound_hash})
        raw = _zen(MAP, [BP, MATERIAL], [
            (instance, [_overrides(-2)]),
            (LEAF, [_overrides(-2)]),
            (LEAF + '_2', [_overrides(-2)]),
            (LEAF + '_3', [_overrides(-2)]),
            (LEAF + '_4', [_overrides(-2)]),
        ], imported_hashes=[state_hash, target_hash, hat_hash, unbound_hash, missing_hash],
            templates={0: _template(0, 1), 1: _template(0, 0), 2: _template(0, 2),
                       3: _template(0, 3), 4: _template(0, 4)})
        store = FakeStore({MAP: raw, BP: bp_raw})
        first = charshow.patch_charshow_map(_plan(), store)
        self.assertEqual(first[2], [BP, MATERIAL])
        self.assertEqual([_refs(first[1], i) for i in range(5)], [(0,), (-2,), (-2,), (-2,), (-2,)])
        self.assertEqual(first[3]['component'], instance)
        self.assertEqual(store.reads.count(BP), 1)

        second = charshow.patch_charshow_map(_plan(STATE), store)
        merged, deps, report = charshow.merge_charshow_patches(first[1:], second[1:])
        self.assertEqual(deps, [BP, MATERIAL])
        self.assertEqual([_refs(merged, i) for i in range(5)], [(0,), (0,), (-2,), (-2,), (-2,)])
        self.assertEqual(report['meshes'], [BODY, STATE])

    def test_map_explicit_binding_takes_precedence_over_any_template(self):
        public_hash = 0xABC
        bp_raw = _zen(BP, [BODY], [(LEAF + '_GEN_VARIABLE', [_mesh(-1)])], export_hashes={0: public_hash})
        imports = [BP, BODY, STATE, MATERIAL]
        raw = _zen(MAP, imports, [
            (LEAF, [_mesh(-3), _overrides(-4)]),
            (LEAF + '_1', [_mesh(0), _overrides(-4)]),
            ('ActualBodyComponent', [_mesh(-2), _overrides(-4)]),
            (LEAF + '_2', [_overrides(-4)]),
            (LEAF + '_3', [_overrides(-4)]),
            (LEAF + '_4', [_overrides(-4)]),
        ], imported_hashes=[public_hash], templates={0: _template(0, 0), 1: _template(0, 0),
            2: _template(123, 456), 3: _template(0, 123), 4: _template(123, 0), 5: 0})
        _, patched, _, _ = charshow.patch_charshow_map(_plan(), FakeStore({MAP: raw, BP: bp_raw}))
        self.assertEqual([_refs(patched, i) for i in range(6)], [(-4,), (-4,), (0,), (-4,), (-4,), (-4,)])

    def test_map_rejects_missing_ambiguous_or_unrelated_bp_templates(self):
        public_hash = 0xABC
        duplicate_hash_bp = _zen(BP, [BODY, STATE], [
            (LEAF + '_GEN_VARIABLE', [_mesh(-1)]), ('AnotherComponent', [_mesh(-2)]),
        ], export_hashes={0: public_hash, 1: public_hash})
        wrong_identity_bp = _zen(BP + '_Other', [BODY], [(LEAF, [_mesh(-1)])], export_hashes={0: public_hash})
        no_binding_bp = _zen(BP, [BODY], [(LEAF + '_GEN_VARIABLE', [])], export_hashes={0: public_hash})
        unrelated_bp = '/Game/SomeOtherBlueprint'
        unrelated_raw = _zen(unrelated_bp, [BODY], [(LEAF, [_mesh(-1)])], export_hashes={0: public_hash})
        for bp_package, bp_raw in ((BP, None), (BP, duplicate_hash_bp), (BP, wrong_identity_bp),
                                   (BP, no_binding_bp), (unrelated_bp, unrelated_raw)):
            with self.subTest(bp=bp_package, raw=bp_raw is not None):
                # The direct import and matching instance name must not rescue a bad
                # explicit template link.
                raw = _zen(MAP, [bp_package, BODY, MATERIAL], [(LEAF, [_overrides(-3)])],
                           imported_hashes=[public_hash], templates={0: _template(0, 0)})
                store = FakeStore({MAP: raw, bp_package: bp_raw})
                self.assertIsNone(charshow.patch_charshow_map(_plan(), store))

        raw = _zen(MAP, [BP, BP, BODY, MATERIAL], [(LEAF, [_overrides(-4)])],
                   imported_hashes=[public_hash], templates={0: _template(0, 0)})
        self.assertIsNone(charshow.patch_charshow_map(_plan(), FakeStore({MAP: raw, BP: no_binding_bp})))

    def test_map_same_material_and_placeholder_need_no_patch(self):
        # A local material instance resolving to the same imported parent remains valid.
        slots = [dict(slot='Body01_A01', material=MATERIAL),
                 dict(slot='Body01_A01', material=CUSTOM_MATERIAL, placeholder=True)]
        imports = [BODY, MATERIAL]
        raw = _zen(MAP, imports, [
            (LEAF, [_mesh(-1), _overrides(2, -2)]),
            ('LocalMaterial', [_mesh(-2, 'Parent')]),
        ])
        self.assertIsNone(charshow.patch_charshow_map(_plan(slots=slots), FakeStore({MAP: raw})))

    def test_blueprint_only_enables_matching_body_and_retains_other_bits(self):
        imports = [BODY, STATE, HAT]
        raw = _zen(BP, imports, [
            (LEAF, [_mesh(-2), _disabled()]),
            ('MeshComponent', [_mesh(-1, 'SkinnedAsset'), _disabled(0x19)]),
            (LEAF + '_GEN_VARIABLE', [_disabled()]),
            (LEAF + '_Hat01', [_disabled()]),
            (LEAF + '_2', [_mesh(0), _disabled()]),
            ('HatComponent', [_mesh(-3), _disabled()]),
            ('ConflictingMeshFields', [_mesh(-1), _mesh(-2, 'SkinnedAsset'), _disabled()]),
            (LEAF + '_INST', [_mesh(-1), _disabled(0x08)]),
        ])
        hits = charshow.patch_charshow_bps(_plan(), FakeStore({BP: raw}))
        self.assertEqual(len(hits), 1)
        package, patched, deps, report = hits[0]
        self.assertEqual(package, BP)
        self.assertEqual(deps, imports)
        self.assertEqual(len(patched), len(raw))
        self.assertEqual([_flags(patched, i) for i in range(8)], [0x10, 0x09, 0, 0x10, 0x10, 0x10, 0x10, 0x08])
        self.assertEqual([r['export_index'] for r in report['patched_exports']], [1, 2])

    def test_blueprint_inherited_binding_needs_unambiguous_import(self):
        raw = _zen(BP, [BODY, OTHER_BODY], [(LEAF + '_GEN_VARIABLE', [_disabled()])])
        self.assertEqual(charshow.patch_charshow_bps(_plan(), FakeStore({BP: raw})), [])

    def test_loaded_package_identity_must_match_requested_asset(self):
        store = FakeStore({MAP: _zen(MAP + '_Other', [BODY, MATERIAL], [(LEAF, [_mesh(-1), _overrides(-2)])]),
                           BP: _zen(BP + '_Other', [BODY], [(LEAF, [_mesh(-1), _disabled()])])})
        self.assertIsNone(charshow.patch_charshow_map(_plan(), store))
        self.assertEqual(charshow.patch_charshow_bps(_plan(), store), [])

    def test_merge_multiple_map_plans_preserves_edits_dependencies_and_report(self):
        imports = [BODY, STATE, MATERIAL]
        raw = _zen(MAP, imports, [
            (LEAF, [_mesh(-1), _overrides(-3)]),
            (STATE.rsplit('/', 1)[-1], [_mesh(-2), _overrides(-3)]),
        ])
        store = FakeStore({MAP: raw})
        first = charshow.patch_charshow_map(_plan(), store)[1:]
        second = charshow.patch_charshow_map(_plan(STATE), store)[1:]
        before = copy.deepcopy((first, second))
        self.assertEqual(charshow.merge_charshow_patches(None, first), first)
        merged = charshow.merge_charshow_patches(first, second)
        patched, deps, report = merged
        self.assertEqual(first, before[0])
        self.assertEqual(second, before[1])
        self.assertEqual(deps, imports)
        self.assertEqual([_refs(patched, i) for i in range(2)], [(0,), (0,)])
        self.assertEqual(report['meshes'], [BODY, STATE])
        self.assertEqual(report['cleared_indices'], [0])
        self.assertEqual(len(report['cleared']), 2)
        self.assertEqual(len(report['components']), 2)
        self.assertEqual(report['source_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(report['patched_sha256'], hashlib.sha256(patched).hexdigest())
        self.assertEqual(charshow.merge_charshow_patches(merged, first), merged)
        self.assertEqual(charshow.merge_charshow_patches(second, first), merged)

    def test_merge_multiple_bp_plans_preserves_edits_and_report(self):
        imports = [BODY, STATE]
        raw = _zen(BP, imports, [
            (LEAF, [_mesh(-1), _disabled(0x10)]),
            (STATE.rsplit('/', 1)[-1], [_mesh(-2), _disabled(0x18)]),
        ])
        store = FakeStore({BP: raw})
        first = charshow.patch_charshow_bps(_plan(), store)[0][1:]
        second = charshow.patch_charshow_bps(_plan(STATE), store)[0][1:]
        patched, deps, report = charshow.merge_charshow_patches(first, second)
        self.assertEqual(deps, imports)
        self.assertEqual([_flags(patched, i) for i in range(2)], [0x00, 0x08])
        self.assertEqual(report['meshes'], [BODY, STATE])
        self.assertEqual(len(report['patched_exports']), 2)
        self.assertEqual(report['source_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(report['patched_sha256'], hashlib.sha256(patched).hexdigest())

    def test_merge_rejects_different_sources_imports_and_unreported_edits(self):
        imports = [BODY, MATERIAL, OTHER_MATERIAL]
        raw = _zen(MAP, imports, [(LEAF, [_mesh(-1), _overrides(-2)])])
        other_raw = _zen(MAP, imports, [(LEAF, [_mesh(-1), _overrides(-3)])])
        first = charshow.patch_charshow_map(_plan(), FakeStore({MAP: raw}))[1:]
        other = charshow.patch_charshow_map(_plan(), FakeStore({MAP: other_raw}))[1:]
        with self.assertRaises(ValueError):
            charshow.merge_charshow_patches(first, other)
        with self.assertRaises(ValueError):
            charshow.merge_charshow_patches(first, (first[0], list(reversed(imports)), first[2]))
        corrupt = b'\x00' + first[0][1:]
        with self.assertRaises(ValueError):
            charshow.merge_charshow_patches(first, (corrupt, first[1], first[2]))

    def test_merge_rejects_partial_field_overlap_even_from_the_same_source(self):
        # Different OverrideMaterials entries are whole four-byte fields. An overlapping
        # record must therefore fail even when both patches independently recover the source.
        raw = bytes.fromhex('123456789abc')

        def make_patch(offset):
            changed = raw[:offset] + bytes(4) + raw[offset + 4:]
            record = dict(offset=offset, old_ref=struct.unpack_from('<i', raw, offset)[0],
                          mesh=BODY, index=0, component=LEAF, reason='custom_material')
            report = dict(package=MAP, is_umap=True, cleared=[record],
                          source_sha256=hashlib.sha256(raw).hexdigest(),
                          patched_sha256=hashlib.sha256(changed).hexdigest())
            return changed, [BODY], report

        with self.assertRaises(ValueError):
            charshow.merge_charshow_patches(make_patch(0), make_patch(2))

    def test_static_pp_prefixes_cover_ultimate_seqres_and_umap_flag_merge(self):
        ult_bp = f'/Game/ArtRes/Ultimate/BP_{HERO}_Ult'
        seq_map = f'/Game/ArtRes/SeqRes/Invite/L_{HERO}_Invite'
        interact_bp = f'/Game/InteractableObjectActor/BP_{HERO}_Seat'
        imports = [BODY, STATE]
        ult_raw = _zen(ult_bp, imports, [(LEAF, [_mesh(-1), _disabled(0x10)])])
        seq_raw = _zen(seq_map, imports, [
            (LEAF, [_mesh(-1), _disabled(0x10)]),
            (STATE.rsplit('/', 1)[-1], [_mesh(-2), _disabled(0x18)]),
        ], package_flags=charshow._PKG_CONTAINS_MAP)
        int_raw = _zen(interact_bp, imports, [(LEAF, [_mesh(-1), _disabled(0x10)])])
        store = FakeStore({ult_bp: ult_raw, seq_map: seq_raw, interact_bp: int_raw})
        hits = {pkg: (raw, deps, rep) for pkg, raw, deps, rep in charshow.patch_charshow_bps(_plan(), store)}
        self.assertEqual(set(hits), {ult_bp, seq_map, interact_bp})
        self.assertFalse(hits[ult_bp][2]['is_umap'])
        self.assertTrue(hits[seq_map][2]['is_umap'])
        self.assertFalse(hits[interact_bp][2]['is_umap'])
        self.assertEqual(_flags(hits[seq_map][0], 0), 0x00)
        self.assertEqual(_flags(hits[seq_map][0], 1), 0x18)

        # Merging two flag-edit patches on a .umap package preserves both bits.
        second_hits = {pkg: (raw, deps, rep) for pkg, raw, deps, rep in charshow.patch_charshow_bps(_plan(STATE), store)}
        merged, deps, rep = charshow.merge_charshow_patches(hits[seq_map], second_hits[seq_map])
        self.assertTrue(rep['is_umap'])
        self.assertEqual(deps, imports)
        self.assertEqual([_flags(merged, 0), _flags(merged, 1)], [0x00, 0x08])
        self.assertEqual(rep['meshes'], [BODY, STATE])


if __name__ == '__main__':
    unittest.main()
