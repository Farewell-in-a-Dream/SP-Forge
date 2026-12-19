# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare sibling mesh plans. No temporary Blender objects in the user's scene."""
import copy,hashlib,re
from pathlib import Path
import numpy as np
from . import bridge
from .delivery import require,resolve_source,profile
from .sidecar import sidecar_stamp


def expand_variants(plans,targets,mode):
    manual={p['package'] for p in plans}
    for p,obj in list(zip(plans,targets)):
        path=Path(p['root'])/p['character_path']
        # A counterpart is defined by removing exactly one StateNN segment.
        # Never guess the suffix or limit the mesh to a list of character parts.
        if re.search(r'_State[0-9]+_',path.stem):continue
        siblings=[]
        for x in sorted(path.parent.glob('*.uemodel')):
            plain,n=re.subn(r'_State[0-9]+_', '_',x.stem)
            if n==1 and plain==path.stem:siblings.append(x)
        src=None
        for other in siblings:
            layout=resolve_source(other)
            if layout['package'] in manual:continue
            require(layout['root']==p['root'],'变体文件超出已选择的角色文件夹')
            if src is None:src=bridge.read_model(path,.01)[2]
            leaf,ver,dst,digest=bridge.read_model(other,.01)
            require(ver==10 and leaf==other.stem and dst.lods,'自动添加变体需要同名的 UEFormat v10 网格')
            a=src.skeleton.bones;b=dst.skeleton.bones;lod=dst.lods[0]
            bridge.validate(lod,dst.skeleton)
            require(len(a)==len(b)==p.get('native_count',p['bone_count']) and [(j.name,j.parent_index) for j in a]==[(j.name,j.parent_index) for j in b], '变体骨架名或父级不兼容，请分别制作')
            for x,y in zip(a,b):
                require(np.linalg.norm(np.subtract(x.position,y.position))<=.00002 and np.allclose(x.rotation,y.rotation,atol=1e-6,rtol=0) and np.allclose(x.scale,y.scale,atol=1e-6,rtol=0),'变体静置姿势差异过大 '+x.name)
            stamp=sidecar_stamp(other)
            candidate=bridge.read_sidecar(other,0,layout['package'],include_record=True)
            require(not stamp or candidate['source'],'；'.join(candidate['warnings']))
            require(stamp==sidecar_stamp(other),'变体属性 JSON 正在变化，请待导出完成后重试')
            meta=dict(candidate,layout=layout,name=leaf,sha256=digest)
            bridge.apply_known_profile(meta,dst,digest,lod,0)
            meta['package']=meta.get('package') or layout['package'];meta['slot_source']=meta.get('slots',[])
            slots,_,basis=bridge.map_slots(lod,meta,[]);meta.update(slots=slots,slot_basis=basis)
            require(meta['package']==layout['package'] and len(slots)==len(lod.materials)==p['original_slots'] and
                    all(x['name']==y['slot'] and x['material_path']==y['material'] and len(x['sections'])==1 and x['sections'][0][0]==i for i,(x,y) in enumerate(zip(slots,p['slots']))),'变体原始槽或材质绑定不匹配')
            refs=profile(meta,candidate=candidate)
            require(('hair_profile' in refs)==('hair_profile' in p),'变体与当前网格的头发属性结构不同，请分别核对')
            require(refs['skeleton']==p['skeleton'] and refs['post']==p['post'] and len(refs['screens'])==len(p['screens']),'变体骨架、后处理动画或 LOD 配置不匹配')
            require(len(lod.uvs)==p['uv_count'] and len(lod.colors)==1 and not lod.morphs and not src.lods[0].morphs,'变体 UV、顶点色或形态键不兼容')
            q=copy.deepcopy(p);q.update(**layout,**refs,object=leaf,source_sha256=digest,textures=[],skipped=[],notices=[],
                sidecar_source=meta['source'],sidecar_sha256=meta['sidecar_sha256'],
                namespace='/Game/SPForge/'+p['character']+'/M'+hashlib.sha256(layout['package'].encode()).hexdigest()[:12],
                variant=dict(mode=mode,source=p['character_path'],source_sha256=p['source_sha256']))
            plans.append(q);targets.append(obj);manual.add(q['package'])
