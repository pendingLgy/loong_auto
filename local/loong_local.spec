# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the local gateway executable.

该文件只用于构建单文件可执行程序，不参与 uv / uvicorn 源码启动。
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

# SPECPATH 是当前 spec 文件所在目录（local/）。
here = Path(SPECPATH)
# local/src 作为 PyInstaller 的模块搜索路径。
src = here / "src"

# PyInstaller 无法可靠发现以下包中的动态导入，需要显式收集。
# 例如 uvicorn 会根据运行环境动态加载 loops、protocols、lifespan 模块；
# dependency_injector 和 workspace 包也存在动态模块导入。
hiddenimports = sorted(set(
    collect_submodules("uvicorn")
    + collect_submodules("dependency_injector")
    + collect_submodules("loong_cloud_client")
    + collect_submodules("loong_contracts")
    + collect_submodules("docx")
    + collect_submodules("openpyxl")
    + [
        # SQLite 异步驱动，SQLAlchemy 通过字符串动态选择方言。
        "aiosqlite",
        "sqlalchemy.dialects.sqlite.aiosqlite",
        # Uvicorn 运行时的动态实现模块。
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.loops.asyncio",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.http.h11_impl",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.protocols.websockets.websockets_impl",
        "uvicorn.protocols.websockets.wsproto_impl",
        "uvicorn.lifespan.on",
        "uvicorn.lifespan.off",
    ]
))

# 分析入口及依赖。
# 入口使用模块入口，等价于 python -m loong_local。
a = Analysis(
    [str(src / "loong_local" / "__main__.py")],
    pathex=[str(src)],
    binaries=[],
    # 把默认配置一起打进可执行文件；运行时解压到 sys._MEIPASS。
    # 应用首次启动会复制到用户目录 ~/loong_local/config.yaml。
    datas=[(str(here / "config.example.yaml"), ".")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

# 将纯 Python 模块打包成 PYZ 归档。
pyz = PYZ(a.pure)

# 生成单文件可执行程序。
# 没有 COLLECT 阶段，因此是 onefile 模式。
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    # 输出文件名；Windows 会自动追加 .exe。
    name="loong-local",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # 不使用 UPX，避免部分 Windows 环境兼容性问题。
    upx=False,
    # 保留控制台，便于查看启动日志和错误。
    console=True,
)
