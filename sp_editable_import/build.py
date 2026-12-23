# SPDX-License-Identifier: GPL-3.0-or-later
import bpy,os,json,subprocess,re,hashlib,shutil
from pathlib import Path
from datetime import datetime
from .delivery import is_body_plan,extra_textures,job_control_groups,include_colors,require,validate_source,profile,texture_changes,valid_pkg,rig_signature,texture_only_plan,digest
from .graph import compile_slots
from .skin_weights import plan_weights,check_armature
from .pipeline.hair_profile import render_profile,render_slots

HERE=Path(__file__).resolve().parent
JOB=None;LATEST=None

def default_engine():
    candidates=[Path(os.environ.get('PROGRAMFILES', r'C:\Program Files'))/'Epic Games/UE_5.4']
    candidates.extend(Path(folder) for folder in ('E:/UE/UE_5.4','F:/UE_5.4','D:/UE/UE_5.4'))
    for folder in candidates:
        win=folder/'Engine/Binaries/Win64'
        if (win/'UnrealEditor-Cmd.exe').is_file() and (win/'UnrealPak.exe').is_file():
            return str(folder)
    return ''

def default_python():
    local=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')
    for exe in (local/'Python/pythoncore-3.14-64/python.exe',
                local/'Programs/Python/Python314/python.exe',Path('C:/Python314/python.exe'),
                Path(os.environ.get('PROGRAMFILES',r'C:\Program Files'))/'Python314/python.exe'):
        if exe.is_file():return str(exe)
    return ''

def _check_color_attributes(obj, expected):
    layers=list(obj.data.color_attributes)
    names=[a.name for a in layers]
    if len(layers)==expected:
        return
    if expected==0:
        raise ValueError(f"{obj.name} 含 {len(layers)} 层顶点色 {names}，当前模型要求不含顶点色（请删除多余层）")
    if len(layers)>expected:
        extra=[n for n in names if n!='COL0'] if 'COL0' in names else names[expected:]
        if not extra:
            extra=names[expected:]
        hint='、'.join(extra)
        raise ValueError(f"{obj.name} 含 {len(layers)} 层顶点色 {names}，当前模型要求保留 {expected} 层原始顶点色（请删除多余层，例如 {hint}）")
    raise ValueError(f"{obj.name} 含 {len(layers)} 层顶点色 {names}，当前模型要求保留 {expected} 层原始顶点色（请补齐原始顶点色层）")

def prepare(obj,mode):
    rig=check_armature(obj)
    meta=validate_source(obj);layout=meta['layout'];refs=profile(meta);mesh=obj.data
    from .physics import describe
    from .morphs import collect_object_morph_specs
    extra,unused=describe(obj,meta)
    morph_specs,morph_explicit=collect_object_morph_specs(obj)
    chains=extra.get('physics_chains',[])
    count=meta['bone_count']+sum(len(c['bones']) for c in chains)
    require(not meta.get('morph_count') or bool(morph_specs),meta['name']+' 含原生形态键，当前导出会丢失表情，请先在形态键面板配置动态形态或将该网格移出本批次')
    require(len(mesh.uv_layers)==meta['uv_count'] and meta['uv_count']>0,'UV 层数变化')
    _check_color_attributes(obj,meta['color_count'])
    require(meta['color_count']==1,f"{obj.name} 含 {len(mesh.color_attributes)} 层顶点色 {[a.name for a in mesh.color_attributes]}，当前打包配置要求保留 1 层原始顶点色")
    require(len(mesh.polygons)>0,'没有可导出的网格')
    for ob in [obj,rig]:
        require(all(abs(x-(i==j))<1e-5 for i,row in enumerate(ob.matrix_world) for j,x in enumerate(row)),'请先应用物体位置、旋转和缩放')
    weight_preview,_=plan_weights(obj)
    slots,controls,key=compile_slots(obj,meta)
    for s in slots:valid_pkg(s['material'])
    render=render_profile(refs)
    if render:
        render_slots(dict(slots=slots,**refs))
    ns='/Game/SPForge/'+layout['character']+'/M'+hashlib.sha256(meta['package'].encode()).hexdigest()[:12]
    skipped=[];notices=[]
    if refs.get('accessory_profile'):
        notices.append('饰品沿用原骨架及渲染物理引用')
    if render and any(r.get('weighted') for r in (render.get('sampling') or {}).get('regions',())):
        notices.append('按导出网格的三角形面积重建区域采样')
    textures=texture_changes(meta,mode,skipped,controls,notices=notices)
    if unused:notices.append('本部件未刷有效权重，跳过骨链 '+'、'.join(unused))
    for c in chains:
        notices.append(('物理骨 ' if c['enabled'] else '静态骨 ')+c['parent']+' → '+c.get('source_bones',c['bones'])[0]+f"  共 {len(c['bones'])} 段")
        if 'damping_exponent' in c:
            notices.append(f"长链防抖 · {c['bones'][0]} · {len(c['bones'])} 节 · 阻尼 {c['damping']:.3f}")
        if c.get('spheres'):
            n=len(c['spheres'])
            notices.append(f"简化碰撞 · {n} 个球 × {len(c['bones'])} 节 · {n*len(c['bones'])} 对")
    return dict(**layout,**refs,**extra,object=meta['name'],mesh_object=obj.name,source_sha256=meta['sha256'],bone_count=count,uv_count=meta['uv_count'],
                weight_preview=weight_preview,notices=notices,_morph_specs=morph_specs,_morph_explicit=sorted(morph_explicit),
                sidecar_source=meta.get('source',''),sidecar_sha256=meta.get('sidecar_sha256',''),
                slots=slots,original_slots=len(meta['slots']),native_slots=len(meta['slots']),controls=controls,panel_key=key,namespace=ns,textures=textures,skipped=skipped)

