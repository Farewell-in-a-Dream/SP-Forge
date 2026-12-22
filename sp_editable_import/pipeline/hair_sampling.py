# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild UE 5.4 sampling regions from the final cooked mesh."""

from math import fsum, hypot, isfinite, isclose
from struct import pack, unpack_from


NIAGARA_VERSION = pack('<4I', 0xF2AED0AC, 0x9AFE416F, 0x8664AA7F, 0xFA26D6FC)
SAMPLING_TYPES = ('StructProperty', 'SkeletalMeshSamplingInfo', '/Script/Engine')
BUILT_TYPES = ('StructProperty', 'SkeletalMeshSamplingBuiltData', '/Script/Engine')
REGION_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegion', '/Script/Engine')
MATERIAL_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegionMaterialFilter', '/Script/Engine')
BONE_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegionBoneFilter', '/Script/Engine')
WHOLE_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingLODBuiltData', '/Script/Engine')
REGION_BUILT_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegionBuiltData', '/Script/Engine')
_EMPTY_SAMPLER = {'Prob': [], 'Alias': [], 'TotalWeight': 0.0}


def _valid_sampler(sampler, count):
    if not count:
        return sampler == _EMPTY_SAMPLER
    if not isinstance(sampler, dict) or sampler.keys() != _EMPTY_SAMPLER.keys():
        return False
    probs, aliases, total = sampler['Prob'], sampler['Alias'], sampler['TotalWeight']
    return (isinstance(probs, list) and isinstance(aliases, list) and len(probs) == len(aliases) == count
            and all(type(p) in (int, float) and 0 <= p <= 1 for p in probs)
            and all(type(i) is int and 0 <= i < count for i in aliases)
            and type(total) in (int, float) and 0 <= total <= 3.402823466e38)


def read_sampling_profile(data, lods, material_names, require, valid_name):
    if data is None:
        return None
    # A no-FX mesh may store only the per-LOD whole-mesh cache.
    if isinstance(data, dict) and isinstance(data.get('BuiltData'), dict) and not data.get('Regions', []):
        data = {'Regions': [], **data, 'BuiltData': {'RegionBuiltData': [], **data['BuiltData']}}
    require(isinstance(data, dict) and set(data) == {'Regions', 'BuiltData'}, 'SamplingInfo 的字段不受支持')
    raw_regions, built = data['Regions'], data['BuiltData']
    require(isinstance(raw_regions, list) and isinstance(built, dict) and set(built) == {'WholeMeshBuiltData', 'RegionBuiltData'},
            '无效的原始采样区域')
    require(lods and built['WholeMeshBuiltData'] == [{'AreaWeightedTriangleSampler': _EMPTY_SAMPLER}] * len(lods),
            '原始 LOD 缺失或使用了加权整网格采样')
    require(isinstance(built['RegionBuiltData'], list) and len(built['RegionBuiltData']) == len(raw_regions),
            '采样区域与原始缓存数量不符')

    regions = []
    bone_count = None
    for region, cache in zip(raw_regions, built['RegionBuiltData'], strict=True):
        require(isinstance(region, dict) and set(region) == {'Name', 'LODIndex', 'bSupportUniformlyDistributedSampling', 'MaterialFilters', 'BoneFilters'},
                '采样区域的字段不受支持')
        name, level = region['Name'], region['LODIndex']
        require(valid_name(name) and type(level) is int and -1 <= level < len(lods), '采样区域的名称或 LOD 无效')
        weighted = region['bSupportUniformlyDistributedSampling']
        require(type(weighted) is bool and region['BoneFilters'] == [],
                f'采样区域 {name} 的采样标记无效或使用了骨骼过滤')
        filters = region['MaterialFilters']
        require(isinstance(filters, list) and all(isinstance(row, dict) and set(row) == {'MaterialName'} and valid_name(row['MaterialName']) for row in filters),
                f'采样区域 {name} 的原始材质过滤无效')
        filters = [row['MaterialName'] for row in filters]
        require(isinstance(cache, dict) and set(cache) == {'TriangleIndices', 'Vertices', 'BoneIndices', 'AreaWeightedSampler'},
                f'采样区域 {name} 的原始缓存格式无效')
        bones = cache['BoneIndices']
        require(isinstance(bones, list) and 0 < len(bones) <= 65535
                and bones == list(range(len(bones))) and bone_count in (None, len(bones)), f'采样区域 {name} 的骨骼索引不连续')
        bone_count = len(bones)

        material_set = {value.casefold() for value in filters}
        sections = [s for s in lods[level] if not filters or material_names[s['MaterialIndex']].casefold() in material_set]
        require(isinstance(cache['TriangleIndices'], list) and isinstance(cache['Vertices'], list)
                and len(cache['TriangleIndices']) == sum(s['NumTriangles'] for s in sections)
                and len(cache['Vertices']) == sum(s['NumVertices'] for s in sections),
                f'采样区域 {name} 的原始缓存数量与其分段不符')
        triangles = (i for s in sections for i in range(s['BaseIndex'], s['BaseIndex'] + s['NumTriangles'] * 3, 3))
        vertices = (i for s in sections for i in range(s['BaseVertexIndex'], s['BaseVertexIndex'] + s['NumVertices']))
        require(all(type(actual) is int and actual == expected for actual, expected in zip(cache['TriangleIndices'], triangles, strict=True))
                and all(type(actual) is int and actual == expected for actual, expected in zip(cache['Vertices'], vertices, strict=True)),
                f'采样区域 {name} 的原始缓存与其分段不符')
        require(_valid_sampler(cache['AreaWeightedSampler'], len(cache['TriangleIndices']) if weighted else 0),
                f'采样区域 {name} 的面积权重、概率或别名索引无效')
        native = dict(name=name, lod=level, filters=filters, source_slots=[material_names[s['MaterialIndex']] for s in sections])
        if weighted:
            native['weighted'] = True
        regions.append(native)

    require(len(regions) == len({row['name'].casefold() for row in regions}), '采样区域名称重复')
    return dict(bone_count=bone_count, regions=regions)


