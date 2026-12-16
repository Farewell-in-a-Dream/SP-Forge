"""TOC reader for our own output containers."""
import struct
from collections import Counter
from pathlib import Path

def check(condition,message):
 if not condition:raise ValueError(message)

class Toc:
    def __init__(self, data: bytes, ucas_size: int):
        self.data = data
        check(len(data) >= 144 and data[:16] == b"-==--==--==--==-", "Missing IoStore magic")
        self.version = data[16]
        check(self.version in (6,7), f"Unsupported TOC version {self.version}")
        h, n, blocks, stride, methods, width, bs, directory, parts = struct.unpack_from("<9I", data, 20)
        self.flags = data[80]
        check(not (self.flags & ~0x0b), f"Unsupported TOC flags {self.flags}")
        check(h == 144 and stride == 12 and parts == 1 and 0 < bs <= 16*1024*1024,
              "Unexpected header, block size or partition count")
        check(methods <= 32 and width == 32, "Unexpected compression table")
        seeds, overflow = struct.unpack_from("<I8xI", data, 84)
        self.block_start = h + n * 22 + (seeds + overflow) * 4
        codec_start = self.block_start + blocks * stride
        self.dir_start = codec_start + methods*width
        self.meta_start = self.dir_start + directory
        check(self.meta_start + 33*n == len(data), "TOC v6/v7 table size mismatch")
        self.n, self.bs, self.blocks, self.ucas_size = n, bs, blocks, ucas_size
        self.directory_bytes = directory
        self.encrypted = bool(self.flags & 2)
        self.codecs = [data[i:i+width].split(b"\0", 1)[0].decode("ascii")
                       for i in range(codec_start, self.dir_start, width)]
        self.types = data[155:144+n*12:12]
        self.counts = Counter(self.types)
        if blocks:
            self.block(blocks-1)

    def block(self, i):
        check(0 <= i < self.blocks, "Invalid block index")
        offset = self.block_start + i*12
        b = self.data[offset:offset+12]
        physical = int.from_bytes(b[:5], "little")
        stored = int.from_bytes(b[5:8], "little")
        raw = int.from_bytes(b[8:11], "little")
        check(physical+stored <= self.ucas_size and raw <= self.bs and b[11] <= len(self.codecs),
              "Invalid UCAS block bounds")
        return physical, stored, raw, b[11]

    def entry(self, i):
        check(0 <= i < self.n, "Invalid chunk index")
        j, k = 144+12*i, 144+12*self.n+10*i
        uid = self.data[j:j+12]
        offset = int.from_bytes(self.data[k:k+5], "big")
        length = int.from_bytes(self.data[k+5:k+10], "big")
        check(offset+length <= self.bs*self.blocks, "Invalid logical bounds")
        return uid, offset, length

