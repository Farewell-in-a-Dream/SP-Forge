# SPDX-License-Identifier: GPL-3.0-or-later
"""Bridge for exported UEFormat files. Does not access game installations."""
import hashlib
import importlib
import io
import json
import math
from pathlib import Path
import struct
import uuid
from collections import Counter

import bpy
from mathutils import Matrix, Quaternion
import numpy as np

from .sidecar import long_package, read_sidecar


def check(ok, message):
    if not ok:
        raise ValueError(message)


def load_reader():
    candidates = ["bl_ext.user_default.io_scene_ueformat", "io_scene_ueformat"]
    candidates.extend("bl_ext." + repo.module + ".io_scene_ueformat"
                      for repo in bpy.context.preferences.extensions.repos if repo.enabled)
    errors = []
    for module in dict.fromkeys(candidates):
        try:
            logic = importlib.import_module(module + ".importer.logic")
            return logic
        except (ModuleNotFoundError, ImportError, AttributeError) as exc:
            errors.append(str(exc))
    raise RuntimeError("请先安装 UE Format 扩展（io_scene_ueformat）。" + errors[0])


def read_model(path, scale):
    # Validate the header before invoking the user's UEFormat reader. Only
    # UEMODEL is accepted. Never run an animation/pose import by extension.
    check(path.suffix.lower() == ".uemodel" and path.is_file(), "仅支持现有的 .uemodel 文件")
    check(16 <= path.stat().st_size <= 512*1024**2, "文件过小或超过 512 MiB")
    raw = path.read_bytes()
    head = io.BytesIO(raw)
    def integer():
        return struct.unpack("<i", head.read(4))[0]
    def string():
        n = integer()
        check(0 < n <= 4096, "文件头中的名称长度异常")
        return head.read(n).rstrip(b"\0").decode("utf-8")
    check(head.read(8) == b"UEFORMAT" and string() == "UEMODEL", "文件内容不是 UEFormat 模型")
    version = head.read(1)[0]
    name = string()
    check(bool(name), "缺少对象名")
    if version==10:
        from .v10 import read_v10
        name,model=read_v10(raw,scale)
        return name,version,model,hashlib.sha256(raw).hexdigest()
    if head.read(1) == b"\x01":
        check(string() in ("ZSTD", "GZIP"), "不支持的压缩格式")
        size = integer()
        check(0 < size <= 768*1024**2, "解压后的模型大小异常")
    logic = load_reader()
    check(version <= int(logic.EUEFormatVersion.LatestVersion),
          f"当前 UE Format 扩展不支持文件版本 {version}，请更新扩展")

    class Decoder(logic.UEFormatImport):
        def import_uemodel_data(self, ar, object_name):
            if ar.file_version >= logic.EUEFormatVersion.LevelOfDetailFormatRestructure:
                return logic.UEModel.from_archive(ar)
            return logic.UEModel.from_archive_legacy(ar)
    model = Decoder(logic.UEModelOptions(scale_factor=scale)).import_data(raw)
    return name, version, model, hashlib.sha256(raw).hexdigest()


def package(s):
    s = (s or "").strip()
    if "'" in s:
        s = s.split("'", 1)[1].rstrip("'")
    return s.split(".", 1)[0] if s.startswith("/") else ""


def apply_known_profile(meta,model,digest,lod,lod_index):
    # Only the two validated v10 exports. Never infer slot order by looking
    # at an MI name alone, and never override an explicit mesh JSON.
    valid={
        'e7dcb4d4f88834a4b394f22a73c538e659cbc1be9963c6321d1aeaf728470d8e',
        '4fcf51e857f3cf85eecf62c9fd00f6eab4c72e75c586fd94648cb107fdda7963'
    }
    obj_path=getattr(model,'object_path','')
    if not meta.get('package') and '/Content/' in obj_path:
        meta['package']='/Game/'+obj_path.split('/Content/',1)[1].split('.')[0]
    if digest not in valid or lod_index!=0 or len(lod.materials)!=9:
        return False
    meta['profile']='Munin · 1.0.0.25'
    if meta.get("source"):
        return False
    order=['Body01_A01','Body01_A02','Body01_B01','Body01_B02','Body01_C01_NoTex',
           'Body01_C02_NoTex','Equip01_A','Skin01_A01','Skin01_A02']
    meta['slots']=[dict(name=n,imported_name='',material_path=package(m.material_path),
                        material_name=m.material_name) for n,m in zip(order,lod.materials)]
    meta['warnings']=[s for s in meta['warnings'] if not s.startswith('没有找到同名属性')]
    return True


