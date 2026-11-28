"""界面冒烟测试：离屏渲染四个页面并截图，便于校验排版。

运行：python scripts/ui_smoke_test.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.api import LeotechAPI, Snapshot  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402


def main() -> None:
    app = QApplication(sys.argv)
    cache = ROOT / "data" / "cache.json"
    snap = Snapshot.from_json(json.loads(cache.read_text(encoding="utf-8")))
    api = LeotechAPI(token="test")

    win = MainWindow(api, snap)
    win.user_name = "万悦城"
    win.resize(1360, 860)
    # 用真实平台渲染字体，但不真正显示到屏幕上
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.show()

    out = ROOT / "captures" / "ui"
    out.mkdir(parents=True, exist_ok=True)
    names = ["overview", "gateways", "water", "ports", "check", "devices"]
    for i, name in enumerate(names):
        win.switch_page(i)
        app.processEvents()
        win.grab().save(str(out / f"{name}.png"))
        print("saved", out / f"{name}.png")

    # 接入校验：跑几种结论，便于核对配色与排版
    win.switch_page(4)
    for tag, query, number in (("check_block", "永民手作", "23080260049"),
                               ("check_ok", "永民手作", "2308026004C")):
        win.chk_search.setText(query)
        app.processEvents()
        # 选中第一只「给水」设备
        for row in range(win.chk_list.count()):
            item = win.chk_list.item(row)
            dev = item.data(Qt.UserRole)
            if dev is not None and dev.is_water:
                win.chk_list.setCurrentRow(row)
                break
        win.chk_proto.setCurrentText("Modbus")
        win.chk_number.setText(number)
        app.processEvents()
        win._do_check()
        app.processEvents()
        win.grab().save(str(out / f"{tag}.png"))
        print("saved", out / f"{tag}.png")

    app.quit()


if __name__ == "__main__":
    main()
