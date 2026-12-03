"""检测网信办汇总页是否有新附件。

用法:
    python scripts/detect.py           # 增量：只列出未处理的新附件
    python scripts/detect.py --all     # 全量：列出汇总页全部历史批次

输出:
    data/pending.json —— 增量模式的新附件列表
    data/history.json —— --all 模式的全量批次列表
    同时打印 NEW_COUNT=N 供 workflow 判断
"""
import argparse
import hashlib
import re
import sys
from urllib.parse import unquote

import requests
from bs4 import BeautifulSoup

from common import (
    ATTACHMENT_RE, SOURCE_URL, STATE_FILE, DATA_DIR,
    load_json, save_json,
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0 Safari/537.36",
}


def fetch_page():
    resp = requests.get(SOURCE_URL, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    # 网页编码可能是 utf-8 或 gb2312，requests 通常能自动识别
    if resp.encoding and resp.encoding.lower() in ("iso-8859-1",):
        resp.encoding = resp.apparent_encoding
    return resp.text


def extract_attachments(html):
    """从页面中找出所有备案附件链接"""
    soup = BeautifulSoup(html, "html.parser")
    found = []
    seen = set()
    for a in soup.find_all("a", href=True):
        href = a["href"]
        text = a.get_text(" ", strip=True) + " " + unquote(href)
        m = ATTACHMENT_RE.search(text)
        if not m:
            continue
        year, month = m.group(1), int(m.group(2))
        key = f"{year}-{month:02d}"
        if key in seen:
            continue
        seen.add(key)
        # 相对链接转绝对
        if href.startswith("/"):
            href = "https://www.cac.gov.cn" + href
        elif not href.startswith("http"):
            from urllib.parse import urljoin
            href = urljoin(SOURCE_URL, href)
        found.append({
            "key": key,
            "title": f"{year}年{month}月",
            "url": href,
        })
    return sorted(found, key=lambda x: x["key"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true",
                    help="列出汇总页全部历史批次，写入 data/history.json")
    args = ap.parse_args()

    print(f"[detect] 抓取汇总页: {SOURCE_URL}", flush=True)
    html = fetch_page()
    attachments = extract_attachments(html)
    print(f"[detect] 页面发现 {len(attachments)} 个备案附件", flush=True)

    if args.all:
        save_json(DATA_DIR / "history.json", attachments)
        print(f"[detect] 全部历史批次: {len(attachments)} → data/history.json", flush=True)
        for a in attachments:
            print(f"  - {a['title']}", flush=True)
        print(f"NEW_COUNT={len(attachments)}", flush=True)
        return

    state = load_json(STATE_FILE, {"processed": {}})
    processed = state.get("processed", {})
    pending = [a for a in attachments if a["key"] not in processed]

    save_json(DATA_DIR / "pending.json", pending)
    print(f"[detect] 新增附件: {len(pending)}", flush=True)
    for a in pending:
        print(f"  - {a['title']}  {a['url'][:80]}...", flush=True)
    print(f"NEW_COUNT={len(pending)}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[detect] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
