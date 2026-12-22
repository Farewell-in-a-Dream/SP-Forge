# SPDX-License-Identifier: GPL-3.0-or-later
"""A material identity graph. Slot numbers are computed only when exporting."""
import bpy,uuid,json
from pathlib import Path
from bpy.props import StringProperty,EnumProperty,CollectionProperty,IntProperty
from . import board
from .delivery import KEYS,MODIFIERS,require,chord,base_map,color_binding,color_file,local,control_groups
from .outfit import input_links, PartGraph, display
from .refresh_sidecar import forget_unwatched, observe, warning_for

TREE='SPForgeNodeTree'; MAT='SPForgeMaterial'; MI='SPForgeInstance'; SW='SPForgeSwitch'
GROUP=board.GROUP; GROUP_OUT=board.GROUP_OUT
KEY_ITEMS=[(k,'主键盘 '+k if k.isdigit() else '小键盘 '+k[-1] if k.startswith('NumPad') else k,'') for k in KEYS]
MOD_ITEMS=[(k,'无' if k=='NONE' else k,'') for k in MODIFIERS]

def draw_key(ui,obj,mod,key,label='按键'):
    row=ui.row(align=True);row.label(text=label);row.prop(obj,mod,text='');row.prop(obj,key,text='')

def panel(tree):return chord(tree.panel_mod,tree.panel_key)
def shortcut(node):return chord(node.modifier,node.hotkey)

def available(tree,node,choices):
    used={panel(tree)}
    scanned=set()
    for obj in bpy.data.objects:
        other=obj.get('sp_tree') if obj.type=='MESH' else None
        if not other or other.bl_idname!=TREE or other in scanned:continue
        scanned.add(other)
        if other!=tree and (not tree.get('hero_root') or other.get('hero_root')!=tree.get('hero_root')):continue
        for n in other.nodes:
            if n!=node and (n.bl_idname==SW or (n.bl_idname==MI and n.colors)):used.add(shortcut(n))
    return next(((mod,key) for mod,key in choices if chord(mod,key) not in used),choices[0])

class SPForgeTree(bpy.types.NodeTree):
    bl_idname=TREE
    bl_label='白银之城 · 部件蓝图'
    bl_icon='NODETREE'
    panel_mod:EnumProperty(name='面板组合',items=MOD_ITEMS,default='NONE')
    panel_key:EnumProperty(name='面板键',items=KEY_ITEMS,default='F8')
    @classmethod
    def get_from_context(cls,context):
        obj=getattr(context,'active_object',None)
        tree=obj.get('sp_tree') if obj and obj.type=='MESH' else None
        return (tree,obj,obj) if tree and getattr(tree,'bl_idname','')==TREE else (None,None,None)

class SPBase:
    @classmethod
    def poll(cls,tree):return tree.bl_idname==TREE

def group_socket(node):
    return node.outputs[1] if node.bl_idname==MAT else node.outputs[0]


def _slot_origin(material):
    return material.get('sp_direct_slot') or material.get('sp_origin_slot') or material.get('sp_uid')


def inherit_slot_origin(source, part):
    uid = _slot_origin(source)
    if uid:
        part['sp_origin_slot'] = uid
    if 'sp_direct_slot' in part:
        del part['sp_direct_slot']


def direct_slot_choices(node):
    """Return the native slots on the instance used by this direct graph link."""
    if node.mute or node.get('locked'):
        return {}
    links = node.outputs[0].links
    if len(links) != 1 or not links[0].is_valid or links[0].is_muted:
        return {}
    target = links[0].to_node
    scope = node.get('scope')
    if target.bl_idname != MI or target.mute or not scope or target.get('scope') != scope:
        return {}
    choices = {}
    for link in node.id_data.links:
        source = link.from_node
        if (link.to_node == target and link.to_socket.name.startswith('原槽 ') and
                source.bl_idname == MAT and source.get('scope') == scope and source.get('locked') and
                source.get('uid') and source.get('original_name')):
            choices[source['uid']] = source['original_name']
    return choices


