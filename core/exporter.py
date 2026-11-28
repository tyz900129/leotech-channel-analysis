"""Excel 报表导出（openpyxl）。"""
from __future__ import annotations

import time
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .analysis import (LOAD_NEAR, LOAD_OVER, SEV_CONFLICT, SEV_RISK, AnalysisResult, parse_int)

GREEN = "2E9E6B"
GREEN_LIGHT = "E8F5EE"
GREY_TEXT = "6B7C73"
RED = "FBE3E1"
ORANGE = "FDF0DC"
WHITE = "FFFFFF"

THIN = Side(style="thin", color="D8E6DE")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _header(ws: Worksheet, row: int, titles: list[str], widths: list[int] | None = None) -> None:
    for i, title in enumerate(titles, start=1):
        cell = ws.cell(row=row, column=i, value=title)
        cell.font = Font(name="微软雅黑", size=10, bold=True, color=WHITE)
        cell.fill = PatternFill("solid", fgColor=GREEN)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[row].height = 26
    if widths:
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w


def _body(ws: Worksheet, start_row: int, rows: list[list], center_cols: set[int] | None = None) -> int:
    center_cols = center_cols or set()
    r = start_row
    for data in rows:
        for c, value in enumerate(data, start=1):
            cell = ws.cell(row=r, column=c, value=value)
            cell.font = Font(name="微软雅黑", size=10, color="1F2D26")
            cell.border = BORDER
            cell.alignment = Alignment(
                horizontal="center" if c in center_cols else "left",
                vertical="center",
                wrap_text=c in (len(data),),
            )
        r += 1
    return r


def _title(ws: Worksheet, text: str, span: int) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=span)
    cell = ws.cell(row=1, column=1, value=text)
    cell.font = Font(name="微软雅黑", size=14, bold=True, color="1B4D36")
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[1].height = 32


