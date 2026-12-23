# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender UI panel and operators for standalone bone-driven shape keys (SP_MB_*)."""
from __future__ import annotations

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    IntProperty,
    StringProperty,
)

from . import graph, morphs


class SPMorphItem(bpy.types.PropertyGroup):
    key_name: StringProperty(name='形态键')
    mode: EnumProperty(
        name='模式',
        items=(
            ('BAKE', '静态烘焙（默认）', '导出时按当前值烘焙到网格，不生成辅助形态骨'),
            ('MANUAL', '手动滑块', '在游戏内面板生成 0..1 滑块并存档'),
            ('FOLLOW', '随部件联动', '自动跟随指定材质槽或切换控件的显隐状态'),
            ('ANIMATED', '循环动画', '游戏内自动 0..1 往复循环，带速度滑块与播放/暂停开关'),
        ),
        default='BAKE',
    )
    label: StringProperty(name='面板名称', default='', maxlen=40, description='留空时自动使用形态键名称')
    default_value: FloatProperty(name='初始值', min=0.0, max=1.0, default=0.0, subtype='FACTOR')
    group: StringProperty(name='联动组名', default='', maxlen=40, description='同名组共享同一个滑块或播放控制')
    group_mode: EnumProperty(
        name='组模式',
        items=(
            ('SYNC', '同步', '组内所有形态键共用同一滑块值'),
            ('SEQUENCE', '顺序分段', '按 0..1 区间均匀分段依次驱动各形态键'),
        ),
        default='SYNC',
    )
    order: IntProperty(name='分段序号', min=0, max=31, default=0)
    speed: FloatProperty(name='速度', min=0.1, max=2.0, default=0.75)
    playing: BoolProperty(name='默认播放', default=True)
    follow_slot: StringProperty(name='跟随材质槽', default='', description='填写材质球名或原槽名，自动跟随其开关显隐')
    follow_control: StringProperty(name='跟随控件热键', default='', description='可选：填写开关快捷键（如 F7 / Ctrl+1）或按钮名')
    follow_choice: IntProperty(name='跟随档位', min=-1, max=31, default=-1, description='-1 表示普通开关开启或服装组首档，>=0 表示服装组指定档位')
    invert: BoolProperty(name='反向跟随', default=False)
    condition_slot: StringProperty(name='生效材质槽', default='', description='可选：仅当指定材质槽可见时启用该形态')
    condition_control: StringProperty(name='生效控件热键', default='', description='可选：仅当指定开关/服装组处于对应档位时启用该形态')
    condition_choice: IntProperty(name='生效档位', min=-1, max=31, default=-1)
    condition_invert: BoolProperty(name='反向条件', default=False)


class SPFORGE_OT_morph_sync(bpy.types.Operator):
    bl_idname = 'spforge.morph_sync'
    bl_label = '同步相对形态键'
    bl_description = '读取当前网格的相对形态键列表并保留已有配置'
    bl_options = {'UNDO'}

    @classmethod
    def poll(cls, ctx):
        obj = ctx.active_object
        return bool(obj and obj.type == 'MESH' and 'sp_origin' in obj)

    def execute(self, ctx):
        obj = ctx.active_object
        count = morphs.sync_object_morphs(obj)
        self.report({'INFO'}, f'已同步 {count} 个相对形态键')
        return {'FINISHED'}


class SPFORGE_OT_morph_pick_slot(bpy.types.Operator):
    bl_idname = 'spforge.morph_pick_slot'
    bl_label = '选择材质槽'
    bl_options = {'UNDO', 'INTERNAL'}
    target_field: StringProperty(default='follow_slot')
    slot_name: StringProperty(default='')

    def execute(self, ctx):
        obj = ctx.active_object
        if not obj or not 0 <= obj.sp_morph_index < len(obj.sp_morphs):
            return {'CANCELLED'}
        setattr(obj.sp_morphs[obj.sp_morph_index], self.target_field, self.slot_name)
        return {'FINISHED'}


class SPFORGE_OT_morph_pick_control(bpy.types.Operator):
    bl_idname = 'spforge.morph_pick_control'
    bl_label = '选择开关控件'
    bl_options = {'UNDO', 'INTERNAL'}
    target_field: StringProperty(default='follow_control')
    control_key: StringProperty(default='')

    def execute(self, ctx):
        obj = ctx.active_object
        if not obj or not 0 <= obj.sp_morph_index < len(obj.sp_morphs):
            return {'CANCELLED'}
        setattr(obj.sp_morphs[obj.sp_morph_index], self.target_field, self.control_key)
        return {'FINISHED'}


class SPFORGE_MT_morph_slots(bpy.types.Menu):
    bl_idname = 'SPFORGE_MT_morph_slots'
    bl_label = '选择材质槽'

    def draw(self, ctx):
        obj = ctx.active_object
        field = getattr(ctx, 'sp_morph_target_field', 'follow_slot')
        if not obj or obj.type != 'MESH':
            return
        op = self.layout.operator('spforge.morph_pick_slot', text='（清空）', icon='X')
        op.target_field = field
        op.slot_name = ''
        for ms in obj.material_slots:
            if ms.material:
                op = self.layout.operator('spforge.morph_pick_slot', text=ms.material.name, icon='MATERIAL')
                op.target_field = field
                op.slot_name = ms.material.name


