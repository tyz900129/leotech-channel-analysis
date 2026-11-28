"""水表接入校验：在某个串口上加一只新水表之前，先判断会不会撞地址。

用法（由界面调用）：
    chk = check_access(result, target_device, protocol, number)

规则来源（已用现场 184 只水表验证）：
  · Modbus 水表：从站地址 = 表号末两位按 16 进制解析，有效范围 1–247。
  · CJT188 水表：表地址 = 表号末 8 位，左补 0 至 10 位（如 22090355861 → 0090355861）。
    唯一性本质是「末 8 位」，因此比对按末 8 位，能兼容漏打前导 0 的录入错误。
  · 同一网关、同一串口（COM 口）下，同协议的地址必须唯一。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .analysis import DeviceRow, AnalysisResult, parse_int

# 检查项级别
OK = "ok"
INFO = "info"
WARN = "warn"
BLOCK = "block"

# 结论
VERDICT_OK = "可以接入"
VERDICT_WARN = "谨慎接入"
VERDICT_BLOCK = "不能接入"

MODBUS_MIN_ADDR = 1
MODBUS_MAX_ADDR = 247

CJT_KEY_LEN = 8


@dataclass
class MeterCandidate:
    """待接入的水表。"""

    protocol: str
    number: str
    address_text: str = ""      # 展示用地址
    key: str = ""               # 比对键（Modbus: 十进制地址字符串；CJT188: 末 8 位）
    error: str = ""             # 换算失败原因

    @property
    def ok(self) -> bool:
        return not self.error


def parse_candidate(protocol: str, number: str) -> MeterCandidate:
    """按协议把水表号换算成通信地址。"""
    number = (number or "").strip()
    cand = MeterCandidate(protocol=protocol, number=number)

    if not number:
        cand.error = "水表号为空，无法换算通信地址。"
        return cand

    if protocol == "Modbus":
        last2 = number[-2:]
        if not re.fullmatch(r"[0-9A-Fa-f]{2}", last2):
            cand.error = (
                f"水表号末两位为「{last2}」，不是两位十六进制字符，无法换算 Modbus 从站地址。"
                "请核对水表号是否抄录完整。"
            )
            return cand
        addr = int(last2, 16)
        cand.key = str(addr)
        cand.address_text = str(addr)
        if not (MODBUS_MIN_ADDR <= addr <= MODBUS_MAX_ADDR):
            cand.error = (
                f"末两位「{last2}」换算得 {addr}，超出 Modbus 有效从站地址范围 "
                f"{MODBUS_MIN_ADDR}–{MODBUS_MAX_ADDR}（0 为广播，248–255 保留）。"
            )
        return cand

    if protocol == "CJT188":
        if not number.isdigit():
            cand.error = "CJT188 水表号应为纯数字，请核对是否抄录了字母或符号。"
            return cand
        if len(number) < CJT_KEY_LEN:
            cand.error = f"CJT188 水表号长度不足 {CJT_KEY_LEN} 位（当前 {len(number)} 位），无法取表地址。"
            return cand
        key = number[-CJT_KEY_LEN:]
        cand.key = key
        cand.address_text = key.rjust(10, "0")
        return cand

    cand.error = f"未知的协议类型「{protocol}」。"
    return cand


@dataclass
class CheckItem:
    level: str
    title: str
    detail: str


@dataclass
class AccessCheck:
    verdict: str = ""
    summary: str = ""
    target: DeviceRow | None = None
    gateway_name: str = ""
    gateway_id: str = ""
    channel: str = ""
    candidate: MeterCandidate | None = None
    items: list[CheckItem] = field(default_factory=list)
    conflicts: list[DeviceRow] = field(default_factory=list)
    suggestions: list[int] = field(default_factory=list)
    channel_total: int = 0
    channel_water: int = 0
    channel_power: int = 0
    channel_modbus: int = 0
    channel_cjt: int = 0
    limit: int = 32
    warn_ratio: float = 0.8

    @property
    def blocked(self) -> bool:
        return any(i.level == BLOCK for i in self.items)

    @property
    def warned(self) -> bool:
        return any(i.level == WARN for i in self.items)


def _existing_keys(d: DeviceRow) -> set[str]:
    """已有水表占用的地址键（同时收 commAddress 与换算值，登记错也能抓到）。"""
    keys: set[str] = set()
    if d.protocol == "Modbus":
        real = parse_int(d.comm_address)
        if real is not None:
            keys.add(str(real))
        if d.modbus_addr is not None:
            keys.add(str(d.modbus_addr))
    elif d.protocol == "CJT188":
        addr = (d.comm_address or "").strip()
        if len(addr) >= CJT_KEY_LEN:
            keys.add(addr[-CJT_KEY_LEN:])
        if len(d.number) >= CJT_KEY_LEN and d.number[-CJT_KEY_LEN:].isdigit():
            keys.add(d.number[-CJT_KEY_LEN:])
    return keys


def check_access(res: AnalysisResult, target: DeviceRow,
                 protocol: str, number: str) -> AccessCheck:
    """判断把一只新水表接到 target 所在串口下是否可行。"""
    chk = AccessCheck(
        target=target,
        gateway_name=target.gateway_name or target.gateway_id,
        gateway_id=target.gateway_id,
        channel=target.channel,
    )
    cand = parse_candidate(protocol, number)
    chk.candidate = cand

    # 目标串口下的全部设备
    same = [d for d in res.devices
            if d.gateway_id == target.gateway_id and d.channel == target.channel]
    chk.channel_total = len(same)
    chk.channel_water = sum(1 for d in same if d.is_water)
    chk.channel_power = chk.channel_total - chk.channel_water
    chk.channel_modbus = sum(1 for d in same if d.protocol == "Modbus")
    chk.channel_cjt = sum(1 for d in same if d.protocol == "CJT188")

    # ① 目标串口
    chk.items.append(CheckItem(
        OK, "已定位目标串口",
        f"{chk.gateway_name} · {chk.channel}　该串口现有 {chk.channel_total} 台设备"
        f"（给水 {chk.channel_water} / 配电 {chk.channel_power}）。"
        f"目标设备：{target.name}",
    ))

    # ② 地址换算
    if cand.error:
        chk.items.append(CheckItem(BLOCK, f"{protocol} 地址换算失败", cand.error))
        chk.verdict = VERDICT_BLOCK
        chk.summary = "水表号无法换算成有效通信地址，接入前请先核对表号。"
        return chk

    if protocol == "Modbus":
        last2 = cand.number[-2:]
        chk.items.append(CheckItem(
            OK, "地址换算",
            f"水表号 {cand.number} 末两位「{last2}」→ 0x{last2} = {cand.address_text}，"
            f"即 Modbus 从站地址 {cand.address_text}。",
        ))
        chk.items.append(CheckItem(
            OK, "地址范围",
            f"{cand.address_text} 在 Modbus 有效范围 {MODBUS_MIN_ADDR}–{MODBUS_MAX_ADDR} 之内。",
        ))
    else:
        chk.items.append(CheckItem(
            OK, "地址换算",
            f"水表号 {cand.number} 取末 {CJT_KEY_LEN} 位「{cand.key}」，"
            f"补足为 10 位表地址 {cand.address_text}。",
        ))

    # ③ 同串口同协议地址占用（含目标设备本身：它已占的地址同样不能再给新表用）
    same_proto = [d for d in same if d.protocol == protocol]
    occupied: dict[str, list[DeviceRow]] = {}
    for d in same_proto:
        if cand.key in _existing_keys(d):
            occupied.setdefault(cand.key, []).append(d)
    if occupied:
        hit = occupied[cand.key]
        chk.conflicts = hit
        chk.items.append(CheckItem(
            BLOCK, "地址已被占用",
            f"该串口下地址 {cand.address_text} 已被 {len(hit)} 只 {protocol} 水表占用："
            + "、".join(d.name for d in hit)
            + "。同一串口地址重复会导致抄表串号、读数互相覆盖。",
        ))
    else:
        n_same = len(same_proto)
        if n_same:
            detail = (f"该串口下 {n_same} 只 {protocol} 水表中，"
                      f"没有表占用地址 {cand.address_text}。")
        else:
            detail = f"该串口下暂无 {protocol} 水表，地址 {cand.address_text} 可用。"
        chk.items.append(CheckItem(OK, "地址空闲", detail))

    # ④ 表号是否已在系统中存在（可能重复建档）
    dup = [d for d in res.devices if d.number and d.number == cand.number]
    if dup:
        chk.items.append(CheckItem(
            BLOCK, "表号已存在",
            f"水表号 {cand.number} 已在系统中存在："
            + "、".join(f"{d.name}（{d.gateway_name} {d.channel}）" for d in dup[:4])
            + "。同一块表重复建档会重复计量，请先确认是换表还是新增。",
        ))
    else:
        chk.items.append(CheckItem(OK, "表号未重复", f"全库未发现水表号 {cand.number}。"))

    # ⑤ 同串口混挂协议
    other = "CJT188" if protocol == "Modbus" else "Modbus"
    other_n = chk.channel_cjt if protocol == "Modbus" else chk.channel_modbus
    if other_n:
        chk.items.append(CheckItem(
            INFO, "同串口混挂协议",
            f"该串口还有 {other_n} 只 {other} 水表。两种协议地址空间独立、不会冲突，"
            f"但同一 COM 口混挂不同协议时，现场排障与采集节拍会变复杂。",
        ))

    # ⑥ 目标是配电串口
    if target.system != 2:
        chk.items.append(CheckItem(
            WARN, "目标为配电串口",
            f"目标设备「{target.name}」属于「{target.system_name or '配电系统'}」，"
            f"该串口现有 {chk.channel_power} 台配电设备。"
            "若要把水表接到这条 RS485 总线上，需现场确认新表地址在整条总线上唯一"
            "（平台未提供电表的 Modbus 从站地址，本工具无法自动校验电表占用的地址）。",
        ))

    # ⑦ 串口负载：接入后是否会超过单串口设备上限
    chk.limit = res.channel_limit
    chk.warn_ratio = res.warn_ratio
    after = chk.channel_total + 1
    if after > chk.limit:
        chk.items.append(CheckItem(
            WARN, "端口设备超限",
            f"该串口现有 {chk.channel_total} 台设备，接入新表后为 {after} 台，"
            f"超过单串口上限 {chk.limit} 台 {after - chk.limit} 台。"
            "设备越多单轮轮询越慢，容易出现采集超时、掉线，建议改接到空闲串口或增设网关。",
        ))
    elif after >= chk.limit * chk.warn_ratio:
        chk.items.append(CheckItem(
            INFO, "接近端口上限",
            f"接入后该串口为 {after} 台，达到上限 {chk.limit} 台的 "
            f"{after / chk.limit * 100:.0f}%，仅剩 {chk.limit - after} 个余量。"
            "后续再加设备建议先规划串口分配。",
        ))
    else:
        chk.items.append(CheckItem(
            OK, "端口负载",
            f"该串口现有 {chk.channel_total} 台（水表 {chk.channel_water} 只，"
            f"Modbus {chk.channel_modbus} / CJT188 {chk.channel_cjt}），接入后 {after} 台，"
            f"上限 {chk.limit} 台，余量 {chk.limit - after} 台。",
        ))

    # ⑧ 冲突时给出可用地址建议
    if occupied and protocol == "Modbus":
        used: set[int] = set()
        for d in same:
            if d.protocol == "Modbus":
                for k in _existing_keys(d):
                    v = parse_int(k)
                    if v is not None:
                        used.add(v)
        start = int(cand.address_text)
        rid = list(range(start + 1, MODBUS_MAX_ADDR + 1)) + list(range(MODBUS_MIN_ADDR, start))
        chk.suggestions = [a for a in rid if a not in used][:8]

    # 结论
    if chk.blocked:
        chk.verdict = VERDICT_BLOCK
        kinds = [i.title for i in chk.items if i.level == BLOCK]
        chk.summary = f"存在 {len(kinds)} 项阻断问题（{'、'.join(kinds)}），不建议直接接入。"
    elif chk.warned:
        chk.verdict = VERDICT_WARN
        chk.summary = "地址不冲突，可以接入，但有 " + str(
            sum(1 for i in chk.items if i.level == WARN)) + " 项需现场确认。"
    else:
        chk.verdict = VERDICT_OK
        chk.summary = "地址空闲、表号未重复，可以接入该串口。"
    return chk
