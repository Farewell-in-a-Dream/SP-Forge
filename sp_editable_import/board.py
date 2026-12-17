# SPDX-License-Identifier: GPL-3.0-or-later
"""A single pinned node editor per character. Frames are cosmetic, IDs decide ownership."""
import bpy
import json
from .delivery import require

MAT='SPForgeMaterial';MI='SPForgeInstance';SW='SPForgeSwitch';TREE='SPForgeNodeTree'
GROUP='SPForgeMaterialGroup';GROUP_OUT='加入材质组';NODE_TYPES=(MAT,MI,SW,GROUP)

def members(scene,root):
    return [o for o in scene.objects if o.type=='MESH' and not o.library and o.get('sp_root')==root and o.get('sp_id') and o.get('sp_manifest_digest')]

def mark(n,frame):
    n['scope']=frame['scope'];n['mesh']=frame['mesh'];n.parent=frame

def frame_for(tree,scope):
    return next((n for n in tree.nodes if n.bl_idname=='NodeFrame' and n.get('scope')==scope),None)

def create_frame(tree,obj,meta):
    scope=obj['sp_id'];frame=frame_for(tree,scope)
    if frame:
        require(frame.get('mesh')==meta['name'],'网格与蓝图分区不匹配，请检查 '+obj.name)
        return frame
    frames=[n for n in tree.nodes if n.bl_idname=='NodeFrame' and n.get('scope')]
    frame=tree.nodes.new('NodeFrame');frame['scope']=scope;frame['mesh']=meta['name']
    frame.label=meta['name'];frame.label_size=25;frame.use_custom_color=True;frame.select=False
    colors=[(.105,.19,.27),(.18,.125,.265),(.10,.23,.19),(.255,.165,.095)]
    frame.color=colors[len(frames)%len(colors)]
    edge=max((n.location_absolute.x+n.width for n in tree.nodes if n.bl_idname in NODE_TYPES),default=-688)
    frame.location=(edge+688 if frames else 0,0)
    return frame

def adopt_legacy(tree,old,frame):
    # Keep the previous material identity, switch labels, keys, positions and
    # link endpoints. The old data-block is left untouched when merging trees.
    mapping={};positions={}
    for n in list(old.nodes):
        if n.bl_idname not in NODE_TYPES:continue
        pos=n.location_absolute.copy()
        if tree==old:t=n
        else:
            t=tree.nodes.new(n.bl_idname);t.width=n.width;t.label=n.label;t.color=n.color;t.hide=n.hide;t.mute=n.mute
            for k in ('uid','path','locked','missing','material_ref','target_name','base_file','back_file'):
                if k in n:t[k]=n[k]
            if n.bl_idname in (SW,MI,GROUP):t.caption=n.caption
            if n.bl_idname in (SW,MI):
                t.modifier=n.modifier;t.hotkey=n.hotkey
                if n.bl_idname==MI:
                    for c in n.colors:t.colors.add().filename=c.filename
            while len(t.inputs)<len(n.inputs):t.inputs.new('NodeSocketShader','新部件')
            for orig,dest in zip(n.inputs,t.inputs):dest.name=orig.name
        mapping[n]=t;positions[t]=pos
    if old!=tree:
        for link in old.links:
            a=link.from_node;b=link.to_node
            if a not in mapping or b not in mapping:continue
            i=list(b.inputs).index(link.to_socket);j=list(a.outputs).index(link.from_socket)
            new=tree.links.new(mapping[a].outputs[j],mapping[b].inputs[i]);new.is_muted=link.is_muted
    for n,pos in positions.items():
        mark(n,frame);n.location=pos

def attach(obj,meta):
    root=meta['layout']['root'];scope=obj['sp_id'];old=obj.get('sp_tree')
    if old and old.bl_idname!=TREE:old=None
    if old and old.get('board_v1'):
        tree=old
        if tree['hero_root']!=root:
            require(not any(n.get('scope') not in (None,scope) for n in tree.nodes),'共享蓝图内的网格必须来自同一角色目录')
            tree['hero_root']=root
    else:
        other=next((o.get('sp_tree') for o in members(bpy.context.scene,root) if o!=obj and o.get('sp_tree') and o['sp_tree'].get('board_v1') and o['sp_tree'].get('hero_root')==root),None)
        tree=other or old or bpy.data.node_groups.new('SP · '+meta['layout']['character'],TREE)
        if not tree.get('board_v1'):
            tree['hero_root']=root;tree['board_v1']=True;tree.name='SP · '+meta['layout']['character']
        frame=create_frame(tree,obj,meta)
        if old:adopt_legacy(tree,old,frame)
        obj['sp_tree']=tree
    return tree,create_frame(tree,obj,meta)

