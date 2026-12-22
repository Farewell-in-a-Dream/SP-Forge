# SPDX-License-Identifier: GPL-3.0-or-later
"""Embed a UE 5.4 input-pose AnimBP in a native SP skeletal mesh."""
from collections import namedtuple
from sp_pack import namehash, objecthash
from struct import Struct, pack, pack_into, unpack_from

SUMMARY = Struct('<13I')
EXPORT = Struct('<QQIIQQQQQII')
COMMAND = Struct('<II')
DEPENDENCY_HEADER = Struct('<i4I')
BULK = Struct('<qqqII')
SKELETAL_MESH = 0x42D93E6ACFCE1861
FOOTER = b'\xc1\x83\x2a\x9e'


def require(condition, message):
    if not condition:
        raise ValueError(message)


class NameBatch:
    def __init__(self, blob, start):
        count, string_size, self.algorithm = unpack_from('<IIQ', blob, start)
        require(count > 0 and self.algorithm == 0xC1640000, 'Unexpected Zen name map')
        hashes = start + 16
        headers = hashes + 8 * count
        cursor = headers + 2 * count
        self.end = cursor + string_size
        self.hashes = bytearray(blob[hashes:headers])
        self.headers = bytearray(blob[headers:cursor])
        self.strings = bytearray(blob[cursor:self.end])
        self.names = []
        for (header,) in Struct('>H').iter_unpack(self.headers):
            wide = bool(header & 0x8000)
            end = cursor + (header & 0x7FFF) * (2 if wide else 1)
            self.names.append(blob[cursor:end].decode('utf-16-le' if wide else 'latin-1'))
            cursor = end
        require(cursor == self.end, 'Invalid Zen name batch length')
        self.indices = {name.lower(): i for i, name in reversed(list(enumerate(self.names)))}

    def add(self, name):
        lower = name.lower()
        if lower not in self.indices:
            self.indices[lower] = len(self.names)
            self.names.append(name)
            self.hashes += pack('<Q', namehash(lower.encode('ascii')))
            value = name.encode('ascii')
            self.headers += pack('>H', len(value))
            self.strings += value
        return self.indices[lower]

    def encode(self):
        return (
            pack('<IIQ', len(self.names), len(self.strings), self.algorithm)
            + self.hashes
            + self.headers
            + self.strings
        )


def object_tag(name_index, type_index, value, inner_index=None):
    tag = pack('<IIII', name_index, 0, type_index, 0)
    if inner_index is None:
        tag += pack('<I', 0)
    else:
        tag += pack('<IIII', 1, inner_index, 0, 0)
    return tag + pack('<IB', len(value), 0) + value


ANIM_BLUEPRINT_CLASS = 0x6C00F707978C8EF5
ANIM_CURVE_METADATA = 0x49CDE7B092534100
EFFECT_ASSET_USER_DATA = 0x43032B90CFF59C77
EXTERNAL = 2 << 62
NULL_OBJECT = (1 << 64) - 1
INDEX_MASK = (1 << 30) - 1
POST_PROCESS = 'PostProcessAnimBlueprint'
FORTNITE_MAIN = bytes.fromhex('86181d60844f64acded316aad6c7ea0d')
Tag = namedtuple('Tag', 'name types flags start value end')


def u32(blob, pos):
    return unpack_from('<I', blob, pos)[0]


def i32(blob, pos):
    return unpack_from('<i', blob, pos)[0]


def display(names, index, number):
    return f'{names[index]}_{number - 1}' if number else names[index]


