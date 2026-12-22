# SPDX-License-Identifier: GPL-3.0-or-later
"""Silver Palace meshes that use only a rendering physics asset."""

from math import isfinite
import re
from struct import pack, unpack_from

if __package__:
    from .hair_sampling import NIAGARA_VERSION, SAMPLING_TYPES, build_sampling_regions, read_sampling_profile, verify_sampling
else:
    from hair_sampling import NIAGARA_VERSION, SAMPLING_TYPES, build_sampling_regions, read_sampling_profile, verify_sampling


DYNAMIC_SLOTS = ('ArrayProperty', 'StructProperty', 'DynamicUpdatedParameterInfo', '/Script/Engine')
DYNAMIC_PARAMS = ('ArrayProperty', 'StructProperty', 'DynamicUpdatedParameter', '/Script/Engine')
DYNAMIC_OPERATION = ('EnumProperty', 'EDynamicParamOpType', '/Script/Engine', 'ByteProperty')
COMPONENT_SETTINGS = ('StructProperty', 'ComponentPreSettings', '/Script/Engine')
_COMPONENT_SWITCHES = (
    'bSetCastInsetShadow', 'bShadowGroupRoot', 'bSortTriangles', 'bUseFixedSkelBounds',
    'bIgnoreShadowCastOnFace', 'bIgnoreShadowCastOnHair', 'bNeverCullShadow',
    'bUseHalfVectorFactor', 'bIsCartoonFace',
)
_OPERATIONS = ('EDynamicParamOpType::BONE_ALL', 'EDynamicParamOpType::BONE_POS_ONLY', 'EDynamicParamOpType::BONE_POS_ONLY_W')
_HAIR_NAME = re.compile(r'(?:^|_)Hair[0-9]*$', re.IGNORECASE)
_PACKAGE = re.compile(r'/Game(?:/[A-Za-z0-9_-]+)+')
_PRINTABLE_NAME = re.compile(r'[ -~]{1,1023}')
_SECTION_FLAGS = ('bCastShadow', 'bVisibleInRayTracing')


def is_hair_name(name):
    return isinstance(name, str) and _HAIR_NAME.search(name) is not None


def render_profile(plan):
    """Share serialization without routing accessories into the hair package."""
    if not plan:
        return None
    if 'hair_profile' in plan and 'accessory_profile' in plan:
        raise ValueError('同一网格包含两份渲染属性')
    return plan.get('hair_profile', plan.get('accessory_profile'))


def _require(condition, detail):
    if not condition:
        raise ValueError(f'网格渲染属性 · {detail}')


def _package(reference):
    path = reference.get('ObjectPath') if isinstance(reference, dict) else None
    package = path.split('.', 1)[0] if isinstance(path, str) else ''
    _require(_PACKAGE.fullmatch(package), '无效的原始 UE 长包名')
    return package


def _is_name(value):
    return isinstance(value, str) and _PRINTABLE_NAME.fullmatch(value) is not None


def _source_sections(models, lod_count, material_count):
    if models is None:
        return None, None
    _require(isinstance(models, list) and len(models) == lod_count, '原始渲染分段与 LOD 数量不符')
    all_sections = []
    flags = {}
    for level, model in enumerate(models):
        sections = model.get('Sections') if isinstance(model, dict) else None
        _require(isinstance(sections, list) and sections, f'LOD {level} 缺少原始渲染分段')
        base_index = base_vertex = 0
        for row in sections:
            _require(isinstance(row, dict) and type(row.get('MaterialIndex')) is int
                     and 0 <= row['MaterialIndex'] < material_count, f'LOD {level} 的分段材质索引无效')
            _require(all(type(row.get(key)) is int and 0 < row[key] <= 0x7fffffff for key in ('NumVertices', 'NumTriangles'))
                     and row.get('BaseIndex') == base_index and row.get('BaseVertexIndex') == base_vertex,
                     f'LOD {level} 的渲染分段范围无效')
            base_index += row['NumTriangles'] * 3
            base_vertex += row['NumVertices']
            section = {key: row.get(key) for key in _SECTION_FLAGS}
            _require(all(type(value) is bool for value in section.values()), f'LOD {level} 缺少阴影或光追可见性')
            _require(flags.setdefault(row['MaterialIndex'], section) == section, '同一材质的原始分段可见性随 LOD 变化')
        all_sections.append(sections)
    _require(set(flags) == set(range(material_count)), '找不到原始材质槽的分段属性')
    return all_sections, flags


