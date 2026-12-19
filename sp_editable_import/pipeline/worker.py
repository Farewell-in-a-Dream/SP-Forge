# SPDX-License-Identifier: GPL-3.0-or-later
"""Isolated Blender FBX -> UE 5.4 -> versioned SP IoStore. Never stages into the game."""
from pathlib import Path
import os,sys,json,shutil,subprocess,tempfile,traceback,zipfile,hashlib,re
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
sys.path.insert(1,str(HERE.parent))
if sys.version_info[:2]!=(3,14):
    problem='失败 · 后台程序需要 Windows x64 Python 3.14，请在构建设置中核对路径'
    (Path(sys.argv[1])/'status.txt').write_text(problem,encoding='utf8')
    raise SystemExit(problem)
from delivery import extra_textures, job_control_groups,valid_pkg,require,digest,local,resolve_source,valid_key,palette_packages,texture_only_plan,assign_streaming
from sp_pack import read,put_container,id64,make_mesh,new_store,finalize_store,decode,store_rows,preflight,getbody,objecthash,tags,U
from sp_global import _parse_name_batch
from texcheck import prepare_png,verify_texture
from hair_profile import verify_hair_profile,read_hair_profile,hair_slots
from sidecar import read_sidecar,sidecar_stamp

OUT=Path(sys.argv[1]).resolve()
LOG=OUT/'logs'
FLAGS=['-unattended','-NoCrashDialog','-nosplash','-NoAnalytics','-UTF8Output']

def status(msg):
    print(msg,flush=True);(OUT/'status.txt').write_text(msg,encoding='utf8')

def save(file,obj):file.write_text(json.dumps(obj,indent=2,ensure_ascii=False),encoding='utf8')

def call(exe,args,project,label,env=None):
    cmd=[str(exe),*args]
    if exe.name.lower()!='blender.exe':cmd.append('-abslog='+str(LOG/(label+'.log')))
    f=LOG/(label+'.console.log')
    with f.open('wb') as console:
        r=subprocess.run(cmd,cwd=project,stdout=console,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,env=env,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=2700)
    if r.returncode:
        content=f.read_text(encoding='utf8',errors='replace')
        message=next((line for line in content.splitlines() if re.search(r'(Error:|Fatal error|Exception:|FAILED:)\s*\S',line)), '')
        raise RuntimeError(label+' 失败，详见 logs/'+f.name+' '+message[:150])

def check_sidecar(p):
    model=Path(p['root'])/p['character_path']
    message=p['object']+' 的网格属性 JSON 在预检后发生变化，请重新检查'
    if not p.get('sidecar_source'):
        require(not p.get('sidecar_sha256') and not sidecar_stamp(model),message)
        return {}
    data=read_sidecar(model,0,p['package'],include_record=bool(p.get('hair_profile')))
    require(data.get('source') and Path(data['source'])==Path(p['sidecar_source']) and
            data.get('sidecar_sha256') and data['sidecar_sha256']==p.get('sidecar_sha256'),message)
    return data

def calls(raw,path):
    # Native calls may exist only in the Zen script import table.
    leaf=path.rsplit('/',1)[1]
    code=(objecthash('/Script/Engine/'+path)&((1<<62)-1))|(1<<62)
    h=U('<13I',raw)
    return leaf.encode() in raw or code.to_bytes(8,'little') in raw[h[7]:h[8]]

def dynamics(plan):
    return any(c['enabled'] for c in plan.get('physics_chains',()))

