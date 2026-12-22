# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure-Python (+ Win32 bcrypt.dll AES-256-ECB + Oodle DLL) UE 5.4 V7 IoStore reader.

Reads native Silver Palace base and _N_P.utoc patch containers strictly outside
player mod folders (e.g. ~mods and custom mod directories), supporting fast PackageId lookup and
DirectoryIndex package listing without external retoc dependencies.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import struct
import zlib

from sp_packageid import package_id

_ZERO_KEY = bytes(32)
_PATCH_RE = re.compile(r'_(\d+)_P\.utoc$', re.IGNORECASE)
_EXCLUDED_DIR_NAMES = frozenset({'auroramods', '~mods', 'mods', '~mod', 'mod', 'sp_mods'})
_CONTENT_MARKER = '/silverpalace/content/'

_BCRYPT_ALG_HANDLE = ctypes.c_void_p
_BCRYPT_KEY_HANDLE = ctypes.c_void_p
_bcrypt_dll = None
_oodle_dll = None
_oodle_dll_path = None


def _get_bcrypt():
    global _bcrypt_dll
    if _bcrypt_dll is None:
        _bcrypt_dll = ctypes.WinDLL('bcrypt.dll')
    return _bcrypt_dll


class _AesEcb:
    """Zero-dependency Windows CNG AES-256-ECB decryptor."""

    def __init__(self, key_bytes: bytes):
        if len(key_bytes) != 32:
            raise ValueError('Invalid AES-256 key length')
        bc = _get_bcrypt()
        self._alg = _BCRYPT_ALG_HANDLE()
        self._key = _BCRYPT_KEY_HANDLE()
        st = bc.BCryptOpenAlgorithmProvider(
            ctypes.byref(self._alg), ctypes.c_wchar_p('AES'), None, 0
        )
        if st != 0:
            raise OSError(f'BCryptOpenAlgorithmProvider failed: 0x{st & 0xffffffff:08x}')
        mode = ctypes.create_unicode_buffer('ChainingModeECB')
        st = bc.BCryptSetProperty(
            self._alg, ctypes.c_wchar_p('ChainingMode'), mode, ctypes.sizeof(mode), 0
        )
        if st != 0:
            self.close()
            raise OSError(f'BCryptSetProperty failed: 0x{st & 0xffffffff:08x}')
        st = bc.BCryptGenerateSymmetricKey(
            self._alg, ctypes.byref(self._key), None, 0, key_bytes, len(key_bytes), 0
        )
        if st != 0:
            self.close()
            raise OSError(f'BCryptGenerateSymmetricKey failed: 0x{st & 0xffffffff:08x}')

    def decrypt(self, data: bytes) -> bytes:
        n = len(data)
        if n == 0:
            return b''
        if n % 16 != 0:
            raise ValueError(f'AES-ECB block length {n} is not a multiple of 16')
        bc = _get_bcrypt()
        out = ctypes.create_string_buffer(n)
        written = wintypes.ULONG(0)
        st = bc.BCryptDecrypt(
            self._key, data, n, None, None, 0, out, n, ctypes.byref(written), 0
        )
        if st != 0:
            raise OSError(f'BCryptDecrypt failed: 0x{st & 0xffffffff:08x}')
        return out.raw[: written.value]

    def close(self):
        bc = _get_bcrypt()
        if getattr(self, '_key', None):
            bc.BCryptDestroyKey(self._key)
            self._key = None
        if getattr(self, '_alg', None):
            bc.BCryptCloseAlgorithmProvider(self._alg, 0)
            self._alg = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _parse_hex_key(raw: str | None) -> bytes | None:
    if not raw:
        return None
    hx = str(raw).strip()
    if hx.lower().startswith('0x'):
        hx = hx[2:]
    if len(hx) != 64:
        return None
    try:
        return bytes.fromhex(hx)
    except ValueError:
        return None


