# SPDX-License-Identifier: GPL-3.0-or-later
"""A single pinned node editor per character. Frames are cosmetic, IDs decide ownership."""
import bpy
import json, re
from .delivery import require

MAT='SPForgeMaterial';MI='SPForgeInstance';SW='SPForgeSwitch';TREE='SPForgeNodeTree'
GROUP='SPForgeMaterialGroup';GROUP_OUT='显隐控制';NODE_TYPES=(MAT,MI,SW,GROUP)

_NUMBERED = re.compile(r'\.[0-9]{3,}\Z')


def numbered(obj):
    """Only Blender's trailing object counter, never an asset or material name."""
    return obj is not None and _NUMBERED.search(obj.name) is not None


def material_owner(obj,scene=None):
    if not numbered(obj):
        return obj
    scope=obj.get('sp_id')
    if not scope:
        return None
    scene=scene if scene is not None else bpy.context.scene
    rig=obj.find_armature()
    options=[o for o in scene.objects if o.type=='MESH' and not numbered(o)
             and not o.library and o.get('sp_id')==scope and o.get('sp_origin')
             and o.get('sp_root')==obj.get('sp_root') and o.find_armature()==rig]
    if len(options)==1:
        return options[0]
    base=re.sub(r'(?:\.[0-9]{3,})+\Z','',obj.name)
    return next((o for o in options if o.name==base),None)


def require_material_owner(obj,scene):
    main=material_owner(obj,scene)
    require(main is not None,'找不到同一部件无数字后缀的主网格，请保留原网格并合并分离件')
    return main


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
            while len(t.inputs)<len(n.inputs):
                if t.bl_idname in (SW,GROUP):new_control_input(t)
                else:t.inputs.new('NodeSocketShader','材质分配')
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
        if old:
            upgrade_routes(old)
            adopt_legacy(tree,old,frame)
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

def output_for(node,target):
    if node.bl_idname==MAT and target.bl_idname in (SW,GROUP):
        return node.outputs[1]
    return node.outputs[0]


def new_control_input(node):
    pin=node.inputs.new('NodeSocketBool','显隐输入')
    pin.hide_value=True
    pin.link_limit=1
    return pin


def new_control_output(node):
    pin=node.outputs.new('NodeSocketBool',GROUP_OUT)
    pin.hide_value=True
    pin.link_limit=1
    return pin


def create_routes(node):
    if node.bl_idname==MAT:
        node.outputs.new('NodeSocketShader','材质分配').link_limit=1
    else:
        new_control_input(node)
    new_control_output(node)
    node['sp_dual_routes']=1


def upgrade_routes(tree):
    """Resolve a legacy chain once while the old endpoints still exist.
    Don't touch the native sockets or their links. No file is saved here.
    """
    old=[n for n in tree.nodes if n.bl_idname in (MAT,SW,GROUP) and not n.get('sp_dual_routes')]
    if not old:return
    oldset=set(old)
    parents={};bindings={};edges=[];targets=[]
    for link in list(tree.links):
        src,dst=link.from_node,link.to_node
        if src.bl_idname not in (MAT,SW,GROUP):continue
        if dst.bl_idname in (SW,GROUP):
            require(src not in parents,'旧图中存在两条显隐分支，请先将开关与组串联 '+(src.label or src.name))
            parents[src]=dst
            if src in oldset or dst in oldset:
                edges.append((src,dst,list(dst.inputs).index(link.to_socket),link.is_muted,link))
        elif dst.bl_idname==MI:
            require(src not in bindings,'旧图中材质实例绑定不唯一 '+(src.label or src.name))
            bindings[src]=(dst,link.is_muted)
            if src in oldset and src.bl_idname!=MAT:targets.append(link)
    # In 1.3.5 an explicit assignment overrides an inherited one. Compute the
    # effective target before disconnecting anything; never infer it from a peer.
    inherited=[]
    for part in old:
        if part.bl_idname!=MAT or part.get('locked') or part in bindings:continue
        cur=part;seen=set()
        while cur in parents and cur not in bindings:
            require(cur not in seen,'旧图中有循环，请先解开 '+part.name)
            seen.add(cur);cur=parents[cur]
        if cur in bindings:
            inst,muted=bindings[cur]
            require(part.get('scope')==inst.get('scope'),'旧图跨部件绑定 '+part.name)
            inherited.append((part,inst,muted))
    for link in targets:tree.links.remove(link)
    for *_,link in edges:tree.links.remove(link)
    for n in old:
        if n.bl_idname==MAT:
            if not n.outputs:n.outputs.new('NodeSocketShader','材质分配')
            n.outputs[0].name='材质分配'
            n.outputs[0].link_limit=1
            for pin in list(n.outputs)[1:]:n.outputs.remove(pin)
            new_control_output(n).enabled=not n.get('locked')
        else:
            count=max(1,len(n.inputs))
            n.inputs.clear();n.outputs.clear()
            for _ in range(count):new_control_input(n)
            new_control_output(n)
        n['sp_dual_routes']=1
    for src,dst,index,muted,_ in edges:
        tree.links.new(output_for(src,dst),dst.inputs[index]).is_muted=muted
    for src,dst,muted in inherited:
        # Allocate directly. Reusing an enabled input here could displace a
        # manually wired material before Blender refreshes linked flags.
        pin=dst.inputs.new('NodeSocketShader','材质分配')
        tree.links.new(src.outputs[0],pin).is_muted=muted
    tree['sp_routes_version']=2