class ZenPackage:
    def __init__(self, blob):
        self.blob = blob
        self.summary = SUMMARY.unpack_from(blob)
        self.header = self.summary[1]
        self.version = unpack_from('<4I', blob, SUMMARY.size)
        require(
            self.summary[0] == 1
            and self.version[:3] == (3, 522, 1012)
            and self.summary[4] & 0x80002200 == 0x80000200,
            'Expected a versioned UE 5.4 cooked Zen package with tagged properties',
        )
        starts = (*self.summary[6:13], self.header)
        require(
            starts == tuple(sorted(starts)) and starts[-1] < len(blob) and blob.endswith(FOOTER),
            'Invalid Zen summary or footer',
        )
        self.version_end = 72 + 20 * u32(blob, 68)
        self.custom_versions = dict(Struct('<16si').iter_unpack(blob[72:self.version_end]))
        self.names = NameBatch(blob, self.version_end)
        (pad,) = unpack_from('<Q', blob, self.names.end)
        bulk_at = self.names.end + 8 + pad
        (bulk_size,) = unpack_from('<Q', blob, bulk_at)
        require(pad < 8 and bulk_at + 8 + bulk_size == starts[0], 'Invalid Zen bulk map')
        self.bulk = list(BULK.iter_unpack(blob[bulk_at + 8 : starts[0]]))
        self.path = display(self.names.names, *self.summary[2:4])
        hashes, imports, exports, commands, headers, dependencies, self.package_names = (
            blob[start:end] for start, end in zip(starts, starts[1:])
        )
        self.hash_blob = hashes
        self.import_blob = imports
        self.hashes = [v for (v,) in Struct('<Q').iter_unpack(hashes)]
        self.imports = [v for (v,) in Struct('<Q').iter_unpack(imports)]
        self.exports = list(EXPORT.iter_unpack(exports))
        self.commands = list(COMMAND.iter_unpack(commands))
        self.deps = [v for (v,) in Struct('<i').iter_unpack(dependencies)]
        self.dep_headers = list(DEPENDENCY_HEADER.iter_unpack(headers))
        n = len(self.exports)
        require(
            len(self.dep_headers) == n
            and len(self.commands) == 2 * n
            and set(self.commands) == {(i, t) for i in range(n) for t in (0, 1)},
            'Invalid Zen export command tables',
        )
        self.payload = blob[self.header:-4]
        cursor = 0
        # UE5.4 seeks to CookedSerialOffset for each command, independently of
        # its dependency order. Editor-converted BPs often use export-map order.
        for row in sorted(self.exports):
            offset, size = row[:2]
            require(offset == cursor, f'Non-contiguous serialized export area in {self.path}')
            cursor += size
        require(cursor == len(self.payload), f'Unmapped trailing Zen export data in {self.path}')
        if u32(self.package_names, 0):
            imported = NameBatch(self.package_names, 0)
            numbers = self.package_names[imported.end:]
            require(len(numbers) == 4 * len(imported.names), 'Invalid imported package numbers')
            self.packages = [
                display(imported.names, i, u32(numbers, 4 * i))
                for i in range(len(imported.names))
            ]
        else:
            require(self.package_names == bytes(4), 'Unexpected empty imported package names')
            self.packages = []
        for ref in self.imports:
            if ref >> 62 == 2:
                self.external(ref)

    def external(self, ref):
        require(ref >> 62 == 2, f'Expected an external asset import in {self.path}')
        package = (ref >> 32) & INDEX_MASK
        hash_index = ref & 0xFFFFFFFF
        require(
            package < len(self.packages) and hash_index < len(self.hashes),
            f'Invalid external asset import in {self.path}',
        )
        return package, self.packages[package], self.hashes[hash_index]

    def dep_groups(self, export):
        first, *counts = self.dep_headers[export]
        require(
            sum(counts) == 0 or 0 <= first <= len(self.deps) - sum(counts),
            f'Invalid dependency range in {self.path}',
        )
        groups = []
        for count in counts:
            groups.append(self.deps[first : first + count] if count else [])
            first += count
        return groups