def _fmodel_settings_path() -> Path | None:
    env_p = os.environ.get('SP_FMODEL_SETTINGS')
    if env_p is not None:
        p = Path(env_p)
        return p if p.is_file() else None
    appdata = os.environ.get('APPDATA')
    if not appdata:
        return None
    p = Path(appdata) / 'FModel' / 'AppSettings.json'
    return p if p.is_file() else None


def _resolve_fmodel_game_dir(raw_path: str) -> Path | None:
    text = str(raw_path or '').strip()
    if not text:
        return None
    p = Path(text)
    if not p.is_dir():
        return None
    for cand in (p, p.parent):
        if not cand.is_dir():
            continue
        for sub in (
            cand / 'SilverPalace' / 'Content' / 'Paks',
            cand / 'Silver Palace' / 'SilverPalace' / 'Content' / 'Paks',
            cand / 'Content' / 'Paks',
        ):
            if sub.is_dir():
                return cand
    if 'silver' in text.lower():
        return p
    return None


def _read_fmodel_config() -> tuple[Path | None, Path | None, dict[bytes, bytes]]:
    """Return (game_dir, fmodel_output_dir, {guid_16b: key_32b}) without logging keys."""
    cfg_path = _fmodel_settings_path()
    if not cfg_path:
        return None, None, {}
    try:
        cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None, None, {}

    out_dir = Path(cfg['OutputDirectory']) if cfg.get('OutputDirectory') else None
    game_dir = None
    keys: dict[bytes, bytes] = {}
    per_dir = cfg.get('PerDirectory') or {}
    for key_path, entry in per_dir.items():
        if not isinstance(entry, dict) or 'silver' not in str(key_path).lower():
            continue
        aes = entry.get('AesKeys') or {}
        mk = _parse_hex_key(aes.get('mainKey'))
        if mk and bytes(16) not in keys:
            keys[bytes(16)] = mk
        for item in aes.get('dynamicKeys') or ():
            if not isinstance(item, dict):
                continue
            g = str(item.get('guid') or '').replace('-', '').strip().lower()
            dk = _parse_hex_key(item.get('key'))
            if len(g) == 32 and dk:
                try:
                    raw_g = struct.pack(
                        '<4I',
                        int(g[0:8], 16),
                        int(g[8:16], 16),
                        int(g[16:24], 16),
                        int(g[24:32], 16),
                    )
                    keys[raw_g] = dk
                except ValueError:
                    continue
        if game_dir is None:
            game_dir = _resolve_fmodel_game_dir(str(key_path))

    if game_dir is None:
        for field in ('GameDirectory', 'PropertiesDirectory'):
            cand = _resolve_fmodel_game_dir(str(cfg.get(field) or ''))
            if cand is not None:
                game_dir = cand
                break
    return game_dir, out_dir, keys


def _find_oodle_in_dir(folder: Path) -> Path | None:
    if not folder.is_dir():
        return None
    preferred = folder / 'oo2core_9_win64.dll'
    if preferred.is_file():
        return preferred
    for cand in sorted(folder.glob('oo2core_*_win64.dll'), reverse=True):
        if cand.is_file():
            return cand
    return None


def _engine_oodle_dirs(engine_path: Path) -> list[Path]:
    root = engine_path
    if root.is_file():
        root = root.parent
    for parent in (root, *root.parents):
        if (parent / 'Engine').is_dir():
            root = parent
            break
    return [
        root / 'Engine' / 'Binaries' / 'Win64',
        root / 'Engine' / 'Binaries' / 'DotNET' / 'AutomationTool',
        root / 'Engine' / 'Plugins' / 'Compression' / 'OodleData' / 'Binaries' / 'Win64',
        root / 'Engine' / 'Binaries' / 'ThirdParty' / 'Oodle' / 'Win64',
    ]


