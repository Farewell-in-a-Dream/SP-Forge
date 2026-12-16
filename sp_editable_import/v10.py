# SPDX-License-Identifier: GPL-3.0-or-later
"""UEFormat AttributeFormatRestructure: v10 exported UEMODEL only."""
import gzip
import io
import struct
from types import SimpleNamespace as Record
from collections import namedtuple

import numpy as np

Weight = namedtuple("Weight","bone_index vertex_index weight")
_UE_XYZ = np.array((1., -1., 1.), dtype=np.float32)


def require(ok, msg):
    if not ok:
        raise ValueError("UEFormat v10 · "+msg)


class Stream:
    def __init__(self, data):
        self.data=memoryview(data)
        self.p=0

    def take(self, n):
        p=self.p
        require(n>=0 and p+n<=len(self.data),"数据块越界或文件不完整")
        self.p+=n
        return self.data[p:p+n]

    def read(self, fmt):
        fmt="<"+fmt
        return struct.unpack(fmt, self.take(struct.calcsize(fmt)))

    def count(self, max_count=16_000_000):
        n=self.read("i")[0]
        require(0<=n<=max_count,"数组长度无效")
        return n

    def text(self):
        return bytes(self.take(self.count(1024**2))).rstrip(b"\0").decode("utf8")

    def sections(self):
        attrs={}
        for _ in range(self.count(1024)):
            tag=self.text()
            require(tag not in attrs,"重复的属性 "+tag[:60])
            attrs[tag]=Stream(self.take(self.count(768*1024**2)))
        return attrs

    def done(self):
        require(self.p==len(self.data),"数据块长度不一致")

    def array(self, columns=1, kind="<f4"):
        n=self.count(64_000_000)
        return np.frombuffer(self.take(n*columns*np.dtype(kind).itemsize),dtype=kind).reshape(n,columns)


def lod_data(name,attrs,scale):
    for s in ("VERTICES","INDICES"):
        require(s in attrs, "缺少 "+s)
    pos=attrs["VERTICES"].array(3)*(_UE_XYZ*scale)
    idx=attrs["INDICES"].array(kind="<i4").reshape(-1,3)
    attrs["VERTICES"].done()
    attrs["INDICES"].done()
    lod=Record(name=name,vertices=pos,indices=idx,normals=[],signs=[],tangents=[],colors=[],
               uvs=[],uv_names=[],materials=[],weights=[],morphs=[])
    for tag,a in attrs.items():
        if tag=="NORMALS":
            floats=a.array(4)
            lod.normals=floats[:,1:]*_UE_XYZ
            lod.signs=floats[:,0]
        elif tag=="TANGENTS":
            lod.tangents=a.array(3)*_UE_XYZ
        elif tag=="TEXCOORDS":
            for _ in range(a.count(64)):
                lod.uv_names.append(a.text())
                uv=a.array(2).copy()
                uv[:,1]=1.0-uv[:,1]
                lod.uvs.append(uv)
        elif tag=="VERTEXCOLORS":
            for _ in range(a.count(64)):
                color_name=a.text()
                values=a.array(4,"u1").astype(np.float32)/255.0
                lod.colors.append(Record(name=color_name,data=values))
        elif tag=="MATERIALS":
            for _ in range(a.count(65536)):
                mat,path=a.text(),a.text()
                first,faces=a.read("ii")
                lod.materials.append(Record(material_name=mat,material_path=path,
                                            first_index=first,num_faces=faces))
        elif tag=="WEIGHTS":
            n=a.count(6_000_000)
            lod.weights=[Weight(*w) for w in struct.iter_unpack("<Hif",a.take(n*10))]
        elif tag=="MORPHTARGETS":
            for _ in range(a.count(65536)):
                morph=Record(name=a.text(),deltas=[])
                for delta in struct.iter_unpack("<6fI",a.take(a.count()*28)):
                    morph.deltas.append(Record(position=delta[:3]*_UE_XYZ*scale,
                                               normals=delta[3:6]*_UE_XYZ,vertex_index=delta[6]))
                lod.morphs.append(morph)
        else:
            continue
        a.done()
    return lod


def skeleton_data(attrs,scale):
    sk=Record(bones=[],metadata=None,socket_count=0,virtual_bone_count=0)
    if "METADATA" in attrs:
        sk.metadata=Record(skeleton_path=attrs["METADATA"].text())
    if "BONES" in attrs:
        a=attrs["BONES"]
        for _ in range(a.count(65535)):
            name=a.text()
            parent,x,y,z,qx,qy,qz,qw,sx,sy,sz=a.read("i10f")
            # FModel already factors ancestor scales into the translations.
            sk.bones.append(Record(name=name,parent_index=parent,position=(x*scale,-y*scale,z*scale),
                                   rotation=(qx,-qy,qz,-qw),scale=(sx,sy,sz)))
        a.done()
    if "SOCKETS" in attrs:
        sk.socket_count=attrs["SOCKETS"].count()
    if "VIRTUALBONES" in attrs:
        sk.virtual_bone_count=attrs["VIRTUALBONES"].count()
    return sk


def read_v10(data,scale):
    head=Stream(data)
    require(head.take(8)==b'UEFORMAT' and head.text()=='UEMODEL' and
            head.read('B')[0]==10,"不支持的格式头")
    name=head.text()
    path=head.text()
    compressed=head.read('B')[0]
    require(compressed in (0,1),"压缩标志无效")
    if compressed:
        codec=head.text()
        size=head.count(768*1024**2)
        n=head.count(512*1024**2)
        require(n>0 and size>0,"空的压缩数据")
        packed=head.take(n)
        head.done()
        if codec=="GZIP":
            with gzip.GzipFile(fileobj=io.BytesIO(packed)) as g:
                raw=g.read(size+1)
        elif codec=="ZSTD":
            import zstandard as zstd
            with zstd.ZstdDecompressor().stream_reader(io.BytesIO(packed)) as z:
                raw=z.read(size+1)
        else:
            raise ValueError("不支持的 UEFormat 压缩方式")
        require(len(raw)==size,"压缩块长度不匹配")
        head=Stream(raw)
    root=head.sections()
    head.done()
    require("LODS" in root,"没有网格 LOD")
    model=Record(lods=[],skeleton=None,object_path=path)
    payload=root["LODS"]
    for _ in range(payload.count(64)):
        model.lods.append(lod_data(payload.text(),payload.sections(),scale))
    payload.done()
    if "SKELETON" in root:
        model.skeleton=skeleton_data(root["SKELETON"].sections(),scale)
        root["SKELETON"].done()
    return name,model
