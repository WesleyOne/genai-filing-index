"""阶段 3：合并 AI 复核结果 → 生成 Excel 终稿 + data/filings.json。

AI 输出一律经过规则校验才会写入，校验不过的字段直接丢弃并告警。
JSON 从 Excel 终稿回读生成，保证网页数据与 Excel 完全一致。

用法：python3 scripts/finalize.py [--skip-validate]
"""
import argparse
import re
import sys
from datetime import datetime

from collections import Counter

from common import (
    DATA_DIR, EXCEL_DRAFT_FILE, EXCEL_FILE, FILINGS_FILE,
    JSON_FIELDS, REGION_CANONICAL, REVIEW_FIXED_FILE, REVIEW_QUEUE_FILE,
    SHEET_DEFS, STATE_FILE, load_json, save_json,
)
from excel_io import read_fixes, read_workbook, write_workbook
from build_excel import FIELDS, needs_review

def valid_field(field, value):
    value = str(value or "").strip()
    if not value:
        return False, "空值"
    if field == "region":
        return (value in REGION_CANONICAL, "属地不是标准行政区名称或国资委")
    if field == "filing_date":
        try:
            datetime.strptime(value, "%Y-%m-%d")
            return True, ""
        except ValueError:
            return False, "日期不是合法 YYYY-MM-DD"
    if field == "unit":
        if len(value) < 4 or value.count("（") != value.count("）"):
            return False, "单位名称过短或括号不配对"
        return True, ""
    if field == "model":
        return (len(value) >= 2 and value.count("（") == value.count("）"),
                "模型名过短或括号不配对")
    if field == "filing_no":
        return (len(value) >= 8 and re.search(r"[A-Za-z]", value)
                and re.search(r"\d{4,}", value), "编号缺字母或数字段")
    return True, ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-validate", action="store_true")
    args = ap.parse_args()

    if not EXCEL_DRAFT_FILE.exists():
        raise RuntimeError("缺少 Excel 草稿，请先运行 build 阶段")
    records = read_workbook(EXCEL_DRAFT_FILE)

    queue = load_json(REVIEW_QUEUE_FILE, [])
    fixed = load_json(REVIEW_FIXED_FILE, [])
    fix_map = {f.get("id"): f for f in fixed if isinstance(f, dict)}

    # 按与 build 阶段相同的顺序定位待复核记录
    targets = []
    for r in records:
        if needs_review(r):
            targets.append(r)
    if len(targets) != len(queue):
        print(f"[finalize] 警告：复核队列 {len(queue)} 条，当前待复核 {len(targets)} 条",
              flush=True)

    ai_fixes = []
    applied = rejected = confirmed = 0
    for idx, r in enumerate(targets):
        f = fix_map.get(idx)
        if f is None:
            continue
        changed = False
        for field in FIELDS:
            if field not in f:
                continue
            before = r.get(field, "")
            after = str(f[field]).strip()
            if after == before:
                continue
            ok, reason = valid_field(field, after)
            if not ok:
                print(f"[finalize] 拒绝 id={idx} {field}={after!r}: {reason}", flush=True)
                rejected += 1
                continue
            ai_fixes.append({
                "batch": r.get("batch", ""), "seq": r.get("seq", ""),
                "model": r.get("model", ""), "field": field,
                "before": before, "after": after,
                "note": f.get("note", "AI 对照 PDF 原文复核"),
                "source": r.get("source", ""),
            })
            r[field] = after
            changed = True
            applied += 1
        if changed:
            r["review_status"] = "AI已修复"
            r["review_note"] = f.get("note", "AI 对照 PDF 原文复核")
        else:
            r["review_status"] = "已复核"
            r["review_note"] = f.get("note", "AI 确认原文无误")
            confirmed += 1

    # 统计报告
    pat = re.compile(r"^[A-Za-z][A-Za-z0-9\-]*-\d{8,}(?:S\d+)?$")
    no_ok = sum(1 for r in records if pat.match(r.get("filing_no", "")))
    date_ok = sum(1 for r in records
                  if re.match(r"^\d{4}-\d{2}-\d{2}$", r.get("filing_date", "")))
    remaining = sum(1 for r in records if needs_review(r))
    type_counts = Counter(r.get("type", "") for r in records)
    report = {
        "生成时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "总记录数": len(records),
        "AI 修复字段数": applied,
        "AI 确认无误": confirmed,
        "规则拒绝的修正": rejected,
        "修复后仍存疑记录": remaining,
        "编号合规率": f"{no_ok}/{len(records)} = {no_ok/max(len(records),1):.1%}",
        "日期合规率": f"{date_ok}/{len(records)} = {date_ok/max(len(records),1):.1%}",
        "批次数量": len({r.get("batch", "") for r in records}),
        "数据来源": "国家网信办生成式人工智能服务备案公告附件（本地存档）",
    }
    for d in SHEET_DEFS:
        report[f"工作表·{d['sheet']}"] = type_counts.get(d["type"], 0)

    # 终稿的复核记录 = 草稿阶段的自动/已确认修正（属地归一化、官方校准、
    # corrections.json）+ 本轮 AI 修正，避免终稿丢失修正依据。
    draft_fixes = read_fixes(EXCEL_DRAFT_FILE)
    fixes = draft_fixes + ai_fixes
    report["自动/已确认修正字段数"] = len(draft_fixes)

    manifest = load_json(DATA_DIR / "manifest.json", {})
    write_workbook(EXCEL_FILE, records, fixes=fixes,
                   manifest=manifest, report=report)

    # JSON 从 Excel 终稿回读，确保两份数据同源
    final_records = read_workbook(EXCEL_FILE)
    filings = [{f: r.get(f, "") for f in JSON_FIELDS} for r in final_records]
    save_json(FILINGS_FILE, filings)

    state = load_json(STATE_FILE, {"processed": {}})
    processed = state.setdefault("processed", {})
    for key, meta in manifest.items():
        processed[key] = {
            "title": meta.get("title", ""),
            "url": meta.get("url", ""),
            "count": meta.get("count", 0),
            "sha256": meta.get("sha256", ""),
        }
    save_json(STATE_FILE, state)

    print(f"[finalize] AI 修复 {applied} 个字段，确认无误 {confirmed} 条，拒绝 {rejected} 个字段", flush=True)
    print(f"[finalize] Excel 终稿: {EXCEL_FILE}", flush=True)
    print(f"[finalize] 网页数据: {FILINGS_FILE} ({len(filings)} 条)", flush=True)
    print(f"[finalize] 修复后仍存疑: {remaining} 条", flush=True)

    if not args.skip_validate:
        from validate import validate
        errors = validate()
        if errors:
            print("[finalize] 校验失败，未通过：", flush=True)
            for e in errors:
                print(f"  - {e}", flush=True)
            sys.exit(1)
        print("[finalize] 校验通过", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[finalize] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
