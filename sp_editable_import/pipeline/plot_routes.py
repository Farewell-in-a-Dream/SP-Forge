# SPDX-License-Identifier: GPL-3.0-or-later
"""Redirect only cooked actors with matching mesh and post-process imports."""

from __future__ import annotations

import struct

from sp_global import _parse_name_batch
from sp_packageid import _cityhash64_package


_HEADER = struct.Struct("<13I")
_PABP_ROOT = "/Game/LogicRes/DevelopGame/CharacterComponents/Base/AnimBP/PABP/"
_SCENARIO_PABP_ROOT = "/Game/LogicRes/DevelopGame/Plot/PABPScenario/"
_AVATAR_ROOT = "/Game/LogicRes/DevelopGame/Plot/AvatarMeshAsset/"
_SCENARIO_ROOT = "/Game/LogicRes/DevelopGame/Plot/AvatarMeshAssetScenario/"
_CARD_ROOT = "/Game/ArtRes/EnvRes/Interaction/GamePlay/Card/"
_HERO_ROOT = "/Game/ArtRes/CharRes/Hero/"
_NPC_ROOT = "/Game/ArtRes/CharRes/NPC/"


def _u64_name(name: str) -> bytes:
    return _cityhash64_package(name.lower().encode("utf-16-le")).to_bytes(8, "little")


def _name_batch(data: bytes, start: int, end: int) -> tuple[list[str], int, bytearray]:
    names, size = _parse_name_batch(data[start:end])
    return names, size, bytearray(data[start : start + size])


def _route(blob: bytes, mesh_pkg: str, native_post: str) -> tuple[str, list[str]] | None:
    if len(blob) < 72:
        return None
    h = _HEADER.unpack_from(blob)
    if (
        h[0] != 1
        or not 72 <= h[6] <= h[7] <= h[8] <= h[9] <= h[12] <= h[1] <= len(blob)
        or (h[8] - h[7]) % 8
        or (h[7] - h[6]) % 8
        or h[9] - h[8] != 72
    ):
        return None
    root_names_start = 72 + 20 * struct.unpack_from("<I", blob, 68)[0]
    try:
        root_names, _, _ = _name_batch(blob, root_names_start, h[1])
        imports, size, _ = _name_batch(blob, h[12], h[1])
    except (ValueError, struct.error):
        return None
    if h[2] >= len(root_names) or "PABP" not in root_names:
        return None
    package = root_names[h[2]]
    if package.rpartition("/")[0] + "/" not in (_AVATAR_ROOT, _SCENARIO_ROOT):
        return None
    if blob[h[12] + size : h[1]] != bytes(4 * len(imports)):
        return None
    if h[3]:
        package += f"_{h[3] - 1}"
    leaf = package.rsplit("/", 1)[-1]
    if package.startswith(_AVATAR_ROOT):
        if not leaf.startswith("PDA_PlotActor_Avatar_"):
            return None
        suffix = leaf[len("PDA_PlotActor_Avatar_") :]
        expected_mesh = mesh_pkg
        allowed_pabp = {native_post} if native_post else None
    else:
        if leaf.startswith("PDA_Scenario_Scenario_PlotActor_Avatar_"):
            suffix = leaf[len("PDA_Scenario_Scenario_PlotActor_Avatar_") :]
        elif leaf.startswith("PDA_Scenario_PlotActor_Avatar_"):
            suffix = leaf[len("PDA_Scenario_PlotActor_Avatar_") :]
        else:
            return None
        expected_mesh = mesh_pkg
        if native_post:
            native_leaf = native_post.rsplit("/", 1)[-1]
            allowed_pabp = {
                native_post,
                _SCENARIO_PABP_ROOT + "SP_PABP_Scenario_" + native_leaf[len("SP_PABP_") :]
                if native_leaf.startswith("SP_PABP_")
                else "",
            }
        else:
            allowed_pabp = None
    if not suffix or expected_mesh not in imports:
        return None
    # The object index must bind the public hash to this exact imported package.
    mesh_leaf = expected_mesh.rsplit("/", 1)[-1]
    public = blob[h[6] : h[7]]
    indices = list(struct.iter_unpack("<II", blob[h[7] : h[8]]))

    def refs(pkg):
        return {public[j * 8 : j * 8 + 8] for j, i in indices if i == (0x80000000 | imports.index(pkg))}

    if refs(expected_mesh) != {_u64_name(mesh_leaf)}:
        return None
    pabp_roots = (_PABP_ROOT, _SCENARIO_PABP_ROOT) if package.startswith(_SCENARIO_ROOT) else (_PABP_ROOT,)
    pabps = [n for n in imports if n.startswith(pabp_roots)]
    if len(pabps) != 1 or (allowed_pabp is not None and pabps[0] not in allowed_pabp):
        return None
    cls = pabps[0].rsplit("/", 1)[1] + "_C"
    if refs(pabps[0]) != {_u64_name(cls), _u64_name("Default__" + cls)}:
        return None
    return package, imports


