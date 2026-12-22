"""Structural reader for the inline UE 5.4 meshes used in our build. No access to the game."""
from pathlib import Path
import struct, hashlib, math
from inspect_body import read, getbody, tags
from sp_global import _parse_name_batch
from sp_index import check
from struct import pack, unpack_from as U

def audit_skin(sections, vertices, variable, maxinf, ix16, w16, skin, table):
    """Read the UE 5.4 section-local bone indices and quantized weights."""
    check(ix16 in (0,1) and w16 in (0,1) and variable in (0,1) and maxinf>0, 'invalid skin format')
    lookup=memoryview(table).cast('I')
    stride=2+ix16+w16
    check(len(lookup)==vertices if variable else len(skin)==vertices*maxinf*stride,
          'skin lookup or stride mismatch')
    expected=65535 if w16 else 255
    lo,hi,peak=expected,0,0
    next_offset=0
    views=memoryview(skin)
    for s in sections:
        for v in range(s['first'],s['first']+s['verts']):
            if variable:
                pos,count=lookup[v]>>8,lookup[v]&255
            else:
                pos,count=v*stride*maxinf,maxinf
            if not 0<count<=maxinf or pos!=next_offset or pos+stride*count>len(skin):
                raise ValueError(f"成品槽 {s['mat']} 顶点 {v} 的权重范围无效")
            next_offset=pos+stride*count
            mid=pos+count*(1+ix16)
            bones=views[pos:mid].cast('H' if ix16 else 'B')
            weights=views[mid:pos+count*stride].cast('H' if w16 else 'B')
            total=sum(weights)
            if not total or any(b>=s['bone_count'] for b,w in zip(bones,weights) if w):
                raise ValueError(f"成品槽 {s['mat']} 顶点 {v} 未绑定或骨骼索引越界")
            lo=min(lo,total);hi=max(hi,total)
            peak=max(peak,sum(1 for w in weights if w))
    check(next_offset==len(skin) and vertices>0,'skin stream size mismatch')
    return dict(vertices=vertices,weight_bits=16 if w16 else 8,max_used=peak,
                expected_sum=expected,min_sum=lo,max_sum=hi)

