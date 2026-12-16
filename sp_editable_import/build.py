# SPDX-License-Identifier: GPL-3.0-or-later
import bpy,os,json,subprocess,re,hashlib
from pathlib import Path
from datetime import datetime
from .delivery import include_colors,require,validate_source,profile,texture_changes,valid_pkg,rig_signature
from .graph import compile_slots
from .skin_weights import plan_weights

HERE=Path(__file__).resolve().parent
JOB=None;LATEST=None

def prepare(obj,mode):
    meta=validate_source(obj);layout=meta['layout'];refs=profile(meta);mesh=obj.data;rig=obj.find_armature()
    require(rig and len(rig.data.bones)==meta['bone_count'] and len(rig.data.bones)>0,'原始骨架或绑定缺失')
    if meta.get('rest_rig'):require(rig_signature(rig)==meta['rest_rig'],'骨名、父子关系或静置姿势发生变化，请恢复导入时的骨架')
    require(not meta.get('morph_count'),meta['name']+' 含原生形态键，当前导出会丢失表情，请先将该网格移出本批次')
    require(len(mesh.uv_layers)==meta['uv_count'] and meta['uv_count']>0,'UV 层数变化')
    require(len(mesh.color_attributes)==meta['color_count']==1,'当前打包配置要求保留一层原始顶点色')
    require(len(mesh.polygons)>0,'没有可导出的网格')
    require(all(m.type=='ARMATURE' or (m.type=='NODES' and m.node_group and m.node_group.get('sp_preview_for')==obj['sp_id']) for m in obj.modifiers),'请先应用除骨架和 SP 预览以外的修改器')
    for ob in [obj,rig]:
        require(all(abs(x-(i==j))<1e-5 for i,row in enumerate(ob.matrix_world) for j,x in enumerate(row)),'请先应用物体位置、旋转和缩放')
    recover_source=meta.get('ueformat')==10
    source=(meta['file'],meta['sha256']) if recover_source else None
    weight_preview,_=plan_weights(obj,source)
    slots,controls,key=compile_slots(obj,meta)
    for s in slots:valid_pkg(s['material'])
    ns='/Game/SPForge/'+layout['character']+'/M'+hashlib.sha256(meta['package'].encode()).hexdigest()[:12]
    skipped=[]
    return dict(**layout,**refs,object=meta['name'],mesh_object=obj.name,source_sha256=meta['sha256'],bone_count=meta['bone_count'],uv_count=meta['uv_count'],
                weight_preview=weight_preview,recover_source=recover_source,
                slots=slots,original_slots=len(meta['slots']),controls=controls,panel_key=key,namespace=ns,textures=texture_changes(meta,mode,skipped,controls),skipped=skipped)

def selected(ctx):
    obj=ctx.active_object;require(obj and obj.type=='MESH' and 'sp_origin' in obj,'请选中导入的网格')
    targets=[obj]
    if ctx.scene.sp_batch:targets.extend(x for x in ctx.selected_objects if x!=obj and x.type=='MESH' and 'sp_origin' in x)
    return targets