class SPChooseSlot(bpy.types.Operator):
    bl_idname = 'spforge.direct_slot'
    bl_label = '指定直连原槽'
    bl_description = '选择直连面应继承的原始材质槽和游戏显隐设置'
    bl_options = {'UNDO'}
    tree: StringProperty(options={'HIDDEN'})
    node: StringProperty(options={'HIDDEN'})
    uid: StringProperty(options={'HIDDEN'})

    def execute(self, ctx):
        tree = bpy.data.node_groups.get(self.tree)
        node = tree.nodes.get(self.node) if tree and tree.bl_idname == TREE and not tree.library else None
        mat = node.get('material_ref') if node and node.bl_idname == MAT else None
        if (not isinstance(mat, bpy.types.Material) or mat.library or mat.override_library or
                mat.get('sp_part') != node.get('uid') or self.uid not in direct_slot_choices(node)):
            self.report({'ERROR'}, '请核对直连部件和原始材质实例的连线')
            return {'CANCELLED'}
        mat['sp_direct_slot'] = self.uid
        if ctx.area:
            ctx.area.tag_redraw()
        return {'FINISHED'}


class SPDirectSlotMenu(bpy.types.Menu):
    bl_idname = 'SPFORGE_MT_direct_slots'
    bl_label = '归属原槽'

    def draw(self, ctx):
        node = getattr(ctx, 'sp_direct_node', None)
        mat = node.get('material_ref') if node else None
        if not mat:
            return
        selected = _slot_origin(mat)
        for uid, name in direct_slot_choices(node).items():
            icon = 'RADIOBUT_ON' if uid == selected else 'RADIOBUT_OFF'
            op = self.layout.operator('spforge.direct_slot', text=name, icon=icon)
            op.tree, op.node, op.uid = node.id_data.name, node.name, uid


class SPMaterial(SPBase,bpy.types.Node):
    bl_idname=MAT
    bl_label='材质球'
    bl_icon='MATERIAL'
    def init(self,ctx):
        self.width=220;self.use_custom_color=True
        board.create_routes(self)
    def draw_buttons(self,ctx,ui):
        if self.get('locked'):
            ui.label(text='导出补三角' if self.get('missing') else '原始绑定',icon='LOCKED')
            ui.label(text=self.get('target_name',''),icon='SHADING_TEXTURE')
        else:
            if not self.outputs[0].is_linked:ui.label(text='未分配材质',icon='ERROR')
            else:ui.label(text='自定义材质球',icon='MATERIAL')
            choices = direct_slot_choices(self)
            mat = self.get('material_ref')
            if len(choices) > 1 and mat:
                selected = choices.get(_slot_origin(mat))
                row = ui.row()
                row.context_pointer_set('sp_direct_node', self)
                row.menu(SPDirectSlotMenu.bl_idname, text=selected or '选择归属原槽',
                         icon='LINKED' if selected else 'ERROR')

class SPColor(bpy.types.PropertyGroup):
    filename:StringProperty(name='文件名')

class SPColorEdit(bpy.types.Operator):
    bl_idname='spforge.color_edit';bl_label='编辑底色配色';bl_options={'UNDO'}
    tree:StringProperty(options={'HIDDEN'});node:StringProperty(options={'HIDDEN'})
    action:StringProperty(default='ADD',options={'HIDDEN'});index:IntProperty(options={'HIDDEN'})
    directory:StringProperty(subtype='DIR_PATH',options={'SKIP_SAVE'})
    files:CollectionProperty(type=bpy.types.OperatorFileListElement,options={'SKIP_SAVE','HIDDEN'})
    filter_glob:StringProperty(default='*.png',options={'HIDDEN'})
    def target(self):
        tree=bpy.data.node_groups[self.tree];n=tree.nodes[self.node]
        require(n.bl_idname==MI,'请重新选中材质实例')
        return tree,n
    def invoke(self,ctx,event):
        if self.action!='ADD':return self.execute(ctx)
        try:
            tree,n=self.target();layout=tree_layout(tree);base,_=base_map(layout,n['path'])
            self.directory=str(local(layout,base,'.png').parent)+'/'
            ctx.window_manager.fileselect_add(self);return {'RUNNING_MODAL'}
        except Exception as e:self.report({'ERROR'},str(e));return {'CANCELLED'}
    def execute(self,ctx):
        try:
            tree,n=self.target();items=n.colors;i=self.index
            if self.action=='ADD':
                layout=tree_layout(tree);base,_,back,_=color_binding(layout,n['path'])
                files=[Path(self.directory)/f.name for f in self.files];require(files,'请选择配色 PNG')
                seen={base.split('/')[-1].lower()+'.png',*(x.filename.lower() for x in items)}
                for file in files:
                    color_file(layout,base,file)
                    require(file.name.lower() not in seen,'原图或配色重复 '+file.name);seen.add(file.name.lower())
                if not items and not n.is_property_set('hotkey'):
                    n.modifier,n.hotkey=available(tree,n,[(m,k) for m in ('Alt','Ctrl','Shift','NONE') for k in '1234567890'])
                n['base_file']=base.split('/')[-1]+'.png'
                n['back_file']=back.split('/')[-1]+'.png' if back else ''
                for file in files:items.add().filename=file.name
            else:
                require(0<=i<len(items),'配色已移除')
                if self.action=='REMOVE':items.remove(i)
                else:
                    j=i+(-1 if self.action=='UP' else 1);require(0<=j<len(items),'配色已到边界');items.move(i,j)
            board.space_colors(n)
            if ctx.area:ctx.area.tag_redraw()
            return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e));return {'CANCELLED'}

