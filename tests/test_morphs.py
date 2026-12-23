# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline unit tests for standalone morph compilation and bone-driven morph math."""

import importlib.util
from pathlib import Path
import sys
import unittest

try:
    import numpy as np
except ImportError:
    np = None

ROOT = Path(__file__).resolve().parents[1] / 'sp_editable_import'
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load(name):
    path = ROOT / (name + '.py')
    spec = importlib.util.spec_from_file_location('_spforge_test_' + name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


morph_bones = _load('morph_bones')
morphs = _load('morphs')


class MorphPredicateAndCompileTests(unittest.TestCase):
    def _sample_plan(self):
        return {
            'object': 'SK_Test_C_Body01',
            'slots': [
                {'slot': 'Body_Skin', 'material': '/Game/M/Skin'},
                {'slot': 'Coat', 'material': '/Game/M/Coat'},
                {'slot': 'DressA', 'material': '/Game/M/DressA'},
                {'slot': 'DressB', 'material': '/Game/M/DressB'},
            ],
            'controls': [
                {'kind': 'toggle', 'key': 'F7', 'label': 'Coat', 'slots': [1]},
                {
                    'kind': 'outfit',
                    'key': 'F6',
                    'label': 'Outfit',
                    'slots': [2, 3],
                    'choices': [
                        {'label': 'Day', 'slots': [2]},
                        {'label': 'Night', 'slots': [3]},
                        {'label': 'Off', 'slots': []},
                    ],
                },
            ],
        }

    def test_resolve_predicate_supports_slot_toggle_and_outfit(self):
        plan = self._sample_plan()
        scopes = [(plan['slots'], plan['controls'], None)]
        self.assertEqual(
            morphs.resolve_predicate('Coat', '', -1, scopes, label='Coat'),
            [{'control_key': 'F7', 'choice': -1}],
        )
        self.assertEqual(
            morphs.resolve_predicate('DressB', '', -1, scopes, label='DressB'),
            [{'control_key': 'F6', 'choice': 1}],
        )
        self.assertEqual(
            morphs.resolve_predicate('', 'F7', -1, scopes, label='F7'),
            [{'control_key': 'F7', 'choice': -1}],
        )
        self.assertEqual(
            morphs.resolve_predicate('', 'F6', 0, scopes, label='F6'),
            [{'control_key': 'F6', 'choice': 0}],
        )
        with self.assertRaises(ValueError):
            morphs.resolve_predicate('Body_Skin', '', -1, scopes, label='Body_Skin')
        with self.assertRaises(ValueError):
            morphs.resolve_predicate('', 'F6', 9, scopes, label='BadChoice')

    def test_compile_specs_manual_follow_animated_and_sequence_group(self):
        plan = self._sample_plan()
        specs = [
            {
                'source_object': 'SK_Test_C_Body01',
                'source_key': 'ChestLift',
                'label': 'Chest Lift',
                'mode': 'MANUAL',
                'default': 0.25,
                'group': 'Lift',
                'group_mode': 'SEQUENCE',
                'order': 0,
                'vertex_count': 40,
                'delta_count': 20,
            },
            {
                'source_object': 'SK_Test_C_Body01',
                'source_key': 'ChestLift2',
                'label': 'Chest Lift',
                'mode': 'MANUAL',
                'default': 0.25,
                'group': 'Lift',
                'group_mode': 'SEQUENCE',
                'order': 1,
                'condition_slot': 'Coat',
                'vertex_count': 40,
                'delta_count': 15,
            },
            {
                'source_object': 'SK_Test_C_Body01',
                'source_key': 'HeelFlat',
                'label': 'Flat Foot',
                'mode': 'FOLLOW',
                'follow_slot': 'DressB',
                'invert': True,
                'vertex_count': 40,
                'delta_count': 12,
            },
            {
                'source_object': 'SK_Test_C_Body01',
                'source_key': 'Breath',
                'label': 'Breath',
                'mode': 'ANIMATED',
                'speed': 0.8,
                'playing': True,
                'condition_control': 'F7',
                'condition_invert': False,
                'vertex_count': 40,
                'delta_count': 30,
            },
        ]
        compiled = morphs.compile_specs([specs], [plan])
        rows = compiled[0]
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r['name'].startswith('SPMK_') for r in rows))
        self.assertEqual([rows[0]['order'], rows[0]['count']], [0, 2])
        self.assertEqual([rows[1]['order'], rows[1]['count']], [1, 2])
        self.assertEqual(rows[1]['condition_tests'], [{'control_key': 'F7', 'choice': -1}])
        self.assertEqual(rows[2]['follow_tests'], [{'control_key': 'F6', 'choice': 1}])
        self.assertTrue(rows[2]['invert'])
        self.assertEqual(rows[3]['mode'], 'ANIMATED')
        self.assertEqual(rows[3]['condition_tests'], [{'control_key': 'F7', 'choice': -1}])

    def test_compile_specs_rejects_conflicting_group_modes_and_missing_follow(self):
        plan = self._sample_plan()
        with self.assertRaises(ValueError):
            morphs.compile_specs([[
                {'source_object': 'A', 'source_key': 'K1', 'mode': 'MANUAL', 'group': 'G', 'vertex_count': 10, 'delta_count': 5},
                {'source_object': 'A', 'source_key': 'K2', 'mode': 'ANIMATED', 'group': 'G', 'vertex_count': 10, 'delta_count': 5},
            ]], [plan])
        with self.assertRaises(ValueError):
            morphs.compile_specs([[
                {'source_object': 'A', 'source_key': 'K1', 'mode': 'FOLLOW', 'vertex_count': 10, 'delta_count': 5},
            ]], [plan])