def find_oodle_dll(
    fmodel_output: Path | None = None,
    game_dir: Path | None = None,
    engine: str | Path | None = None,
) -> Path | None:
    env_dll = os.environ.get('SP_OODLE_DLL')
    if env_dll is not None:
        p = Path(env_dll)
        if p.is_file():
            return p
        return _find_oodle_in_dir(p) if p.is_dir() else None

    search_dirs: list[Path] = []
    if engine:
        search_dirs.extend(_engine_oodle_dirs(Path(engine)))
    if fmodel_output:
        search_dirs.append(fmodel_output / '.data')
    program_files = os.environ.get('PROGRAMFILES')
    if program_files:
        ue_default = Path(program_files) / 'Epic Games' / 'UE_5.4'
        search_dirs.extend(_engine_oodle_dirs(ue_default))
    if game_dir:
        search_dirs.extend([
            game_dir / 'Engine' / 'Binaries' / 'Win64',
            game_dir / 'Silver Palace' / 'Engine' / 'Binaries' / 'Win64',
            game_dir / 'SilverPalace' / 'Binaries' / 'Win64',
            game_dir / 'Silver Palace' / 'SilverPalace' / 'Binaries' / 'Win64',
        ])

    for folder in search_dirs:
        hit = _find_oodle_in_dir(folder)
        if hit is not None:
            return hit
    return None


def _get_oodle(dll_path: Path | None = None):
    global _oodle_dll, _oodle_dll_path
    if _oodle_dll is not None and (dll_path is None or _oodle_dll_path == dll_path):
        return _oodle_dll
    target = dll_path or find_oodle_dll()
    if not target or not target.is_file():
        raise FileNotFoundError('oo2core_9_win64.dll not found')
    dll = ctypes.CDLL(str(target))
    dll.OodleLZ_Decompress.argtypes = [
        ctypes.c_void_p, ctypes.c_ssize_t,
        ctypes.c_void_p, ctypes.c_ssize_t,
        ctypes.c_int, ctypes.c_int, ctypes.c_int,
        ctypes.c_void_p, ctypes.c_ssize_t,
        ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, ctypes.c_ssize_t,
        ctypes.c_int,
    ]
    dll.OodleLZ_Decompress.restype = ctypes.c_ssize_t
    _oodle_dll = dll
    _oodle_dll_path = target
    return dll


def decompress_oodle(src: bytes, raw_size: int, dll_path: Path | None = None) -> bytes:
    dll = _get_oodle(dll_path)
    dst = ctypes.create_string_buffer(raw_size)
    res = dll.OodleLZ_Decompress(
        src, len(src), dst, raw_size,
        1, 0, 0, None, 0, None, None, None, 0, 3
    )
    if res != raw_size:
        raise ValueError(f'OodleLZ_Decompress returned {res}, expected {raw_size}')
    return dst.raw


def patch_priority(utoc_path: Path) -> int:
    m = _PATCH_RE.search(utoc_path.name)
    return int(m.group(1)) if m else 0


def pkg_to_chunk_id(pkg_path: str, chunk_type: int = 1) -> bytes:
    pid = int(package_id(pkg_path), 16)
    return pid.to_bytes(8, 'little') + bytes((0, 0, 0, chunk_type))


def _is_player_mod_path(path: Path) -> bool:
    return any(part.lower() in _EXCLUDED_DIR_NAMES for part in path.parts)


def _normalize_mount_point(mp: str) -> str:
    norm = mp.replace('\\', '/')
    low = norm.lower()
    idx = low.find(_CONTENT_MARKER)
    if idx >= 0:
        tail = norm[idx + len(_CONTENT_MARKER):].strip('/')
        return '/Game/' + (tail + '/' if tail else '')
    return ''


def _read_fstring(buf: bytes, pos: int) -> tuple[str, int]:
    (length,) = struct.unpack_from('<i', buf, pos)
    pos += 4
    if length == 0:
        return '', pos
    if length > 0:
        end = pos + length
        return buf[pos : end - 1].decode('utf-8', errors='replace'), end
    wide_len = -length
    end = pos + wide_len * 2
    return buf[pos : end - 2].decode('utf-16-le', errors='replace'), end


