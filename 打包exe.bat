@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "PY="
python -c "import PyInstaller, PySide6, openpyxl" >nul 2>&1
if not errorlevel 1 set "PY=python"

if not defined PY (
  for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do (
    if not defined PY if exist "%%D\python.exe" (
      "%%D\python.exe" -c "import PyInstaller, PySide6, openpyxl" >nul 2>&1
      if not errorlevel 1 set "PY=%%D\python.exe"
    )
  )
)

if not defined PY (
  echo 未找到同时装了 PyInstaller / PySide6 / openpyxl 的 Python。
  echo 请先执行：
  echo   python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ PySide6 openpyxl pyinstaller
  pause
  exit /b 1
)

echo 使用解释器：%PY%
"%PY%" scripts\build_exe.py
if errorlevel 1 (
  echo 打包失败，请查看上方日志。
  pause
  exit /b 1
)
echo.
echo 打包完成：dist\雷优设备通道分析.exe
pause