def selected(ctx):
    obj=ctx.active_object;require(obj and obj.type=='MESH' and 'sp_origin' in obj,'请选中导入的网格')
    targets=[obj]
    if ctx.scene.sp_batch:targets.extend(x for x in ctx.selected_objects if x!=obj and x.type=='MESH' and 'sp_origin' in x)
    return targets

def missing_hair_colors(ctx):
    # Do not silently add a mesh: the user may intentionally export only Body.
    obj=ctx.active_object
    if not obj or obj.type!='MESH' or 'sp_origin' not in obj:return False
    tree=obj.get('sp_tree')
    if not tree:return False
    selected_scopes={o.get('sp_id') for o in selected(ctx)}
    return any(n.bl_idname=='SPForgeInstance' and n.get('scope') not in selected_scopes
               and n.colors and re.search(r'(?:^|_)Hair[0-9]*$',n.get('mesh',''),re.I)
               for n in tree.nodes)


HAIR_NOTICE='头发已配色但未选入，本次面板不含发色切换'


def _is_retarget(plan):
    return plan.get('variant',{}).get('mode')=='RETARGET'


def _is_auto_morph(plan):
    return plan.get('variant',{}).get('mode')=='AUTO' and bool(plan.get('morphs'))


def _mirror_source_package(plan):
    if _is_retarget(plan):
        return plan.get('variant',{}).get('source_package','')
    if _is_auto_morph(plan):
        parent, sep, name = plan['package'].rpartition('/')
        regular, count = re.subn(r'_State[0-9]+_', '_', name)
        return parent + sep + regular if count == 1 else ''
    return ''


def _validate_control_groups(plans):
    """Validate non-retarget control groups and verify RETARGET/AUTO-morph mirrors match their source."""
    primary=[p for p in plans if not _is_retarget(p) and not _is_auto_morph(p)]
    groups=job_control_groups(primary)
    by_pkg={p['package']:p for p in primary}
    for p in plans:
        if (not _is_retarget(p) and not _is_auto_morph(p)) or (not p['controls'] and not p.get('morphs')):
            continue
        src_pkg=_mirror_source_package(p)
        src=by_pkg.get(src_pkg)
        require(src is not None,'异骨架/同款变体找不到对应的主身体网格计划：'+p['package'])
        require(p['panel_key']==src['panel_key'],'变体面板键与主网格不一致 '+p['object'])
        require(len(p['controls'])==len(src['controls']),'变体控制器数量与主网格不一致 '+p['object'])
        for a,b in zip(p['controls'],src['controls']):
            require(a.get('key')==b.get('key') and a.get('kind')==b.get('kind')
                    and len(a.get('choices',()))==len(b.get('choices',())),
                    '变体镜像控制器与主网格不匹配 '+p['object'])
    return groups


def _build_order(p):
    # The owner must be cooked before any widget or host that depends on it.
    return (_is_retarget(p) or _is_auto_morph(p), bool(re.search(r'_State[0-9]+_',p['object'])),
            not is_body_plan(p), p['package'])