def _triangle_areas(export, lod, triangles):
    # TriangleIndices are offsets in the cooked index buffer, not face IDs.
    width = lod['index_width']
    start = lod['index_offset']
    indices = memoryview(export)[start:start + 3 * width * lod['triangles']].cast('H' if width == 2 else 'I')
    def point(i):
        return unpack_from('<3f', export, lod['position_offset'] + i * 12)
    for offset in triangles:
        a, b, c = (point(i) for i in indices[offset:offset + 3])
        x, y, z = (b[i] - a[i] for i in range(3))
        u, v, w = (c[i] - a[i] for i in range(3))
        yield 0.5 * hypot(y*w - z*v, z*u - x*w, x*v - y*u)


def _area_table(areas):
    """UE FWeightedRandomSampler, with double precision until serialization."""
    total = fsum(areas)
    if not isfinite(total) or total > 3.402823466e38:
        raise ValueError('采样区域总面积超出有效范围')
    count = len(areas)
    scaled = [area * count / total for area in areas] if total else [1.0] * count
    small, large = [], []
    for index in reversed(range(count)):
        (small if scaled[index] < 1 else large).append(index)
    prob = [1.0] * count
    alias = list(range(count))
    while small and large:
        i, j = small.pop(), large.pop()
        prob[i], alias[i] = scaled[i], j
        scaled[j] = (scaled[j] - 1.0) + scaled[i]
        (small if scaled[j] < 1 else large).append(j)
    return pack(f'<i{count}f', count, *prob) + _int_array(alias) + pack('<f', total)


def build_sampling_regions(sampling, slots, resolved, lod, raw_bones, export):
    bone_count = sampling['bone_count']
    if bone_count is not None and bone_count < raw_bones:
        raise ValueError('采样区域的骨骼数少于实际原始骨骼数')
    bones = list(range(bone_count or 0))
    result = []
    for native in sampling['regions']:
        filters = list(native['filters'])
        triangles, vertices = [], []
        for slot, original, section in zip(slots, resolved, lod['sections'], strict=True):
            # Preserve the slots that were active in the region's original LOD.
            # Our LODs share the edited mesh and may have sections absent from that LOD.
            if slot.get('placeholder') or original['slot'] not in native['source_slots']:
                continue
            if filters and slot['slot'] != original['slot'] and slot['slot'] not in filters:
                filters.append(slot['slot'])
            triangles.extend(range(section['idx'], section['idx'] + section['triangles'] * 3, 3))
            vertices.extend(range(section['first'], section['first'] + section['verts']))
        row = dict(name=native['name'], lod=native['lod'], filters=filters, triangles=triangles, vertices=vertices, bones=bones)
        if native.get('weighted'):
            row['areas'] = list(_triangle_areas(export, lod, triangles))
        result.append(row)
    return result


def _int_array(values):
    return pack(f'<{len(values) + 1}i', len(values), *values)


