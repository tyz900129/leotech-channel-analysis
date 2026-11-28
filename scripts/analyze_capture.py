"""
分析 captures/ 目录里的抓包结果，输出：
1. 所有接口清单（含请求方式、参数）
2. 设备列表 / 设备详情响应的完整字段树（字段名 + 示例值）
3. 疑似「通道 / 协议 / 表号 / 串口」字段的候选清单

运行：python scripts/analyze_capture.py
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "captures" / "raw"

HINT = re.compile(r"comm|channel|port|address|addr|protocol|proto|meter|serial|baud|parity|slave|system|gateway", re.I)


def walk(obj, prefix="", out=None, depth=0):
    """展开 JSON，收集 路径 -> 示例值。"""
    if out is None:
        out = {}
    if depth > 6:
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            walk(v, f"{prefix}.{k}" if prefix else k, out, depth + 1)
    elif isinstance(obj, list):
        if obj:
            walk(obj[0], f"{prefix}[]", out, depth + 1)
        else:
            out.setdefault(prefix + "[]", "<empty list>")
    else:
        out.setdefault(prefix, obj)
    return out


def main() -> None:
    files = sorted(RAW.glob("*.json"))
    if not files:
        print("captures/raw 为空，请先运行 scripts/probe_capture.py 并完成登录。")
        return

    print(f"共 {len(files)} 个抓包文件\n" + "=" * 78)

    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[skip] {f.name}: {exc}")
            continue
        print(f"\n### {f.name}")
        print(f"  URL   : {rec.get('url')}")
        print(f"  METHOD: {rec.get('method')}  STATUS: {rec.get('status')}")
        if rec.get("post_data"):
            print(f"  BODY  : {str(rec['post_data'])[:300]}")
        try:
            payload = json.loads(rec["body"])
        except Exception:
            print(f"  [非 JSON 响应] {str(rec.get('body'))[:200]}")
            continue

        if isinstance(payload, dict):
            print(f"  code  : {payload.get('code')}  msg: {payload.get('message')}")
            data = payload.get("data")
            if isinstance(data, dict) and isinstance(data.get("list"), list) and data["list"]:
                print(f"  total : {data.get('total')}  list.len: {len(data['list'])}")
                print("  --- 列表项字段 ---")
                fields = walk(data["list"][0])
                for k, v in fields.items():
                    mark = "  <<<" if HINT.search(k) else ""
                    print(f"    {k:<44} = {str(v)[:60]}{mark}")
            else:
                print("  --- data 字段 ---")
                for k, v in list(walk(data).items())[:80]:
                    mark = "  <<<" if HINT.search(k) else ""
                    print(f"    {k:<44} = {str(v)[:60]}{mark}")

    # 汇总疑似关键字段
    print("\n" + "=" * 78)
    print("疑似 通道/协议/串口/表号 字段汇总：")
    allfields = {}
    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
            payload = json.loads(rec["body"])
        except Exception:
            continue
        for k, v in walk(payload).items():
            leaf = k.split(".")[-1].replace("[]", "")
            if HINT.search(leaf):
                allfields.setdefault(leaf, str(v)[:40])
    for k, v in sorted(allfields.items()):
        print(f"  {k:<36} = {v}")


if __name__ == "__main__":
    main()