def tree_layout(tree):
    root=Path(tree['hero_root']);return dict(root=str(root),content=str(root.parents[3]))

def color_button(row,node,action,icon,i=0,text=''):
    op=row.operator('spforge.color_edit',text=text,icon=icon);op.tree=node.id_data.name;op.node=node.name;op.index=i;op.action=action

class SPInstance(SPBase,bpy.types.Node):
    bl_idname=MI
    bl_label='原始材质实例'
    colors:CollectionProperty(type=SPColor)
    hotkey:EnumProperty(name='配色键',items=KEY_ITEMS,default='1',description='同一网格的材质实例可以共用配色键，档数必须一致（含原图）')
    modifier:EnumProperty(name='组合',items=MOD_ITEMS,default='Alt')
    caption:StringProperty(name='按钮',maxlen=40,description='留空自动采用材质实例名称')
    bl_icon='SHADING_TEXTURE'
    def init(self,ctx):
        self.width=302;self.use_custom_color=True;self.color=(.16,.34,.32)
    def draw_buttons(self,ctx,ui):
        row=ui.row(align=True);row.label(text='原图 + %d 张'%len(self.colors) if self.colors else '使用原底色',icon='IMAGE_DATA')
        color_button(row,self,'ADD','ADD',text='添加配色 PNG')
        if not self.colors:return
        ui.prop(self,'caption');draw_key(ui,self,'modifier','hotkey','配色键')
        shared=[x for x in self.id_data.nodes if x.bl_idname==MI and x.get('scope')==self.get('scope') and x.colors and shortcut(x)==shortcut(self)]
        if len(shared)>1:
            line=ui.row();line.alert=len({len(x.colors) for x in shared})>1
            line.label(text=f'同键配色 · {len(shared)} 个实例 · 本实例 {1+len(self.colors)} 档',icon='LINKED')
        if self.get('back_file'):
            ui.label(text='正反面同步 · 原图分别还原',icon='LINKED')
            ui.label(text='正  ·  '+self.get('base_file','原底色'),icon='LOCKED')
            ui.label(text='背  ·  '+self['back_file'],icon='LOCKED')
        else:ui.label(text='1  ·  '+self.get('base_file','原底色'),icon='LOCKED')
        for i,item in enumerate(self.colors):
            row=ui.row(align=True);row.label(text=f'{i+2}  ·  '+item.filename)
            if i:color_button(row,self,'UP','TRIA_UP',i)
            if i+1<len(self.colors):color_button(row,self,'DOWN','TRIA_DOWN',i)
            color_button(row,self,'REMOVE','X',i)

class SPSwitch(SPBase,bpy.types.Node):
    bl_idname=SW
    bl_label='部件切换'
    bl_icon='EVENT_F7'
    modifier:EnumProperty(name='组合',items=MOD_ITEMS,default='NONE')
    hotkey:EnumProperty(name='快捷键',items=KEY_ITEMS,default='F7')
    caption:StringProperty(name='按钮',default='',maxlen=40,description='留空时使用部件名或部件切换')
    def init(self,ctx):
        self.width=210;self.use_custom_color=True;self.color=(.36,.23,.10)
        board.create_routes(self)
        self.modifier,self.hotkey=available(self.id_data,self,[(m,k) for m in MODIFIERS for k in KEYS])
    def draw_label(self):
        return self.bl_label
    def draw_buttons(self,ctx,ui):
        ui.prop(self,'caption');draw_key(ui,self,'modifier','hotkey')
        linked=input_links(self)
        if linked:
            ui.label(text=f'从上到下 {len(linked)} 档，再全关')
            ui.label(text='首档  '+display(linked[0].from_node),icon='RADIOBUT_ON')


