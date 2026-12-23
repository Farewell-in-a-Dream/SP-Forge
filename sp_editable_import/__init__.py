# SPDX-License-Identifier: GPL-3.0-or-later
"""SP Forge 1.5.0, Blender 5.0 extension."""
from pathlib import Path
import bpy,json,re
from bpy.props import StringProperty,BoolProperty,EnumProperty,CollectionProperty
from . import bridge,graph,build,delivery,physics_ui,morph_ui
from .states import draw_state,SP_OT_view

class SPFile(bpy.types.PropertyGroup):
    use:BoolProperty(default=False)
    relative:StringProperty()

class SPDirectory(bpy.types.Operator):
    bl_idname='spforge.folder';bl_label='选择角色名目录';bl_description='精确选择 SilverPalace/Content/ArtRes/CharRes/Hero/角色名 文件夹'
    directory:StringProperty(subtype='DIR_PATH');filter_folder:BoolProperty(default=True,options={'HIDDEN'})
    def invoke(self,ctx,event):
        if ctx.scene.sp_folder:self.directory=ctx.scene.sp_folder
        ctx.window_manager.fileselect_add(self);return {'RUNNING_MODAL'}
    def execute(self,ctx):
        try:
            scene=ctx.scene;root=delivery.hero_root(bpy.path.abspath(self.directory));paths=delivery.models(root)
            delivery.require(paths,'目录内未找到 Meshes 下的 .uemodel')
            scene.sp_folder=str(root);scene.sp_files.clear()
            pick=next((p for p in paths if 'Body01' in p and 'State' not in p),paths[0])
            for path in paths:
                row=scene.sp_files.add();row.relative=path;row.use=path==pick
            return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e));return {'CANCELLED'}

class SPImport(bpy.types.Operator):
    bl_idname='spforge.import_models';bl_label='导入所选网格';bl_options={'UNDO'}
    @classmethod
    def poll(cls,ctx):return ctx.mode=='OBJECT'
    def execute(self,ctx):
        try:
            root=delivery.hero_root(ctx.scene.sp_folder);paths=[(root/x.relative).resolve(strict=True) for x in ctx.scene.sp_files if x.use]
            delivery.require(all(p.is_relative_to(root) and delivery.resolve_source(p)['root']==str(root) for p in paths),'文件不在当前角色目录')
            existing=graph.board.members(ctx.scene,str(root))
            for item in existing:
                if not graph.board.numbered(item) and item.get('sp_tree') and not item['sp_tree'].get('board_v1'):graph.sync(item)
            # Do not reinterpret an old .blend where the old ALL default was never stored.
            new_scene=not ctx.scene.is_property_set('sp_textures') and not any(o.get('sp_origin') for o in ctx.scene.objects)
            objs=bridge.import_files(ctx,paths);ctx.view_layer.update()
            if new_scene and objs:ctx.scene.sp_textures='BOUND'
            if not existing and len(objs)>1:
                tree=next((o['sp_tree'] for o in objs if o.get('sp_tree')),None)
                if tree:graph.board.arrange(tree)
            for i,o in enumerate(objs):
                if o.find_armature():o.find_armature().hide_set(True)
                # Show the separate editable parts together. Only hide a State
                # when the same set of imports includes its regular counterpart.
                regular=re.sub(r'_State[0-9]+_', '_', paths[i].stem)
                hidden=regular!=paths[i].stem and paths[i].with_name(regular+'.uemodel') in paths
                o.hide_set(hidden);o.select_set(not hidden)
            if sum(not o.hide_get() for o in objs)>1:ctx.scene.sp_batch=True
            ctx.view_layer.objects.active=next(o for o in objs if not o.hide_get());self.report({'INFO'},f'已导入 {len(objs)} 个网格，自动建立部件蓝图');return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e)[:250]);return {'CANCELLED'}

class SPSelectParts(bpy.types.Operator):
    bl_idname='spforge.select_parts';bl_label='选中本角色可见普通部件';bl_options={'UNDO'}
    bl_description='重新选择当前角色可见的普通网格，排除 State，打开批量打包'
    def execute(self,ctx):
        o=ctx.active_object
        parts=[m for m in graph.board.members(ctx.scene,o['sp_root']) if m.visible_get(view_layer=ctx.view_layer) and not m.hide_select and not re.search(r'_State[0-9]+_',json.loads(m['sp_origin'])['name'])]
        if not parts:self.report({'ERROR'},'没有可见的普通部件');return {'CANCELLED'}
        for m in ctx.selected_objects:m.select_set(False)
        for m in parts:m.select_set(True)
        ctx.view_layer.objects.active=o if o in parts else parts[0];ctx.scene.sp_batch=True
        self.report({'INFO'},f'选中 {len(parts)} 个普通部件');return {'FINISHED'}