def encode_sampling(regions, lod_count, tag, name):
    none = name('None')
    authored = bytearray(pack('<i', len(regions)))
    built = bytearray(pack('<i', len(regions)))
    for row in regions:
        filters = b''.join(tag('MaterialName', ('NameProperty',), name(item)) + none for item in row['filters'])
        authored += tag('Name', ('NameProperty',), name(row['name']))
        authored += tag('LODIndex', ('IntProperty',), pack('<i', row['lod']))
        if 'areas' in row:
            authored += tag('bSupportUniformlyDistributedSampling', ('BoolProperty',), flags=16)
        authored += tag('MaterialFilters', MATERIAL_TYPES, pack('<i', len(row['filters'])) + filters)
        authored += tag('BoneFilters', BONE_TYPES, bytes(4)) + none
        # FSkeletalMeshSamplingRegionBuiltData::Serialize with Dev-Niagara version 1.
        sampler = _area_table(row['areas']) if 'areas' in row else bytes(12)
        built += _int_array(row['triangles']) + _int_array(row['bones']) + sampler + _int_array(row['vertices'])
    whole = tag('WholeMeshBuiltData', WHOLE_TYPES, pack('<i', lod_count) + bytes(lod_count * 12), flags=8)
    cached = whole + tag('RegionBuiltData', REGION_BUILT_TYPES, built, flags=8) + none
    return tag('Regions', REGION_TYPES, authored) + tag('BuiltData', BUILT_TYPES, cached) + none


def verify_sampling(fields, regions, lod_count, names, tags, field, read_array, read_name, require):
    authored_data = field(fields, 'Regions', REGION_TYPES)
    authored = _read_regions(authored_data, regions, names, tags, field, read_array, read_name, require)
    cache = field(fields, 'BuiltData', BUILT_TYPES)
    cached, end = tags(b'\0' + cache, names)
    require(end == len(cache) + 1 and len(cached) == 2, '回读的采样缓存格式无效')
    whole = field(cached, 'WholeMeshBuiltData', WHOLE_TYPES, 8)
    require(whole == pack('<i', lod_count) + bytes(lod_count * 12), '回读的整网格采样与 LOD 不符')

    # Decode the actual alias distribution independently of the table builder.
    regional = field(cached, 'RegionBuiltData', REGION_BUILT_TYPES, 8)
    pos = 0
    def consume(expected):
        nonlocal pos
        require(regional.startswith(expected, pos), '回读的分区采样索引与成品渲染分段不符')
        pos += len(expected)
    consume(pack('<i', len(regions)))
    for report, row in zip(authored, regions, strict=True):
        consume(_int_array(row['triangles']))
        consume(_int_array(row['bones']))
        if 'areas' in row:
            areas = row['areas']
            n = len(areas)
            require(pos + 12 + 8*n <= len(regional), '面积采样缓存被截断')
            consume(pack('<i', n))
            probs = unpack_from(f'<{n}f', regional, pos)
            pos += 4*n
            consume(pack('<i', n))
            aliases = unpack_from(f'<{n}i', regional, pos)
            pos += 4*n
            total, = unpack_from('<f', regional, pos)
            pos += 4
            actual = list(probs)
            for prob, alias in zip(probs, aliases, strict=True):
                require(0 <= prob <= 1 and 0 <= alias < n, '回读的采样概率或别名索引无效')
                actual[alias] += 1.0 - prob
            expected = fsum(areas)
            require(isclose(total, expected, rel_tol=1e-6) and
                    all(isclose(p, area*n/expected if expected else 1.0, rel_tol=1e-6, abs_tol=1e-6)
                        for p, area in zip(actual, areas, strict=True)), '采样概率与成品三角形面积不符')
            report.update(weighted=True, total_area=total)
        else:
            consume(bytes(12))
        consume(_int_array(row['vertices']))
        report.update(triangles=len(row['triangles']), vertices=len(row['vertices']), bones=len(row['bones']))
    require(pos == len(regional), '采样缓存包含多余字节')
    return authored


def _read_regions(data, regions, names, tags, field, read_array, read_name, require):
    result = []
    for (fields, _), row in zip(read_array(data, names, len(regions), tags), regions, strict=True):
        name = read_name(field(fields, 'Name', ('NameProperty',)), names)
        require(name == row['name'] and field(fields, 'LODIndex', ('IntProperty',)) == pack('<i', row['lod']), f'回读的采样区域 {name} 与原始设置不符')
        filters = field(fields, 'MaterialFilters', MATERIAL_TYPES)
        found = []
        for item, _ in read_array(filters, names, len(row['filters']), tags):
            require(len(item) == 1, '回读的采样材质过滤字段无效')
            found.append(read_name(field(item, 'MaterialName', ('NameProperty',)), names))
        if 'areas' in row:
            require(not field(fields, 'bSupportUniformlyDistributedSampling', ('BoolProperty',), 16), '面积采样标记无效')
        require(found == row['filters'] and len(fields) == 4 + ('areas' in row) and field(fields, 'BoneFilters', BONE_TYPES) == bytes(4),
                f'回读的采样区域 {name} 过滤器不符')
        result.append(dict(name=name, lod=row['lod'], materials=found))
    return result