class SPMaterialGroup(SPBase,bpy.types.Node):
    bl_idname=GROUP
    bl_label='材质组'
    bl_icon='NODETREE'
    caption:StringProperty(name='组名',default='材质组',maxlen=40)

    def init(self,ctx):
        self.width=218;self.use_custom_color=True;self.color=(.19,.32,.36)
        board.create_routes(self)

    def draw_buttons(self,ctx,ui):
        ui.prop(self,'caption')

def add_link(tree,source,target):
    require(source.id_data==tree and target.id_data==tree,'两个节点不在同一张角色蓝图内')
    require(source.outputs,'此节点没有可连接的输出')
    pin=board.output_for(source,target)
    board.validate_route(source,pin,target)
    board.connect(source,target)
    if any(link.to_node==target for link in pin.links):return
    require(not pin.is_linked,'该插口已有连接，请先断开旧线 '+(source.label or source.name))
    spare=ensure_inputs(target)
    tree.links.new(pin,spare)
    ensure_inputs(target)

def materials(obj,meta):
    base={x['id']:x for x in meta['slots']};result={};seen=set()
    if board.numbered(obj):
        # A state preview only needs known native slots. Never assign a custom
        # identity or package owner to a material on a separated piece.
        for i,slot in enumerate(obj.material_slots):
            m=slot.material
            uid=m.get('sp_uid') if m else None
            if uid in base and obj.get('sp_base_'+uid,m)==m:
                result[uid]=(i,m)
        return result
    # A copied material inherits all ID properties. Preserve the pre-existing
    # node binding even if the copy was moved ahead of the original in Blender.
    tree=obj.get('sp_tree')
    known={n.get('uid'):n.get('material_ref') for n in tree.nodes if n.bl_idname==MAT and n.get('scope')==obj['sp_id'] and n.get('material_ref')} if tree else {}
    present={ms.material for ms in obj.material_slots if ms.material}
    for i,ms in enumerate(obj.material_slots):
        m=ms.material
        if not m:continue
        owner=m.get('sp_mesh_package')
        require(not owner or owner==meta['package'],'禁止跨部件共用材质球 '+m.name+' · 来自 '+str(owner).split('/')[-1])
        require(not m.get('sp_uid') or m.get('sp_uid') in base,'原始材质球不属于该网格 '+m.name)
        if not owner and not m.library:m['sp_mesh_package']=meta['package']
        require(m.as_pointer() not in seen,'同一材质球被重复放入材质槽，请移除重复项或复制为独立材质球')
        seen.add(m.as_pointer());uid=m.get('sp_uid');ref=base.get(uid)
        if ref and obj.get('sp_base_'+uid,m)==m and uid not in result:
            if 'sp_base_'+uid not in obj:obj['sp_base_'+uid]=m
            result[uid]=(i,m);continue
        uid=m.get('sp_part')
        if not uid or uid in result or uid in base or (known.get(uid) in present and known[uid]!=m):
            require(not m.library,'请先将外链材质球本地化')
            uid=uuid.uuid4().hex;m['sp_part']=uid
        result[uid]=(i,m)
    return result

def ensure_inputs(node):
    spare=[s for s in node.inputs if not s.name.startswith('原槽 ') and not s.is_linked]
    if not spare:
        if node.bl_idname in (SW,GROUP):return board.new_control_input(node)
        return node.inputs.new('NodeSocketShader','材质分配')
    for s in spare[1:]:node.inputs.remove(s)
    return spare[0]

