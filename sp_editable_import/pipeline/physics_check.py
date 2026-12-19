# SPDX-License-Identifier: GPL-3.0-or-later
"""Read the cooked UE 5.4 reference skeleton and physics-chain skin weights."""
import struct

from inspect_body import getbody, tags
from sp54layout import R
from sp_index import check


def _planned_bones(plan):
    chains = plan.get('physics_chains', [])
    native = plan.get('native_bones')
    check(isinstance(chains, list), '物理骨链清单无效')
    if native is None:
        check(not chains, '物理骨链缺少原始骨架清单')
        return None, []

    check(isinstance(native, (list, tuple)) and native, '原始骨架清单无效')
    parents = {}
    folded_names = set()

    def add_bone(name, parent):
        check(isinstance(name, str) and name and isinstance(parent, str), '物理骨骼名称或父级无效')
        check(name.casefold() not in folded_names, '物理骨骼重名：' + name)
        parents[name] = parent
        folded_names.add(name.casefold())

    for row in native:
        check(isinstance(row, (list, tuple)) and len(row) == 2, '原始骨骼记录无效')
        add_bone(*row)
    roots = [name for name, parent in parents.items() if not parent]
    check(len(roots) == 1, '原始骨架需要唯一根骨')
    check(all(not parent or parent in parents for parent in parents.values()), '原始骨架父级缺失')
    rooted = set(roots)
    for name in parents:
        path = set()
        while name not in rooted:
            check(name not in path, '原始骨架存在循环父级')
            path.add(name)
            name = parents[name]
        rooted.update(path)

    native_names = set(parents)
    result = []
    for chain in chains:
        check(isinstance(chain, dict), '物理骨链记录无效')
        parent, bones = chain.get('parent'), chain.get('bones')
        check(isinstance(parent, str) and parent in native_names, '物理骨链必须连接原始骨骼')
        check(isinstance(bones, (list, tuple)) and bones, '物理骨链没有新增真实骨骼')
        result.append(dict(parent=parent, bones=list(bones)))
        for bone in bones:
            add_bone(bone, parent)
            parent = bone
    return parents, result


def _read_skeleton(export, names, info):
    _, end = tags(export, names)
    reader = R(memoryview(export), end)
    reader.skip(62)
    materials = reader.arr(40)
    check(len(materials) == len(info['slots']) * 40, '成品骨架材质边界不符')
    rows = list(struct.iter_unpack('<IIi', reader.arr(12)))
    count = len(rows)
    check(count == info['bones'] and count > 0, '成品骨骼数量不符')
    check(len(reader.arr(80)) == count * 80 and len(reader.arr(12)) == count * 12,
          '成品骨架数组不完整')
    check(reader.i() == 1 and reader.i() == info['n'] and reader.p == info['first']['start'],
          '成品骨架与 LOD0 边界不符')
    bone_names = []
    for index, number, _ in rows:
        check(index < len(names), '成品骨骼名称索引越界')
        bone_names.append(names[index] + ('_' + str(number - 1) if number else ''))
    check(len({name.casefold() for name in bone_names}) == count, '成品存在重名骨骼')
    parents = {}
    for index, (name, (_, _, parent)) in enumerate(zip(bone_names, rows, strict=True)):
        check(parent == -1 or (0 <= parent < count and parent != index), '成品骨骼父级索引无效：' + name)
        parents[name] = bone_names[parent] if parent >= 0 else ''
    return bone_names, parents


def _compare_skeleton(expected, actual):
    missing = sorted(expected.keys() - actual.keys())
    unexpected = sorted(actual.keys() - expected.keys())
    check(not missing, '成品缺少骨骼：' + '、'.join(missing[:8]))
    check(not unexpected, '成品包含未登记骨骼：' + '、'.join(unexpected[:8]))
    for name, parent in expected.items():
        check(actual[name] == parent, f'成品骨骼 {name} 父级不符：期望 {parent}，实际 {actual[name]}')


def _read_lod0_skin(export, first, bone_count):
    reader = R(memoryview(export), first['start'])
    flag, _, external, inline = reader.f('BBII')
    check((flag, external, inline) == (5, 0, 1), '物理骨链需要完整的内联 LOD0')
    required = [value for value, in struct.iter_unpack('<H', reader.arr(2))]
    check(len(required) == len(set(required)) and all(i < bone_count for i in required),
          'LOD0 RequiredBones 索引无效')
    check(reader.i() == len(first['sections']), '成品物理骨骼分段数量不符')
    sections = []
    for expected in first['sections']:
        _, mask, material, _, _, _, _, _, _, first_vertex, _ = reader.f('BBHIIIBIIII')
        palette = [value for value, in struct.iter_unpack('<H', reader.arr(2))]
        vertices, _, _ = reader.f('IIh')
        check((material, first_vertex, vertices, len(palette)) ==
              (expected['mat'], expected['first'], expected['verts'], expected['bone_count']),
              '成品物理骨骼分段边界不符')
        check(palette and all(bone < bone_count for bone in palette), 'LOD0 分段 BoneMap 索引无效')
        reader.skip(20)
        if not mask & 1:
            reader.arr(4)
            reader.arr(8)
        check(reader.i() == 0, '成品存在禁用分段')
        sections.append((first_vertex, vertices, palette))

    reader.arr(2)  # ActiveBoneIndices
    reader.skip(6)  # Streamed data size and strip flags
    index_width = reader.skip(1)[0]
    check(index_width in (2, 4), 'LOD0 网格索引宽度无效')
    reader.buf(index_width, first['triangles'] * 3)
    vertices = first['vertices']
    check(reader.f('II') == (12, vertices), 'LOD0 顶点数据尺寸不符')
    reader.buf(12, vertices)
    reader.skip(2)
    uv_count, count, full_uv, full_tangent = reader.f('IIII')
    check(count == vertices and uv_count == first['uv'], 'LOD0 UV 数据尺寸不符')
    reader.buf(16 if full_tangent else 8, vertices)
    reader.buf(8 if full_uv else 4, vertices * uv_count)
    reader.skip(2)
    variable, influences, weight_count, count, wide_index, wide_weight = reader.f('6I')
    check(variable in (0, 1) and wide_index in (0, 1) and wide_weight in (0, 1) and
          influences > 0 and count == vertices, 'LOD0 皮肤权重格式无效')
    stride = 2 + wide_index + wide_weight
    skin = reader.buf(1, weight_count * stride)
    reader.skip(2)
    lookup = reader.buf(4, reader.i())
    check(len(lookup) == vertices * 4 if variable else len(skin) == vertices * influences * stride,
          'LOD0 皮肤权重数据尺寸不符')
    return required, sections, skin, lookup, variable, influences, wide_index, wide_weight


