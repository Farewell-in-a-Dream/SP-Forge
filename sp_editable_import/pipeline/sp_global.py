"""Read the name and outer tables in a UE5 Zen IoStore ScriptObjects chunk."""

from struct import Struct


_NAME_COUNT = Struct("<I")
_NAME_BATCH_HEADER = Struct("<IIQ")
_NAME_HEADER = Struct(">H")
_SCRIPT_OBJECT_COUNT = Struct("<i")
_SCRIPT_OBJECT = Struct("<IIQQQ")

_GLOBAL_NAME_TYPE = 2
_MAPPED_NAME_TYPE_SHIFT = 30
_MAPPED_NAME_INDEX_MASK = (1 << _MAPPED_NAME_TYPE_SHIFT) - 1
_OBJECT_INDEX_TYPE_SHIFT = 62
_SCRIPT_IMPORT_TYPE = 1
_NULL_OBJECT_INDEX = (1 << 64) - 1
_MAX_NAME_LENGTH = 1023


def _parse_name_batch(data: bytes) -> tuple[list[str], int]:
    if len(data) < _NAME_COUNT.size:
        raise ValueError("Truncated ScriptObjects name count")
    (count,) = _NAME_COUNT.unpack_from(data)
    if not count:
        return [], _NAME_COUNT.size
    if len(data) < _NAME_BATCH_HEADER.size:
        raise ValueError("Truncated ScriptObjects name batch header")

    # FArchive's separated name batch stores hashes, headers and strings in blocks.
    _, string_bytes, _ = _NAME_BATCH_HEADER.unpack_from(data)
    headers_start = _NAME_BATCH_HEADER.size + count * 8
    strings_start = headers_start + count * _NAME_HEADER.size
    strings_end = strings_start + string_bytes
    if strings_end > len(data) - _SCRIPT_OBJECT_COUNT.size:
        raise ValueError("ScriptObjects name batch exceeds the chunk size")

    names = []
    headers = memoryview(data)[headers_start:strings_start]
    position = strings_start
    for index, (header,) in enumerate(_NAME_HEADER.iter_unpack(headers)):
        length = header & 0x7FFF
        wide = bool(header & 0x8000)
        if not 1 <= length <= _MAX_NAME_LENGTH:
            raise ValueError(f"Invalid ScriptObjects name length at index {index}")
        end = position + length * (2 if wide else 1)
        if end > strings_end:
            raise ValueError(f"ScriptObjects name {index} exceeds the string block")
        encoding = "utf-16-le" if wide else "latin-1"
        try:
            name = data[position:end].decode(encoding)
        except UnicodeDecodeError as error:
            raise ValueError(f"Invalid encoding in ScriptObjects name {index}") from error
        if "\x00" in name:
            raise ValueError(f"Unexpected NUL in ScriptObjects name {index}")
        names.append(name)
        position = end
    if position != strings_end:
        raise ValueError("ScriptObjects name lengths do not match the string block size")
    return names, strings_end


def _resolve_paths(objects: dict[int, tuple[str, int]]) -> dict[int, str]:
    paths: dict[int, str] = {}
    for object_id in objects:
        chain = []
        visited: set[int] = set()
        current = object_id
        while current != _NULL_OBJECT_INDEX and current not in paths:
            if current in visited:
                raise ValueError(f"ScriptObjects outer cycle at {current:016x}")
            if current not in objects:
                raise ValueError(
                    f"Missing ScriptObjects outer {current:016x} for {object_id:016x}"
                )
            visited.add(current)
            chain.append(current)
            _, current = objects[current]

        path = paths.get(current, "")
        for item in reversed(chain):
            name, _ = objects[item]
            path = f"{path}.{name}" if path else name
            paths[item] = path
    return paths


def parse_script_objects(data: bytes) -> list[tuple[str, str, str]]:
    """Return (stored index in hex, FName, dot-joined outer path) in chunk order.

    Pass the raw chunk at the logical length recorded in its TOC. The index
    includes the script import type bits. Package names retain their
    serialized spelling, such as /Script/Engine. Malformed chunks raise
    ValueError.
    """
    names, offset = _parse_name_batch(data)
    if len(data) - offset < _SCRIPT_OBJECT_COUNT.size:
        raise ValueError("Truncated ScriptObjects record count")
    (count,) = _SCRIPT_OBJECT_COUNT.unpack_from(data, offset)
    records_start = offset + _SCRIPT_OBJECT_COUNT.size
    if count < 0 or count * _SCRIPT_OBJECT.size != len(data) - records_start:
        raise ValueError("ScriptObjects record count does not match the chunk size")

    objects: dict[int, tuple[str, int]] = {}
    records = memoryview(data)[records_start:]
    for entry in _SCRIPT_OBJECT.iter_unpack(records):
        mapped_name, number, object_id, outer_id, cdo_class_id = entry
        name_index = mapped_name & _MAPPED_NAME_INDEX_MASK
        name_type = mapped_name >> _MAPPED_NAME_TYPE_SHIFT
        if name_type != _GLOBAL_NAME_TYPE or name_index >= len(names):
            raise ValueError(f"Invalid ScriptObjects name index for {object_id:016x}")
        if number > 0x7FFFFFFF:
            raise ValueError(f"Invalid ScriptObjects name number for {object_id:016x}")
        if object_id >> _OBJECT_INDEX_TYPE_SHIFT != _SCRIPT_IMPORT_TYPE:
            raise ValueError(f"Invalid ScriptObjects global index {object_id:016x}")
        if object_id in objects:
            raise ValueError(f"Duplicate ScriptObjects global index {object_id:016x}")
        cdo_class_type = cdo_class_id >> _OBJECT_INDEX_TYPE_SHIFT
        if cdo_class_id != _NULL_OBJECT_INDEX and cdo_class_type != _SCRIPT_IMPORT_TYPE:
            raise ValueError(f"Invalid ScriptObjects CDO class index for {object_id:016x}")

        name = names[name_index]
        if number:
            name = f"{name}_{number - 1}"
        objects[object_id] = name, outer_id

    paths = _resolve_paths(objects)
    return [
        (f"{object_id:016x}", name, paths[object_id])
        for object_id, (name, _) in objects.items()
    ]
