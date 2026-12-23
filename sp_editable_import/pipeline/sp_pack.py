"""Rebuild our UE 5.4 Windows single-mesh Zen export for the observed SP layout.
Only reads local build products. No reference mod content is packaged.
"""
from sp54layout import *
from sp_profile import as_sp_mesh,preflight,versions
from sp_global import _parse_name_batch
from sp_packageid import _cityhash64_package as city, _hash_pair, _shift_mix, _K2, _MASK64, package_id
from inspect_body import blake3
from hair_profile import COMPONENT_SETTINGS, DYNAMIC_OPERATION, DYNAMIC_PARAMS, DYNAMIC_SLOTS, render_profile, render_slots, verify_render_profile
from hair_sampling import NIAGARA_VERSION, SAMPLING_TYPES, build_sampling_regions, encode_sampling
import json, sys, shutil, zipfile

def u(v):return pack('<I',v)
def q(v):return pack('<Q',v)
def si(v):return pack('<i',v)
def id64(path):return int(package_id(path),16)
def objecthash(name):return city(name.lower().encode('utf-16le'))

def namehash(raw):
 # The package ID helper covers strings of eight or more bytes. A socket FName can be shorter.
 raw=raw.lower()
 length=len(raw)
 if length>=8:return city(raw)
 if length>=4:
  first,last=U('<I',raw)[0],U('<I',raw,length-4)[0]
  return _hash_pair(length+(first<<3),last,_K2+2*length)
 a,b,c=raw[0],raw[length//2],raw[-1]
 return (_shift_mix((a+(b<<8))*_K2 ^ (length+(c<<2))*0xc3a5c85c97cb3127)*_K2)&_MASK64

def expand_names(batch,more):
 n,size,h=U('<IIQ',batch);check(h==0xc1640000 and 16+n*10+size==len(batch),'bad name pool');raw=[s.encode('ascii') for s in more];check(all(1<=len(w)<=1023 for w in raw),'invalid new name length')
 return u(n+len(raw))+u(size+sum(map(len,raw)))+q(h)+batch[16:16+n*8]+b''.join(q(namehash(w)) for w in raw)+batch[16+n*8:16+n*10]+b''.join(pack('>H',len(w)) for w in raw)+batch[16+n*10:]+b''.join(raw)

def make_lod_fields(source,names,screens,matcount,cpu_access=None):
 check(1<=len(screens)<=12 and all(x>y>0 for x,y in zip(screens,screens[1:])),'invalid LOD screen sizes')
 check(source[:4]==u(1),'source must contain exactly LOD0');props,end=tags(b'\0'+source[4:],names);check(end==len(source)-3,'LOD struct size')
 blocks=[]
 for level,screen in enumerate(screens):
  buf=bytearray(source[4:]);s,x,w,_,_,v=props['ScreenSize'];check(w==8 and v[:4]==u(1),'per-platform ScreenSize');struct.pack_into('<f',buf,x-1+4,screen)
  if cpu_access is not None:
   _,offset,width,types,flags,_=props['bAllowCPUAccess']
   check(types==['BoolProperty'] and width==0 and flags in (0,16),'invalid bAllowCPUAccess tag')
   buf[offset-2]=16 if cpu_access[level] else 0
  s,x,w,_,_,v=props['LODMaterialMap'];check(v==u(0),'unexpected overrides')
  if level:
   data=u(matcount)+b''.join(map(u,range(matcount)));buf[x-6:x-2]=u(len(data));buf[x-1:x-1+w]=data
  blocks.append(bytes(buf))
 return u(len(blocks))+b''.join(blocks)

def make_mesh(a,screens,physics,plan=None):
 old=decode(a,False);check(old['n']==1,'only one source LOD allowed');h,names,objs,e,bulk=getbody(a);h=list(h);check(len(objs)==1 and a[-4:]==bytes.fromhex('c1832a9e'),'bad object count')
 z,p=tags(e,names);new=[]
 if plan and (plan.get('physics_chains') or (plan.get('native_bones') and plan.get('morph_bone_count'))):
  from physics_order import append_chains
  e=append_chains(e,p,names,plan,old['first'])
 render=render_profile(plan)
 if render is not None:
  check(list(screens)==render['screens'] and physics==render['rendering'],'render LOD or rendering reference differs from source')
 def fid(s):
  if s in names:return names.index(s)
  if s not in new:new.append(s)
  return len(names)+new.index(s)
 def name(s):return u(fid(s))+u(0)
 def tag(key,types,value=b'',flags=0,arity=None):
  if arity is None:arity=[1]*(len(types)-1)+[0]
  return name(key)+b''.join(name(k)+u(n) for k,n in zip(types,arity,strict=True))+u(len(value))+bytes([flags])+value
 def arr(k,cls,count,items):return tag(k,['ArrayProperty','StructProperty',cls,'/Script/Engine'],u(count)+items)
 def vec(k,xyz):return tag(k,['StructProperty','Vector3f','/Script/CoreUObject'],pack('<3f',*xyz),8)
 def boolean(k,value=True):return tag(k,['BoolProperty'],flags=16 if value else 0)
 def tagbytes(k):s,x,w,*_=z[k];return e[s:x+w]
 def replace(k,v):s,x,w,*_=z[k];return e[s:x-5]+u(len(v))+e[x-1:x]+v
 sec=old['first']['sections'];m=len(old['slots']);check([s['mat'] for s in sec]==list(range(m)),'section order');nl=len(screens)
 orders=b'\1'*m
 settings=dict.fromkeys(('bSetCastInsetShadow','bShadowGroupRoot','bNeverCullShadow','bUseHalfVectorFactor'),True)
 manual_sort=True
 absent=set(render.get('absent',())) if render else set()
 empty=set(render.get('empty',())) if render else set()
 dynamic_slots=b''
 sampling_data=None
 lo=old['first'];start,end=lo['start'],lo['end'];lod_bytes=e[start:end]
 if render is not None:
  check([s[0] for s in old['slots']]==[s['slot'] for s in plan['slots']],'render slot order differs from plan')
  resolved=render_slots(plan)
  orders=bytes(s['render_order'] for s in resolved)
  settings=render['component_settings']
  manual_sort=render['manual_sort']
  items=[]
  for slot in resolved:
   parameters=[]
   for row in slot['params']:
    parameters.append(tag('ParamName',['NameProperty'],name(row['ParamName']))+
                      tag('SocketName',['NameProperty'],name(row['SocketName']))+
                      tag('LayerIndex',['IntProperty'],si(row['LayerIndex']))+
                      tag('Operation',DYNAMIC_OPERATION,name(row['Operation']),arity=(2,1,0,0))+
                      name('None'))
   items.append(tag('ParamInfos',DYNAMIC_PARAMS,u(len(parameters))+b''.join(parameters))+name('None'))
  if 'MaterialSlotDynamicParameters' not in absent:
   dynamic_slots=tag('MaterialSlotDynamicParameters',DYNAMIC_SLOTS,u(0) if 'MaterialSlotDynamicParameters' in empty else u(m)+b''.join(items))
  sections=bytearray(lod_bytes)
  for section,slot in zip(sec,resolved,strict=True):
   flags=slot.get('section_flags')
   if flags is not None:
    struct.pack_into('<II',sections,section['visibility_offset']-start,flags['bCastShadow'],flags['bVisibleInRayTracing'])
  lod_bytes=bytes(sections)
  sampling=render.get('sampling')
  if sampling is not None:
   check(versions(a).get(NIAGARA_VERSION,(None,))[0]==1,'expected UE 5.4 Niagara skeletal sampling version')
   regions=build_sampling_regions(sampling,plan['slots'],resolved,lo,old['bones'],e)
   sampling_data=encode_sampling(regions,nl,tag,name)

 # Use the edited mesh bounds for all sections and regenerated LODs.
 center=b''.join(vec('CenterPoint',s['center'])+vec('HalfLocalBounds',s['extent'])+name('None') for s in sec)
 perlod=arr('SectionCenterPoints','SectionCenterPoint',len(sec),center)+name('None')
 properties=bytearray(e[:1]);impindex=-1-(h[8]-h[7])//8
 manual_sort_after='bHasVertexColors' if 'bHasVertexColors' in z else 'LODInfo'
 rendering_after='PhysicsAsset' if 'PhysicsAsset' in z else manual_sort_after
 for k in z:
  if k=='LODInfo':
   properties+=arr('LODCenterPoints','LODCenterPoint',nl,perlod*nl)
   properties+=replace(k,make_lod_fields(z[k][-1],names,screens,m,render['cpu_access'] if render is not None else None))
  elif k=='SamplingInfo' and render is not None and sampling_data is None:
   continue  # No authored sampling information. Discard the cooker’s one-LOD template.
  elif k=='SamplingInfo' and sampling_data is not None:
   check(z[k][3]==list(SAMPLING_TYPES) and z[k][4]==0,'unexpected source SamplingInfo tag')
   properties+=replace(k,sampling_data)
  else:properties+=tagbytes(k)
  if k=='Skeleton':
   properties+=dynamic_slots
   if 'MaterialSlotRenderOrders' not in absent:
    properties+=tag('MaterialSlotRenderOrders',['ArrayProperty','ByteProperty'],u(0) if 'MaterialSlotRenderOrders' in empty else u(m)+orders)
   if 'ComponentPreSettings' not in absent:properties+=tag('ComponentPreSettings',COMPONENT_SETTINGS,b''.join(boolean(key,value) for key,value in settings.items())+name('None'))
  if k==manual_sort_after and 'bEnableManualSort' not in absent:properties+=boolean('bEnableManualSort',manual_sort)
  if k==rendering_after:
   properties+=tag('RenderingPhysicsAsset',['ObjectProperty'],si(impindex))
 if sampling_data is not None and 'SamplingInfo' not in z:properties+=tag('SamplingInfo',SAMPLING_TYPES,sampling_data)
 properties+=name('None');check(e[end:]==b'\1\1'+bytes(4) and e[start-4:start]==u(1),'nonstandard inline source')
 # Strip flags, resource flags, empty bulk map handle 0, 6 empty arrays, then the 28-byte Nanite summary.
 empty=bytes([5,0])+u(0)+u(0)+u(0)*6+bytes(28);check(len(empty)==62,'Nanite record length')
 export=bytes(properties)+e[p:start-4]+u(nl)+lod_bytes*nl+empty+bytes([nl,nl])+u(0)
 st=72+20*U('<I',a,68)[0];check(a[h[6]-8:h[6]]==q(0),'source already uses bulk map')
 header=bytearray(a[:st]+expand_names(a[st:bulk],new));pad=(-len(header))%8
 header+=q(pad)+bytes(pad)+q(32)+pack('<qqqII',len(export)-58,-1,0,0,0)
 # Extend import tables without shifting existing object indices. Keep the skeleton in serialize-before-serialize.
 paths,endnames=_parse_name_batch(a[h[12]:h[1]]);check(physics not in paths and a[h[12]+endnames:h[1]]==bytes(4*len(paths)),'unexpected import path names')
 public=a[h[6]:h[7]];imports=a[h[7]:h[8]];exports=bytearray(a[h[8]:h[9]]);exports[8:16]=q(len(export));bundle=a[h[9]:h[10]];dep=bytearray(a[h[10]:h[11]]);indices=a[h[11]:h[12]]
 check(len(dep)==20 and len(exports)==72,'one mesh expected');first,cc,cs,sc,ss=U('<5I',dep);check(first==0 and cc==cs==0 and ss==1 and len(indices)==4*(sc+1),'unsupported dependency order')
 dep[12:16]=u(sc+1);indices=indices[:-4]+si(impindex)+indices[-4:]
 imports+=q(0x8000000000000000 | (len(paths)<<32) | (len(public)//8));public+=q(objecthash(physics.split('/')[-1]))
 paths_bin=expand_names(a[h[12]:h[12]+endnames],[physics])+bytes(4*(len(paths)+1))
 for i,piece in enumerate([public,imports,exports,bundle,dep,indices,paths_bin],6):
  h[i]=len(header);header.extend(piece)
 h[1]=len(header);struct.pack_into('<13I',header,0,*h);result=as_sp_mesh(bytes(header)+export+a[-4:])
 d=decode(result);check(d['first']['sha256']==hashlib.sha256(lod_bytes).hexdigest() and d['slots']==old['slots'] and d['n']==nl,'mesh mismatch')
 preflight(result,d)
 if render is not None:verify_render_profile(result,plan,decoded=d)
 return result,paths

def store_rows(a):
 sig,ver,cid,n=U('<IIQI',a);check(sig==0x496f436e and ver in (3,4) and 0<n<=4096,'not a local store');base=24+8*n;end=base+U('<I',a,base-4)[0];check(16*n<=end-base<=len(a)-base,'store size out of bounds')
 # Keep vanilla V3 and the original V4 tail strict. Our compatibility
 # extension is exactly eight zero bytes only at a 16-byte boundary.
 tail=20+4*(ver==4)
 check(a[end:]==bytes(tail) or (ver==4 and (end+tail)%16==0 and a[end:]==bytes(tail+8)),'unexpected optional data')
 rows={}
 for j in range(n):
  pos=base+16*j;cnt,off,shaders,so=U('<4I',a,pos);check(shaders==0 and (cnt==0 or pos+off+cnt*8<=end),'shader references or bad size');rows[U('<Q',a,20+j*8)[0]]=list(U('<%dQ'%cnt,a,pos+off))
 return rows

def new_store(a,changes):
 rows=store_rows(a)
 for mesh,paths,physics in changes:
  check(rows[mesh]==[id64(v) for v in paths],'import order');rows[mesh].append(id64(physics))
 n=len(rows);data=bytearray(16*n)
 for j,ids in enumerate(rows.values()):
  if ids:
   struct.pack_into('<II',data,j*16,len(ids),len(data)-16*j);data+=b''.join(map(q,ids))
 result=a[:4]+u(4)+a[8:20+n*8]+u(len(data))+bytes(data)+bytes(24)
 check(store_rows(result)==rows,'store mismatch');return result

def package_uid(path):
 """Return the cooked IoStore export chunk id for a package path."""
 return id64(path).to_bytes(8,'little')+b'\0\0\0\1'

def replace_store_dependencies(raw,updates):
 """Replace exact package-store imports for cooked packages, preserving all other rows."""
 rows=store_rows(raw)
 for package,imports in updates.items():
  key=id64(package)
  check(key in rows,'missing package-store row for replacement '+package)
  check(len(imports)==len(set(imports)),'duplicate replacement import '+package)
  rows[key]=[id64(path) for path in imports]
 n=len(rows);data=bytearray(16*n)
 for j,ids in enumerate(rows.values()):
  if ids:
   struct.pack_into('<II',data,j*16,len(ids),len(data)-16*j)
   data+=b''.join(map(q,ids))
 result=raw[:4]+u(4)+raw[8:20+n*8]+u(len(data))+bytes(data)+bytes(24)
 check(store_rows(result)==rows,'replacement package-store rows differ')
 return result

def inject_replacements(toc,chunks,store_id,replacements,destination):
 """Patch already-cooked actor chunks and dependency rows into one IoStore.

 ``replacements`` maps package path to ``(serialized_uasset, import_paths)``.
 Use ``None`` for import_paths only in a readback-only package probe; production
 replacements must supply the full ordered dependency list.
 Every target package must already have been cooked into ``chunks`` by the
 worker. This function does not add assets, locate game files, or write into a
 game directory. It rebuilds only the output container and verifies readback.
 """
 check(store_id in chunks,'missing global package-store chunk')
 working=dict(chunks);updates={}
 for package,(payload,imports) in replacements.items():
  key=package_uid(package)
  check(key in working,'replacement package was not cooked '+package)
  check(isinstance(payload,(bytes,bytearray)) and payload,'empty replacement package '+package)
  working[key]=bytes(payload)
  if imports is not None:updates[package]=list(imports)
 if updates:working[store_id]=replace_store_dependencies(working[store_id],updates)
 destination=Path(destination)
 put_container(toc,working,destination)
 parsed,back=read(destination)
 check(parsed.version==7 and back==working,'IoStore replacement readback differs')
 rows=store_rows(back[store_id])
 for package,(_,imports) in replacements.items():
  check(back[package_uid(package)]==bytes(replacements[package][0]),'actor payload readback differs '+package)
  if imports is not None:check(rows[id64(package)]==[id64(x) for x in imports],'actor import order readback differs '+package)
 return parsed,back

def finalize_store(raw):
 """Finalize a rebuilt SP v4 header before calculating TOC lengths and hashes."""
 rows=store_rows(raw)
 check(U('<I',raw,4)[0]==4 and len(raw)%8==0,'unexpected final header layout')
 if len(raw)%16==8:
  return raw
 result=raw+bytes(8)
 check(store_rows(result)==rows and len(result)%16==8,'changed store while finalizing')
 return result


def put_container(t,chunks,filename):
 # Retain UE's perfect hash and directory table. Only sizes and offsets change.
 check(t.flags==8 and not t.codecs and t.version==6,'unsupported container');head=bytearray(t.data[:t.block_start]);head[16]=7
 entries=bytearray();meta=bytearray(33*t.n);payload=bytearray();bs=t.bs
 for i in sorted(range(t.n),key=lambda i:t.entry(i)[1]):
  uid=t.entry(i)[0];raw=chunks[uid];sz=len(raw);off=144+t.n*12+i*10;head[off:off+10]=(len(entries)//12*bs).to_bytes(5,'big')+sz.to_bytes(5,'big');meta[i*33:i*33+20]=blake3(raw).digest()[:20]
  payload+=bytes(-len(payload)%bs)
  for p in range(0,sz,bs):
   block=raw[p:p+bs];entries+=len(payload).to_bytes(5,'little')+len(block).to_bytes(3,'little')*2+b'\0';payload+=block
  payload+=bytes(-len(payload)%16)
 head[28:32]=u(len(entries)//12);toc=bytes(head+entries+t.data[t.dir_start:t.meta_start]+meta)
 filename.with_suffix('.ucas').write_bytes(payload);filename.write_bytes(toc)
 new,got=read(filename);check(new.version==7 and got==chunks,'container readback failed')
 for i in range(new.n):
  uid,start,n=new.entry(i);back=b''.join(gotblocks(new,payload,start,n));check(back==chunks[uid],'block index round trip')

def gotblocks(t,b,start,n):
 for j in range(start//t.bs,(start+n-1)//t.bs+1):
  p,size,raw,codec=t.block(j);check(not codec and size==raw,'unexpected compression');yield b[p:p+size]

