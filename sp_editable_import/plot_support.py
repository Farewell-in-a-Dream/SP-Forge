# SPDX-License-Identifier: GPL-3.0-or-later
"""Find user supplied Silver Palace story actor assets for a build plan."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

try:
    from .delivery import require
except ImportError:
    from delivery import require


def _candidate_folder(plan: dict) -> Path:
    """Use only the character's authored SP_Actors folder or local cache."""
    local = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))
    actors_dir = Path(plan['root']) / 'SP_Actors'
    if actors_dir.is_dir():
        return actors_dir
    return local / 'SPForge' / 'PlotSources' / plan['source_sha256']


def _hash_file(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(chunk)
    return sha.hexdigest()


def _needs_actor_route(plan: dict) -> bool:
    """Include NPC route inputs for any built runtime host, not UI controls only.

    Pure visibility-sync or physics-chain plans can have no UI controls, yet their
    generated ABP_CloakHost still needs the exact body/PABP actor route.
    """
    if plan.get('controls'):
        return True
    if any(c.get('enabled') for c in plan.get('physics_chains', ())):
        return True
    for slot in plan.get('slots', ()):
        if isinstance(slot, dict) and slot.get('visibility_source_index') is not None:
            return True
    for route in plan.get('routes', ()):
        if route.get('controls'):
            return True
        if any(c.get('enabled') for c in route.get('physics_chains', ())):
            return True
        if any(
            isinstance(slot, dict) and slot.get('visibility_source_index') is not None
            for slot in route.get('slots', ())
        ):
            return True
    return False


def collect_sources(plans: list[dict], scene) -> dict:
    """Return story source rows and user-facing notices without reading game paths.

    An explicit scene path must exist. An empty field tries only the documented
    character-local ``SP_Actors`` folder, then the user's SPForge cache. Actor
    files are recorded by path and SHA; the isolated worker performs the binary
    route checks before making any package changes.
    """
    raw = str(getattr(scene, 'sp_plot_dir', '') or '').strip()
    explicit = bool(raw)
    sources_by_plan = []
    notices = []
    if explicit:
        try:
            import bpy
            raw = bpy.path.abspath(raw)
        except ImportError:
            pass
        folder = Path(raw).expanduser().resolve()
        require(folder.is_dir(), '找不到剧情演员目录 ' + str(folder))
    else:
        folder = None

    for plan in plans:
        if not _needs_actor_route(plan) or not plan.get('post'):
            sources_by_plan.append([])
            continue
        source_folder = folder if explicit else _candidate_folder(plan).resolve()
        rows = []
        if source_folder.is_dir():
            for path in sorted(source_folder.glob('PDA_*PlotActor_Avatar_*.uasset')):
                if not path.is_file() or path.resolve().parent != source_folder:
                    continue
                if not 0 < path.stat().st_size < 16 * 1024 * 1024:
                    continue
                item = {'path': str(path.resolve()), 'sha256': _hash_file(path)}
                follower = source_folder / 'SP_Followers' / path.name
                if follower.is_file():
                    require(
                        follower.resolve().parent == source_folder / 'SP_Followers'
                        and 0 < follower.stat().st_size < 128 * 1024 * 1024,
                        '无效的剧情跟随件 ' + str(follower),
                    )
                    item['follower_present'] = True
                    item['follower_path'] = str(follower.resolve())
                    item['follower_sha256'] = _hash_file(follower)
                rows.append(item)
        sources_by_plan.append(rows)
        if rows:
            follower_count = sum(bool(x.get('follower_present')) for x in rows)
            notices.append(
                f"{plan.get('object', '角色')}: 找到 {len(rows)} 个候选剧情演员，构建时逐个核对身体与原生后处理"
            )
            if follower_count:
                notices.append(
                    f"{plan.get('object', '角色')}: 有 {follower_count} 个原生跟随件；构建时将核对共骨架启动件"
                )
        else:
            notices.append(
                f"{plan.get('object', '角色')}: 没有剧情演员源文件；指定原生后处理的独立 NPC 可能不接管"
            )
    return {
        'sources_by_plan': sources_by_plan,
        'notices': notices,
        'source_mode': 'explicit' if explicit else 'auto',
    }
