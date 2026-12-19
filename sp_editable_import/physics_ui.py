# SPDX-License-Identifier: GPL-3.0-or-later
"""Author optional physical bone chains on an imported mesh's actual rig."""
import json, math, re
from pathlib import Path
from functools import lru_cache
import bpy
from bpy.props import (EnumProperty, BoolProperty, CollectionProperty, FloatProperty,
                       IntProperty, PointerProperty, StringProperty)
from mathutils import Vector
from . import collision

_display_native = {}


class SPPhysicsChain(bpy.types.PropertyGroup):
    colliders: CollectionProperty(type=collision.SPBlocker)
    contact_mm: FloatProperty(name='骨链接触半径（毫米）',description='额外考虑摆动物自身的厚度，0 表示只约束每节的模拟中心',min=0.,max=200.,default=0.,precision=1)
    root: StringProperty(name='链头骨')
    label: StringProperty(name='名称')
    enabled: BoolProperty(name='启用物理', default=True)
    damping_mode: EnumProperty(name='阻尼模式',items=(
        ('AUTO','自动 · 长链防抖','1–4 节使用原响应，5–8 节逐渐加强，8 节及以上使用长链响应'),
        ('STABLE','加强防抖','短链也使用长链的加强阻尼，保留惯性和重力'),
        ('LEGACY','原版响应','使用 1.4.12 的阻尼范围')),default='AUTO')
    damping: FloatProperty(name='阻尼', min=0, max=1, default=.25)
    stiffness: FloatProperty(name='回弹刚度', min=0, max=50, default=10)
    angle: FloatProperty(name='各轴摆角限值（度）', min=1, max=90, default=45)
    gravity: FloatProperty(name='重力强度', min=-2, max=2, default=1)
    radius: FloatProperty(name='模拟半径（厘米）', min=.1, max=20, default=2,
                          description='单段模拟盒半宽，不含角色碰撞')
    wind: FloatProperty(name='场景风力倍率', min=0, max=5, default=0)
    alpha: FloatProperty(name='模拟混合', min=0, max=1, default=1)


def _is_mesh(obj):
    return (obj is not None and obj.type == 'MESH' and 'sp_origin' in obj
            and obj.find_armature() is not None)


def _meshes(ctx,rig):
    return [o for o in ctx.scene.objects if _is_mesh(o) and o.find_armature()==rig]


@lru_cache(maxsize=80)
def _body_file(manifest):
    try:
        data=json.loads(manifest)
        stem=Path(data.get('file','')).stem or data.get('name','')
    except (TypeError,ValueError,AttributeError):
        return ''
    if not re.search(r'(?:^|_)Body[0-9]*$',stem,re.I) or re.search(r'_State[0-9]+_',stem,re.I):
        return ''
    return stem.casefold()


def _stem(obj):
    raw=obj.get('sp_origin')
    return _body_file(raw) if isinstance(raw,str) and raw else ''


def _body_match(name,prefix):
    if not prefix or not name.startswith(prefix):
        return False
    rest=name[len(prefix):]
    # Numeric object suffixes, repeated splits and explicit part labels.
    return (not rest or rest[0] in '._- ' or (prefix[-1].isdigit() and not rest[0].isdigit())
            or bool(re.fullmatch(r'[0-9]{3,}(?:[._ -].*)?',rest)))


def _rig_links(obj):
    result={m.object for m in obj.modifiers if m.type=='ARMATURE' and m.object}
    rig=obj.find_armature()
    if rig:result.add(rig)
    return result


def _families(ctx):
    """One Body per imported asset and actual rig, however many P-separated pieces."""
    families={}
    candidates=[]
    for obj in ctx.scene.objects:
        if obj.type!='MESH':
            continue
        tag=_stem(obj)
        if not tag:
            if 'sp_origin' not in obj:
                candidates.append(obj)
            continue
        rig=obj.find_armature()
        if not rig:
            candidates.append(obj)
            continue
        key=(rig,tag)
        families.setdefault(key,[]).append(obj)
    results=[]
    for (rig,tag),parts in families.items():
        # Prefer the ordinary imported name, then the unsuffixed primary object.
        parts.sort(key=lambda o:(o.name.casefold()!=tag, bool(re.search(r'\.\d+$',o.name)),len(o.name),o.name))
        source=parts[0]
        aliases={tag,tag.rsplit('_',1)[-1],'body'}
        for o in parts:
            alias=re.sub(r'(?:\.\d+)+$','',o.name).casefold()
            if re.search(r'(?:^|_)body[0-9]*$',alias):
                aliases.add(alias)
        results.append((source,rig,parts,aliases))
    if not results:return results
    for obj in candidates:
        name=obj.name.casefold()
        linked=_rig_links(obj)
        tag=_stem(obj)
        peers=[]
        for source,rig,parts,aliases in results:
            if linked and linked!={rig}:continue
            if tag and tag!=_stem(source):continue
            if obj.get('sp_root') and obj.get('sp_root')!=source.get('sp_root'):continue
            if not linked and obj.get('sp_group_rig') and obj['sp_group_rig']!=rig:continue
            if tag or any(_body_match(name,a) for a in aliases):
                peers.append(parts)
        # A generic Body01.001 must not be silently assigned across characters.
        if len(peers)==1:
            peers[0].append(obj)
    return results


def _family(ctx,obj):
    return next((family for family in _families(ctx) if obj in family[2]),None)


def _body_candidates(ctx):
    result=[]
    for source,rig,parts,_ in _families(ctx):
        visible=[o for o in parts if ctx.view_layer.objects.get(o.name)==o]
        if visible:
            result.append(next((o for o in visible if not o.hide_get() and not o.hide_viewport),visible[0]))
    return result


def _target(ctx):
    obj=ctx.active_object
    if _is_mesh(obj):
        return obj,obj.find_armature()
    if obj and obj.type=='MESH':
        group=_family(ctx,obj)
        if group:return obj,group[1]
    if obj and obj.type=='ARMATURE':
        saved=ctx.scene.sp_physics_mesh
        candidates=[o for o in _meshes(ctx,obj) if ctx.view_layer.objects.get(o.name)==o]
        if saved and ctx.view_layer.objects.get(saved.name)==saved:
            if saved in candidates:return saved,obj
            group=_family(ctx,saved)
            if group and group[1]==obj:return saved,obj
        if candidates:
            return next((o for o in candidates if not o.hide_get()),candidates[0]),obj
    if ctx.mode=='OBJECT':
        choices=_body_candidates(ctx)
        if len(choices)==1:
            return choices[0],_family(ctx,choices[0])[1]
    raise ValueError('请选择普通 Body、身体分离件或对应的导入骨架')


