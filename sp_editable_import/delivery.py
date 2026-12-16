# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict FModel source paths. No writes to the exported character directory."""
from pathlib import Path
import hashlib, json, re, math, struct

SUFFIX=('silverpalace','content','artres','charres','hero')
DEFAULT_SCREENS=[1.28,.316,.167,.116,.088]
KEYS=['F7','F6','F5','F4','F3','F2','F1','F9','F10','F11','F12','F8']+['NumPad'+str(i) for i in range(10)]+list('ABCDEFGHIJKLMNOPQRSTUVWXYZ')+list('1234567890')
MODIFIERS=('NONE','Alt','Ctrl','Shift')

def chord(mod,key):
    require(mod in MODIFIERS and key in KEYS,'未知快捷键')
    return key if mod=='NONE' else mod+'+'+key

def valid_key(key):
    parts=key.split('+')
    return parts[-1] in KEYS and (len(parts)==1 or (len(parts)==2 and parts[0] in MODIFIERS[1:]))

def require(ok,msg):
    if not ok:raise ValueError(msg)

def digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def hero_root(path):
    p=Path(path).resolve(strict=True)
    require(p.is_dir() and tuple(x.casefold() for x in p.parts[-6:-1])==SUFFIX and re.fullmatch('[a-zA-Z0-9_-]+',p.name),
            '请精确选择 SilverPalace/Content/ArtRes/CharRes/Hero/角色名 目录，比如 Munin')
    return p

def models(path):
    root=hero_root(path)
    return sorted(str(p.relative_to(root)) for p in root.rglob('*.uemodel') if p.is_file() and p.resolve().is_relative_to(root) and 'meshes' in (s.casefold() for s in p.relative_to(root).parts[:-1]))

def valid_pkg(pkg):
    require(isinstance(pkg,str) and re.fullmatch(r'/Game(?:/[A-Za-z0-9_-]+)+',pkg),'无效的 UE 长包名 '+str(pkg)[:120]);return pkg

def resolve_source(path):
    p=Path(path).resolve(strict=True)
    root=next((x for x in p.parents if tuple(n.casefold() for n in x.parts[-6:-1])==SUFFIX),None)
    require(root is not None,'网格不在 SilverPalace/Content/ArtRes/CharRes/Hero/角色名 目录下')
    root=hero_root(root);content=root.parents[3];rel=p.relative_to(root)
    require('meshes' in [s.casefold() for s in rel.parts[:-1]] and p.suffix.casefold()=='.uemodel' and p.is_file(),'请选择角色目录 Meshes 下的 .uemodel')
    return dict(root=str(root),content=str(content),character_path=rel.as_posix(),character=root.name,
                package=valid_pkg('/Game/'+p.relative_to(content).with_suffix('').as_posix()))

def local(layout,pkg,ext):
    path=Path(layout['content']).joinpath(*valid_pkg(pkg).split('/')[2:]).with_suffix(ext).resolve()
    require(path.is_relative_to(Path(layout['root'])),'引用越出当前角色目录');return path

def texture_format(png,kind):
    # UE PNG exports discard platform compression metadata. Prefer an explicit
    # FModel Texture2D property export when supplied alongside the image.
    spec=dict(kind=kind,pixel_format='PF_BC5' if kind=='normal' else 'PF_BC7',srgb=kind=='color',format_source='rule')
    for f in (png.with_suffix('.props.json'),png.with_suffix('.json')):
        if not f.is_file():continue
        require(f.resolve().parent==png.resolve().parent and f.stat().st_size<=16*1024**2,'无效贴图属性文件 '+f.name)
        doc=json.loads(f.read_text(encoding='utf-8-sig'))
        for entry in (doc if isinstance(doc,list) else [doc]):
            if not isinstance(entry,dict) or entry.get('Type','Texture2D')!='Texture2D' or entry.get('Name',png.stem)!=png.stem:continue
            props=entry.get('Properties',entry);data=entry.get('PlatformData') or {}
            fmt=entry.get('PixelFormat') or data.get('PixelFormat') or props.get('PixelFormat')
            srgb=props.get('SRGB',props.get('sRGB'))
            if fmt is not None:
                fmt=str(fmt).split('::')[-1].upper()
                require(fmt in ('PF_BC5','PF_BC7'),'当前只验证过 BC5、BC7。原格式为 '+fmt+'，已停止构建 '+f.name)
                spec.update(pixel_format=fmt,format_source=f.name)
                if fmt=='PF_BC5':spec.update(kind='normal',srgb=False)
            if srgb is not None:
                require(type(srgb) is bool and not (spec['pixel_format']=='PF_BC5' and srgb),'不兼容的 SRGB 属性 '+f.name)
                spec.update(srgb=srgb,format_source=f.name)
            if spec['pixel_format']=='PF_BC7':spec['kind']='color' if spec['srgb'] else 'masks'
            if fmt or srgb is not None:return spec
    return spec

