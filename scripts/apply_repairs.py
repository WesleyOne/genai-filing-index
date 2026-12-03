"""人工审核后，把 AI 修复建议合并回主数据。

默认只应用 high 置信度；用 --confidence medium 可放宽到中置信度。
合并前自动备份 filings.json 到 data/filings.backup.json。

用法:
    python scripts/apply_repairs.py                 # 只应用 high
    python scripts/apply_repairs.py --confidence medium
    python scripts/apply_repairs.py --dry-run       # 预览不写入
"""
import argparse
import shutil
import sys

from common import DATA_DIR, FILINGS_FILE, load_json, save_json

REPAIRS_FILE = DATA_DIR / "ai_repairs.json"
BACKUP_FILE = DATA_DIR / "filings.backup.json"

FIELDS = ("region", "model", "unit", "filing_no", "filing_date")
CONFIDENCE_ORDER = {"high": 3, "medium": 2, "low": 1}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--confidence", choices=["high", "medium", "low"], default="high",
                    help="最低置信度阈值（默认 high）")
    ap.add_argument("--dry-run", action="store_true", help="只预览，不写入")
    args = ap.parse_args()

    repairs = load_json(REPAIRS_FILE, [])
    if not repairs:
        print("[apply] 没有修复建议（data/ai_repairs.json 为空或不存在）", flush=True)
        return

    threshold = CONFIDENCE_ORDER[args.confidence]
    eligible = [r for r in repairs
                if CONFIDENCE_ORDER.get(r.get("confidence", "low"), 0) >= threshold]
    print(f"[apply] 修复建议 {len(repairs)} 条，符合置信度 ≥{args.confidence}: {len(eligible)} 条", flush=True)

    if not eligible:
        return

    records = load_json(FILINGS_FILE, [])
    index = {(r.get("batch", ""), r.get("seq", "")): r for r in records}

    applied = 0
    for fix in eligible:
        key = (fix.get("batch", ""), fix.get("seq", ""))
        target = index.get(key)
        if not target:
            print(f"[apply] 未找到记录 {key}", flush=True)
            continue
        # 保存修复前的值用于溯源
        target["ai_repaired_from"] = {f: target.get(f, "") for f in FIELDS}
        target["ai_repair_confidence"] = fix.get("confidence", "low")
        for f in FIELDS:
            val = fix.get("repaired", {}).get(f, "")
            if val:
                target[f] = val
        applied += 1

    print(f"[apply] 将应用 {applied} 条修复", flush=True)
    if args.dry_run:
        print("[apply] dry-run 模式，未写入文件", flush=True)
        for fix in eligible[:3]:
            print(f"  {fix['batch']}-{fix['seq']}: "
                  f"{fix['original'].get('filing_no')} → {fix['repaired'].get('filing_no')}", flush=True)
        return

    # 备份原数据
    shutil.copy2(FILINGS_FILE, BACKUP_FILE)
    print(f"[apply] 已备份 → {BACKUP_FILE.name}", flush=True)

    save_json(FILINGS_FILE, records)
    print(f"[apply] 已应用 {applied} 条修复 → {FILINGS_FILE.name}", flush=True)
    print("[apply] 请检查 diff，确认无误后提交。可用备份文件回滚。", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[apply] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
