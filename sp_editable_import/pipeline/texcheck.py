# SPDX-License-Identifier: GPL-3.0-or-later
"""Read and validate locally built texture exports. Never write the FModel directory."""
import struct
from delivery import require,texture_never_stream

def prepare_png(copy,spec):
    # Resolve this again in the worker, including jobs prepared before an update.
    require(type(spec.get('never_stream',False)) is bool,'无效的流送设置 '+copy.name)
    spec['never_stream']=spec.get('never_stream',False) or texture_never_stream(spec['package'])
    with copy.open('rb') as f:hdr=f.read(29)
    require(hdr[:8]==b'\x89PNG\r\n\x1a\n' and hdr[12:16]==b'IHDR','无效 PNG '+copy.name)
    w,h=struct.unpack('>II',hdr[16:24]);spec['input_size']=[w,h];spec['size']=[w,h]
    require((w*h>=256*256 or spec.get('format_source')=='panel') and w%4==0 and h%4==0,'BC5 / BC7 需要宽高为 4 的倍数 '+copy.name)

# UE 5.4 BulkData.h and IoChunkId.h. Our cooked Texture2D has one export,
# one bulk-map entry per mip, and separate address spaces for .ubulk and .uptnl.
_AT_END = 1 << 0
_SEPARATE = 1 << 8
_OPTIONAL = 1 << 11
_MAPPED = 1 << 12
_ENTRY = struct.Struct('<qqqII')


def _verify_mips(a, table, end, e, pos, w, h, sizes, pkg):
    leaf = pkg.rsplit('/',1)[-1]
    require(table+8 <= end <= len(a) and pos+8 <= len(e), '贴图数据表截断 '+leaf)
    pad, = struct.unpack_from('<Q',a,table)
    table += 8 + pad
    require(pad < 8 and table+8 <= end, '贴图数据表对齐异常 '+leaf)
    length, = struct.unpack_from('<Q',a,table)
    table += 8
    first,count = struct.unpack_from('<ii',e,pos)
    pos += 8
    require(first==0 and 1 <= count <= max(w,h).bit_length() and
            length==count*_ENTRY.size and table+length==end, '贴图分级数据表异常 '+leaf)
    used = {'bulk':0, 'optional':0}
    for level in range(count):
        label = f'{leaf} 第 {level} 级（{w}×{h}）'
        require(pos+4 <= len(e) and struct.unpack_from('<i',e,pos)[0]==level, label+' 数据索引异常')
        pos += 4
        offset,_,size,flags,_ = _ENTRY.unpack_from(a,table+level*_ENTRY.size)
        # Both BC5 and BC7 store 16 bytes per 4x4 block, even at 1x1.
        expected = ((w+3)//4)*((h+3)//4)*16
        require(size==expected and offset>=0, label+f' 数据长度异常，应为 {expected} 字节，实际 {size} 字节')
        if flags & _AT_END:
            require(flags & _SEPARATE and not flags & _MAPPED, label+' 未识别的外置数据类型')
            kind = 'optional' if flags & _OPTIONAL else 'bulk'
            available = sizes[kind]
            location = '可选数据块' if kind=='optional' else '普通数据块'
            require(offset >= used[kind], label+location+'与前一级重叠')
            require(offset+size <= available,
                    label+location+f'不完整，需至 {offset+size} 字节，实际 {available} 字节')
            used[kind] = offset+size
        else:
            kind = 'inline'
            require(not flags & (_OPTIONAL|_SEPARATE|_MAPPED) and offset==pos and pos+size<=len(e),
                    label+' 内联数据不完整')
            pos += size
        if level==0:
            summary = dict(mip_count=count,top_mip_storage=kind,top_mip_bytes=size)
        require(pos+12 <= len(e) and struct.unpack_from('<iii',e,pos)==(w,h,1), label+' 尺寸回读异常')
        pos += 12
        w,h = max(1,w//2),max(1,h//2)
    require(pos+12==len(e) and e[pos:pos+4]==bytes(4), '贴图末尾数据异常 '+leaf)
    return summary


def verify_texture(chunks,export_id,spec):
    # Use the exact package and chunk index. Never count bytes of a different
    # texture, or treat lower-resolution mips as a substitute for a missing mip.
    a = chunks[export_id]
    sizes = {'bulk':len(chunks.get(export_id[:11]+b'\x02', b'')),
             'optional':len(chunks.get(export_id[:11]+b'\x03', b''))}
    from inspect_body import getbody,tags
    header,names,objs,e,table=getbody(a);props,j=tags(e,names);pkg=spec['package']
    require(len(objs)==1 and objs[0][0]==pkg.rsplit('/',1)[1],'贴图名称不符 '+pkg)
    require(e[j:j+16]==bytes.fromhex('00000000 05000500 01000000 01000000'),'未识别的 UE 贴图布局 '+pkg)
    idx,number=struct.unpack_from('<II',e,j+16);w,h,layers,length=struct.unpack_from('<4I',e,j+48)
    end_name,end_number=struct.unpack_from('<II',e,len(e)-8)
    skip,=struct.unpack_from('<q',e,j+24)
    require(j+24+skip==len(e)-8 and end_name<len(names) and names[end_name]=='None' and end_number==0,
            '贴图平台数据结束位置异常 '+pkg)
    fmt=names[idx];require(number==0 and layers==1 and length==7 and e[j+64:j+71]==fmt.encode('ascii')+b'\0','贴图平台数据损坏 '+pkg)
    compression=names[struct.unpack('<II',props['CompressionSettings'][-1])[0]]
    # UTexture defaults SRGB to true. BoolTrue is bit 0x10 of the property tag in UE5.4.
    srgb='SRGB' not in props or bool(props['SRGB'][4]&0x10)
    require([w,h]==spec['size'] and fmt==spec['pixel_format'] and srgb==spec['srgb'],f'{pkg} 实际输出 {w}×{h} {fmt} SRGB={srgb}，与计划不符')
    require(compression==('TC_Normalmap' if fmt=='PF_BC5' else 'TC_BC7'),'压缩设置回读异常 '+pkg)
    require(fmt in ('PF_BC5','PF_BC7'), '未支持的贴图格式 '+fmt)
    mips = _verify_mips(a,table,header[6],e,j+71,w,h,sizes,pkg)
    resident=spec.get('never_stream',False) or texture_never_stream(pkg)
    if resident:
        flag=props.get('NeverStream')
        require(flag and flag[2]==0 and flag[3]==['BoolProperty'] and flag[4]&0x10,
                '成品未禁用纹理流送 '+pkg)
        require(mips['top_mip_storage']=='inline' and not any(sizes.values()) and
                not any(k[:8]==export_id[:8] and k[-1] in (2,3) for k in chunks),
                '常驻贴图仍引用外部数据块 '+pkg)
        if (w & (w-1))==0 and (h & (h-1))==0:
            require(mips['mip_count']==max(w,h).bit_length(),'常驻贴图分级不全 '+pkg)
        mips['never_stream']=True
    return dict(package=pkg,pixel_format=fmt,srgb=srgb,compression=compression,size=[w,h],
                input_size=spec['input_size'],source=spec['format_source'],sha256=spec['sha256'],
                bulk_bytes=sizes['bulk'],optional_bulk_bytes=sizes['optional'],
                warning=spec.get('warning',''),**mips)