# Front and back may have separate originals. Each is restored independently.
FRONT_PARAMS=('BaseMap','PM_Diffuse')
COLOR_PARAMS=(*FRONT_PARAMS,'BaseMap_Backface')

def texture_package(ref):
    path=ref.get('ObjectPath') if isinstance(ref,dict) else None
    return path.split('.',1)[0] if isinstance(path,str) else ''

def front_color(textures):
    # FModel may associate PM_Diffuse with BaseMap_Backface. Only write
    # aliases that originally pointed at the selected front texture.
    if not isinstance(textures,dict):return '',[]
    paths={k:texture_package(textures.get(k)) for k in FRONT_PARAMS}
    primary=next((v for v in paths.values() if v),'')
    return primary,[k for k,v in paths.items() if primary and v==primary]

def texture_refs(layout,slots,*,bound_only=False,required=()):
    found={};allowed='/Game/ArtRes/CharRes/Hero/'+layout['character']+'/'
    for mi in sorted({s['material_path'] for s in slots}):
        if not mi.startswith(allowed):continue
        f=local(layout,mi,'.json')
        if not f.is_file():continue
        require(f.stat().st_size<32*1024**2,'材质 JSON 过大')
        data=json.loads(f.read_text(encoding='utf-8-sig'));data=data.get('Textures',{}) if isinstance(data,dict) else {}
        for param,ref in data.items():
            pkg=texture_package(ref)
            if not pkg.startswith(allowed) or '/Textures/' not in pkg:continue
            f=local(layout,pkg,'.png')
            if not f.is_file():continue
            kind='normal' if pkg.lower().endswith('_n') or 'normal' in param.lower() else ('color' if pkg.lower().endswith(('_d','_e','_bc')) or param in COLOR_PARAMS else 'masks')
            if pkg not in found:found[pkg]=dict(package=pkg,relative=f.relative_to(layout['root']).as_posix(),kind=kind,sha256=digest(f))
            elif kind!='masks':found[pkg]['kind']=kind
    root=hero_root(layout['root'])
    # Per-part mode reads only the selected material references plus explicit
    # palette files. Never infer ownership from a substring of the PNG name.
    candidates=([local(layout,pkg,'.png') for pkg in sorted(required)] if bound_only else sorted(root.rglob('*.png')))
    for png in candidates:
        if 'textures' not in [x.lower() for x in png.relative_to(root).parts[:-1]]:continue
        require(png.resolve().is_relative_to(root),'贴图超出角色目录')
        pkg=valid_pkg('/Game/'+png.relative_to(layout['content']).with_suffix('').as_posix())
        if pkg not in found:
            kind='normal' if pkg.lower().endswith('_n') else 'color' if pkg.lower().endswith(('_d','_e','_bc')) else 'masks'
            found[pkg]=dict(package=pkg,relative=png.relative_to(root).as_posix(),kind=kind,sha256=digest(png))
    for row in found.values():
        png=root/row['relative']
        with png.open('rb') as stream:head=stream.read(24)
        require(head[:8]==b'\x89PNG\r\n\x1a\n' and head[12:16]==b'IHDR','无效 PNG '+png.name)
        width,height=struct.unpack('>II',head[16:24]);require(width and height,'无效尺寸 '+png.name)
        row['input_size']=[width,height]
        if width*height<256*256:row['skip']='像素总数小于 256×256，沿用游戏原图'
        else:row.update(texture_format(png,row['kind']))
    return found

def color_binding(layout,mi):
    f=local(layout,mi,'.json')
    require(f.is_file() and f.stat().st_size<32*1024**2,'缺少材质实例 JSON '+f.name)
    data=json.loads(f.read_text(encoding='utf-8-sig'))
    textures=data.get('Textures',{}) if isinstance(data,dict) else {}
    pkg,params=front_color(textures)
    require(pkg,'该实例未提供 BaseMap 或 PM_Diffuse，无法添加底色配色 '+f.stem)
    png=local(layout,pkg,'.png')
    require('/Textures/' in pkg and png.is_file(),'原底色 PNG 不在角色 Textures 内 '+png.name)
    back=texture_package(textures.get('BaseMap_Backface'));aliases=[]
    if back:
        back_file=local(layout,back,'.png')
        require('/Textures/' in back and back_file.is_file(),'缺少原背面底色 PNG '+back_file.name)
        if back==pkg:params.append('BaseMap_Backface')
        else:
            if texture_package(textures.get('PM_Diffuse'))==back:aliases.append('PM_Diffuse')
            aliases.append('BaseMap_Backface')
    return pkg,params+aliases,back,aliases

