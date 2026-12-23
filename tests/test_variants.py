# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline variant plan and retarget regressions (no Blender or Unreal required)."""
import copy
import importlib
import math
from pathlib import Path
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace as Row
import unittest
from unittest.mock import Mock, patch


ADDON = Path(__file__).resolve().parents[1] / 'sp_editable_import'
PACKAGE = '_spforge_variant_tests'
package = ModuleType(PACKAGE)
package.__path__ = [str(ADDON)]
sys.modules[PACKAGE] = package
bridge = ModuleType(PACKAGE + '.bridge')
bridge.read_model = Mock()
bridge.validate = Mock()
sys.modules[bridge.__name__] = bridge
variants = importlib.import_module(PACKAGE + '.variants')
retarget = importlib.import_module(PACKAGE + '.variant_retarget')
delivery = importlib.import_module(PACKAGE + '.delivery')

try:
    import numpy as np
except ImportError:
    np = None


def source_plan(name, **extra):
    rel = 'Default/Meshes/' + name
    return dict(package='/Game/ArtRes/CharRes/Hero/Test/' + rel,
                object=name, character_path=rel + '.uemodel', **extra)


def model_path(root, category, character, folder, name):
    path = root / 'SilverPalace/Content/ArtRes/CharRes' / category / character / folder / 'Meshes' / (name + '.uemodel')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path.resolve()


def native_slot(name, material, face):
    return dict(slot=name, material=material, source_index=face, tris=1, placeholder=False)


def target_slot(name, material, face=0):
    return dict(name=name, material_path=material, sections=[[face, face, 1]])