def validate_route(source,pin,target,socket=None):
    a,b=source.bl_idname,target.bl_idname
    if a==MAT and pin==source.outputs[0]:
        require(b==MI,'绿色材质分配只接原材质实例。开关或组请用紫色显隐控制')
        native=socket is not None and socket.name.startswith('原槽 ')
        if source.get('locked'):
            require(socket is None or native,'锁定的原始材质球只能维持原始绑定')
        else:require(not native,'自定义部件不能占用锁定的原槽插口')
        return
    require(a in (MAT,SW,GROUP) and not source.get('locked'),'原始材质球不能参与显隐控制')
    require(b in (SW,GROUP) and pin==output_for(source,target),
            '紫色显隐控制只能接开关或材质组。原材质实例请从材质球单独连接')


def validate_links(tree,repair=False):
    # User-drawn wires bypass the Python add_link helper. Check them again at
    # compilation, even during the interval before the next editor timer.
    upgrade_routes(tree)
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
    elif tree.get('wire_notice')=='「加入材质组」只能连到材质组':del tree['wire_notice']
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
    # Levelise the actual wires instead of assigning groups a special lane.
    layouts=[]
    for frame in frames:
        nodes=[n for n in tree.nodes if n.bl_idname in NODE_TYPES and n.get('scope')==frame['scope']]
        inputs={n:set(l.from_node for pin in n.inputs for l in pin.links) for n in nodes}
        level={}
        pending=set(nodes)
        while pending:
            ready=[n for n in pending if not (inputs[n] & pending)]
            if not ready:ready=list(pending)  # layout must remain usable while editing an invalid cycle
            for n in ready:level[n]=1+max((level.get(src,0) for src in inputs[n]),default=-1)
            pending.difference_update(ready)
        last=max((level[n] for n in nodes if n.bl_idname!=MI),default=0)+1
        for n in nodes:
            if n.bl_idname==MI:level[n]=last
        layouts.append((frame,nodes,level,last))
    stride=max((max(1290,810+330*last) for _,_,_,last in layouts),default=1290)
    y=0;depth=0
    for i,(f,nodes,level,last) in enumerate(layouts):
        if i%columns==0:y-=depth;depth=0
        f.location=((i%columns)*stride,y)
        ys={}
        for n in nodes:
            column=level[n];top=ys.get(column,260)
            n.parent=f;n.location=(-460+330*column,top)
            step=instance_step(n) if n.bl_idname==MI else (190+24*len(n.inputs) if n.bl_idname in (SW,GROUP) else 146)
            ys[column]=top-max(step,n.dimensions.y+30)
        depth=max(depth,450-min(ys.values(),default=260))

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