def share_panels(plans):
    """Pool only equivalent controls on compatible variants, without changing any Blender data."""
    groups={}
    for p in plans:
        if not p['controls']:continue
        original=p['original_slots']
        layout=tuple((s['slot'] if i<original else '',s['material']) for i,s in enumerate(p['slots']))
        keys=tuple(json.dumps({k:v for k,v in c.items() if k!='node'},sort_keys=True) for c in p['controls'])
        signature=(re.sub(r'_State[0-9]+_', '_',p['package']),p['skeleton'],p['post'],p['bone_count'],len(p['screens']),original,layout,p['panel_key'],keys)
        groups.setdefault(signature,[]).append(p)
    if not groups:return
    # Stable order regardless of active object. Each mesh family owns its own
    # post-process host. They all locate the same widget and save data.
    families=sorted(groups.values(),key=lambda g:min(p['package'] for p in g))
    routes=[];used={};panel_key=families[0][0]['panel_key']
    for group in families:
        require(len(group)<=16,'同一面板最多支持 16 个网格')
        ordered=sorted(group,key=lambda p:p['package'])
        peers=[p['package'] for p in ordered]
        first=ordered[0]
        require(first['panel_key']==panel_key,'同一角色的部件蓝图需使用相同面板键 '+panel_key)
        for c in first['controls']:
            k=c['key'];require(k not in used,'组合键冲突 '+k+' · '+used.get(k,'')+' / '+first['object']+'，请在对应节点修改')
            used[k]=first['object']
        routes.append(dict(peers=peers,lods=len(first['screens']),original_slots=first['original_slots'],
            slots=[dict(slot=x['slot'],material=x['material']) for x in first['slots']],controls=first['controls']))
        for i,p in enumerate(group):
            p.update(peer_meshes=peers,namespace=first['namespace'],reuse_host=i>0)
            # Only user-created slots get a common runtime name. Keep their material IDs local.
            for j in range(p['original_slots'],len(p['slots'])):
                p['slots'][j]['slot']=first['slots'][j]['slot']

    require(len(used)<=32,'合并后的面板最多支持 32 组切换')
    if len(families)>1:
        name=families[0][0]['namespace'];first=True
        for p in plans:
            if p['controls']:
                p.update(routes=routes,widget_namespace=name,reuse_widget=not first)
                first=False

def make_job(ctx):
    scene=ctx.scene;targets=selected(ctx);plans=[]
    require(len({o.get('sp_id') for o in targets})==len(targets),'选中了同一网格的多个副本')
    for obj in targets:
        try:plans.append(prepare(obj,scene.sp_textures))
        except ValueError as exc:raise ValueError(obj.name+' · '+str(exc)) from exc
    require(len({p['root'] for p in plans})==1,'一次只能导出同一个角色目录的网格')
    require(len({p['package'].casefold() for p in plans})==len(plans),'选中了同一网格的多个副本')
    if scene.sp_variants!='OFF':
        from .variants import expand_variants
        expand_variants(plans,targets,scene.sp_variants)
    # User selection order can place a State mesh ahead of its base. Build
    # ordinary meshes first so checks can load them when verifying siblings.
    pairs=sorted(zip(plans,targets),key=lambda pair:(bool(re.search(r'_State[0-9]+_',pair[0]['object'])),pair[0]['package']))
    plans=[p for p,o in pairs];targets=[o for p,o in pairs]
    include_colors(plans)
    share_panels(plans)
    name=scene.sp_build_name.strip() or 'SP_'+plans[0]['character']
    require(re.fullmatch('[A-Za-z0-9_]{1,48}',name),'包名请用英文、数字或下划线，最多 48 字符')
    engine=Path(bpy.path.abspath(scene.sp_engine));python=Path(bpy.path.abspath(scene.sp_python))
    require((engine/'Engine/Binaries/Win64/UnrealEditor-Cmd.exe').is_file() and python.is_file(),'请在构建设置核对 UE 5.4 和 Python 3.14 路径')
    from .pipeline.editor_build import check_engine
    check_engine(engine)
    job=dict(plans=plans,engine=str(engine),blender=bpy.app.binary_path,name=name+'_99_P',verify_panel=scene.sp_check,keep_fbx=scene.sp_keep)
    return job,targets,python

def run_build(ctx,root):
    global JOB,LATEST
    require(not JOB or JOB.poll() is not None,'上一次构建还在运行中')
    job,targets,python=make_job(ctx);root=root.resolve()
    require(not root.is_relative_to(Path(job['plans'][0]['root'])),'构建目录请选择角色源目录之外的文件夹')
    require('paks' not in (s.lower() for s in root.parts),'不能直接构建到游戏 Paks 目录')
    folder=root/(job['name']+'_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'));folder.mkdir(parents=True,exist_ok=False);LATEST=folder
    (folder/'build.json').write_text(json.dumps(job,indent=2,ensure_ascii=False),encoding='utf8')
    (folder/'status.txt').write_text('准备快照',encoding='utf8')
    for i,obj in enumerate(targets):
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
            _,folder=run_build(ctx,root);self.report({'INFO'},'已提交后台构建 '+folder.name);return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e)[:240]);return {'CANCELLED'}

