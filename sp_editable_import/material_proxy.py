# SPDX-License-Identifier: GPL-3.0-or-later
"""Read only the triangles of one Blender material, in the rig's rest space."""
import bpy
import numpy as np
from mathutils import Vector
from .sphere_fit import fit_spheres


def parts(ctx,mesh,rig):
    from .physics_ui import _family
    family=_family(ctx,mesh)
    if not family or family[1]!=rig:
        raise ValueError('请先选中普通 Body 或属于它的分离件')
    return family[0],family[2]


def available(scene,material):
    # ID picker filtering only. Recheck identity and used faces on execution.
    from .physics_ui import _target
    try:
        ctx=bpy.context
        _,objs=parts(ctx,*_target(ctx))
        return any(slot.material==material for o in objs for slot in o.material_slots)
    except (ValueError,AttributeError,ReferenceError,RuntimeError):
        return False


def _coordinates(obj,base):
    def read(data):
        co=np.empty(len(data.vertices)*3,dtype=np.float32)
        data.vertices.foreach_get('co',co)
        return co.reshape(-1,3).astype(np.float64)
    if not obj.data.shape_keys:
        return read(obj.data)
    # Match the FBX mix, independent of current pose or a pinned preview key.
    import json
    from .states import TESTKEY
    temp=obj.copy()
    data=None
    try:
        data=obj.data.copy()
        temp.data=data
        if data.shape_keys is None or data.shape_keys==obj.data.shape_keys:
            raise ValueError('无法独立读取形态键，未改原模型')
        temp.show_only_shape_key=False
        keys=data.shape_keys
        if keys.use_relative and json.loads(base['sp_origin']).get('profile'):
            preview=keys.key_blocks.get(TESTKEY)
            if preview and preview!=keys.reference_key:preview.mute=True
        mix=temp.shape_key_add(name='SP_Bake',from_mix=True)
        co=np.empty(3*len(data.vertices),dtype=np.float32)
        mix.data.foreach_get('co',co)
        return co.reshape(-1,3).astype(np.float64)
    finally:
        bpy.data.objects.remove(temp,do_unlink=True)
        if data is not None and not data.users:bpy.data.meshes.remove(data)


def collect(ctx,mesh,rig,material,native):
    base,objs=parts(ctx,mesh,rig)
    found=False
    frames=[]
    size=0
    driver_names=sorted(native)
    bone_id={name:i for i,name in enumerate(driver_names)}
    if any(abs(v-1)>1.e-4 for v in rig.matrix_world.to_scale()):
        raise ValueError('请先应用骨架缩放，再生成材质碰撞')
    inv=rig.matrix_world.inverted()
    for obj in objs:
        selected=[i for i,s in enumerate(obj.material_slots) if s.material==material]
        if not selected:continue
        found=True
        data=obj.data
        if data.is_editmode:
            raise ValueError('请退出网格编辑模式后再生成碰撞')
        polys=np.empty(len(data.polygons),np.int32)
        data.polygons.foreach_get('material_index',polys)
        chosen=np.isin(polys,selected)
        if not chosen.any():continue
        data.calc_loop_triangles()
        pidx=np.empty(len(data.loop_triangles),np.int32)
        data.loop_triangles.foreach_get('polygon_index',pidx)
        indices=np.empty(len(pidx)*3,np.int32)
        data.loop_triangles.foreach_get('vertices',indices)
        tri=indices.reshape(-1,3)[chosen[pidx]]
        if not len(tri):continue
        used,remap=np.unique(tri.ravel(),return_inverse=True)
        pos=_coordinates(obj,base)[used]
        matrix=inv @ obj.matrix_world
        if obj.parent_type=='BONE' and obj.parent==rig:
            b=rig.data.bones.get(obj.parent_bone)
            if not b:raise ValueError('分离件的父骨缺失 '+obj.name)
            matrix=b.matrix_local @ rig.pose.bones[b.name].matrix.inverted() @ matrix
        m=np.asarray(matrix,dtype=np.float64)
        points=(pos@m[:3,:3].T+m[:3,3])*100.
        if not np.all(np.isfinite(points)):raise ValueError('所选材质顶点坐标无效')
        groups={g.index:bone_id[g.name] for g in obj.vertex_groups if g.name in bone_id}
        rows=[]
        for idx in used:
            rows.append([(groups[a.group],float(a.weight)) for a in data.vertices[int(idx)].groups
                         if a.group in groups and a.weight>0.])
        frames.append((points,remap.reshape(-1,3)+size,rows))
        size+=len(used)
    if not found:raise ValueError('请从当前 Body 的材质槽中选择碰撞材质')
    if not frames:raise ValueError('该材质在当前 Body 上没有实际分配的面，请改选有面的材质')
    points=np.concatenate([q[0] for q in frames])
    faces=np.concatenate([q[1] for q in frames])
    rows=[row for q in frames for row in q[2]]
    return points,faces,rows,driver_names
def _areas(points,faces):
    tri=points[faces]
    return np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)*.5


def _pieces(points,faces):
    # Weld seams in the numeric sampling copy only. Component separation stops a
    # single box/ball from spanning e.g. both legs through the empty space.
    _,keys=np.unique(np.round(points,4),axis=0,return_inverse=True)
    keyed=keys.ravel()[faces]
    parent=np.arange(int(keyed.max())+1,dtype=np.int32)
    while True:
        roots=parent[keyed]
        high=roots.max(axis=1)
        low=roots.min(axis=1)
        changed=high!=low
        if not changed.any():break
        for col in range(3):
            np.minimum.at(parent,roots[changed,col],low[changed])
        while True:
            nxt=parent[parent]
            if np.array_equal(nxt,parent):break
            parent=nxt
    labels=parent[keyed[:,0]]
    sort=np.argsort(labels,kind='stable')
    cuts=np.nonzero(np.diff(labels[sort]))[0]+1
    for idx in np.split(sort,cuts):
        if len(idx)>=4:yield idx