def inspect_actor(blob: bytes, mesh_pkg: str, native_post: str) -> dict[str, str] | None:
    """Return package/source only for an exact mesh plus explicit native PABP route."""
    match = _route(blob, mesh_pkg, native_post)
    if match is None:
        return None
    package, imports = match
    source = next(n for n in imports if n.startswith((_PABP_ROOT, _SCENARIO_PABP_ROOT)))
    return {"package": package, "source": source}


def _char_root(mesh_pkg: str) -> str:
    low = mesh_pkg.lower()
    if low.startswith(_HERO_ROOT.lower()):
        parts = mesh_pkg.split("/")
        if len(parts) >= 6:
            return "/".join(parts[:6]) + "/"
    elif low.startswith(_NPC_ROOT.lower()):
        parts = mesh_pkg.split("/")
        if len(parts) >= 7:
            return "/".join(parts[:7]) + "/"
    return mesh_pkg.rpartition("/")[0] + "/"


def _is_foreign_char_asset(pkg: str, char_root: str) -> bool:
    low = pkg.lower()
    if low.startswith(_HERO_ROOT.lower()) or low.startswith(_NPC_ROOT.lower()):
        return not low.startswith(char_root.lower())
    return False


def _collect_nested_object_refs(tag_tuple, names: list[str], out: list[int]) -> None:
    """Recursively collect FPackageIndex values from ObjectProperty fields inside structs/arrays."""
    from inspect_body import tags

    types = tag_tuple[3]
    value = tag_tuple[-1]
    if not types:
        return
    kind = types[0]
    if kind == "ObjectProperty":
        if len(value) == 4:
            ref = struct.unpack("<i", value)[0]
            if ref != 0:
                out.append(ref)
    elif kind == "StructProperty":
        try:
            nested, _ = tags(b"\0" + value, names)
        except Exception:
            return
        for child in nested.values():
            _collect_nested_object_refs(child, names, out)
    elif kind == "ArrayProperty" and len(value) >= 4:
        count = struct.unpack_from("<I", value, 0)[0]
        if count == 0:
            return
        inner = types[1] if len(types) > 1 else ""
        if inner == "ObjectProperty" and len(value) == 4 + 4 * count:
            for (ref,) in struct.iter_unpack("<i", value[4:]):
                if ref != 0:
                    out.append(ref)
        elif inner == "StructProperty":
            cursor = 4
            for _ in range(count):
                if cursor >= len(value):
                    break
                try:
                    nested, end = tags(b"\0" + value[cursor:], names)
                except Exception:
                    break
                for child in nested.values():
                    _collect_nested_object_refs(child, names, out)
                cursor += end - 1


def _rank_followers(follow_pkgs: list[str], mesh_pkg: str, char_root: str) -> list[str]:
    candidates: list[tuple[int, int, str]] = []
    seen: set[str] = set()
    for idx, pkg in enumerate(follow_pkgs):
        if pkg == mesh_pkg or pkg in seen:
            continue
        seen.add(pkg)
        if not pkg.lower().startswith(char_root.lower()):
            continue
        leaf = pkg.rsplit("/", 1)[-1]
        low_leaf = leaf.lower()
        if not low_leaf.startswith("sk_") or "face" in low_leaf:
            continue
        prio = 0 if "hat" in low_leaf else (1 if "hair" in low_leaf else 2)
        candidates.append((prio, idx, pkg))
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [pkg for _, _, pkg in candidates]