class UtocReader:
    """UE 5.4 V7 .utoc/.ucas container reader (ignores TocMeta to avoid _P patch errors)."""

    def __init__(self, utoc_path: Path, oodle_path: Path | None = None):
        self.path = utoc_path
        self.ucas_path = utoc_path.with_suffix('.ucas')
        self._oodle_path = oodle_path
        raw = utoc_path.read_bytes()
        if len(raw) < 144 or raw[:16] != b'-==--==--==--==-':
            raise ValueError(f'Invalid .utoc header: {utoc_path}')
        self.version = raw[16]
        (
            self.header_size,
            self.entry_count,
            self.block_count,
            self.block_entry_size,
            self.comp_method_count,
            self.comp_method_len,
            self.comp_block_size,
            self.dir_index_size,
            self.partition_count,
        ) = struct.unpack_from('<9I', raw, 20)
        self.container_id = struct.unpack_from('<Q', raw, 56)[0]
        self.enc_guid_raw = raw[64:80]
        self.flags = raw[80]
        self.encrypted = bool(self.flags & 0x02)
        self.signed = bool(self.flags & 0x04)
        self.indexed = bool(self.flags & 0x08)
        self.perfect_hash_seeds_count = struct.unpack_from('<I', raw, 84)[0] if self.version >= 5 else 0
        self.no_hash_indices_count = struct.unpack_from('<I', raw, 96)[0] if self.version >= 5 else 0

        pos = self.header_size
        self._chunk_ids_off = pos
        pos += self.entry_count * 12
        self._offset_lengths_off = pos
        pos += self.entry_count * 10
        if self.version >= 5:
            pos += self.perfect_hash_seeds_count * 4
            pos += self.no_hash_indices_count * 4
        self._blocks_off = pos
        pos += self.block_count * self.block_entry_size
        self._methods_off = pos
        self.methods = ['None']
        for i in range(self.comp_method_count):
            s = raw[pos + i * self.comp_method_len : pos + (i + 1) * self.comp_method_len]
            self.methods.append(s.split(b'\x00', 1)[0].decode('ascii', errors='ignore'))
        pos += self.comp_method_count * self.comp_method_len
        if self.signed:
            (sig_sz,) = struct.unpack_from('<I', raw, pos)
            pos += 4 + sig_sz * 2 + self.block_count * 20
        self._dir_index_off = pos
        self._raw = raw
        self._index: dict[bytes, int] | None = None
        self._packages: list[str] | None = None

    def _build_index(self):
        if self._index is not None:
            return
        idx: dict[bytes, int] = {}
        raw = self._raw
        base = self._chunk_ids_off
        for i in range(self.entry_count):
            idx[raw[base + i * 12 : base + (i + 1) * 12]] = i
        self._index = idx

    def has_chunk(self, chunk_id: bytes) -> bool:
        self._build_index()
        return chunk_id in self._index

    def read_chunk(self, chunk_id: bytes, aes_key: bytes | None = None) -> bytes:
        self._build_index()
        i = self._index[chunk_id]
        raw = self._raw
        ol = raw[self._offset_lengths_off + i * 10 : self._offset_lengths_off + (i + 1) * 10]
        offset = int.from_bytes(ol[:5], 'big')
        length = int.from_bytes(ol[5:10], 'big')
        if length == 0:
            return b''
        if self.encrypted and not aes_key:
            raise ValueError('Encrypted container requires an AES key')

        first_block = offset // self.comp_block_size
        last_block = (offset + length - 1) // self.comp_block_size
        skip = offset % self.comp_block_size

        aes = _AesEcb(aes_key) if self.encrypted else None
        out = bytearray()
        try:
            with self.ucas_path.open('rb') as fh:
                for bidx in range(first_block, last_block + 1):
                    boff = self._blocks_off + bidx * 12
                    bdata = raw[boff : boff + 12]
                    phys = int.from_bytes(bdata[0:5], 'little')
                    comp_sz = int.from_bytes(bdata[5:8], 'little')
                    uncomp_sz = int.from_bytes(bdata[8:11], 'little')
                    method_idx = bdata[11]

                    read_sz = (comp_sz + 15) & ~15 if self.encrypted else comp_sz
                    fh.seek(phys)
                    buf = fh.read(read_sz)
                    if aes is not None:
                        buf = aes.decrypt(buf)[:comp_sz]
                    method = self.methods[method_idx] if method_idx < len(self.methods) else ''
                    if method == 'None' or method_idx == 0:
                        out.extend(buf[:uncomp_sz])
                    elif method.lower() == 'oodle':
                        out.extend(decompress_oodle(buf, uncomp_sz, self._oodle_path))
                    elif method.lower() == 'zlib':
                        out.extend(zlib.decompress(buf))
                    else:
                        raise ValueError(f'Unsupported IoStore compression: {method}')
        finally:
            if aes is not None:
                aes.close()
        return bytes(out[skip : skip + length])

    def list_packages(self, aes_key: bytes | None = None) -> list[str]:
        if self._packages is not None:
            return self._packages
        if not self.indexed or self.dir_index_size <= 0:
            self._packages = []
            return self._packages
        if self.encrypted and not aes_key:
            self._packages = []
            return self._packages
        dir_raw = self._raw[self._dir_index_off : self._dir_index_off + self.dir_index_size]
        if self.encrypted:
            if len(dir_raw) % 16 != 0:
                self._packages = []
                return self._packages
            with _AesEcb(aes_key) as aes:
                buf = aes.decrypt(dir_raw)
        else:
            buf = dir_raw

        try:
            mp, pos = _read_fstring(buf, 0)
            game_root = _normalize_mount_point(mp)
            if not game_root:
                self._packages = []
                return self._packages
            (dir_cnt,) = struct.unpack_from('<I', buf, pos)
            pos += 4
            dirs = list(struct.iter_unpack('<4I', buf[pos : pos + dir_cnt * 16]))
            pos += dir_cnt * 16
            (file_cnt,) = struct.unpack_from('<I', buf, pos)
            pos += 4
            files = list(struct.iter_unpack('<3I', buf[pos : pos + file_cnt * 12]))
            pos += file_cnt * 12
            (str_cnt,) = struct.unpack_from('<I', buf, pos)
            pos += 4
            strings: list[str] = []
            for _ in range(str_cnt):
                s, pos = _read_fstring(buf, pos)
                strings.append(s)
        except (struct.error, IndexError, ValueError):
            self._packages = []
            return self._packages

        NONE_IDX = 0xFFFFFFFF
        result: list[str] = []
        if dir_cnt > 0:
            stack: list[tuple[int, str]] = [(0, game_root)]
            while stack:
                d_idx, prefix = stack.pop()
                if d_idx >= dir_cnt:
                    continue
                name_idx, first_child, next_sibling, first_file = dirs[d_idx]
                if d_idx != 0 and name_idx < str_cnt:
                    cur_prefix = prefix + strings[name_idx] + '/'
                else:
                    cur_prefix = prefix
                if next_sibling != NONE_IDX and d_idx != 0:
                    stack.append((next_sibling, prefix))
                f_idx = first_file
                while f_idx != NONE_IDX and f_idx < file_cnt:
                    fname_idx, next_file, _user_data = files[f_idx]
                    if fname_idx < str_cnt:
                        fname = strings[fname_idx]
                        low = fname.lower()
                        if low.endswith('.uasset'):
                            result.append(cur_prefix + fname[:-7])
                        elif low.endswith('.umap'):
                            result.append(cur_prefix + fname[:-5])
                    f_idx = next_file
                if first_child != NONE_IDX:
                    stack.append((first_child, cur_prefix))
        self._packages = result
        return self._packages


