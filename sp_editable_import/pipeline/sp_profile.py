"""Test-build profile for the two verified SP 5.4 skeletal mesh layouts.
Does not infer a general-purpose version mapping for arbitrary Unreal assets.
"""
from struct import pack,unpack_from as U

RENDER=pack('<IIII',0x12F88B9F,0x88754AFC,0xA67CD90C,0x383ABD29)
MAIN=pack('<IIII',0x601D1886,0xAC644F84,0xAA16D3DE,0x0DEAC7D6)
VANILLA={RENDER:48,MAIN:134}
SP_MESH={RENDER:49,MAIN:135}

def versions(blob):
    flag,header=U('<II',blob)
    if flag!=1 or U('<4I',blob,52)!=(3,522,1012,0):
        raise ValueError('Expected a versioned Zen package from UE 5.4')
    n=U('<I',blob,68)[0]
    if 72+20*n>header or header>len(blob):raise ValueError('Invalid custom version table')
    result={}
    for i in range(n):
        j=72+20*i
        guid=bytes(blob[j:j+16])
        if guid in result:raise ValueError('Duplicate version GUID')
        result[guid]=(U('<i',blob,j+16)[0],j+16)
    return result

def as_sp_mesh(blob):
    # Apply only AFTER the SP body serializer has generated the five complete LODs,
    # their half-edge strip flags, and an indexed empty Nanite record.
    table=versions(blob)
    if any(table.get(key,(-1,))[0]!=expected for key,expected in VANILLA.items()):
        raise ValueError('Unexpected source mesh versions, verify game profile first')
    data=bytearray(blob)
    for key,target in SP_MESH.items():
        pos=table[key][1];data[pos:pos+4]=pack('<i',target)
    return bytes(data)

def preflight(blob,decoded,*,partial=False):
    """Count-only check of the observed source layout. No allocation from asset counts.
    135 as the game threshold is a hypothesis, not a claim about its source code.
    """
    v=versions(blob);main=v[MAIN][0];render=v[RENDER][0]
    if (main,render) not in ((135,49),(134,48)):raise ValueError('Unknown mesh profile')
    h=U('<13I',blob);exports=range(h[8],h[9],72)
    base=h[1]+max((U('<QQ',blob,i) for i in exports),key=lambda pair:pair[1])[0]
    lod=decoded['first'];size=lod['end']-lod['start'];start=base+lod['start']
    checks=[]
    for i in range(decoded['n']):
        j=start+size*i
        if blob[j+size-2:j+size]!=b'\x05\x01':raise ValueError('Unexpected half edge flags')
        if i==0:continue
        # A reader omitting the strip flags will read the next array count two bytes early.
        pos=j+10-(2 if main<135 else 0)
        n=U('<I',blob,pos)[0]
        valid=0<n<=decoded['bones'] and pos+4+2*n<=j+size and max(U('<%dH'%n,blob,pos+4))<decoded['bones']
        checks.append(dict(lod=i,count_position=hex(pos),first_index_position=hex(pos+4),required_bones=n,bytes=2*n,valid=valid))
        if not valid:
            if partial:break
            raise ValueError(f'LOD {i} cannot use this bone array ({n})')
    return dict(main=main,render=render,package_bytes=len(blob),mesh_bytes=decoded['bytes'],boundaries=checks)