def classify_actor(blob: bytes, mesh_pkg: str, native_post: str) -> dict | None:
    """Classify a cooked plot actor into skip_disguise, dealer_follow, or redirect."""
    from inspect_body import getbody, tags

    match = _route(blob, mesh_pkg, native_post)
    if match is None:
        return None
    package, imports = match
    source = next(n for n in imports if n.startswith((_PABP_ROOT, _SCENARIO_PABP_ROOT)))

    h, names, _, payload, _ = getbody(blob)
    top_tags = tags(payload, names)[0]
    group = top_tags.get("AvatarMeshGroup")
    if group is None or group[3][:2] != ["StructProperty", "PlotMeshGroupConfig"]:
        return None
    fields = tags(b"\0" + group[-1], names)[0]
    indices = list(struct.iter_unpack("<II", blob[h[7] : h[8]]))

    def ref_to_package(ref: int) -> str | None:
        if not -len(indices) <= ref < 0:
            return None
        _, idx = indices[-ref - 1]
        if (idx >> 30) != 2:
            return None
        pkg_idx = idx & 0x3FFFFFFF
        return imports[pkg_idx] if pkg_idx < len(imports) else None

    follow_pkgs: list[str] = []
    follow_field = fields.get("FollowMeshAsset")
    if (
        follow_field is not None
        and follow_field[3] == ["ArrayProperty", "ObjectProperty"]
        and len(follow_field[-1]) >= 4
    ):
        count = struct.unpack_from("<I", follow_field[-1], 0)[0]
        for (ref,) in struct.iter_unpack("<i", follow_field[-1][4 : 4 + 4 * count]):
            pkg = ref_to_package(ref)
            if pkg:
                follow_pkgs.append(pkg)

    override_pkgs: list[str] = []
    for key in ("LeaderMeshMaterialOverrideParam", "FollowerMeshMaterialOverrideParam"):
        field = fields.get(key)
        if field is None:
            continue
        refs: list[int] = []
        _collect_nested_object_refs(field, names, refs)
        for ref in refs:
            pkg = ref_to_package(ref)
            if pkg:
                override_pkgs.append(pkg)

    char_root = _char_root(mesh_pkg)
    for pkg in follow_pkgs:
        if _is_foreign_char_asset(pkg, char_root):
            return {
                "kind": "skip_disguise",
                "package": package,
                "source": source,
                "reason": f"foreign follower mesh: {pkg}",
            }
    for pkg in override_pkgs:
        if _is_foreign_char_asset(pkg, char_root):
            return {
                "kind": "skip_disguise",
                "package": package,
                "source": source,
                "reason": f"foreign override material: {pkg}",
            }

    has_part_cfg = "AvatarPartConfig" in fields
    ordered_followers = _rank_followers(follow_pkgs, mesh_pkg, char_root)
    leaf_lower = package.rsplit("/", 1)[-1].lower()
    is_dealer = any(imp.startswith(_CARD_ROOT) for imp in imports) or "dealer" in leaf_lower
    return {
        "kind": "dealer_follow" if is_dealer else "redirect",
        "package": package,
        "source": source,
        "follower_candidates": ordered_followers,
        "has_part_config": has_part_cfg,
    }


def check_follower_route(blob: bytes, mesh_pkg: str, native_post: str, follower: str) -> str:
    """Require actual leader, PABP and follower fields, not just imports."""
    from inspect_body import getbody, tags

    match = _route(blob, mesh_pkg, native_post)
    if not match or follower == mesh_pkg:
        raise ValueError("找不到对应的剧情身体或后处理")
    actor, imports = match
    post = next(n for n in imports if n.startswith((_PABP_ROOT, _SCENARIO_PABP_ROOT)))
    h, names, _, payload, _ = getbody(blob)
    group = tags(payload, names)[0]["AvatarMeshGroup"]
    if group[3][:2] != ["StructProperty", "PlotMeshGroupConfig"]:
        raise ValueError("无法识别剧情网格组")
    fields = tags(b"\0" + group[-1], names)[0]
    indices = list(struct.iter_unpack("<II", blob[h[7] : h[8]]))

    def points_to(ref, path, suffix=""):
        if not -len(indices) <= ref < 0 or path not in imports:
            return False
        j, idx = indices[-ref - 1]
        offset = h[6] + 8 * j
        return (
            idx == (0x80000000 | imports.index(path))
            and offset + 8 <= h[7]
            and blob[offset : offset + 8] == _u64_name(path.rsplit("/", 1)[-1] + suffix)
        )

    def single(name):
        field = fields[name]
        if field[3] != ["ObjectProperty"]:
            raise ValueError("无效的剧情资源引用 " + name)
        return struct.unpack("<i", field[-1])[0]

    parts = fields["FollowMeshAsset"]
    count, *refs = [v for (v,) in struct.iter_unpack("<i", parts[-1])]
    if not (
        points_to(single("LeaderMeshAsset"), mesh_pkg)
        and points_to(single("PABP"), post, "_C")
        and parts[3] == ["ArrayProperty", "ObjectProperty"]
        and count == len(refs)
        and any(points_to(ref, follower) for ref in refs)
    ):
        raise ValueError("跟随件与演员实际引用不符 " + actor)
    return actor