class GameIoStore:
    """Multi-container native Silver Palace IoStore reader with patch priority."""

    def __init__(
        self,
        game_dir: Path,
        keys: dict[bytes, bytes] | None = None,
        oodle_path: Path | None = None,
        engine: str | Path | None = None,
    ):
        self.game_dir = Path(game_dir)
        self._keys = dict(keys or {})
        self._keys.setdefault(bytes(16), _ZERO_KEY)
        self._oodle_path = oodle_path or find_oodle_dll(game_dir=self.game_dir, engine=engine)
        self.readers: list[UtocReader] = []
        self._discover_utocs()

    def _pak_roots(self) -> list[Path]:
        roots: list[Path] = []
        for sub in (
            self.game_dir / 'Saved/PersistentDownloadDir/Paks',
            self.game_dir / 'SilverPalace/Saved/PersistentDownloadDir/Paks',
            self.game_dir / 'Silver Palace/SilverPalace/Saved/PersistentDownloadDir/Paks',
            self.game_dir / 'Content/Paks',
            self.game_dir / 'SilverPalace/Content/Paks',
            self.game_dir / 'Silver Palace/SilverPalace/Content/Paks',
        ):
            if sub.is_dir() and sub not in roots:
                roots.append(sub)
        if not roots and self.game_dir.is_dir() and self.game_dir.name.casefold() == 'paks':
            roots.append(self.game_dir)
        return roots

    def _discover_utocs(self):
        utoc_paths: list[Path] = []
        seen: set[Path] = set()
        for root in self._pak_roots():
            for p in root.rglob('*.utoc'):
                if _is_player_mod_path(p) or p.name.lower() == 'global.utoc':
                    continue
                if not p.with_suffix('.ucas').is_file():
                    continue
                rp = p.resolve()
                if rp.is_relative_to(root.resolve()) and not _is_player_mod_path(rp) and rp not in seen:
                    seen.add(rp)
                    utoc_paths.append(p)
        utoc_paths.sort(key=lambda p: (-patch_priority(p), p.name.lower()))
        for p in utoc_paths:
            try:
                self.readers.append(UtocReader(p, oodle_path=self._oodle_path))
            except Exception:
                continue

    def _key_for(self, reader: UtocReader) -> bytes | None:
        if not reader.encrypted:
            return None
        return self._keys.get(reader.enc_guid_raw)

    def read_package(self, package_path: str) -> bytes | None:
        cid = pkg_to_chunk_id(package_path, 1)
        for reader in self.readers:
            if not reader.has_chunk(cid):
                continue
            key = self._key_for(reader)
            if reader.encrypted and not key:
                continue
            return reader.read_chunk(cid, key)
        return None

    def list_packages(self, prefix: str = '') -> list[str]:
        pref = prefix.replace('\\', '/')
        pref_low = pref.lower()
        seen: dict[str, str] = {}
        for reader in self.readers:
            key = self._key_for(reader)
            if reader.encrypted and not key:
                continue
            for pkg in reader.list_packages(key):
                low = pkg.lower()
                if pref_low and not low.startswith(pref_low):
                    continue
                if low not in seen:
                    seen[low] = pkg
        return sorted(seen.values())


