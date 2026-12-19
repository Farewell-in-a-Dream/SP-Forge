# SPDX-License-Identifier: GPL-3.0-or-later
"""Author rigid collision proxies for one physical chain at a time."""
import math
import bpy
import numpy as np
from bpy.props import (BoolProperty,CollectionProperty,FloatProperty,
                       FloatVectorProperty,IntProperty,PointerProperty,StringProperty)
from mathutils import Vector
from . import material_proxy

MAX_SPHERES=8
_handle=None

class SPContactSphere(bpy.types.PropertyGroup):
    bone:StringProperty()
    # Centers in the original bone's local axes, Blender units. Radius in cm.
    center:FloatVectorProperty(size=3)
    radius_cm:FloatProperty(min=0.)

class SPBlocker(bpy.types.PropertyGroup):
    material:PointerProperty(type=bpy.types.Material)
    from_material:BoolProperty(default=False)
    used_faces:IntProperty(default=0)
    total_faces:IntProperty(default=0)
    bone:StringProperty()
    spheres:CollectionProperty(type=SPContactSphere)
    enabled:BoolProperty(name='启用碰撞',default=True)
    margin_mm:FloatProperty(name='外扩（毫米）',default=2.,min=0.,max=100.,precision=1)

def _context(ctx):
    from .physics_ui import _target,_choice
    mesh,rig=_target(ctx)
    if ctx.mode!='OBJECT':
        raise ValueError('请先返回物体模式')
    if not rig.data.is_editable or rig.data.library:
        raise ValueError('骨架数据不可编辑')
    return mesh,rig,_choice(rig)

class SPCollisionPick(bpy.types.Operator):
    bl_idname='spforge.collision_pick_material'
    bl_label='取当前材质'
    bl_description='从当前 Body 或分离件取活动材质球'
    bl_options={'UNDO'}
    def execute(self,ctx):
        try:
            mesh,rig,_=_context(ctx)
            _,objs=material_proxy.parts(ctx,mesh,rig)
            source=ctx.active_object
            if source not in objs or not source.active_material:
                raise ValueError('请先选中 Body 或分离件上的材质球')
            ctx.scene.sp_collision_material=source.active_material
            return {'FINISHED'}
        except (RuntimeError,ValueError) as e:
            self.report({'ERROR'},str(e)[:220])
            return {'CANCELLED'}


class SPCollisionAdd(bpy.types.Operator):
    bl_idname='spforge.collision_add'
    bl_label='生成 / 更新碰撞'
    bl_description='按当前身体上使用该材质的实际面拟合，修改形状后用同一材质更新。不会添加材质槽或改权重'
    bl_options={'REGISTER','UNDO'}
    def execute(self,ctx):
        from .physics_ui import _native,_chain
        try:
            mesh,rig,chain=_context(ctx)
            scene=ctx.scene
            source=scene.sp_collision_material
            if not source:
                raise ValueError('请选择当前 Body 的碰撞材质')
            native=_native(mesh,rig)
            root=_chain(rig,chain.root,native,unbound=True)[0]
            old=next((x for x in chain.colliders if x.from_material and x.material==source),None)
            left=MAX_SPHERES-sum(len(c.spheres) for c in chain.colliders if c!=old)
            if left<1:
                raise ValueError('这条链的 8 个球已用完，请先减少其他碰撞记录的球数')
            driver=scene.sp_collision_driver
            samples,total,used=material_proxy.generate(ctx,mesh,rig,source,native,driver,root,
                                                       min(left,scene.sp_collision_budget))
            # Store only the material identity, bone-local numeric snapshot and
            # diagnostics. Source objects/slot indices are never persisted here.
            item=old if old is not None else chain.colliders.add()
            item.name=source.name
            item.material=source
            item.from_material=True
            item.bone=samples[0][0]
            item.total_faces=total
            item.used_faces=used
            item.margin_mm=scene.sp_collision_margin
            item.spheres.clear()
            enclosed=False
            for bone,(x,y,z,r) in samples:
                s=item.spheres.add()
                s.center=(x*.01,y*.01,z*.01)
                s.radius_cm=r
                s.bone=bone
                if root.parent:
                    dist=(rig.data.bones[bone].matrix_local @ Vector(s.center)-root.head_local).length
                    enclosed|=dist+root.length*.36 < .01*r+.001*(item.margin_mm+chain.contact_mm)
            if enclosed:
                self.report({'WARNING'},'碰撞球包住首节活动范围，建议减小碰撞区域或移开挂点')
            if used<total:
                self.report({'WARNING'},f'有区域未纳入拟合，使用 {used}/{total} 个三角面。请用眼睛图标查看球的位置')
            self.report({'INFO'},f'{source.name} · {len(samples)} 个球 · {len(set(b for b,_ in samples))} 根原骨 · 外扩 {item.margin_mm:.1f} mm')
            return {'FINISHED'}
        except (RuntimeError,ValueError,OSError,np.linalg.LinAlgError,OverflowError,ReferenceError) as e:
            self.report({'ERROR'},str(e)[:220])
            return {'CANCELLED'}


