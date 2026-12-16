# SPDX-License-Identifier: GPL-3.0-or-later
"""Build the project modules with the user's local UE install and cache only their outputs."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import zipfile

TEMPLATE = Path(__file__).resolve().parent / 'template'
MODULES = {'Binaries/Win64': 'SilverPalace', 'Plugins/SPForge/Binaries/Win64': 'SPForge'}


def check_engine(engine):
    root = engine / 'Engine'
    try:
        version = json.loads((root / 'Build/Build.version').read_text('utf-8-sig'))
        build_id = json.loads((root / 'Binaries/Win64/UnrealEditor.modules').read_text('utf-8-sig'))['BuildId']
    except (KeyError, OSError, ValueError) as exc:
        raise RuntimeError('无法读取 UE 版本，请选择包含 Engine 的 UE 5.4.4 安装目录') from exc
    if tuple(version.get(k) for k in ('MajorVersion', 'MinorVersion', 'PatchVersion')) != (5, 4, 4) or not build_id:
        raise RuntimeError('当前打包模板需要 UE 5.4.4，请核对构建设置')
    return build_id


def _key(engine, build_id):
    digest = hashlib.sha256(str(engine.resolve()).encode('utf8') + b'\0' + build_id.encode('utf8'))
    for path in sorted(TEMPLATE.rglob('*')):
        if path.is_file() and 'Binaries' not in path.parts and 'Intermediate' not in path.parts:
            digest.update(path.relative_to(TEMPLATE).as_posix().encode('utf8') + b'\0')
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _files():
    for folder, module in MODULES.items():
        yield folder + '/UnrealEditor.modules'
        yield folder + '/UnrealEditor-' + module + '.dll'


def _validate(data, build_id):
    for folder, module in MODULES.items():
        spec = json.loads(data[folder + '/UnrealEditor.modules'].decode('utf-8-sig'))
        dll = 'UnrealEditor-' + module + '.dll'
        if spec['BuildId'] != build_id or spec['Modules'] != {module: dll} or not data[folder + '/' + dll].startswith(b'MZ'):
            raise ValueError('UE 构建结果与引擎版本或模块名不匹配')


def _compile(engine, tmp, log):
    binaries = engine / 'Engine/Binaries'
    ubt = binaries / 'DotNET/UnrealBuildTool/UnrealBuildTool.dll'
    dotnet = next((binaries / 'ThirdParty/DotNet').glob('*/windows/dotnet.exe'), None)
    if not ubt.is_file() or not dotnet:
        raise RuntimeError('找不到 UnrealBuildTool 或 UE 自带的 .NET，请检查 UE 5.4.4 安装')
    project = tmp / 'SPBuild'
    shutil.copytree(TEMPLATE, project, ignore=shutil.ignore_patterns('Binaries', 'Intermediate', '*.pdb'))
    args = [str(dotnet), str(ubt), 'SilverPalaceEditor', 'Win64', 'Development',
            '-Project=' + str(project / 'SilverPalace.uproject'), '-WaitMutex', '-NoHotReloadFromIDE',
            '-NoEngineChanges', '-MaxParallelActions=4', '-Log=' + str(log / 'EditorBuild.log')]
    with (log / 'EditorBuild.console.log').open('wb') as console:
        result = subprocess.run(args, cwd=project, stdin=subprocess.DEVNULL, stdout=console,
                                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW, timeout=2700)
    if result.returncode:
        raise RuntimeError('UE 模块编译失败，请检查 VS 2022 的 MSVC v143 和 Windows SDK，详见 logs/EditorBuild.console.log')
    return {name: (project / name).read_bytes() for name in _files()}


def stage_editor(engine, project, log, status):
    build_id = check_engine(engine)
    root = Path(os.environ['LOCALAPPDATA']) / 'SPForge/Editor'
    cache = root / (_key(engine, build_id) + '.zip')
    try:
        with zipfile.ZipFile(cache) as archive:
            data = {name: archive.read(name) for name in _files()}
        _validate(data, build_id)
        status('复用已编译的 UE 模块')
    except (OSError, KeyError, ValueError, TypeError, zipfile.BadZipFile):
        status('首次打包或模板已更新，正在本机编译 UE 模块')
        data = _compile(engine, project.parent, log)
        _validate(data, build_id)
        try:
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as tmp:
                staged = Path(tmp) / 'editor.zip'
                with zipfile.ZipFile(staged, 'w', zipfile.ZIP_DEFLATED) as archive:
                    for name, content in data.items():
                        archive.writestr(name, content)
                os.replace(staged, cache)
        except OSError as exc:
            print('UE 缓存写入失败，本次仍可继续打包', exc, flush=True)
    for name, content in data.items():
        target = project / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
