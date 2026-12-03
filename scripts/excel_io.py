"""Excel 读写：Excel 是本流水线的唯一数据底座。

结构上对齐网信办公告附件《生成式人工智能服务已备案和已登记信息》：
按「已备案信息 / 手机端侧备案信息 / 拟人化互动备案信息 /
已登记信息 / 备案变更信息」分成 5 个工作表，表头列名与官方一致。
每个类型表末尾追加「批次 / 来源公告 / 复核状态 / 复核说明」四列，
用于流水线追溯；filings.json 始终从这 5 张表回读，保证同源。

另附「类型统计 / 复核记录 / 批次清单 / 校验报告」四张辅助表。
"""
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from common import (
    AUX_SHEETS, META_COLUMNS, SHEET_DEFS, TYPE_LABELS,
    TYPE_TO_SHEET, normalize_date,
)

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
META_FILL = PatternFill("solid", fgColor="6B7A8F")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
TITLE_FONT = Font(color="1F4E79", bold=True, size=13)
TITLE_FILL = PatternFill("solid", fgColor="E8F1FA")
ALT_FILL = PatternFill("solid", fgColor="F5F8FC")
SECTION_FILL = PatternFill("solid", fgColor="FAEED8")


def _to_display_date(value):
    """内部 ISO(2026-09-08) → 官方写法(2026/9/8)。"""
    s = str(value or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if m:
        return f"{m.group(1)}/{int(m.group(2))}/{int(m.group(3))}"
    return s


def _from_display_date(value):
    s = str(value or "").strip()
    if "/" in s:
        return normalize_date(s) or s
    return s


def _seq_num(value):
    m = re.match(r"^\d+", str(value or ""))
    return int(m.group()) if m else 0


def _style_header(ws, headers, widths, row=1, meta_from=None):
    for i, (name, width) in enumerate(zip(headers, widths), start=1):
        cell = ws.cell(row=row, column=i, value=name)
        cell.fill = META_FILL if (meta_from is not None and i >= meta_from) else HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.row_dimensions[row].height = 24


def _write_aux(wb, title, headers, rows, widths):
    """辅助表：第 1 行即表头。"""
    ws = wb.create_sheet(title)
    _style_header(ws, headers, widths)
    for r_idx, row in enumerate(rows, start=2):
        for c_idx, value in enumerate(row, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.alignment = Alignment(vertical="top")
            if r_idx % 2 == 0:
                cell.fill = ALT_FILL
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"
    return ws


def _write_type_sheet(wb, definition, records, date_range):
    cols = definition["columns"] + META_COLUMNS
    headers = [h for _, h, _ in cols]
    widths = [w for _, _, w in cols]
    meta_from = len(definition["columns"]) + 1

    rows = [r for r in records if r.get("type") == definition["type"]]
    rows.sort(key=lambda r: (r.get("batch", ""), _seq_num(r.get("seq", "")),
                             r.get("filing_date", "")))

    ws = wb.create_sheet(definition["sheet"])
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(cols))
    title = f"{definition['title']}（{date_range}，共 {len(rows)} 条）"
    cell = ws.cell(row=1, column=1, value=title)
    cell.font = TITLE_FONT
    cell.fill = TITLE_FILL
    cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    _style_header(ws, headers, widths, row=2, meta_from=meta_from)
    for r_idx, rec in enumerate(rows, start=3):
        for c_idx, (field, _, _) in enumerate(cols, start=1):
            value = rec.get(field, "")
            if field in ("filing_date", "change_date"):
                value = _to_display_date(value)
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.alignment = Alignment(vertical="center")
            if r_idx % 2 == 1:
                cell.fill = ALT_FILL
        status = str(rec.get("review_status", "") or "")
        if status and status not in ("自动解析", "已复核"):
            for c_idx in range(1, len(cols) + 1):
                ws.cell(row=r_idx, column=c_idx).fill = SECTION_FILL
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:{get_column_letter(len(cols))}2"
    return len(rows)


def write_workbook(path, records, fixes=None, manifest=None, report=None):
    """生成 Excel：5 张官方结构类型表 + 4 张辅助表。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    batches = sorted({r.get("batch", "") for r in records if r.get("batch")})
    date_range = f"全量 {batches[0]} 至 {batches[-1]}" if batches else "全量"

    type_counts = {}
    for d in SHEET_DEFS:
        type_counts[d["type"]] = _write_type_sheet(wb, d, records, date_range)

    # 类型统计
    total = len(records) or 1
    stat_rows = []
    for d in SHEET_DEFS:
        n = type_counts[d["type"]]
        stat_rows.append([
            d["sheet"], TYPE_LABELS.get(d["type"], d["type"]), n,
            f"{n / total:.1%}", f"列数 {len(d['columns'])}，与官方公告同名工作表一致",
        ])
    stat_rows.append(["合计", "全部类型", len(records), "100.0%", "5 张类型表记录数之和"])
    _write_aux(wb, "类型统计",
               ["工作表", "类型", "记录数", "占比", "说明"],
               stat_rows, [24, 16, 12, 10, 52])

    # 复核记录
    fix_rows = [[
        f.get("batch", ""), f.get("seq", ""), f.get("model", ""),
        f.get("field", ""), f.get("before", ""), f.get("after", ""),
        f.get("note", ""), f.get("source", ""),
    ] for f in (fixes or [])]
    _write_aux(wb, "复核记录",
               ["批次", "序号", "模型/应用名称", "字段", "原值", "修正值", "依据", "来源公告"],
               fix_rows, [12, 8, 34, 14, 40, 40, 46, 60])

    # 批次清单
    batch_rows = [[
        key, m.get("title", ""), m.get("filename", ""), m.get("size", ""),
        (m.get("sha256") or "")[:16], m.get("downloaded_at", ""),
        m.get("count", ""), m.get("url", ""),
    ] for key, m in sorted((manifest or {}).items())]
    _write_aux(wb, "批次清单",
               ["批次", "标题", "附件", "字节数", "SHA256(前16位)", "下载时间", "记录数", "来源URL"],
               batch_rows, [12, 14, 24, 12, 22, 22, 10, 70])

    # 校验报告
    _write_aux(wb, "校验报告", ["项目", "结果"],
               [[k, v] for k, v in (report or {}).items()], [34, 80])

    wb.save(path)
    return path


FIX_HEADERS = ["批次", "序号", "模型/应用名称", "字段", "原值", "修正值", "依据", "来源公告"]
FIX_FIELDS = ["batch", "seq", "model", "field", "before", "after", "note", "source"]


def read_fixes(path):
    """读取「复核记录」表，供终稿继承草稿阶段的自动/已确认修正。"""
    wb = load_workbook(path, read_only=True, data_only=True)
    if "复核记录" not in wb.sheetnames:
        wb.close()
        return []
    ws = wb["复核记录"]
    rows = ws.iter_rows(values_only=True)
    headers = list(next(rows, []))
    out = []
    for row in rows:
        if not any(v not in (None, "") for v in row):
            continue
        rec = {}
        for field, header in zip(FIX_FIELDS, FIX_HEADERS):
            value = "" if header not in headers else row[headers.index(header)]
            rec[field] = "" if value is None else str(value).strip()
        out.append(rec)
    wb.close()
    return out


def read_workbook(path):
    """从 5 张类型表回读完整记录，作为 filings.json 的唯一来源。"""
    wb = load_workbook(path, read_only=True, data_only=True)
    records = []
    for d in SHEET_DEFS:
        if d["sheet"] not in wb.sheetnames:
            continue
        ws = wb[d["sheet"]]
        rows = ws.iter_rows(values_only=True)
        next(rows, None)  # 第 1 行：大标题
        headers = list(next(rows, []))
        idx = {h: i for i, h in enumerate(headers) if h}
        cols = d["columns"] + META_COLUMNS
        for row in rows:
            if not any(v not in (None, "") for v in row):
                continue
            rec = {"type": d["type"]}
            for field, header, _ in cols:
                value = "" if header not in idx else row[idx[header]]
                value = "" if value is None else str(value).strip()
                if field in ("filing_date", "change_date"):
                    value = _from_display_date(value)
                rec[field] = value
            records.append(rec)
    wb.close()
    return records
