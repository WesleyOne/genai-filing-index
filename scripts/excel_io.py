"""Excel 读写：Excel 是本流水线的唯一数据底座。

写出的文件带冻结表头、自动筛选、列宽和类型中文标签，可直接人工核对；
JSON 始终从 Excel 回读生成，避免两份数据各自漂移。
"""
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from common import EXCEL_COLUMNS, TYPE_LABELS

HEADER_FILL = PatternFill("solid", fgColor="1F4E79")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
ALT_FILL = PatternFill("solid", fgColor="F2F7FB")
FIX_FILL = PatternFill("solid", fgColor="FFF2CC")


def _style_header(ws, headers, widths):
    for col, (name, width) in enumerate(zip(headers, widths), start=1):
        cell = ws.cell(row=1, column=col, value=name)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(vertical="center", horizontal="center")
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.row_dimensions[1].height = 24
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}1"


def _write_table(wb, title, headers, rows, widths, highlight_col=None):
    ws = wb.create_sheet(title)
    _style_header(ws, headers, widths)
    for r_idx, row in enumerate(rows, start=2):
        for c_idx, value in enumerate(row, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=value)
            cell.alignment = Alignment(vertical="top", wrap_text=False)
            if r_idx % 2 == 0:
                cell.fill = ALT_FILL
        if highlight_col is not None:
            val = str(row[highlight_col] or "")
            if val and val not in ("自动解析", "已复核"):
                for c_idx in range(len(row)):
                    ws.cell(row=r_idx, column=c_idx + 1).fill = FIX_FILL
    return ws


def write_workbook(path, records, fixes=None, manifest=None, report=None):
    """生成最终 Excel：主表 + 复核记录 + 批次清单 + 校验报告。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)

    headers = [c[1] for c in EXCEL_COLUMNS]
    widths = [c[2] for c in EXCEL_COLUMNS]
    rows = []
    for r in records:
        rows.append([
            r.get("seq", ""), r.get("batch", ""),
            TYPE_LABELS.get(r.get("type", ""), r.get("type", "")),
            r.get("region", ""), r.get("model", ""), r.get("unit", ""),
            r.get("filing_no", ""), r.get("filing_date", ""),
            r.get("scene", ""), r.get("change_date", ""), r.get("source", ""),
            r.get("review_status", "自动解析"), r.get("review_note", ""),
        ])
    _write_table(wb, "备案数据", headers, rows, widths, highlight_col=11)

    # 复核记录表
    fix_rows = []
    for f in fixes or []:
        fix_rows.append([
            f.get("batch", ""), f.get("seq", ""),
            f.get("model", ""), f.get("field", ""),
            f.get("before", ""), f.get("after", ""),
            f.get("note", ""), f.get("source", ""),
        ])
    _write_table(
        wb, "复核记录",
        ["批次", "序号", "模型/应用名称", "字段", "原值", "修正值", "依据", "来源公告"],
        fix_rows, [12, 8, 34, 14, 40, 40, 32, 60],
    )

    # 批次清单
    batch_rows = []
    for key, m in sorted((manifest or {}).items()):
        batch_rows.append([
            key, m.get("title", ""), m.get("filename", ""),
            m.get("size", ""), (m.get("sha256") or "")[:16],
            m.get("downloaded_at", ""), m.get("count", ""), m.get("url", ""),
        ])
    _write_table(
        wb, "批次清单",
        ["批次", "标题", "附件", "字节数", "SHA256(前16位)", "下载时间", "记录数", "来源URL"],
        batch_rows, [12, 14, 24, 12, 22, 22, 10, 70],
    )

    # 校验报告
    report_rows = [[k, v] for k, v in (report or {}).items()]
    _write_table(wb, "校验报告", ["项目", "结果"], report_rows, [34, 80])

    wb.save(path)
    return path


def read_workbook(path):
    """从 Excel 主表读回记录，作为 filings.json 的唯一来源。"""
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb["备案数据"]
    rows = ws.iter_rows(values_only=True)
    headers = list(next(rows))
    idx = {name: i for i, name in enumerate(headers)}
    records = []
    for row in rows:
        if not any(v not in (None, "") for v in row):
            continue
        rec = {}
        for field, _, _ in EXCEL_COLUMNS:
            # 按字段名对应的中文表头取值
            header = next(h for f, h, _ in EXCEL_COLUMNS if f == field)
            val = row[idx[header]] if header in idx else ""
            if val is None:
                val = ""
            rec[field] = str(val).strip() if not isinstance(val, str) else val.strip()
        t = rec.get("type", "")
        rec["type"] = next((k for k, v in TYPE_LABELS.items() if v == t), t)
        records.append(rec)
    wb.close()
    return records
