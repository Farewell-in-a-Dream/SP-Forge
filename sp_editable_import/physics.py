# SPDX-License-Identifier: GPL-3.0-or-later
"""Authoring metadata on a real Blender rig. Never derive native bone membership
from the user's editable bones or their UI order."""
from pathlib import Path
from functools import lru_cache
import json,math,re,hashlib
from mathutils import Matrix,Quaternion
from .delivery import require,rig_signature
from .skin_weights import MIN_WEIGHT


@lru_cache(maxsize=8)
def _source(file,expected,scale):
    from .bridge import read_model
    _,_,model,actual=read_model(Path(file),scale)
    require(actual==expected,'原始 uemodel 已变化，无法确认物理骨挂点')
    bones=model.skeleton.bones
    rows=[]
    for b in bones:
        local=Matrix.Translation(b.position) @ Quaternion((b.rotation[3],*b.rotation[:3])).normalized().to_matrix().to_4x4()
        rows.append((b.name,bones[b.parent_index].name if b.parent_index>=0 else '',local))
    return rows


def _native(meta):
    data=_source(meta['file'],meta['sha256'],meta['scale'])
    require(len(data)==meta['bone_count'],'原骨数量与导入记录不符')
    return data


def native_bones(obj):
    return [[name,parent] for name,parent,_ in _native(json.loads(obj['sp_origin']))]


def _validate_native(rig,source):
    # Blender may round-trip rotation/roll when entering Edit Mode. Compare the
    # local bind matrices with the UEFormat source, with a small numerical tolerance.
    for name,parent,local in source:
        b=rig.data.bones.get(name)
        require(b is not None,'原骨缺失或改名 '+name)
        require((b.parent.name if b.parent else '')==parent,'原骨父级被改动 '+name)
        mat=b.parent.matrix_local.inverted_safe() @ b.matrix_local if b.parent else b.matrix_local
        require(all(math.isfinite(mat[i][j]) and abs(mat[i][j]-local[i][j])<=(0.00002 if j==3 else 0.00012)
                    for i in range(3) for j in range(4)), '原骨静置姿势被改动 '+name)


def damping_exponent(damping,count,mode):
    # The solver preserves (1-D)**dt. Set the base-10 decay rate, not
    # a per-frame multiplier. Keep 0 and the old short-chain response.
    base=0.5+3.2*damping
    if mode=='LEGACY':return None
    scale=1.0 if mode=='STABLE' else min(1.0,max(0.0,(count-4)/4.0))
    if scale==0. or damping<=0.:return None
    strong=min(0.5+20.0*damping,5.0+2.0*damping)
    return base+(strong-base)*scale


def describe(obj,meta):
    rig=obj.find_armature()
    require(rig and len(rig.data.bones)>0,'原始骨架或绑定缺失')
    entries=getattr(rig.data,'sp_physics_chains',())
    if entries:
        from .physics_ui import _lost_tails
        require(not _lost_tails(rig),'检测到已删除的物理子骨，请先点「同步物理顶点组」再导出')
    if not entries and len(rig.data.bones)==meta['bone_count']:
        if meta.get('rest_rig') and rig_signature(rig)!=meta['rest_rig']:
            raise ValueError('骨名、父子关系或静置姿势发生变化，请恢复导入时的骨架')
        return {},[]
    source=_native(meta)
    base={name for name,_,_ in source}
    if meta.get('rest_rig'):
        require(rig_signature(rig,base)==meta['rest_rig'],'原骨名称、父级或静置姿势变化，请恢复原骨。仅对新增骨链进行编辑')
    else:_validate_native(rig,source)
    extras=set(rig.data.bones.keys())-base
    require(len({n.casefold() for n in base|extras})==len(base|extras),'UE 不区分骨名大小写，新增骨名重复')
    by_group={g.index:g.name for g in obj.vertex_groups if g.name in extras}
    painted=set()
    if by_group:
        used={l.vertex_index for l in obj.data.loops}
        for i in used:
            for a in obj.data.vertices[i].groups:
                if a.group in by_group and a.weight>=MIN_WEIGHT:painted.add(by_group[a.group])
    chains=[];skipped=[];seen=set()
    for row in entries:
        root=rig.data.bones.get(row.root)
        require(root and root.name in extras,'链头缺失或为原骨，请重新登记 '+row.root)
        require(root.parent and root.parent.name in base,'链头必须直接挂在原骨上 '+row.root)
        bones=[];lengths=[];b=root
        while b:
            require(b.name in extras and b.name not in seen,'物理骨重复登记或包含原骨 '+b.name)
            require(b.use_deform,'请为物理骨启用“变形” '+b.name)
            require(math.isfinite(b.length) and b.length>1e-5,'物理骨长度无效 '+b.name)
            require(len(b.children)<=1,'每条物理链只能有一条子链，分叉请另建链 '+b.name)
            if b!=root:require((b.head_local-b.parent.tail_local).length<.0001,'请把子骨头部与前一段尾部相接 '+b.name)
            bones.append(b.name);lengths.append(float(b.length)*100);seen.add(b.name)
            b=b.children[0] if b.children else None
        if not painted.intersection(bones):
            skipped.append(row.root);continue
        values={k:float(getattr(row,k)) for k in ('alpha','gravity','damping','stiffness','angle','wind','radius')}
        require(all(map(math.isfinite,values.values())),'物理参数必须是有限数字 '+row.root)
        if row.enabled and row.alpha>0:
            exponent=damping_exponent(row.damping,len(bones),row.damping_mode)
            if exponent is not None:values['damping_exponent']=exponent
        chains.append(dict(parent=root.parent.name,bones=bones,lengths_cm=lengths,
                           enabled=bool(row.enabled and row.alpha>0),**values))
    require(not (extras-seen),'请登记新增骨链，或检查未登记的骨骼 '+', '.join(sorted(extras-seen)[:5]))
    keep={n for c in chains for n in c['bones']}
    # FBX/Unreal sanitize dots, whitespace and some Unicode names differently.
    # Rename the temporary skeleton and matching skin groups together, never the artist's rig.
    reserved={k.casefold() for k in rig.data.bones.keys()}|{g.name.casefold() for g in obj.vertex_groups}
    for chain in chains:
        fixed=[]
        for name in chain['bones']:
            if re.fullmatch('[A-Za-z][A-Za-z0-9_]*',name) and name.casefold() not in ('none','armature'):
                fixed.append(name)
            else:
                alias='SP_Dyn_'+hashlib.sha256(name.encode('utf8')).hexdigest()[:20]+'X'
                require(alias.casefold() not in reserved,'物理骨的临时导出名冲突 '+name)
                reserved.add(alias.casefold())
                fixed.append(alias)
        if fixed!=chain['bones']:
            chain['source_bones']=chain['bones']
            chain['bones']=fixed
    from .collision import export_contacts
    live={entry.root:entry for entry in entries}
    for c in chains:
        export_contacts(live[c.get('source_bones',c['bones'])[0]],rig,base,c)
    out=dict(native_bones=[[n,parent] for n,parent,_ in source],physics_chains=chains,
             skip_physics_bones=sorted(extras-keep),native_count=len(base))
    return out,skipped
