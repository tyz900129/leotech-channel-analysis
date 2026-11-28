"""打包成单文件 exe（PyInstaller）。

运行：
    python scripts/build_exe.py

产物：dist/雷优设备通道分析.exe
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "雷优设备通道分析"

# 用不到的模块一律排除，能显著压缩体积
EXCLUDES = [
    "tkinter", "unittest", "pydoc", "doctest", "pytest", "matplotlib", "numpy",
    "pandas", "scipy", "PIL", "IPython", "notebook",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickWidgets", "PySide6.QtQml",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput", "PySide6.Qt3DAnimation",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtSerialPort", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtDesigner",
    "PySide6.QtHelp", "PySide6.QtUiTools", "PySide6.QtOpenGLWidgets",
]


def main() -> int:
    icon = ROOT / "assets" / "app.ico"
    if not icon.exists():
        print("图标缺失，先生成…")
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_icon.py")], check=True)

    dist, build = ROOT / "dist", ROOT / "build"
    for d in (dist, build):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", APP_NAME,
        "--icon", str(icon),
        "--distpath", str(dist),
        "--workpath", str(build),
        "--specpath", str(build),
    ]
    for mod in EXCLUDES:
        args += ["--exclude-module", mod]
    args.append(str(ROOT / "main.py"))

    print("开始打包（首次约 2–5 分钟）…")
    t0 = time.time()
    proc = subprocess.run(args, cwd=str(ROOT))
    print(f"PyInstaller 退出码 {proc.returncode}，耗时 {time.time() - t0:.0f}s")
    if proc.returncode != 0:
        return proc.returncode

    exe = dist / f"{APP_NAME}.exe"
    if not exe.exists():
        print("未找到产物：", exe)
        return 1
    print(f"\n产物：{exe}")
    print(f"大小：{exe.stat().st_size / 1024 / 1024:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