def read_render_profile(mesh_export, slots):
    """Return JSON-safe property data in the source mesh's native slot order."""
    if not isinstance(mesh_export, dict) or mesh_export.get('Type') not in ('SkeletalMesh', 'USkeletalMesh'):
        return None
    props = mesh_export.get('Properties')
    materials = mesh_export.get('SkeletalMaterials')
    _require(isinstance(props, dict) and isinstance(materials, list), '缺少网格属性或材质槽')
    # An unparseable reference must not be mistaken for an intentionally absent one.
    for key in ('PhysicsAsset', 'Physics', 'ShadowPhysicsAsset', 'PostProcessAnimBlueprint',
                'PostProcessAnimationBlueprint', 'PostProcessAnimInstance'):
        _require(key not in props and key not in mesh_export, f'存在 {key}，不能按仅渲染物理的网格导出')
    _require(all(isinstance(row, dict) for row in materials), '无效的材质槽')
    names = [row.get('MaterialSlotName') for row in materials]
    _require(names and all(_is_name(name) for name in names), '无效的材质槽名')
    _require(names == list(slots) and len(set(names)) == len(names), '原始材质槽顺序不符')
    # Optional UE fields can be omitted, explicitly empty or defined per slot.
    # Keep these cases distinct and never create another character's parameters.
    array_keys = ('MaterialSlotRenderOrders', 'MaterialSlotDynamicParameters')
    absent = [key for key in (*array_keys, 'ComponentPreSettings', 'bEnableManualSort') if key not in props]
    empty = [key for key in array_keys if props.get(key) == []]
    orders = props.get('MaterialSlotRenderOrders', [])
    parameters = props.get('MaterialSlotDynamicParameters', [])
    if orders == []:orders = [0] * len(names)
    if parameters == []:parameters = [{'ParamInfos': []}] * len(names)
    _require(isinstance(orders, list) and len(orders) == len(names) and all(type(v) is int and 0 <= v <= 255 for v in orders),
             '材质渲染顺序与原始材质槽不符')
    _require(isinstance(parameters, list) and len(parameters) == len(names), '材质动态参数与原始材质槽不符')

    material_slots = []
    for material, name, order, parameter in zip(materials, names, orders, parameters):
        _require(isinstance(parameter, dict) and set(parameter) == {'ParamInfos'} and isinstance(parameter['ParamInfos'], list),
                 f'{name} 的动态参数组字段不受支持')
        params = []
        for info in parameter['ParamInfos']:
            _require(isinstance(info, dict) and set(info) == {'ParamName', 'SocketName', 'LayerIndex', 'Operation'}, f'{name} 的动态参数字段不受支持')
            _require(all(_is_name(info[k]) for k in ('ParamName', 'SocketName')),
                     f'{name} 的动态参数名或骨骼名无效')
            _require(type(info['LayerIndex']) is int and -1 <= info['LayerIndex'] <= 0x7fffffff and info['Operation'] in _OPERATIONS,
                     f'{name} 的动态参数层级或操作无效')
            params.append(dict(info))
        material_slots.append(dict(slot=name, material=_package(material.get('Material')), render_order=order, params=params))

    settings = props.get('ComponentPreSettings', {})
    _require(isinstance(settings, dict) and set(settings).issubset(_COMPONENT_SWITCHES)
             and all(type(v) is bool for v in settings.values()), 'ComponentPreSettings 存在不支持的字段')
    manual_sort = props.get('bEnableManualSort')
    _require('bEnableManualSort' in absent or type(manual_sort) is bool, '缺少有效的 bEnableManualSort')
    lods = props.get('LODInfo')
    _require(isinstance(lods, list) and 1 <= len(lods) <= 12, '无效的 LODInfo')
    screens = []
    cpu_access = []
    for level, lod in enumerate(lods):
        screen = lod.get('ScreenSize') if isinstance(lod, dict) else None
        _require(isinstance(screen, dict) and screen.get('bCooked') is True and screen.get('PerPlatform') is None,
                 f'LOD {level} 的 ScreenSize 格式不受支持')
        value = screen.get('Default')
        _require(type(value) in (int, float) and 0 < value < 3.402823466e38 and isfinite(value) and value == screen.get('Value'),
                 f'LOD {level} 的 ScreenSize 无效')
        screens.append(value)
        cpu = lod.get('bAllowCPUAccess')
        _require(type(cpu) is bool, f'LOD {level} 缺少有效的 bAllowCPUAccess')
        cpu_access.append(cpu)
    _require(all(a > b for a, b in zip(screens, screens[1:])), 'LOD ScreenSize 须严格递减')
    rendering_ref = props.get('RenderingPhysicsAsset')
    rendering = _package(rendering_ref)
    _require(rendering_ref.get('ObjectName') == f"PhysicsAsset'{rendering.rsplit('/', 1)[-1]}'",
             'RenderingPhysicsAsset 的对象名与其原始包名不符')
    lod_sections, flags = _source_sections(mesh_export.get('LODModels'), len(screens), len(names))
    if flags is not None:
        for index, row in enumerate(material_slots):
            row['section_flags'] = flags[index]
    sampling = read_sampling_profile(props.get('SamplingInfo'), lod_sections, names, _require, _is_name)
    return dict(absent=absent, empty=empty, screens=screens, cpu_access=cpu_access, rendering=rendering, material_slots=material_slots, sampling=sampling,
                component_settings={key: settings[key] for key in _COMPONENT_SWITCHES if key in settings}, manual_sort=manual_sort)


