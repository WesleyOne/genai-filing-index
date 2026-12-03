"""阶段 2：解析本地附件 → 生成 Excel 草稿 + AI 复核队列。

坐标解析负责确定性打底；已确认的人工修正（corrections.json）直接套用；
剩余边角记录导出为 review_queue.json，交给 AI 对照 raw_line 复核。

用法：python3 scripts/build_excel.py
"""
import json
import re
import sys
from datetime import datetime

from common import (
    ATTACH_DIR, CORRECTIONS_FILE, DATA_DIR, EXCEL_DRAFT_FILE,
    MANIFEST_FILE, REGION_CANONICAL, REVIEW_QUEUE_FILE,
    canonical_region, load_json, save_json,
)
from excel_io import read_workbook, write_workbook
import parse_coords

FIELDS = ("region", "model", "unit", "filing_no", "filing_date")


def needs_review(r):
    """返回异常原因列表；空列表表示无需 AI 介入。"""
    reasons = []
    no = str(r.get("filing_no", "") or "")
    region = str(r.get("region", "") or "")
    unit = str(r.get("unit", "") or "")
    model = str(r.get("model", "") or "")
    date = str(r.get("filing_date", "") or "")
    if not model or len(model) < 2:
        reasons.append("模型名为空或过短")
    if not unit or len(unit) < 4:
        reasons.append("单位缺失或过短")
    if re.search(r"[A-Za-z]{3,}", region):
        reasons.append("属地混入英文字母")
    if region and region not in REGION_CANONICAL:
        reasons.append("属地不是标准行政区名称")
    if not re.search(r"\d{6,}", no):
        reasons.append("编号缺少数字段")
    if "/" in no or "\\" in no:
        reasons.append("编号混入日期片段")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        reasons.append("日期格式异常")
    # 括号不配对 = PDF 折行把单位名/模型名切错位，必须人工或 AI 对照原文修
    for field in ("model", "unit"):
        value = str(r.get(field, "") or "")
        if value.count("（") != value.count("）"):
            reasons.append(f"{field}括号不配对")
    if "）司" in unit or "有限公）" in unit or "司）" in unit:
        reasons.append("单位名折行错位")
    return reasons


def apply_corrections(records, corrections):
    """套用已确认的人工修正，返回修正明细。"""
    applied = []
    for r in records:
        for c in corrections:
            match = c.get("match", {})
            if not match or any(r.get(k, "") != v for k, v in match.items()):
                continue
            for field, value in c.get("fields", {}).items():
                if field in FIELDS and value:
                    before = r.get(field, "")
                    if str(value).strip() == str(before).strip():
                        continue  # 值与解析结果一致，不记无意义的修正
                    applied.append({
                        "batch": r.get("batch", ""), "seq": r.get("seq", ""),
                        "model": r.get("model", ""), "field": field,
                        "before": r.get(field, ""), "after": value,
                        "note": c.get("note", "已确认修正"),
                        "source": r.get("source", ""),
                    })
                    r[field] = value
            r["review_status"] = "已复核"
            r["review_note"] = c.get("note", "已确认修正")
    return applied


def normalize_regions(records):
    """数据层修复属地残片（PDF 折行），并留下可追溯的复核记录。"""
    applied = []
    for r in records:
        fixed, changed = canonical_region(r.get("region", ""), r.get("filing_no", ""))
        if not changed or fixed == r.get("region", ""):
            continue
        applied.append({
            "batch": r.get("batch", ""), "seq": r.get("seq", ""),
            "model": r.get("model", ""), "field": "region",
            "before": r.get("region", ""), "after": fixed,
            "note": "自动归一化：PDF 折行属地残片，按官方行政区名/备案编号前缀补全",
            "source": r.get("source", ""),
        })
        r["region"] = fixed
    return applied


