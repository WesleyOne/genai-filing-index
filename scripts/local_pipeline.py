"""本地流水线：坐标解析打底 + AI 修复边角 + 更新项目数据。

在 WorkBuddy 本地执行，不依赖 GitHub Actions 的 token 和 8K 限制。

三个阶段：
  parse    —— 用 PDF 字符坐标确定性解析全部批次 → data/filings_coords.json
  export   —— 导出坐标解析后仍异常的记录 → data/ai_queue.json（供 AI 阅读）
  apply    —— AI 修复完成后，合并进 data/filings.json（备份原文件）

用法:
    python scripts/local_pipeline.py parse
    python scripts/local_pipeline.py export
    python scripts/local_pipeline.py apply
    python scripts/local_pipeline.py status
"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

from common import DATA_DIR, FILINGS_FILE, load_json, save_json
import parse_coords

QUEUE_FILE = DATA_DIR / "ai_queue.json"
COORDS_FILE = DATA_DIR / "filings_coords.json"
BACKUP_FILE = DATA_DIR / "filings.backup.json"


def is_anomalous(r):
    """判断记录是否需要 AI 修复。"""
    no = r.get("filing_no", "")
    region = r.get("region", "")
    unit = r.get("unit", "")
    model = r.get("model", "")
    return (
        not model
        or bool(re.search(r"[A-Za-z]{3,}", region))
        or bool(re.search(r"[A-Za-z]{4,}-", unit))
        or not re.search(r"\d{6,}", no)
        or "/" in no
    )


def cmd_parse():
    """阶段 1：坐标解析全部批次。"""
    print("[pipeline] 阶段 1/3：坐标解析", flush=True)
    history = load_json(DATA_DIR / "history.json", [])
    if not history:
        print("[pipeline] ERROR: 缺少 data/history.json，先运行 detect.py --all",
              file=sys.stderr, flush=True)
        sys.exit(1)

    all_records = []
    stats = {}
    for item in history:
        key = item["key"]
        path = parse_coords.RAW_DIR / f"filing_{key}.pdf"
        if not path.exists():
            print(f"[pipeline] 跳过（无 PDF）: {key}", flush=True)
            continue
        records = parse_coords.parse_pdf(path)
        for r in records:
            r["batch"] = key
            r["source"] = item["url"]
        stats[key] = len(records)
        all_records.extend(records)
        print(f"[pipeline]   {key}: {len(records)} 条", flush=True)

    # 去重
    seen = {}
    for r in all_records:
        no = r.get("filing_no", "")
        if no and re.search(r"[A-Za-z]", no) and re.search(r"\d{4,}", no):
            key = no
        else:
            key = f"__NOKEY__{r.get('batch')}-{r.get('seq')}-{r.get('model')}"
        seen[key] = r
    deduped = sorted(seen.values(),
                     key=lambda x: (x.get("filing_date", ""), x.get("filing_no", "")))
    save_json(COORDS_FILE, deduped)
    anomalous = [r for r in deduped if is_anomalous(r)]
    print(f"[pipeline] 解析 {len(all_records)} 条 → 去重 {len(deduped)} 条", flush=True)
    print(f"[pipeline] 其中异常 {len(anomalous)} 条（{len(anomalous)/len(deduped):.0%}）待 AI 修复", flush=True)


def cmd_export():
    """阶段 2：导出异常记录供 AI 阅读。"""
    print("[pipeline] 阶段 2/3：导出 AI 待修队列", flush=True)
    records = load_json(COORDS_FILE, [])
    if not records:
        print("[pipeline] ERROR: 缺少 data/filings_coords.json，先运行 parse",
              file=sys.stderr, flush=True)
        sys.exit(1)

    anomalous = [r for r in records if is_anomalous(r)]
    # 精简字段，只保留 AI 需要的
    queue = []
    for i, r in enumerate(anomalous):
        queue.append({
            "id": i,
            "batch": r.get("batch", ""),
            "seq": r.get("seq", ""),
            "region": r.get("region", ""),
            "model": r.get("model", "") or "",
            "unit": r.get("unit", ""),
            "filing_no": r.get("filing_no", ""),
            "filing_date": r.get("filing_date", ""),
        })
    save_json(QUEUE_FILE, queue)
    print(f"[pipeline] 导出 {len(queue)} 条 → {QUEUE_FILE.name}", flush=True)
    print("[pipeline] 现在让 AI 读取该文件并生成 data/ai_queue_fixed.json", flush=True)
    print("[pipeline] 修复文件格式：[{\"id\":0,\"region\":\"...\",\"model\":\"...\",...}, ...]", flush=True)


def cmd_apply():
    """阶段 3：应用 AI 修复，更新主数据。"""
    print("[pipeline] 阶段 3/3：应用修复并更新数据", flush=True)
    fixed = load_json(DATA_DIR / "ai_queue_fixed.json", [])
    if not fixed:
        print("[pipeline] ERROR: 缺少 data/ai_queue_fixed.json（AI 修复结果）",
              file=sys.stderr, flush=True)
        sys.exit(1)

    coords = load_json(COORDS_FILE, [])
    # 建立 id → 记录的映射
    anomalous = [r for r in coords if is_anomalous(r)]
    fix_map = {f.get("id"): f for f in fixed}

    applied = 0
    for i, r in enumerate(anomalous):
        fix = fix_map.get(i)
        if not fix:
            continue
        r["ai_repaired"] = True
        for field in ("region", "model", "unit", "filing_no", "filing_date"):
            val = fix.get(field)
            if val:
                r[field] = val
        applied += 1

    # 备份并替换主数据
    if FILINGS_FILE.exists():
        shutil.copy2(FILINGS_FILE, BACKUP_FILE)
        print(f"[pipeline] 已备份原数据 → {BACKUP_FILE.name}", flush=True)

    save_json(FILINGS_FILE, coords)
    print(f"[pipeline] 应用 {applied} 条 AI 修复", flush=True)
    print(f"[pipeline] 主数据已更新 → {FILINGS_FILE.name}（{len(coords)} 条）", flush=True)

    # 质量报告
    pat = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-\d{6,}")
    ok = sum(1 for r in coords if pat.match(r.get("filing_no", "")))
    print(f"[pipeline] 备案号合规率: {ok}/{len(coords)} = {ok/len(coords):.1%}", flush=True)


def cmd_status():
    """显示当前状态。"""
    for name, path in [("坐标解析", COORDS_FILE), ("AI 待修队列", QUEUE_FILE),
                       ("AI 修复结果", DATA_DIR / "ai_queue_fixed.json"),
                       ("主数据", FILINGS_FILE)]:
        data = load_json(path, [])
        print(f"{name}: {len(data)} 条 ({path.name})", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["parse", "export", "apply", "status"])
    args = ap.parse_args()
    {"parse": cmd_parse, "export": cmd_export,
     "apply": cmd_apply, "status": cmd_status}[args.stage]()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[pipeline] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
