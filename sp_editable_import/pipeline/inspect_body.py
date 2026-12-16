import hashlib,struct
from pathlib import Path
from blake3 import blake3
from sp_index import Toc
from sp_global import _parse_name_batch
un=struct.unpack_from
def read(p):
 toc=p.read_bytes(); blob=p.with_suffix('.ucas').read_bytes(); t=Toc(toc,len(blob));out={}
 for i,k in enumerate(t.types):
  uid,start,n=t.entry(i);off=t.block(start//t.bs)[0];a=blob[off:off+n];assert len(a)==n and not t.encrypted and not t.codecs
  assert blake3(a).digest()[:20]==toc[t.meta_start+i*33:t.meta_start+i*33+20],i
  out[uid]=a
 return t,out

def getbody(a):
 h=un('<13I',a);st=72+un('<I',a,68)[0]*20;names,j=_parse_name_batch(a[st:h[6]]);v=h[8]; objs=[]
 for i in range(v,h[9],72):
  pos,size,id,no=un('<QQII',a,i);objs.append((names[id],pos,size));
 name,pos,size=max(objs,key=lambda x:x[2]);e=a[h[1]+pos:h[1]+pos+size];return h,names,objs,e,st+j

def tags(e,names):
 p=1;r={};assert e[0]==0
 while True:
  start=p;key,num=un('<II',e,p);p+=8;key=names[key];assert not num
  if key=='None':return r,p
  tree=[];left=1
  while left:
   idx,_,children=un('<III',e,p);p+=12;left+=children-1;tree.append(names[idx])
  size,flags=un('<IB',e,p);p+=5;assert not flags&~0x1b
  p+=4*bool(flags&1)+16*bool(flags&2)
  r[key]=(start,p,size,tree,flags,e[p:p+size]);p+=size