class ExpansionTests(unittest.TestCase):
    def test_off_and_default_state_only(self):
        plan = source_plan('SK_Test_C_Body01')
        plans, objects = [plan], [object()]
        with (patch.object(variants, '_expand_state_siblings') as state,
              patch.object(variants, '_expand_same_look_variants') as automatic,
              patch.object(variants, '_expand_extra_variants') as explicit):
            variants.expand_variants(plans, objects, 'OFF', extra_variants=['missing.uemodel'], search_cross_directory=True)
            state.assert_not_called()
            automatic.assert_not_called()
            explicit.assert_not_called()
            self.assertEqual(plans, [plan])
            variants.expand_variants(plans, objects, 'AUTO')
            state.assert_called_once()
            automatic.assert_not_called()
            explicit.assert_not_called()

    def test_explicit_source_uses_body_even_if_hat_is_active(self):
        hat = source_plan('SK_Test_C_Hat01', accessory_profile={'sample': True})
        body = source_plan('SK_Test_C_Body01')
        state_plan = source_plan('SK_Test_C_State01_Body01')
        derived = source_plan('SK_Test_Other_C_Body01', variant={'mode': 'RETARGET'})
        plans = [hat, state_plan, derived, body]
        objects = [object() for _ in plans]
        with (patch.object(variants, '_expand_state_siblings'),
              patch.object(variants, '_expand_same_look_variants') as automatic,
              patch.object(variants, '_expand_extra_variants') as explicit):
            variants.expand_variants(plans, objects, 'SAME', extra_variants=['target.uemodel'])
            self.assertEqual(explicit.call_args.args[0], (body, objects[-1]))
            automatic.assert_not_called()
            variants.expand_variants([hat, state_plan, derived], objects[:3], 'AUTO', search_cross_directory=True)
            automatic.assert_not_called()
            with self.assertRaisesRegex(ValueError, '主 Body'):
                variants.expand_variants([hat], objects[:1], 'AUTO', extra_variants=['target.uemodel'])
            with self.assertRaisesRegex(ValueError, '只能选择一个主 Body'):
                variants.expand_variants([body, source_plan('SK_Test_C_Body02')], objects[:2], 'AUTO', search_cross_directory=True)

    def test_state_requires_same_render_profile_type(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main = model_path(root, 'Hero', 'Test', 'Default', 'SK_Test_C_Hat01')
            state = model_path(root, 'Hero', 'Test', 'Default', 'SK_Test_C_State01_Hat01')
            plan = dict(**delivery.resolve_source(main), object=main.stem, source_sha256='source',
                        original_slots=1, bone_count=1, slots=[native_slot('Hat', '/Game/M/Hat', 0)],
                        skeleton='/Game/Test/Skeleton', post='', screens=[1.], uv_count=1)
            target_layout = delivery.resolve_source(state)
            lod = Row(materials=[None], uvs=[None], colors=[None], morphs=[])
            model = Row(lods=[lod], skeleton=Row(bones=[Row(name='root', parent_index=-1)]))
            meta = dict(package=target_layout['package'], source='state.json', sidecar_sha256='state')
            refs = dict(skeleton=plan['skeleton'], post=plan['post'], screens=plan['screens'])
            for missing, extra in (('accessory_profile', 'hair_profile'), ('hair_profile', 'accessory_profile')):
                with (
                    self.subTest(missing=missing),
                    patch.object(variants, '_source_model', return_value=(10, model)),
                    patch.object(variants, '_same_bone_transform', return_value=True),
                    patch.object(bridge, 'read_model', return_value=(state.stem, 10, model, 'state')),
                    patch.object(variants, '_load_target_meta', return_value=({}, meta, [target_slot('Hat', '/Game/M/Hat')])),
                    patch.object(variants, 'profile', return_value=dict(refs, **{extra: {'kind': extra}})),
                ):
                    current = dict(plan, **{missing: {'kind': missing}})
                    with self.assertRaisesRegex(ValueError, '渲染属性结构不同'):
                        variants.expand_variants([current], [object()], 'AUTO')
            with (patch.object(variants, '_source_model', return_value=(10, model)),
                  patch.object(variants, '_same_bone_transform', return_value=True),
                  patch.object(bridge, 'read_model', return_value=(state.stem, 10, model, 'state')),
                  patch.object(variants, '_load_target_meta', return_value=({}, meta, [target_slot('Hat', '/Game/M/Hat')])),
                  patch.object(variants, 'profile', return_value=dict(refs, accessory_profile={'target': True}))):
                plans = [dict(plan, accessory_profile={'source': True})]
                variants.expand_variants(plans, [object()], 'AUTO')
                self.assertEqual(plans[1]['variant']['mode'], 'AUTO')
                self.assertEqual(plans[1]['accessory_profile'], {'target': True})

    @unittest.skipIf(np is None, 'geometry comparison requires NumPy')
    def test_same_look_requires_geometry_topology_source_part_and_sections(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            main = model_path(root, 'Hero', 'Test', 'Default', 'SK_Test_C_Body01')
            explicit = model_path(root, 'Boss', 'TestBoss', 'Default', 'SK_TestBoss_C_Body01')
            automatic = model_path(root, 'Hero', 'Test', 'Alt', 'SK_TestAlt_C_Body01')
            moved = model_path(root, 'Hero', 'Test', 'Moved', 'SK_TestMoved_C_Body01')
            topology = model_path(root, 'Hero', 'Test', 'Topology', 'SK_TestTopology_C_Body01')
            reordered_slots = model_path(root, 'Hero', 'Test', 'Slots', 'SK_TestSlots_C_Body01')
            wrong_part = model_path(root, 'Hero', 'Test', 'Alt', 'SK_TestAlt_C_Body02')
            accessory = model_path(root, 'Hero', 'Test', 'Alt', 'SK_TestAlt_C_Hat01')
            same_directory = model_path(root, 'Hero', 'Test', 'Default', 'SK_TestExtra_C_Body01')
            lod = Row(vertices=np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 1., 1.]]),
                      indices=np.array([[0, 1, 2], [0, 2, 3]]), uvs=[np.zeros((4, 2))],
                      colors=[Row(data=np.ones((4, 4)))], morphs=[])
            bones = [Row(name='root', parent_index=-1, position=(0., 0., 0.), rotation=(0., 0., 0., 1.), scale=(1., 1., 1.))]
            model = Row(lods=[lod], skeleton=Row(bones=bones))
            models = {path: model for path in (main, explicit, automatic, moved, topology, reordered_slots)}
            models[moved] = copy.deepcopy(model)
            models[moved].lods[0].vertices[0, 0] += 0.001
            models[topology] = copy.deepcopy(model)
            models[topology].lods[0].indices[0] = (0, 1, 3)
            source_slots = [target_slot('A', '/Game/M/A', 0), target_slot('B', '/Game/M/B', 1)]

            def read(path, scale):
                self.assertIn(path, models, 'unexpected candidate read')
                return path.stem, 10, models[path], path.stem

            def meta(path, layout, model, digest):
                slots = copy.deepcopy(source_slots)
                if path == reordered_slots:
                    slots[0]['sections'], slots[1]['sections'] = slots[1]['sections'], slots[0]['sections']
                return {}, dict(package=layout['package'], source='mesh.json', sidecar_sha256=path.stem,
                                skeleton='/Game/Test/Skeleton', physics='/Game/Test/Physics', post_process='',
                                extra_refs=dict(shadow='/Game/Test/Shadow', rendering='/Game/Test/Render', screens=[1.]),
                                slot_source=slots, slot_basis='属性分段匹配'), slots

            plan = dict(**delivery.resolve_source(main), object=main.stem, source_sha256=main.stem, sidecar_sha256=main.stem,
                        slots=[native_slot('A', '/Game/M/A', 0), native_slot('B', '/Game/M/B', 1)],
                        controls=[], original_slots=2, native_slots=2, bone_count=1, uv_count=1, screens=[1.])
            plans, objects = [plan], [object()]
            with (patch.object(bridge, 'read_model', side_effect=read) as reads,
                  patch.object(variants, '_load_target_meta', side_effect=meta)):
                variants.expand_variants(plans, objects, 'AUTO', extra_variants=[explicit], search_cross_directory=True)
            self.assertEqual({p['object']: p['variant']['kind'] for p in plans[1:]},
                             {explicit.stem: 'extra_retarget', automatic.stem: 'same_look'})
            read_paths = [call.args[0] for call in reads.call_args_list]
            self.assertEqual(read_paths.count(explicit), 1)
            for skipped in (wrong_part, accessory, same_directory):
                self.assertNotIn(skipped, read_paths)


