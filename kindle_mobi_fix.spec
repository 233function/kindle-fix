# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

project_dir = Path.cwd()
deps_dir = project_dir / 'dependencies'

def collect_datas(root_dir, target_prefix):
    items = []
    for path in root_dir.rglob('*'):
        if path.is_file():
            rel_parent = path.parent.relative_to(root_dir)
            dest = str(Path(target_prefix) / rel_parent) if rel_parent.parts else target_prefix
            items.append((str(path), dest))
    return items


a = Analysis(
    [str(project_dir / 'kindle_mobi_fix.py')],
    pathex=[str(project_dir)],
    binaries=[],
    datas=collect_datas(deps_dir, 'dependencies'),
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='kindle_mobi_fix',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    icon='icon.ico',
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