class TaggedSerial:
    """Record proven FName and FPackageIndex fields before changing either namespace."""

    def __init__(self, serial, names):
        require(serial and serial[0] == 0, 'Unexpected UObject serialization flags')
        self.serial = serial
        self.names = names
        self.name_fields = {}
        self.refs = {}
        self.top, self.terminator = self.read_properties(1, len(serial))

    def name(self, pos):
        index, number = unpack_from('<II', self.serial, pos)
        require(index < len(self.names), f'Invalid serialized FName at {pos}')
        self.name_fields[pos] = index
        return display(self.names, index, number)

    def read_properties(self, cursor, end):
        tags = {}
        while cursor + 8 <= end:
            start = cursor
            name = self.name(cursor)
            if name == 'None':
                return tags, cursor
            cursor += 8
            pending = 1
            types = []
            while pending:
                require(cursor + 12 <= end and len(types) < 16, f'Invalid type tree for {name}')
                types.append(self.name(cursor))
                pending += u32(self.serial, cursor + 8) - 1
                cursor += 12
            size, flags = unpack_from('<IB', self.serial, cursor)
            require(not flags & 0xE4, f'Unsupported tag flags for {name}')
            cursor += 5 + (4 if flags & 1 else 0) + (16 if flags & 2 else 0)
            tag = Tag(name, types, flags, start, cursor, cursor + size)
            require(tag.end <= end and name not in tags, f'Invalid or duplicate tagged property {name}')
            tags[name] = tag
            self.read_value(tag)
            cursor = tag.end
        raise ValueError('Missing tagged property terminator')

    def read_value(self, tag):
        kind = tag.types[0]
        at, end = tag.value, tag.end
        size = end - at
        if kind == 'ObjectProperty':
            require(size == 4, f'Invalid object reference size for {tag.name}')
            self.refs[at] = i32(self.serial, at)
        elif kind == 'ArrayProperty':
            if tag.flags & 8:
                require(
                    tag.types[1:] in (
                        ['StructProperty', 'SkeletalMeshSamplingLODBuiltData', '/Script/Engine'],
                        ['StructProperty', 'SkeletalMeshSamplingRegionBuiltData', '/Script/Engine'],
                    ),
                    f'Unsupported native array {tag.name}',
                )
                return
            require(size >= 4, f'Missing array count for {tag.name}')
            count = u32(self.serial, at)
            first = at + 4
            inner = tag.types[1]
            if inner == 'StructProperty':
                for _ in range(count):
                    _, terminator = self.read_properties(first, end)
                    first = terminator + 8
                require(first == end, f'Invalid tagged array size for {tag.name}')
            else:
                item_size = {
                    'ObjectProperty': 4,
                    'NameProperty': 8,
                    'IntProperty': 4,
                    'ByteProperty': 1,
                    'UInt32Property': 4,
                    'FloatProperty': 4,
                }
                require(
                    inner in item_size and size == 4 + count * item_size[inner],
                    f'Unsupported array payload for {tag.name}',
                )
                if inner == 'ObjectProperty':
                    for pos in range(first, end, 4):
                        self.refs[pos] = i32(self.serial, pos)
                elif inner == 'NameProperty':
                    for pos in range(first, end, 8):
                        self.name(pos)
        elif kind == 'StructProperty':
            if tag.flags & 8:
                if tag.types[1] in ('PerPlatformFloat', 'PerPlatformInt'):
                    require(
                        size == 8 and u32(self.serial, at) == 1,
                        f'Uncooked per-platform name map in {tag.name}',
                    )
                else:
                    require(
                        {'Vector3f': 12, 'IntPoint': 8, 'Guid': 16}.get(tag.types[1]) == size,
                        f'Unsupported native struct {tag.types[1]}',
                    )
            else:
                _, terminator = self.read_properties(at, end)
                require(terminator + 8 == end, f'Invalid nested end for {tag.name}')
        elif kind in ('NameProperty', 'EnumProperty') or kind == 'ByteProperty' and size == 8:
            require(size == 8, f'Invalid FName size in {tag.name}')
            self.name(at)
        else:
            require(
                kind in ('BoolProperty', 'ByteProperty', 'IntProperty', 'UInt32Property', 'FloatProperty', 'StrProperty'),
                f'Unsupported property type {kind}',
            )

    def mesh_native_fields(self):
        blob = self.serial
        require(
            blob[self.terminator + 8 : self.terminator + 14] == bytes.fromhex('000000000500'),
            'Unexpected UE 5.4 mesh serialization prefix',
        )
        materials = self.terminator + 70
        count = u32(blob, materials)
        require(0 < count <= 64, 'Invalid mesh material count')
        at = materials + 4
        for _ in range(count):
            self.refs[at] = i32(blob, at)
            self.name(at + 4)
            require(u32(blob, at + 12) == 0, 'Unexpected editor-only imported material slot')
            at += 40
        count = u32(blob, at)
        require(0 < count <= 1500, 'Invalid reference skeleton size')
        at += 4
        bones = []
        for i in range(count):
            bones.append(self.name(at))
            require(-1 <= i32(blob, at + 8) < i, 'Invalid reference skeleton parent order')
            at += 12
        require(u32(blob, at) == count, 'Reference skeleton pose count differs from bone count')
        at += 4 + 80 * count
        require(u32(blob, at) == count, 'Reference skeleton name map count differs from bone count')
        at += 4
        indices = set()
        for _ in range(count):
            name = self.name(at)
            index = u32(blob, at + 8)
            require(index < count and name == bones[index], 'Invalid mapped reference skeleton bone')
            indices.add(index)
            at += 12
        require(len(indices) == count and u32(blob, at) == 1, 'Invalid name map or missing cooked render data')


