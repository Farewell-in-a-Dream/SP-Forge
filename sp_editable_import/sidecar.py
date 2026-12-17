"""Read the optional FModel properties export next to a UEModel file."""

import hashlib
import json
import stat
from pathlib import Path


MAX_JSON_BYTES = 32 * 1024 * 1024
MISSING_JSON = "没有找到同名属性 .json、.props.json 或 .uasset.json，已跳过属性导入。"


def sidecar_paths(model_path):
    return tuple(model_path.with_suffix(suffix) for suffix in (".json", ".props.json", ".uasset.json"))


def sidecar_stamp(model_path):
    stamps = []
    for path in sidecar_paths(model_path):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            stamps.append((path,))
        else:
            stamps.append((path, info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino, info.st_mode))
    return tuple(stamps)


def _values(record, *keys):
    properties = record.get("Properties")
    for scope in (properties, record):
        if isinstance(scope, dict):
            for key in keys:
                if key in scope:
                    yield scope[key]


def _first(convert, values):
    for value in values:
        converted = convert(value)
        if converted:
            return converted
    return ""


def _text(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    return "" if value.casefold() == "none" else value


def _reference_text(value):
    value = _text(value)
    if value.startswith('"') and value.endswith('"'):
        value = value[1:-1].strip()
    if value.endswith("'") and "'" in value[:-1]:
        value = value.split("'", 1)[1][:-1].strip()
    return _text(value)


def _reference_name(value):
    reference = _reference_text(value).replace("\\", "/")
    leaf = reference.rsplit("/", 1)[-1].split(":", 1)[0]
    package, _, object_name = leaf.partition(".")
    return object_name if object_name and not object_name.isdecimal() else package


def long_package(value):
    reference = _reference_text(value).replace("\\", "/")
    if not reference or any(character in reference for character in '\x00"\'*?<>|'):
        return ""

    parts = reference.removeprefix("/").split("/")
    if any(part in ("", ".", "..") for part in parts):
        return ""
    parts[-1] = parts[-1].split(":", 1)[0].split(".", 1)[0]
    if not parts[-1] or any(":" in part for part in parts):
        return ""

    folded = [part.casefold() for part in parts]
    root = folded[0]
    mounted = reference.startswith("/")
    if not mounted and root == "content":
        parts[:1] = ["Game"]
    elif not mounted and len(parts) > 2 and folded[1] == "content":
        parts[:2] = ["Engine" if root == "engine" else "Game"]
    elif not mounted and (root == "plugins" or folded[1:2] == ["plugins"]):
        start = 1 if root == "plugins" else 2
        if "content" not in folded[start + 1:-1]:
            return ""
        content = folded.index("content", start + 1)
        parts = [parts[content - 1], *parts[content + 1:]]
    elif root in ("game", "engine", "script"):
        parts[0] = root.capitalize()
    elif not mounted:
        return ""

    if len(parts) < 2:
        return ""
    return "/" + "/".join(parts)


_PATH_KEYS = ("ObjectPath", "AssetPathName", "PathName", "PackageName", "PackagePath")


def _asset_package(value):
    if not isinstance(value, dict):
        return long_package(value)

    path = _first(long_package, (value.get(key) for key in _PATH_KEYS))
    if path:
        return path
    asset_path = value.get("AssetPath")
    if isinstance(asset_path, dict):
        asset_path = asset_path.get("PackageName")
    return long_package(asset_path) or long_package(value.get("ObjectName"))


def _asset_name(value):
    if not isinstance(value, dict):
        return _reference_name(value)

    name = _first(
        _reference_name, (value.get(key) for key in ("ObjectName", "AssetName", *_PATH_KEYS))
    )
    if name:
        return name
    asset_path = value.get("AssetPath")
    if isinstance(asset_path, dict):
        return _reference_name(asset_path.get("AssetName")) or _reference_name(asset_path.get("PackageName"))
    return _reference_name(asset_path)


def _select_mesh(document, model_name):
    single = isinstance(document, dict) and not isinstance(document.get("Exports"), list)
    if single:
        exports = [document]
    elif isinstance(document, dict):
        exports = document["Exports"]
    elif isinstance(document, list):
        exports = document
    else:
        return None, "属性 JSON 的顶层需要是导出对象或数组。"

    matches = []
    model_name = model_name.casefold()
    for record in exports:
        if not isinstance(record, dict):
            continue
        kind = _first(
            _asset_name, (record.get(key) for key in ("Type", "Class", "ClassName"))
        ).casefold()
        name = _first(
            _reference_name, (record.get(key) for key in ("Name", "ObjectName", "ObjectPath"))
        )
        if name and name.casefold() != model_name:
            continue
        if kind in ("skeletalmesh", "uskeletalmesh") and (name or single):
            matches.append(record)
        elif single and not kind and any(
            _values(record, "SkeletalMaterials", "Skeleton", "PhysicsAsset", "PostProcessAnimBlueprint")
        ):
            matches.append(record)

    if len(matches) == 1:
        return matches[0], ""
    if matches:
        return None, "属性 JSON 中有多条同名 SkeletalMesh 导出记录。"
    return None, "属性 JSON 中找不到同名 SkeletalMesh 导出记录。"


def _material_entries(record):
    for value in _values(record, "SkeletalMaterials", "Materials"):
        if isinstance(value, list) and value:
            return value
        if isinstance(value, dict):
            for nested in _values(value, "SkeletalMaterials", "Materials"):
                if isinstance(nested, list) and nested:
                    return nested
    return []


def _slot(entry):
    name = ""
    imported_name = ""
    material_name = ""
    references = [entry]
    if isinstance(entry, dict):
        name = _first(_text, _values(entry, "MaterialSlotName", "SlotName"))
        imported_name = _first(
            _text, _values(entry, "ImportedMaterialSlotName", "ImportedSlotName", "ImportedName")
        )
        material_name = _first(_reference_name, _values(entry, "MaterialName"))
        references = [*_values(entry, "MaterialInterface", "Material", "MaterialPath"), entry]

    return {
        "name": name,
        "material_path": _first(_asset_package, references),
        "material_name": material_name or _first(_asset_name, references),
        "imported_name": imported_name,
    }


def _candidate_bytes(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None, ""
    except OSError:
        return None, "无法检查属性 JSON 文件。"

    if not stat.S_ISREG(info.st_mode):
        return None, "属性 JSON 需要是同目录中的普通文件。"
    if info.st_size > MAX_JSON_BYTES:
        return None, "属性 JSON 超过 32 MiB 的读取上限。"

    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_JSON_BYTES + 1)
    except OSError:
        return None, "无法读取属性 JSON 文件。"

    if len(raw) > MAX_JSON_BYTES:
        return None, "属性 JSON 超过 32 MiB 的读取上限。"
    return raw, ""


def sidecar_hash(path):
    raw, _ = _candidate_bytes(path)
    return hashlib.sha256(raw).hexdigest() if raw is not None else ""


def _load_candidate(path, *, evidence=None):
    raw, error = _candidate_bytes(path)
    if raw is None:
        return None, error
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError):
        return None, "属性 JSON 无法解析，请检查导出的文件格式。"
    if document is None:
        return None, "属性 JSON 的顶层需要是导出对象或数组。"
    if evidence is not None:
        evidence["sidecar_sha256"] = hashlib.sha256(raw).hexdigest()
    return document, ""