_DEFAULT_STORE_CACHE: tuple[str, GameIoStore] | None = None


def open_default(engine: str | Path | None = None) -> GameIoStore | None:
    """Open native Silver Palace GameIoStore from SP_GAME_DIR or FModel settings."""
    global _DEFAULT_STORE_CACHE
    fm_dir, fm_out, fm_keys = _read_fmodel_config()
    env_game = os.environ.get('SP_GAME_DIR')
    env_key = _parse_hex_key(os.environ.get('SP_AES_KEY'))
    if env_key:
        fm_keys[bytes(16)] = env_key

    game_dir: Path | None = None
    if env_game is not None:
        p = Path(env_game)
        game_dir = p if p.is_dir() else None
    elif fm_dir and fm_dir.is_dir():
        game_dir = fm_dir

    if not game_dir:
        return None
    oodle = find_oodle_dll(fmodel_output=fm_out, game_dir=game_dir, engine=engine)
    if not oodle:
        return None
    cache_key = f'{game_dir.resolve()}|{oodle.resolve()}|{len(fm_keys)}'
    if _DEFAULT_STORE_CACHE and _DEFAULT_STORE_CACHE[0] == cache_key:
        return _DEFAULT_STORE_CACHE[1]
    store = GameIoStore(game_dir=game_dir, keys=fm_keys, oodle_path=oodle, engine=engine)
    if not store.readers:
        return None
    _DEFAULT_STORE_CACHE = (cache_key, store)
    return store
