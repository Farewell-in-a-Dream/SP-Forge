# SPDX-License-Identifier: GPL-3.0-or-later
"""Executed only inside Unreal Editor's isolated Python commandlet."""
import unreal as u
from pathlib import Path
import json, traceback

root=Path(u.Paths.project_dir()).resolve()
plan=json.loads((root/'plan.json').read_text(encoding="utf8"))
assets=u.EditorAssetLibrary
tools=u.AssetToolsHelpers.get_asset_tools()
result={}
def log(s):
    u.log("SP_TEST "+str(s))
def require(test,txt):
    if not test:raise RuntimeError(txt)
def setp(obj,**kwargs):
    for name,v in kwargs.items():
        obj.set_editor_property(name,v)
def get(p):
    return assets.load_asset(p) if assets.does_asset_exist(p) else None
def new(path,typ,factory):
    folder,leaf=path.rsplit('/',1)
    asset=get(path) or tools.create_asset(leaf,folder,typ,factory)
    require(asset is not None,"cannot create "+path)
    return asset
def save(obj):
    require(assets.save_loaded_asset(obj,False),"cannot save "+obj.get_name())
def import_mesh():
    pkg=plan['package']
    morphs=plan.get('morphs') or []
    require(isinstance(morphs,list),'morphs must be a list')
    morph_names=[row.get('name') for row in morphs if isinstance(row,dict)]
    require(len(morph_names)==len(morphs) and len(set(morph_names))==len(morph_names) and
            all(isinstance(name,str) and name.isascii() and name.replace('_','').isalnum() for name in morph_names),
            'invalid or duplicate morph target names')
    bone_driven_morphs=[row for row in morphs if isinstance(row,dict) and row.get('bones')]
    require(len(bone_driven_morphs)==len(morphs),'all runtime morphs must be bone-driven (SP_MB_*)')
    if plan.get('variant',{}).get('mode')=='RETARGET':
        parts=pkg.split('/')
        require(pkg.startswith('/Game/ArtRes/CharRes/') and len(parts)>=7 and parts[4] in ('Hero','Boss','NPC'),'bad retarget package')
    else:
        require(pkg.startswith('/Game/ArtRes/CharRes/Hero/'+plan['character']+'/'),'bad package')
    name=pkg.rsplit('/',1)[-1]
    require(plan['object']==name,'invalid object name')
    mesh=get(pkg)
    if not mesh:
        skel=get(plan['skeleton'])
        ui=u.FbxImportUI()
        setp(ui,automated_import_should_detect_type=False,import_mesh=True,
             mesh_type_to_import=u.FBXImportType.FBXIT_SKELETAL_MESH,import_as_skeletal=True,
             import_animations=False,import_materials=False,import_textures=False,
             create_physics_asset=bool(plan['phys']),skeleton=skel)
        sk=ui.get_editor_property("skeletal_mesh_import_data")
        setp(sk,convert_scene=False,convert_scene_unit=False,
            import_morph_targets=False,import_mesh_lo_ds=False,import_meshes_in_bone_hierarchy=False,
            import_uniform_scale=1.0,transform_vertex_to_absolute=True,
            reorder_material_to_fbx_order=True,update_skeleton_reference_pose=False,
            use_t0_as_ref_pose=False,preserve_smoothing_groups=False,keep_sections_separate=False,
            normal_import_method=u.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS_AND_TANGENTS,
            vertex_color_import_option=u.VertexColorImportOption.REPLACE,
            threshold_position=0.000001,threshold_uv=0.000001,threshold_tangent_normal=0.000001)
        task=u.AssetImportTask()
        setp(task,filename=plan['fbx'],destination_path=pkg.rsplit('/',1)[0],destination_name=name,
             automated=True,save=False,replace_existing=False,options=ui,factory=u.FbxFactory())
        tools.import_asset_tasks([task])
        log("imported "+str(task.get_editor_property("imported_object_paths")))
        mesh=get(pkg)
    require(isinstance(mesh,u.SkeletalMesh),"mesh not found")
    result['path']=mesh.get_path_name()
    skeleton=mesh.get_editor_property('skeleton')
    result['skeleton']=skeleton.get_path_name()
    result['bounds']=str(mesh.get_imported_bounds())
    log(result)
    if result['skeleton'].split('.')[0]!=plan['skeleton']:
        require(assets.rename_asset(result['skeleton'].split('.')[0],plan['skeleton']),'cannot map original skeleton')
        result['skeleton']=skeleton.get_path_name()
    require(result['skeleton'].split('.')[0]==plan['skeleton'],'skeleton path mismatch')
    arr=mesh.get_editor_property('materials')
    result['fbx_names']=[str(s.get_editor_property("imported_material_slot_name")) for s in arr]
    log(result['fbx_names'])
    require(len(arr)==len(plan["slots"]),"unexpected slot count")
    targets=mesh.get_editor_property('morph_targets')
    require(not list(targets),'unexpected native MorphTargets in bone-driven/non-morph plan')
    result['morph_targets']=[]
    matcache={}
    parent=u.load_asset('/Engine/EngineMaterials/DefaultMaterial')
    for i,src in enumerate(plan['slots']):
        require(result['fbx_names'][i]==src['import_name'],"Slot order changed")
        if src['material'] not in matcache:
            mi=new(src['material'],u.MaterialInstanceConstant,u.MaterialInstanceConstantFactoryNew())
            u.MaterialEditingLibrary.set_material_instance_parent(mi,parent)
            save(mi)
            matcache[src['material']]=mi
        el=arr[i]
        setp(el,material_interface=matcache[src['material']],material_slot_name=u.Name(src['slot']))
        arr[i]=el
    setp(mesh,materials=arr,never_stream=True)
    phy=mesh.get_editor_property('physics_asset')
    sh=anim=None
    if plan['phys']:
        require(phy,'physics asset missing')
        if phy.get_path_name().split('.')[0]!=plan['phys']:
            shared=get(plan['phys'])
            if shared:
                require(isinstance(shared,u.PhysicsAsset),'unexpected physics asset type');phy=shared;setp(mesh,physics_asset=phy)
            else:require(assets.rename_asset(phy.get_path_name().split('.')[0],plan['phys']),'physics asset path')
        shadow=plan['shadow']
        sh=get(shadow) or assets.duplicate_asset(plan['phys'],shadow)
        require(sh,'shadow ref')
        setp(mesh,shadow_physics_asset=sh)
    else:
        require(not phy and not mesh.get_editor_property('shadow_physics_asset'),'unexpected auto-created mesh physics')
    if plan['post']:
        factory=u.AnimBlueprintFactory()
        setp(factory,target_skeleton=skeleton,parent_class=u.AnimInstance)
        anim=new(plan['post'],u.AnimBlueprint,factory)
        u.BlueprintEditorLibrary.compile_blueprint(anim)
        setp(mesh,post_process_anim_blueprint=anim.generated_class())
    bound=mesh.get_editor_property('post_process_anim_blueprint')
    result['post']=bound.get_path_name() if bound else ''
    require(result['post'].split('.')[0]==plan['post'],'post-process path mismatch')
    for a in [skeleton,phy,sh,anim,mesh]:
        if a:save(a)
    component=u.SkeletalMeshComponent()
    component.set_skeletal_mesh_asset(mesh)
    names=[str(n) for n in component.get_material_slot_names()]
    result.update({"names":names,"materials":[component.get_material(i).get_path_name() for i in range(len(arr))],
                   "bones":component.get_num_bones(),"root":str(component.get_bone_name(0))})
    log(result)
    expected_bones=plan['bone_count']+int(plan.get('morph_bone_count',0))
    require(result['bones']==expected_bones and result['root']=='root','armature issue')
    if bone_driven_morphs:
        verified_mb=0
        for row in bone_driven_morphs:
            for b in row['bones']:
                bname=u.Name(b['bone'])
                bidx=component.get_bone_index(bname)
                require(bidx>=0,'missing morph bone '+b['bone'])
                require(str(component.get_parent_bone(bname))==b['parent'],'morph bone parent mismatch '+b['bone'])
                verified_mb+=1
        result['morph_bones']=dict(morphs=len(bone_driven_morphs),bones=verified_mb)
    for i,s in enumerate(plan['slots']):
        require(names[i]==s['slot'] and component.get_material_index(u.Name(s['slot']))==i,'name mismatch '+str(i))
        require(component.get_material(i).get_path_name().split('.')[0]==s['material'],'MI mismatch')
    def flags():
        return [component.is_material_section_shown(i,0) for i in range(len(arr))]
    before=flags()
    k=len(arr)-1
    component.show_material_section(k,k,False,0)
    hidden=flags()
    component.show_material_section(k,k,True,0)
    restored=flags()
    result['test']=[before,hidden,restored]
    log("show_material_section "+str(result["test"]))
    require(all(before) and hidden==[True]*k+[False] and all(restored),"visibility mismatch")
