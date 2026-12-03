"""阶段 4：把更新后的数据提交并推送到 GitHub，触发 Pages 自动部署。

仓库地址配置（二选一）：
  1) 本地文件 .publish.json（已 gitignore，适合放带 token 的 HTTPS 地址）
     {"repo": "https://github.com/<用户>/<仓库>.git", "branch": "main"}
  2) 已存在的 git remote origin（本项目用这个，凭据走系统钥匙串）

用法：
  python3 scripts/publish.py                 # 提交并推送
  python3 scripts/publish.py --dry-run       # 只看会提交什么
  python3 scripts/publish.py --message "... "# 自定义提交信息
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime

from common import FILINGS_FILE, PUBLISH_CONFIG_FILE, ROOT, load_json


def git(*args, capture=False):
    cmd = ["git", "-C", str(ROOT), *args]
    if capture:
        return subprocess.run(cmd, capture_output=True, text=True)
    return subprocess.run(cmd, check=True)


def get_repo():
    cfg = load_json(PUBLISH_CONFIG_FILE, {})
    repo = cfg.get("repo", "")
    branch = cfg.get("branch", "main")
    if not repo:
        r = git("remote", "get-url", "origin", capture=True)
        if r.returncode == 0:
            repo = r.stdout.strip()
    return repo, branch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--message", default="")
    args = ap.parse_args()

    repo, branch = get_repo()
    if not repo:
        raise RuntimeError(
            "未配置远程仓库。请创建 .publish.json：\n"
            '  {"repo": "https://github.com/<用户>/<仓库>.git", "branch": "main"}\n'
            "或执行 git remote add origin <仓库地址>"
        )

    status = git("status", "--porcelain", capture=True).stdout.strip()
    if not status:
        print("[publish] 没有变更，无需推送", flush=True)
        print("NO_CHANGES=1", flush=True)
        return

    print("[publish] 待提交文件：", flush=True)
    for line in status.splitlines():
        print(f"  {line}", flush=True)

    if args.dry_run:
        print("[publish] dry-run，未提交未推送", flush=True)
        return

    filings = load_json(FILINGS_FILE, [])
    message = args.message or (
        f"data: 更新备案数据 {datetime.now().strftime('%Y-%m-%d')}"
        f"（{len(filings)} 条）"
    )
    git("add", "-A")
    git("commit", "-m", message)
    print(f"[publish] 已提交: {message}", flush=True)

    # 若远端分支已落后，先尝试快进变基；失败则保留本地提交交由人工处理
    git("fetch", "origin", branch, capture=True)
    pull = git("pull", "--rebase", "--ff-only", "origin", branch, capture=True)
    if pull.returncode != 0:
        print("[publish] 警告：无法快进变基，将直接尝试推送", flush=True)
        print(pull.stderr.strip(), flush=True)

    current = git("rev-parse", "--abbrev-ref", "HEAD", capture=True).stdout.strip()
    git("push", "origin", f"{current}:{branch}")
    print(f"[publish] 已推送到 {repo} ({branch})", flush=True)
    print("[publish] GitHub Pages 将在数分钟内自动更新", flush=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as e:
        print(f"[publish] git 命令失败: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
    except Exception as e:
        print(f"[publish] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