class RetargetTests(unittest.TestCase):
    def test_worker_path_resolver_does_not_import_numpy(self):
        with tempfile.TemporaryDirectory() as td:
            path = model_path(Path(td), 'Boss', 'TestBoss', 'Default', 'SK_TestBoss_C_Body01')
            code = ('import sys; sys.path.insert(0, sys.argv[1]); '
                    'from variant_retarget import resolve_variant_source; '
                    'assert resolve_variant_source(sys.argv[2])["category"] == "Boss"; '
                    'assert "numpy" not in sys.modules')
            run = subprocess.run([sys.executable, '-S', '-c', code, str(ADDON), str(path)],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, run.stderr)

    def test_native_names_are_reserved_before_fuzzy_match(self):
        self.assertEqual(retarget.match_native_slots(['A01', 'A', 'Skin'], ['A', 'Extra', 'Skin']), {1: 0, 2: 2})
        self.assertEqual(retarget.match_native_slots(['A01'], ['a']), {0: 0})

    def test_slot_remaps_preserve_material_origin_and_visibility(self):
        native_a = native_slot('A', '/Game/M/Shared', 0)
        native_a['direct'] = [dict(source_index=4)]
        source = dict(original_slots=3, native_slots=3,
                      slots=[native_a, native_slot('Missing', '/Game/M/Shared', 1),
                             native_slot('Unrelated', '/Game/M/Unrelated', 2),
                             dict(native_slot('SP_PsourceX', '/Game/M/Shared', 3), uid='source', visibility_source_index=0)],
                      controls=[dict(kind='toggle', key='F1', slots=[3])])
        target = [target_slot('Skin', '/Game/M/Skin'), target_slot('A', '/Game/M/NewShared')]
        slots, controls, original, native, remap = retarget.build_retargeted_slots_and_controls(source, target, variant_tag='one')
        self.assertEqual((original, native), (4, 2))
        self.assertEqual(slots[1]['direct'], [{'source_index': 4}])
        self.assertEqual(slots[remap[1]]['visibility_source_index'], 1)
        self.assertNotIn('visibility_source_index', slots[remap[2]])
        self.assertEqual(slots[remap[3]]['material'], '/Game/M/NewShared')
        self.assertEqual(slots[remap[3]]['visibility_source_index'], 1)
        self.assertEqual(controls[0]['slots'], [remap[3]])
        self.assertNotEqual(slots[remap[3]]['slot'], 'SP_PsourceX')
        other, *_ = retarget.build_retargeted_slots_and_controls(source, target, variant_tag='two')
        self.assertNotEqual(other[remap[3]]['slot'], slots[remap[3]]['slot'])
        self.assertEqual(source['slots'][3]['slot'], 'SP_PsourceX')

    def test_palette_control_material_is_the_target_material(self):
        source = dict(original_slots=1, slots=[native_slot('A', '/Game/M/Old', 0)],
                      controls=[dict(kind='texture', key='F1', material='/Game/M/Old', slots=[0])])
        _, controls, *_ = retarget.build_retargeted_slots_and_controls(source, [target_slot('A', '/Game/M/New')])
        self.assertEqual(controls[0]['material'], '/Game/M/New')

    def test_multiple_native_visibility_candidates_are_ambiguous(self):
        source = dict(original_slots=3, slots=[native_slot('A', '/Game/M/Shared', 0),
                                              native_slot('B', '/Game/M/Shared', 1),
                                              native_slot('Missing', '/Game/M/Shared', 2)])
        slots, _, _, _, remap = retarget.build_retargeted_slots_and_controls(
            source, [target_slot('A', '/Game/M/NewA'), target_slot('B', '/Game/M/NewB')])
        self.assertNotIn('visibility_source_index', slots[remap[2]])

    def test_weights_and_physics_remap(self):
        src = [Row(name='root', parent_index=-1), Row(name='pelvis', parent_index=0), Row(name='decor', parent_index=1)]
        fold = retarget.build_ancestor_fold_map(src, src[:2])
        self.assertEqual(fold, {'decor': 'pelvis'})
        rows, report = retarget.fold_vertex_weights([{'root': .015, 'pelvis': .8, 'decor': .185}], fold, {'root', 'pelvis'})
        self.assertAlmostEqual(rows[0]['root'], .015)
        self.assertAlmostEqual(sum(rows[0].values()), 1.)
        self.assertEqual(report['affected_vertices'], 1)
        with self.assertRaises(ValueError):
            retarget.fold_vertex_weights([{'root': float('nan')}], fold, {'root', 'pelvis'})
        chains = [dict(parent='decor', bones=['custom'], spheres=[dict(bone='decor', center_cm=[1., 2., 3.])])]
        result, _ = retarget.retarget_physics_chains(chains, {'root', 'pelvis'}, fold)
        self.assertEqual(result[0]['parent'], 'pelvis')
        self.assertEqual(result[0]['spheres'][0], dict(bone='pelvis', center_cm=[1., 2., 3.]))
        self.assertEqual(chains[0]['parent'], 'decor')
        with self.assertRaisesRegex(ValueError, '重名'):
            retarget.retarget_physics_chains(chains, {'root', 'pelvis', 'CUSTOM'}, fold)

    @unittest.skipIf(np is None, 'rest pose comparison requires NumPy')
    def test_rest_report_tracks_position_and_rotation_independently(self):
        src = [Row(name=name, parent_index=-1 if i == 0 else 0, position=(0., 0., 0.), rotation=(0., 0., 0., 1.))
               for i, name in enumerate(('root', 'pelvis', 'head'))]
        dst = copy.deepcopy(src)
        angle = math.radians(2.) / 2
        dst[1].rotation = (0., 0., math.sin(angle), math.cos(angle))
        dst[2].position = (0.006, 0., 0.)
        report = retarget.check_rest_pose_compatibility(src, dst)
        self.assertAlmostEqual(report['max_angle_deg'], 2.)
        self.assertAlmostEqual(report['max_pos_mm'], 6.)