def base_map(layout,mi):
    return color_binding(layout,mi)[:2]

def palette_packages(control):
    yield from control.get('images',())
    if control.get('back_original'):yield control['back_original']

def color_file(layout,base,png):
    png=Path(png).resolve();folder=local(layout,base,'.png').parent
    require(png.is_file() and png.parent==folder and png.suffix.lower()=='.png','请把配色 PNG 放进原底色所在目录 '+str(folder))
    require(re.fullmatch('[A-Za-z0-9_-]+',png.stem),'配色文件名请用英文、数字、下划线或连字符')
    return valid_pkg(base.rsplit('/',1)[0]+'/'+png.stem)

def include_colors(plans):
    # Resolve formats across the whole batch before deduplicating PNGs. A file
    # picked by the second mesh may have been classified as a mask by the first.
    rows={};required=set();layout=plans[0]
    for plan in plans:
        for spec in plan['textures']:
            name=spec['package'];old=rows.setdefault(name,spec)
            require(old['sha256']==spec['sha256'],'预检期间文件已变化 '+name)
            if spec['kind']!='masks':rows[name]=spec
        for c in plan['controls']:
            if c.get('kind')=='texture':
                required.update(palette_packages(c))
    if required:
        # Extra colors are arbitrary English names. Reject normal/mask images
        # explicitly bound by any of the selected material instances.
        reserved=set()
        for mi in {s['material'] for p in plans for s in p['slots']}:
            if not mi.startswith('/Game/ArtRes/CharRes/Hero/'+layout['character']+'/'):continue
            f=local(layout,mi,'.json')
            if not f.is_file():continue
            data=json.loads(f.read_text(encoding='utf-8-sig'))
            for k,v in (data.get('Textures',{}) if isinstance(data,dict) else {}).items():
                if k not in COLOR_PARAMS and not k.startswith('T_'):reserved.add(texture_package(v))
        for pkg in sorted(required):
            png=local(layout,pkg,'.png');spec=rows.get(pkg)
            require(spec and pkg not in reserved,'配色缺失、过小或为其他用途贴图 '+png.name)
            fmt=texture_format(png,'color')
            require(fmt['pixel_format']=='PF_BC7' and fmt['srgb'],'原底色及配色须为 BC7 sRGB '+png.name)
            spec.update(fmt)
    require(len(rows)==len({k.lower() for k in rows}),'贴图包名大小写冲突')
    for plan in plans:plan['textures']=[]
    plans[0]['textures']=list(rows.values())

def texture_changes(meta,mode,skipped=None,controls=()):
    required={image for c in controls for image in palette_packages(c)}
    require(not required or mode!='NONE','已配置配色，请选择完整打包或仅改动')
    if mode=='NONE':return []
    base=meta['texture_baseline'];now=texture_refs(meta['layout'],meta['slots'],bound_only=mode=='BOUND',required=required);diff=[]
    if mode!='BOUND':
        for pkg in base:
            if base[pkg].get('skip'):continue
            require(pkg in now,'导入时存在的贴图已缺失，请还原或选择不打包贴图 '+pkg.rsplit('/',1)[1])
    for pkg,row in now.items():
        if row.get('skip'):
            if skipped is not None:skipped.append(row)
            continue
        if mode in ('ALL','BOUND') or pkg in required or any(base.get(pkg,{}).get(k)!=row[k] for k in ('sha256','pixel_format','srgb')):diff.append(row)
    return diff

