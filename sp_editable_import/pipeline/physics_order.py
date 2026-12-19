# SPDX-License-Identifier: GPL-3.0-or-later
"""Reorder only our cooked inline mesh. UE imports FBX bones depth-first, so
a new branch on the head can otherwise renumber the entire lower hierarchy."""
import struct
from sp54layout import R
from sp_index import check


def append_chains(export, native_start, names, plan, lod):
    raw=bytearray(export)
    r=R(export,native_start+62)
    r.arr(40)
    info_start=r.p+4
    rows=list(struct.iter_unpack('<IIi',r.arr(12)))
    pose_start=r.p+4
    poses=r.arr(80)
    map_start=r.p+4
    lookup=list(struct.iter_unpack('<IIi',r.arr(12)))
    n=len(rows)
    check(len(poses)==80*n and len(lookup)==n and 0<n<65536,'骨架序列长度错误')
    original=[names[i]+('_'+str(num-1) if num else '') for i,num,_ in rows]
    order=[x[0] for x in plan['native_bones']]+[s for c in plan['physics_chains'] for s in c['bones']]
    check(len(order)==len(set(order))==n and set(order)==set(original),'FBX 改变了原骨或新增骨的名称，请检查重名和特殊字符')
    check(all(0<=i<n and rows[i][:2]==(name,num) for name,num,i in lookup)
          and len(set(i for _,_,i in lookup))==n,'骨骼名字映射无效')
    before={k:i for i,k in enumerate(original)}
    after={k:i for i,k in enumerate(order)}
    remap=[after[name] for name in original]
    for new,name in enumerate(order):
        old=before[name];key,num,parent=rows[old]
        check((-1==parent and new==0) or (0<=parent<n and remap[parent]<new),'骨链父级次序无效 '+name)
        struct.pack_into('<IIi',raw,info_start+new*12,key,num,remap[parent] if parent>=0 else -1)
        struct.pack_into('<IIi',raw,map_start+new*12,key,num,new)
        raw[pose_start+new*80:pose_start+(new+1)*80]=poses[old*80:(old+1)*80]

    def indices(sorted_ids):
        at=r.p+4
        src=[v[0] for v in struct.iter_unpack('<H',r.arr(2))]
        check(all(i<n for i in src),'LOD 骨骼索引越界')
        vals=[remap[i] for i in src]
        if sorted_ids:vals.sort()
        else:check([original[i] for i in src]==[order[i] for i in vals],'局部蒙皮调色板变化')
        struct.pack_into('<%dH'%len(vals),raw,at,*vals)
        return set(vals)

    check(r.i()==1 and r.i()==1 and r.p==lod['start'],'物理链导出需要单个已烘焙的 LOD0')
    r.skip(10)
    required=indices(True)
    used=set()
    for _ in range(r.i()):
        _,mask,*_=r.f('BBHIIIBIIII')
        # UE vertex weights index the section-local palette. Never sort this array.
        used.update(indices(False))
        r.skip(30)
        if not mask&1:r.arr(4);r.arr(8)
        check(r.i()==0,'存在未启用的分段')
    active=indices(True)
    check(used.issubset(active) and active.issubset(required),'物理链的蒙皮骨未被 LOD 激活')
    check(raw[r.p:]==export[r.p:] and len(raw)==len(export),'意外修改顶点缓冲区')
    return bytes(raw)