class SPCheck(bpy.types.Operator):
    bl_idname='spforge.check';bl_label='导出检查'
    def execute(self,ctx):
        try:
            job,_,_=make_job(ctx);plans=job['plans']
            def draw(menu,context):
                ui=menu.layout;ui.label(text=plans[0]['root'],icon='FILE_FOLDER')
                ui.label(text=f"本次共 {len(plans)} 个网格  ·  去重后 {sum(len(p['textures']) for p in plans)} 张贴图")
                for p in plans:
                    ui.label(text=p['object']+('  ·  自动映射' if p.get('variant') else ''),icon='MESH_DATA');ui.label(text=f"{len(p['slots'])} 槽  ·  {len(p['screens'])} 档  ·  {len(p['controls'])} 组切换")
                    if not p.get('variant'):
                        weights=p['weight_preview']
                        ui.label(text=f"导出副本 · 按比例归一 {weights['normalized']} 个顶点",icon='MOD_ARMATURE')
                        if weights['restored'] or weights['interpolated']:
                            ui.label(text=f"零权重点 · 原模型恢复 {weights['restored']} · 邻点补齐 {weights['interpolated']}",icon='INFO')
                    for s in p['slots']:
                        for part in s.get('direct',[]):
                            ui.label(text=f"直连  {part['title']}  →  {s['slot']}",icon='LINKED')
                        if s['placeholder']:ui.label(text='自动补占位三角  '+s['slot'],icon='INFO')
                    for c in p['controls']:ui.label(text=c['key']+'   '+c['label']+'    '+str(c['slots']))
                    if p['textures']:ui.label(text='本批次共用贴图清单',icon='IMAGE_DATA')
                    for t in p['textures']:
                        fmt=t['pixel_format'][3:]+(' sRGB' if t['srgb'] else ' 线性')
                        ui.label(text=fmt+'  ·  '+Path(t['relative']).name,icon='IMAGE_DATA')
                    for t in p['skipped']:ui.label(text='沿用游戏原图  ·  '+Path(t['relative']).name,icon='INFO')
            if not bpy.app.background:ctx.window_manager.popup_menu(draw,title='SP · 导出清单',icon='CHECKMARK')
            self.report({'INFO'},'检查通过');return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e)[:240]);return {'CANCELLED'}

def draw_build(ui,ctx):
    scene=ctx.scene;box=ui.box();box.prop(scene,'sp_textures');box.prop(scene,'sp_variants');box.prop(scene,'sp_batch')
    box.operator('spforge.select_parts',icon='RESTRICT_SELECT_OFF')
    if scene.sp_textures=='ALL' and ctx.active_object and ctx.active_object.get('sp_origin'):
        if re.search(r'_Hair[0-9]+$',json.loads(ctx.active_object['sp_origin'])['name'],re.I):
            box.label(text='完整打包会包含角色目录全部贴图',icon='INFO')
            box.label(text='单做头发可选「仅所选部件贴图」')
    row=box.row(align=True);row.operator('spforge.check',icon='CHECKMARK');row.operator('spforge.build',icon='PACKAGE')
    if scene.sp_batch and ctx.active_object and ctx.active_object.get('sp_origin'):
        objs=selected(ctx);box.label(text=f'已选 {len(objs)} 个可编辑网格',icon='OUTLINER_OB_MESH')
        for obj in objs:box.label(text=obj.name,icon='CHECKMARK')
    folder=LATEST or (Path(scene.sp_last) if scene.sp_last else None)
    if folder and (folder/'status.txt').is_file():
        try:msg=(folder/'status.txt').read_text(encoding='utf8')
        except OSError:msg='读取进度中'
        if JOB and JOB.poll() not in (None,0) and not msg.startswith('失败'):msg='失败 · 查看 worker.log'
        for i in range(0,min(len(msg),100),25):box.label(text=msg[i:i+25],icon='ERROR' if msg.startswith('失败') else 'INFO')
        dest=folder/'package';box.operator('wm.path_open',text='打开成品' if dest.exists() else '打开构建目录',icon='FILE_FOLDER').filepath=str(dest if dest.exists() else folder)