def matches(record, mat):
    path = package(mat.material_path)
    expected = package(record["material_path"])
    if path and expected:
        return path.casefold() == expected.casefold()
    alternatives = (record["name"], record["imported_name"], record["material_name"],
                    expected.rsplit("/",1)[-1])
    return bool(mat.material_name and mat.material_name.casefold() in
                {s.casefold() for s in alternatives if s})


def sidecar_slot_map(mats, refs, sections):
    names = [ref['name'].casefold() for ref in refs]
    paths = [long_package(ref['material_path']).casefold() for ref in refs]
    check(names and all(names) and len(names) == len(set(names)),
          'SkeletalMesh 属性 JSON 的原槽名缺失或重复')
    check(mats and all(paths), 'SkeletalMesh 属性 JSON 缺少完整的材质包路径或源网格分段')
    exported = [long_package(mat.material_path).casefold() for mat in mats]
    if sections is None:
        slots_by_path = {}
        for index, path in enumerate(paths):
            slots_by_path.setdefault(path, []).append(index)
        matches = [slots_by_path.get(path, []) for path in exported]
        check(all(len(indices) == 1 for indices in matches),
              'SkeletalMesh 属性 JSON 缺少能唯一确认原槽的分段或材质包路径')
        return [indices[0] for indices in matches], '属性引用匹配'

    by_range = {}
    for start, count, index in sections:
        check(type(start) is int and start >= 0 and start % 3 == 0 and
              type(count) is int and count >= 0 and type(index) is int and 0 <= index < len(refs),
              'SkeletalMesh 属性 JSON 的 LOD 分段位置、三角面数或材质索引无效')
        key = (start, count)
        check(key not in by_range, 'SkeletalMesh 属性 JSON 的 LOD 分段范围重复')
        by_range[key] = index

    check({(m.first_index, m.num_faces) for m in mats} == set(by_range),
          'SkeletalMesh 属性 JSON 的 LOD 分段与源网格不一致，请检查分段范围和数量')
    mapping = []
    for mat, path in zip(mats, exported):
        index = by_range.get((mat.first_index, mat.num_faces))
        check(index is not None and (not path or path == paths[index]),
              'SkeletalMesh 属性 JSON 的 LOD 分段与源网格的范围或材质包路径不一致')
        mapping.append(index)
    return mapping, '属性分段匹配'


