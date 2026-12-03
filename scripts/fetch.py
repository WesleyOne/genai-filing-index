"""阶段 1：抓取网信办汇总页，把附件下载并保存到本地。

产物：
  raw/attachments/filing_YYYY-MM.pdf   原始附件（本地存档，不提交仓库）
  data/manifest.json                  附件清单（含 sha256 / 下载时间）
  data/history.json                   全部可用批次（兼容旧脚本）
  data/pending.json                   本次新增或更新的批次

用法：
  python3 scripts/fetch.py             # 增量：只下载新批次
  python3 scripts/fetch.py --all       # 全量：校验并重新下载所有批次
  python3 scripts/fetch.py --dry-run   # 只列出，不下载
"""
import argparse
import hashlib
import sys
from datetime import datetime
from pathlib import Path

import requests

from common import (
    ATTACH_DIR, ATTACHMENT_RE, SOURCE_URL, HISTORY_FILE,
    MANIFEST_FILE, PENDING_FILE, ROOT, load_json, save_json,
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0 Safari/537.36",
}


def fetch_page():
    resp = requests.get(SOURCE_URL, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    if resp.encoding and resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding
    return resp.text


def extract_attachments(html):
    from bs4 import BeautifulSoup
    from urllib.parse import unquote, urljoin

    soup = BeautifulSoup(html, "html.parser")
    found, seen = [], set()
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
        if href.startswith("/"):
            href = "https://www.cac.gov.cn" + href
        elif not href.startswith("http"):
            href = urljoin(SOURCE_URL, href)
        found.append({
            "key": key,
            "title": f"{year}年{month}月",
            "url": href,
            "filename": f"filing_{key}.pdf",
        })
    return sorted(found, key=lambda x: x["key"])


def sha256_of(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def remote_size(url):
    try:
        r = requests.head(url, headers=HEADERS, timeout=20, allow_redirects=True)
        n = r.headers.get("Content-Length")
        return int(n) if n and n.isdigit() else None
    except Exception:
        return None


def download(url, dest):
    tmp = dest.with_suffix(".part")
    with requests.get(url, headers=HEADERS, timeout=120, stream=True) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if chunk:
                    f.write(chunk)
    head = tmp.read_bytes()[:5]
    if b"%PDF" not in head:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("下载内容不是 PDF，可能链接已失效")
    tmp.replace(dest)
    return dest.stat().st_size


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="校验并重新下载全部批次")
    ap.add_argument("--dry-run", action="store_true", help="只列出不下载")
    args = ap.parse_args()

    ATTACH_DIR.mkdir(parents=True, exist_ok=True)

    print(f"[fetch] 抓取汇总页: {SOURCE_URL}", flush=True)
    attachments = extract_attachments(fetch_page())
    print(f"[fetch] 发现 {len(attachments)} 个附件", flush=True)
    if not attachments:
        raise RuntimeError("页面未发现附件，网站结构可能已变化")

    manifest = load_json(MANIFEST_FILE, {})
    changed = []
    for item in attachments:
        key = item["key"]
        dest = ATTACH_DIR / item["filename"]
        old = manifest.get(key, {})
        size = remote_size(item["url"]) if not args.dry_run else None
        # 本地已有：体积一致即视为未变化；HEAD 未返回长度时信任本地存档
        if (dest.exists() and dest.stat().st_size > 1000
                and (size is None or dest.stat().st_size == size)):
            print(f"[fetch] 未变化 {key} ({dest.stat().st_size} bytes)", flush=True)
            manifest[key] = {**old, **item, "size": dest.stat().st_size,
                             "sha256": old.get("sha256") or sha256_of(dest)}
            continue
        if args.dry_run:
            print(f"[fetch] 待下载 {key} -> {dest.name}", flush=True)
            changed.append(item)
            continue
        # 已存在但内容更新：先留一份备份
        if dest.exists():
            backup = ATTACH_DIR / f"{item['filename']}.bak"
            backup.write_bytes(dest.read_bytes())
            print(f"[fetch] 旧版本备份: {backup.name}", flush=True)
        nbytes = download(item["url"], dest)
        manifest[key] = {**old, **item, "size": nbytes,
                         "sha256": sha256_of(dest),
                         "downloaded_at": datetime.now().isoformat(timespec="seconds")}
        changed.append(item)
        print(f"[fetch] 已下载 {key} ({nbytes} bytes)", flush=True)

    if args.dry_run:
        print(f"FETCH_COUNT={len(changed)} (dry-run)", flush=True)
        return

    # 旧版 manifest 中已不在页面的批次保留，但不参与解析
    save_json(MANIFEST_FILE, manifest)
    save_json(HISTORY_FILE, attachments)
    save_json(PENDING_FILE, changed)
    print(f"[fetch] 清单已更新: {MANIFEST_FILE.relative_to(ROOT)}", flush=True)
    print(f"[fetch] 新增/更新 {len(changed)} 个批次", flush=True)
    for item in changed:
        print(f"  - {item['title']}", flush=True)
    print(f"FETCH_COUNT={len(changed)}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[fetch] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
