"""解析网信办 PDF 附件 → 结构化 JSON。

支持两种 PDF 格式：
A. 2025-06 起：有「生成式人工智能服务已备案/已登记信息」章节标题行
B. 2024-04 ~ 2025-10：只有表头「序号 属地 模型名称 备案单位 ...」，
   靠表头列名区分备案表 / 登记表

核心难点：PDF 是排版文本，单元格内容会折行。
策略：pypdf layout 模式保留列对齐 → 行首数字单独提取 → 其余用 2+ 空格切列
      → 折行片段按列位置归列。

用法:
    python scripts/parse.py                  # 解析 data/pending.json 中的新附件
    python scripts/parse.py --all             # 历史全量回补：解析 data/history.json 中全部批次
"""
import argparse
import re
import sys

import requests
from pypdf import PdfReader

from common import (
    RAW_DIR, DATA_DIR, STATE_FILE, FILINGS_FILE,
    detect_section, detect_section_from_header, header_column_positions,
    normalize_date, load_json, save_json,
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0 Safari/537.36",
}

# 各表格类型的字段定义（表头列数）
TABLE_FIELDS = {
    "filing": ["seq", "region", "model", "unit", "filing_no", "filing_date"],
    "registration": ["seq", "region", "model", "unit", "filing_no", "filing_date"],
    "mobile": ["seq", "region", "model", "unit", "filing_no", "filing_date", "scene"],
    "persona": ["seq", "region", "model", "unit", "filing_no", "filing_date", "scene"],
    "change": ["seq", "region", "model", "unit", "filing_no", "filing_date", "scene", "change_date"],
}


def download(url, dest):
    if dest.exists() and dest.stat().st_size > 1000:
        print(f"[parse] 已存在: {dest.name}", flush=True)
        return
    resp = requests.get(url, headers=HEADERS, timeout=90)
    resp.raise_for_status()
    dest.write_bytes(resp.content)
    print(f"[parse] 下载: {dest.name} ({len(resp.content)} bytes)", flush=True)


def split_data_line(line, section, header_bounds=None):
    """切分一条数据行。返回 (record_dict, col_positions) 或 None。

    header_bounds: 表头各列起始位置。有表头位置时优先按位置切分，
    否则退回 2+ 空格切分。这样能正确处理「星智X-intelligence 大模型」
    这种列内单空格折行。
    """
    m = re.match(r"^([\s]*)(\d{1,5})[ ]+(.+)$", line)
    if not m:
        return None

    seq = m.group(2)
    rest_start = line.find(m.group(3))
    fields = TABLE_FIELDS[section]

    # 用 2+ 空格切分（表头列位置因居中/左对齐不一致，不可靠）
    rest = m.group(3)
    parts = []
    pos = rest_start
    for seg in re.split(r"(\s{2,})", rest):
        if re.match(r"^\s+$", seg):
            pos += len(seg)
        elif seg:
            parts.append((pos, seg.strip()))
            pos += len(seg)

    if len(parts) < 4:
        return None

    record = {"seq": seq}
    for i, key in enumerate(fields[1:], start=0):
        record[key] = parts[i][1] if i < len(parts) else ""

    col_positions = [0] + [p[0] for p in parts[:len(fields) - 1]]
    return record, col_positions


def refine_section(line, current, header_positions):
    """根据表头行内容细化表格类型（手机端侧 / 拟人化互动 / 变更）。"""
    if "手机端侧" in line or "手机端" in line:
        return "mobile"
    if "拟人化" in line:
        return "persona"
    if "变更" in line:
        return "change"
    detected = detect_section_from_header(line)
    if detected:
        # 登记表统一归类为 registration
        return detected
    return current