def sync(obj):
    if board.numbered(obj):
        main=board.material_owner(obj)
        if main is None:
            return obj.get('sp_tree'),{},{},{}
        obj=main
    meta=json.loads(obj['sp_origin']);tree=obj.get('sp_tree');refs={s['id']:s for s in meta['slots']}
    tree,frame=board.attach(obj,meta);scope=obj['sp_id']
    board.upgrade_routes(tree)
    # Separate (P) copies the shared scope. A sleeve may have had its unused
    # slots stripped: keep material nodes that still live on another piece.
    retained=set()
    known={n.get('material_ref') for n in tree.nodes if n.get('scope')==scope and n.bl_idname==MAT and n.get('material_ref')}
    for sibling in bpy.context.scene.objects:
        if (sibling!=obj and sibling.type=='MESH' and sibling.get('sp_id')==scope
                and sibling.get('sp_tree')==tree and sibling.find_armature()==obj.find_armature()):
            # Read only existing, already linked material identities for retention.
            # New or copied materials on a numbered object cannot create a node.
            retained.update(s.material.get('sp_part') for s in sibling.material_slots if s.material in known)
    actual=materials(obj,meta);instances={};nodes={};paths=list(dict.fromkeys(r['material_path'] for r in refs.values()))
    for n in list(tree.nodes):
        if n.get('scope')!=scope:continue
        if n.bl_idname==MI:
            k=n.get('path')
            if k not in paths or k in instances:tree.nodes.remove(n)
            else:instances[k]=n
        elif n.bl_idname==MAT:
            k=n.get('uid')
            if (k not in refs and k not in actual and k not in retained) or k in nodes:tree.nodes.remove(n)
            else:nodes[k]=n
    for i,path in enumerate(paths):
        if path not in instances:
            n=instances[path]=tree.nodes.new(MI);board.mark(n,frame);n.select=False;n['path']=path;board.place(n,frame,300,260-225*i)
        n=instances[path];title=path.rsplit('/',1)[-1] or '路径缺失'
        if n.label!=title:n.label=title
    keys=list(refs)+[k for k in actual if k not in refs]
    for i,uid in enumerate(keys):
        locked=uid in refs;ref=refs.get(uid);m=actual.get(uid,(None,None))[1]
        title=('%.2d  ·  '%i+ref['name']) if locked else m.name
        if uid not in nodes:
            n=nodes[uid]=tree.nodes.new(MAT);board.mark(n,frame);n.select=False;n['uid']=uid;board.place(n,frame,-460,260-i*146)
            n.color=(.17,.23,.32) if locked else (.20,.30,.47)
        n=nodes[uid]
        if n.label!=title:n.label=title
        if n.get('locked')!=locked:n['locked']=locked
        if group_socket(n).enabled==locked:group_socket(n).enabled=not locked
        if n.get('missing')!=(not m):n['missing']=not m
        if not locked and n.get('material_ref')!=m:n['material_ref']=m
        if locked:
            if n.get('original_name')!=ref['name']:n['original_name']=ref['name']
            if n.get('target_name')!=ref['material_path'].rsplit('/',1)[-1]:n['target_name']=ref['material_path'].rsplit('/',1)[-1]
            target=instances[ref['material_path']];port='原槽 '+str(i)
            # Blender 5 skips disabled sockets during name lookup. Prefer the
            # existing wire, including for files with old duplicate sockets.
            pin=n.outputs[0];linked=list(pin.links)
            sock=next((l.to_socket for l in linked if l.to_node==target and l.to_socket.name.startswith('原槽 ')),None)
            if sock is None:sock=next((s for s in target.inputs if s.name==port and not s.is_linked),None)
            if sock is None:sock=target.inputs.new('NodeSocketShader',port)
            if sock.name!=port:sock.name=port
            if len(linked)!=1 or linked[0].to_socket!=sock or linked[0].is_muted:
                for l in linked:tree.links.remove(l)
                tree.links.new(pin,sock)
            if pin.enabled:pin.enabled=False
            if sock.enabled:sock.enabled=False
            if n.mute:n.mute=False
    # Older .blends have one unused hidden socket per timer tick. Never
    # remove a linked socket, or a custom input. Clean just the current part.
    restored=False
    for n in instances.values():
        live={l.to_socket for l in tree.links if l.to_node==n}
        old=[s for s in n.inputs if s.name.startswith('原槽 ') and s not in live]
        for s in reversed(old):n.inputs.remove(s)
        if old:restored=True
    if restored:board.compact_legacy(instances.values())
    for n in tree.nodes:
        if n.bl_idname==MI:
            for pin in n.inputs:
                if not pin.name.startswith('原槽 ') and pin.name!='材质分配':pin.name='材质分配'
        if n.bl_idname in (MI,SW,GROUP):ensure_inputs(n)
    return tree,actual,nodes,instances