def verify(a,p):
    info=decode(a);boundary=preflight(a,info);first=info['first'];slots=p['slots']
    skin=first['skin']
    p.setdefault('weight_report',{})['cooked']=skin
    require(skin['min_sum']==skin['expected_sum']==skin['max_sum'],
            f"{p['object']} 成品权重和应为 {skin['expected_sum']}，实际范围 {skin['min_sum']}–{skin['max_sum']}")
    require(info['bones']==p['bone_count'] and first['uv']==p['uv_count'] and info['n']==len(p['screens']),'骨骼、UV 或 LOD 数量不符')
    require([x[0] for x in info['slots']]==[s['slot'] for s in slots],'原始材质槽顺序不符')
    require([s['mat'] for s in first['sections']]==list(range(len(slots))),'材质槽与实际渲染分段不一致')
    require([s['triangles'] for s in first['sections']]==[s['tris'] for s in slots],'UE 删除了必要三角面或重排了分段')
    h,names,objects,e,_=getbody(a);paths,_=_parse_name_batch(a[h[12]:h[1]])
    # A package can exist in the import list while the serialized property
    # is null or selects the wrong public object in that same package.
    def check_object(ref,package,label,suffix=''):
        require(ref<0 and -ref<=(h[8]-h[7])//8,'资源导入索引越界 '+label)
        imp=U('<Q',a,h[7]+8*(-ref-1))[0];idx=(imp>>32)&0x3fffffff;public=imp&0xffffffff
        require(imp>>62==2 and idx<len(paths) and paths[idx]==package,'资源包引用不符 '+label)
        require(public<(h[7]-h[6])//8 and U('<Q',a,h[6]+8*public)[0]==objecthash(package.rsplit('/',1)[1]+suffix),'资源对象引用不符 '+label)
    for (_,mi),s in zip(info['slots'],slots,strict=True):
        check_object(mi,s['material'],s['slot'])
    props,_=tags(e,names)
    post=p['namespace']+'/ABP_CloakHost' if (p['controls'] and not p.get('passive_palette')) or dynamics(p) else p['post']
    for key,package in [('Skeleton',p['skeleton']),('PhysicsAsset',p['phys']),('ShadowPhysicsAsset',p['shadow']),
                        ('RenderingPhysicsAsset',p['rendering']),('PostProcessAnimBlueprint',post)]:
        raw=props[key][-1] if key in props else bytes(4)
        require(len(raw)==4,'资源字段大小异常 '+key)
        ref=U('<i',raw)[0]
        if package:check_object(ref,package,key,'_C' if key=='PostProcessAnimBlueprint' else '')
        else:require(ref==0,'出现意外引用 '+key)
    hair=verify_hair_profile(a,p,decoded=info)
    direct=[dict(slot=s['slot'],triangles=sec['triangles'],parts=s['direct']) for s,sec in zip(slots,first['sections']) if s.get('direct')]
    extra={}
    if p.get('native_bones'):
        from physics_check import verify_physics_mesh
        extra['physics']=verify_physics_mesh(a,p,info)
    return dict(**extra,hair=hair,direct=direct,section_triangles=[s['triangles'] for s in first['sections']],package=p['package'],bones=info['bones'],slots=info['slots'],uv=first['uv'],triangles=first['triangles'],vertices=first['vertices'],lods=info['n'],lod_hash=first['sha256'],boundary=boundary,mapping=p.get('mapping'),weights=p['weight_report'],controls=p['controls'],passive_palette=bool(p.get('passive_palette')),post_process=post,panel=p.get('widget_namespace',p['namespace']) if p['controls'] else None,peers=p.get('peer_meshes',[]),placeholders=[s['slot'] for s in slots if s['placeholder']])

def regular_path(path):
    """Only remove one StateNN segment from the leaf. Keep folder and part intact."""
    parent, sep, name = path.rpartition('/')
    regular, count = re.subn(r'_State[0-9]+_', '_', name)
    return parent + sep + regular if count == 1 else None


def replacement_source(plan, exported):
    """Resolve only a previously checked regular mesh from this job."""
    spec = plan['variant']
    key = regular_path(plan['package'])
    original = exported.get(key)
    if (not original or original.get('variant') or spec['mode'] != 'SAME' or
            original['root'] != plan['root'] or original['character_path'] != spec['source'] or
            original['source_sha256'] != spec['source_sha256'] or
            any(original[k] != plan[k] for k in ('slots', 'bone_count', 'skeleton', 'mesh_object', 'weight_preview'))):
        raise ValueError(plan['object'] + ' 的普通网格来源不一致，无法完整替换')
    return original


def verify_replacements(plans, results):
    """Check the actual LOD stream (geometry, sections and skin) after packing."""
    by_package = {item['package']: item for item in results}
    for p in plans:
        if p.get('variant',{}).get('mode')!='SAME':
            continue
        base = by_package[regular_path(p['package'])]
        state = by_package[p['package']]
        for key in ('lod_hash', 'vertices', 'triangles', 'section_triangles', 'bones', 'uv', 'lods', 'controls'):
            if state[key] != base[key]:
                raise ValueError(p['object'] + ' 的成品与普通网格不一致 · ' + key)
        state['mapping']['verified_identical_lod'] = True


def partitions(name,plans,packages,extra):
    # A shared build still cooks each object once. Keep body/State families
    # together, but mount independently replaceable hair in its own IoStore.
    hair=[p for p in plans if p.get('hair_profile')]
    if not hair or len(hair)==len(plans):
        return [(name,plans,packages)]
    main=[p for p in plans if not p.get('hair_profile')]
    hair_paths={p['package'] for p in hair}
    spaces={p['namespace']+'/' for p in hair}
    hair_paths.update(k for k in packages if any(k.startswith(ns) for ns in spaces))
    secondary=name.removesuffix('_99_P')+'_Hair_99_P'
    result=[(name,main,[k for k in packages if k not in hair_paths and k not in extra]),
            (secondary,hair,[k for k in packages if k in hair_paths])]
    require(all(group and group_assets for _,group,group_assets in result),'头发分包缺少资源')
    require(set(result[0][2]).isdisjoint(result[1][2]),'头发分包存在重复资源')
    if extra:
        require(extra.isdisjoint(hair_paths) and extra.issubset(packages),'附加贴图路径不符')
        result.append((name.removesuffix('_99_P')+'_Tex_99_P',[],sorted(extra)))
    return result


def run():
    LOG.mkdir(exist_ok=True);job=json.loads((OUT/'build.json').read_text(encoding='utf8'));plans=job['plans'];name=job['name']
    require(re.fullmatch('[A-Za-z0-9_]{1,64}',name),'非法包名')
    standalone=job.get('texture_only')
    require(bool(plans)!=bool(standalone),'请选择网格或独立贴图')
    if standalone:
        checked=texture_only_plan([local(standalone,x['package'],'.png') for x in standalone['textures']+standalone['skipped']])
        require(checked==standalone,'独立贴图清单已变化，请重新选择')
    elif any(p['textures'] for p in plans):
        assign_streaming(plans)
    job_control_groups(plans)
    extra=extra_textures(plans) if any(p.get('passive_palette') for p in plans) else set()
    if 'aux_textures' in job:
        require(sorted(extra)==job['aux_textures'],'附加贴图所属材质已改变，请重新检查')
    if extra:
        for p in plans:
            for tex in p['textures']:
                if tex['package'] in extra:tex['never_stream']=True
        status('额外贴图常驻 '+str(len(extra))+' 张')
    bin=Path(job['engine'])/'Engine/Binaries/Win64';pak=bin/'UnrealPak.exe';editor=bin/'UnrealEditor-Cmd.exe';blender=Path(job['blender'])
    require(editor.is_file() and pak.is_file() and blender.name.lower()=='blender.exe','引擎或 Blender 路径错误')
    with tempfile.TemporaryDirectory(prefix='spf_',dir=Path(tempfile.gettempdir()).resolve(),ignore_cleanup_errors=True) as tmp:
        base=Path(tmp);project=base/'SilverPalace';io=base/'io';io.mkdir();shutil.copytree(HERE/'template',project,ignore=shutil.ignore_patterns('Source','*.pdb'))
        from editor_build import stage_editor
        stage_editor(Path(job['engine']),project,LOG,status)
        (project/'Content').mkdir(exist_ok=True);shutil.copyfile(HERE/'ue_import.py',project/'setup.py')
        # Use the UE 5.4 filesystem backend for isolated/offline builds when explicitly requested.
        ddc='InstalledNoZenLocalFallback' if os.environ.get('SPFORGE_LOCAL_DDC')=='1' else 'NoShared'
        def ue(args,label):
            if '-run=SPCheck' in args and os.environ.get('SPFORGE_TEST_FIVE')=='1':args=[*args,'-TestFive']
            call(editor,[str(project/'SilverPalace.uproject'),*args,*FLAGS,'-nullrhi','-nop4','-nosound','-NoLiveCoding','-DDC='+ddc],project,label)
        packages=[];textures={};exported={}
        skipped={r['package']:r for p in (plans or [standalone]) for r in p.get('skipped',[])}
        artwork=job.get('panel_art')
        def stage_background(p,part):
            path=p.get('panel_image')
            if not path:return []
            require(artwork and artwork['package']==path and
                    path==p.get('widget_namespace',p['namespace'])+'/T_SPPanel_'+artwork['source_hash'][:16],
                    '面板背景路径不一致')
            valid_pkg(path)
            if path in textures:return []
            source=OUT/'panel_background.png'
            require(source.is_file() and digest(source)==artwork['sha256'],'面板背景快照丢失或发生变化')
            copy=part/(path.rsplit('/',1)[-1]+'.png')
            shutil.copyfile(source,copy)
            require(digest(copy)==artwork['sha256'],'面板背景快照复制失败')
            spec=dict(package=path,kind='color',pixel_format='PF_BC7',srgb=True,
                      format_source='panel',never_stream=True,sha256=artwork['sha256'],snapshot=str(copy))
            prepare_png(copy,spec)
            require(spec['size']==artwork['size'],'面板图片尺寸不一致')
            textures[path]=spec
            return [spec]

        def stage_images(part,layout,rows):
            new=[]
            for spec in rows:
                pkg=spec['package'];f=local(layout,pkg,'.png');require(digest(f)==spec['sha256'],'打包时贴图已变化 '+f.name)
                if pkg in textures:continue
                texdir=part/('image'+str(len(textures)));texdir.mkdir();copy=texdir/f.name;shutil.copyfile(f,copy);require(digest(copy)==spec['sha256'],'PNG 快照失败')
                prepare_png(copy,spec)
                spec['snapshot']=str(copy);new.append(spec);textures[pkg]=spec
            return new
        if standalone:
            status(f"仅打包 {len(standalone['textures'])} 张贴图，禁用纹理流送")
            save(project/'plan.json',dict(texture_only=True,textures=stage_images(base,standalone,standalone['textures'])))
            ue(['-run=pythonscript','-script='+str(project/'setup.py'),'-NoShaderCompile'],'import')
            res=json.loads((project/'result.json').read_text(encoding='utf8'))
            require(res.get('pass') and len(res['textures'])==len(textures),'UE 贴图导入检查未通过')
            save(LOG/'import.json',res)
        for i,p in enumerate(plans):
            layout=resolve_source(Path(p['root'])/p['character_path']);require(layout['package']==p['package'] and layout['root']==p['root'] and digest(Path(p['root'])/p['character_path'])==p['source_sha256'],'源目录已变化')
            for k in ('package','skeleton','rendering','namespace'):valid_pkg(p[k])
            source=check_sidecar(p)
            for notice in p.get('notices',[]):print(p['object'],notice,flush=True)
            if p.get('hair_profile'):
                require(source.get('source'),'找不到头发网格属性 JSON')
                record=source['mesh_record']
                require(read_hair_profile(record,[s['slot'] for s in p['slots'][:p['original_slots']]])==p['hair_profile'] and
                        source['skeleton']==p['skeleton'] and source['package']==p['package'] and
                        not any([p['phys'],p['shadow'],p['post'],source['physics'],source['post_process'],source['extra_refs']['shadow']]),'头发来源或资源引用有变化')
                hair_slots(p)
                require(p['screens']==p['hair_profile']['screens'] and p['rendering']==p['hair_profile']['rendering'],'头发 LOD 或渲染物理引用不符')
            else:
                for k in ('phys','shadow','post'):valid_pkg(p[k])
            if p.get('physics_chains') and p.get('hair_profile'):
                # Existing unfiltered sampling regions cover all native bones.
                sampling=p['hair_profile'].get('sampling')
                if sampling and sampling['bone_count'] is not None:
                    require(sampling['bone_count']>=p['native_count'],'原头发采样骨列表少于原网格骨骼数')
                    sampling['bone_count']+=p['bone_count']-p['native_count']
            require(p['object']==p['package'].rsplit('/',1)[1] and valid_key(p['panel_key']) and all(valid_key(g['key']) for g in p['controls']),'无效模型名或快捷键')
            for slot in p['slots']:valid_pkg(slot['material'])
            part=base/str(i);part.mkdir();save(part/'plan.json',p)
            if p.get('variant',{}).get('mode')=='SAME':
                original=replacement_source(p,exported)
                weights=original['weight_report'].copy()
                asset=Path(original['fbx'])
                mapping=dict(**p['variant'],source_package=original['package'],native_faces=0,
                             triangles=[s['tris'] for s in p['slots']],fbx_sha256=digest(asset))
                p['mapping']=mapping;save(LOG/f'mapping{i}.json',mapping)
                status(f"[{i+1}/{len(plans)}] 用 {original['object']} 完整替换 {p['object']}")
            else:
                status(f'[{i+1}/{len(plans)}] 整理槽位、补面并导出 FBX')
                env={k:v for k,v in os.environ.items() if not k.startswith('BLENDER_USER_')};env['BLENDER_USER_RESOURCES']=str(base/'user')
                snap=OUT/(str(i)+'.blend')
                call(blender,['--background','--factory-startup','--offline-mode','--disable-autoexec','--python-exit-code','1','-t','4','-P',str(HERE/'snapshot_fbx.py'),'--',str(snap),str(part)],part,'fbx'+str(i),env)
                asset=part/'mesh.fbx'
                weights=json.loads((part/'weights.json').read_text(encoding='utf8'))
                r=weights['source']
                print(f"{p['object']} · 权重归一 {r['normalized']} · 忽略低于 0.02 的权重 {r['filtered_influences']} 项 · 沿面插值 {r['interpolated']} · 同网格就近借用 {r['nearest']}",flush=True)
                if p.get('variant'):
                    mapping=json.loads((part/'mapped.json').read_text(encoding='utf8'))
                    require(len(mapping['triangles'])==len(p['slots']),'变体槽数不符')
                    for slot,n in zip(p['slots'],mapping['triangles']):
                        slot.update(tris=n or 1,placeholder=not n)
                    p['mapping']=mapping;save(LOG/f'mapping{i}.json',mapping)
                    status(f"变体 {p['object']} · 原生 {mapping['native_faces']} 面 · 编辑副本 {mapping['edited_faces']} 面")
            p['weight_report']=weights;save(LOG/f'weights{i}.json',weights)
            fbx=project/(p['object']+'.fbx');shutil.copyfile(asset,fbx);p['fbx']=str(fbx)
            exported[p['package']]=p
            if job['keep_fbx']:shutil.copyfile(fbx,OUT/fbx.name)
            new=stage_images(part,layout,p['textures'])
            new.extend(stage_background(p,part))
            p['textures']=new;save(project/'plan.json',p)
            status(f'[{i+1}/{len(plans)}] UE 导入网格和 {len(new)} 张贴图')
            ue(['-run=pythonscript','-script='+str(project/'setup.py'),'-NoShaderCompile'],'import'+str(i))
            res=json.loads((project/'result.json').read_text(encoding='utf8'));require(res.get('pass'),'UE 导入检查未通过');save(LOG/f'import{i}.json',res)
            packages.append(p['package'])
            if p.get('passive_palette'):
                require(job.get('hair_mode') in ('ORIGINAL','SEPARATE') and p.get('hair_profile') and not dynamics(p) and not p['post']
                        and p.get('reuse_widget') and p['controls'] and all(c.get('kind')=='texture' for c in p['controls'])
                        and any(route.get('passive_palette') and p['package'] in route['peers'] for route in p['routes']),
                        '头发配色的面板所属网格不匹配')
                drivers=[a for a in plans[:i] if a['namespace']==p['widget_namespace'] and a['controls']
                         and not a.get('reuse_widget') and a.get('routes')==p['routes'] and not a.get('hair_profile')]
                require(len(drivers)==1 and p['widget_namespace']+'/WBP_Cloak' in packages,'缺少身体面板')
                if job['verify_panel']:
                    status('用身体面板验证头发换色和读档')
                    save(project/'plan.json',drivers[0])
                    for cold in (False,True):
                        label=('cold' if cold else 'check')+str(i)
                        ue(['-run=SPCheck','-PassiveMesh='+p['package'],'-NoShaderCompile']+(['-ReadBack'] if cold else []),label)
                        log=(LOG/(label+'.log')).read_text(encoding='utf8',errors='replace')
                        require('SP_VERIFY DONE' in log and 'SP_VERIFY PASSIVE COLORS DONE' in log and
                                (not cold or 'SP_VERIFY PASS: cold palette restored before any key' in log),
                                '身体面板没有正确切换或恢复头发配色')
                continue
            if p['controls'] or dynamics(p):
                status('生成 UE 物理骨动画蓝图' if dynamics(p) else '生成按键、双列控件和动画蓝图')
                ue(['-run=SPPanel','-NoShaderCompile'],'panel'+str(i))
                if dynamics(p):
                    status('验证 AnimDynamics 链和挂点')
                    probe=['-ProbeMotion'] if os.environ.get('SPFORGE_QA_MOTION')=='1' else []
                    ue(['-run=SPCheck','-CheckPhysics','-NoShaderCompile',*probe],'physics'+str(i))
                    require('SP_DYNAMICS DONE' in (LOG/f'physics{i}.log').read_text(encoding='utf8',errors='replace'),'物理验证未完成')
                    pairs=sum(len(c.get('spheres',()))*len(c['bones']) for c in p['physics_chains'] if c['enabled'])
                    if pairs:
                        require('SP_CONTACT verified pairs='+str(pairs) in (LOG/f'physics{i}.log').read_text(encoding='utf8',errors='replace'),'碰撞球与物理骨绑定检查不完整')
                if not p['controls']:
                    require('SP_MOTION_SILENT DONE' in (LOG/f'physics{i}.log').read_text(encoding='utf8',errors='replace'),
                            '无开关版预览物理恢复验证未通过')
                    packages.extend(p['namespace']+'/'+n for n in ('ABP_CloakHost','WBP_SPMotion'))
                    continue
                if job['verify_panel']:
                    status('在 UE 测试场景中验证各开关')
                    preview=['-CheckPreviewMotion'] if dynamics(p) and os.environ.get('SPFORGE_QA_MOTION')=='1' else []
                    ue(['-run=SPCheck','-NoShaderCompile',*preview],'check'+str(i))
                    require('SP_VERIFY DONE' in (LOG/f'check{i}.log').read_text(encoding='utf8',errors='replace'),'面板测试不完整')
                    if not p.get('reuse_host'):
                        status('另起 UE 进程验证部件和面板位置读档')
                        ue(['-run=SPCheck','-ReadBack','-NoShaderCompile'],'cold'+str(i))
                        cold=(LOG/f'cold{i}.log').read_text(encoding='utf8',errors='replace')
                        require('SP_VERIFY COLD DONE' in cold and 'SP_VERIFY DONE' in cold,'第二次启动未恢复面板位置或部件状态')
                widget=p.get('widget_namespace',p['namespace']);valid_pkg(widget)
                host=p['namespace']+'/ABP_CloakHost'
                if p.get('reuse_host'):require(host in packages,'共享动画蓝图尚未生成')
                else:packages.append(host)
                if p.get('reuse_widget',p.get('reuse_host')):
                    require(widget+'/WBP_Cloak' in packages,'共享面板尚未生成')
                else:packages.extend(widget+'/'+n for n in ['WBP_Cloak','BP_SPOptions','WBP_SPDisk'])
        packages+=sorted(textures);require(len(packages)==len(set(packages)),'目标重复')
        # UE 5.4's legacy CookSinglePackage follows hard references. Only
        # cook the explicit manifest: external materials, physics and rigs
        # are supplied by the game and must stay external in the final store.
        for p in plans:check_sidecar(p)
        status('烘焙 Windows 资源');ue(['-run=Cook','-CookSinglePackageNoRefs',*['-Package='+pkg for pkg in packages],'-SkipZenStore','-TargetPlatform=Windows'],'cook')
        cooked=project/'Saved/Cooked/Windows';meta=cooked/'SilverPalace/Metadata'
        stage=OUT/'checking';stage.mkdir()
        uid=lambda pkg:id64(pkg).to_bytes(8,'little')+bytes.fromhex('00000001')
        mode=job.get('hair_mode','ORIGINAL')
        require(mode in ('ORIGINAL','SEPARATE'),'未知身体头发合包方式')
        # Ashley: retain the single tested controller/texture policy regardless of
        # layout. Use the actual rebuilt store size, never infer it from slot count.
        auto=bool(job.get('auto_merge')) and mode=='SEPARATE'
        split=partitions(name,plans,packages,extra) if mode=='SEPARATE' else []
        attempts=[(name,plans,packages)] if auto or not split else split[:]
        combined={};rows={};manifest=[];header_ids=set()
        for seq,(container,owners,assets) in enumerate(attempts):
            io=base/'io'/str(seq);io.mkdir();lines=[];changes=[]
            suffix='' if not seq else str(seq)
            status(f'构建容器 {container}')
            for pkg in assets:
                rel='SilverPalace/Content/'+pkg[6:]+'.uasset';f=cooked/rel
                require(f.is_file() and f.with_suffix('.uexp').is_file(),'缺少烘焙目标 '+rel)
                for ext in ['.uasset','.ubulk','.uptnl']:
                    path=f.with_suffix(ext)
                    if path.exists():lines.append(f'"{path}" "../../../{path.relative_to(cooked).as_posix()}"')
            status('UnrealPak 生成容器');(io/'io.txt').write_text('\n'.join(lines)+'\n',encoding='utf8')
            (io/'cmd.txt').write_text(f'-Output="{io/container}.utoc" -ContainerName={container} -ResponseFile="{io/"io.txt"}"\n',encoding='utf8')
            (io/'marker.txt').write_text(container);(io/'pak.txt').write_text(f'"{io/"marker.txt"}" "../../../SilverPalace/Content/SP_Manifest/{container}.txt"\n',encoding='utf8')
            call(pak,[f'-CreateGlobalContainer={io/"global.utoc"}',f'-CookedDirectory={cooked}',f'-PackageStoreManifest={meta/"packagestore.manifest"}',f'-ScriptObjects={meta/"scriptobjects.bin"}',f'-Commands={io/"cmd.txt"}',*FLAGS],project,'io'+suffix)
            call(pak,[str(io/(container+'.pak')),f'-Create={io/"pak.txt"}',*FLAGS],project,'pak'+suffix);call(pak,[str(io/(container+'.pak')),'-Test',*FLAGS],project,'test'+suffix)
            status('适配 V3 版本与 LOD，核对材质和容器哈希');toc,chunks=read(io/(container+'.utoc'));cid=next(k for k in chunks if k[11]==6)
            require({k for k in chunks if k[-1]==1}=={uid(pkg) for pkg in assets},'实际包路径与计划不符')
            for p in owners:
                k=uid(p['package']);chunks[k],paths=make_mesh(chunks[k],p['screens'],p['rendering'],plan=p);changes.append((id64(p['package']),paths,p['rendering']))
            chunks[cid]=new_store(chunks[cid],changes)
            header_bytes=len(chunks[cid])
            padding=(-header_bytes)%16
            if auto and seq==0 and padding!=8:
                status(f'合包容器头 {header_bytes} 字节，尾部填充 {padding} 字节，改用分包')
                attempts.extend(split)
                del chunks
                continue
            # Check EVERY emitted container, including auxiliary palette PNGs and
            # standalone texture exports. Preserve the existing auto split decision.
            raw_header_bytes=header_bytes
            chunks[cid]=finalize_store(chunks[cid])
            header_bytes=len(chunks[cid])
            padding=(-header_bytes)%16
            reserve=header_bytes-raw_header_bytes
            require(padding==8 and reserve in (0,8),'未能生成预期容器头 '+container)
            if reserve:status(f'{container} · 包头补齐 {raw_header_bytes} → {header_bytes} 字节')
            status(f'容器头 {header_bytes} 字节，尾部填充 {padding} 字节')
            dest=stage/(container+'.utoc');put_container(toc,chunks,dest)
            shutil.copyfile(io/(container+'.pak'),dest.with_suffix('.pak'))
            info,contents=read(dest)
            entries=store_rows(contents[cid])
            # Verify the serialized logical length, physical span and zero tail.
            header_off,logical=next(info.entry(j)[1:] for j in range(info.n) if info.entry(j)[0]==cid)
            physical,stored,raw,codec=info.block(header_off//info.bs)
            require(header_off%info.bs==0 and logical==header_bytes and not codec and
                    stored==raw==min(info.bs,header_bytes),'容器头物理区间错误')
            with dest.with_suffix('.ucas').open('rb') as fh:
                fh.seek(physical)
                require(fh.read(header_bytes)==contents[cid] and fh.read(padding)==bytes(padding),'容器头回读或尾部填充异常')
            require(padding==8 and (-logical)%16==8,'最终容器尾部填充错误 '+container)
            require(set(entries)=={id64(asset) for asset in assets},'分包路径错误 '+container)
            require(cid not in header_ids and rows.keys().isdisjoint(entries),'容器编号或资源路径重复')
            header_ids.add(cid);rows.update(entries)
            require(combined.keys().isdisjoint(contents),'数据块重复 '+container)
            combined.update(contents)
            manifest.append(dict(name=container,packages=assets,blocks=info.blocks,version=info.version,
                                 header_bytes=header_bytes,header_padding=padding,header_extension=reserve,imports=sum(map(len,entries.values()))))
            del contents,chunks
        back=combined
        require(set(rows)=={id64(pkg) for pkg in packages},'合并清单不符')
        for p in plans:check_sidecar(p)
        checks=[verify(back[uid(p['package'])],p) for p in plans]
        verify_replacements(plans,checks)
        for p in plans:
            if not (p['controls'] or dynamics(p)):continue
            host=p['namespace']+'/ABP_CloakHost'
            if p.get('passive_palette'):
                require(id64(host) not in rows and id64(host) not in rows[id64(p['package'])]
                        and host.encode() not in back[uid(p['widget_namespace']+'/WBP_Cloak')],'被动配色残留头发动画引用')
            else:
                require(set(rows[id64(host)])=={id64(v) for v in (p['skeleton'],p['post']) if v},'动画引用发生变化')
            require(id64(p['skeleton']) not in rows,'不能覆盖游戏原始骨架')
            if dynamics(p):
                _,anim_names,_,_,_=getbody(back[uid(host)])
                require('AnimNode_AnimDynamics' in anim_names,'动画蓝图缺少 UE 物理节点')
                for chain in p['physics_chains']:
                    if chain.get('spheres'):
                        require('SphericalLimits' in anim_names and 'LimitRadius' in anim_names and 'DrivingBone' in anim_names,'成品物理蓝图中碰撞球数据缺失')
                    if chain['enabled']:
                        require(all(re.sub(r'_(0|[1-9][0-9]*)$','',n) in anim_names or n in anim_names for n in chain['bones']),'成品动画中物理骨名不完整')
                if not p.get('reuse_widget'):
                    target=(p.get('widget_namespace',p['namespace'])+'/WBP_Cloak' if p['controls']
                            else p['namespace']+'/WBP_SPMotion')
                    observer=back[uid(target)]
                    require(calls(observer,'SkeletalMeshComponent/SetDisablePostProcessBlueprint')
                            and all(x in observer for x in (b'SPInspectMotion',b'SPPreviousMotion')),
                            '成品缺少预览物理恢复逻辑')
            if not p['controls']:
                helper=p['namespace']+'/WBP_SPMotion'
                require(not rows[id64(helper)] and (helper+'.WBP_SPMotion_C').encode() in back[uid(host)],
                        '无开关版物理观察器软引用或依赖异常')
                motion=back[uid(helper)]
                require(not any(calls(raw,symbol) for raw in (motion,back[uid(host)]) for symbol in
                                ('PlayerController/IsInputKeyDown','GameplayStatics/SaveGameToSlot',
                                 'PlayerController/ShowMouseCursor','SkinnedMeshComponent/ShowMaterialSection'))
                        and b'WBP_Cloak' not in motion and b'WBP_Cloak' not in back[uid(host)],
                        '预览物理引入了多余的面板操作')
                continue
            path=p.get('widget_namespace',p['namespace'])+'/'
            for c in p['controls']:
                for img in palette_packages(c):
                    require(img in textures and (img+'.'+img.split('/')[-1]).encode() in back[uid(path+'WBP_Cloak')],'成品缺少配色图或软路径 '+img)
            if artwork:
                pic=p['panel_image']
                require(pic in textures and (pic+'.'+pic.rsplit('/',1)[-1]).encode() in back[uid(path+'WBP_Cloak')],
                        '背景图或控件软引用缺失')
            deps=lambda item:set(rows[id64(path+item)])
            host_blob=back[uid((p['widget_namespace'] if p.get('passive_palette') else p['namespace'])+'/ABP_CloakHost')]
            require((path+'WBP_Cloak.WBP_Cloak_C').encode() in host_blob,'动画蓝图缺少面板软引用')
            require(not deps('WBP_Cloak') and not deps('BP_SPOptions'),'面板或存档引入额外加载依赖')
            require(deps('WBP_SPDisk')=={id64(path+'BP_SPOptions'),id64(path+'WBP_Cloak')},'延迟存档模块引用不正确')
            require((path+'WBP_SPDisk.WBP_SPDisk_C').encode() in back[uid(path+'WBP_Cloak')],'缺少存档模块路径')
        report=[]
        for pkg in packages:
            a=back[uid(pkg)];h=U('<13I',a)
            if h[1]>h[12]+4:
                pp,_=_parse_name_batch(a[h[12]:h[1]]);require([id64(path) for path in pp]==rows[id64(pkg)],'依赖索引错位 '+pkg)
            if pkg in textures:
                report.append(verify_texture(back,uid(pkg),textures[pkg]))
        require(not set(skipped).intersection(packages),'发现意外包含的占位图')
        hashes={f.name:digest(f) for f in stage.iterdir()};require(len(hashes)==3*len(manifest),'输出数量错误');archive=OUT/(name+'.zip.part')
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=5) as z:
            for f in stage.iterdir():z.write(f,f.name)
        with zipfile.ZipFile(archive) as z:require({k:hashlib.sha256(z.read(k)).hexdigest() for k in z.namelist()}==hashes,'ZIP 校验未通过')
        save(OUT/'verified.json',dict(meshes=checks,packages=packages,textures=report,skipped=list(skipped.values()),sha256=hashes,containers=manifest,blocks=sum(r["blocks"] for r in manifest),version=info.version))
        stage.rename(OUT/'package');archive.rename(archive.with_suffix(''))
        if artwork:(OUT/'panel_background.png').unlink(missing_ok=True)
        for i in range(len(plans)):(OUT/f'{i}.blend').unlink(missing_ok=True)
    status((f'完成 · 共 {len(manifest)} 组三件套，请一起安装 · ' if len(manifest)>1 else '完成 · 一组三件套 · ')+str(len(plans))+' 个网格，'+str(len(textures))+' 张贴图'+(f'，跳过 {len(skipped)} 张极小图' if skipped else ''))
if __name__=='__main__':
    try:run()
    except Exception as exc:
        traceback.print_exc();status('失败 · '+str(exc));sys.exit(1)
