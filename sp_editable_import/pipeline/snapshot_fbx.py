# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in a separate clean Blender process with an isolated snapshot."""
from contextlib import contextmanager
from pathlib import Path
import bpy,json,sys
from mathutils import Matrix
import numpy as np


@contextmanager
def _neutralize_rig_pose(rig):
    """Temporarily neutralize preview pose, action, and NLA on *rig* during FBX export."""
    saved_pose_position = rig.data.pose_position
    anim = rig.animation_data
    saved_action = anim.action if anim is not None else None
    saved_slot = getattr(anim, 'action_slot', None) if anim is not None else None
    saved_use_nla = anim.use_nla if anim is not None else None
    saved_basis = {pb.name: pb.matrix_basis.copy() for pb in rig.pose.bones} if rig.pose else {}
    identity = Matrix.Identity(4)
    try:
        rig.data.pose_position = 'REST'
        if anim is not None:
            anim.action = None
            anim.use_nla = False
        if rig.pose is not None:
            for pb in rig.pose.bones:
                pb.matrix_basis = identity
        bpy.context.view_layer.update()
        yield
    finally:
        if anim is not None:
            anim.action = saved_action
            if saved_slot is not None and hasattr(anim, 'action_slot'):
                try:
                    anim.action_slot = saved_slot
                except (AttributeError, RuntimeError, TypeError):
                    pass
            if saved_use_nla is not None:
                anim.use_nla = saved_use_nla
        if rig.pose is not None:
            for name, mat in saved_basis.items():
                pb = rig.pose.bones.get(name)
                if pb is not None:
                    pb.matrix_basis = mat
        rig.data.pose_position = saved_pose_position
        bpy.context.view_layer.update()

def bake_snapshot_mix(obj):
    """Bake the user's mix, not the editor's pinned key. Only called on the isolated copy."""
    keys=obj.data.shape_keys
    if not keys:
        return
    obj.show_only_shape_key=False
    # This is the view-only slider exposed by states.draw_state on profiled meshes.
    # Identically named keys on ordinary models and user-authored correctives survive.
    if keys.use_relative and json.loads(obj.get('sp_origin','{}')).get('profile'):
        from states import TESTKEY
        preview=keys.key_blocks.get(TESTKEY)
        if preview is not None and preview!=keys.reference_key:
            preview.mute=True
    mix=obj.shape_key_add(name='SP_Bake',from_mix=True)
    co=np.empty(len(obj.data.vertices)*3,dtype=np.float32)
    mix.data.foreach_get('co',co)
    obj.shape_key_clear()
    obj.data.vertices.foreach_set('co',co)