def compile_slots(obj,meta):
    require(not board.numbered(obj),'请以不带 .001 等数字后缀的原网格为活动对象，Ctrl+J 合并分离件后导出')
    tree,actual,nodes,instances=sync(obj)
    board.validate_links(tree);scope=obj['sp_id']
    branches=PartGraph(tree,scope)
    base={r['id']:r for r in meta['slots']};slots=[];part_slots={};counts={}
    for f in obj.data.polygons:counts[f.material_index]=counts.get(f.material_index,0)+len(f.vertices)-2
    require(not (counts.keys()-{i for i,m in actual.values()}),'有面分配到空材质槽，请给这些面指定材质球')
    for uid,ref in base.items():
        i,m=actual.get(uid,(None,None));count=counts.get(i,0)
        if m:require(m.get('sp_material_path')==ref['material_path'] and m.get('sp_slot_name')==ref['name'],'原槽绑定被修改 '+ref['name'])
        require(nodes[uid].outputs[0].links[0].to_node==instances[ref['material_path']],'原始绑定损坏')
        slots.append(dict(slot=ref['name'],material=ref['material_path'],source_index=i,placeholder=not count,tris=count or 1,uid=uid))
    original_by_mi={}
    for slot in slots:original_by_mi.setdefault(slot['material'],{})[slot['uid']]=slot
    # Creation order in the graph remains stable when Blender reorders slots.
    parts=[n for n in tree.nodes if n.bl_idname==MAT and n.get('scope')==scope and n.get('uid') not in base]
    for node in parts:
        uid=node['uid']
        require(uid in actual,'材质仍在其他分离件上，请合并到原网格后导出 · '+node.label)
        i,m=actual[uid];count=counts.get(i,0)
        if not count:continue
        wires=list(node.outputs[0].links)
        require(len(wires)==1 and not node.mute and not wires[0].is_muted and wires[0].is_valid,
                '请把「'+m.name+'」的绿色材质分配直接连到一个原材质实例')
        target=wires[0].to_node
        require(target.bl_idname==MI and not target.mute and instances.get(target.get('path'))==target,
                '请检查「'+m.name+'」的原材质实例绑定')
        if node not in branches.controlled:
            # A directly linked part is an editing convenience. Keep it on
            # the original section so it receives the game's native material,
            # visibility and per-slot parameters even with no panel running.
            choices=original_by_mi.get(target['path'],{})
            require(choices,'直连的材质实例没有原始槽 '+m.name)
            dest=next(iter(choices.values())) if len(choices)==1 else choices.get(_slot_origin(m))
            require(dest,'多个原槽共用材质实例，请在自定义材质球节点选择归属原槽 · '+m.name)
            dest.setdefault('direct',[]).append(dict(source_index=i,title=m.name,uid=uid,tris=count))
            dest['tris']=(0 if dest['placeholder'] else dest['tris'])+count
            dest['placeholder']=False
            continue
        slot_index=len(slots)
        part_slots[node]=[slot_index]
        added=dict(slot='SP_P'+uid[:14]+'X',title=m.name,material=target['path'],source_index=i,placeholder=False,tris=count,uid=uid)
        # Preserve the exact source independently of the current Blender slot order.
        # A controlled slot still belongs to its switch. It must not also be mirrored.
        origin=base.get(_slot_origin(m))
        choices=original_by_mi.get(target['path'],{})
        if origin is not None:
            added['visibility_source_index']=origin['index']
        elif len(choices)==1:
            added['visibility_source_index']=base[next(iter(choices))]['index']
        slots.append(added)
    for i,s in enumerate(slots):s['import_name']=f'SPF_{i:03d}X'
    controls=branches.controls(part_slots,shortcut)
    for path in original_by_mi:
        n=instances[path]
        if not n.colors:continue
        layout=meta['layout'];original,params,back,aliases=color_binding(layout,path);folder=local(layout,original,'.png').parent
        require(not n.mute,'配色实例已静音 '+n.label)
        require(n.get('base_file')==original.split('/')[-1]+'.png','原底色路径已变化，请重新添加配色')
        if 'back_file' in n:require(n['back_file']==(back.split('/')[-1]+'.png' if back else ''),'背面底色已变化，请重新添加配色')
        images=[original]+[color_file(layout,original,folder/x.filename) for x in n.colors]
        require(len(images)==len({x.lower() for x in images}),'配色与原图或其他配色重复 '+n.label)
        key=shortcut(n)
        color=dict(kind='texture',key=key,label=n.caption.strip() or '配色 '+path.split('/')[-1].split('_C_')[-1],
            slots=[i for i,s in enumerate(meta['slots']) if s['material_path']==path],material=path,parameters=params,images=images)
        if aliases:color.update(back_original=back,back_parameters=aliases)
        controls.append(color)
    control_groups(controls,panel(tree))
    require(len(set(x['slot'].lower() for x in slots))==len(slots),'重复槽名')
    return slots,controls,panel(tree)

