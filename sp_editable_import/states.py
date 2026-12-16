# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional view-only selectors for the two inspected source files."""
import json
import bpy
from bpy.props import StringProperty

NORMAL={"Body01_A01","Body01_A02","Body01_B01","Body01_B02","Body01_C01_NoTex","Skin01_A01"}
COMBAT={"Body01_A02","Body01_B01","Body01_B02","Body01_C02_NoTex","Equip01_A","Skin01_A02"}
PREVIEW="SP · 显隐预览（勿应用）"
TESTKEY="SP · 披风延长 6 cm"


def update_view(obj,state,cloak=True):
    meta=json.loads(obj["sp_origin"])
    if not meta.get("profile") or state not in ('NORMAL','COMBAT','ALL'):
        raise ValueError("没有已核对的状态配置")
    if state=='COMBAT' and 'State01_' in meta['name']:
        raise ValueError('该变体只记录了巡游组')
    slots=meta["slots"]
    from .graph import materials
    current=materials(obj,meta)
    visible=NORMAL if state=='NORMAL' else COMBAT
    excluded=[current[slot['id']][1] for slot in slots if slot['id'] in current and
              state!='ALL' and slot['name'] not in visible]
    if not cloak:
        extra=[s.material for s in obj.material_slots if s.material and s.material.get('sp_cloak')]
        if len(extra)!=1:
            raise ValueError("没有找到独立的披风试验槽")
        excluded+=extra
    old=next((m for m in obj.modifiers if m.type=='NODES' and m.node_group and
              m.node_group.get('sp_preview_for')==obj.get('sp_id')),None)
    if excluded:
        tree=bpy.data.node_groups.new(PREVIEW,'GeometryNodeTree')
        try:
            tree['sp_preview_for']=obj['sp_id']
            tree.interface.new_socket(name="Geometry",in_out='INPUT',socket_type='NodeSocketGeometry')
            tree.interface.new_socket(name="Geometry",in_out='OUTPUT',socket_type='NodeSocketGeometry')
            inp=tree.nodes.new("NodeGroupInput")
            out=tree.nodes.new("NodeGroupOutput")
            inp.location=(-360,260)
            out.location=(520,260)
            mask=None
            for i,mat in enumerate(excluded):
                sel=tree.nodes.new("GeometryNodeMaterialSelection")
                sel.location=(-230*len(excluded),-180*i)
                sel.label=mat.name
                sel.inputs[0].default_value=mat
                if mask is None:
                    mask=sel.outputs["Selection"]
                else:
                    union=tree.nodes.new("FunctionNodeBooleanMath")
                    union.operation='OR'
                    union.location=(-230*(len(excluded)-i),-110*i)
                    tree.links.new(mask,union.inputs[0])
                    tree.links.new(sel.outputs["Selection"],union.inputs[1])
                    mask=union.outputs[0]
            hide=tree.nodes.new("GeometryNodeDeleteGeometry")
            hide.domain='FACE'
            hide.mode='ALL'
            hide.location=(50,260)
            tree.links.new(inp.outputs[0],hide.inputs["Geometry"])
            tree.links.new(mask,hide.inputs["Selection"])
            tree.links.new(hide.outputs["Geometry"],out.inputs[0])
        except Exception:
            bpy.data.node_groups.remove(tree)
            raise
        mod=old if old else obj.modifiers.new(PREVIEW,'NODES')
        prev=mod.node_group
        mod.node_group=tree
        mod.show_in_editmode=False
        mod.show_viewport=True
        mod.show_render=True
        mod.show_expanded=False
        if prev and not prev.users:
            bpy.data.node_groups.remove(prev)
    elif old:
        prev=old.node_group
        obj.modifiers.remove(old)
        if not prev.users:
            bpy.data.node_groups.remove(prev)
    obj["sp_view"]=state
    obj["sp_view_cloak"]=cloak
    obj.update_tag()


def change_trial(ctx,obj,variant):
    matches=[o for o in ctx.scene.objects if o.type=='MESH' and
             o.get("sp_trial_pair") and o.get("sp_trial_pair")==obj.get("sp_trial_pair")]
    targets=[o for o in matches if o.get("sp_trial")==variant]
    if len(targets)!=1 or len(matches)!=2:
        raise ValueError("找不到完整对照组")
    target=targets[0]
    update_view(target,obj.get("sp_view","NORMAL"),True)
    if obj.data.shape_keys and target.data.shape_keys:
        source=obj.data.shape_keys.key_blocks.get(TESTKEY)
        dest=target.data.shape_keys.key_blocks.get(TESTKEY)
        if source and dest:
            dest.value=source.value
    for o in matches:
        o.hide_set(o!=target)
        o.hide_render=o!=target
        o.select_set(o==target)
    ctx.view_layer.objects.active=target
    ctx.view_layer.update()


class SP_OT_view(bpy.types.Operator):
    bl_idname="spmesh.view_state"
    bl_label="切换 Blender 显示"
    bl_description="仅改变 Blender 预览。全显并显示披风即可移除预览修改器"
    bl_options={'UNDO'}
    action: StringProperty()

    @classmethod
    def poll(cls,ctx):
        return ctx.mode=='OBJECT' and ctx.active_object is not None and 'sp_origin' in ctx.active_object

    def execute(self,ctx):
        obj=ctx.active_object
        try:
            if self.action in ('A','B'):
                change_trial(ctx,obj,self.action)
            elif self.action=='CLOAK':
                update_view(obj,obj.get("sp_view","NORMAL"),not obj.get("sp_view_cloak",True))
            else:
                update_view(obj,self.action,True)
        except (ValueError,KeyError,RuntimeError) as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def draw_state(ui,obj,meta):
    if not meta.get("profile"):
        return
    b=ui.box()
    b.label(text="身体状态 · 仅 Blender 预览",icon='HIDE_OFF')
    if obj.get('sp_trial_pair'):
        row=b.row(align=True)
        for letter,title in [('A','A · 原 9 槽'),('B','B · 加 1 槽')]:
            row.operator('spmesh.view_state',text=title,depress=obj['sp_trial']==letter).action=letter
    row=b.row(align=True)
    variant='State01_' in meta['name']
    for state,title in [('NORMAL','巡游' if variant else '常态'),('COMBAT','战斗'),('ALL','全显')]:
        if state=='COMBAT' and variant:
            continue
        row.operator('spmesh.view_state',text=title,depress=obj.get('sp_view','ALL')==state).action=state
    if obj.get('sp_trial')=='B':
        show=obj.get("sp_view_cloak",True)
        b.operator("spmesh.view_state",text=("隐藏披风" if show else "显示披风"),
                   icon='HIDE_ON' if show else 'HIDE_OFF').action="CLOAK"
    if obj.data.shape_keys:
        key=obj.data.shape_keys.key_blocks.get(TESTKEY)
        if key:
            b.prop(key,'value',text="披风延长 0–6 cm",slider=True)
    if obj.get('sp_view','ALL')!='ALL' or not obj.get('sp_view_cloak',True):
        b.label(text="导出自动忽略预览，勿应用预览修改器",icon='INFO')