def share_panels(plans):
    """Pool only equivalent controls on compatible variants, without changing any Blender data."""
    groups={}
    for p in plans:
        if not p['controls'] and not p.get('morphs'):continue
        original=p['original_slots']
        layout=tuple((s['slot'] if i<original else '',s['material'],s.get('placeholder',False),
                      s.get('visibility_source_index')) for i,s in enumerate(p['slots']))
        keys=tuple(json.dumps({k:v for k,v in c.items() if k!='node'},sort_keys=True) for c in p['controls'])
        morph_sig=tuple(
            json.dumps({k:v for k,v in m.items() if k not in ('bones','bone_mode','max_error_mm','mean_error_mm')},sort_keys=True)
            for m in p.get('morphs',())
        )
        # AUTO variants run snapshot_fbx independently and encode their own SP_MB_* bones,
        # so they must compile their own ABP_CloakHost (reuse_host=False) while sharing WBP_Cloak.
        own_host_key=p['package'] if _is_auto_morph(p) else ''
        signature=(re.sub(r'_State[0-9]+_', '_',p['package']),p['skeleton'],p['post'],p['bone_count'],len(p['screens']),original,layout,p['panel_key'],keys,morph_sig,own_host_key,json.dumps(p.get('physics_chains',[]),sort_keys=True))
        groups.setdefault(signature,[]).append(p)
    if not groups:return
    # Stable order regardless of active object. Keep primary Hero families ahead of
    # cross-directory Boss/NPC retarget routes so the primary body always owns the
    # shared widget and save data.
    families=sorted(groups.values(),key=lambda g:min(map(_build_order,g)))
    routes=[];panel_key=families[0][0]['panel_key']
    for group in families:
        require(len(group)<=16,'同一面板最多支持 16 个网格')
        ordered=sorted(group,key=_build_order)
        peers=[p['package'] for p in ordered]
        first=ordered[0]
        require(first['panel_key']==panel_key,'同一角色的部件蓝图需使用相同面板键 '+panel_key)
        route_slots=[]
        for x in first['slots']:
            spec=dict(slot=x['slot'],material=x['material'],placeholder=x.get('placeholder',False))
            if 'visibility_source_index' in x:
                spec['visibility_source_index']=x['visibility_source_index']
            route_slots.append(spec)
        route=dict(peers=peers,namespace=first['namespace'],lods=len(first['screens']),
            original_slots=first['original_slots'],native_slots=first.get('native_slots',first['original_slots']),
            slots=route_slots,controls=first['controls'],morphs=first.get('morphs',[]))
        if _is_retarget(first) or _is_auto_morph(first):
            src_pkg=_mirror_source_package(first)
            if src_pkg:
                route['shared_controls_from']=src_pkg
        routes.append(route)
        for i,p in enumerate(group):
            p.update(peer_meshes=peers,namespace=first['namespace'],reuse_host=i>0)
            # Only user-created slots get a common runtime name. Keep their material IDs local.
            for j in range(p['original_slots'],len(p['slots'])):
                p['slots'][j]['slot']=first['slots'][j]['slot']

    _validate_control_groups(plans)
    if len(families)>1:
        owner=min(families[0],key=_build_order)
        name=owner['namespace']
        for p in plans:
            if p['controls'] or p.get('morphs'):
                p.update(routes=routes,widget_namespace=name,reuse_widget=(p is not owner))

