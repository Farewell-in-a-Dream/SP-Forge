# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a deterministic, installable Blender ZIP from this checkout (Python 3.11+)."""
import ast
import hashlib
from pathlib import Path
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'sp_editable_import'
manifest = tomllib.loads((SRC / 'blender_manifest.toml').read_text('utf8'))
name = manifest['id'] + '-' + manifest['version'] + '.zip'
dist = ROOT / 'dist'
dist.mkdir(exist_ok=True)
archive = dist / name
entries = {'LICENSE': (ROOT / 'LICENSE').read_bytes()}
for path in SRC.rglob('*'):
    if path.is_symlink() or not path.resolve().is_relative_to(SRC.resolve()):
        raise ValueError(f'Unexpected link {path}')
    if not path.is_file() or '__pycache__' in path.parts:
        continue
    key = path.relative_to(SRC).as_posix()
    if path.suffix not in {'.py', '.pyi', '.toml', '.cpp', '.h', '.cs', '.inl', '.uplugin', '.uproject', '.ini'} and key not in {
            'pipeline/blake3/blake3.cp314-win_amd64.pyd', 'pipeline/blake3/py.typed', 'pipeline/blake3/LICENSE'}:
        raise ValueError(f'Unexpected file {key}')
    if any(folder in path.parts for folder in ('Binaries', 'Intermediate', 'Saved', 'Content')):
        raise ValueError(f'Unexpected build output {key}')
    data = path.read_bytes()
    if path.suffix == '.py':
        ast.parse(data, filename=key)
    entries[key] = data
with zipfile.ZipFile(archive, 'w') as z:
    for key, data in sorted(entries.items()):
        z.writestr(zipfile.ZipInfo(key), data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
with zipfile.ZipFile(archive) as z:
    if z.testzip() or {n: z.read(n) for n in z.namelist()} != entries:
        raise ValueError('ZIP contents do not match source')
checksum = hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + name + '\n'
(archive.with_suffix('.zip.sha256')).write_text(checksum, encoding='ascii', newline='\n')
print(checksum, end='')
