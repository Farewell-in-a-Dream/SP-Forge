# SPDX-License-Identifier: GPL-3.0-or-later
"""Map disjoint material islands inside the disposable background Blender snapshot."""
from pathlib import Path
from collections import defaultdict
import hashlib
import numpy as np
import bpy
from mathutils import Matrix,Quaternion,kdtree
from v10 import read_v10
from skin_weights import filtered_row


def require(ok,why):
    if not ok:raise ValueError('变体映射 · '+why)


def data(items,key,width=1,dtype=np.int32):
    a=np.empty(len(items)*width,dtype=dtype);items.foreach_get(key,a)
    return a.reshape(-1,width) if width>1 else a


def read_source(plan,rel,digest):
    root=Path(plan['root']).resolve();path=(root/rel).resolve()
    require(path.is_relative_to(root) and path.suffix.lower()=='.uemodel','源路径超出角色目录')
    raw=path.read_bytes();require(hashlib.sha256(raw).hexdigest()==digest,'导出期间源文件已变动')
    return read_v10(raw,.01)[1]


def components(lod):
    parent=list(range(len(lod.vertices)))
    def find(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    for x,y,z in lod.indices.tolist():
        j=find(x);parent[find(y)]=parent[find(z)]=j
    root=np.array([find(i) for i in parent],dtype=np.int32)[lod.indices[:,0]]
    slots=[]
    for s in lod.materials:
        start=s.first_index//3;parts=defaultdict(list)
        for i,j in enumerate(root[start:start+s.num_faces],start):parts[j].append(i)
        groups=defaultdict(list)
        for f in parts.values():
            f=np.asarray(f,dtype=np.int32);pos=lod.vertices[lod.indices[f].ravel()]
            key=(len(f),*np.rint(np.r_[pos.min(axis=0),pos.max(axis=0)]*1000).astype(int))
            groups[key].append(f)
        slots.append(groups)
    return slots


def fits(a,b):
    # Bounding boxes only shortlist candidates. Require bidirectional vertex coverage
    # within 0.1 mm. Allow one outlier <=4 mm only with >=98% strict coverage.
    for src,dst in [(a,b),(b,a)]:
        tree=kdtree.KDTree(len(dst))
        for i,v in enumerate(dst):tree.insert(v,i)
        tree.balance()
        distances=[tree.find(v)[2] for v in src]
        if max(distances)>.004 or sum(x>.0001 for x in distances)>min(1,len(src)//50):return False
    return True


def original_ids(mesh,base):
    f=mesh.attributes.get('sp_source_face');v=mesh.attributes.get('sp_source_vertex')
    if f and v and f.domain=='FACE' and v.domain=='POINT':
        return data(f.data,'value')-1,data(v.data,'value')-1
    # Old .blend files did not carry provenance. Accept only a proven identical index stream.
    require(len(mesh.vertices)==len(base.vertices) and len(mesh.polygons)==len(base.indices) and
            np.array_equal(data(mesh.loops,'vertex_index'),base.indices.ravel()),'旧工程的面序已改变，请选「统一使用当前造型」或重新导入后编辑')
    return np.arange(len(mesh.polygons)),np.arange(len(mesh.vertices))


def changed_faces(obj,source,fi,vi):
    mesh=obj.data;orig=source.lods[0];bones=source.skeleton.bones
    valid=(vi>=0)&(vi<len(orig.vertices));safe=np.where(valid,vi,0)
    co=data(mesh.vertices,'co',3,np.float32)
    moved=(~valid)|(np.max(np.abs(orig.vertices[safe]-co),axis=1)>1e-7)
    # Islands with authored morphs must survive AUTO mapping even at value 0.
    if mesh.shape_keys:
        for key in mesh.shape_keys.key_blocks:
            if key==mesh.shape_keys.reference_key:continue
            moved |= np.max(np.abs(data(key.data,'co',3,np.float32)-co),axis=1)>1e-7
    repainted=np.zeros(len(mesh.vertices),dtype=bool)
    weights=[defaultdict(float) for _ in orig.vertices]
    for bi,j,w in orig.weights:
        if w:weights[j][bones[bi].name]+=w
    groups={g.index:g.name for g in obj.vertex_groups if g.name in obj.find_armature().data.bones}
    for j,v in enumerate(mesh.vertices):
        old=weights[safe[j]];current={groups[t.group]:t.weight for t in v.groups if t.group in groups and t.weight>0}
        # Compare against the same cutoff used on the disposable snapshot.
        old=filtered_row(old)
        if old.keys()!=current.keys() or any(abs(w-current[k])>1e-6 for k,w in old.items()):repainted[j]=True
    loops=data(mesh.loops,'vertex_index');corners=safe[loops];dirty=moved[loops]
    for layer,uv in zip(mesh.uv_layers,orig.uvs):
        dirty |= np.max(np.abs(data(layer.data,'uv',2,np.float32)-uv[corners]),axis=1)>2e-6
    color=mesh.color_attributes[0];require(color.domain=='CORNER' and color.data_type=='BYTE_COLOR','需要保留原始面角顶点色')
    dirty |= np.any(np.rint(data(color.data,'color_srgb',4,np.float32)*255)!=np.rint(orig.colors[0].data[corners]*255),axis=1)
    if len(orig.normals):
        # Blender encodes split normals in a tangent space and may merge corner fans.
        # Build the same reference in memory to avoid interpreting quantization as edits.
        ref=bpy.data.meshes.new('SP_StateReference')
        try:
            ref.from_pydata(orig.vertices.tolist(),[],orig.indices.tolist());ref.update()
            ref.polygons.foreach_set('use_smooth',np.ones(len(ref.polygons),bool))
            ref.normals_split_custom_set_from_vertices(orig.normals.tolist());ref.update()
            expected=data(ref.corner_normals,'vector',3,np.float32).reshape(-1,3,3)
            actual=data(mesh.corner_normals,'vector',3,np.float32)
        finally:bpy.data.meshes.remove(ref)
    offsets=data(mesh.polygons,'loop_start');counts=data(mesh.polygons,'loop_total')
    valid=(fi>=0)&(fi<len(orig.indices));index=np.where(valid,fi,0)
    changed=(~valid)|(counts!=3)|np.logical_or.reduceat(dirty,offsets)
    changed |= np.any(corners[offsets[:,None]+np.arange(3)]!=orig.indices[index],axis=1)
    if len(orig.normals):
        diff=np.linalg.norm(actual[offsets[:,None]+np.arange(3)]-expected[index],axis=2)
        changed |= (diff>.001).any(axis=1)
    return changed,repainted


def select_parts(obj,source,target,materials):
    a=source.lods[0];b=target.lods[0];fi,vi=original_ids(obj.data,a)
    dirty,repainted=changed_faces(obj,source,fi,vi);keep=(fi<0)|(fi>=len(a.indices))
    valid=np.flatnonzero(~keep);by_id=np.full(len(a.indices),-1,dtype=np.int32);by_id[fi[valid]]=valid
    freq=np.bincount(fi[valid],minlength=len(a.indices));duplicated=freq>1
    extras=valid[duplicated[fi[valid]]];copies=defaultdict(list)
    for j in extras:copies[fi[j]].append(j)
    slots=np.full(len(b.indices),-1,dtype=np.int32);mapped=edited=removed=0;whole=[]
    ag,bg=components(a),components(b)
    for s,(A,B) in enumerate(zip(ag,bg)):
        aa=a.materials[s];bb=b.materials[s];x=aa.first_index//3;y=bb.first_index//3
        whole_b=slice(y,y+bb.num_faces);slots[whole_b]=s
        rows=valid[(fi[valid]>=x)&(fi[valid]<x+aa.num_faces)]
        if not len(rows):slots[whole_b]=-1;removed+=sum(map(len,B.values()));continue
        if len(rows)==aa.num_faces and not dirty[rows].any() and np.all(freq[x:x+aa.num_faces]==1) and np.all(materials[rows]==materials[rows[0]]):
            slots[whole_b]=materials[rows[0]]
            if slots[y]!=s:whole.append(s)
            continue
        for key,sets in A.items():
            for faces in sets:
                indices=by_id[faces];indices=indices[indices>=0]
                if duplicated[faces].any():indices=np.array([j for f in faces for j in (copies[f] if duplicated[f] else [by_id[f]]) if j>=0],dtype=np.int32)
                clean=len(indices)==len(faces) and not duplicated[faces].any() and not dirty[indices].any()
                uniform=clean and np.all(materials[indices]==materials[indices[0]])
                if uniform and materials[indices[0]]==s:continue
                found=B.get(key,[])
                ok=len(sets)==len(found)==1 and fits(a.vertices[np.unique(a.indices[faces])],b.vertices[np.unique(b.indices[found[0]])])
                require(ok,f'原槽 {s} 的编辑区域不能唯一配对，可选择「统一使用当前造型」或分别制作两个身体')
                if uniform:
                    slots[found[0]]=materials[indices[0]];mapped+=1
                else:
                    slots[found[0]]=-1;keep[indices]=True
                    if len(indices):edited+=1
                    else:removed+=1
    transfers=map_paint(obj,a,b,fi,slots,keep,repainted) if repainted.any() else {}
    return slots,keep,transfers,dict(weight_transfers=len(transfers),islands=mapped,edited_islands=edited,removed_islands=removed,whole_slots=whole,changed_faces=int(dirty.sum()))


def map_paint(obj,base,target,fi,slots,keep,repainted):
    """Project paint-only edits onto native State geometry, per original slot.

    Edited geometry already carries its own weights. Keep untouched State areas
    native by comparing against all donors, including unmodified ones.
    """
    mesh=obj.data
    loops=data(mesh.loops,'vertex_index');starts=data(mesh.polygons,'loop_start')
    uv=data(mesh.uv_layers[0].data,'uv',2,np.float32)
    assigned={}
    for a,b in zip(base.materials,target.materials,strict=True):
        x=a.first_index//3;y=b.first_index//3
        rows=np.flatnonzero((fi>=x)&(fi<x+a.num_faces)&~keep)
        if not len(rows):continue
        # Only clean native triangles reach this path. At seams use the UV of
        # the closest matching corner to break ties in the rest-pose positions.
        corners=(starts[rows,None]+np.arange(3)).ravel()
        donors,first=np.unique(loops[corners],return_index=True)
        if not repainted[donors].any():continue
        donor_uv=uv[corners[first]]
        tree=kdtree.KDTree(len(donors))
        for i,v in enumerate(donors.tolist()):tree.insert(mesh.vertices[v].co,i)
        tree.balance()
        faces=np.flatnonzero(slots[y:y+b.num_faces]>=0)+y
        for j in np.unique(target.indices[faces]).tolist():
            pos=target.vertices[j];_,index,distance=tree.find(pos)
            matches=tree.find_range(pos,distance*1.000001+1.e-8)
            if len(matches)>1:
                _,_,index=min((d,float(np.linalg.norm(donor_uv[i]-target.uvs[0][j])),i) for _,i,d in matches)
            score=(distance,int(donors[index]))
            if j not in assigned or score<assigned[j]:assigned[j]=score
    return {j:v for j,(_,v) in assigned.items() if repainted[v]}


def assemble(obj,target,slots,keep,materials,transfers):
    old=obj.data;lod=target.lods[0];native=np.flatnonzero(slots>=0);edited=np.flatnonzero(keep)
    loop_ids=data(old.loops,'vertex_index');starts=data(old.polygons,'loop_start');counts=data(old.polygons,'loop_total')
    corner=np.flatnonzero(np.repeat(keep,counts));vsrc,inv=np.unique(loop_ids[corner],return_inverse=True)
    vdst,nidx=np.unique(lod.indices[native].reshape(-1),return_inverse=True)
    verts=np.vstack((lod.vertices[vdst],data(old.vertices,'co',3,np.float32)[vsrc]))
    faces=nidx.reshape(-1,3).tolist();idx=inv.ravel()+len(vdst);offset=0
    for i in edited:faces.append(idx[offset:offset+counts[i]].tolist());offset+=counts[i]
    require(len(faces)>0 and len(verts)>0,'目标网格为空')
    new=bpy.data.meshes.new('SP_StateSnapshot');new.from_pydata(verts.tolist(),[],faces);new.update()
    require(not new.validate(verbose=False,clean_customdata=False),'合并后几何异常')
    names=[vg.name for vg in obj.vertex_groups]
    shapes=[]
    if old.shape_keys:
        origin=data(old.shape_keys.reference_key.data,'co',3,np.float32)
        for key in old.shape_keys.key_blocks:
            if key==old.shape_keys.reference_key:continue
            deltas=data(key.data,'co',3,np.float32)-origin
            changed=np.flatnonzero(np.max(np.abs(deltas),axis=1)>1e-7)
            require(np.isin(changed,vsrc).all(),'变体缺少形态顶点 '+key.name)
            shapes.append((key.name,deltas[vsrc]))
    obj.data=new
    if shapes:
        obj.shape_key_add(name='Basis',from_mix=False)
        for name,delta in shapes:
            block=obj.shape_key_add(name=name,from_mix=False)
            shaped=verts.astype(np.float32,copy=True)
            shaped[len(vdst):]+=delta
            block.data.foreach_set('co',shaped.ravel())
            block.value=0.
    cv=lod.indices[native].ravel();new.polygons.foreach_set('use_smooth',np.r_[np.ones(len(native),bool),data(old.polygons,'use_smooth',1,bool)[edited]])
    for layer,uv in zip(old.uv_layers,lod.uvs):
        out=new.uv_layers.new(name=layer.name,do_init=False)
        out.data.foreach_set('uv',np.vstack((uv[cv],data(layer.data,'uv',2,np.float32)[corner])).astype(np.float32).ravel())
    color=old.color_attributes[0];out=new.color_attributes.new(name=color.name,type='BYTE_COLOR',domain='CORNER')
    out.data.foreach_set('color_srgb',np.vstack((lod.colors[0].data[cv],data(color.data,'color_srgb',4,np.float32)[corner])).astype(np.float32).ravel())
    require(len(lod.normals)==len(lod.vertices),'变体缺少原始法线')
    new.normals_split_custom_set(np.vstack((lod.normals[cv],data(old.corner_normals,'vector',3,np.float32)[corner])).tolist())
    # Store influences by bone name. Group indices are local to the two objects.
    records=defaultdict(list);remap=np.full(len(lod.vertices),-1,np.int32);remap[vdst]=np.arange(len(vdst))
    for bi,vi,w in lod.weights:
        if remap[vi]>=0 and vi not in transfers and w>0:records[target.skeleton.bones[bi].name,w].append(int(remap[vi]))
    projected={int(remap[j]):v for j,v in transfers.items()}
    native_indices=set(range(len(vdst)))-projected.keys()
    projected.update(enumerate(vsrc,len(vdst)))
    for j,v in projected.items():
        for g in old.vertices[int(v)].groups:
            if g.weight>0:records[names[g.group],g.weight].append(j)
    for (name,w),group in records.items():
        vg=obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name);vg.add(group,w,'REPLACE')
    new.update()  # The FBX snapshot validates actual bone groups after assembly.
    return np.r_[slots[native],materials[edited]].astype(np.int32),native_indices


def build_variant(obj,plan,materials):
    spec=plan['variant'];target=read_source(plan,plan['character_path'],plan['source_sha256'])
    source=read_source(plan,spec['source'],spec['source_sha256']);info=dict(mode=spec['mode'],source=spec['source'])
    require(spec['mode']=='AUTO','只有自动映射模式需要匹配变体部件')
    slots,keep,transfers,details=select_parts(obj,source,target,materials)
    info.update(**details,native_faces=int((slots>=0).sum()),edited_faces=int(keep.sum()))
    materials,native_indices=assemble(obj,target,slots,keep,materials,transfers)
    rig=obj.find_armature();bpy.context.view_layer.objects.active=rig
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        for b in target.skeleton.bones:
            bone=rig.data.edit_bones[b.name];q=Quaternion((b.rotation[3],*b.rotation[:3]));q.normalize()
            mat=Matrix.Translation(b.position)@q.to_matrix().to_4x4()
            bone.matrix=bone.parent.matrix@mat if bone.parent else mat
    finally:bpy.ops.object.mode_set(mode='OBJECT')
    bpy.context.view_layer.objects.active=obj;bpy.context.view_layer.update()
    sizes=data(obj.data.polygons,'loop_total')-2
    info['triangles']=np.bincount(materials,weights=sizes,minlength=len(plan['slots'])).astype(int).tolist()
    require(len(info['triangles'])==len(plan['slots']),'合并后槽位越界')
    print('SP_MAPPING',info,flush=True)
    return materials,info,native_indices