def map_slots(lod, metadata, warnings, *, strict=False):
    """Map sections to original slots only if the sidecar supplies enough evidence."""
    mats, refs = lod.materials, metadata["slots"]
    count = len(lod.indices)
    face_slot = np.full(count, -1, dtype=np.int32)
    result = []
    def add(ref, mat=None):
        source_name = (mat.material_name if mat else "") or ""
        src_path = (mat.material_path if mat else "") or ""
        index = len(result)
        name = ref.get("name") or ref.get("imported_name") or source_name or f"Section_{index:02d}"
        mp = ref.get("material_path") or package(src_path)
        result.append(dict(id=uuid.uuid4().hex, index=index, name=name,
                           material_path=mp, exported_name=source_name,
                           imported_name=ref.get("imported_name",""),
                           material_name=ref.get("material_name") or source_name,
                           source_path=src_path, sections=[]))
    mapping = []
    certainty = "仅导出段"
    if metadata.get('source'):
        try:
            mapping, certainty = sidecar_slot_map(mats, refs, metadata.get('lod_sections'))
        except ValueError as exc:
            if strict:
                raise
            warnings.append(str(exc) + '，已保留导出段。')
    elif mats and refs:
        choices = [[j for j,r in enumerate(refs) if matches(r,m)] for m in mats]
        if all(len(c)==1 for c in choices):
            mapping = [c[0] for c in choices]
            certainty = "属性引用匹配"
        elif len(mats)==len(refs) and all(i in c for i,c in enumerate(choices)):
            mapping = list(range(len(refs)))
            certainty = "同实例按顺序对照"
            warnings.append("存在重复材质引用，按属性槽顺序对照，请核对分段顺序。")
        else:
            warnings.append("属性槽和导出段不能唯一对应，按导出段独立保留，不猜测原槽号。")
    if mapping:
        for ref in refs:
            add(ref)
    else:
        for mat in mats:
            add({},mat)
        mapping = list(range(len(mats)))
    for i, mat in enumerate(mats):
        check(mat.first_index >= 0 and mat.first_index%3==0 and mat.num_faces>=0, "材质分段索引无效")
        a = mat.first_index//3
        b = a+mat.num_faces
        check(b<=count and (face_slot[a:b]==-1).all(), "材质分段越界或重叠")
        j=mapping[i]
        face_slot[a:b]=j
        part=result[j]
        part["sections"].append([i,a,mat.num_faces])
        if not part["exported_name"]:
            part["exported_name"]=mat.material_name
            part["source_path"]=mat.material_path
            if not part["material_path"]:
                part["material_path"]=package(mat.material_path)
    if (face_slot<0).any():
        check(not strict, '源网格有未绑定的面，无法安全补写原槽')
        warnings.append("部分面没有材质分段信息，已单列为未绑定面。")
        face_slot[face_slot<0]=len(result)
        add({"name":"Unassigned"})
    return result, face_slot, certainty


def validate(lod, sk):
    n=len(lod.vertices)
    check(n>0 and len(lod.indices)>0, "当前 LOD 不含可编辑的三角网格")
    check(lod.vertices.shape==(n,3) and np.isfinite(lod.vertices).all(), "顶点坐标无效")
    check(lod.indices.shape[1]==3 and lod.indices.min()>=0 and lod.indices.max()<n, "三角形顶点索引越界")
    check(not (np.diff(np.sort(lod.indices,axis=1),axis=1)==0).any(), "存在重复顶点的三角形，已停止以防材质错位")
    check(not len(lod.normals) or (lod.normals.shape==(n,3) and np.isfinite(lod.normals).all()), "法线数量或数值异常")
    for uv in lod.uvs:
        check(uv.shape==(n,2) and np.isfinite(uv).all(), "UV 数量或数值异常")
    for color in lod.colors:
        check(color.data.shape==(n,4) and np.isfinite(color.data).all(), "顶点色数量或数值异常")
    bones=sk.bones if sk else []
    names=set()
    for i,b in enumerate(bones):
        check(b.name and b.name not in names and -1<=b.parent_index<i,
              "重名骨骼或不支持的骨骼层级")
        check(len(b.name.encode("utf8"))<=63, "骨骼名过长，无法原样导入")
        check(np.isfinite(b.position).all() and np.isfinite(b.rotation).all(), "骨骼变换无效")
        names.add(b.name)
    for w in lod.weights:
        check(0<=w.bone_index<len(bones) and 0<=w.vertex_index<n and 0<=w.weight<=1, "权重或骨骼索引无效")
    for morph in lod.morphs:
        for d in morph.deltas:
            check(0<=d.vertex_index<n and np.isfinite(d.position).all(), "形态键数据无效")


def rig_key(sk):
    digest=hashlib.sha256()
    for b in sk.bones:
        digest.update(b.name.encode("utf8")+b"\0"+struct.pack("<i7d",b.parent_index,*b.position,*b.rotation))
        digest.update(struct.pack("<3d",*getattr(b,"scale",(1.,1.,1.))))
    return digest.hexdigest()


