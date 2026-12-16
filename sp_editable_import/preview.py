# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview explicitly referenced FModel textures from a character export."""

import json
from pathlib import Path

import bpy

from .sidecar import MAX_JSON_BYTES
from .delivery import front_color


_IMAGE_MARK = "sp_preview_external"
_PATH_MARK = "sp_preview_source"
_BASE_MARK = "sp_preview_base_map"


def _fold(parts):
    return tuple(part.casefold() for part in parts)


def _package_parts(value):
    if not isinstance(value, str) or not value.startswith("/"):
        return ()
    parts = value[1:].split("/")
    package, dot, suffix = parts[-1].partition(".")
    if dot and suffix != "0" and suffix.casefold() != package.casefold():
        return ()
    parts[-1] = package
    if any(not part or not all(c.isalnum() or c in "_-" for c in part) for part in parts):
        return ()
    return tuple(parts)


def _character_root(model_dir, package):
    folded = _fold(package)
    if folded[:3] != ("game", "artres", "charres") or "materials" not in folded[5:-1]:
        return None
    role = folded[5:folded.index("materials", 5, -1)]
    for ancestor in (model_dir, *model_dir.parents):
        tail = _fold(ancestor.parts[-4:])
        if tail == folded[1:5]:
            return ancestor
        if ancestor.name.casefold() == folded[4] and tail[:2] != ("artres", "charres"):
            # A moved character export can retain just <character>/<role>/Meshes.
            relative = _fold(model_dir.relative_to(ancestor).parts)
            if relative[:len(role) + 1] == (*role, "meshes"):
                return ancestor
    return None


def _local_file(root, package, extension):
    try:
        filename = package[-1] + extension
        path = root.joinpath(*package[5:-1], filename).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _read_material(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_JSON_BYTES + 1)
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError("材质 JSON 超过 32 MiB")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("Textures"), dict):
        raise ValueError("材质 JSON 缺少 Textures 对象")
    return data


def _preview_images():
    images = {}
    for image in bpy.data.images:
        if (image.get(_IMAGE_MARK) and image.source == "FILE" and not image.library
                and not image.is_dirty and not image.packed_files):
            path = Path(bpy.path.abspath(image.filepath))
            images[path, image.colorspace_settings.name] = image
    return images


def _external_image(path, colorspace, images):
    key = (path, colorspace)
    if key in images:
        return images[key]
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = colorspace
        if not all(image.size):
            raise ValueError("无法解码 PNG")
        image[_IMAGE_MARK] = True
    except (RuntimeError, TypeError, ValueError):
        bpy.data.images.remove(image)
        raise
    images[key] = image
    return image


def _default_shader(mat):
    tree = mat.node_tree
    if mat.library or mat.users != 1 or not tree or len(tree.nodes) != 2 or len(tree.links) != 1:
        return None
    link = tree.links[0]
    if (link.from_node.bl_idname == "ShaderNodeBsdfPrincipled"
            and link.to_node.bl_idname == "ShaderNodeOutputMaterial"
            and link.to_socket.identifier == "Surface"):
        return link.from_node
    return None


def _rgba(color):
    if isinstance(color, dict):
        values = tuple(color.get(channel) for channel in "RGBA")
        if all(type(value) in (int, float) and -3.4e38 <= value <= 3.4e38 for value in values):
            return values
    return None


def _apply_values(mat, shader, data, has_base):
    scalars = data.get("Scalars")
    if isinstance(scalars, dict):
        for name in ("Roughness", "Metallic"):
            value = scalars.get(name)
            if type(value) in (int, float) and 0 <= value <= 1:
                shader.inputs[name].default_value = value

    colors = data.get("Colors")
    if not isinstance(colors, dict):
        return False
    base = _rgba(colors.get("Base Color"))
    if base is not None:
        shader.inputs["Base Color"].default_value = base
        mat.diffuse_color = base
    center = _rgba(colors.get("Center Color Tint"))
    if not has_base and center is not None and "Central Tex" in data["Textures"]:
        # Keep the explicit tint visible in a static preview of the reactor.
        shader.inputs["Emission Color"].default_value = center
        shader.inputs["Emission Strength"].default_value = 0.2
        mat.diffuse_color = center
        return True
    return False


