# SPDX-License-Identifier: GPL-3.0-or-later
"""Test role selection, sampling and team visibility without Blender, UE or game data."""
from pathlib import Path
import importlib.util
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1] / 'sp_editable_import'
PIPE = ROOT / 'pipeline'


def module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


delivery = module(ROOT / 'delivery.py')
sampling = module(PIPE / 'hair_sampling.py')
with patch.dict(sys.modules, {'sp_pack': Mock()}):
    avatar = module(PIPE / 'avatar_visibility.py')


class SceneTests(unittest.TestCase):
    def test_only_matching_body_owns_scene_assets(self):
        body = 'SK_Test_C_Body01'
        self.assertTrue(delivery.is_body_plan(dict(object=body, package='/Game/' + body)))
        for name in ('SK_Test_C_Hat01', 'SK_Test_C_Hair01', 'SK_Test_C_Body01_Hat'):
            self.assertFalse(delivery.is_body_plan(dict(object=name)))
        self.assertFalse(delivery.is_body_plan(dict(object=body, package='/Game/SK_Test_C_Hat01')))
        self.assertFalse(delivery.is_body_plan(dict(object=body, accessory_profile={})))

    def test_nested_default_visibility_has_one_owner(self):
        slots = [dict(slot='Body01_A')]
        slots.extend(dict(slot=name, visibility_source_index=0) for name in ('on', 'off', 'resident', 'hidden'))
        slots.append(dict(slot='missing', visibility_source_index=0, placeholder=True))
        controls = [dict(choices=[dict(slots=[1, 4]), dict(slots=[2])]), dict(slots=[4], default=False)]
        plan = dict(slots=slots, original_slots=1, controls=controls)
        self.assertEqual([row['slot'] for row in avatar.visibility_sync(plan)], ['resident'])
        self.assertEqual(avatar.avatar_visibility_bindings(plan), [('Body01_A', 'resident'), ('*', 'on')])

    def test_no_old_cache_and_no_unrelated_actor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local = root / 'SP_Actors'
            local.mkdir()
            (local / 'CDA_PawnAvatar_Test.uasset').write_bytes(b'local')
            (local / 'CDA_PawnAvatar_Other.uasset').write_bytes(b'unrelated')
            plan = dict(package='/Game/Body', root=str(root), character='Test')
            store = Mock()
            prefix = avatar.ROOT + 'Test/CDA_PawnAvatar_'
            store.list_packages.return_value = [prefix + 'Test', prefix + 'Rider']
            store.read_package.side_effect = [b'new1', b'new2']
            def read(raw):
                if raw == b'unrelated':
                    raise avatar.NoMaterialGroups()
                return (prefix + ('Test' if raw == b'local' else 'Rider'), plan['package'])
            with patch.object(avatar, '_read', read):
                for expected in (b'new1', b'new2'):
                    self.assertEqual(list(avatar.matching_avatars(plan, store, self.fail)),
                                     [(prefix + 'Test', b'local'), (prefix + 'Rider', expected)])

    def test_scans_plot_proxy_character_avatars_and_deduplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = dict(package='/Game/Body', root=str(tmp), character='Test')
            inst_pkg = avatar.ROOT + 'Test/CDA_PawnAvatar_Test'
            proxy_pkg = avatar.PLOT_PROXY_ROOT + 'Test/CDA_PawnAvatar_Test_Office'
            flat_proxy_pkg = avatar.PLOT_PROXY_ROOT + 'CDA_PawnAvatar_Test_Seat'
            by_prefix = {
                avatar.ROOT + 'Test/': [inst_pkg],
                avatar.PLOT_PROXY_ROOT + 'Test/': [proxy_pkg],
                avatar.PLOT_PROXY_ROOT: [proxy_pkg, flat_proxy_pkg],
            }
            payloads = {inst_pkg: b'inst', proxy_pkg: b'proxy', flat_proxy_pkg: b'flat'}
            store = Mock()
            store.list_packages.side_effect = lambda p: by_prefix.get(p, [])
            store.read_package.side_effect = lambda p: payloads[p]
            with patch.object(avatar, '_read', lambda raw: ({b'inst': inst_pkg, b'proxy': proxy_pkg, b'flat': flat_proxy_pkg}[raw], plan['package'])):
                got = list(avatar.matching_avatars(plan, store, self.fail))
            self.assertEqual(got, [(inst_pkg, b'inst'), (proxy_pkg, b'proxy'), (flat_proxy_pkg, b'flat')])
            self.assertEqual(store.read_package.call_count, 3)

    def test_alias_table_uses_cooked_geometry(self):
        points = struct.pack('<12f', 0,0,0, 1,0,0, 0,2,0, 0,0,3)
        for width, kind in ((2, 'H'), (4, 'I')):
            indices = struct.pack('<6' + kind, 0,1,2, 0,2,3)
            lod = dict(index_width=width, index_offset=0, position_offset=len(indices), triangles=2)
            areas = list(sampling._triangle_areas(indices + points, lod, [0,3]))
            self.assertEqual(areas, [1., 3.])
            self.assertEqual(struct.unpack('<i2fi2if', sampling._area_table(areas)), (2,.5,1.,2,1,1,4.))
        self.assertEqual(sampling._area_table([]), bytes(12))

    def test_malformed_sampler_is_rejected(self):
        table = dict(Prob=[.5, 1.], Alias=[1, 1], TotalWeight=4.)
        self.assertTrue(sampling._valid_sampler(table, 2))
        for bad in (dict(Alias=[1, 2]), dict(Prob=[float('nan'), 1]), dict(TotalWeight=-1.)):
            self.assertFalse(sampling._valid_sampler({**table, **bad}, 2))


if __name__ == '__main__':
    unittest.main()
