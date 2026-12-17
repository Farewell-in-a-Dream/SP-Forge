# SPDX-License-Identifier: GPL-3.0-or-later
"""Build tagged UE 5.4 sampling data for an edited hair mesh."""

from struct import pack


NIAGARA_VERSION = pack('<4I', 0xF2AED0AC, 0x9AFE416F, 0x8664AA7F, 0xFA26D6FC)
SAMPLING_TYPES = ('StructProperty', 'SkeletalMeshSamplingInfo', '/Script/Engine')
BUILT_TYPES = ('StructProperty', 'SkeletalMeshSamplingBuiltData', '/Script/Engine')
REGION_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegion', '/Script/Engine')
MATERIAL_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegionMaterialFilter', '/Script/Engine')
BONE_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegionBoneFilter', '/Script/Engine')
WHOLE_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingLODBuiltData', '/Script/Engine')
REGION_BUILT_TYPES = ('ArrayProperty', 'StructProperty', 'SkeletalMeshSamplingRegionBuiltData', '/Script/Engine')
_EMPTY_SAMPLER = {'Prob': [], 'Alias': [], 'TotalWeight': 0.0}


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
        require(region['bSupportUniformlyDistributedSampling'] is False and region['BoneFilters'] == [],
                f'采样区域 {name} 使用了加权采样或骨骼过滤')
        filters = region['MaterialFilters']
        require(isinstance(filters, list) and all(isinstance(row, dict) and set(row) == {'MaterialName'} and valid_name(row['MaterialName']) for row in filters),
                f'采样区域 {name} 的原始材质过滤无效')
        filters = [row['MaterialName'] for row in filters]
        require(isinstance(cache, dict) and set(cache) == {'TriangleIndices', 'Vertices', 'BoneIndices', 'AreaWeightedSampler'}
                and cache['AreaWeightedSampler'] == _EMPTY_SAMPLER, f'采样区域 {name} 的原始缓存格式无效')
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
        regions.append(dict(name=name, lod=level, filters=filters, source_slots=[material_names[s['MaterialIndex']] for s in sections]))

    require(len(regions) == len({row['name'].casefold() for row in regions}), '采样区域名称重复')
    return dict(bone_count=bone_count, regions=regions)


def build_sampling_regions(sampling, slots, resolved, sections, raw_bones):
    bone_count = sampling['bone_count']
    if bone_count is not None and bone_count < raw_bones:
        raise ValueError('头发采样区域的骨骼数少于实际原始骨骼数')
    bones = list(range(bone_count or 0))
    result = []
    for native in sampling['regions']:
        filters = list(native['filters'])
        triangles, vertices = [], []
        for slot, original, section in zip(slots, resolved, sections, strict=True):
            # Preserve the slots that were active in the region's original LOD.
            # Our LODs share the edited mesh and may have sections absent from that LOD.
            if slot.get('placeholder') or original['slot'] not in native['source_slots']:
                continue
            if filters and slot['slot'] != original['slot'] and slot['slot'] not in filters:
                filters.append(slot['slot'])
            triangles.extend(range(section['idx'], section['idx'] + section['triangles'] * 3, 3))
            vertices.extend(range(section['first'], section['first'] + section['verts']))
        result.append(dict(name=native['name'], lod=native['lod'], filters=filters, triangles=triangles, vertices=vertices, bones=bones))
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
        authored += tag('MaterialFilters', MATERIAL_TYPES, pack('<i', len(row['filters'])) + filters)
        authored += tag('BoneFilters', BONE_TYPES, bytes(4)) + none
        # FSkeletalMeshSamplingRegionBuiltData::Serialize with Dev-Niagara version 1.
        built += _int_array(row['triangles']) + _int_array(row['bones']) + bytes(12) + _int_array(row['vertices'])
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

    # Native field order, including the empty probability table and the vertex list.
    regional = field(cached, 'RegionBuiltData', REGION_BUILT_TYPES, 8)
    expected = pack('<i', len(regions)) + b''.join(_int_array(row['triangles']) + _int_array(row['bones']) + bytes(12) +
                                                   _int_array(row['vertices']) for row in regions)
    require(regional == expected, '回读的分区采样索引与成品渲染分段不符')
    return [dict(profile, triangles=len(row['triangles']), vertices=len(row['vertices']), bones=len(row['bones']))
            for profile, row in zip(authored, regions, strict=True)]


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
        require(found == row['filters'] and len(fields) == 4 and field(fields, 'BoneFilters', BONE_TYPES) == bytes(4),
                f'回读的采样区域 {name} 过滤器不符')
        result.append(dict(name=name, lod=row['lod'], materials=found))
    return result
