"""配置与本地凭据存储（Windows 下用 DPAPI 加密，非 Windows 退回 base64）。"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    # 打包成 exe 后，数据目录放在 exe 旁边；不可写时退回用户目录
    ROOT = Path(sys.executable).resolve().parent
    DATA_DIR = ROOT / "data"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        probe = DATA_DIR / ".writable"
        probe.write_text("1", encoding="utf-8")
        probe.unlink()
    except Exception:
        DATA_DIR = Path.home() / "AppData" / "Roaming" / "LeotechChannel" / "data"
        DATA_DIR.mkdir(parents=True, exist_ok=True)
else:
    ROOT = Path(__file__).resolve().parent.parent
    DATA_DIR = ROOT / "data"
    DATA_DIR.mkdir(parents=True, exist_ok=True)

CONFIG_FILE = DATA_DIR / "config.json"
SESSION_FILE = DATA_DIR / "session.json"
CACHE_FILE = DATA_DIR / "cache.json"

DEFAULTS: dict = {
    "base_url": "https://app.leotechnology.cn",
    "api_prefix": "/api/",
    "page_size": 100,
    "detail_workers": 16,
    "cache_minutes": 30,
    "remember_password": False,
    "last_username": "",
    # 单串口设备数上限：RS485 单段标准节点数为 32（1 单位负载收发器）
    "channel_limit": 32,
    "channel_warn_ratio": 0.8,
}


# ---------------------------------------------------------------- 加密小工具
def _dpapi(data: bytes, protect: bool) -> bytes:
    """调用 Windows DPAPI 加解密，仅当前用户可解。"""
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    blob_in = DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    desc = ctypes.c_wchar_p("leotech")
    if protect:
        ok = fn(ctypes.byref(blob_in), desc, None, None, None, 0, ctypes.byref(blob_out))
    else:
        ok = fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out))
    if not ok:
        raise OSError("DPAPI 调用失败")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def seal(text: str) -> str:
    raw = text.encode("utf-8")
    if sys.platform == "win32":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(raw, True)).decode()
        except Exception:
            pass
    return "b64:" + base64.b64encode(raw).decode()


def unseal(token: str) -> str:
    if not token:
        return ""
    try:
        if token.startswith("dpapi:"):
            return _dpapi(base64.b64decode(token[6:]), False).decode("utf-8")
        if token.startswith("b64:"):
            return base64.b64decode(token[4:]).decode("utf-8")
    except Exception:
        return ""
    return ""


# ---------------------------------------------------------------- 读写
def load_config() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def load_session() -> dict:
    if SESSION_FILE.exists():
        try:
            return json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_session(token: str, username: str, password: str | None = None) -> None:
    sess = {"token": seal(token), "username": username}
    if password is not None:
        sess["password"] = seal(password) if password else ""
    SESSION_FILE.write_text(json.dumps(sess, ensure_ascii=False, indent=2), encoding="utf-8")


def clear_session() -> None:
    if SESSION_FILE.exists():
        SESSION_FILE.unlink()


def get_token() -> str:
    return unseal(load_session().get("token", ""))


def get_saved_password() -> str:
    return unseal(load_session().get("password", ""))