def _editable(ctx, *, quick=False):
    mesh,rig=_target(ctx)
    group=_family(ctx,mesh)
    if quick and not group:
        bodies=_body_candidates(ctx)
        if len(bodies)!=1 or ctx.mode!='OBJECT':
            raise ValueError('请先选中要添加物理的 Body 或它的分离件')
        mesh=bodies[0]
        group=_family(ctx,mesh)
        rig=group[1]
    if mesh.library or mesh.data.library or rig.library or rig.data.library:
        raise ValueError('请先将导入网格和骨架本地化')
    if ctx.view_layer.objects.get(rig.name)!=rig:
        raise ValueError('绑定骨架未在当前视图层中')
    if not any(m.type=='ARMATURE' and m.object==rig and m.use_vertex_groups for m in mesh.modifiers):
        if not group or group[0]==mesh:
            raise ValueError('导入网格缺少启用顶点组的骨架修改器')
    if ctx.mode=='EDIT_MESH':
        bpy.ops.object.mode_set(mode='OBJECT')
    return mesh,rig


def _catalog(mesh,rig):
    if _is_mesh(mesh):
        return mesh
    group=_family(bpy.context,mesh)
    if group and group[1]==rig:
        return group[0]
    raise ValueError('无法确定分离件所属的 Body，请选中原始身体网格')


def _bones(rig):
    return rig.data.edit_bones if rig.mode == 'EDIT' else rig.data.bones


def _active_bone(rig):
    return _bones(rig).active


def _cache_key(mesh):
    return mesh.get('sp_manifest_digest') or mesh['sp_origin']


def _remember_native(mesh, names):
    if len(_display_native) >= 16 and _cache_key(mesh) not in _display_native:
        _display_native.clear()
    _display_native[_cache_key(mesh)] = set(names)


def _native(mesh, rig):
    # The original bone identities come from the source format, never from a
    # name prefix or currently populated vertex groups.
    from .physics import native_bones
    mesh=_catalog(mesh,rig)
    source = {name: parent or '' for name, parent in native_bones(mesh)}
    if not source:
        raise ValueError('找不到原始骨骼清单')
    bones = _bones(rig)
    for name, parent in source.items():
        bone = bones.get(name)
        actual = bone.parent.name if bone and bone.parent else ''
        if bone is None or actual != parent:
            raise ValueError('原始骨骼缺失或父级变化，请先恢复：' + name)
    _remember_native(mesh, source)
    return set(source)


def _unregistered(mesh, rig):
    mesh=_catalog(mesh,rig)
    key = _cache_key(mesh)
    bones = _bones(rig)
    if key not in _display_native:
        # Only source-bearing scenes with extra bones need a native catalog.
        # Keep the result across redraws. Authoring operations validate again.
        if len(bones) <= json.loads(mesh['sp_origin'])['bone_count']:
            return []
        try:
            from .physics import native_bones
            _remember_native(mesh, [name for name, _ in native_bones(mesh)])
        except (ValueError, OSError, RuntimeError):
            _display_native[key] = None
    native = _display_native[key]
    if native is None:
        return None
    pending = [bones.get(chain.root) for chain in rig.data.sp_physics_chains]
    described = set()
    while pending:
        bone = pending.pop()
        if bone is None or bone.name in described:
            continue
        described.add(bone.name)
        pending.extend(bone.children)
    return sorted(set(bones.keys()) - native - described)


def _choice(rig):
    index = rig.data.sp_physics_chain_index
    if not 0 <= index < len(rig.data.sp_physics_chains):
        raise ValueError('请选择一条物理链')
    return rig.data.sp_physics_chains[index]


def _chain(rig, root, native=None, *, connected_root=False, unbound=False):
    bones = _bones(rig)
    bone = bones.get(root)
    if bone is None:
        raise ValueError('找不到已登记的链头骨：' + root)
    if native is not None and (root in native or (not bone.parent and not unbound) or (bone.parent and bone.parent.name not in native)):
        raise ValueError('链头必须直接挂在一根原始骨骼下：' + root)
    if bone.use_connect and not connected_root:
        raise ValueError('链头须关闭相连（Connected）：' + root)
    result = []
    while bone:
        if native is not None and bone.name in native:
            raise ValueError('不能将原始骨骼登记为物理链：' + bone.name)
        if any(bone.name == item.name for item in result):
            raise ValueError('物理链存在循环：' + bone.name)
        if result and not bone.use_connect:
            raise ValueError('后续子骨须保持相连（Connected）：' + bone.name)
        if bone.length <= 1e-5:
            raise ValueError('物理骨长度过小：' + bone.name)
        if not bone.use_deform:
            raise ValueError('物理骨须启用变形：' + bone.name)
        result.append(bone)
        children = list(bone.children)
        if len(children) > 1:
            raise ValueError('物理骨链不能分叉：' + bone.name)
        bone = children[0] if children else None
    return result


def _registered(rig, native):
    names = set()
    for chain in rig.data.sp_physics_chains:
        members = {bone.name for bone in _chain(rig, chain.root, native, unbound=True)}
        if names.intersection(members):
            raise ValueError('物理链重复登记：' + chain.root)
        names.update(members)
    return names


def _activate(ctx, obj):
    if ctx.view_layer.objects.get(obj.name) != obj:
        raise ValueError('对象未在当前视图层中：' + obj.name)
    if ctx.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    for other in ctx.selected_objects:
        other.select_set(False)
    obj.hide_viewport = False
    obj.hide_set(False)
    obj.select_set(True)
    ctx.view_layer.objects.active = obj


def _edit(ctx, mesh, rig):
    ctx.scene.sp_physics_mesh = mesh
    if ctx.active_object == rig and rig.mode == 'EDIT':
        return
    if ctx.scene.sp_physics_edit_rig != rig:
        ctx.scene.sp_physics_edit_rig = rig
        ctx.scene.sp_physics_hidden = rig.hide_get()
        ctx.scene.sp_physics_hidden_viewport = rig.hide_viewport
    _activate(ctx, rig)
    bpy.ops.object.mode_set(mode='EDIT')


def _back(ctx, mesh, rig, paint=False):
    _activate(ctx, mesh)
    if ctx.scene.sp_physics_edit_rig == rig:
        rig.hide_set(ctx.scene.sp_physics_hidden)
        rig.hide_viewport = ctx.scene.sp_physics_hidden_viewport
        ctx.scene.sp_physics_edit_rig = None
    # Do not retain a detached object after Blender joins it back into Body.
    ctx.scene.sp_physics_mesh = None
    if paint:
        bpy.ops.object.mode_set(mode='WEIGHT_PAINT')


