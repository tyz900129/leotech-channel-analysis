"""
一次性抓包探测脚本
==================
用途：打开真实的 MS Edge 浏览器窗口，由用户手动登录，脚本自动记录所有 /api/ 请求与响应，
      登录成功后自动访问「设备列表」「网关列表」页，并抓取一个给水设备的详情，
      把结果保存到 captures/ 目录，供后续分析接口字段（通道 commAddress、协议、表号等）。

运行：
    python scripts/probe_capture.py
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from playwright.async_api import async_playwright

BASE = "https://app.leotechnology.cn"
ROOT = Path(__file__).resolve().parent.parent
CAP_DIR = ROOT / "captures"
RAW_DIR = CAP_DIR / "raw"
PROFILE_DIR = ROOT / "data" / "browser_profile"

LOGIN_TIMEOUT = 600          # 最多等你登录 10 分钟
MAX_BODY = 400_000


def log(msg: str) -> None:
    print(f"[probe] {msg}", flush=True)


async def main() -> None:
    CAP_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        ctx = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            channel="msedge",
            headless=False,
            viewport=None,
            args=["--start-maximized"],
        )
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        records: list[dict] = []
        seen_urls: dict[str, int] = {}
        devices_page_meta: dict = {}

        async def on_response(resp):
            url = resp.url
            if "/api/" not in url:
                return
            try:
                ctype = resp.headers.get("content-type", "")
                if "json" not in ctype:
                    return
                body = await resp.text()
            except Exception:
                return
            short = url.split("?")[0].replace(BASE, "")
            seen_urls[short] = seen_urls.get(short, 0) + 1
            rec = {
                "url": url,
                "short": short,
                "status": resp.status,
                "method": resp.request.method,
                "req_headers": dict(resp.request.headers),
                "post_data": resp.request.post_data,
                "body": body[:MAX_BODY],
                "ts": time.strftime("%H:%M:%S"),
            }
            records.append(rec)
            idx = len(records)
            (RAW_DIR / f"{idx:04d}{re.sub(r'[^A-Za-z0-9]+', '_', short)[:60]}.json").write_text(
                json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            log(f"{idx:04d} {short} [{resp.status}] {len(body)}B")
            if "devices/page" in url and not devices_page_meta:
                devices_page_meta.update({"url": url, "headers": dict(resp.request.headers), "body": body})

        ctx.on("response", lambda r: asyncio.create_task(on_response(r)))

        log(f"打开 {BASE} ...")
        await page.goto(BASE + "/", wait_until="domcontentloaded")

        log("=" * 62)
        log("请在浏览器窗口里手动登录（账号密码 / 验证码都可以）。")
        log("登录成功后脚本会自动继续，请勿关闭窗口。")
        log("=" * 62)

        # 1) 等待登录成功：localStorage 出现 token，或已进入非 login 路由
        deadline = time.time() + LOGIN_TIMEOUT
        logged_in = False
        while time.time() < deadline:
            await asyncio.sleep(2)
            try:
                url = page.url
                keys = await page.evaluate("() => Object.keys(window.localStorage)")
                tokenish = [k for k in keys if re.search(r"token|auth|user", k, re.I)]
                has_token = any(
                    (await page.evaluate("k => (localStorage.getItem(k)||'').length > 8", k))
                    for k in tokenish
                )
                if has_token and "/login" not in url:
                    logged_in = True
                    break
            except Exception:
                continue

        if not logged_in:
            log("等待超时，未检测到登录状态。已保存目前已抓到的请求。")
        else:
            log("检测到登录成功，开始自动访问各页面 ...")

            # 2) 设备列表
            for name, path, wait in [
                ("设备列表", "/#/deviceList", 9),
                ("网关列表", "/#/gatewayList", 7),
            ]:
                try:
                    await page.goto(BASE + path, wait_until="domcontentloaded")
                    await asyncio.sleep(wait)
                    log(f"已访问 {name}")
                except Exception as exc:
                    log(f"访问 {name} 失败: {exc}")

            # 3) 抓一个给水设备详情（找 deviceSystem==2 的设备）
            if devices_page_meta:
                try:
                    data = json.loads(devices_page_meta["body"]).get("data", {})
                    lst = data.get("list") or []
                    water = [d for d in lst if d.get("deviceSystem") == 2] or lst
                    if water:
                        dev = water[0]
                        detail_url = re.sub(r"devices/page.*$", f"devices/show/{dev['deviceId']}", devices_page_meta["url"])
                        resp = await ctx.request.get(detail_url, headers=devices_page_meta["headers"])
                        txt = await resp.text()
                        (RAW_DIR / f"detail_{dev['deviceId']}.json").write_text(
                            json.dumps(
                                {
                                    "url": detail_url,
                                    "status": resp.status,
                                    "body": txt[:MAX_BODY],
                                    "target_device": dev,
                                },
                                ensure_ascii=False,
                                indent=2,
                            ),
                            encoding="utf-8",
                        )
                        log(f"已抓设备详情 {dev['deviceId']} ({dev.get('deviceName')}) [{resp.status}]")
                except Exception as exc:
                    log(f"抓设备详情失败: {exc}")

        summary = {
            "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "logged_in": logged_in,
            "endpoints": sorted(seen_urls.items(), key=lambda kv: -kv[1]),
            "total_records": len(records),
            "devices_page_url": devices_page_meta.get("url"),
        }
        (CAP_DIR / "summary.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        log("接口清单：")
        for k, v in summary["endpoints"]:
            log(f"  {v:>3}x  {k}")
        log(f"结果已保存到 {CAP_DIR}")
        await asyncio.sleep(3)
        await ctx.close()


if __name__ == "__main__":
    asyncio.run(main())
