"""本地流水线统一入口：下载 → 解析 → AI 复核 → Excel 终稿 → 推送 Pages。

完整一轮（在 WorkBuddy 中按序执行）：
    python3 scripts/workflow.py run          # 下载附件 + 生成 Excel 草稿 + 导出复核队列
    # AI 读取 data/review_queue.json，对照 raw_line 生成 data/review_fixed.json
    python3 scripts/workflow.py finish       # 合并修正 + Excel 终稿 + 校验 + 推送

单独阶段：
    fetch | build | finalize | validate | publish | status
"""
import argparse
import subprocess
import sys
from pathlib import Path

from common import (
    CORRECTIONS_FILE, DATA_DIR, EXCEL_DRAFT_FILE, EXCEL_FILE,
    FILINGS_FILE, MANIFEST_FILE, REVIEW_FIXED_FILE, REVIEW_QUEUE_FILE,
    ROOT, load_json,
)

SCRIPTS = ROOT / "scripts"


def run(script, *args):
    cmd = [sys.executable, str(SCRIPTS / script), *args]
    print(f"\n===== {script} {' '.join(args)} =====", flush=True)
    return subprocess.run(cmd, cwd=ROOT, check=True)


def status():
    for name, path in [
        ("附件清单", MANIFEST_FILE), ("Excel 草稿", EXCEL_DRAFT_FILE),
        ("复核队列", REVIEW_QUEUE_FILE), ("AI 修正结果", REVIEW_FIXED_FILE),
        ("Excel 终稿", EXCEL_FILE), ("网页数据", FILINGS_FILE),
        ("已确认修正", CORRECTIONS_FILE),
    ]:
        if path.suffix == ".json":
            data = load_json(path, [])
            count = len(data) if isinstance(data, list) else len(data.keys())
            detail = f"{count} 条/项"
        elif path.exists():
            detail = f"{path.stat().st_size:,} bytes"
        else:
            detail = "不存在"
        mark = "✓" if path.exists() else "·"
        print(f"{mark} {name}: {detail}  ({path.relative_to(ROOT)})", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=[
        "fetch", "build", "finalize", "validate", "publish",
        "status", "run", "finish",
    ])
    ap.add_argument("--all", action="store_true", help="fetch：校验全部批次")
    ap.add_argument("--dry-run", action="store_true", help="fetch/publish：只预览")
    ap.add_argument("--skip-validate", action="store_true", help="finalize：跳过校验")
    ap.add_argument("--message", default="", help="publish：自定义提交信息")
    args = ap.parse_args()

    if args.stage == "status":
        status()
        return
    if args.stage in ("fetch", "run"):
        extra = ["--all"] if args.all else []
        if args.dry_run:
            extra.append("--dry-run")
        run("fetch.py", *extra)
    if args.stage in ("build", "run"):
        run("build_excel.py")
    if args.stage in ("finalize", "finish"):
        extra = ["--skip-validate"] if args.skip_validate else []
        run("finalize.py", *extra)
    if args.stage in ("validate", "finish"):
        run("validate.py")
    if args.stage in ("publish", "finish"):
        extra = ["--dry-run"] if args.dry_run else []
        if args.message:
            extra += ["--message", args.message]
        run("publish.py", *extra)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        print(f"[workflow] 阶段失败，退出码 {e.returncode}", file=sys.stderr, flush=True)
        sys.exit(e.returncode)
    except Exception as e:
        print(f"[workflow] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