class SP_OT_open_graph(bpy.types.Operator):
    bl_idname='spforge.open_graph';bl_label='打开角色蓝图 · 独立窗口'
    def execute(self,ctx):
        try:
            obj=board.require_material_owner(ctx.active_object,ctx.scene);warning=observe(obj,force=True);tree=sync(obj)[0]
            if warning:self.report({'WARNING'},obj.name+' · '+warning)
            for peer in board.members(ctx.scene,obj['sp_root']):
                if peer!=obj and not board.numbered(peer):
                    warning=observe(peer,force=True);sync(peer)
                    if warning:self.report({'WARNING'},peer.name+' · '+warning)
            board.validate_links(tree,repair=True)
            if not board.open_window(ctx,tree):self.report({'INFO'},'角色蓝图已在独立窗口打开')
            return {'FINISHED'}
        except Exception as e:self.report({'ERROR'},str(e));return {'CANCELLED'}

class SP_OT_layout(bpy.types.Operator):
    bl_idname='spforge.layout';bl_label='整理分区';bl_options={'UNDO'}
    def execute(self,ctx):
        tree=ctx.space_data.edit_tree;board.arrange(tree)
        if 'wire_notice' in tree:del tree['wire_notice']
        board.zoom(ctx);return {'FINISHED'}

class SP_OT_focus(bpy.types.Operator):
    bl_idname='spforge.focus';bl_label='定位部件'
    scope:StringProperty()
    def execute(self,ctx):
        tree=ctx.space_data.edit_tree
        for n in tree.nodes:n.select=(n.get('scope')==self.scope)
        board.zoom(ctx,True)
        for n in tree.nodes:n.select=False
        return {'FINISHED'}

class SP_OT_regions(bpy.types.Menu):
    bl_idname='SPFORGE_MT_regions';bl_label='定位部件'
    def draw(self,ctx):
        for n in ctx.space_data.edit_tree.nodes:
            if n.bl_idname=='NodeFrame' and n.get('scope'):
                self.layout.operator('spforge.focus',text=n.label,icon='MESH_DATA').scope=n['scope']


def graph_editor(ctx):
    tree=getattr(ctx.space_data,'edit_tree',None)
    return tree is not None and tree.bl_idname==TREE


def activate_node(tree,node):
    for n in tree.nodes:n.select=(n==node)
    tree.nodes.active=node


def place_after(node,selected):
    node.location_absolute=(max(n.location_absolute.x+n.width for n in selected)+60,
                            max(n.location_absolute.y for n in selected))


def wrap_selection(ctx,kind):
    tree=ctx.space_data.edit_tree
    board.upgrade_routes(tree)
    parts=[n for n in tree.nodes if n.select and n.bl_idname in board.NODE_TYPES]
    require(all(n.bl_idname in (MAT,SW,GROUP) and not n.get('locked') for n in parts),
            '请选择自定义材质球、开关或材质组')
    obj=ctx.active_object
    scope=parts[0].get('scope') if parts else (obj.get('sp_id') if obj and obj.get('sp_tree')==tree else None)
    require(scope and all(n.get('scope')==scope for n in parts),'请选择同一网格中的节点')
    frame=board.frame_for(tree,scope)
    require(frame is not None,'找不到当前网格的蓝图分区')
    # Splice into the first occupied parent input, leaving unrelated wires in place.
    branch=[l for n in parts for l in group_socket(n).links]
    parents={l.to_node for l in branch}
    require(len(parents)<=1 and not parents.intersection(parts),'请选同一层的部件，或先断开通往其他分支的连线')
    target=next(iter(parents),None)
    pins=list(target.inputs) if target else []
    order={l.from_node:pins.index(l.to_socket) for l in branch}
    parts.sort(key=lambda n:(order.get(n,len(pins)),-n.location_absolute.y,n.location_absolute.x,n.name))
    destination=pins[min(order.values())] if order else None
    # Only change the visibility branch. Materials may use different instances.
    removed=[]
    node=tree.nodes.new(kind)
    try:
        board.mark(node,frame)
        if kind==GROUP:
            used={n.caption.strip() for n in tree.nodes if n!=node and n.bl_idname==GROUP and n.get('scope')==scope}
            node.caption=next(f'材质组 {i}' for i in range(1,len(used)+2) if f'材质组 {i}' not in used)
        elif len(parts)==1:node.caption=display(parts[0])
        if parts:place_after(node,parts)
        else:node.location_absolute=ctx.space_data.cursor_location
        for l in branch:
            removed.append((l.from_socket,l.to_socket))
            tree.links.remove(l)
        for n in parts:add_link(tree,n,node)
        if target:
            tree.links.new(node.outputs[0],destination)
        activate_node(tree,node)
        return {'FINISHED'}
    except Exception:
        tree.nodes.remove(node)
        for pin,socket in removed:
            if not pin.is_linked and not socket.is_linked:tree.links.new(pin,socket)
        raise