class SPSelect(bpy.types.Operator):
    bl_idname='spforge.select';bl_label='选中此材质的面';bl_options={'UNDO'}
    index:bpy.props.IntProperty()
    def execute(self,ctx):
        o=ctx.active_object
        for ob in ctx.selected_objects:
            if ob!=o:ob.select_set(False)
        o.active_material_index=self.index;bpy.ops.object.mode_set(mode='EDIT');bpy.ops.mesh.select_mode(type='FACE');bpy.ops.mesh.select_all(action='DESELECT');bpy.ops.object.material_slot_select();return {'FINISHED'}

class SPPart(bpy.types.Operator):
    bl_idname='spforge.split';bl_label='从选中面创建部件';bl_options={'UNDO'}
    title:StringProperty(name='材质球名称',default='新部件',maxlen=60)
    toggle:BoolProperty(name='自动插入切换节点',default=True)
    def invoke(self,ctx,event):return ctx.window_manager.invoke_props_dialog(self)
    def execute(self,ctx):
        import bmesh
        obj=ctx.active_object
        if graph.board.numbered(obj):
            self.report({'ERROR'},'编号分离件不创建蓝图节点，请先合并到原网格再创建部件')
            return {'CANCELLED'}
        bm=bmesh.from_edit_mesh(obj.data);indices={f.material_index for f in bm.faces if f.select}
        if len(indices)!=1:self.report({'ERROR'},'请选择同一材质的面');return {'CANCELLED'}
        i=next(iter(indices));src=obj.material_slots[i].material;tree,actual,nodes,instances=graph.sync(obj)
        path=src.get('sp_material_path') if src else None
        if src and src.get('sp_part') in nodes:
            n=nodes[src['sp_part']]
            links=n.outputs[0].links
            if len(links)==1 and links[0].to_node.bl_idname==graph.MI:path=links[0].to_node.get('path')
        if path not in instances:self.report({'ERROR'},'请先把当前材质连至原材质实例');return {'CANCELLED'}
        m=src.copy();m.name=self.title.strip() or 'Part'
        graph.inherit_slot_origin(src,m)
        for k in ('sp_uid','sp_original_index','sp_slot_name','sp_part','sp_material_path'):
            if k in m:del m[k]
        obj.data.materials.append(m);obj.active_material_index=len(obj.material_slots)-1;bpy.ops.object.material_slot_assign();bpy.ops.object.mode_set(mode='OBJECT')
        tree,actual,nodes,instances=graph.sync(obj);part=nodes[m['sp_part']]
        if self.toggle:
            sw=tree.nodes.new(graph.SW);sw.caption=self.title.strip() or m.name;graph.add_link(tree,part,sw);sw.location_absolute=(part.location_absolute.x+270,part.location_absolute.y)
        graph.add_link(tree,part,instances[path]);return {'FINISHED'}

class SPRefresh(bpy.types.Operator):
    bl_idname='spforge.refresh';bl_label='同步部件、属性 JSON 和外部贴图'
    def execute(self,ctx):
        try:
            obj=graph.board.require_material_owner(ctx.active_object,ctx.scene)
            if not obj.get('sp_manifest_digest'):delivery.bind(obj)
            meta=delivery.validate_source(obj);graph.sync(obj);root=Path(meta['layout']['root']);total=0
            for im in bpy.data.images:
                if im.source=='FILE' and not im.is_dirty and not im.packed_file and im.get('sp_preview_external') and Path(bpy.path.abspath(im.filepath)).resolve().is_relative_to(root):im.reload();total+=1
            self.report({'INFO'},f'已同步蓝图，刷新 {total} 个外部图像');return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e));return {'CANCELLED'}