def export():
    snap,out=map(Path,sys.argv[sys.argv.index('--')+1:])
    plan=json.loads((out/"plan.json").read_text(encoding='utf8'))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    with bpy.data.libraries.load(str(snap),link=False) as (_,dst):
        dst.objects=[plan["mesh_object"]]
    obj=dst.objects[0]
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from skin_weights import apply_snapshot_weights,verify_snapshot_weights,check_armature
    rig=check_armature(obj)
    for o in (rig,obj):
        bpy.context.scene.collection.objects.link(o)
        o.hide_viewport=False
        o.hide_set(False)
        o.select_set(True)
    bpy.context.view_layer.objects.active=obj
    bpy.context.view_layer.update()
    for o in (obj,rig):
        if any(abs(v-t)>1e-5 for row,ideal in zip(o.matrix_world,Matrix.Identity(4)) for v,t in zip(row,ideal)):
            raise ValueError('Apply object transforms before build')
    for mod in list(obj.modifiers):
        if mod.type=='NODES' and mod.node_group and mod.node_group.get("sp_preview_for")==obj["sp_id"]:
            obj.modifiers.remove(mod)
    # Repair the source snapshot before shape keys and AUTO comparison. A global
    # weight scale must not make otherwise unchanged State islands look edited.
    check_armature(obj)
    weights_report={'source':apply_snapshot_weights(obj)}
    if 'weight_preview' in plan and weights_report['source']!=plan['weight_preview']:
        raise ValueError('快照与导出检查的权重统计不一致，请重新导出')
    with _neutralize_rig_pose(rig):
        omit=set(plan.get('skip_physics_bones',()))
        if omit:
            # A shared Blender armature can contain independent chains for hair,
            # accessories and body. Drop unused chains only in this export copy.
            bpy.context.view_layer.objects.active=rig
            bpy.ops.object.mode_set(mode='EDIT')
            try:
                for name in omit:
                    bone=rig.data.edit_bones.get(name)
                    if bone:rig.data.edit_bones.remove(bone)
            finally:
                bpy.ops.object.mode_set(mode='OBJECT')
                bpy.context.view_layer.objects.active=obj
            bpy.context.view_layer.update()
        expected_bones=(
            int(plan['variant']['source_bone_count'])
            if plan.get('variant',{}).get('mode')=='RETARGET'
            else int(plan['bone_count'])
        )
        if len(rig.data.bones)!=expected_bones:
            raise ValueError('物理骨快照与导出计划不一致')
        morphs=plan.get('morphs',[])
        if morphs:
            from morphs import prepare_snapshot_morphs
            prepare_snapshot_morphs(obj,morphs)
        else:
            bake_snapshot_mix(obj)
        obj.data.update()
        # Resolve source slot identities before replacing materials; clear() resets face indices.
        mesh=obj.data
        lookup={}
        for i,slot in enumerate(plan['slots']):
            for source in (slot,*slot.get('direct',[])):
                index=source['source_index']
                if index is None:continue
                if index in lookup or not 0 <= index < len(obj.material_slots):
                    raise ValueError('导出槽来源重复或越界 '+slot['slot'])
                lookup[index]=i
        face_indices=np.array([lookup[f.material_index] for f in mesh.polygons],dtype=np.int32)
        if plan.get('variant'):
            if plan['variant'].get('mode')=='RETARGET':
                from variant_retarget import apply_retarget_to_snapshot
                face_indices,report=apply_retarget_to_snapshot(obj,rig,plan,face_indices)
                mesh=obj.data
                # All weights come from the already repaired source snapshot. A
                # second 0.02 cutoff could discard legitimate normalized influences.
                weights_report['mapped']=apply_snapshot_weights(obj,native_indices=set())
            else:
                from map_variant import build_variant
                face_indices,report,native_indices=build_variant(obj,plan,face_indices)
                mesh=obj.data
                weights_report['mapped']=apply_snapshot_weights(obj,native_indices=native_indices)
            (out/'mapped.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            for slot,n in zip(plan['slots'],report['triangles']):
                slot.update(tris=n or 1,placeholder=not n)
        mesh.materials.clear()
        for spec in plan['slots']:
            temp=bpy.data.materials.new(spec['import_name'])
            if temp.name!=spec['import_name']:
                bpy.data.materials[spec['import_name']].name='Source_'+spec['import_name'];temp.name=spec['import_name']
            mesh.materials.append(temp)
        mesh.polygons.foreach_set('material_index',face_indices)
        missing=[i for i,s in enumerate(plan['slots']) if s['placeholder']]
        if missing or any(len(p.vertices)!=3 for p in mesh.polygons):
            import bmesh
            bm=bmesh.new();bm.from_mesh(mesh)
            ngons=[f for f in bm.faces if len(f.verts)>3]
            if ngons:bmesh.ops.triangulate(bm,faces=ngons)
            # Place tiny nondegenerate triangles just inside the torso near a skinned anchor.
            if missing:
                anchor=min((v for v in bm.verts if v.link_faces),key=lambda v:v.co.x**2+v.co.y**2+(v.co.z-1.0)**2)
                uv=bm.loops.layers.uv; weights=bm.verts.layers.deform.active
                if weights is None or not len(anchor[weights]):raise ValueError('No anchor skin data')
                for step,idx in enumerate(missing):
                    x,y,z=anchor.co; x*=.82;y*=.82;z+=step*.00045
                    group=[bm.verts.new(co) for co in [(x,y,z),(x+.00028,y,z),(x,y+.00028,z)]]
                    for v in group:
                        for k,w in anchor[weights].items():v[weights][k]=w
                        for shape in bm.verts.layers.shape.values():v[shape]=v.co
                    f=bm.faces.new(group);f.material_index=idx
                    for layer in uv.values():
                        for loop,tex in zip(f.loops,[(0,0),(.01,0),(0,.01)]):loop[layer].uv=tex
            bm.to_mesh(mesh);bm.free();mesh.update()
        # Includes the final mapped mesh and any new placeholder triangles.
        weights_report['verified_vertices']=verify_snapshot_weights(obj)
        (out/'weights.json').write_text(json.dumps(weights_report,indent=2),encoding='utf8')
        print('SP_WEIGHTS',weights_report,flush=True)
        from collections import Counter
        count=Counter(p.material_index for p in mesh.polygons)
        if [count[i] for i in range(len(plan['slots']))]!=[s['tris'] for s in plan['slots']]:raise ValueError('Slot triangle counts changed')
        for chain in plan.get('physics_chains',()):
            for source,dest in zip(chain.get('source_bones',chain['bones']),chain['bones'],strict=True):
                if source==dest:continue
                group=obj.vertex_groups.get(source)
                rig.data.bones[source].name=dest
                if group is not None and group.name!=dest:group.name=dest
                if not rig.data.bones.get(dest) or (group is not None and group.name!=dest):
                    raise ValueError('无法映射物理骨名 '+source)
        obj.name=plan['object']
        rig.name=rig.data.name='Armature'
        if morphs:
            from morph_bones import apply_morph_bones_to_snapshot
            native_set={n for n,_ in plan['native_bones']} if plan.get('native_bones') else None
            mb=apply_morph_bones_to_snapshot(obj,rig,morphs,native_bones=native_set)
            (out/'morph_bones.json').write_text(json.dumps(mb,ensure_ascii=False,indent=2),encoding='utf8')
            print('SP_MORPH_BONES',mb['stats'],flush=True)
        factor=Matrix.Scale(100.,4)
        obj.data.transform(factor,shape_keys=False)
        rig.data.transform(factor)
        bpy.context.scene.unit_settings.system='METRIC'
        bpy.context.scene.unit_settings.scale_length=.01
        bpy.context.view_layer.update()
        result=bpy.ops.export_scene.fbx(filepath=str(out/'mesh.fbx'),use_selection=True,
            object_types={'MESH','ARMATURE'},use_mesh_modifiers=False,use_triangles=True,
            apply_unit_scale=True,global_scale=1,apply_scale_options='FBX_SCALE_NONE',
            axis_forward='Y',axis_up='Z',use_space_transform=True,bake_space_transform=False,
            mesh_smooth_type='FACE',use_tspace=True,colors_type='SRGB',
            primary_bone_axis='Y',secondary_bone_axis='X',use_armature_deform_only=False,
            add_leaf_bones=False,armature_nodetype='NULL',bake_anim=False,
            use_custom_props=False,embed_textures=False,path_mode='STRIP')
        if result!={'FINISHED'}:
            raise RuntimeError("FBX export failed")

if __name__=='__main__':
    export()
