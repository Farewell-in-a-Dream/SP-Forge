# The CityHash64 routines are adapted from CityHash by Geoff Pike and
# Jyrki Alakuijala, as shipped with Unreal Engine 5.6.
# Copyright (c) 2011 Google, Inc.
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in
# all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
# THE SOFTWARE.

"""Compute a Windows UE FPackageId for one author-supplied /Game/ package."""

import re
from struct import unpack_from

__all__ = ["package_id"]

_GAME_PACKAGE = re.compile(r"/Game(?:/[A-Za-z0-9_-]+)+", re.ASCII | re.IGNORECASE)
_MAX_PACKAGE_LENGTH = 1023  # UE's NAME_SIZE includes the terminating NUL.
_MASK64 = (1 << 64) - 1
_K1 = 0xB492B66FBE98F273
_K2 = 0x9AE16A3B2F90404F
_PAIR_MULTIPLIER = 0x9DDFEA08EB382D69


def package_id(path: str) -> str:
    """Return the ID as 16 lowercase hexadecimal digits in uint64 value order.

    The mount is /Game/ and each segment uses ASCII letters, digits, underscores
    or hyphens. Invalid package names raise ValueError.
    """
    if not isinstance(path, str):
        raise TypeError("package path must be a string")
    if len(path) > _MAX_PACKAGE_LENGTH or _GAME_PACKAGE.fullmatch(path) is None:
        raise ValueError("expected an ASCII /Game/ long package name")

    # FPackageId::FromName hashes the lowercase TCHAR sequence without its NUL.
    value = _cityhash64_package(path.lower().encode("utf-16-le"))
    if value == 0:
        raise ValueError("package name hashes to the reserved ID 0")
    return f"{value:016x}"


def _word(data: bytes, offset: int) -> int:
    return unpack_from("<Q", data, offset)[0]


def _rotate_right(value: int, count: int) -> int:
    value &= _MASK64
    return ((value >> count) | (value << (64 - count))) & _MASK64


def _shift_mix(value: int) -> int:
    value &= _MASK64
    return value ^ (value >> 47)


def _byte_swap(value: int) -> int:
    return int.from_bytes((value & _MASK64).to_bytes(8, "little"), "big")


def _hash_pair(left: int, right: int, multiplier: int = _PAIR_MULTIPLIER) -> int:
    a = _shift_mix((left ^ right) * multiplier)
    b = _shift_mix((right ^ a) * multiplier)
    return (b * multiplier) & _MASK64


def _hash_33_to_64(data: bytes, length: int, multiplier: int) -> int:
    a = _word(data, 0) * _K2
    b = _word(data, 8)
    c = _word(data, length - 24)
    d = _word(data, length - 32)
    e = _word(data, 16) * _K2
    f = _word(data, 24) * 9
    g = _word(data, length - 8)
    h = _word(data, length - 16) * multiplier

    u = _rotate_right(a + g, 43) + (_rotate_right(b, 30) + c) * 9
    v = ((a + g) ^ d) + f + 1
    w = _byte_swap((u + v) * multiplier) + h
    x = _rotate_right(e + f, 42) + c
    y = (_byte_swap((v + w) * multiplier) + g) * multiplier
    z = e + f + c
    a = _byte_swap((x + z) * multiplier + y) + b
    b = _shift_mix((z + a) * multiplier + d + h) * multiplier
    return (b + x) & _MASK64


def _hash_block(data: bytes, offset: int, a: int, b: int) -> tuple[int, int]:
    w, x, y, z = unpack_from("<4Q", data, offset)
    a += w
    b = _rotate_right(b + a + z, 21)
    c = a
    a += x + y
    b += _rotate_right(a, 44)
    return (a + z) & _MASK64, (b + c) & _MASK64


def _hash_over_64(data: bytes, length: int) -> int:
    x = _word(data, length - 40)
    y = _word(data, length - 16) + _word(data, length - 56)
    z = _hash_pair(_word(data, length - 48) + length, _word(data, length - 24))
    v_low, v_high = _hash_block(data, length - 64, length, z)
    w_low, w_high = _hash_block(data, length - 32, y + _K1, x)
    x = x * _K1 + _word(data, 0)

    # The tail is mixed first. Process blocks whose start precedes the tail.
    for offset in range(0, length - 64, 64):
        x = _rotate_right(x + y + v_low + _word(data, offset + 8), 37) * _K1
        y = _rotate_right(y + v_high + _word(data, offset + 48), 42) * _K1
        x ^= w_high
        y += v_low + _word(data, offset + 40)
        z = _rotate_right(z + w_low, 33) * _K1
        v_low, v_high = _hash_block(data, offset, v_high * _K1, x + w_low)
        w_low, w_high = _hash_block(
            data, offset + 32, z + w_high, y + _word(data, offset + 16)
        )
        x, z = z, x

    return _hash_pair(
        _hash_pair(v_low, w_low) + _shift_mix(y) * _K1 + z,
        _hash_pair(v_high, w_high) + x,
    )


def _cityhash64_package(data: bytes) -> int:
    """Run the CityHash64 branches reachable by UTF-16LE /Game/ package names."""
    length = len(data)
    multiplier = _K2 + length * 2
    if length <= 16:
        # The shortest accepted input, /Game/A, is already 14 bytes.
        a = _word(data, 0) + _K2
        b = _word(data, length - 8)
        c = _rotate_right(b, 37) * multiplier + a
        d = (_rotate_right(a, 25) + b) * multiplier
        return _hash_pair(c, d, multiplier)
    if length <= 32:
        a = _word(data, 0) * _K1
        b = _word(data, 8)
        c = _word(data, length - 8) * multiplier
        d = _word(data, length - 16) * _K2
        return _hash_pair(
            _rotate_right(a + b, 43) + _rotate_right(c, 30) + d,
            a + _rotate_right(b + _K2, 18) + c,
            multiplier,
        )
    if length <= 64:
        return _hash_33_to_64(data, length, multiplier)
    return _hash_over_64(data, length)