def append_names(destination, source):
    indices = {name: i for i, name in enumerate(destination.names)}
    result = []
    cursor = 0
    for i, name in enumerate(source.names):
        raw_header = source.headers[2 * i : 2 * i + 2]
        header = int.from_bytes(raw_header, 'big')
        length = (header & 0x7FFF) * (2 if header & 0x8000 else 1)
        if name not in indices:
            index = len(destination.names)
            indices[name] = index
            destination.names.append(name)
            destination.hashes += source.hashes[8 * i : 8 * i + 8]
            destination.headers += raw_header
            destination.strings += source.strings[cursor : cursor + length]
            destination.indices.setdefault(name.lower(), index)
        result.append(indices[name])
        cursor += length
    return result


def import_reference(mesh, ref):
    require(-len(mesh.imports) <= ref < 0, f'Invalid mesh import index {ref}')
    return mesh.imports[-ref - 1]


def controller_imports(mesh, bp, root):
    require(bp.path == mesh.path and POST_PROCESS not in root.top, 'Invalid follower target')
    original = import_reference(mesh, root.refs[root.top['Skeleton'].value])
    _, path, digest = mesh.external(original)
    require(digest == objecthash(path.rsplit('/', 1)[-1]), 'Invalid skeleton object')
    refs = [ref for ref in bp.imports if ref >> 62 == 2]
    require(
        len(refs) == 1 and bp.external(refs[0])[1:] == (path, digest),
        'Follower must import only the original skeleton',
    )
    return {refs[0]: original}