class SPMain(bpy.types.Panel):
    bl_idname='SPFORGE_PT_main';bl_label='白银之城  ·  SP Forge';bl_space_type='VIEW_3D';bl_region_type='UI';bl_category='SP 模组'
    def draw(self,ctx):
        ui=self.layout;sc=ctx.scene;o=ctx.active_object
        box=ui.box();box.operator('spforge.folder',icon='FILE_FOLDER')
        box.operator('spforge.pack_textures',icon='IMAGE_DATA')
        if sc.sp_folder:
            box.label(text='Hero / '+Path(sc.sp_folder).name,icon='OUTLINER_OB_ARMATURE')
            for x in sc.sp_files:box.prop(x,'use',text=Path(x.relative).stem)
            box.operator('spforge.import_models',icon='IMPORT')
        if not o or o.type!='MESH' or 'sp_origin' not in o:
            ui.label(text='可单独打包 PNG，或选择网格导出',icon='INFO')
            build.draw_status(box,sc)
            return
        meta=json.loads(o['sp_origin']);box=ui.box();box.label(text=meta['name'],icon='MESH_DATA')
        box.label(text=f"原槽 {len(meta['slots'])}   ·   UV {len(o.data.uv_layers)}   ·   骨骼 {meta['bone_count']}")
        if graph.board.numbered(o):
            box.label(text='编号分离件 · 仅同步物理组',icon='INFO')
            box.label(text='合回主网格后识别新材质')
            owner=graph.board.material_owner(o,ctx.scene)
            if owner and owner.get('sp_tree') and ctx.mode=='OBJECT':
                box.operator('spforge.open_graph',text='打开主网格蓝图',icon='NODETREE')
            if not owner:box.label(text='缺少无编号后缀的主网格',icon='ERROR')
            return
        if ctx.mode=='EDIT_MESH':box.operator('spforge.split',icon='ADD');return
        box.operator('spforge.refresh',text='接入当前旧工程' if not o.get('sp_manifest_digest') else '',icon='FILE_REFRESH')
        warning=graph.warning_for(o)
        if warning:box.label(text=warning,icon='ERROR')
        elif meta.get('source') and meta.get('slot_basis')!='仅导出段':
            box.label(text='已读取同名网格 JSON',icon='CHECKMARK')
        elif not meta.get('profile'):
            box.label(text='等待同名骨骼网格 JSON · 放在模型旁自动补读',icon='INFO')
            box.label(text=meta['name']+'.json',icon='FILE_TEXT')
        if not o.get('sp_tree'):return
        box.operator('wm.path_open',text='源目录  ·  '+Path(o['sp_root']).name,icon='FILE_FOLDER').filepath=o['sp_root']
        box.label(text=f"记录了 {len(meta['texture_baseline'])} 张贴图  ·  LOD0 编辑")
        box.label(text='小于 256×256 像素的贴图沿用原图',icon='IMAGE_DATA')
        box.operator('spforge.open_graph',icon='NODETREE');graph.draw_key(box,o['sp_tree'],'panel_mod','panel_key','面板')
        draw_state(ui,o,meta);build.draw_build(ui,ctx)
        box=ui.box();box.prop(sc,'sp_show_slots',text='材质槽与选面',icon='TRIA_DOWN' if sc.sp_show_slots else 'TRIA_RIGHT',emboss=False)
        if sc.sp_show_slots:
            for i,ms in enumerate(o.material_slots):
                if ms.material:box.operator('spforge.select',text=ms.material.name,icon='FACESEL').index=i

class SPConfig(bpy.types.Panel):
    bl_idname='SPFORGE_PT_config';bl_label='构建设置';bl_space_type='VIEW_3D';bl_region_type='UI';bl_category='SP 模组';bl_options={'DEFAULT_CLOSED'}
    def draw(self,ctx):
        ui=self.layout;sc=ctx.scene
        bg=ui.box()
        bg.label(text='游戏内切换面板',icon='IMAGE_DATA')
        bg.prop(sc,'sp_panel_image')
        if sc.sp_panel_image:
            bg.prop(sc,'sp_panel_opacity',slider=True)
            bg.label(text='等比铺满，居中裁切，随包分发',icon='INFO')
        else:bg.label(text='留空使用默认底色。支持 PNG / JPG')
        for k in ('sp_build_name','sp_output','sp_engine','sp_python'):ui.prop(sc,k)
        variants=ui.column(align=True)
        variants.enabled=sc.sp_variants!='OFF'
        variants.prop(sc,'sp_search_cross_directory')
        variants.prop(sc,'sp_extra_variants')
        if not variants.enabled:ui.label(text='仅指定网格，已忽略变体搜索和额外目标',icon='INFO')
        ui.prop(sc,'sp_plot_dir')
        ui.label(text='自动检查编队、角色展示和剧情兼容',icon='INFO')
        for k in ('sp_keep','sp_check'):ui.prop(sc,k)