def make_job(ctx):
    scene=ctx.scene;targets=selected(ctx);plans=[]
    require(len({o.get('sp_id') for o in targets})==len(targets),'同一网格选中了多个分离件或副本，请先以原网格为活动对象 Ctrl+J 合并分离件，或取消选择重复副本')
    for obj in targets:
        try:plans.append(prepare(obj,scene.sp_textures))
        except ValueError as exc:raise ValueError(obj.name+' · '+str(exc)) from exc
    require(len({p['root'] for p in plans})==1,'一次只能导出同一个角色目录的网格')
    require(len({p['package'].casefold() for p in plans})==len(plans),'同一网格选中了多个分离件或副本，请先以原网格为活动对象 Ctrl+J 合并分离件，或取消选择重复副本')
    from .morphs import compile_job_morphs
    compile_job_morphs(plans,targets)
    if scene.sp_variants!='OFF':
        from .variant_retarget import parse_extra_variant_paths
        from .variants import expand_variants
        extra=parse_extra_variant_paths(scene.sp_extra_variants,abspath_fn=bpy.path.abspath)
        expand_variants(plans,targets,scene.sp_variants,extra_variants=extra,
                        search_cross_directory=scene.sp_search_cross_directory)
    # User selection order can place a State or retarget mesh ahead of its base. Build
    # ordinary meshes first so checks can load them when verifying siblings.
    pairs=sorted(zip(plans,targets),key=lambda pair:_build_order(pair[0]))
    plans=[p for p,o in pairs];targets=[o for p,o in pairs]
    share_panels(plans)
    include_colors(plans)
    from .plot_support import collect_sources
    plot=collect_sources(plans,scene)
    for p,rows in zip(plans,plot['sources_by_plan']):
        p['plot_sources']=rows
        if is_body_plan(p) and getattr(scene,'sp_plot_dir','').strip():
            p['avatar_source_folder']=bpy.path.abspath(scene.sp_plot_dir)
    if plans and plot['notices']:
        plans[0].setdefault('notices',[]).extend(plot['notices'])
    return configure_job(scene,plans,targets)

def background_settings(scene, plans):
    owners=[p for p in plans if p['controls'] or p.get('morphs')]
    if not scene.sp_panel_image or scene.sp_panel_opacity<=0 or not owners:
        return None
    path=Path(bpy.path.abspath(scene.sp_panel_image)).resolve()
    require(path.is_file() and path.suffix.lower() in ('.png','.jpg','.jpeg'),'请选择有效的面板背景 PNG / JPG 或清空路径')
    first=owners[0]
    namespace=first.get('widget_namespace',first['namespace'])
    file_hash=digest(path)
    pkg=valid_pkg(namespace+'/T_SPPanel_'+file_hash[:16])
    for p in owners:
        require(p.get('widget_namespace',p['namespace'])==namespace,'同一批次的面板路径不一致')
        p.update(panel_image=pkg,panel_opacity=scene.sp_panel_opacity)
    return dict(package=pkg,source=str(path),source_hash=file_hash)


def snapshot_background(art,folder):
    # Stage an authored image with an ASCII package name outside the character
    # asset tree. Never reuse or change an image loaded by the artist.
    source=Path(art['source'])
    require(digest(source)==art['source_hash'],'面板背景图片已变化，请重新导出')
    output=folder/'panel_background.png'
    image=bpy.data.images.load(str(source),check_existing=False)
    try:
        w,h=image.size
        require(w>0 and h>0,'无法读取面板背景图片')
        scale=min(1.,2048./max(w,h))
        def aligned(n):return max(4,round(n*scale/4)*4)
        dims=(aligned(w),aligned(h))
        if source.suffix.lower()=='.png' and (w,h)==dims and not image.is_float:
            shutil.copyfile(source,output)
        else:
            if (w,h)!=dims:image.scale(*dims)
            image.file_format='PNG'
            image.save(filepath=str(output),save_copy=True)
        require(output.is_file() and output.stat().st_size>0,'面板背景快照失败')
        require(digest(source)==art['source_hash'],'制作快照期间背景图已变化，请重试')
        art.update(sha256=digest(output),size=list(dims),input_size=[w,h])
    finally:
        bpy.data.images.remove(image)


