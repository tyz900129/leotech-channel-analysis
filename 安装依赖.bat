@echo off
chcp 65001 >nul
title 安装依赖 - 雷优设备通道分析
cd /d "%~dp0"

echo 使用解释器：python
python -c "import sys; print('  ' + sys.executable)"

echo.
echo 正在从阿里云镜像安装 PySide6 / openpyxl，请稍候...
echo.
python -m pip install -i https://mirrors.aliyun.com/pypi/simple/ --trusted-host mirrors.aliyun.com PySide6 openpyxl

echo.
python -c "import PySide6, openpyxl; print('安装成功：PySide6', PySide6.__version__, '/ openpyxl', openpyxl.__version__)"
if errorlevel 1 (
  echo.
  echo 安装未完成，请把上面的报错发给我。
)
echo.
pause