def profile(meta):
    pkg=meta['package']; layout=meta['layout']; sk=meta.get('skeleton');extra=meta.get('extra_refs',{})
    if meta.get('profile') and layout['character']=='Munin' and re.fullmatch('SK_MuninDefault_C_(State01_)?Body01',meta['name']):
        sk=pkg.replace('_State01_Body01','_Body01')+'_Skeleton'
        return dict(skeleton=sk,phys=pkg+'_PhysicsAsset',shadow=pkg+'_Physics_Shadow',rendering=pkg+'_Physics_Rendering',
                    post='/Game/LogicRes/DevelopGame/CharacterComponents/Base/AnimBP/PABP/SP_PABP_Munin',screens=DEFAULT_SCREENS)
    require(meta.get('source') and meta['slot_source'] and meta['slot_basis']!='仅导出段','请在 .uemodel 旁补齐同名 SkeletalMesh 属性 JSON，再点导出检查即可自动补读')
    refs=dict(skeleton=sk,phys=meta.get('physics'),shadow=extra.get('shadow'),rendering=extra.get('rendering'),post=meta.get('post_process'))
    hair=None
    if re.search(r'_Hair[0-9]*$',meta['name'],re.I):
        from .sidecar import _load_candidate, _select_mesh, sidecar_paths, read_sidecar
        from .pipeline.hair_profile import read_hair_profile
        model=Path(layout['root'])/layout['character_path']
        path=Path(meta['source'])
        require(path in sidecar_paths(model) and path.resolve().parent==model.parent,'头发属性必须在源网格旁')
        document,error=_load_candidate(path);require(document is not None,error or '找不到头发网格属性 JSON')
        record,error=_select_mesh(document,model.stem);require(record is not None,error)
        props=record.get('Properties',record)
        if 'MaterialSlotDynamicParameters' in props or not all(refs.values()):
            hair=read_hair_profile(record,[row['name'] for row in meta['slots']])
            require(hair and hair['rendering']==refs['rendering'] and hair['screens']==extra.get('screens'),'头发属性与已导入网格不一致')
            require([row['material'] for row in hair['material_slots']]==[s['material_path'] for s in meta['slots']], '头发的材质路径已变化')
            current=read_sidecar(model,0,pkg)
            require(current['source']==str(path) and current['skeleton']==sk and current.get('package')==pkg and current['extra_refs']==extra,
                    '头发骨架、资源引用或 LOD 属性已变化，请核对导入源')
            require(not any(k in props or k in record for k in ('PhysicsAsset','Physics','ShadowPhysicsAsset','PostProcessAnimBlueprint','PostProcessAnimationBlueprint','PostProcessAnimInstance'))
                    and not any(refs[k] for k in ('phys','shadow','post')), '该头发的物理或后处理配置与已验证结构不同')
    for k,p in refs.items():
        if hair and k in ('phys','shadow','post'):continue
        require(p,'属性 JSON 缺少 '+k+'，不能猜测目标路径');valid_pkg(p)
    if hair:refs['hair_profile']=hair
    values=extra.get('screens',[])
    require(1<=len(values)<=12 and all(isinstance(v,(int,float)) and math.isfinite(v) and v>0 for v in values) and all(a>b for a,b in zip(values,values[1:])),'请提供含完整 LODInfo.ScreenSize 的网格属性 JSON')
    return dict(**refs,screens=values)

def rig_signature(rig):
    # Pose mode changes and weight painting are allowed. A renamed/reparented
    # bone, or a changed rest transform, invalidates the source rig contract.
    rows=[(b.name,b.parent.name if b.parent else '',[int(round(x*10000)) for row in b.matrix_local for x in row]) for b in rig.data.bones]
    return hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest()

def bind(obj):
    meta=json.loads(obj['sp_origin']);layout=resolve_source(meta['file'])
    if not meta.get('package'):meta['package']=layout['package']
    require(layout['package']==meta['package'] and Path(meta['file']).stem==meta['name'],'源文件路径与导出包名不符')
    meta['layout']=layout
    if 'texture_baseline' not in meta:meta['texture_baseline']=texture_refs(layout,meta['slots'])
    rig=obj.find_armature()
    if rig and not meta.get('rest_rig'):meta['rest_rig']=rig_signature(rig)
    obj['sp_origin']=json.dumps(meta,ensure_ascii=False,separators=(',',':'))
    obj['sp_manifest_digest']=hashlib.sha256(obj['sp_origin'].encode()).hexdigest()
    obj['sp_root']=layout['root']
    return meta

def validate_source(obj):
    require(obj.get('sp_manifest_digest')==hashlib.sha256(obj['sp_origin'].encode()).hexdigest(),'源绑定已被更改，请重新导入原文件')
    meta=json.loads(obj['sp_origin']);layout=resolve_source(meta['file']);require(layout==meta['layout'] and layout['root']==obj['sp_root'] and meta['package']==layout['package'],'角色根目录或长包名已变化')
    require(meta['sha256']==digest(meta['file']),'原始 uemodel 已变化，请重新导入核对')
    require(meta['lod_index']==0 and abs(meta['scale']-.01)<1e-6,'只支持厘米转米的 LOD0')
    from .refresh_sidecar import refresh_metadata
    return refresh_metadata(obj,meta)