def _select_edit(rig, name):
    bones = rig.data.edit_bones
    bone = bones.get(name)
    if bone is None:
        raise ValueError('找不到骨骼：' + name)
    for item in bones:
        item.select = item.select_head = item.select_tail = False
    bone.hide = False
    bone.select = bone.select_head = bone.select_tail = True
    bones.active = bone


def _group_targets(ctx,rig,mesh):
    family=_family(ctx,mesh)
    if family:
        meshes=family[2]
    else:
        # Never route an explicitly imported hair/face asset into the Body set.
        meshes=[o for o in _meshes(ctx,rig) if o==mesh or
                (mesh.get('sp_id') and o.get('sp_id')==mesh.get('sp_id'))]
    if any(o.library or o.data.library or not o.is_editable or not o.data.is_editable for o in meshes):
        raise ValueError('身体分离件含不可编辑的外链对象，请先本地化')
    if any(_rig_links(o)-{rig} for o in meshes):
        raise ValueError('分离件同时使用不同骨架，请检查骨架修改器')
    shared={o.data for o in meshes if o.data.users>1}
    if shared:
        keep=set(meshes)
        for obj in bpy.data.objects:
            if obj.type=='MESH' and obj.data in shared and obj not in keep:
                raise ValueError('共享网格还被其他对象使用，请先将网格独立化：'+obj.name)
    return meshes


def _add_groups(meshes, names, rig):
    added = []
    try:
        for mesh in meshes:
            for name in sorted(names):
                if mesh.vertex_groups.get(name) is None:
                    group = mesh.vertex_groups.new(name=name)
                    added.append((mesh, group.name))
        # Name-only pieces can be joined later. Never fabricate an import record
        # or add a modifier just to let Blender keep their painted groups.
        for mesh in meshes:
            if not any(m.type=='ARMATURE' and m.object==rig and m.use_vertex_groups for m in mesh.modifiers):
                mesh['sp_group_rig']=rig
    except Exception:
        for mesh, name in reversed(added):
            mesh.vertex_groups.remove(mesh.vertex_groups[name])
        raise
    for obj in meshes:
        owned={n for origin,n in added if origin.data==obj.data and _auto_bone.fullmatch(n)}
        if owned:
            _set_owned(obj,_owned(obj)|owned)
    return len(added)


def _sync(ctx, mesh, rig):
    native = _native(mesh, rig)
    names = _registered(rig, native)
    return _add_groups(_group_targets(ctx, rig, mesh), names, rig)


def _first_available(rig, meshes):
    used = {bone.name.casefold() for bone in _bones(rig)}
    used.update(group.name.casefold() for mesh in meshes for group in mesh.vertex_groups)
    used.update(chain.root.casefold() for chain in rig.data.sp_physics_chains)
    # Avoid activating a pre-existing unrelated group on this rig by name.
    for obj in bpy.data.objects:
        if obj.type=='MESH' and any(m.type=='ARMATURE' and m.object and m.object.data==rig.data for m in obj.modifiers):
            used.update(g.name.casefold() for g in obj.vertex_groups)
    for obj in bpy.data.objects:
        if obj.type=='MESH' and obj.get('sp_group_rig')==rig:
            used.update(g.name.casefold() for g in obj.vertex_groups)
    index = 1
    while True:
        name = f'SP_Phys_{index:04d}'
        index += 1
        if name.casefold() not in used:
            return index-1


def _new_name(rig,meshes):
    index=_first_available(rig,meshes)
    rig.data.sp_physics_next=index+1
    return f'SP_Phys_{index:04d}'


def _create_segment(rig, parent, meshes, length_cm, connected):
    bone = rig.data.edit_bones.new(_new_name(rig, meshes))
    try:
        direction = parent.tail - parent.head
        if direction.length < 1e-6:
            direction = Vector((0, 0, -1))
        bone.head = parent.tail
        bone.tail = bone.head + direction.normalized() * (length_cm * .01)
        bone.parent = parent
        bone.use_connect = connected
        bone.use_deform = True
    except Exception:
        rig.data.edit_bones.remove(bone)
        raise
    return bone


def _record(rig, root, label):
    chain = rig.data.sp_physics_chains.add()
    chain.root = root
    chain.label = label.strip() or '物理链 ' + root
    rig.data.sp_physics_chain_index = len(rig.data.sp_physics_chains) - 1
    return chain


# Automatic cleanup is restricted to a recorded suffix, never a prefix sweep.
# Native Edit-mode X only undoes bone edits. Commit mesh changes in a distinct
# undoable Object-mode operator after the edit, never in the depsgraph callback.
_auto_bone=re.compile(r"SP_Phys_[0-9]{4,}\Z")
_seen={}
_pending=set()
_legacy_groups={}
_undo_state={}


def _owned(obj):
    # Only groups actually added by this plugin (or proven on a pre-upgrade chain).
    value=obj.data.get('sp_physics_groups')
    return set(value.split()) if isinstance(value,str) else _legacy_groups.get(obj.data.session_uid,set())


def _set_owned(obj,names):
    if names:
        obj.data['sp_physics_groups']=' '.join(sorted(names))
    elif 'sp_physics_groups' in obj.data:
        obj.data['sp_physics_groups']=''



def _rig_key(rig):
    return rig.data.session_uid


def _walk_names(rig,root):
    b=_bones(rig).get(root)
    result=[]
    while b:
        if len(b.children)>1 or b.name in result:return None
        result.append(b.name)
        b=b.children[0] if b.children else None
    return result


def _remember(rig,row,*,new=()):
    names=_walk_names(rig,row.root)
    if not names:return
    prev=_history(rig,row)
    owned=set(new)
    if prev:owned.update(prev[1])
    raw=[names,[n for n in names if n in owned]]
    row['sp_owned_tail']=json.dumps(raw,ensure_ascii=False,separators=(',',':'))
    _seen.setdefault((_rig_key(rig),row.root),raw)


def _history(rig,row):
    saved=row.get('sp_owned_tail')
    if saved:
        try:
            data=json.loads(saved)
            if len(data)==2 and data[0] and data[0][0]==row.root:return data
        except (TypeError,ValueError,IndexError,KeyError):
            pass
    return _seen.get((_rig_key(rig),row.root))


def _capture_legacy(rig):
    # Compatibility for files saved before membership tracking. Trust only a
    # currently live, connected auto-named chain which we have actually seen.
    for row in rig.data.sp_physics_chains:
        if _history(rig,row) or not _auto_bone.fullmatch(row.root):continue
        names=_walk_names(rig,row.root)
        if not names or not all(_auto_bone.fullmatch(n) for n in names):continue
        if not all(_bones(rig)[n].use_connect for n in names[1:]):continue
        _seen[(_rig_key(rig),row.root)]=(names,list(names))
        for obj in bpy.data.objects:
            if obj.type!='MESH' or not _stem(obj):continue
            if obj.find_armature()!=rig and obj.get('sp_group_rig')!=rig:continue
            present={n for n in names if n in obj.vertex_groups}
            if present:_legacy_groups.setdefault(obj.data.session_uid,set()).update(present)