def export_excel(res: AnalysisResult, path: str | Path, project_name: str = "") -> Path:
    path = Path(path)
    wb = Workbook()

    # ---------------- 概览
    ws = wb.active
    ws.title = "概览"
    _title(ws, f"设备通道分析报告{('｜' + project_name) if project_name else ''}", 4)
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 18
    ws.column_dimensions["C"].width = 22
    ws.column_dimensions["D"].width = 18

    info = [
        ("数据时间", res.saved_at or "-", "设备总数", res.total_devices),
        ("网关数量", len(res.gateways), "通道数量", len(res.channels)),
        ("配电设备", res.power_devices, "给水设备", res.water_devices),
        ("在线设备", res.online_devices, "在线率", f"{res.online_rate}%"),
        ("Modbus 水表", res.modbus_count, "CJT188 水表", res.cjt_count),
        ("水表冲突", res.conflicted_count(), "风险项", res.risky_count()),
        ("单串口上限", res.channel_limit, "串口超限", len(res.overloaded_channels())),
    ]
    r = 3
    for a, b, c, d in info:
        for col, val, bold in ((1, a, False), (2, b, True), (3, c, False), (4, d, True)):
            cell = ws.cell(row=r, column=col, value=val)
            cell.font = Font(name="微软雅黑", size=11, bold=bold, color="1F2D26")
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="left" if col % 2 == 1 else "center", vertical="center")
            if col % 2 == 1:
                cell.fill = PatternFill("solid", fgColor=GREEN_LIGHT)
        ws.row_dimensions[r].height = 24
        r += 1

    r += 1
    notes = [
        "判定口径：",
        "1. 通道取设备详情中的串口名（如 Sb_COM2），已统一大小写与连字符（SB-COM2）。",
        "2. Modbus 水表地址 = 水表号末两位按 16 进制解析，例：表号 …0959 → 0x59 → 89。",
        "3. 冲突判定：同一网关同一串口下，Modbus 从站地址不得重复；CJT188 表地址不得重复。",
        "4. 风险项：表号缺失/非法、表号换算地址与平台登记地址不一致、产品与系统归属不符。",
        "5. 串口负载：同一网关同一串口下设备总数与「单串口上限」比较，达到 80% 提示接近上限，超过即端口设备超限。",
    ]
    for line in notes:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        cell = ws.cell(row=r, column=1, value=line)
        cell.font = Font(name="微软雅黑", size=9, color=GREY_TEXT, bold=line.endswith("："))
        cell.alignment = Alignment(horizontal="left", vertical="center")
        r += 1

    # ---------------- 网关统计
    ws2 = wb.create_sheet("网关统计")
    _title(ws2, "各网关设备数量统计", 8)
    _header(ws2, 3, ["网关名称", "网关ID", "型号", "状态", "设备总数", "配电", "给水", "通道数"],
            [40, 20, 8, 8, 10, 8, 8, 8])
    rows = [[g.name, g.gateway_id, g.gtype, "在线" if g.online else "离线",
             g.total, g.power, g.water, g.channel_count] for g in res.gateways]
    end = _body(ws2, 4, rows, center_cols={3, 4, 5, 6, 7, 8})
    ws2.freeze_panes = "A4"
    ws2.auto_filter.ref = f"A3:H{end - 1}"

    chart = BarChart()
    chart.type = "bar"
    chart.title = "各网关设备数量"
    chart.y_axis.title = "设备数"
    chart.height, chart.width = 9, 18
    data = Reference(ws2, min_col=5, min_row=3, max_row=end - 1)
    cats = Reference(ws2, min_col=1, min_row=4, max_row=end - 1)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.legend = None
    ws2.add_chart(chart, "J3")

    # ---------------- 通道统计
    ws3 = wb.create_sheet("通道统计")
    _title(ws3, "各网关各通道设备数量统计", 7)
    _header(ws3, 3, ["网关名称", "通道（串口）", "设备总数", "配电", "给水", "在线", "离线"],
            [40, 16, 10, 8, 8, 8, 8])
    rows = [[c.gateway_name, c.channel, c.total, c.power, c.water, c.online, c.offline]
            for c in sorted(res.channels, key=lambda x: x.total, reverse=True)]
    end = _body(ws3, 4, rows, center_cols={2, 3, 4, 5, 6, 7})
    ws3.freeze_panes = "A4"
    ws3.auto_filter.ref = f"A3:G{end - 1}"

    # ---------------- 串口负载
    ws3b = wb.create_sheet("串口负载")
    _title(ws3b, f"串口设备负载（上限 {res.channel_limit} 台/串口）", 9)
    _header(ws3b, 3, ["网关名称", "通道（串口）", "设备总数", "上限", "负载率", "状态", "余量/超出",
                      "Modbus", "CJT188"],
            [40, 16, 10, 8, 10, 12, 12, 10, 10])
    port_rows = sorted(res.channels, key=lambda c: c.total, reverse=True)
    rows = [[c.gateway_name, c.channel, c.total, c.limit, f"{c.load_ratio}%", c.load_level,
             (f"+{c.spare}" if c.spare > 0 else str(c.spare)), c.modbus, c.cjt]
            for c in port_rows]
    end = _body(ws3b, 4, rows, center_cols={2, 3, 4, 5, 6, 7, 8, 9})
    for i, c in enumerate(port_rows):
        if c.load_level not in (LOAD_OVER, LOAD_NEAR):
            continue
        fill = RED if c.load_level == LOAD_OVER else ORANGE
        for col in range(1, 10):
            ws3b.cell(row=4 + i, column=col).fill = PatternFill("solid", fgColor=fill)
        ws3b.cell(row=4 + i, column=6).font = Font(
            name="微软雅黑", size=10, bold=c.load_level == LOAD_OVER,
            color="C0392B" if c.load_level == LOAD_OVER else "A9761B")
    ws3b.freeze_panes = "A4"
    ws3b.auto_filter.ref = f"A3:I{end - 1}"

    # ---------------- 水表冲突
    ws4 = wb.create_sheet("水表防冲突")
    _title(ws4, "水表防冲突检测", 7)
    _header(ws4, 3, ["级别", "类型", "网关", "通道", "地址", "涉及设备", "说明"],
            [8, 18, 34, 12, 16, 40, 62])
    rows = [[c.level, c.kind, c.gateway_name, c.channel, c.address, c.devices, c.detail] for c in res.conflicts]
    end = _body(ws4, 4, rows, center_cols={1, 4, 5})
    for i, c in enumerate(res.conflicts):
        rr = 4 + i
        fill = RED if c.level == SEV_CONFLICT else ORANGE if c.level == SEV_RISK else None
        if fill:
            for col in range(1, 8):
                ws4.cell(row=rr, column=col).fill = PatternFill("solid", fgColor=fill)
        ws4.cell(row=rr, column=1).font = Font(
            name="微软雅黑", size=10, bold=c.level == SEV_CONFLICT,
            color="C0392B" if c.level == SEV_CONFLICT else "A9761B" if c.level == SEV_RISK else GREY_TEXT)
        ws4.row_dimensions[rr].height = 34
    ws4.freeze_panes = "A4"
    if not res.conflicts:
        ws4.cell(row=4, column=1, value="未发现水表地址冲突").font = Font(name="微软雅黑", size=10, color=GREEN)

    # ---------------- 水表校验明细
    ws5 = wb.create_sheet("水表校验明细")
    _title(ws5, "水表地址校验明细（Modbus 按表号末两位十六进制换算）", 10)
    _header(ws5, 3, ["设备名称", "网关", "通道", "协议", "水表号", "末两位", "换算地址", "登记地址", "一致性", "通信状态"],
            [36, 32, 12, 10, 16, 8, 10, 10, 10, 10])
    rows = []
    for d in sorted([x for x in res.devices if x.is_water], key=lambda x: (x.gateway_name, x.channel, x.name)):
        last2 = d.number[-2:] if len(d.number) >= 2 else d.number
        calc = d.modbus_addr
        reg = parse_int(d.comm_address)
        if d.protocol == "Modbus":
            ok = "✓" if (calc is not None and calc == reg) else "✗"
            calc_txt = calc if calc is not None else "-"
            reg_txt = reg if reg is not None else "-"
        else:
            ok = "—"
            calc_txt, reg_txt = "-", d.comm_address
        rows.append([d.name, d.gateway_name, d.channel, d.protocol or "-", d.number or "（空）",
                     last2 or "-", calc_txt, reg_txt, ok, "在线" if d.online else "离线"])
    end = _body(ws5, 4, rows, center_cols={3, 4, 7, 8, 9, 10})
    for i, row in enumerate(rows):
        if row[8] == "✗":
            for col in range(1, 11):
                ws5.cell(row=4 + i, column=col).fill = PatternFill("solid", fgColor=RED)
    ws5.freeze_panes = "A4"
    ws5.auto_filter.ref = f"A3:J{end - 1}"

    # ---------------- 设备明细
    ws6 = wb.create_sheet("设备明细")
    _title(ws6, "设备明细", 9)
    _header(ws6, 3, ["设备名称", "设备ID", "网关名称", "网关ID", "通道", "系统", "产品型号", "通信地址", "状态"],
            [36, 20, 34, 20, 12, 12, 26, 16, 10])
    rows = [[d.name, d.device_id, d.gateway_name, d.gateway_id, d.channel, d.system_name,
             d.product, d.comm_address, "在线" if d.online else "离线"] for d in res.devices]
    end = _body(ws6, 4, rows, center_cols={2, 4, 5, 6, 8, 9})
    ws6.freeze_panes = "A4"
    ws6.auto_filter.ref = f"A3:I{end - 1}"

    wb.save(path)
    return path