class SPCollisionRemove(bpy.types.Operator):
    bl_idname='spforge.collision_remove'
    bl_label='移除碰撞'
    bl_description='仅删除本链的碰撞数据，保留材质、网格、骨骼和权重'
    bl_options={'REGISTER','UNDO'}
    index:IntProperty(default=-1)
    def execute(self,ctx):
        try:
            _,_,row=_context(ctx)
            if not 0<=self.index<len(row.colliders):
                raise ValueError('请选择已有的碰撞体')
            row.colliders.remove(self.index)
            return {'FINISHED'}
        except ValueError as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}

def export_contacts(row,rig,native,record):
    if not record['enabled']:
        return
    shapes=[]
    for c in row.colliders:
        if not c.enabled:
            continue
        if c.bone not in native or not c.spheres:
            raise ValueError('请重新生成碰撞体 '+c.name+'，原骨或数据已失效')
        for s in c.spheres:
            bone=s.bone or c.bone
            if bone not in native:raise ValueError('碰撞体跟随骨失效 '+bone)
            bind=rig.data.bones[bone].matrix_local
            center=bind @ Vector(s.center)
            radius=s.radius_cm+c.margin_mm*.1
            if s.radius_cm<=0. or not all(map(math.isfinite,(*center,radius))):
                raise ValueError('碰撞参数有误，请重新生成 '+c.name)
            # This FBX path reflects component Y once, and converts meters to cm.
            shapes.append(dict(bone=bone,center_cm=[100.*center.x,-100.*center.y,100.*center.z],radius_cm=radius))
    if shapes:
        if len(shapes)>MAX_SPHERES or not math.isfinite(row.contact_mm):
            raise ValueError('碰撞球数量或物理链接触半径无效')
        record.update(spheres=shapes,contact_cm=row.contact_mm*.1)