@unittest.skipIf(np is None, 'morph_bones math tests require NumPy')
class MorphBonesMathTests(unittest.TestCase):
    def test_axis6_decomposition_reconstructs_within_8bit_quantization(self):
        verts = np.array([
            [0.0, 0.0, 0.5],
            [0.1, 0.0, 0.6],
            [0.0, 0.1, 0.7],
            [-0.1, 0.0, 0.8],
            [0.0, -0.1, 0.9],
        ], dtype=np.float64)
        deltas = np.array([
            [0.025, 0.0, 0.0],
            [-0.012, 0.008, 0.004],
            [0.0, -0.030, 0.015],
            [0.0, 0.0, 0.0],
            [0.005, 0.005, -0.020],
        ], dtype=np.float64)
        rest_w = [
            {'spine': 1.0},
            {'spine': 0.6, 'chest': 0.4},
            {'spine': 1.0},
            {'spine': 1.0},
            {'spine': 0.7, 'chest': 0.3},
        ]
        result = morph_bones.encode_morph_bones(
            verts,
            rest_w,
            [('SPMK_test', deltas)],
            max_influences=8,
        )
        bones = result['added_bones']
        weights = result['weights']
        self.assertGreater(len(bones), 0)
        self.assertTrue(all(b['bone'].startswith('SP_MB_') for b in bones))
        self.assertTrue(all(b['parent'] == 'spine' for b in bones))
        for vi, row in enumerate(weights):
            self.assertLessEqual(len(row), 8)
            self.assertAlmostEqual(sum(row.values()), 1.0, places=5)
        self.assertLess(result['stats']['max_error_mm'], 0.5)
        self.assertLessEqual(result['stats']['max_influences'], 8)
        self.assertEqual(result['morphs'][0]['mode'], 'AXIS6')

    def test_cluster_fallback_enforces_bone_budget_and_8_influences(self):
        rng = np.random.default_rng(42)
        n = 60
        verts = rng.uniform(-0.2, 0.2, size=(n, 3))
        rest_w = [{'spine': 0.5, 'chest': 0.3, 'neck': 0.2} for _ in range(n)]
        specs = []
        for m in range(4):
            d = rng.uniform(-0.015, 0.015, size=(n, 3))
            specs.append((f'SPMK_m{m}', d))
        result = morph_bones.encode_morph_bones(
            verts,
            rest_w,
            specs,
            max_influences=8,
        )
        bones = result['added_bones']
        weights = result['weights']
        all_bones = {b for row in weights for b in row}
        self.assertLess(len(all_bones), morph_bones.MAX_SECTION_BONES)
        self.assertLessEqual(result['stats']['max_influences'], 8)
        for row in weights:
            self.assertLessEqual(len(row), 8)
            self.assertAlmostEqual(sum(row.values()), 1.0, places=5)


if __name__ == '__main__':
    unittest.main()