def _lost_tails(rig):
    records=[]
    for row in rig.data.sp_physics_chains:
        prior=_history(rig,row)
        if not prior:continue
        old,owned=prior
        now=_walk_names(rig,row.root)
        if not now or len(now)>=len(old):continue
        present=set(now)
        if now!=[n for n in old if n in present]:continue
        removed=[n for n in old if n not in present]
        if any(n in _bones(rig) or n not in owned or not _auto_bone.fullmatch(n) for n in removed):
            continue
        records.append((row.root,tuple(removed)))
    return records


def _tail_plan(mesh,rig,names):
    native=_native(mesh,rig)
    if names & native or not names or any(not _auto_bone.fullmatch(n) for n in names):
        raise ValueError('只允许清理已记录的自定义物理子骨')
    if any(c.root in names for c in rig.data.sp_physics_chains):
        raise ValueError('链头请用删除物理链处理')
    targets=[o for o in _removal_meshes(rig,names) if _owned(o)&names]
    for o in targets:
        for n in names:
            g=o.vertex_groups.get(n)
            if n in _owned(o) and g and g.lock_weight:
                raise ValueError('请先解锁物理顶点组 '+o.name+' / '+n)
    return targets


def _purge_tail(rig,targets,names):
    count=0
    for obj in targets:
        groups=obj.vertex_groups
        active=groups.active.name if groups.active else ''
        owned=_owned(obj)
        for n in sorted(names & owned,reverse=True):
            g=groups.get(n)
            if g:
                groups.remove(g)
                count+=1
        _set_owned(obj,owned-names)
        if active in groups:groups.active_index=groups[active].index
    for row in rig.data.sp_physics_chains:
        prior=_history(rig,row)
        if prior and names.intersection(prior[0]):
            _remember(rig,row)
    owners=[o for o in bpy.data.objects if o.type=='MESH' and o.get('sp_group_rig')==rig]
    rig.data.sp_physics_next=_first_available(rig,owners)
    _pending.discard(_rig_key(rig))
    return count


class SPPhysicsCleanDeleted(bpy.types.Operator):
    bl_idname='spforge.physics_clean_deleted'
    bl_label='清理已删子骨的顶点组'
    bl_description='只清理已记录且已删除的链尾骨同名组和组内权重，可撤销'
    bl_options={'UNDO','INTERNAL'}

    def execute(self,ctx):
        try:
            mesh,rig=_target(ctx)
            lost=_lost_tails(rig)
            if not lost:return {'CANCELLED'}
            names={n for _,segment in lost for n in segment}
            targets=_tail_plan(mesh,rig,names)
            if ctx.mode!='OBJECT':_back(ctx,mesh,rig)
            if lost!=_lost_tails(rig):
                raise ValueError('编辑模式切换时骨链变化，请重新同步')
            count=_purge_tail(rig,targets,names)
            self.report({'INFO'},f'已清理 {len(names)} 根已删子骨的 {count} 个同名物理组')
            return {'FINISHED'}
        except (RuntimeError,ValueError,OSError) as exc:
            self.report({'ERROR'},str(exc)[:240])
            return {'CANCELLED'}


class SPPhysicsTrim(bpy.types.Operator):
    bl_idname='spforge.physics_trim'
    bl_label='删除末节子骨'
    bl_description='仅删除当前链最后一根插件子骨和各分离件上的同名组及其权重，返回物体模式以保留完整撤销'
    bl_options={'UNDO'}
    target:StringProperty(options={'HIDDEN','SKIP_SAVE'})

    def invoke(self,ctx,event):
        try:
            mesh,rig=_target(ctx)
            chain=_choice(rig)
            self.target=_chain(rig,chain.root,_native(mesh,rig),unbound=True)[-1].name
            return ctx.window_manager.invoke_confirm(self,event,title='删除末节 '+self.target,
                message='同时删除同名物理组及组内权重，保留其他骨和权重。',confirm_text='删除末节')
        except (ValueError,RuntimeError,OSError) as exc:
            self.report({'ERROR'},str(exc)[:240]);return {'CANCELLED'}

    def execute(self,ctx):
        try:
            mesh,rig=_editable(ctx)
            _capture_legacy(rig)
            row=_choice(rig)
            names=[b.name for b in _chain(rig,row.root,_native(mesh,rig),unbound=True)]
            if len(names)<2:raise ValueError('仅剩链头，请使用删除物理链')
            tip=names[-1]
            if self.target and self.target!=tip:raise ValueError('末节已改变，请重新选择')
            prior=_history(rig,row)
            if not prior or tip not in prior[1]:raise ValueError('所选末节不属于插件创建的子骨')
            if _lost_tails(rig):raise ValueError('请先同步已删除的子骨')
            targets=_tail_plan(mesh,rig,{tip})
            if ctx.mode!='OBJECT':_back(ctx,mesh,rig)
            _edit(ctx,mesh,rig)
            try:
                b=rig.data.edit_bones[tip]
                if b.children or b.parent.name!=names[-2]:raise ValueError('末节骨层级已改变')
                rig.data.edit_bones.remove(b)
                _select_edit(rig,names[-2])
            finally:_back(ctx,mesh,rig)
            count=_purge_tail(rig,targets,{tip})
            self.report({'INFO'},f'已删除 {tip} 及 {count} 个同名物理组')
            return {'FINISHED'}
        except (ValueError,RuntimeError,OSError) as exc:
            self.report({'ERROR'},str(exc)[:240]);return {'CANCELLED'}


@bpy.app.handlers.persistent
def _load_history(*args):
    _seen.clear();_pending.clear();_legacy_groups.clear();_undo_state.clear()
    for rig in bpy.data.objects:
        if rig.type=='ARMATURE' and not rig.library and rig.data.sp_physics_chains:
            _capture_legacy(rig)


@bpy.app.handlers.persistent
def _reset_pending(*args):
    # Do not automatically repeat a mesh cleanup which was just undone.
    _pending.clear()
    _undo_state.clear()
    for rig in bpy.data.objects:
        if rig.type=='ARMATURE' and rig.data.sp_physics_chains:
            _undo_state[_rig_key(rig)]=tuple(_lost_tails(rig))