CLASSES=(*graph.CLASSES,SPFile,SPDirectory,SPImport,SPSelectParts,SPSelect,SPPart,SPRefresh,SP_OT_view,build.SPBuild,build.SPTexturePack,build.SPCheck,SPMain,SPConfig)
PROPS=dict(sp_folder=StringProperty(subtype='DIR_PATH'),sp_files=CollectionProperty(type=SPFile),sp_build_name=StringProperty(name='包名',default=''),
    sp_variants=EnumProperty(name='部件变体',items=[('AUTO','自动映射 State 变体','保留变体造型，匹配编辑的网格岛，同槽映射改刷的权重。手动选中的变体优先'),('SAME','统一使用当前造型','普通网格和自动生成的变体共用同一份 FBX，完整覆盖造型和权重。手动选中的变体优先'),('OFF','仅导出指定网格','不自动添加未选中的变体')],default='AUTO'),
    sp_panel_image=StringProperty(name='背景图',subtype='FILE_PATH',default='',description='选择 PNG 或 JPG，清空路径恢复默认。建议单独放在角色 Textures 目录外'),
    sp_panel_opacity=bpy.props.FloatProperty(name='背景图不透明度',subtype='FACTOR',min=0.0,max=1.0,default=0.84),
    sp_hair_package=EnumProperty(name='身体和头发',items=[
        ('AUTO','自动（Ashley 校验合包）','Ashley 优先合包，若容器头没有实测的 8 字节尾部填充则使用分包。其他角色沿用原设置'),
        ('SEPARATE','头发独立分包','保留分包，共用面板。身体控制头发换色时，额外贴图独立打包。请安装 ZIP 中全部文件'),
        ('ORIGINAL','标准合包','沿用旧版生成一组三件套。Ashley 如有 A-pose 请选自动或独立分包')],default='AUTO'),
    sp_batch=BoolProperty(name='同时打包其他选中网格',default=False),sp_show_slots=BoolProperty(),sp_last=StringProperty(),sp_keep=BoolProperty(name='保留中间 FBX'),
    sp_check=BoolProperty(name='在 UE 中测试面板',default=True),sp_output=StringProperty(name='输出目录',subtype='DIR_PATH'),
    sp_engine=StringProperty(name='UE 5.4',subtype='DIR_PATH',default=build.default_engine()),sp_python=StringProperty(name='Python',subtype='FILE_PATH',default=build.default_python()),
    sp_search_cross_directory=BoolProperty(name='自动搜索跨目录变体',default=False,
        description='在角色目录和对应 Boss 目录搜索同款身体网格，不影响同目录 State。仅导出指定网格时忽略'),
    sp_extra_variants=StringProperty(name='额外变体网格',default='',description='可选额外目标 .uemodel 路径（分号或换行分隔），用于跨目录或异骨架变体自动折叠与共面板'),
    sp_plot_dir=StringProperty(name='剧情资产目录',subtype='DIR_PATH',default='',description='可选的本地剧情和编队资产目录。未指定时自动查找原生资源'),
    sp_textures=EnumProperty(name='贴图',items=[('ALL','完整打包','角色目录 Textures 全部 PNG，自动排除像素总数小于 256×256 的小图'),('CHANGED','仅改动','对照导入时记录的内容哈希'),('NONE','仅网格','不覆盖原贴图'),('BOUND','仅所选部件贴图','仅收集所选网格材质实例 JSON 引用的本地 PNG 及配色，未导出的贴图沿用游戏原图')],default='ALL'))

def menu(self,ctx):self.layout.operator('spforge.folder',text='白银之城 · 选择角色目录',icon='FILE_FOLDER')
def register():
    for cls in CLASSES:bpy.utils.register_class(cls)
    for k,v in PROPS.items():setattr(bpy.types.Scene,k,v)
    physics_ui.register()
    morph_ui.register()
    bpy.types.TOPBAR_MT_file_import.append(menu);bpy.types.NODE_HT_header.append(graph.header);bpy.types.NODE_MT_add.append(graph.menu)
    if not bpy.app.background:bpy.app.timers.register(graph.refresh,first_interval=.75,persistent=True)

def unregister():
    morph_ui.unregister()
    physics_ui.unregister()
    for f in (graph.refresh,build.redraw):
        if bpy.app.timers.is_registered(f):bpy.app.timers.unregister(f)
    bpy.types.TOPBAR_MT_file_import.remove(menu);bpy.types.NODE_HT_header.remove(graph.header);bpy.types.NODE_MT_add.remove(graph.menu)
    for k in PROPS:delattr(bpy.types.Scene,k)
    for cls in reversed(CLASSES):bpy.utils.unregister_class(cls)

