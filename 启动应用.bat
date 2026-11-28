@echo off
chcp 65001 >nul
title 雷优设备通道分析
cd /d "%~dp0"
setlocal EnableExtensions

set "PY="

rem 1) 优先用 PATH 里的 python
python -c "import PySide6" >nul 2>&1
if not errorlevel 1 set "PY=python"

rem 2) 退而寻找 WorkBuddy 内置的、已装好依赖的 Python
if not defined PY (
  for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do (
    if not defined PY if exist "%%D\python.exe" (
      "%%D\python.exe" -c "import PySide6" >nul 2>&1
      if not errorlevel 1 set "PY=%%D\python.exe"
    )
  )
)

if defined PY (
  echo [启动] 解释器: %PY%
  "%PY%" main.py
  if errorlevel 1 pause
) else (
  echo.
  echo   没有找到装有 PySide6 的 Python。
  echo.
  echo   请在本目录执行：
  echo     python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ PySide6 openpyxl
  echo   或双击 安装依赖.bat
  echo.
  pause
)
endlocal