@bpy.app.handlers.persistent
def _watch_edit(scene,graph):
    # Never edit user data or invoke operators from a Blender evaluation callback.
    if not graph.id_type_updated('ARMATURE'):return
    rig=getattr(bpy.context,'active_object',None)
    if not rig or rig.type!='ARMATURE' or rig.library or not rig.data.sp_physics_chains:return
    if rig.mode=='EDIT':
        _capture_legacy(rig)
        key=_rig_key(rig)
        lost=tuple(_lost_tails(rig))
        if key in _undo_state:
            if _undo_state[key]==lost:return
            _undo_state.pop(key,None)
        if lost:_pending.add(key)
        else:_pending.discard(key)


def _finish_native():
    if not _pending:return .3
    try:
        ctx=bpy.context
        if ctx.mode=='OBJECT' and not ctx.window_manager.is_interface_locked:
            mesh,rig=_target(ctx)
            key=_rig_key(rig)
            if key in _pending:
                _pending.discard(key)
                if _lost_tails(rig):
                    bpy.ops.spforge.physics_clean_deleted('EXEC_DEFAULT',True)
    except (RuntimeError,ValueError,ReferenceError,AttributeError) as exc:
        print('SP Forge · 请使用同步物理顶点组检查删除状态',exc)
    return .3


_HOOKS=((bpy.app.handlers.load_post,_load_history),
        (bpy.app.handlers.undo_post,_reset_pending),
        (bpy.app.handlers.redo_post,_reset_pending),
        (bpy.app.handlers.depsgraph_update_post,_watch_edit))


class _PhysicsOperator:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, ctx):
        try:
            _target(ctx)
            return True
        except (ValueError, AttributeError):
            return False

    def execute(self, ctx):
        try:
            mesh, rig = _editable(ctx, quick=isinstance(self, SPPhysicsQuickAdd))
            _capture_legacy(rig)
            if _lost_tails(rig):
                if 'FINISHED' not in bpy.ops.spforge.physics_clean_deleted('EXEC_DEFAULT',True):
                    raise ValueError('已删除的物理组未能安全清理')
            self.run(ctx, mesh, rig)
            return {'FINISHED'}
        except (ValueError, RuntimeError, OSError) as exc:
            self.report({'ERROR'}, str(exc)[:240])
            return {'CANCELLED'}