def connect(source,target):
    require(source.id_data==target.id_data,'两个节点不在同一张角色蓝图内')
    a=source.get('scope');b=target.get('scope')
    if a and b:require(a==b,'禁止跨部件连接 '+source.get('mesh','')+' → '+target.get('mesh',''))
    for node,scope in ((target,a),(source,b)):
        if scope and node.bl_idname in (SW,GROUP) and not node.get('scope'):
            frame=frame_for(node.id_data,scope)
            if frame:
                pos=node.location_absolute.copy();mark(node,frame);node.location_absolute=pos

def validate_route(source,pin,target,socket=None):
    a,b=source.bl_idname,target.bl_idname
    if pin.name==GROUP_OUT:
        require(a in (MAT,SW) and b==GROUP,'「加入材质组」只能连到材质组')
        require(not source.get('locked'),'锁定的原始材质球不能加入材质组')
    else:
        require((a,b) in ((MAT,MI),(MAT,SW),(SW,MI),(GROUP,SW)),
                '材质球经可选切换连到原始实例，材质组连到切换节点')
        if source.get('locked'):
            require(b==MI and (socket is None or socket.name.startswith('原槽 ')),'锁定的原始材质球只能维持原始绑定')
        elif b==MI and socket is not None:
            require(not socket.name.startswith('原槽 '),'自定义部件不能占用锁定的原槽插口')


def validate_links(tree,repair=False):
    # User-drawn wires bypass the Python add_link helper. Check them again at
    # compilation, even during the interval before the next editor timer.
    bad=[]
    pending=[]

    def reject(link,exc):
        if not repair:raise exc
        tree.links.remove(link);bad.append(str(exc))

    for link in list(tree.links):
        try:
            validate_route(link.from_node,link.from_socket,link.to_node,link.to_socket)
            pending.append(link)
        except ValueError as exc:
            reject(link,exc)
    # A nested branch may be wired bottom-up or top-down. Leave neither order
    # dependent on the timer firing between edits to individual links.
    while pending:
        waiting=[]
        for link in pending:
            source,target=link.from_node,link.to_node
            if not source.get('scope') and not target.get('scope'):
                waiting.append(link)
                continue
            try:connect(source,target)
            except ValueError as exc:reject(link,exc)
        if len(waiting)==len(pending):break
        pending=waiting
    if bad:tree['wire_notice']=bad[-1]
    return bad

def place(n,frame,x,y):
    # Blender shrink-wrap changes a frame's origin after every redraw.
    others=[a for a in n.id_data.nodes if a!=n and a.get('scope')==frame['scope'] and a.bl_idname==n.bl_idname]
    if others:
        bottom=min(others,key=lambda a:a.location_absolute.y)
        step=max(146 if n.bl_idname==MAT else 225,bottom.dimensions.y+36)
        n.location_absolute=(bottom.location_absolute.x,bottom.location_absolute.y-step)
    else:n.location=(x,y)

def instance_step(n):
    # Disabled original sockets take no space on screen. Only visible input
    # rows and the palette controls determine how far apart nodes must be.
    inputs=sum(s.enabled and not s.hide and not s.name.startswith('原槽 ') for s in n.inputs)
    extra=88+24*len(n.colors)+(46 if n.get('back_file') else 0) if n.colors else 0
    return max(180,108+24*inputs+extra)

def compact_legacy(nodes):
    # Only invoked when removing orphaned legacy sockets. Retain deliberate
    # spacing and other columns, only collapse extreme gaps in the same column.
    ordered=sorted(nodes,key=lambda a:-a.location_absolute.y)
    for top,bottom in zip(ordered,ordered[1:]):
        gap=top.location_absolute.y-bottom.location_absolute.y
        step=instance_step(top)
        if abs(top.location_absolute.x-bottom.location_absolute.x)<120 and gap>max(1500,step*5):
            bottom.location_absolute=(bottom.location_absolute.x,top.location_absolute.y-step)