def create_rig(ctx, col, name, sk, scale, signature):
    rigdata=bpy.data.armatures.new(name+"_Armature")
    rig=bpy.data.objects.new(name+"_Armature",rigdata)
    col.objects.link(rig)
    rig["sp_rest_hash"]=signature
    rigdata.display_type='STICK'
    rig.show_in_front=False
    rig.select_set(True)
    ctx.view_layer.objects.active=rig
    bpy.ops.object.mode_set(mode='EDIT')
    made=[]
    try:
        for b in sk.bones:
            q=Quaternion((b.rotation[3],*b.rotation[:3]))
            check(q.magnitude>1e-7,"骨骼旋转四元数异常")
            q.normalize()
            e=rigdata.edit_bones.new(b.name)
            e.head=(0,0,0)
            e.tail=(0,4*scale,0)
            e.use_connect=False
            transform=Matrix.Translation(b.position) @ q.to_matrix().to_4x4()
            if b.parent_index>=0:
                e.parent=made[b.parent_index]
                transform=e.parent.matrix @ transform
            e.matrix=transform
            e["sp_local_xyz"]=list(map(float,b.position))
            e["sp_local_xyzw"]=list(map(float,b.rotation))
            e["sp_rest_scale"]=list(map(float,getattr(b,'scale',(1.,1.,1.))))
            made.append(e)
    finally:
        bpy.ops.object.mode_set(mode='OBJECT')
    check(len(rigdata.bones)==len(sk.bones),"创建骨架时丢失骨骼")
    rig.select_set(False)
    return rig