def _add_textures(mat, shader, data, root, package, images):
    references = {}
    unavailable = set()
    character = _fold(package[:5])
    _, front = front_color(data["Textures"])
    for parameter, entry in data["Textures"].items():
        path = entry.get("ObjectPath") if isinstance(entry, dict) else None
        parts = _package_parts(path)
        if not parts:
            continue
        key = _fold(parts)
        if key[:5] == character:
            reference = references.setdefault(key, (parts, []))
            reference[1].append(parameter)
        else:
            unavailable.add(key)

    tree = mat.node_tree
    has_base = False
    has_normal = False
    row = 1
    for parts, parameters in references.values():
        path = _local_file(root, parts, ".png")
        if path is None:
            unavailable.add(_fold(parts))
            continue
        base = any(name in parameters for name in front)
        normal = any("normal" in name.casefold() for name in parameters)
        is_data = normal or any(
            "mask" in name.casefold() or "mra" in name.casefold() for name in parameters
        )
        try:
            image = _external_image(path, "Non-Color" if is_data and not base else "sRGB", images)
        except (OSError, RuntimeError, TypeError, ValueError):
            unavailable.add(_fold(parts))
            continue
        source_names = [name for name in parameters
                        if not name.startswith("PM_") and name.casefold() != parts[-1].casefold()]
        node = tree.nodes.new("ShaderNodeTexImage")
        node.label = " / ".join(source_names or parameters)
        node.width = 250
        node.image = image
        node["sp_texture_path"] = "/" + "/".join(parts)
        node["sp_texture_parameters"] = json.dumps(parameters, ensure_ascii=False)
        if base:
            node[_BASE_MARK] = True
            node.location = (shader.location.x - 330, shader.location.y)
            tree.links.new(node.outputs["Color"], shader.inputs["Base Color"])
            has_base = True
        else:
            node.location = (shader.location.x - 330, shader.location.y - 310 * row)
            row += 1
        has_normal = has_normal or normal
    return has_base, has_normal, unavailable


def apply_preview(obj, model_path):
    """Populate the imported material slots and report BaseMap coverage."""
    model_dir = Path(model_path).parent.resolve()
    warnings = []
    images = _preview_images()
    bound = 0
    has_normal = False
    unavailable = set()
    for index, mat in enumerate(obj.data.materials):
        label = f"槽 {index} {mat.get('sp_slot_name', mat.name) if mat else ''}".strip()
        package = _package_parts(mat.get("sp_material_path")) if mat else ()
        if not package:
            warnings.append(f"{label} 缺少有效的材质实例路径。")
            continue
        if mat.get(_PATH_MARK):
            shader = next((node for node in mat.node_tree.nodes
                           if node.bl_idname == "ShaderNodeBsdfPrincipled"), None)
            if shader and any(link.from_node.get(_BASE_MARK) and link.from_node.image
                              for link in shader.inputs["Base Color"].links
                              if link.from_node.bl_idname == "ShaderNodeTexImage"):
                bound += 1
            else:
                warnings.append(f"{label} 已有预览，BaseMap 槽为空。")
            continue
        shader = _default_shader(mat)
        if shader is None:
            warnings.append(f"{label} 已有节点或共享材质，略过预览。")
            continue
        root = _character_root(model_dir, package)
        material_file = _local_file(root, package, ".json") if root else None
        if material_file is None:
            warnings.append(f"{label} 在角色导出目录中找不到匹配的材质 JSON。")
            continue
        try:
            data = _read_material(material_file)
        except (OSError, ValueError, RecursionError) as exc:
            warnings.append(f"{label} 材质 JSON 读取失败（{exc}）。")
            continue
        has_base, slot_normal, slot_unavailable = _add_textures(
            mat, shader, data, root, package, images
        )
        is_reactor = _apply_values(mat, shader, data, has_base)
        mat[_PATH_MARK] = str(material_file)
        mat["sp_preview_parameters"] = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        has_normal = has_normal or slot_normal
        unavailable.update(slot_unavailable)
        if has_base:
            bound += 1
        elif is_reactor:
            warnings.append(f"{label} 无 BaseMap，反应器使用 JSON 中的底色与中央色做静态预览。")
        elif front_color(data["Textures"])[0]:
            warnings.append(f"{label} 的底色 PNG 缺失或无法读取。")
        else:
            warnings.append(f"{label} 的材质 JSON 未指定 BaseMap 或 PM_Diffuse。")
    if has_normal:
        warnings.append("法线贴图方向缺少导出元数据，保留为独立节点。")
    if unavailable:
        warnings.append(f"{len(unavailable)} 张引用图超出角色范围、未导出或无法读取。")
    return {"bound": bound, "missing": len(obj.data.materials) - bound, "warnings": warnings}