def space_colors(n):
    siblings=sorted([a for a in n.id_data.nodes if a.get('scope')==n.get('scope') and a.bl_idname==MI],key=lambda a:-a.location_absolute.y)
    for top,bottom in zip(siblings,siblings[1:]):
        if abs(top.location_absolute.x-bottom.location_absolute.x)>max(top.width,bottom.width):continue
        need=top.location_absolute.y-instance_step(top)
        if bottom.location_absolute.y>need:bottom.location_absolute=(bottom.location_absolute.x,need)

def arrange(tree):
    import math
    frames=[n for n in tree.nodes if n.bl_idname=='NodeFrame' and n.get('scope')]
    columns=max(1,math.ceil(math.sqrt(len(frames))))
    positions={MAT:-460,SW:-185,MI:300}
    if any(n.bl_idname==GROUP for n in tree.nodes):positions.update({GROUP:680,'outfit':969})
    stride=1710 if GROUP in positions else 1290
    y=0;depth=0
    for i,f in enumerate(frames):
        if i%columns==0:y-=depth;depth=0
        f.location=((i%columns)*stride,y);ys=dict.fromkeys(positions,260)
        for n in tree.nodes:
            if n.bl_idname not in ys or n.get('scope')!=f['scope']:continue
            column=n.bl_idname
            if column==SW and GROUP in positions and any(l.from_node.bl_idname==GROUP for s in n.inputs for l in s.links):column='outfit'
            n.parent=f;n.location=(positions[column],ys[column])
            if column==MI:ys[column]-=instance_step(n)
            elif column in (SW,GROUP,'outfit'):ys[column]-=155+24*len(n.inputs)
            else:ys[column]-=146
        depth=max(depth,450-min(ys.values()))

def view(ctx,win,area,tree):
    region=next(r for r in area.regions if r.type=='WINDOW')
    with ctx.temp_override(window=win,area=area,region=region):
        if area.type!='NODE_EDITOR':area.type='NODE_EDITOR'
        area.ui_type=TREE;space=area.spaces.active;space.tree_type=TREE;space.pin=True;space.node_tree=tree
        space.show_region_ui=False;space.show_region_toolbar=False
    region=next(r for r in area.regions if r.type=='WINDOW')
    with ctx.temp_override(window=win,area=area,region=region):
        if bpy.ops.node.view_all.poll():bpy.ops.node.view_all()
        area.tag_redraw()

def zoom(ctx,selected=False):
    region=next(r for r in ctx.area.regions if r.type=='WINDOW')
    with ctx.temp_override(area=ctx.area,region=region):
        if selected:bpy.ops.node.view_selected()
        else:bpy.ops.node.view_all()

def open_window(ctx,tree):
    wm=ctx.window_manager;windows=list(wm.windows);src=ctx.window;area=ctx.area
    for win in windows:
        if win==src or len(win.screen.areas)!=1:continue
        a=win.screen.areas[0];space=a.spaces.active
        if a.type=='NODE_EDITOR' and space.tree_type==TREE and space.node_tree==tree:
            view(ctx,win,a,tree);return False
    region=next(r for r in area.regions if r.type=='WINDOW')
    before={w.as_pointer() for w in windows}
    with ctx.temp_override(window=src,area=area,region=region):
        require('FINISHED' in bpy.ops.screen.area_dupli('INVOKE_DEFAULT'),'Blender 未能新建蓝图窗口')
    new=next((w for w in wm.windows if w.as_pointer() not in before),None)
    require(new is not None and len(new.screen.areas)==1,'没有找到独立蓝图窗口')
    view(ctx,new,new.screen.areas[0],tree)
    # The new screen has no useful dimensions until its first redraw.
    window_id=new.as_pointer();tree_id=tree.as_pointer()
    def fit_after_draw():
        w=next((w for w in bpy.context.window_manager.windows if w.as_pointer()==window_id),None)
        if w and len(w.screen.areas)==1:
            a=w.screen.areas[0];space=a.spaces.active
            if a.type=='NODE_EDITOR' and space.edit_tree and space.edit_tree.as_pointer()==tree_id:
                with bpy.context.temp_override(window=w,area=a,region=next(r for r in a.regions if r.type=='WINDOW')):
                    if bpy.ops.node.view_all.poll():bpy.ops.node.view_all()
    bpy.app.timers.register(fit_after_draw,first_interval=.35)
    return True
