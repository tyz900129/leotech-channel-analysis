"""数据分析：网关/通道设备数量统计 + 水表防冲突检测。

水表地址规则（已用现场数据验证）：
  · Modbus 水表：commAddress 即 Modbus 从站地址（十进制文本）；
    该地址由「水表号末两位」按 16 进制解析得到，例如表号 ...0959 末两位 "59" → 0x59 → 89。
  · CJT188 水表：commAddress 为 10 位表地址（BCD），地址本身唯一。
  · 冲突判定：同一网关、同一串口（COM 口）下，Modbus 从站地址不得重复。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .api import Snapshot

SEV_CONFLICT = "冲突"
SEV_RISK = "风险"
SEV_INFO = "提示"

WATER_SYSTEM = 2

# 单串口负载判定
LOAD_NORMAL = "正常"
LOAD_NEAR = "接近上限"
LOAD_OVER = "超限"

# RS485 单段标准节点数（1 单位负载收发器为 32 个）
DEFAULT_CHANNEL_LIMIT = 32
DEFAULT_WARN_RATIO = 0.8


def norm_channel(name: str | None) -> str:
    """通道名归一化：大小写、连字符/下划线不统一是现场常见问题。"""
    if not name:
        return "(未配置)"
    txt = str(name).strip().upper().replace("_", "-")
    txt = re.sub(r"-{2,}", "-", txt)
    return txt or "(未配置)"


def protocol_of(product_name: str | None) -> str:
    txt = (product_name or "").lower()
    if "modbus" in txt:
        return "Modbus"
    if "cjt" in txt:
        return "CJT188"
    return ""


def meter_addr_from_number(number) -> int | None:
    """水表号末两位按 16 进制解析为 Modbus 从站地址。"""
    if number is None:
        return None
    txt = str(number).strip()
    if not txt:
        return None
    last2 = txt[-2:]
    if not re.fullmatch(r"[0-9A-Fa-f]{2}", last2):
        return None
    return int(last2, 16)


def parse_int(value) -> int | None:
    txt = str(value if value is not None else "").strip()
    if not txt:
        return None
    try:
        return int(txt, 10)
    except ValueError:
        try:
            return int(txt, 16)
        except ValueError:
            return None


@dataclass
class DeviceRow:
    device_id: str = ""
    name: str = ""
    gateway_id: str = ""
    gateway_name: str = ""
    channel_raw: str = ""
    channel: str = ""
    system: int = 0
    system_name: str = ""
    product: str = ""
    protocol: str = ""
    comm_address: str = ""
    number: str = ""
    modbus_addr: int | None = None
    online: bool = False
    comm_status: int = 0
    location: str = ""
    virtual: bool = False

    @property
    def is_water(self) -> bool:
        return self.system == WATER_SYSTEM

    @property
    def addr_text(self) -> str:
        if self.protocol == "Modbus":
            return str(self.modbus_addr) if self.modbus_addr is not None else (self.comm_address or "-")
        return self.comm_address or "-"


@dataclass
class ChannelStat:
    gateway_id: str
    gateway_name: str
    channel: str
    total: int = 0
    power: int = 0
    water: int = 0
    online: int = 0
    modbus: int = 0
    cjt: int = 0
    devices: list[DeviceRow] = field(default_factory=list)
    limit: int = DEFAULT_CHANNEL_LIMIT
    warn_ratio: float = 0.8

    @property
    def offline(self) -> int:
        return self.total - self.online

    @property
    def online_rate(self) -> float:
        return round(self.online / self.total * 100, 1) if self.total else 0.0

    @property
    def load_ratio(self) -> int:
        """负载率（%），超过上限时会大于 100。"""
        return round(self.total / self.limit * 100) if self.limit else 0

    @property
    def load_level(self) -> str:
        if self.total > self.limit:
            return LOAD_OVER
        if self.limit and self.total >= self.limit * self.warn_ratio:
            return LOAD_NEAR
        return LOAD_NORMAL

    @property
    def spare(self) -> int:
        """还能再挂几台（超限时为负数）。"""
        return self.limit - self.total


@dataclass
class GatewayStat:
    gateway_id: str
    name: str
    gtype: str = ""
    online: bool = False
    total: int = 0
    power: int = 0
    water: int = 0
    channel_count: int = 0
    online_devices: int = 0

    @property
    def online_rate(self) -> float:
        return round(self.online_devices / self.total * 100, 1) if self.total else 0.0


@dataclass
class ConflictRow:
    level: str
    kind: str
    gateway_name: str
    channel: str
    address: str
    devices: str
    detail: str


@dataclass
class AnalysisResult:
    devices: list[DeviceRow] = field(default_factory=list)
    channels: list[ChannelStat] = field(default_factory=list)
    gateways: list[GatewayStat] = field(default_factory=list)
    conflicts: list[ConflictRow] = field(default_factory=list)
    saved_at: str = ""
    channel_limit: int = DEFAULT_CHANNEL_LIMIT
    warn_ratio: float = DEFAULT_WARN_RATIO

    # ---- 汇总指标
    @property
    def total_devices(self) -> int:
        return len(self.devices)

    @property
    def water_devices(self) -> int:
        return sum(1 for d in self.devices if d.is_water)

    @property
    def power_devices(self) -> int:
        return self.total_devices - self.water_devices

    @property
    def online_devices(self) -> int:
        return sum(1 for d in self.devices if d.online)

    @property
    def online_rate(self) -> float:
        return round(self.online_devices / self.total_devices * 100, 1) if self.devices else 0.0

    @property
    def modbus_count(self) -> int:
        return sum(1 for d in self.devices if d.protocol == "Modbus")

    @property
    def cjt_count(self) -> int:
        return sum(1 for d in self.devices if d.protocol == "CJT188")

    def conflicted_count(self) -> int:
        return sum(1 for c in self.conflicts if c.level == SEV_CONFLICT)

    def risky_count(self) -> int:
        return sum(1 for c in self.conflicts if c.level == SEV_RISK)

    def top_channels(self, n: int = 10) -> list[ChannelStat]:
        return sorted(self.channels, key=lambda c: c.total, reverse=True)[:n]

    # ---- 串口负载
    def set_channel_limit(self, limit: int, warn_ratio: float | None = None) -> None:
        """改上限后原地刷新，无需重新同步数据。"""
        self.channel_limit = max(1, int(limit))
        if warn_ratio is not None:
            self.warn_ratio = warn_ratio
        for ch in self.channels:
            ch.limit = self.channel_limit
            ch.warn_ratio = self.warn_ratio

    def overloaded_channels(self) -> list[ChannelStat]:
        return [c for c in self.channels if c.total > self.channel_limit]

    def near_limit_channels(self) -> list[ChannelStat]:
        return [c for c in self.channels
                if c.total <= self.channel_limit and c.total >= self.channel_limit * self.warn_ratio]

    def max_channel(self) -> ChannelStat | None:
        return max(self.channels, key=lambda c: c.total) if self.channels else None

    def port_alerts(self) -> list[ConflictRow]:
        """串口超限提示（用于概览待办与报表）。"""
        rows = []
        for ch in sorted(self.overloaded_channels(), key=lambda c: c.total, reverse=True):
            rows.append(ConflictRow(
                level=SEV_RISK,
                kind="端口设备超限",
                gateway_name=ch.gateway_name,
                channel=ch.channel,
                address=f"{ch.total}/{ch.limit}",
                devices=f"{ch.total} 台（配电 {ch.power} / 给水 {ch.water}）",
                detail=f"该串口挂了 {ch.total} 台设备，超过设定上限 {ch.limit} 台，"
                       f"超出 {ch.total - ch.limit} 台。设备过多会拉长单轮轮询时间、"
                       f"增加通讯失败率，建议拆到空闲串口或加网关。",
            ))
        return rows


def _build_device(dev: dict, detail: dict) -> DeviceRow:
    merged = {**dev, **(detail or {})}
    product = merged.get("productName") or ""
    protocol = protocol_of(product)
    number = merged.get("number")
    # 系统归属以「设备列表」为准，详情偶有分组不一致
    system = int(dev.get("deviceSystem") or (detail or {}).get("deviceSystem") or 0)
    system_name = dev.get("deviceSystemName") or (detail or {}).get("deviceSystemName") or ""
    row = DeviceRow(
        device_id=str(merged.get("id") or dev.get("id") or ""),
        name=merged.get("name") or "",
        gateway_id=str(merged.get("gatewayId") or ""),
        gateway_name=merged.get("gatewayName") or "",
        channel_raw=merged.get("channelName") or "",
        channel=norm_channel(merged.get("channelName")),
        system=system,
        system_name=system_name,
        product=product,
        protocol=protocol,
        comm_address=str(merged.get("commAddress") or "").strip(),
        number=str(number).strip() if number is not None else "",
        online=int(merged.get("commStatus") or 0) == 1,
        comm_status=int(merged.get("commStatus") or 0),
        location=merged.get("monitoringLocationPath") or "",
        virtual=int(merged.get("virtualDevice") or 0) == 1,
    )
    if protocol == "Modbus":
        row.modbus_addr = meter_addr_from_number(number)
    return row


def analyze(snap: Snapshot, channel_limit: int = DEFAULT_CHANNEL_LIMIT,
            warn_ratio: float = DEFAULT_WARN_RATIO) -> AnalysisResult:
    res = AnalysisResult(saved_at=snap.saved_at, channel_limit=channel_limit,
                         warn_ratio=warn_ratio)
    gw_meta = {str(g.get("id")): g for g in snap.gateway_list}

    # ---------- 设备行 ----------
    for dev in snap.devices:
        did = str(dev.get("id") or "")
        row = _build_device(dev, snap.details.get(did) or {})
        if not row.gateway_name and row.gateway_id in gw_meta:
            row.gateway_name = gw_meta[row.gateway_id].get("name") or ""
        res.devices.append(row)

    # ---------- 通道统计 ----------
    ch_map: dict[tuple[str, str], ChannelStat] = {}
    for d in res.devices:
        key = (d.gateway_id, d.channel)
        stat = ch_map.get(key)
        if stat is None:
            stat = ChannelStat(gateway_id=d.gateway_id,
                               gateway_name=d.gateway_name or d.gateway_id,
                               channel=d.channel,
                               limit=channel_limit,
                               warn_ratio=warn_ratio)
            ch_map[key] = stat
        stat.total += 1
        stat.devices.append(d)
        if d.online:
            stat.online += 1
        if d.is_water:
            stat.water += 1
        else:
            stat.power += 1
        if d.protocol == "Modbus":
            stat.modbus += 1
        elif d.protocol == "CJT188":
            stat.cjt += 1
    res.channels = sorted(ch_map.values(), key=lambda c: (c.gateway_name, c.channel))

    # ---------- 网关统计 ----------
    gw_map: dict[str, GatewayStat] = {}
    for d in res.devices:
        stat = gw_map.get(d.gateway_id)
        if stat is None:
            meta = gw_meta.get(d.gateway_id, {})
            stat = GatewayStat(gateway_id=d.gateway_id,
                               name=d.gateway_name or meta.get("name") or d.gateway_id,
                               gtype=meta.get("type") or "",
                               online=int(meta.get("commStatus") or 0) == 1)
            gw_map[d.gateway_id] = stat
        stat.total += 1
        if d.online:
            stat.online_devices += 1
        if d.is_water:
            stat.water += 1
        else:
            stat.power += 1
    for gid, stat in gw_map.items():
        stat.channel_count = len({k[1] for k in ch_map if k[0] == gid})
    res.gateways = sorted(gw_map.values(), key=lambda g: g.total, reverse=True)

    res.conflicts = detect_water_conflicts(res.devices)
    return res


def detect_water_conflicts(devices: list[DeviceRow]) -> list[ConflictRow]:
    """水表防冲突检测。"""
    rows: list[ConflictRow] = []
    water = [d for d in devices if d.is_water]

    # 按 网关+串口 分组
    groups: dict[tuple[str, str], list[DeviceRow]] = defaultdict(list)
    for d in water:
        groups[(d.gateway_id, d.channel)].append(d)

    for (gid, channel), items in groups.items():
        gw_name = items[0].gateway_name or gid
        modbus = [d for d in items if d.protocol == "Modbus"]
        cjt = [d for d in items if d.protocol == "CJT188"]

        # ① Modbus 从站地址重复（按 commAddress）
        by_addr: dict[int, list[DeviceRow]] = defaultdict(list)
        for d in modbus:
            addr = parse_int(d.comm_address)
            if addr is not None:
                by_addr[addr].append(d)
        for addr, group in sorted(by_addr.items()):
            if len(group) > 1:
                rows.append(ConflictRow(
                    level=SEV_CONFLICT,
                    kind="Modbus 地址重复",
                    gateway_name=gw_name,
                    channel=channel,
                    address=str(addr),
                    devices=" / ".join(d.name for d in group),
                    detail=f"同一串口下 {len(group)} 只 Modbus 水表使用同一从站地址 {addr}，会出现抄表串号、读数互相覆盖。",
                ))

        # ② 按水表号末两位换算出的地址重复（即使 commAddress 配得不一样也是同一地址）
        by_calc: dict[int, list[DeviceRow]] = defaultdict(list)
        for d in modbus:
            if d.modbus_addr is not None:
                by_calc[d.modbus_addr].append(d)
        for addr, group in sorted(by_calc.items()):
            if len(group) < 2:
                continue
            addr_values = {parse_int(d.comm_address) for d in group}
            if len(addr_values) == 1:
                continue  # 已在 ① 报过
            rows.append(ConflictRow(
                level=SEV_CONFLICT,
                kind="表号换算地址重复",
                gateway_name=gw_name,
                channel=channel,
                address=str(addr),
                devices=" / ".join(f"{d.name}({d.number[-2:]})" for d in group),
                detail=f"表号末两位换算后同为 {addr}，但 commAddress 分别配置为 "
                       f"{'、'.join(str(v) for v in sorted(x for x in addr_values if x is not None))}，实际仍指向同一从站地址。",
            ))

        # ③ 表号末两位与 commAddress 不一致
        for d in modbus:
            real = parse_int(d.comm_address)
            if d.modbus_addr is not None and real is not None and d.modbus_addr != real:
                rows.append(ConflictRow(
                    level=SEV_RISK,
                    kind="地址换算不一致",
                    gateway_name=gw_name,
                    channel=channel,
                    address=f"{real} / 应为 {d.modbus_addr}",
                    devices=d.name,
                    detail=f"表号 {d.number} 末两位 {str(d.number)[-2:]} → 0x{str(d.number)[-2:]} = {d.modbus_addr}，"
                           f"但平台登记地址为 {real}，可能抄错表或录错号。",
                ))

        # ④ 表号缺失或非法，无法校验地址
        for d in modbus:
            if d.modbus_addr is None:
                rows.append(ConflictRow(
                    level=SEV_RISK,
                    kind="表号缺失",
                    gateway_name=gw_name,
                    channel=channel,
                    address=d.comm_address or "-",
                    devices=d.name,
                    detail=f"水表号为空或非数字（当前：{d.number or '空'}），无法按末两位校验 Modbus 地址冲突。",
                ))

        # ⑤ CJT188 表地址重复
        by_cjt: dict[str, list[DeviceRow]] = defaultdict(list)
        for d in cjt:
            if d.comm_address:
                by_cjt[d.comm_address].append(d)
        for addr, group in sorted(by_cjt.items()):
            if len(group) > 1:
                rows.append(ConflictRow(
                    level=SEV_CONFLICT,
                    kind="CJT188 地址重复",
                    gateway_name=gw_name,
                    channel=channel,
                    address=addr,
                    devices=" / ".join(d.name for d in group),
                    detail=f"同一串口下 {len(group)} 只 CJT188 水表表地址相同。",
                ))

        # ⑥ 同串口混挂两种协议
        if modbus and cjt:
            rows.append(ConflictRow(
                level=SEV_INFO,
                kind="同口混挂协议",
                gateway_name=gw_name,
                channel=channel,
                address="-",
                devices=f"Modbus {len(modbus)} 只 / CJT188 {len(cjt)} 只",
                detail="同一 COM 口同时挂了 Modbus 与 CJT188 水表，地址空间独立不会冲突，但排障时需区分协议。",
            ))

    # ⑦ 产品是水表，但系统归属不是「给水系统」
    for d in devices:
        if d.protocol in ("Modbus", "CJT188") and not d.is_water:
            rows.append(ConflictRow(
                level=SEV_RISK,
                kind="产品与系统不符",
                gateway_name=d.gateway_name or d.gateway_id,
                channel=d.channel,
                address=d.addr_text,
                devices=d.name,
                detail=f"该设备产品为「{d.product}」，却归在「{d.system_name or '未知系统'}」，"
                       f"会导致水表统计与冲突检测漏检。",
            ))

    # ⑧ 通道（串口）未识别，无法参与按串口的地址冲突判定
    for d in devices:
        if d.channel == "(未配置)":
            rows.append(ConflictRow(
                level=SEV_RISK,
                kind="通道未识别",
                gateway_name=d.gateway_name or d.gateway_id,
                channel="(未配置)",
                address=d.addr_text,
                devices=d.name,
                detail="设备详情未返回串口名（详情读取失败或通道未绑定），无法按串口校验地址唯一性，"
                       "统计时会被归入「(未配置)」通道。",
            ))

    order = {SEV_CONFLICT: 0, SEV_RISK: 1, SEV_INFO: 2}
    return sorted(rows, key=lambda r: (order.get(r.level, 9), r.gateway_name, r.channel))


def channel_protocol_summary(devices: list[DeviceRow]) -> Counter:
    return Counter((d.channel, d.protocol or "-") for d in devices if d.is_water)