class SP_OT_add_material_group(bpy.types.Operator):
    bl_idname='spforge.add_material_group';bl_label='添加材质组';bl_options={'UNDO'}
    bl_description='组合材质球、开关或组，同一组内的部件同时显示，已有开关保持独立'
    @classmethod
    def poll(cls,ctx):return graph_editor(ctx)
    def execute(self,ctx):
        try:return wrap_selection(ctx,GROUP)
        except (RuntimeError,ValueError) as exc:
            self.report({'ERROR'},str(exc));return {'CANCELLED'}


class SP_OT_toggle(bpy.types.Operator):
    bl_idname='spforge.add_switch';bl_label='插入切换键';bl_options={'UNDO'}
    bl_description='材质球、开关和组可以混接。按插口从上到下切换，末档全关'
    @classmethod
    def poll(cls,ctx):return graph_editor(ctx)
    def execute(self,ctx):
        try:return wrap_selection(ctx,SW)
        except (RuntimeError,ValueError) as exc:
            self.report({'ERROR'},str(exc));return {'CANCELLED'}


def header(self,ctx):
    space=ctx.space_data
    if space.tree_type!=TREE:return
    row=self.layout.row(align=True);row.menu('SPFORGE_MT_regions',text='定位',icon='VIEWZOOM');row.operator('spforge.layout',icon='NODETREE')
    row.operator('spforge.add_material_group',icon='NODETREE');row.operator('spforge.add_switch',icon='ADD')
    if space.edit_tree:
        draw_key(row,space.edit_tree,'panel_mod','panel_key','面板')
        if space.edit_tree.get('wire_notice'):row.label(text=space.edit_tree['wire_notice'],icon='ERROR')
        obj=ctx.active_object
        if obj and obj.get('sp_tree')==space.edit_tree:
            warning=warning_for(obj)
            if warning:row.label(text=warning,icon='ERROR')

def menu(self,ctx):
    if ctx.space_data.tree_type==TREE:
        self.layout.operator('spforge.add_material_group',icon='NODETREE')
        self.layout.operator('spforge.add_switch',icon='ADD')

def refresh():
    watched=set()
    metadata_changed=False

    def sync_visible(obj):
        nonlocal metadata_changed
        if not board.numbered(obj) and obj.as_pointer() not in watched:
            watched.add(obj.as_pointer())
            prior_manifest=obj.get('sp_manifest_digest')
            prior_warning=warning_for(obj)
            warning=observe(obj)
            metadata_changed |= prior_warning != warning or prior_manifest != obj.get('sp_manifest_digest')
            sync(obj)

    obj=getattr(bpy.context,'active_object',None)
    if obj and obj.type=='MESH' and 'sp_manifest_digest' in obj and obj.mode=='OBJECT' and not obj.library:
        try:
            main=board.material_owner(obj)
            if main and main.mode=='OBJECT':sync_visible(main)
        except (ValueError,RuntimeError,TypeError,AttributeError,KeyError,ReferenceError):pass
    for win in bpy.context.window_manager.windows:
        for a in win.screen.areas:
            if a.type!='NODE_EDITOR':continue
            space=a.spaces.active;tree=space.edit_tree
            if space.tree_type!=TREE or not tree:continue
            try:
                for peer in board.members(win.scene,tree.get('hero_root')):
                    if peer.mode=='OBJECT' and peer.get('sp_tree')==tree:sync_visible(peer)
                if board.validate_links(tree,repair=True):a.tag_redraw()
            except (ValueError,RuntimeError,TypeError,AttributeError,KeyError,ReferenceError):pass
    forget_unwatched(watched)
    if metadata_changed:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type in ('VIEW_3D','NODE_EDITOR'):area.tag_redraw()
    return .55

CLASSES=(SPColor,SPColorEdit,SPForgeTree,SPChooseSlot,SPDirectSlotMenu,SPMaterial,SPInstance,SPSwitch,SPMaterialGroup,SP_OT_open_graph,SP_OT_layout,SP_OT_focus,SP_OT_regions,SP_OT_add_material_group,SP_OT_toggle)