def encode_dependencies(groups):
    headers, entries = bytearray(), bytearray()
    for group in groups:
        counts = [len(refs) for refs in group]
        headers += DEPENDENCY_HEADER.pack(len(entries) // 4, *counts)
        for refs in group:
            entries += b''.join(pack('<i', ref) for ref in refs)
    return headers, entries


def _embed(mesh: bytes, bp: bytes, entry: str) -> bytes:
    """Return the original mesh package with an internal input-pose AnimBP class."""
    mesh = ZenPackage(mesh)
    bp = ZenPackage(bp)
    require(not bp.bulk, 'Unexpected controller bulk data')
    require(mesh.version == bp.version, 'Mesh and controller engine version flags disagree')
    controller_stem = entry
    controller_ids = [
        i
        for i, row in enumerate(bp.exports)
        if row[5] == ANIM_BLUEPRINT_CLASS
        and row[4] == NULL_OBJECT
        and display(bp.names.names, *row[2:4]) == controller_stem + '_C'
    ]
    mesh_ids = [i for i, row in enumerate(mesh.exports) if row[5] == SKELETAL_MESH]
    require(len(controller_ids) == len(mesh_ids) == 1, 'Expected one AnimBP class and one SkeletalMesh')
    (controller,) = controller_ids
    (mesh_index,) = mesh_ids
    new_ref = controller + 1
    require(
        'InPose' in bp.names.names and 'AnimNode_LinkedInputPose' in bp.names.names,
        'Controller is missing the linked input pose',
    )
    export_base = len(bp.exports)
    payload_base = len(bp.payload)
    import_base = len(bp.imports)
    names = bp.names
    root_offset, root_size = mesh.exports[mesh_index][:2]
    root = TaggedSerial(mesh.payload[root_offset : root_offset + root_size], mesh.names.names)
    import_map = controller_imports(mesh, bp, root)
    name_map = append_names(names, mesh.names)

    def mesh_ref(ref):
        require(-len(mesh.imports) <= ref <= len(mesh.exports), f'Invalid original FPackageIndex {ref}')
        if ref < 0:
            return ref - import_base
        return ref + export_base if ref else 0

    def mesh_index_ref(ref):
        if ref >> 62 == 0:
            require(ref < len(mesh.exports), f'Invalid export object index {ref}')
            return ref + export_base
        return ref

    mesh_payloads = []
    for i, row in enumerate(mesh.exports):
        offset, size = row[:2]
        old_serial = mesh.payload[offset : offset + size]
        serial = root if i == mesh_index else TaggedSerial(old_serial, mesh.names.names)
        if i == mesh_index:
            serial.mesh_native_fields()
        else:
            require(
                row[5] in (ANIM_CURVE_METADATA, EFFECT_ASSET_USER_DATA)
                and old_serial[serial.terminator + 8 :] == bytes(4),
                f'Unsupported native mesh additional export {i}',
            )
        data = bytearray(old_serial)
        for pos, name_index in serial.name_fields.items():
            pack_into('<I', data, pos, name_map[name_index])
        for pos, ref in serial.refs.items():
            pack_into('<i', data, pos, mesh_ref(ref))
        if i == mesh_index:
            insert = serial.top['SamplingInfo'].start if 'SamplingInfo' in serial.top else serial.terminator
            tag = object_tag(names.add(POST_PROCESS), names.add('ObjectProperty'), pack('<i', new_ref))
            data[insert:insert] = tag
            insertion = offset + insert
            delta = len(tag)
        mesh_payloads.append(data)

    imports = b''.join(pack('<Q', import_map.get(ref, ref)) for ref in bp.imports) + mesh.import_blob
    bp_exports = [list(row) for row in bp.exports]
    mesh_exports = [list(row) for row in mesh.exports]
    new_payload = bytearray()
    for index, command in bp.commands:
        if command == 1:
            row = bp_exports[index]
            offset, size = row[:2]
            row[0] = len(new_payload)
            new_payload += bp.payload[offset : offset + size]
    for index in sorted(range(len(mesh_exports)), key=lambda i: mesh_exports[i][:2]):
        row = mesh_exports[index]
        row[0] = len(new_payload)
        row[1] = len(mesh_payloads[index])
        row[2] = name_map[row[2]]
        row[4:8] = [mesh_index_ref(ref) for ref in row[4:8]]
        new_payload += mesh_payloads[index]
    for row in bp_exports:
        row[4:8] = [import_map.get(ref, ref) for ref in row[4:8]]
    stock_hashes = {row[8] for row in mesh_exports if row[8]}
    require(not any(row[8] in stock_hashes for row in bp_exports), 'Public export hash collision')

    groups = [bp.dep_groups(i) for i in range(export_base)]
    for i in range(len(mesh.exports)):
        group = [[mesh_ref(ref) for ref in refs] for refs in mesh.dep_groups(i)]
        if i == mesh_index:
            # The controller and its dependencies have already completed serialization.
            group[2].append(new_ref)
        groups.append(group)
    dep_headers, dep_entries = encode_dependencies(groups)

    bulk = []
    for offset, duplicate, size, flags, pad in mesh.bulk:
        if not flags & (1 | 256):
            require(
                0 <= offset <= len(mesh.payload) and duplicate == -1,
                'Unexpected inline mesh bulk record',
            )
            offset += payload_base + (delta if offset >= insertion else 0)
        bulk.append(BULK.pack(offset, duplicate, size, flags, pad))
    versions = mesh.custom_versions.copy()
    for guid, version in bp.custom_versions.items():
        # Version 135 adds SkeletalHalfEdgeData to the mesh render buffers.
        # The controller contains no mesh exports and does not use this field.
        if guid == FORTNITE_MAIN and versions.get(guid) == 135 and version == 134:
            continue
        require(
            guid not in versions or versions[guid] == version,
            f'Conflicting custom serialization version {guid.hex()}',
        )
        versions[guid] = version
    header = bytearray(mesh.blob[:68])
    pack_into('<I', header, 8, name_map[mesh.summary[2]])
    pack_into('<I', header, 16, mesh.summary[4] | (bp.summary[4] & 0x00200000))
    header += pack('<I', len(versions)) + b''.join(
        pack('<16si', guid, version) for guid, version in versions.items()
    )
    header += names.encode()
    pad = -len(header) % 8
    header += pack('<Q', pad) + bytes(pad) + pack('<Q', BULK.size * len(bulk)) + b''.join(bulk)
    commands = bp.commands + [(i + export_base, command) for i, command in mesh.commands]
    for slot, table in enumerate(
        (
            mesh.hash_blob,
            imports,
            b''.join(EXPORT.pack(*row) for row in bp_exports + mesh_exports),
            b''.join(COMMAND.pack(*command) for command in commands),
            dep_headers,
            dep_entries,
            mesh.package_names,
        ),
        6,
    ):
        pack_into('<I', header, slot * 4, len(header))
        header += table
    pack_into('<I', header, 4, len(header))
    return bytes(header + new_payload + FOOTER)


def _mesh_root(mesh):
    meshes = [(i, r) for i, r in enumerate(mesh.exports) if r[5] == SKELETAL_MESH]
    require(len(meshes) == 1, 'Expected one SkeletalMesh export')
    i, row = meshes[0]
    off, size = row[:2]
    root = TaggedSerial(mesh.payload[off : off + size], mesh.names.names)
    root.mesh_native_fields()
    require('Skeleton' in root.top, 'SkeletalMesh has no Skeleton property')
    ref = root.refs[root.top['Skeleton'].value]
    imported = import_reference(mesh, ref)
    _, path, _ = mesh.external(imported)
    return i, row, root, path


def inspect_follower(raw: bytes, skeleton: str) -> str:
    mesh = ZenPackage(raw)
    require(
        all(not (flags & (1 | 256)) or size == 0 for _, _, size, flags, _ in mesh.bulk),
        'Follower needs an external bulk payload',
    )
    _, _, root, path = _mesh_root(mesh)
    require(path == skeleton, f'Skeleton mismatch: expected {skeleton}, got {path}')
    require(POST_PROCESS not in root.top, 'Follower mesh already has a post-process AnimBP')
    return mesh.path


def embed_follower(raw: bytes, cooked: bytes, skeleton: str, entry='ABP_SPFollowEntry') -> bytes:
    package = inspect_follower(raw, skeleton)
    bp = ZenPackage(cooked)
    require(not bp.bulk, 'AnimBP has bulk data')
    require(
        'InPose' in bp.names.names and 'AnimNode_LinkedInputPose' in bp.names.names,
        'AnimBP does not contain linked input pose',
    )
    result = _embed(raw, cooked, entry)
    merged = ZenPackage(result)
    original = ZenPackage(raw)
    require(
        merged.path == package and merged.packages == original.packages and merged.hashes == original.hashes,
        'Follower path or package dependencies changed',
    )
    _, _, root, path = _mesh_root(merged)
    require(path == skeleton, 'Merged mesh Skeleton changed')
    tag = root.top.get(POST_PROCESS)
    require(tag is not None, 'Merged mesh is missing embedded AnimBP reference')
    ref = root.refs[tag.value]
    require(ref > 0 and ref <= len(merged.exports), 'Embedded AnimBP reference is not an internal export')
    row = merged.exports[ref - 1]
    require(
        row[5] == ANIM_BLUEPRINT_CLASS and display(merged.names.names, *row[2:4]) == entry + '_C',
        'Embedded AnimBP class or entry name mismatch',
    )
    require(
        'InPose' in merged.names.names and 'AnimNode_LinkedInputPose' in merged.names.names,
        'Merged package lost linked input pose',
    )
    return result