def draw(ui,ctx,rig,chain,bones):
    scene=ctx.scene
    box=ui.box()
    title=box.row(align=True)
    title.label(text='简化碰撞 · 当前链')
    title.prop(scene,'sp_collision_show',text='',icon='HIDE_OFF' if scene.sp_collision_show else 'HIDE_ON')
    if ctx.mode!='OBJECT':
        box.label(text='返回物体模式后可设置碰撞',icon='INFO')
        return
    box.prop(scene,'sp_collision_material',text='碰撞材质')
    box.operator('spforge.collision_pick_material',icon='MATERIAL')
    box.prop_search(scene,'sp_collision_driver',rig.data,'bones',text='跟随原骨')
    if not scene.sp_collision_driver:
        box.label(text='留空按原骨权重分区，无权重用链挂点')
    row=box.row(align=True)
    row.prop(scene,'sp_collision_budget',text='球数上限')
    row.prop(scene,'sp_collision_margin',text='外扩 mm')
    box.operator('spforge.collision_add',icon='MESH_UVSPHERE')
    active=0
    for i,c in enumerate(chain.colliders):
        card=box.box()
        line=card.row(align=True)
        line.prop(c,'enabled',text='')
        line.label(text=c.material.name if c.from_material and c.material else c.name)
        if not c.from_material:card.label(text='旧版物体碰撞 · 已保留')
        elif not c.material:card.label(text='材质已移除 · 沿用上次生成结果',icon='INFO')
        elif c.used_faces<c.total_faces:card.label(text=f'拟合用面 {c.used_faces}/{c.total_faces}',icon='INFO')
        line.operator('spforge.collision_remove',text='',icon='X').index=i
        drivers=list(dict.fromkeys(s.bone or c.bone for s in c.spheres))
        card.label(text=f'{len(c.spheres)} 个球 · {len(drivers)} 根跟随骨')
        for driver in drivers:card.label(text=driver,icon='BONE_DATA')
        card.prop(c,'margin_mm')
        if c.enabled:
            active+=len(c.spheres)
    if active:
        box.prop(chain,'contact_mm')
        box.label(text=f'碰撞检查  {len(bones)} 节 × {active} 球 = {active*len(bones)} 对')

def _draw():
    ctx=bpy.context
    if not ctx.scene or not getattr(ctx.scene,'sp_collision_show',False) or ctx.mode!='OBJECT':
        return
    try:
        _,rig,chain=_context(ctx)
        if not chain.enabled or not chain.colliders:
            return
        lines=[]
        steps=32
        for c in chain.colliders:
            if not c.enabled:continue
            for s in c.spheres:
                bone=s.bone or c.bone
                if bone not in rig.pose.bones:continue
                frame=rig.matrix_world @ rig.pose.bones[bone].matrix
                radius=(s.radius_cm+c.margin_mm*.1)*.01
                center=Vector(s.center)
                for a,b in [(0,1),(1,2),(2,0)]:
                    circle=[]
                    for i in range(steps):
                        v=center.copy()
                        v[a]+=radius*math.cos(i*math.tau/steps)
                        v[b]+=radius*math.sin(i*math.tau/steps)
                        circle.append(frame@v)
                    for i in range(steps):
                        lines.extend((circle[i],circle[(i+1)%steps]))
        if lines:
            import gpu
            from gpu_extras.batch import batch_for_shader
            shader=gpu.shader.from_builtin('UNIFORM_COLOR')
            batch=batch_for_shader(shader,'LINES',{'pos':lines})
            shader.bind()
            shader.uniform_float('color',(0.1,0.93,0.68,1.))
            batch.draw(shader)
    except (ValueError,ReferenceError,AttributeError):
        return

def register():
    global _handle
    scene=bpy.types.Scene
    scene.sp_collision_material=PointerProperty(name='碰撞材质',type=bpy.types.Material,poll=material_proxy.available,description='只读取当前身体和分离件使用这个材质球的面，忽略其他部件')
    scene.sp_collision_driver=StringProperty(name='跟随原骨',description='留空按材质面上的原骨权重分区，指定后所有碰撞球都跟随所选原骨')
    scene.sp_collision_margin=FloatProperty(name='生成外扩（毫米）',min=0.,max=100.,default=2.,precision=1)
    scene.sp_collision_budget=IntProperty(name='球数上限',min=1,max=MAX_SPHERES,default=4)
    scene.sp_collision_show=BoolProperty(name='显示碰撞球',default=False,description='在视图中显示当前链的碰撞球轮廓')
    if not bpy.app.background:
        _handle=bpy.types.SpaceView3D.draw_handler_add(_draw,(),'WINDOW','POST_VIEW')

def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle,'WINDOW')
        _handle=None
    for n in ('material','driver','margin','budget','show'):
        delattr(bpy.types.Scene,'sp_collision_'+n)