def dedupe(records):
    seen = {}
    for r in records:
        no = str(r.get("filing_no", "") or "")
        if (no and re.search(r"[A-Za-z]", no) and re.search(r"\d{4,}", no)
                and "/" not in no):
            key = no
            # 同一编号的「备案」与「变更/登记」是两条独立记录，不能互相覆盖
            if key in seen and seen[key].get("type") != r.get("type"):
                key = f"{no}|{r.get('type')}|{r.get('batch')}"
        else:
            key = f"__NOKEY__{r.get('batch')}-{r.get('seq')}-{r.get('model')}"
        if key in seen:
            r["first_batch"] = seen[key].get("first_batch", seen[key].get("batch", ""))
        seen[key] = r
    return sorted(seen.values(),
                  key=lambda x: (x.get("filing_date", ""), x.get("batch", ""),
                                 str(x.get("seq", "")).zfill(5)))


def main():
    manifest = load_json(MANIFEST_FILE, {})
    if not manifest:
        raise RuntimeError("缺少 data/manifest.json，请先运行 fetch 阶段")

    corrections = load_json(CORRECTIONS_FILE, [])
    all_records = []
    counts = {}
    for key, meta in sorted(manifest.items()):
        path = ATTACH_DIR / meta["filename"]
        if not path.exists():
            print(f"[build] 跳过（附件缺失）: {key}", flush=True)
            continue
        records = parse_coords.parse_pdf(path)
        for r in records:
            r["batch"] = key
            r["source"] = meta["url"]
        meta["count"] = len(records)
        counts[key] = len(records)
        all_records.extend(records)
        print(f"[build] {key}: {len(records)} 条", flush=True)

    fixes = apply_corrections(all_records, corrections)
    fixes += normalize_regions(all_records)
    records = dedupe(all_records)

    report = {
        "生成时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "批次数量": len(counts),
        "解析原始记录": len(all_records),
        "去重后记录": len(records),
        "已确认人工修正": len(fixes),
        "说明": "本表为解析草稿；按官方 5 类分 sheet，AI 复核后生成终稿",
    }
    write_workbook(EXCEL_DRAFT_FILE, records, fixes=fixes,
                   manifest=manifest, report=report)

    # 复核队列按「Excel 回读顺序」生成，与 finalize 阶段筛出的待复核
    # 记录顺序严格一致，保证 review_fixed.json 的 id 不会错配。
    # Excel 往返会把 2026/9/8 这类日期规范成 ISO，故队列以回读结果为准。
    # raw_line 不在 Excel 列里，用 (批次, 序号, 备案编号) 从解析结果回填。
    raw_map = {
        (r.get("batch", ""), r.get("seq", ""), r.get("filing_no", "")): r.get("raw_line", "")
        for r in records
    }
    queue = []
    for r in read_workbook(EXCEL_DRAFT_FILE):
        reasons = needs_review(r)
        if not reasons:
            continue
        key = (r.get("batch", ""), r.get("seq", ""), r.get("filing_no", ""))
        queue.append({
            "id": len(queue),
            "batch": r.get("batch", ""),
            "seq": r.get("seq", ""),
            "type": r.get("type", ""),
            "reasons": reasons,
            "current": {f: r.get(f, "") for f in FIELDS},
            "raw_line": raw_map.get(key, ""),
            "source": r.get("source", ""),
        })
    report["待 AI 复核记录"] = len(queue)
    write_workbook(EXCEL_DRAFT_FILE, records, fixes=fixes,
                   manifest=manifest, report=report)
    save_json(REVIEW_QUEUE_FILE, queue)
    save_json(MANIFEST_FILE, manifest)

    print(f"[build] 解析 {len(all_records)} 条 → 去重 {len(records)} 条", flush=True)
    print(f"[build] 已套用人工修正 {len(fixes)} 条，待 AI 复核 {len(queue)} 条", flush=True)
    print(f"[build] Excel 草稿: {EXCEL_DRAFT_FILE}", flush=True)
    print(f"[build] AI 复核队列: {REVIEW_QUEUE_FILE}", flush=True)
    print(f"REVIEW_COUNT={len(queue)}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[build] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