def render_slots(plan):
    """Resolve each edited slot to the property data of its original material."""
    source = render_profile(plan)['material_slots']
    by_name = {row['slot']: row for row in source}
    by_material = {}
    for row in source:
        by_material.setdefault(row['material'], []).append(row)
    result = []
    for row in plan['slots']:
        original = by_name.get(row['slot'])
        if original is None:
            candidates = by_material.get(row['material'], [])
            original = candidates[0] if candidates else None
            _require(all(original.get(key) == other.get(key) for other in candidates[1:]
                         for key in ('render_order', 'params', 'section_flags')),
                     f'新增槽 {row["slot"]} 的材质对应多个渲染设置不同的原槽，无法确定继承来源')
        _require(original is not None and original['material'] == row['material'], f'无法匹配材质槽 {row["slot"]} 的原始渲染设置')
        result.append(original)
    return result


def _field(fields, key, types, flags=0):
    row = fields.get(key)
    _require(row is not None and row[3] == list(types) and row[4] == flags and len(row[-1]) == row[2], f'{key} 的属性类型或大小不符')
    return row[-1]


def _read_array(data, names, count, tags):
    _require(len(data) >= 4 and unpack_from('<i', data)[0] == count, '结构数组数量不符')
    data = b'\0' + data[4:]
    for _ in range(count):
        fields, end = tags(data, names)
        yield fields, data
        data = b'\0' + data[end:]
    _require(data == b'\0', '结构数组有额外字节')


def _read_name(data, names):
    _require(len(data) == 8, 'FName 大小不符')
    index, number = unpack_from('<II', data)
    _require(index < len(names) and number <= 0x7fffffff, 'FName 索引不符')
    return f'{names[index]}_{number - 1}' if number else names[index]