def configure_job(scene,plans,targets,standalone=None):
    name=scene.sp_build_name.strip() or 'SP_'+(standalone or plans[0])['character']
    require(re.fullmatch('[A-Za-z0-9_]{1,48}',name),'包名请用英文、数字或下划线，最多 48 字符')
    engine=Path(bpy.path.abspath(scene.sp_engine));python=Path(bpy.path.abspath(scene.sp_python))
    require((engine/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe').is_file() and python.is_file(),'请在构建设置核对 UE 5.4 和 Python 3.14 路径')
    require((engine/'Engine/Binaries/Win64/UnrealPak.exe').is_file(),'UE 目录中缺少 UnrealPak.exe')
    from .pipeline.editor_build import check_engine
    check_engine(engine)
    job=dict(plans=plans,engine=str(engine),blender=bpy.app.binary_path,name=name+'_99_P',verify_panel=scene.sp_check,keep_fbx=scene.sp_keep)
    if any(p.get('hair_profile') for p in plans) and any(not p.get('hair_profile') for p in plans):
        mode=scene.sp_hair_package
        if mode=='AUTO':
            mode='SEPARATE' if plans[0]['character'].casefold()=='ashley' else 'ORIGINAL'
        job['hair_mode']=mode
        # A body that owns the widget can discover hair for color changes.
        # Preserve the native Hair01 post-process and independent hair exports.
        drivers=[x for x in plans if (x.get('controls') or x.get('morphs')) and not x.get('reuse_widget')
                 and is_body_plan(x) and not _is_retarget(x)]
        if (mode=='SEPARATE' or plans[0]['character'].casefold()=='ashley') and len(drivers)==1:
            driver=drivers[0]
            for route in driver.get('routes',[]):
                participants=[x for x in plans if x['package'] in route['peers']]
                if not participants or not all(x.get('hair_profile') and not x.get('post')
                      and x.get('reuse_widget') and x.get('widget_namespace')==driver['namespace']
                      and x.get('controls') and not x.get('morphs') and all(c.get('kind')=='texture' for c in x['controls'])
                      and not any(c['enabled'] for c in x.get('physics_chains',())) for x in participants):
                    continue
                route['passive_palette']=True
                for x in participants:
                    x['passive_palette']=True
                    x.setdefault('notices',[]).append('头发换色由身体面板控制，沿用原头发动画设置')
        if scene.sp_hair_package=='AUTO' and mode=='SEPARATE' and all(
                not p.get('hair_profile') or
                (not any(c['enabled'] for c in p.get('physics_chains',())) and not p.get('morphs') and
                 (not p['controls'] or p.get('passive_palette'))) for p in plans):
            job['auto_merge']=True
    if any(p.get('passive_palette') for p in plans):
        job['aux_textures']=sorted(extra_textures(plans))
    art=background_settings(scene,plans)
    if art:job['panel_art']=art
    if standalone:
        job.update(name=name+'_Tex_99_P',texture_only=standalone,verify_panel=False,keep_fbx=False)
    return job,targets,python

def run_build(ctx,root,*,standalone=None):
    global JOB,LATEST
    require(not JOB or JOB.poll() is not None,'上一次构建还在运行中')
    job,targets,python=configure_job(ctx.scene,[],[],standalone) if standalone else make_job(ctx)
    root=root.resolve()
    require(not root.is_relative_to(Path((standalone or job['plans'][0])['root'])),'构建目录请选择角色源目录之外的文件夹')
    require('paks' not in (s.lower() for s in root.parts),'不能直接构建到游戏 Paks 目录')
    folder=root/(job['name']+'_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));folder.mkdir(parents=True,exist_ok=False);LATEST=folder
    if job.get('panel_art'):snapshot_background(job['panel_art'],folder)
    (folder/'build.json').write_text(json.dumps(job,indent=2,ensure_ascii=False),encoding='utf8')
    (folder/'status.txt').write_text('准备快照',encoding='utf8')
    for i,obj in enumerate(targets):
        if job['plans'][i].get('variant',{}).get('mode')=='SAME':continue
        bpy.data.libraries.write(str(folder/f'{i}.blend'),{obj,obj.find_armature()},path_remap='ABSOLUTE',fake_user=True,compress=False)
    with (folder/'worker.log').open('wb') as log:
        JOB=subprocess.Popen([str(python),'-I','-X','utf8','-B',str(HERE/'pipeline/worker.py'),str(folder)],cwd=folder,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    ctx.scene.sp_last=str(folder)
    if not bpy.app.timers.is_registered(redraw):bpy.app.timers.register(redraw,first_interval=.8)
    return JOB,folder

def redraw():
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type in ('VIEW_3D','NODE_EDITOR'):area.tag_redraw()
    return .8 if JOB and JOB.poll() is None else None

class SPBuild(bpy.types.Operator):
    bl_idname='spforge.build';bl_label='一键打包 PAK';bl_description='后台生成 UE 工程、烘焙和校验三件套，默认只处理活动网格'
    @classmethod
    def poll(cls,ctx):return ctx.mode=='OBJECT' and (not JOB or JOB.poll() is not None)
    def execute(self,ctx):
        try:
            path=ctx.scene.sp_output
            root=Path(bpy.path.abspath(path)) if path else (Path(bpy.data.filepath).parent if bpy.data.filepath else Path.home()/'Documents')/'SP_Builds'
            if not path and ctx.active_object and ctx.active_object.get('sp_root') and root.is_relative_to(Path(ctx.active_object['sp_root'])):root=Path.home()/'Documents/SP_Builds'
            missing=missing_hair_colors(ctx)
            _,folder=run_build(ctx,root)
            if missing:self.report({'WARNING'},HAIR_NOTICE+' · 已提交构建')
            else:self.report({'INFO'},'已提交后台构建 '+folder.name)
            return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e)[:240]);return {'CANCELLED'}

class SPTexturePack(bpy.types.Operator):
    bl_idname='spforge.pack_textures';bl_label='仅打包所选 PNG'
    bl_description='在同一个角色的 Textures 文件夹里多选 PNG。保留原路径，禁用纹理流送，不需要导入网格。请勿和覆盖同名贴图的模组叠装'
    directory:bpy.props.StringProperty(subtype='DIR_PATH')
    files:bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement,options={'SKIP_SAVE','HIDDEN'})
    filter_glob:bpy.props.StringProperty(default='*.png',options={'HIDDEN'})
    @classmethod
    def poll(cls,ctx):return not JOB or JOB.poll() is not None
    def invoke(self,ctx,event):
        if ctx.scene.sp_folder:
            root=Path(bpy.path.abspath(ctx.scene.sp_folder))
            folder=root/'Default/Role/Textures'
            self.directory=str(folder if folder.is_dir() else root)+os.sep
        ctx.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}
    def execute(self,ctx):
        try:
            images=texture_only_plan([Path(self.directory)/f.name for f in self.files if f.name])
            setting=ctx.scene.sp_output
            root=Path(bpy.path.abspath(setting)) if setting else Path.home()/'Documents/SP_Builds'
            _,folder=run_build(ctx,root,standalone=images)
            self.report({'INFO'},f"仅贴图构建已提交，共 {len(images['textures'])} 张  "+folder.name)
            return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e)[:240]);return {'CANCELLED'}