def make_object(ctx, col, rigs, path, lod_index=0, scale=0.01, merge=True, morphs=True, textures=True):
    name, version, model, digest = read_model(path, scale)
    check(0<=lod_index<len(model.lods),f"{path.name} 没有指定的 LOD，源文件共 {len(model.lods)} 档")
    sk=model.skeleton
    lod=model.lods[lod_index]
    validate(lod,sk)
    from .delivery import resolve_source
    layout=resolve_source(path)
    meta=read_sidecar(path,lod_index,layout['package'])
    meta['layout']=layout
    has_profile=apply_known_profile(meta,model,digest,lod,lod_index)
    warnings=list(meta["warnings"])
    skeleton_path=long_package(getattr(getattr(sk,'metadata',None),'skeleton_path',''))
    if skeleton_path and meta['skeleton'] and skeleton_path.casefold()!=meta['skeleton'].casefold():
        warnings.append('SkeletalMesh 属性 JSON 的骨架与源网格不一致，已保留导出段。')
        slots,face_slot,confidence=map_slots(lod,{'slots':[]},warnings)
        meta['skeleton']=skeleton_path
    else:
        slots,face_slot,confidence=map_slots(lod,meta,warnings)
    meta.pop('lod_sections',None)
    if has_profile:
        confidence="按已核对的源文件匹配"
        warnings=[w for w in warnings if not w.startswith("存在重复材质引用")]
    rig=None
    if sk and sk.bones:
        scales=np.asarray([getattr(b,"scale",(1.,1.,1.)) for b in sk.bones])
        check(np.isfinite(scales).all(),"骨骼缩放值不正确")
        if not np.allclose(scales,1.,atol=1e-5):
            warnings.append("存在非单位骨骼缩放，原值已备份为骨骼属性，请核对姿势。")
        sig=rig_key(sk)
        if merge:
            rig=rigs.get(sig)
        if rig is None:
            rig=create_rig(ctx,col,name,sk,scale,sig)
            rigs[sig]=rig
    mesh=bpy.data.meshes.new(name+"_"+lod.name)
    obj=bpy.data.objects.new(name,mesh)
    col.objects.link(obj)
    mesh.from_pydata(lod.vertices.tolist(),[],lod.indices.tolist())
    mesh.update()
    check(len(mesh.polygons)==len(lod.indices) and len(mesh.vertices)==len(lod.vertices),"网格数据数量发生变化")
    check(not mesh.validate(verbose=False,clean_customdata=False),"发现非法几何，已停止导入以避免槽位错位")
    vi=np.empty(len(mesh.loops),dtype=np.int32)
    mesh.loops.foreach_get('vertex_index',vi)
    check(np.array_equal(vi,lod.indices.reshape(-1)), "面序变化，未保存不可靠的分段映射")
    # IDs start at 1. New Blender elements with no provenance use 0.
    for key,domain,n in [('sp_source_face','FACE',len(mesh.polygons)),('sp_source_vertex','POINT',len(mesh.vertices))]:
        layer=mesh.attributes.new(key,'INT',domain)
        layer.data.foreach_set('value',np.arange(1,n+1,dtype=np.int32))
    if len(lod.normals):
        mesh.polygons.foreach_set('use_smooth',np.ones(len(mesh.polygons),dtype=bool))
        mesh.normals_split_custom_set_from_vertices(lod.normals.tolist())
    if version==10 and len(lod.tangents):
        check(lod.tangents.shape==lod.vertices.shape and np.isfinite(lod.tangents).all(),"切线数据异常")
        tangent=mesh.attributes.new("sp_tangent","FLOAT_VECTOR","POINT")
        tangent.data.foreach_set("vector",np.ascontiguousarray(lod.tangents,dtype=np.float32).ravel())
    if version==10 and len(lod.signs):
        signs=mesh.attributes.new("sp_source_binormal_sign","FLOAT","POINT")
        signs.data.foreach_set("value",np.ascontiguousarray(lod.signs,dtype=np.float32))
    for i,uv in enumerate(lod.uvs):
        uv_name=(lod.uv_names[i] if version==10 else "") or "UV"+str(i)
        layer=mesh.uv_layers.new(name=uv_name,do_init=False)
        check(layer is not None,"UV 层超过 Blender 限制")
        layer.data.foreach_set('uv',np.ascontiguousarray(uv[vi],dtype=np.float32).ravel())
    for i,src in enumerate(lod.colors):
        layer=mesh.color_attributes.new(name=src.name or f"Color_{i}",type="BYTE_COLOR",domain="CORNER")
        # Storing via 'color' would gamma-convert RGB data used as a shader mask.
        raw=np.ascontiguousarray(src.data[vi],dtype=np.float32).ravel()
        layer.data.foreach_set('color_srgb',raw)
        verify=np.empty_like(raw)
        layer.data.foreach_get('color_srgb',verify)
        check(np.array_equal(np.rint(verify*255),np.rint(raw*255)),"顶点色未能无损保留")
    for info in slots:
        mat=bpy.data.materials.new(info["name"])
        mat["sp_uid"]=info["id"]
        mat["sp_slot_name"]=info["name"]
        mat["sp_original_index"]=info["index"]
        mat["sp_material_path"]=info["material_path"]
        mesh.materials.append(mat)
    mesh.polygons.foreach_set("material_index",face_slot)
    if textures:
        from .preview import apply_preview
        preview=apply_preview(obj,path)
        meta["textures"]=preview
        warnings.extend(preview.get('warnings',[]))
    if rig:
        obj.parent=rig
        obj.modifiers.new("UE Armature",'ARMATURE').object=rig
        groups={}
        by_value={}
        for w in lod.weights:
            bi=w.bone_index
            if bi not in groups:
                groups[bi]=obj.vertex_groups.new(name=sk.bones[bi].name)
            by_value.setdefault((bi,w.weight),[]).append(w.vertex_index)
        for (bi,value),indices in by_value.items():
            groups[bi].add(indices,value,'ADD')
    if morphs and lod.morphs:
        obj.shape_key_add(name="Basis",from_mix=False)
        for src in lod.morphs:
            key=obj.shape_key_add(name=src.name,from_mix=False)
            xyz=np.array(lod.vertices,dtype=np.float32,copy=True)
            for d in src.deltas:
                xyz[d.vertex_index]+=d.position
            key.data.foreach_set("co",xyz.ravel())
            key.value=0
    mesh.update()
    meta.update({"name":name,"file":str(path),"sha256":digest,"ueformat":version,"slot_basis":confidence,
                 "object_path":getattr(model,"object_path",""),"sockets":getattr(sk,"socket_count",0),
                 "virtual_bones":getattr(sk,"virtual_bone_count",0),
                 "skeleton":meta["skeleton"] or skeleton_path, "slot_source":meta.get("slots",[]),
                 "slots":slots,"scale":scale,"lod_index":lod_index,"lod_name":lod.name,
                 "lod_count":len(model.lods),"vertex_count":len(lod.vertices),"triangles":len(lod.indices),
                 "uv_count":len(lod.uvs),"color_count":len(lod.colors),"warnings":warnings,
                 "bone_count":len(sk.bones) if sk else 0,
                 "morph_count":len(lod.morphs) if morphs else 0})
    obj["sp_origin"]=json.dumps(meta,ensure_ascii=False,separators=(",",":"))
    obj["sp_id"]=uuid.uuid4().hex
    from .delivery import bind
    from .graph import sync
    bind(obj);sync(obj)
    return obj