def parse_pdf(path):
    """解析单个 PDF，返回记录列表"""
    reader = PdfReader(str(path))
    records = []
    current_section = None
    last_positions = None
    header_bounds = None

    for page in reader.pages:
        text = page.extract_text(extraction_mode="layout")
        lines = text.split("\n")

        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue

            # 1) 章节标题行（新版 PDF）
            section = detect_section(line)
            if section:
                current_section = "mobile" if "手机端" in line else (
                    "persona" if "拟人化" in line else section
                )
                last_positions = None
                header_bounds = None
                continue

            # 2) 表头行：判断表格类型 + 记录列位置
            if "序号" in line and "属地" in line:
                # 已有章节标题设定的类型（mobile/persona/change）优先，
                # 表头只用来识别「无标题」的早期 PDF
                if current_section not in ("mobile", "persona", "change"):
                    current_section = refine_section(line, current_section, None)
                hp = header_column_positions(line)
                if len(hp) >= 5:
                    last_positions = [p for p, _ in hp]
                    # 补齐字段数：表头列可能少于 TABLE_FIELDS（如缺适用场景）
                    nfields = len(TABLE_FIELDS[current_section])
                    if len(last_positions) < nfields:
                        last_positions += [len(line)] * (nfields - len(last_positions))
                    header_bounds = last_positions
                else:
                    header_bounds = None
                continue

            # 3) 页码 / 附件标记行
            if re.match(r"^\s*第\s*\d+\s*页", line) or re.match(r"^\s*附件\s*\d+", line):
                continue
            if "生成式人工智能服务" in stripped and ("备案" in stripped or "登记" in stripped):
                continue
            if re.match(r"^\s*20\d{2}\s*\d*\s*\d*\s*$", line):
                continue
            if not current_section:
                continue

            # 4) 数据行
            result = split_data_line(line, current_section, header_bounds)
            if result:
                record, positions = result
                record["type"] = current_section
                # 保留原始行文本，供 AI 修复层回溯（不参与展示）
                record["raw_line"] = line.rstrip()
                for dk in ("filing_date", "change_date"):
                    if dk in record:
                        record[dk] = normalize_date(record[dk])
                for k in record:
                    if isinstance(record[k], str) and k != "raw_line":
                        record[k] = re.sub(r"\s+", "", record[k])
                records.append(record)
                last_positions = positions
            elif last_positions and records:
                # 折行片段：按列位置归列，同时追加到原始行文本
                first_idx = len(line) - len(line.lstrip())
                fragment = re.sub(r"\s+", "", line)
                if not fragment or re.match(r"^第\d+页", fragment):
                    continue
                fields = TABLE_FIELDS[current_section]
                target = None
                for i in range(len(last_positions) - 1):
                    if last_positions[i] <= first_idx < last_positions[i + 1]:
                        if i < len(fields):
                            target = fields[i]
                        break
                if target is None and len(last_positions) > 1:
                    target = fields[min(len(last_positions) - 1, len(fields) - 1)]
                if target:
                    records[-1][target] = records[-1].get(target, "") + fragment
                # 折行片段也存入 raw_line（供 AI 看到完整信息）
                records[-1]["raw_line"] += "\n" + line.rstrip()

    return records


def deduplicate(all_records):
    """按备案/登记编号去重；无编号的记录用 batch+seq+model 合成键。"""
    seen = {}
    no_key = 0
    for r in all_records:
        no = re.sub(r"\s+", "", r.get("filing_no", ""))
        # 合法编号必须含「拼音-名称-数字」，纯中文片段（如错位出的「（上海）」）不算
        if no and len(no) >= 5 and re.search(r"[A-Za-z]", no) and re.search(r"\d{4,}", no):
            key = no
        else:
            no_key += 1
            key = f"__NOKEY__{r.get('batch', '')}-{r.get('seq', '')}-{r.get('model', '')}"
        # 后出现的批次覆盖旧记录，但保留首次出现的 batch 作为历史溯源
        if key in seen:
            r["first_batch"] = seen[key].get("first_batch", seen[key].get("batch", ""))
        seen[key] = r
    deduped = sorted(
        seen.values(),
        key=lambda x: (x.get("filing_date", ""), x.get("filing_no", "")),
    )
    return deduped, no_key


def process_batch(item):
    """下载并解析一个批次，返回记录列表。"""
    key = item["key"]
    dest = RAW_DIR / f"filing_{key}.pdf"
    download(item["url"], dest)
    records = parse_pdf(dest)
    print(f"[parse] {item['title']}: 解析出 {len(records)} 条记录", flush=True)
    for r in records:
        r["batch"] = key
        r["source"] = item["url"]
    return records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true",
                    help="历史全量回补：解析 data/history.json 中全部批次")
    ap.add_argument("--fresh", action="store_true",
                    help="全量回补时强制重建 filings.json（默认合并已有数据）")
    args = ap.parse_args()

    if args.all:
        pending = load_json(DATA_DIR / "history.json", [])
        if not pending:
            print("[parse] history.json 不存在，请先运行 detect.py --all", flush=True)
            return
        print(f"[parse] 历史全量回补模式：{len(pending)} 个批次", flush=True)
    else:
        pending = load_json(DATA_DIR / "pending.json", [])
        if not pending:
            print("[parse] 没有待处理附件", flush=True)
            return

    all_records = [] if args.fresh else load_json(FILINGS_FILE, [])
    state = load_json(STATE_FILE, {"processed": {}})
    processed = state.setdefault("processed", {})

    for item in pending:
        key = item["key"]
        if key in processed and not args.all:
            continue
        records = process_batch(item)
        all_records.extend(records)
        processed[key] = {"title": item["title"], "url": item["url"],
                          "count": len(records), "historic": args.all}

    deduped, no_key = deduplicate(all_records)
    save_json(FILINGS_FILE, deduped)
    save_json(STATE_FILE, state)
    print(f"[parse] 全量数据: {len(deduped)} 条（无编号 {no_key} 条）→ {FILINGS_FILE.name}", flush=True)
    print(f"FILINGS_COUNT={len(deduped)}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[parse] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