class SPCheck(bpy.types.Operator):
    bl_idname='spforge.check';bl_label='导出检查'
    def execute(self,ctx):
        try:
            job,_,_=make_job(ctx);plans=job['plans'];missing=missing_hair_colors(ctx)
            def draw(menu,context):
                ui=menu.layout;ui.label(text=plans[0]['root'],icon='FILE_FOLDER')
                ui.label(text=f"本次共 {len(plans)} 个网格  ·  去重后 {sum(len(p['textures']) for p in plans)} 张贴图")
                if missing:ui.label(text=HAIR_NOTICE,icon='ERROR')
                if job.get('panel_art'):
                    ui.label(text='面板背景  '+Path(job['panel_art']['source']).name,icon='IMAGE_DATA')
                if 'hair_mode' in job:
                    mode=job['hair_mode']
                    extra=job.get('aux_textures',[])
                    label=('身体、头发、附加贴图共 9 个文件，一起安装' if extra else '身体、头发共 6 个文件，一起安装') if mode=='SEPARATE' else '标准合包，一组三件套'
                    if job.get('auto_merge'):label='优先合包，包头尾部填充不符时自动分包'
                    if extra:ui.label(text=f'附加常驻贴图 {len(extra)} 张',icon='IMAGE_DATA')
                    ui.label(text=label,icon='PACKAGE')
                if any(is_body_plan(p) for p in plans):
                    ui.label(text='构建时自动检查编队、角色展示和剧情，结果见兼容清单',icon='INFO')
                unique=_validate_control_groups(plans)
                for key,rows in unique.items():
                    if len(rows)>1:ui.label(text=f"{key} · 共用按钮「{rows[0]['label']}」· {len(rows)} 个实例 · {len(rows[0]['images'])} 档（含原图）",icon='LINKED')
                morph_total=sum(len(p.get('morphs',())) for p in plans if not p.get('reuse_host') and not _is_retarget(p) and not _is_auto_morph(p))
                if unique or morph_total:ui.label(text=f'切换面板  {len(unique)} 个按钮  {(len(unique)+9)//10} 页'+(f'  ·  {morph_total} 个形态键' if morph_total else ''),icon='WINDOW')
                for p in plans:
                    ui.label(text=p['object']+({'AUTO':'  ·  自动映射','SAME':'  ·  统一使用当前造型','RETARGET':'  ·  '+('跨目录同款' if p.get('variant',{}).get('kind')=='same_look' else '额外变体')}.get(p.get('variant',{}).get('mode'),'')),icon='MESH_DATA');ui.label(text=f"{len(p['slots'])} 槽  ·  {len(p['screens'])} 档  ·  {len({c['key'] for c in p['controls']})} 组切换")
                    for notice in p.get('notices',[]):ui.label(text=notice,icon='INFO')
                    if not p.get('variant'):
                        weights=p['weight_preview']
                        ui.label(text=f"导出副本 · 忽略低于 0.02 的权重 {weights['filtered_influences']} 项 · 归一 {weights['normalized']} 个顶点",icon='MOD_ARMATURE')
                        if weights['interpolated'] or weights['nearest']:
                            ui.label(text=f"自动补齐 · 沿面插值 {weights['interpolated']} 个顶点 · 同网格就近借用 {weights['nearest']} 个顶点",icon='INFO')
                    for s in p['slots']:
                        for part in s.get('direct',[]):
                            ui.label(text=f"直连  {part['title']}  →  {s['slot']}",icon='LINKED')
                        if s['placeholder']:ui.label(text='自动补占位三角  '+s['slot'],icon='INFO')
                    for c in p['controls']:
                        if c.get('kind')=='outfit':
                            names=' → '.join(v['label'] for v in c['choices'])
                            ui.label(text=f"{c['key']} · {c['label']} · {names}（默认第一组）",icon='NODETREE')
                        else:ui.label(text=c['key']+'   '+c['label']+'    '+str(c['slots']))
                    if p['textures']:ui.label(text='本批次共用贴图清单',icon='IMAGE_DATA')
                    for t in p['textures']:
                        fmt=t['pixel_format'][3:]+(' sRGB' if t['srgb'] else ' 线性')
                        if t.get('never_stream'):fmt+='  ·  禁用纹理流送'
                        ui.label(text=fmt+'  ·  '+Path(t['relative']).name,icon='IMAGE_DATA')
                    for t in p['skipped']:ui.label(text='沿用游戏原图  ·  '+Path(t['relative']).name,icon='INFO')
            if not bpy.app.background:ctx.window_manager.popup_menu(draw,title='SP · 导出清单',icon='CHECKMARK')
            self.report({'INFO'},'检查通过');return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e)[:240]);return {'CANCELLED'}