def main():
    if not plan.get('texture_only'):
        import_mesh()
    else:
        require(plan['textures'],'empty texture batch')
    result['textures']=[]
    for spec in plan['textures']:
        folder,leaf=spec['package'].rsplit('/',1)
        task=u.AssetImportTask()
        setp(task,filename=spec['snapshot'],destination_path=folder,destination_name=leaf,
             automated=True,save=False,replace_existing=False,factory=u.TextureFactory())
        tools.import_asset_tasks([task]);tex=get(spec['package'])
        require(isinstance(tex,u.Texture2D),'Texture2D import failed '+leaf)
        compression=u.TextureCompressionSettings.TC_NORMALMAP if spec['pixel_format']=='PF_BC5' else u.TextureCompressionSettings.TC_BC7
        resident=spec.get('never_stream',False)
        setp(tex,compression_settings=compression,srgb=spec['srgb'],never_stream=resident,flip_green_channel=False)
        require(tex.get_editor_property('never_stream')==resident,'Unexpected NeverStream setting '+leaf)
        if resident:log('NeverStream ON '+spec['package'])
        require(tex.get_editor_property('srgb')==spec['srgb'] and tex.get_editor_property('compression_settings')==compression,'Texture import settings mismatch '+leaf)
        save(tex);result['textures'].append(dict(path=tex.get_path_name(),compression=str(compression),srgb=spec['srgb'],never_stream=resident))
    # Reserve export paths in the cooked store. The worker replaces each marker
    # and its package-store dependencies with the patched native asset before
    # finalizing the container.
    for path in plan.get('avatar_packages',()):
        require(path.startswith((
                    '/Game/LogicRes/Configs/SPCharacterDataDriven/InstanceCharacterData/',
                    '/Game/LogicRes/Configs/SPCharacterDataDriven/PlotProxy/Character/',
                )) and
                path.rsplit('/',1)[1].startswith('CDA_PawnAvatar_'),'invalid visibility source '+path)
        marker=new(path,u.MaterialInstanceConstant,u.MaterialInstanceConstantFactoryNew())
        u.MaterialEditingLibrary.set_material_instance_parent(marker,u.load_asset('/Engine/EngineMaterials/DefaultMaterial'))
        save(marker)
    for path in plan.get('plot_packages',()):
        require(path.startswith('/Game/LogicRes/DevelopGame/Plot/AvatarMeshAsset') and
                path.rsplit('/',1)[1].startswith('PDA_'),'invalid actor route '+path)
        marker=new(path,u.MaterialInstanceConstant,u.MaterialInstanceConstantFactoryNew())
        u.MaterialEditingLibrary.set_material_instance_parent(marker,u.load_asset('/Engine/EngineMaterials/DefaultMaterial'))
        save(marker)
    _pp_prefixes=(
        '/Game/ArtRes/LevelSequenceRes/CharShow/BP_CharShow/',
        '/Game/ArtRes/Ultimate/',
        '/Game/ArtRes/GaCha/',
        '/Game/ArtRes/LevelSequenceRes/GaCha/',
        '/Game/ArtRes/SeqRes/',
        '/Game/InteractableObjectActor/',
    )
    for path in plan.get('charshow_bp_packages',()):
        require(path.startswith(_pp_prefixes),'invalid charshow bp '+path)
        marker=new(path,u.MaterialInstanceConstant,u.MaterialInstanceConstantFactoryNew())
        u.MaterialEditingLibrary.set_material_instance_parent(marker,u.load_asset('/Engine/EngineMaterials/DefaultMaterial'))
        save(marker)
    _map_prefixes=('/Game/ArtRes/LevelSequenceRes/CharShow/',)+_pp_prefixes
    for path in plan.get('charshow_map_packages',()):
        require(path.startswith(_map_prefixes),'invalid charshow map '+path)
        umap_file=root/'Content'/(path[6:]+'.umap')
        if not umap_file.is_file():
            folder,leaf=path.rsplit('/',1)
            world=get(path) or tools.create_asset(leaf,folder,u.World,u.WorldFactory())
            if world:
                save(world)
            if not umap_file.is_file():
                sub=u.get_editor_subsystem(u.LevelEditorSubsystem)
                require(sub and sub.new_level(path),'cannot create charshow map '+path)
        require(umap_file.is_file(),'charshow umap missing on disk '+path)
    result['pass']=True
try:
    main()
except Exception:
    result['exception']=traceback.format_exc()
    raise
finally:
    (root/'result.json').write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
