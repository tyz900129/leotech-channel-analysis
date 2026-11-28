"""雷优物联网平台接口客户端（纯 HTTP，无需浏览器）。

已通过真实抓包确认：
  POST /api/auth/app/login           {"username","password"} -> data.token
  GET  /api/user/info                token 头鉴权
  GET  /api/devices/page             pageNumber/pageSize/deviceSystem/... -> data.total / data.list
  GET  /api/devices/show/{deviceId}  设备详情（含 number 表号、channelName 串口、productName 协议）
  GET  /api/gateways/page            pageNumber/pageSize -> data.list
  GET  /api/devices/show/device-monitoring  实时监测（带 focusInfo 读数）
"""
from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Callable

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/158.0.0.0 Safari/537.36 Edg/158.0.0.0"


class ApiError(Exception):
    """接口业务错误。"""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


class AuthError(ApiError):
    """登录态失效，需要重新登录。"""


@dataclass
class Snapshot:
    """一次同步得到的完整数据。"""

    devices: list[dict] = field(default_factory=list)
    gateway_list: list[dict] = field(default_factory=list)
    details: dict[str, dict] = field(default_factory=dict)
    saved_at: str = ""

    def to_json(self) -> dict:
        return {
            "saved_at": self.saved_at,
            "devices": self.devices,
            "gateway_list": self.gateway_list,
            "details": self.details,
        }

    @classmethod
    def from_json(cls, obj: dict) -> "Snapshot":
        return cls(
            devices=obj.get("devices") or [],
            gateway_list=obj.get("gateway_list") or [],
            details=obj.get("details") or {},
            saved_at=obj.get("saved_at", ""),
        )


AUTH_CODES = {"401", "400003", "400004", "-1"}


class LeotechAPI:
    def __init__(self, base_url: str = "https://app.leotechnology.cn", api_prefix: str = "/api/",
                 token: str = "", timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.api_prefix = api_prefix if api_prefix.startswith("/") else "/" + api_prefix
        self.token = token
        self.timeout = timeout
        self._ctx = ssl.create_default_context()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ 底层请求
    def _url(self, path: str, params: dict | None = None) -> str:
        url = f"{self.base_url}{self.api_prefix}{path.lstrip('/')}"
        if params:
            clean = {k: v for k, v in params.items() if v not in (None, "")}
            if clean:
                url += "?" + urllib.parse.urlencode(clean)
        return url

    def _request(self, path: str, params: dict | None = None, method: str = "GET",
                 body: dict | None = None, retries: int = 2) -> dict:
        url = self._url(path, params)
        data = None
        headers = {"accept": "application/json, text/plain, */*", "user-agent": UA}
        if self.token:
            headers["token"] = self.token
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["content-type"] = "application/json"

        last_err: Exception | None = None
        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                payload = json.loads(raw)
            except urllib.error.HTTPError as exc:
                raw = exc.read().decode("utf-8", "replace")
                try:
                    payload = json.loads(raw)
                except Exception:
                    raise ApiError(f"HTTP {exc.code} {exc.reason}") from exc
            except Exception as exc:  # 网络抖动
                last_err = exc
                if attempt < retries:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise ApiError(f"网络请求失败：{exc}") from exc

            code = str(payload.get("code", ""))
            if code == "200000":
                return payload.get("data")
            msg = payload.get("message") or f"接口返回 code={code}"
            if code in AUTH_CODES or "登录" in msg or "token" in msg.lower():
                raise AuthError(msg, code)
            raise ApiError(msg, code)
        raise ApiError(f"网络请求失败：{last_err}")

    # ------------------------------------------------------------ 业务接口
    def login(self, username: str, password: str) -> str:
        data = self._request("auth/app/login", method="POST",
                             body={"username": username, "password": password})
        token = (data or {}).get("token") or ""
        if not token:
            raise ApiError("登录返回中没有 token")
        self.token = token
        return token

    def user_info(self) -> dict:
        return self._request("user/info") or {}

    def check_token(self) -> dict:
        """校验当前 token 是否有效，返回用户信息。"""
        return self.user_info()

    def gateways(self) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            data = self._request("gateways/page", {"pageNumber": page, "pageSize": 100}) or {}
            chunk = data.get("list") or []
            out.extend(chunk)
            total = int(data.get("total") or 0)
            if not chunk or len(out) >= total:
                break
            page += 1
            if page > 200:
                break
        return out

    def devices(self, page_size: int = 100, device_system: int | None = None) -> list[dict]:
        out: list[dict] = []
        page = 1
        while True:
            params = {"pageNumber": page, "pageSize": page_size}
            if device_system:
                params["deviceSystem"] = device_system
            data = self._request("devices/page", params) or {}
            chunk = data.get("list") or []
            out.extend(chunk)
            total = int(data.get("total") or 0)
            if not chunk or len(out) >= total:
                break
            page += 1
            if page > 500:
                break
        return out

    def device_detail(self, device_id: str) -> dict:
        return self._request(f"devices/show/{device_id}") or {}

    def monitoring(self, page_size: int = 100, device_system: int | None = None) -> list[dict]:
        """实时监测列表（带 focusInfo 读数）。"""
        out: list[dict] = []
        page = 1
        while True:
            params = {"pageNumber": page, "pageSize": page_size}
            if device_system:
                params["deviceSystem"] = device_system
            data = self._request("devices/show/device-monitoring", params) or {}
            chunk = data.get("list") or []
            out.extend(chunk)
            total = int(data.get("total") or 0)
            if not chunk or len(out) >= total:
                break
            page += 1
            if page > 500:
                break
        return out

    # ------------------------------------------------------------ 全量同步
    def sync(self, with_details: bool = True, workers: int = 16,
             progress: Callable[[str, int, int], None] | None = None) -> Snapshot:
        """拉取全部设备 + 网关 + 设备详情。

        progress(stage_text, done, total)
        """
        snap = Snapshot()
        if progress:
            progress("读取网关列表", 0, 1)
        snap.gateway_list = self.gateways()

        if progress:
            progress("读取设备列表", 0, 1)
        snap.devices = self.devices()

        if with_details and snap.devices:
            total = len(snap.devices)
            done = 0
            if progress:
                progress("读取设备详情", 0, total)

            def work(dev: dict) -> tuple[str, dict]:
                try:
                    return dev.get("id", ""), self.device_detail(dev.get("id", ""))
                except AuthError:
                    raise
                except Exception:
                    return dev.get("id", ""), {}

            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(work, d) for d in snap.devices]
                for fut in futures:
                    dev_id, detail = fut.result()
                    if detail:
                        with self._lock:
                            snap.details[dev_id] = detail
                    done += 1
                    if progress and done % 20 == 0:
                        progress("读取设备详情", done, total)
            if progress:
                progress("读取设备详情", total, total)

            # 个别失败的重试两轮，避免详情缺失影响通道统计
            for attempt in range(2):
                missing = [d for d in snap.devices if d.get("id") not in snap.details]
                if not missing:
                    break
                time.sleep(0.4 * (attempt + 1))
                for dev in missing:
                    try:
                        snap.details[dev["id"]] = self.device_detail(dev["id"])
                    except Exception:
                        pass

        snap.saved_at = time.strftime("%Y-%m-%d %H:%M:%S")
        return snap