class SPFORGE_MT_morph_controls(bpy.types.Menu):
    bl_idname = 'SPFORGE_MT_morph_controls'
    bl_label = '选择开关控件'

    def draw(self, ctx):
        obj = ctx.active_object
        field = getattr(ctx, 'sp_morph_target_field', 'follow_control')
        tree = obj.get('sp_tree') if obj and obj.type == 'MESH' else None
        op = self.layout.operator('spforge.morph_pick_control', text='（清空）', icon='X')
        op.target_field = field
        op.control_key = ''
        if not tree:
            return
        for node in tree.nodes:
            if node.bl_idname == graph.SW:
                key = graph.shortcut(node)
                label = f'{key} · {node.caption}' if node.caption else key
                op = self.layout.operator('spforge.morph_pick_control', text=label, icon='EVENT_F7')
                op.target_field = field
                op.control_key = key


class SPFORGE_UL_morphs(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        badges = {'BAKE': '烘焙', 'MANUAL': '滑块', 'FOLLOW': '联动', 'ANIMATED': '动画'}
        row = layout.row(align=True)
        row.label(text=item.key_name, icon='SHAPEKEY_DATA')
        row.label(text=badges.get(item.mode, item.mode))


class SPFORGE_PT_morphs(bpy.types.Panel):
    bl_idname = 'SPFORGE_PT_morphs'
    bl_label = '形态键（骨骼驱动）'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'SP 模组'
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, ctx):
        obj = ctx.active_object
        return bool(obj and obj.type == 'MESH' and 'sp_origin' in obj and not graph.board.numbered(obj))

    def draw(self, ctx):
        ui = self.layout
        obj = ctx.active_object
        keys = obj.data.shape_keys
        top = ui.row(align=True)
        top.operator('spforge.morph_sync', icon='FILE_REFRESH')
        if not keys or len(keys.key_blocks) <= 1:
            ui.label(text='当前网格没有相对形态键', icon='INFO')
            return
        if not keys.use_relative:
            ui.label(text='仅支持相对形态键（Relative）', icon='ERROR')
            return
        if not obj.sp_morphs:
            ui.label(text='点击同步后可配置动态形态键', icon='INFO')
            return
        ui.template_list('SPFORGE_UL_morphs', '', obj, 'sp_morphs', obj, 'sp_morph_index', rows=4)
        idx = obj.sp_morph_index
        if not 0 <= idx < len(obj.sp_morphs):
            return
        item = obj.sp_morphs[idx]
        box = ui.box()
        box.prop(item, 'mode')
        if item.mode == 'BAKE':
            box.label(text='按当前数值静态烘焙，不生成辅助形态骨', icon='INFO')
            return
        box.prop(item, 'label')
        if item.mode == 'MANUAL':
            box.prop(item, 'default_value', slider=True)
        elif item.mode == 'ANIMATED':
            box.prop(item, 'speed', slider=True)
            box.prop(item, 'playing')
        elif item.mode == 'FOLLOW':
            row = box.row(align=True)
            row.prop(item, 'follow_slot')
            row.context_pointer_set('sp_morph_target_field', 'follow_slot')
            row.menu(SPFORGE_MT_morph_slots.bl_idname, text='', icon='DOWNARROW_HLT')
            row = box.row(align=True)
            row.prop(item, 'follow_control')
            row.context_pointer_set('sp_morph_target_field', 'follow_control')
            row.menu(SPFORGE_MT_morph_controls.bl_idname, text='', icon='DOWNARROW_HLT')
            if item.follow_control:
                box.prop(item, 'follow_choice')
            box.prop(item, 'invert')
        if item.mode in ('MANUAL', 'ANIMATED'):
            box.prop(item, 'group')
            if item.group.strip():
                box.prop(item, 'group_mode')
                if item.group_mode == 'SEQUENCE':
                    box.prop(item, 'order')
        cond = box.box()
        cond.label(text='生效条件（可选）', icon='FILTER')
        row = cond.row(align=True)
        row.prop(item, 'condition_slot')
        row.context_pointer_set('sp_morph_target_field', 'condition_slot')
        row.menu(SPFORGE_MT_morph_slots.bl_idname, text='', icon='DOWNARROW_HLT')
        row = cond.row(align=True)
        row.prop(item, 'condition_control')
        row.context_pointer_set('sp_morph_target_field', 'condition_control')
        row.menu(SPFORGE_MT_morph_controls.bl_idname, text='', icon='DOWNARROW_HLT')
        if item.condition_control:
            cond.prop(item, 'condition_choice')
        if item.condition_slot or item.condition_control:
            cond.prop(item, 'condition_invert')
        ui.label(text='导出为 SP_MB_* 辅助骨 · 0 原生 MorphTarget', icon='BONE_DATA')


CLASSES = (
    SPMorphItem,
    SPFORGE_OT_morph_sync,
    SPFORGE_OT_morph_pick_slot,
    SPFORGE_OT_morph_pick_control,
    SPFORGE_MT_morph_slots,
    SPFORGE_MT_morph_controls,
    SPFORGE_UL_morphs,
    SPFORGE_PT_morphs,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Object.sp_morphs = CollectionProperty(type=SPMorphItem)
    bpy.types.Object.sp_morph_index = IntProperty(default=0)


def unregister():
    del bpy.types.Object.sp_morph_index
    del bpy.types.Object.sp_morphs
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