class PlotRouteTests(unittest.TestCase):
    def test_empty_native_post_still_matches_single_pabp_actor(self):
        import struct
        pipe_dir = str(ADDON / 'pipeline')
        if pipe_dir not in sys.path:
            sys.path.insert(0, pipe_dir)
        plot_routes = importlib.import_module(PACKAGE + '.pipeline.plot_routes')

        def _nb(names):
            enc = [n.encode('utf-8') for n in names]
            return (struct.pack('<IIQ', len(enc), sum(map(len, enc)), 0)
                    + bytes(8 * len(enc))
                    + b''.join(struct.pack('>H', len(v)) for v in enc)
                    + b''.join(enc))

        pkg = '/Game/LogicRes/DevelopGame/Plot/AvatarMeshAsset/PDA_PlotActor_Avatar_Test_Office'
        mesh_pkg = '/Game/ArtRes/CharRes/Hero/Test/Default/Role/Meshes/SK_TestDefault_C_Body01'
        pabp_pkg = '/Game/LogicRes/DevelopGame/CharacterComponents/Base/AnimBP/PABP/SP_PABP_Test_Office'
        root_names = [pkg, 'PABP']
        imports = [mesh_pkg, pabp_pkg]
        pabp_cls = pabp_pkg.rsplit('/', 1)[1] + '_C'
        pub = (plot_routes._u64_name(mesh_pkg.rsplit('/', 1)[1])
               + plot_routes._u64_name(pabp_cls)
               + plot_routes._u64_name('Default__' + pabp_cls))
        idx = (struct.pack('<II', 0, 0x80000000 | 0)
               + struct.pack('<II', 1, 0x80000000 | 1)
               + struct.pack('<II', 2, 0x80000000 | 1))
        header = bytearray(72) + _nb(root_names)
        h6 = len(header)
        header += pub
        h7 = len(header)
        header += idx
        h8 = len(header)
        header += bytes(72)
        h9 = len(header)
        h12 = len(header)
        header += _nb(imports) + bytes(4 * len(imports))
        h1 = len(header)
        struct.pack_into('<13I', header, 0, 1, h1, 0, 0, 0, 0, h6, h7, h8, h9, h9, h9, h12)
        blob = bytes(header)

        hit = plot_routes.inspect_actor(blob, mesh_pkg, '')
        self.assertEqual(hit, {'package': pkg, 'source': pabp_pkg})
        self.assertEqual(plot_routes.inspect_actor(blob, mesh_pkg, pabp_pkg), hit)
        self.assertIsNone(plot_routes.inspect_actor(blob, mesh_pkg, '/Game/Other/PABP'))


if __name__ == '__main__':
    unittest.main()