def _read_parameters(fields, data, names):
    operation = _field(fields, 'Operation', DYNAMIC_OPERATION)
    start = fields['Operation'][0] + 8
    children = [unpack_from('<I', data, start + i * 12 + 8)[0] for i in range(4)]
    _require(children == [2, 1, 0, 0], 'Operation 的枚举类型参数不符')
    layer = _field(fields, 'LayerIndex', ('IntProperty',))
    _require(len(layer) == 4 and len(fields) == 4, '动态参数结构不符')
    return dict(ParamName=_read_name(_field(fields, 'ParamName', ('NameProperty',)), names),
                SocketName=_read_name(_field(fields, 'SocketName', ('NameProperty',)), names),
                LayerIndex=unpack_from('<i', layer)[0], Operation=_read_name(operation, names))


def verify_render_profile(a, plan, *, decoded=None):
    """Read the written game export and check the fields against the build plan."""
    profile = render_profile(plan)
    if profile is None:
        return None

    from sp54layout import decode, getbody, tags
    from sp_global import _parse_name_batch
    from sp_pack import objecthash
    from sp_profile import versions

    header, names, _, export, _ = getbody(a)
    props, _ = tags(export, names)
    mesh = decoded if decoded is not None else decode(a)
    slots = render_slots(plan)
    count = len(slots)
    _require([name for name, _ in mesh['slots']] == [s['slot'] for s in plan['slots']], '回读的材质槽与计划不符')
    def optional(key):
        present = key not in profile.get('absent', ())
        _require((key in props) == present, f'{key} 的存在性与原始网格不符')
        return present

    expected_orders = [row['render_order'] for row in slots]
    if optional('MaterialSlotRenderOrders'):
        orders = _field(props, 'MaterialSlotRenderOrders', ('ArrayProperty', 'ByteProperty'))
        expected = [] if 'MaterialSlotRenderOrders' in profile.get('empty', ()) else expected_orders
        _require(orders == pack('<I', len(expected)) + bytes(expected), '回读的材质渲染顺序不符')

    if optional('MaterialSlotDynamicParameters'):
        params = _field(props, 'MaterialSlotDynamicParameters', DYNAMIC_SLOTS)
        dynamic = [] if 'MaterialSlotDynamicParameters' in profile.get('empty', ()) else slots
        for (fields, _), row in zip(_read_array(params, names, len(dynamic), tags), dynamic, strict=True):
            items = _field(fields, 'ParamInfos', DYNAMIC_PARAMS)
            actual = [_read_parameters(fields, data, names) for fields, data in _read_array(items, names, len(row['params']), tags)]
            _require(len(fields) == 1 and actual == row['params'], f'{row["slot"]} 的回读动态参数不符')

    expected_settings = profile['component_settings']
    if optional('ComponentPreSettings'):
        settings = _field(props, 'ComponentPreSettings', COMPONENT_SETTINGS)
        fields, end = tags(b'\0' + settings, names)
        _require(end == len(settings) + 1 and set(fields) == set(expected_settings), '回读的 ComponentPreSettings 字段不符')
        for key, value in expected_settings.items():
            _require(not _field(fields, key, ('BoolProperty',), 16 if value else 0), f'{key} 的布尔值载荷无效')
    if optional('bEnableManualSort'):
        _require(not _field(props, 'bEnableManualSort', ('BoolProperty',), 16 if profile['manual_sort'] else 0), 'bEnableManualSort 的布尔值载荷无效')

    paths, _ = _parse_name_batch(a[header[12]:header[1]])
    rendering = _field(props, 'RenderingPhysicsAsset', ('ObjectProperty',))
    _require(len(rendering) == 4, 'RenderingPhysicsAsset 的大小无效')
    index = -1 - unpack_from('<i', rendering)[0]
    _require(0 <= index < (header[8] - header[7]) // 8, 'RenderingPhysicsAsset 导入索引无效')
    imported = unpack_from('<Q', a, header[7] + 8 * index)[0]
    path_index = (imported >> 32) & 0x3fffffff
    hash_index = imported & 0xffffffff
    expected_path = profile['rendering']
    _require(imported >> 62 == 2 and path_index < len(paths) and paths[path_index] == expected_path
             and hash_index < (header[7] - header[6]) // 8, 'RenderingPhysicsAsset 导入包不符')
    _require(unpack_from('<Q', a, header[6] + 8 * hash_index)[0] == objecthash(expected_path.rsplit('/', 1)[-1]),
             'RenderingPhysicsAsset 导入对象不符')
    for key, optional in (('PhysicsAsset', 'phys'), ('ShadowPhysicsAsset', 'shadow'), ('PostProcessAnimBlueprint', 'post')):
        if not plan.get(optional) and (optional != 'post' or not ((plan.get('controls') and not plan.get('passive_palette')) or plan.get('visibility_sync') or any(c['enabled'] for c in plan.get('physics_chains',())))) and key in props:
            _require(_field(props, key, ('ObjectProperty',)) == bytes(4), f'写入了未配置的 {key} 引用')

    screens = profile['screens']
    _require(mesh['n'] == len(screens), '回读的 LOD 数量不符')
    lod_info = _field(props, 'LODInfo', ('ArrayProperty', 'StructProperty', 'SkeletalMeshLODInfo', '/Script/Engine'))
    map_bytes = pack(f'<{count + 1}i', count, *range(count))
    for level, (fields, _) in enumerate(_read_array(lod_info, names, len(screens), tags)):
        screen = _field(fields, 'ScreenSize', ('StructProperty', 'PerPlatformFloat', '/Script/Engine'), 8)
        _require(screen == pack('<if', 1, screens[level]), f'LOD {level} 回读的距离阈值不符')
        material_map = _field(fields, 'LODMaterialMap', ('ArrayProperty', 'IntProperty'))
        _require(material_map == (map_bytes if level else bytes(4)), f'LOD {level} 回读的分段材质映射不符')
        cpu_access = _field(fields, 'bAllowCPUAccess', ('BoolProperty',), 16 if profile['cpu_access'][level] else 0)
        _require(not cpu_access, f'LOD {level} 的 bAllowCPUAccess 载荷无效')

    sections = mesh['first']['sections']
    _require([s['mat'] for s in sections] == list(range(count)), 'LOD0 回读的渲染分段顺序不符')
    section_flags = []
    for section, row in zip(sections, slots, strict=True):
        flags = row.get('section_flags')
        if flags is not None:
            _require(all(section[key] == value for key, value in flags.items()), f'{row["slot"]} 的回读分段可见性不符')
        section_flags.append(flags)
    lod_centers = _field(props, 'LODCenterPoints', ('ArrayProperty', 'StructProperty', 'LODCenterPoint', '/Script/Engine'))
    for fields, _ in _read_array(lod_centers, names, len(screens), tags):
        centers = _field(fields, 'SectionCenterPoints', ('ArrayProperty', 'StructProperty', 'SectionCenterPoint', '/Script/Engine'))
        for section, (bounds, _) in zip(sections, _read_array(centers, names, count, tags), strict=True):
            for key, axis in (('CenterPoint', 'center'), ('HalfLocalBounds', 'extent')):
                value = _field(bounds, key, ('StructProperty', 'Vector3f', '/Script/CoreUObject'), 8)
                _require(value == pack('<3f', *section[axis]), '回读的分段包围盒与重建网格不符')

    sampling_report = None
    sampling = profile.get('sampling')
    if sampling is not None:
        _require(versions(a).get(NIAGARA_VERSION, (None,))[0] == 1, '回读的 Niagara 网格采样版本不符')
        data = _field(props, 'SamplingInfo', SAMPLING_TYPES)
        fields, end = tags(b'\0' + data, names)
        _require(len(fields) == 2 and end == len(data) + 1, '回读的 SamplingInfo 字段不符')
        regions = build_sampling_regions(sampling, plan['slots'], slots, mesh['first'], mesh['bones'], export)
        sampling_report = verify_sampling(fields, regions, len(screens), names, tags, _field, _read_array, _read_name, _require)

    return dict(rendering=expected_path, screens=screens, cpu_access=profile['cpu_access'], render_orders=expected_orders, component_settings=expected_settings,
                manual_sort=profile['manual_sort'], dynamic_parameters=[row['params'] for row in slots], sampling_regions=sampling_report,
                section_flags=section_flags, sections_per_lod=[count] * len(screens))