def _local_fit(points,faces,driver,rig,count):
    bind=rig.data.bones.get(driver)
    if not bind:raise ValueError('原骨不存在 '+driver)
    if any(abs(v-1)>1.e-4 for v in bind.matrix_local.to_scale()):
        raise ValueError('原骨静置缩放异常 '+driver)
    ids,remap=np.unique(faces.ravel(),return_inverse=True)
    inv=np.asarray(bind.matrix_local.inverted(),dtype=np.float64)
    xyz=points[ids]@inv[:3,:3].T+inv[:3,3]*100.
    # Canonicalize samples independent of the order of vertices, slots and
    # triangles produced by P / Ctrl+J. Never touch the actual mesh.
    tri=remap.reshape(-1,3)
    _,order=np.unique(np.round(xyz,5),axis=0,return_inverse=True)
    key=np.sort(order.ravel()[tri],axis=1)
    _,take=np.unique(key,axis=0,return_index=True)
    tri=tri[take]
    if len(tri)<4:raise ValueError('无法从这些面拟合有效体积')
    return fit_spheres(xyz,tri,max_spheres=count)

def _region_ids(faces,rows):
    # Accumulate native weights per face. Vertex group indices are resolved per
    # source beforehand; indices from separate objects are never interchangeable.
    ids=np.full(len(faces),-1,dtype=np.int32)
    for i,face in enumerate(faces):
        totals={}
        for index in face:
            for bone,w in rows[index]:
                totals[bone]=totals.get(bone,0.)+w
        if totals:ids[i]=max(totals,key=lambda bone:(totals[bone],-bone))
    return ids


def generate(ctx,mesh,rig,material,native,driver,root,limit):
    if driver and driver not in native:
        raise ValueError('碰撞体只能跟随这套骨架的原始骨骼')
    points,faces,rows,names=collect(ctx,mesh,rig,material,native)
    area=_areas(points,faces)
    good=area>1.e-10
    area=area[good];faces=faces[good]
    if len(faces)<4 or not np.isfinite(area).all():
        raise ValueError('该材质没有可用于碰撞的立体区域')
    if driver:
        ids=np.full(len(faces),names.index(driver),dtype=np.int32)
    else:
        ids=_region_ids(faces,rows)
        if ids.max()<0:
            if not root.parent or root.parent.name not in native:
                raise ValueError('所选材质没有原骨权重，请指定跟随原骨')
            ids[:]=names.index(root.parent.name)
    # Prefer larger patches close to this chain when a material spans the
    # whole character. Tiny islands must not consume the budget first.
    chain=[]
    b=root
    while b:
        chain.append(np.array(b.head_local)*100.)
        chain.append(np.array(b.tail_local)*100.)
        b=b.children[0] if b.children else None
    zones=[]
    for bone in np.unique(ids):
        if bone<0:continue
        at=np.flatnonzero(ids==bone)
        if len(at)<4:continue
        for region in _pieces(points,faces[at]):
            active=at[region]
            local=points[faces[active].ravel()]
            lo=local.min(axis=0);hi=local.max(axis=0)
            gap=np.maximum(0.,np.maximum(lo-chain,np.asarray(chain)-hi))
            distance=np.sqrt((gap*gap).sum(axis=1).min())
            score=float(area[active].sum())/(1.+(distance/28.)**2)
            zones.append((score,names[bone],active))
    zones.sort(key=lambda z:-z[0])
    # Spend the budget by diminishing returns, retrying the next zone if a
    # thin fragment cannot produce an interior section. A ball shape often
    # uses less than its allowance, leaving room for another region.
    assigned={}
    failed=set()
    full=set()
    remaining=limit
    while remaining>0:
        picks=[(z[0]/(1+len(assigned.get(i,()))),i) for i,z in enumerate(zones)
               if i not in failed and i not in full]
        if not picks:break
        counts={}
        for _ in range(remaining):
            i=max(picks,key=lambda x:zones[x[1]][0]/(1+len(assigned.get(x[1],()))+counts.get(x[1],0)))[1]
            counts[i]=counts.get(i,0)+1
        for i,add in counts.items():
            _,bone,at=zones[i]
            prev=assigned.get(i,())
            try:
                fit=_local_fit(points,faces[at],bone,rig,len(prev)+add)
            except (ValueError,np.linalg.LinAlgError):
                failed.add(i)
                continue
            if len(fit)<len(prev)+add:full.add(i)
            if len(fit)>len(prev):
                remaining-=len(fit)-len(prev)
                assigned[i]=fit
    if not assigned:
        raise ValueError('选中材质只有薄片、开边或零散面，无法拟合。请选有体积的区域，或指定跟随原骨后重试')
    result=[(zones[i][1],sample) for i in sorted(assigned) for sample in assigned[i]]
    if len(result)>limit or not all(s[3]>0 and all(map(np.isfinite,s)) for _,s in result):
        raise ValueError('材质生成的碰撞球无效')
    return result,len(faces),sum(len(zones[i][2]) for i in assigned)