class SPPhysicsUseParent(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_use_parent'
    bl_label = '取活动原骨'

    def run(self, ctx, mesh, rig):
        bone = _active_bone(rig)
        if bone is None or bone.name not in _native(mesh, rig):
            raise ValueError('请选择一根原始骨骼作为挂点')
        rig.data.sp_physics_parent = bone.name


class SPPhysicsQuickAdd(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_quick_add'
    bl_label = '添加物理骨骼'
    bl_description = '在普通 Body 的世界原点创建一根骨并选中，直接用 G 移动、R 旋转'

    def run(self,ctx,mesh,rig):
        native=_native(mesh,rig)
        _registered(rig,native)
        meshes=_group_targets(ctx,rig,mesh)
        parent=rig.data.sp_physics_parent
        if parent and parent not in native:
            raise ValueError('请先清空挂点或选择一根原始骨骼')
        if abs(rig.matrix_world.to_3x3().determinant()) < 1e-12:
            raise ValueError('骨架缩放为零，无法换算世界原点')
        _edit(ctx,mesh,rig)
        inv=rig.matrix_world.inverted()
        bones=rig.data.edit_bones
        b=bones.new(_new_name(rig,meshes))
        name=b.name
        try:
            b.head=inv @ Vector((0,0,0))
            b.tail=inv @ Vector((0,0,.08))
            b.use_connect=False
            if parent:b.parent=bones[parent]
            b.use_deform=True
            _add_groups(meshes,{name} | _registered(rig,native),rig)
        except Exception:
            bones.remove(b)
            raise
        _remember(rig,_record(rig,name,''),new=[name])
        _select_edit(rig,name)
        self.report({'INFO'},'已选中原点新骨，G 移动，R 旋转'+('' if parent else '。导出前请设置挂点'))


class SPPhysicsAttach(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_attach'
    bl_label = '将当前链挂到原骨'
    bl_description = '仅修改链头的父级，保留摆好的位置、长度和滚转'
    parent: StringProperty(name='挂点原骨')

    def run(self,ctx,mesh,rig):
        native=_native(mesh,rig)
        parent=self.parent or rig.data.sp_physics_parent
        if parent not in native:
            raise ValueError('请选择挂点原骨，不能挂到另一条物理链')
        root=_choice(rig).root
        _chain(rig,root,native,unbound=True)
        _edit(ctx,mesh,rig)
        b=rig.data.edit_bones[root]
        head,tail,roll=b.head.copy(),b.tail.copy(),b.roll
        b.use_connect=False
        b.parent=rig.data.edit_bones[parent]
        b.head=head
        b.tail=tail
        b.roll=roll
        rig.data.sp_physics_parent=parent
        _select_edit(rig,root)
        self.report({'INFO'},'已挂到 '+parent+'，保留链头位置')


class SPPhysicsAdd(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_add_chain'
    bl_label = '创建物理链'
    parent: StringProperty(name='挂点原骨')
    label: StringProperty(name='名称')
    segments: IntProperty(name='骨骼数量', min=1, max=64, default=1)
    length_cm: FloatProperty(name='每段长度（厘米）', min=.1, max=1000, default=8)

    def invoke(self, ctx, event):
        try:
            mesh, rig = _target(ctx)
            active = _active_bone(rig)
            native = _native(mesh, rig)
            if not self.parent:
                self.parent = rig.data.sp_physics_parent or (active.name if active and active.name in native else '')
            return ctx.window_manager.invoke_props_dialog(self)
        except (ValueError, RuntimeError, OSError) as exc:
            self.report({'ERROR'}, str(exc)[:240])
            return {'CANCELLED'}

    def draw(self, ctx):
        _, rig = _target(ctx)
        ui = self.layout
        ui.prop_search(self, 'parent', rig.data, 'bones')
        for name in ('label', 'segments', 'length_cm'):
            ui.prop(self, name)

    def run(self, ctx, mesh, rig):
        active = _active_bone(rig)
        native = _native(mesh, rig)
        parent_name = self.parent or rig.data.sp_physics_parent or (active.name if active else '')
        if parent_name not in native:
            raise ValueError('挂点必须选择原始骨骼')
        meshes = _group_targets(ctx, rig, mesh)
        _edit(ctx, mesh, rig)
        parent = rig.data.edit_bones[parent_name]
        names = []
        try:
            for i in range(self.segments):
                parent = _create_segment(rig, parent, meshes, self.length_cm, i > 0)
                names.append(parent.name)
            _add_groups(meshes,set(names) | _registered(rig,native),rig)
        except Exception:
            for name in reversed(names):
                rig.data.edit_bones.remove(rig.data.edit_bones[name])
            raise
        _remember(rig,_record(rig, names[0], self.label),new=names)
        rig.data.sp_physics_parent = parent_name
        _select_edit(rig, names[0])
        self.report({'INFO'}, f'已创建 {len(names)} 段物理骨骼')


class SPPhysicsRegister(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_register_chain'
    bl_label = '登记已编辑的自建骨链'
    root: StringProperty(name='活动自建骨')
    label: StringProperty(name='名称')

    def run(self, ctx, mesh, rig):
        native = _native(mesh, rig)
        active = _active_bone(rig)
        root = self.root or (active.name if active else '')
        if not root or root in native:
            raise ValueError('请选择自建骨，原始骨不能登记为物理链')
        meshes = _group_targets(ctx, rig, mesh)
        _edit(ctx, mesh, rig)
        bone = rig.data.edit_bones.get(root)
        if bone is None:
            raise ValueError('找不到自建骨：' + root)
        while bone.parent and bone.parent.name not in native:
            bone = bone.parent
        names = [item.name for item in _chain(rig, bone.name, native, connected_root=True)]
        if set(names).intersection(_registered(rig, native)):
            raise ValueError('该链已经登记')
        previous = bone.use_connect
        bone.use_connect = False
        try:
            _add_groups(meshes,set(names) | _registered(rig,native),rig)
        except Exception:
            bone.use_connect = previous
            raise
        _remember(rig,_record(rig, bone.name, self.label))
        _select_edit(rig, bone.name)
        self.report({'INFO'}, f'已登记 {len(names)} 段骨骼')


class SPPhysicsAppend(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_append'
    bl_label = '追加子骨'
    bl_description = '从链尾接出一节并选中，Shift 单击可指定长度'
    length_cm: FloatProperty(name='长度（厘米）', min=.1, max=1000, default=8)

    def invoke(self, ctx, event):
        try:
            _, rig = _target(ctx)
            chain = _choice(rig)
            self.length_cm = min(1000., max(.1, _chain(rig, chain.root)[-1].length * 100))
            if event.shift:
                return ctx.window_manager.invoke_props_dialog(self)
            return self.execute(ctx)
        except (ValueError, RuntimeError, OSError) as exc:
            self.report({'ERROR'}, str(exc)[:240])
            return {'CANCELLED'}

    def run(self, ctx, mesh, rig):
        native = _native(mesh, rig)
        root = _choice(rig).root
        meshes = _group_targets(ctx, rig, mesh)
        _edit(ctx, mesh, rig)
        parent = _chain(rig, root, native, unbound=True)[-1]
        bone = _create_segment(rig, parent, meshes, self.length_cm, True)
        try:
            _add_groups(meshes, _registered(rig,native), rig)
        except Exception:
            rig.data.edit_bones.remove(bone)
            raise
        _remember(rig,_choice(rig),new=[bone.name])
        _select_edit(rig, bone.name)


def _removal_meshes(rig, names):
    # Bone ownership is shared via Armature.data, deform weights via Mesh.data.
    # Include hidden and out-of-scene users, and process each mesh datablock once.
    targets={}
    def named_part(obj):
        marked=obj.get('sp_group_rig')
        return bool(marked and marked.type=='ARMATURE' and marked.data==rig.data and not (_rig_links(obj)-{marked}))
    for obj in bpy.data.objects:
        if obj.type!='MESH':
            continue
        armatures=[m.object for m in obj.modifiers if m.type=='ARMATURE' and m.object and m.use_vertex_groups]
        if not named_part(obj) and not any(a.data==rig.data for a in armatures):
            continue
        if not any(obj.vertex_groups.get(n) is not None for n in names):
            continue
        if any(a.data!=rig.data for a in armatures):
            raise ValueError('该网格同时使用另一套骨架，无法安全删除同名组：'+obj.name)
        if obj.library or obj.data.library or not obj.is_editable or not obj.data.is_editable or obj.data.is_editmode:
            raise ValueError('有绑定网格无法修改，请先退出网格编辑或本地化：'+obj.name)
        if _is_mesh(obj):
            native=_native(obj,rig)
            if names & native:
                raise ValueError('有同名组属于其他部件原骨：'+obj.name)
        targets.setdefault(obj.data.as_pointer(),obj)
    for obj in bpy.data.objects:
        if obj.type!='MESH' or obj.data.as_pointer() not in targets:
            continue
        if not named_part(obj) and not any(m.type=='ARMATURE' and m.object and m.object.data==rig.data and m.use_vertex_groups
                   for m in obj.modifiers):
            raise ValueError('网格数据还与未绑定此骨架的对象共用，请先独立化：'+obj.name)
    for obj in bpy.data.objects:
        if obj.parent_type=='BONE' and obj.parent and obj.parent.data==rig.data and obj.parent_bone in names:
            raise ValueError('对象仍挂在将要删除的骨上，请先改挂点：'+obj.name)
    return list(targets.values())


def _transfer_plan(obj, names, anchor, surviving):
    # Normalize in float64 before any Blender write. Single group weights are
    # clipped to 1 by Blender; general scene masks are never skinning inputs.
    from .skin_weights import _unit, EPS
    groups=obj.vertex_groups
    source={groups[n].index for n in names if n in groups}
    if any(groups[i].lock_weight for i in source):
        raise ValueError('请先解锁待删除的物理顶点组：'+obj.name)
    dest=groups.get(anchor) if anchor else None
    idx=dest.index if dest else -1
    other={g.index:g.name for g in groups if g.name in surviving and g.name != anchor}
    batches={}
    overflow=0
    moved=0
    for v in obj.data.vertices:
        old=0.
        move=0.
        for link in v.groups:
            if link.group==idx:
                old=link.weight
            elif link.group in source:
                move+=link.weight
        if not move:
            continue
        if not anchor:
            raise ValueError('链上已有权重，请先选择并挂到一根原骨，再删除')
        if dest and dest.lock_weight:
            raise ValueError('请先解锁挂点顶点组 '+anchor+' · '+obj.name)
        total=old+move
        if not math.isfinite(total) or total<0:
            raise ValueError(f'{obj.name} 顶点 {v.index} 权重无效，未删除')
        moved+=1
        if total <= 1.+EPS:
            batches.setdefault((anchor,min(1.,total)),[]).append(v.index)
            continue
        row={anchor:total}
        for link in v.groups:
            name=other.get(link.group)
            if name is None or link.weight==0.:
                continue
            if not math.isfinite(link.weight) or link.weight<0:
                raise ValueError(f'{obj.name} 顶点 {v.index} 权重无效，未删除')
            if groups[name].lock_weight:
                raise ValueError(f'{obj.name} 顶点 {v.index} 需要等比归一化，请先解锁骨骼组 {name}')
            row[name]=link.weight
        for name,weight in _unit(row).items():
            batches.setdefault((name,weight),[]).append(v.index)
        overflow+=1
    return batches,moved,overflow


class SPPhysicsRemove(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_remove_chain'
    bl_label = '删除物理链'
    bl_description = '删除当前链全部新增骨和同名组，链上权重合并到挂点原骨，仅在溢出顶点等比归一化骨骼权重。临时关闭请取消勾选启用物理'
    target_root: StringProperty(options={'HIDDEN','SKIP_SAVE'})

    def invoke(self,ctx,event):
        try:
            mesh,rig=_target(ctx)
            chain=_choice(rig)
            members=_chain(rig,chain.root,_native(mesh,rig),unbound=True)
            self.target_root=chain.root
            anchor=members[0].parent
            action='权重合并到 '+anchor.name+'，仅溢出顶点等比归一化' if anchor else '未挂载，仅允许删除没有权重的链'
            return ctx.window_manager.invoke_confirm(self,event,title='删除物理链 '+chain.label,
                message=f'删除 {len(members)} 根骨及绑定网格的同名组。'+action+'。',confirm_text='删除整条链')
        except (ValueError,RuntimeError,OSError) as exc:
            self.report({'ERROR'},str(exc)[:240])
            return {'CANCELLED'}

    def run(self,ctx,mesh,rig):
        data=rig.data
        root=_choice(rig).root
        if self.target_root and root!=self.target_root:
            raise ValueError('当前物理链已切换，请重新选择')
        if not rig.is_editable or not data.is_editable:
            raise ValueError('骨架不可编辑')
        # Never mutate mesh data inside armature edit undo, which only restores bones.
        if ctx.mode!='OBJECT':
            _back(ctx,mesh,rig)
        native=_native(mesh,rig)
        chain=_chain(rig,root,native,unbound=True)
        order=[bone.name for bone in chain]
        names=set(order)
        anchor=chain[0].parent.name if chain[0].parent else ''
        index=data.sp_physics_chain_index
        for i,c in enumerate(data.sp_physics_chains):
            if i!=index and c.root in names:
                raise ValueError('所选物理骨与另一条登记重叠，未作修改')
        meshes=_removal_meshes(rig,names)
        surviving=set(data.bones.keys())-names
        plans=[(o,*_transfer_plan(o,names,anchor,surviving)) for o in meshes]
        count=sum(n for _,_,n,_ in plans)
        normalized=sum(n for _,_,_,n in plans)
        # Switch modes only after checking every target. Store plain names, never
        # hold EditBone, vertex group or chain RNA pointers across mode changes.
        _edit(ctx,mesh,rig)
        try:
            if [b.name for b in _chain(rig,root,native,unbound=True)]!=order:
                raise ValueError('切换编辑模式后骨链发生变化，未删除')
            for name in reversed(order):
                data.edit_bones.remove(data.edit_bones[name])
        finally:
            _back(ctx,mesh,rig)
        for obj,batches,_,_ in plans:
            groups=obj.vertex_groups
            active=groups.active.name if groups.active else ''
            if batches:
                if anchor not in groups:
                    groups.new(name=anchor)
                for (name,total),vertices in batches.items():
                    groups[name].add(vertices,total,'REPLACE')
            for name in reversed(order):
                group=groups.get(name)
                if group is not None:
                    groups.remove(group)
            _set_owned(obj,_owned(obj)-names)
            restore=anchor if active in names else active
            if restore in groups:
                groups.active_index=groups[restore].index
        _seen.pop((_rig_key(rig),root),None)
        data.sp_physics_chains.remove(index)
        data.sp_physics_next=_first_available(rig,meshes)
        if not data.sp_physics_chains:
            for part in bpy.data.objects:
                if part.type=='MESH' and part.get('sp_group_rig')==rig:
                    del part['sp_group_rig']
        data.sp_physics_chain_index=max(0,min(index,len(data.sp_physics_chains)-1))
        self.report({'INFO'},f'已删除 {len(order)} 根骨和同名组'+(f'，{count} 个顶点的权重已回收到 {anchor}' if count else '')+(f'，{normalized} 个溢出顶点已归一化' if normalized else ''))


class SPPhysicsSync(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_sync_groups'
    bl_label = '同步物理顶点组'
    bl_description = '给同一个 Body 的所有分离件补齐缺失的物理骨顶点组，保留每一片各自的权重'

    def run(self, ctx, mesh, rig):
        if ctx.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')
        count = _sync(ctx, mesh, rig)
        self.report({'INFO'}, f'已新增 {count} 个空顶点组，既有权重保留')


class SPPhysicsEdit(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_edit_rig'
    bl_label = '编辑真实骨架'
    bone: StringProperty()

    def run(self, ctx, mesh, rig):
        _native(mesh, rig)
        _edit(ctx, mesh, rig)
        name = self.bone or (_choice(rig).root if rig.data.sp_physics_chains else rig.data.sp_physics_parent)
        if name:
            _select_edit(rig, name)


class SPPhysicsBack(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_return_mesh'
    bl_label = '返回网格'

    def run(self, ctx, mesh, rig):
        _back(ctx, mesh, rig)
        try:
            _sync(ctx, mesh, rig)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))


class SPPhysicsSelectGroup(_PhysicsOperator, bpy.types.Operator):
    bl_idname = 'spforge.physics_select_group'
    bl_label = '选择顶点组并刷权重'
    bone: StringProperty()
    paint: BoolProperty(name='进入权重绘制', default=True)

    def run(self, ctx, mesh, rig):
        if self.bone not in _registered(rig, _native(mesh, rig)):
            raise ValueError('该骨不在已登记物理链中')
        _back(ctx, mesh, rig)
        _sync(ctx, mesh, rig)
        mesh.vertex_groups.active_index = mesh.vertex_groups[self.bone].index
        if self.paint:
            bpy.ops.object.mode_set(mode='WEIGHT_PAINT')


class SPPhysicsList(bpy.types.UIList):
    bl_idname = 'SPFORGE_UL_physics_chains'

    def draw_item(self, ctx, layout, data, item, icon, active_data, active_propname, index=0, flt_flag=0):
        row = layout.row(align=True)
        row.prop(item, 'enabled', text='')
        row.label(text=item.label or item.root, icon='BONE_DATA')


class SPPhysicsPanel(bpy.types.Panel):
    bl_idname = 'SPFORGE_PT_physics'
    bl_label = '物理骨链'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'SP 模组'
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, ctx):
        return _PhysicsOperator.poll(ctx)

    def draw(self, ctx):
        mesh, rig = _target(ctx)
        data = rig.data
        ui = self.layout
        ui.label(text=mesh.name, icon='MESH_DATA')
        add=ui.row()
        add.scale_y=1.35
        add.operator('spforge.physics_quick_add',icon='BONE_DATA')
        group=_family(ctx,mesh)
        if group and len(group[2])>1:
            ui.label(text=f'同步 {len(group[2])} 个身体网格 · 只给当前网格刷权重',icon='GROUP_VERTEX')
        if not group:
            ui.label(text='快捷添加会选用场景中唯一的普通 Body',icon='INFO')
        if rig.mode=='EDIT':
            ui.label(text='G 移动   R 旋转   Shift + 追加子骨可指定长度')
        row = ui.row(align=True)
        row.operator('spforge.physics_edit_rig', icon='ARMATURE_DATA')
        row.operator('spforge.physics_return_mesh', icon='MESH_DATA')
        box = ui.box()
        box.prop_search(data, 'sp_physics_parent', data, 'bones', text='挂点原骨')
        box.operator('spforge.physics_use_parent', icon='BONE_DATA')
        if data.sp_physics_chains:
            box.operator('spforge.physics_attach',icon='CONSTRAINT_BONE').parent=data.sp_physics_parent
        row = box.row(align=True)
        row.operator('spforge.physics_add_chain', text='批量建链', icon='ADD').parent = data.sp_physics_parent
        row.operator('spforge.physics_register_chain', text='登记自建链', icon='CHECKMARK')
        unregistered = _unregistered(mesh, rig)
        if unregistered is None:
            ui.label(text='无法读取原骨清单，请核对源文件', icon='ERROR')
        elif unregistered:
            warning = ui.box()
            warning.label(text=f'未登记自建骨：{len(unregistered)} 根', icon='ERROR')
            warning.label(text='导出前请重新登记或自行删除')
        ui.template_list(SPPhysicsList.bl_idname, '', data, 'sp_physics_chains',
                         data, 'sp_physics_chain_index', rows=3)
        ui.operator('spforge.physics_sync_groups', icon='FILE_REFRESH')
        if not data.sp_physics_chains:
            return
        if data.sp_physics_chain_index >= len(data.sp_physics_chains):
            ui.label(text='请选择一条物理链')
            return
        chain = _choice(rig)
        box = ui.box()
        box.prop(chain, 'label')
        box.prop(chain, 'enabled')
        box.label(text='链头  ' + chain.root)
        if _lost_tails(rig):
            box.label(text='退出骨架编辑或继续追加时清理已删子骨组',icon='INFO')
            box.operator('spforge.physics_clean_deleted',icon='FILE_REFRESH')
        try:
            bones = _chain(rig, chain.root)
        except ValueError as exc:
            box.label(text=str(exc), icon='ERROR')
            box.label(text='请先恢复有效链头和层级，再删除整条链')
            return
        if bones[0].parent:
            box.label(text='挂点  ' + bones[0].parent.name)
        else:
            status=box.row()
            status.alert=True
            status.label(text='未挂载，选择挂点原骨后点上方挂载按钮',icon='ERROR')
        controls=box.row(align=True)
        controls.operator('spforge.physics_append', icon='ADD')
        history=_history(rig,chain)
        if len(bones)>1 and history and bones[-1].name in history[1] and not _lost_tails(rig):
            controls.operator('spforge.physics_trim',text='删除末节',icon='REMOVE')
        for bone in bones:
            row = box.row(align=True)
            row.operator('spforge.physics_edit_rig', text=bone.name, icon='BONE_DATA').bone = bone.name
            row.operator('spforge.physics_select_group', text='', icon='WPAINT_HLT').bone = bone.name
        settings = box.column(align=True)
        settings.prop(chain,'damping_mode')
        if chain.damping_mode=='STABLE' or (chain.damping_mode=='AUTO' and len(bones)>4):
            settings.label(text=f'当前 {len(bones)} 节 · 加强阻尼已开启',icon='INFO')
        for name in ('damping', 'stiffness', 'angle', 'gravity', 'radius', 'wind', 'alpha'):
            settings.prop(chain, name, slider=name in ('damping', 'alpha'))
        box.separator()
        box.operator('spforge.physics_remove_chain', icon='TRASH')
        collision.draw(ui,ctx,rig,chain,bones)


CLASSES = (collision.SPContactSphere, collision.SPBlocker, SPPhysicsChain, collision.SPCollisionPick, collision.SPCollisionAdd, collision.SPCollisionRemove, SPPhysicsUseParent, SPPhysicsQuickAdd, SPPhysicsAttach, SPPhysicsAdd, SPPhysicsRegister,
           SPPhysicsAppend, SPPhysicsCleanDeleted, SPPhysicsTrim, SPPhysicsRemove, SPPhysicsSync, SPPhysicsEdit,
           SPPhysicsBack, SPPhysicsSelectGroup, SPPhysicsList, SPPhysicsPanel)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Armature.sp_physics_chains = CollectionProperty(type=SPPhysicsChain)
    bpy.types.Armature.sp_physics_chain_index = IntProperty(default=0, min=0)
    bpy.types.Armature.sp_physics_next = IntProperty(default=1, min=1)
    bpy.types.Armature.sp_physics_parent = StringProperty(name='挂点原骨')
    bpy.types.Scene.sp_physics_mesh = PointerProperty(type=bpy.types.Object)
    bpy.types.Scene.sp_physics_edit_rig = PointerProperty(type=bpy.types.Object)
    bpy.types.Scene.sp_physics_hidden = BoolProperty()
    bpy.types.Scene.sp_physics_hidden_viewport = BoolProperty()
    collision.register()
    for hooks,fn in _HOOKS:
        if fn not in hooks:hooks.append(fn)
    if hasattr(bpy.data,'objects'):_load_history()
    if not bpy.app.background and not bpy.app.timers.is_registered(_finish_native):
        bpy.app.timers.register(_finish_native,first_interval=.3,persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_finish_native):bpy.app.timers.unregister(_finish_native)
    for hooks,fn in _HOOKS:
        if fn in hooks:hooks.remove(fn)
    _seen.clear();_pending.clear();_legacy_groups.clear();_undo_state.clear()
    collision.unregister()
    _body_file.cache_clear()
    _display_native.clear()
    for name in ('sp_physics_hidden_viewport', 'sp_physics_hidden',
                 'sp_physics_edit_rig', 'sp_physics_mesh'):
        delattr(bpy.types.Scene, name)
    for name in ('sp_physics_parent', 'sp_physics_next', 'sp_physics_chain_index', 'sp_physics_chains'):
        delattr(bpy.types.Armature, name)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