def redirect_actor(
    blob: bytes, mesh_pkg: str, native_post: str, host: str
) -> tuple[bytes, list[str]]:
    """Redirect the exact native PABP import and its class/CDO public hashes."""
    match = _route(blob, mesh_pkg, native_post)
    if match is None:
        raise ValueError("plot actor does not have the requested exact mesh/PABP route")
    package, imports = match
    source = next(n for n in imports if n.startswith((_PABP_ROOT, _SCENARIO_PABP_ROOT)))
    if not host.startswith("/Game/") or host.count("/") < 2 or host.endswith("/"):
        raise ValueError("host must be a full /Game package path")

    h = list(_HEADER.unpack_from(blob))
    import_names, import_size, import_batch = _name_batch(blob, h[12], h[1])
    tail = blob[h[12] + import_size : h[1]]
    idx = import_names.index(source)
    count = struct.unpack_from("<I", import_batch)[0]
    hash_start = 16
    old_hash = import_batch[hash_start + idx * 8 : hash_start + (idx + 1) * 8]
    if old_hash != _cityhash64_package(source.lower().encode("ascii")).to_bytes(8, "little"):
        raise ValueError("unrecognized import-name encoding")
    new_hash = _cityhash64_package(host.lower().encode("ascii")).to_bytes(8, "little")
    import_batch[hash_start + idx * 8 : hash_start + (idx + 1) * 8] = new_hash

    # Replace only the serialized path name in the import batch; preserve all records.
    header_start = 16 + count * 8
    string_start = header_start + count * 2
    cursor = string_start
    for i in range(count):
        nlen = struct.unpack_from(">H", import_batch, header_start + 2 * i)[0]
        wide = bool(nlen & 0x8000)
        nbytes = (nlen & 0x7FFF) * (2 if wide else 1)
        if i == idx:
            if wide:
                raise ValueError("unexpected wide import path name")
            encoded = host.encode("latin-1")
            if not 1 <= len(encoded) <= 1023:
                raise ValueError("host path has invalid UE name length")
            struct.pack_into(">H", import_batch, header_start + 2 * i, len(encoded))
            delta = len(encoded) - nbytes
            import_batch = import_batch[:cursor] + bytearray(encoded) + import_batch[cursor + nbytes :]
            struct.pack_into("<I", import_batch, 4, struct.unpack_from("<I", import_batch, 4)[0] + delta)
            break
        cursor += nbytes

    # Update the package public hash for the imported generated class and CDO.
    source_leaf = source.rsplit("/", 1)[-1]
    source_class = source_leaf + "_C"
    host_leaf = host.rsplit("/", 1)[-1]
    host_class = host_leaf + "_C"
    old_public = {
        _u64_name(source_class): _u64_name(host_class),
        _u64_name("Default__" + source_class): _u64_name("Default__" + host_class),
    }
    public = bytearray(blob[h[6] : h[7]])
    indices = list(struct.iter_unpack("<II", blob[h[7] : h[8]]))
    owned = {j for j, i in indices if i == (0x80000000 | idx)}
    if any(j in owned and i != (0x80000000 | idx) for j, i in indices):
        raise ValueError("shared PABP hash in another dependency")
    for j in owned:
        pos = 8 * j
        public[pos : pos + 8] = old_public[bytes(public[pos : pos + 8])]

    # Rebuild only the import batch and public-hash section; all later offsets shift uniformly.
    old_batch_end = h[1]
    old_batch = blob[h[12] : h[12] + import_size]
    new_blob = bytearray(blob[: h[6]])
    new_blob += public
    new_blob += blob[h[7] : h[12]]
    new_blob += import_batch + tail
    new_blob += blob[old_batch_end:]
    shift = len(import_batch) - len(old_batch)
    h[1] += shift
    struct.pack_into("<13I", new_blob, 0, *h)
    dependencies = [host if n == source else n for n in imports]
    return bytes(new_blob), dependencies