def draw_build(ui,ctx):
    scene=ctx.scene;box=ui.box();box.prop(scene,'sp_textures');box.prop(scene,'sp_variants');box.prop(scene,'sp_batch')
    if scene.sp_batch:box.prop(scene,'sp_hair_package')
    if missing_hair_colors(ctx):
        warning=box.column(align=True);warning.alert=True
        warning.label(text='头发未选入，发色开关将缺失',icon='ERROR')
        warning.label(text='请同时选中身体和头发，并开启批量打包')
    box.operator('spforge.select_parts',icon='RESTRICT_SELECT_OFF')
    if scene.sp_textures=='ALL':box.label(text='完整打包会包含未选部件的贴图',icon='INFO')
    elif scene.sp_textures=='BOUND':box.label(text='按材质 JSON 收集，缺图沿用游戏原图',icon='INFO')
    row=box.row(align=True);row.operator('spforge.check',icon='CHECKMARK');row.operator('spforge.build',icon='PACKAGE')
    if scene.sp_batch and ctx.active_object and ctx.active_object.get('sp_origin'):
        objs=selected(ctx);box.label(text=f'已选 {len(objs)} 个可编辑网格',icon='OUTLINER_OB_MESH')
        for obj in objs:box.label(text=obj.name,icon='CHECKMARK')
    draw_status(box,scene)

def draw_status(box,scene):
    folder=LATEST or (Path(scene.sp_last) if scene.sp_last else None)
    if folder and (folder/'status.txt').is_file():
        try:msg=(folder/'status.txt').read_text(encoding='utf8')
        except OSError:msg='读取进度中'
        if JOB and JOB.poll() not in (None,0) and not msg.startswith('失败'):msg='失败 · 查看 worker.log'
        for i in range(0,min(len(msg),100),25):box.label(text=msg[i:i+25],icon='ERROR' if msg.startswith('失败') else 'INFO')
        if (folder/'compatibility.txt').is_file():
            box.operator('wm.path_open',text='查看场景兼容清单',icon='TEXT').filepath=str(folder/'compatibility.txt')
        dest=folder/'package';box.operator('wm.path_open',text='打开成品' if dest.exists() else '打开构建目录',icon='FILE_FOLDER').filepath=str(dest if dest.exists() else folder)