def audit(obj):
    meta=json.loads(obj["sp_origin"])
    mesh=obj.data
    report=[]
    counts=Counter(face.material_index for face in mesh.polygons)
    for i,slot in enumerate(meta["slots"]):
        mat=mesh.materials[i] if i<len(mesh.materials) else None
        if not mat or mat.get("sp_uid")!=slot["id"]:
            report.append(f"槽 {i} {slot['name']} 缺失或次序改变")
        elif mat.get("sp_material_path","")!=slot["material_path"] or mat.get('sp_slot_name')!=slot['name']:
            report.append(f"槽 {i} 原始绑定已变更")
        if not counts[i]:
            report.append(f"槽 {i} 没有面")
    if len(mesh.uv_layers)!=meta["uv_count"]:
        report.append("UV 图层数与导入时不一致")
    if len(mesh.color_attributes)!=meta["color_count"]:
        layers = ', '.join(attr.name for attr in mesh.color_attributes) or '无'
        report.append(f"{obj.name} 顶点色层数与导入时不一致（当前 {len(mesh.color_attributes)} 层: {layers}，导入时 {meta['color_count']} 层）")
    if meta['bone_count']:
        rig=obj.find_armature()
        if not rig or len(rig.data.bones)<meta['bone_count']:
            report.append("骨骼数量或绑定异常")
        else:
            from .skin_weights import plan_weights
            try:
                from .physics import describe
                describe(obj,meta)
                plan_weights(obj)
            except ValueError as exc:
                report.append(str(exc))
    return report


def import_files(ctx, paths, **options):
    check(ctx.mode=='OBJECT',"请先切回物体模式")
    check(bool(paths),"请至少选一个 .uemodel")
    old_active=ctx.view_layer.objects.active
    selected=list(ctx.selected_objects)
    for obj in selected:
        obj.select_set(False)
    stores=(bpy.data.node_groups,bpy.data.objects,bpy.data.meshes,bpy.data.armatures,bpy.data.materials,bpy.data.collections,bpy.data.images)
    previous=[{item.as_pointer() for item in store} for store in stores]
    try:
        col=bpy.data.collections.new("SP · "+Path(paths[0]).stem)
        ctx.scene.collection.children.link(col)
        rigs={}
        items=[]
        for path in paths:
            items.append(make_object(ctx,col,rigs,Path(path),**options))
        ctx.view_layer.update()
        for o in items:
            o.select_set(False)
        items[0].select_set(True)
        ctx.view_layer.objects.active=items[0]
        return items
    except Exception:
        # A partial batch can already have added sections to an existing board.
        # Roll back just those new sections, leaving all previously edited links.
        prior=previous[1];ids={o.get('sp_id') for o in bpy.data.objects if o.as_pointer() not in prior and o.get('sp_id')}
        for tree in bpy.data.node_groups:
            if tree.as_pointer() in previous[0] and tree.get('board_v1'):
                for n in list(tree.nodes):
                    if n.get('scope') in ids:tree.nodes.remove(n)
        if ctx.mode!='OBJECT' and bpy.ops.object.mode_set.poll():
            bpy.ops.object.mode_set(mode='OBJECT')
        for store,old in zip(stores,previous):
            for item in list(store):
                if item.as_pointer() not in old:
                    store.remove(item,do_unlink=True)
        for obj in selected:
            obj.select_set(True)
        ctx.view_layer.objects.active=old_active
        raise