class R:
 def __init__(self,b,p=0):self.b=b;self.p=p
 def skip(self,n):
  x=self.p; self.p+=n;check(0<=n and self.p<=len(self.b),f'read outside export at {x} + {n}');return self.b[x:self.p]
 def f(self,fmt):return struct.unpack('<'+fmt,self.skip(struct.calcsize('<'+fmt)))
 def i(self):return self.f('I')[0]
 def arr(self,size):return self.skip(size*self.i())
 def buf(self,stride,count=None):
  w,n=self.f('II');check(w==stride and (count is None or count==n),f'{self.p}: bad array {w}x{n}, expected {stride}x{count}');return self.skip(w*n)
 def lod(self,nb,matcount,inspect_skin=False):
  start=self.p
  flag,cls,out,inline=self.f('BBII');check((flag,out,inline)==(5,0,1),'Only complete inline PC LODs are supported');req=self.arr(2);sec=[];tri=nv=0
  for i in range(self.i()):
   visibility_offset=self.p+struct.calcsize('<BBHIIIB')
   flag,mask,mat,idx,tris,recomp,channel,shadow,rt,first,cloth=self.f('BBHIIIBIIII');check(not cloth and mat<matcount and flag==5 and idx==tri*3 and first==nv,'Invalid or cloth section')
   check(shadow in (0,1) and rt in (0,1),'invalid render section visibility flags')
   bones=self.arr(2);n,w,clidx=self.f('IIh');check(bones and n and tris and clidx==-1 and max(memoryview(bones).cast('H'))<nb,'bad bones/cloth')
   self.skip(20)
   if not mask&1:
    dup=self.arr(4);lut=self.arr(8);check(len(lut)==8*n,'duplicate table')
   check(self.i()==0,'disabled section');sec.append(dict(mat=mat,idx=idx,triangles=tris,first=first,verts=n,bone_count=len(bones)//2,dup=not bool(mask&1),
       visibility_offset=visibility_offset,bCastShadow=bool(shadow),bVisibleInRayTracing=bool(rt)));nv+=n;tri+=tris
  active=self.arr(2);size=self.i();stream=self.p
  self.skip(2);width=self.skip(1)[0];check(width in (2,4),'invalid indices');ib=self.buf(width,tri*3);indices=memoryview(ib).cast('H' if width==2 else 'I')
  index_offset=self.p-len(ib)
  check(self.f('II')==(12,nv),'invalid positions');pos=self.buf(12,nv)
  position_offset=self.p-len(pos)
  for s in sec:
   ii=s['idx'];lo=s['first'];hi=lo+s['verts'];subset=indices[ii:ii+s['triangles']*3];check(lo<=min(subset) and max(subset)<hi,'index out of section')
   axes=list(zip(*struct.iter_unpack('<fff',pos[lo*12:hi*12])));check(all(math.isfinite(x) for row in axes for x in row),'NaN')
   s['center']=[(min(a)+max(a))*.5 for a in axes];s['extent']=[(max(a)-min(a))*.5 for a in axes]
  self.skip(2);uv,verts,fp,hp=self.f('IIII');check(verts==nv and 1<=uv<=8,'uv count');self.buf(16 if hp else 8,nv);self.buf(8 if fp else 4,nv*uv)
  self.skip(2);variable,maxinf,nweights,nverts,ix16,w16=self.f('6I');check(nverts==nv,'skin vertex count');skin=self.buf(1,nweights*(2+ix16+w16));self.skip(2);nlook=self.i();table=self.buf(4,nlook)
  report=audit_skin(sec,nv,variable,maxinf,ix16,w16,skin,table) if inspect_skin else None
  self.skip(2);check(self.f('II')==(4,nv),'colors');self.buf(4,nv);check(self.f('4I')==(0,0,0,0),'unexpected weights, ray tracing, morph or attributes');check(self.skip(2)==b'\5\1','unexpected half edges');check(self.p-stream==size,f'stream size {self.p-stream} vs {size}')
  return dict(start=start,end=self.p,triangles=tri,vertices=nv,uv=uv,sections=sec,skin=report,sha256=hashlib.sha256(self.b[start:self.p]).hexdigest(),
              index_offset=index_offset,index_width=width,position_offset=position_offset)

def decode(a,game=True):
 h,names,objs,e,bulk=getbody(a);z,stop=tags(e,names);r=R(e,stop);check(r.skip(6)==b'\0'*4+b'\x05\0','expected cooked strip');r.skip(56);mats=[]
 for i in range(r.i()):
  mi,idx,num,extra=r.f('iIII');check(not extra,'unsupported slot');mats.append((names[idx]+('_'+str(num-1) if num else ''),mi));r.skip(24)
 bones=r.arr(12);nb=len(bones)//12;check(len(r.arr(80))==nb*80 and len(r.arr(12))==nb*12,'skeleton arrays');check(r.i()==1,'not cooked');n=r.i();check(1<=n<=12 and n==U('<I',z['LODInfo'][-1])[0],'LODInfo mismatch')
 lods=[r.lod(nb,len(mats),game and i==0) for i in range(n)];tail=e[r.p:]
 if game:
  check(r.skip(2)==b'\5\0','missing Nanite strip flags');check(r.skip(60)==bytes(60),'expected empty Nanite resources');check(U('<Q',a,h[6]-40)[0]==32 and U('<QqQII',a,h[6]-32)==(len(e)-58,-1,0,0,0),'Nanite bulk index')
 check(r.f('BBI')==(n,n,0) and r.p==len(e),'trailing counts');check(len(set(x['sha256'] for x in lods))==1,'differing LODs in repeated-LOD sample')
 return dict(n=n,bones=nb,slots=mats,first=lods[0],tail=len(tail),bytes=len(e),tags=list(z))
