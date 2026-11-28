"""雷优设备通道分析 · 桌面应用入口。

用法：
    python main.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QDialog
except ModuleNotFoundError as exc:  # 依赖没装到这个解释器上
    if exc.name and exc.name.split(".")[0] == "PySide6":
        print(
            "缺少依赖 PySide6，当前 Python 解释器：\n"
            f"  {sys.executable}\n\n"
            "请在命令行执行下面这行安装（国内镜像，速度快）：\n"
            f'  "{sys.executable}" -m pip install -i '
            "https://mirrors.aliyun.com/pypi/simple/ PySide6 openpyxl\n\n"
            "或者直接双击目录里的「启动应用.bat」，它会自动挑一个装好依赖的 Python。",
            file=sys.stderr,
        )
        raise SystemExit(2)
    raise

from core import config as cfg
from core.api import ApiError, AuthError, LeotechAPI, Snapshot
from ui.login_dialog import LoginDialog
from ui.main_window import MainWindow


def load_cache() -> Snapshot | None:
    if not cfg.CACHE_FILE.exists():
        return None
    try:
        import json
        return Snapshot.from_json(json.loads(cfg.CACHE_FILE.read_text(encoding="utf-8")))
    except Exception:
        return None


def cache_is_stale(minutes: int) -> bool:
    if not cfg.CACHE_FILE.exists():
        return True
    age = (
        __import__("time").time() - cfg.CACHE_FILE.stat().st_mtime
    ) / 60
    return age > minutes


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("雷优设备通道分析")

    conf = cfg.load_config()
    api = LeotechAPI(
        base_url=conf.get("base_url", "https://app.leotechnology.cn"),
        api_prefix=conf.get("api_prefix", "/api/"),
        token=cfg.get_token(),
    )

    user_name = ""
    need_login = not api.token
    if api.token:
        try:
            info = api.check_token()
            user_name = info.get("name") or info.get("username") or ""
        except AuthError:
            need_login = True
        except ApiError:
            # 网络问题先不强制登录，进入后再同步
            need_login = False

    if need_login:
        dlg = LoginDialog(api)
        if dlg.exec() != QDialog.Accepted:
            return 0
        dlg.save_credentials()

    win = MainWindow(api, load_cache())
    win.user_name = user_name
    win.refresh_account()
    # 按屏幕可用区域自适应，避免小屏下内容被裁
    screen = app.primaryScreen().availableGeometry()
    win.resize(min(1360, screen.width() - 40), min(860, screen.height() - 40))
    win.move(screen.center() - win.rect().center())
    win.show()

    if cache_is_stale(int(conf.get("cache_minutes", 30))):
        win.start_sync()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