def _count_weights(sections, skin, lookup, variable, influences, wide_index, wide_weight, chain_ids):
    """Count positive quantized weights, resolving section-local skin indices."""
    counts = {bone: 0 for bone in chain_ids}
    chain_vertices = [0] * (1 + max(chain_ids.values(), default=-1))
    stride = 2 + wide_index + wide_weight
    offsets = lookup.cast('I') if variable else None
    for first, vertices, palette in sections:
        if not any(bone in chain_ids for bone in palette):
            continue
        for vertex in range(first, first + vertices):
            if variable:
                offset, count = offsets[vertex] >> 8, offsets[vertex] & 255
            else:
                offset, count = vertex * influences * stride, influences
            end = offset + count * stride
            mid = offset + count * (1 + wide_index)
            check(0 < count <= influences and end <= len(skin), 'LOD0 皮肤权重偏移无效')
            indices = skin[offset:mid].cast('H' if wide_index else 'B')
            weights = skin[mid:end].cast('H' if wide_weight else 'B')
            seen = set()
            for index, weight in zip(indices, weights, strict=True):
                if not weight:
                    continue
                check(index < len(palette), 'LOD0 皮肤权重骨骼索引越界')
                bone = palette[index]
                if bone in chain_ids:
                    seen.add(bone)
            for bone in seen:
                counts[bone] += 1
            for chain in {chain_ids[bone] for bone in seen}:
                chain_vertices[chain] += 1
    return counts, chain_vertices


def verify_physics_mesh(blob, plan, info):
    """Verify each planned physics chain using the packaged mesh, not editor data.

    Bone indices may be reordered. Every planned chain bone must exist and be
    required, along with its ancestors. Some chain bones may have zero weight,
    but each registered chain must affect at least one real LOD0 vertex.
    """
    try:
        expected, chains = _planned_bones(plan)
        if expected is None:
            return {}

        _, names, objects, export, _ = getbody(blob)
        check(len(objects) == 1, '物理骨骼校验需要单个骨骼网格导出对象')
        bone_names, actual = _read_skeleton(export, names, info)
        _compare_skeleton(expected, actual)
        if plan.get('native_count') is not None:
            check(bone_names==list(expected),'原骨编号或新增链顺序改变')
        added = sum(len(chain['bones']) for chain in chains)
        result = dict(native_bones=len(expected) - added, added_bones=added,
                      bones=len(bone_names), chains=[])
        if not chains:
            return result

        ids = {name: index for index, name in enumerate(bone_names)}
        chain_ids = {ids[bone]: index for index, chain in enumerate(chains) for bone in chain['bones']}
        required, sections, skin, lookup, variable, influences, wide_index, wide_weight = (
            _read_lod0_skin(export, info['first'], len(bone_names))
        )
        required_names = {bone_names[index] for index in required}
        counts, chain_vertices = _count_weights(sections, skin, lookup, variable, influences,
                                                wide_index, wide_weight, chain_ids)
        result['required_bones'] = len(required)
        for spec in plan.get('physics_chains',[]):
            for shape in spec.get('spheres',[]):
                driver=shape['bone']
                check(driver in required_names and ids[driver]<plan['native_count'],
                      '碰撞体挂点必须是 LOD 中保留的原骨 '+driver)
        for index, chain in enumerate(chains):
            bones = chain['bones']
            ancestry = []
            name = bones[-1]
            while name:
                ancestry.append(name)
                name = actual[name]
            ancestry.reverse()
            missing = [name for name in ancestry if name not in required_names]
            check(not missing, 'LOD0 RequiredBones 缺少物理骨或祖先：' + '、'.join(missing[:8]))
            weights = {bone: counts[ids[bone]] for bone in bones}
            check(chain_vertices[index] > 0, '物理骨链没有实际 LOD0 权重：' + bones[0])
            result['chains'].append(dict(**chain, weighted_bones=[bone for bone in bones if weights[bone]],
                                         weighted_vertices=weights, vertices=chain_vertices[index],
                                         required_bones=ancestry))
        return result
    except (AssertionError, AttributeError, IndexError, KeyError, TypeError, struct.error) as exc:
        raise ValueError('成品物理骨骼数据无法读取') from exc