def _lod_sections(record, lod_info, lod_index):
    lods = next(_values(record, "LODModels"), None)
    if lods is None:
        return None
    if not isinstance(lods, list) or not 0 <= lod_index < len(lods):
        return []
    lod = lods[lod_index]
    if not isinstance(lod, dict):
        return []
    sections = lod.get("Sections")
    if sections is None:
        return None
    if not isinstance(sections, list):
        return []
    info = lod_info[lod_index] if 0 <= lod_index < len(lod_info) else None
    overrides = info.get("LODMaterialMap") if isinstance(info, dict) else None
    if overrides is not None and not isinstance(overrides, list):
        return []
    rows = []
    for index, section in enumerate(sections):
        if not isinstance(section, dict):
            return []
        slot = section.get("MaterialIndex")
        if overrides and index < len(overrides) and overrides[index] != -1:
            slot = overrides[index]
        rows.append((section.get("BaseIndex"), section.get("NumTriangles"), slot))
    return rows


def read_sidecar(model_path: Path, lod_index=0, expected_package="", *, include_record=False) -> dict:
    """Return normalized optional metadata for one UEModel export."""
    result = {
        "source": "",
        "sidecar_sha256": "",
        "slots": [],
        "skeleton": "",
        "physics": "",
        "post_process": "",
        "package": "",
        "warnings": [],
    }
    model_path = model_path.absolute()
    warnings = result["warnings"]
    if model_path.suffix.casefold() != ".uemodel":
        warnings.append("只有 .uemodel 文件支持读取同名属性 JSON。")
        return result

    for path in sidecar_paths(model_path):
        evidence = {}
        document, error = _load_candidate(path, evidence=evidence)
        if error:
            warnings.append(f"{path.name}：{error}")
            continue
        if document is None:
            continue
        record, error = _select_mesh(document, model_path.stem)
        if error:
            warnings.append(f"{path.name}：{error}")
            continue

        package = _first(_asset_package, _values(record, *_PATH_KEYS, "Package"))
        if package and expected_package and package.casefold() != expected_package.casefold():
            warnings.append(f"{path.name}：SkeletalMesh 的包路径与源网格不一致。")
            continue
        slots = [_slot(entry) for entry in _material_entries(record)]
        if not slots:
            warnings.append("属性 JSON 中没有材质槽列表。")
        else:
            missing = sum(not slot["name"] for slot in slots)
            if missing:
                warnings.append(f"属性 JSON 中有 {missing} 个材质条目未提供槽名。")

        lod_info = next(_values(record, "LODInfo"), None)
        if not isinstance(lod_info, list):
            lod_info = []
        screens=[]
        for row in lod_info:
            if not isinstance(row,dict):continue
            screen=row.get('ScreenSize')
            if isinstance(screen,dict):screen=screen.get('Default')
            screens.append(screen)
        result['extra_refs']={
            'shadow':_first(_asset_package,_values(record,'ShadowPhysicsAsset')),
            'rendering':_first(_asset_package,_values(record,'RenderingPhysicsAsset')),
            'screens':screens}
        result.update(
            source=str(path),
            sidecar_sha256=evidence["sidecar_sha256"],
            slots=slots,
            skeleton=_first(_asset_package, _values(record, "Skeleton")),
            physics=_first(_asset_package, _values(record, "PhysicsAsset", "Physics")),
            post_process=_first(
                _asset_package,
                _values(record, "PostProcessAnimBlueprint", "PostProcessAnimationBlueprint", "PostProcessAnimInstance"),
            ),
            package=package,
            lod_sections=_lod_sections(record, lod_info, lod_index),
        )
        if include_record:
            result["mesh_record"] = record
        return result

    if not warnings:
        warnings.append(MISSING_JSON)
    return result
