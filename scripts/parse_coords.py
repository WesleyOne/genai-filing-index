"""基于 PDF 字符坐标的表格解析器。

原理：layout 文本靠空格猜列，遇到「星智X-intelligence 大模型」这种
列内单空格就错。而 PDF 每个字符有精确 x 坐标，同一列字符 x 落在固定
区间。本脚本：
  1. 从每页表头行的字符 x 坐标动态推断列边界（适配不同批次排版）
  2. 以序号字符（x≈表头'序号'位置，纯数字）为行锚点
  3. 吸收锚点 ±tolerance 内的字符，按 x 区间分列
这是确定性的，不靠空格猜，也不靠 AI 生成。

用法:
    python scripts/parse_coords.py
    python scripts/parse_coords.py --apply   # 校验通过后替换 filings.json
"""
import argparse
import re
import sys
from collections import defaultdict

from pypdf import PdfReader

from common import DATA_DIR, FILINGS_FILE, RAW_DIR, load_json, save_json

# 表头关键词 → 字段名
HEADER_KEYS = {
    "序号": "seq", "属地": "region",
    "模型名称": "model", "大模型名称": "model", "大模型": "model",
    "应用/功能名称": "model",
    "备案单位": "unit", "登记单位": "unit",
    "备案编号": "filing_no", "备案号": "filing_no",
    "上线编号": "filing_no", "登记编号": "filing_no",
    "备案时间": "filing_date", "登记时间": "filing_date",
    "适用场景": "scene", "变更时间": "change_date",
}
FIELDS = ["seq", "region", "model", "unit", "filing_no", "filing_date", "scene", "change_date"]


def extract_chars(page):
    chars = []
    def visitor(text, cm, tm, font_dict, font_size):
        if text.strip():
            chars.append((tm[5], tm[4], text))
    page.extract_text(visitor_text=visitor)
    return chars


def find_header(chars):
    """找表头行，返回 [(x, field)] 按 x 排序。

    关键：表头行的特征是同一 y 上同时出现「序号」和「属地」。
    不能只匹配关键词——模型名里经常含「大模型」，会被误判成表头。
    """
    # 1) 先定位表头行的 y：必须同时有「序号」和「属地」
    seq_ys = [y for y, x, t in chars if t.strip() == "序号"]
    region_ys = [y for y, x, t in chars if t.strip() == "属地"]
    if not seq_ys or not region_ys:
        return []
    y0 = None
    for sy in seq_ys:
        for ry in region_ys:
            if abs(sy - ry) < 3:
                y0 = sy
                break
        if y0 is not None:
            break
    if y0 is None:
        return []

    # 2) 在该 y 上收集所有表头关键词
    hdr = []
    for y, x, t in chars:
        if abs(y - y0) >= 3:
            continue
        key = t.strip()
        if key in HEADER_KEYS:
            hdr.append((x, HEADER_KEYS[key]))

    # 3) 去重（同一字段只保留最左的列名）
    seen = set()
    uniq = []
    for x, f in sorted(hdr):
        if f not in seen:
            seen.add(f)
            uniq.append((x, f))

    # 4) 登记表有时缺少「应用/功能名称」表头（该列文字被拆散），
    #    用「属地」和「登记单位」之间的标准位置补上模型列
    fields_present = {f for x, f in uniq}
    if "unit" in fields_present and "model" not in fields_present:
        region_x = next((x for x, f in uniq if f == "region"), None)
        unit_x = next((x for x, f in uniq if f == "unit"), None)
        if region_x is not None and unit_x is not None:
            # 模型列通常在属地后约 55pt、单位前约 100pt
            model_x = region_x + 55
            if model_x < unit_x - 20:
                uniq.append((model_x, "model"))
                uniq.sort()
    return uniq


def col_bounds(header):
    """从表头 [(x, field)] 生成列边界 [(lo, hi, field)]。

    注意：表头文字居中、数据文字左对齐，数据的 x 通常比表头偏左 3~10pt。
    所以边界取相邻表头 x 的中点，而不是表头 x 本身。
    """
    xs = [x for x, f in header]
    bounds = []
    for i, (x, f) in enumerate(header):
        lo = (xs[i - 1] + xs[i]) / 2 if i > 0 else 0
        hi = (xs[i] + xs[i + 1]) / 2 if i + 1 < len(header) else 10000
        # 备案编号列：表头位置偏右，超长编号的拼音段 x 更靠左。
        # 将编号列左边界前移到「备案单位」表头 x + 85，避免拼音段被切到单位列。
        if f == "filing_no" and i > 0:
            unit_x = xs[i - 1]
            lo = min(lo, unit_x + 85)
            # 右边界扩展：编号数字段（如 x=438 的 3020129）常排在日期表头左侧，
            # 不能被切到日期列。日期本身 x≈490，故右边界取日期表头 - 30。
            if i + 1 < len(header):
                date_x = xs[i + 1]
                hi = max(hi, date_x - 30)
        bounds.append((lo, hi, f))
    return bounds


def find_seq_anchors(chars, seq_x):
    """找序号锚点：x 接近表头序号位置，且是纯数字。"""
    anchors = []
    for y, x, t in chars:
        s = t.strip()
        if s.isdigit() and abs(x - seq_x) <= 12:
            anchors.append((y, s))
    return sorted(anchors, key=lambda a: -a[0])


def extract_row(chars, anchor_y, bounds, tolerance=9, all_anchors=None):
    row = {}
    col_chars = defaultdict(list)
    for y, x, t in chars:
        if abs(y - anchor_y) > tolerance:
            continue
        for lo, hi, field in bounds:
            # 严格边界，不做 lo-3 容错——否则相邻列的边界重叠，
            # 备案号末尾的数字段会被归到日期列
            if lo <= x < hi:
                col_chars[field].append((x, y, t))
                break

    # 编号折行捕获：备案号的数字段常被 PDF 排到主体行上方/下方 10~20pt。
    # 只捕获「编号列内、纯数字、8~12 位」的孤立片段，且必须离本锚点最近
    # （避免把相邻记录的编号数字串进来）。
    no_bounds = next(((lo, hi) for lo, hi, f in bounds if f == "filing_no"), None)
    # 若主行内编号已包含 6+ 位数字，说明数字没折行，跳过捕获
    main_no = "".join(t for x, y, t in col_chars.get("filing_no", []))
    if no_bounds and not re.search(r"\d{6,}", main_no):
        lo, hi = no_bounds
        candidates = []
        for y, x, t in chars:
            s = t.strip()
            # 编号折行片段：纯数字段、数字+S序号、或超长编号的续段
            # （如 nWenZi-20250512S0082）。必须含数字且长度>=6。
            is_pure = re.match(r"^\d{6,}(?:S\d{2,})?$", s)
            is_cont = (re.search(r"\d{4,}", s) and len(s) >= 6
                       and re.match(r"^[A-Za-z0-9\-]+$", s))
            if not (is_pure or is_cont):
                continue
            # 跳过与主行编号重复的片段（编号整体折行到下一行时，
            # PDF 可能在主行和折行各放一份相同内容）
            if s in main_no or main_no in s:
                continue
            if not (lo <= x < hi):
                continue
            dist = abs(y - anchor_y)
            if dist > 22:
                continue
            # 若存在其他锚点离它更近，则不属于本行
            if all_anchors:
                nearest = min(abs(y - ay) for ay, seq in all_anchors)
                if nearest < dist - 1:
                    continue
            candidates.append((dist, y, x, s))
        if candidates:
            # 取所有候选，按 y 排序拼接（y 大的在 PDF 上方先读）
            candidates.sort(key=lambda c: (-c[1], c[2]))
            for dist, cy, cx, s in candidates:
                col_chars["filing_no"].append((cx, cy, s))

    # 原始行证据：给 AI 复核时对照用，不受列边界影响
    around = [(y2, x2, t2) for y2, x2, t2 in chars
              if abs(y2 - anchor_y) <= tolerance + 5]
    around.sort(key=lambda p: (-p[0], p[1]))
    row["raw_line"] = "".join(t2 for _, _, t2 in around)

    for field, cc in col_chars.items():
        if field == "filing_no":
            # 编号特殊：折行段按 y 从大到小（PDF 上方先读），同 y 按 x
            text = "".join(t for x, y, t in sorted(cc, key=lambda p: (-p[1], p[0])))
        else:
            # 普通字段：离锚点 y 越近（同一视觉行）越靠前，同行按 x 排序。
            # 折行字符（无论 y 略大或略小）排在主体后面，例：
            # 「源生智医（上海）智能科技有限」+ 折行「公司」
            anchor = anchor_y
            text = "".join(t for x, y, t in sorted(
                cc, key=lambda p: (abs(p[1] - anchor), p[0])))
        row[field] = text.strip()
    return row


NO_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9\-]*-\d{8,}(?:S\d+)?$")


def repair_number_segments(no):
    """修复 PDF 折行造成的备案编号片段乱序。

    坐标解析按 y 从上到下拼接编号字符，而超长编号的数字段常被排到
    主体上方一行，结果拼成「202604130085ZheJiang-AnQiDaMoXing-」
    或「WuShuZhiDiZuo-202607090170Shanghai-ShangHaiShiZheng」。
    片段本身完整，只是顺序颠倒：把数字段移到末尾、其余片段按
    「后段 + 前段」拼回即可得到官方编号。确定性规则，不靠 AI。
    """
    if NO_PATTERN.match(no):
        return no
    parts = re.split(r"(\d{8,}(?:S\d+)?)", no)
    if len(parts) != 3:
        return no
    pre, digits, post = parts
    candidate = (post + pre).strip("-") + "-" + digits
    return candidate if NO_PATTERN.match(candidate) else no


def clean_record(row):
    """清洗字段：去空格、修复折行错位的连字符、归一化日期。"""
    out = {}
    for k, v in row.items():
        out[k] = re.sub(r"\s+", "", v) if isinstance(v, str) else v

    # 折行时备案号末尾的片段被分到日期字段开头，移回去
    date = out.get("filing_date", "")
    if date.startswith("-"):
        out["filing_date"] = date[1:]
        out["filing_no"] = out.get("filing_no", "") + "-"
    # 登记号折行：S0001 的数字段被切到日期开头（如 00042026/9/14）
    m = re.match(r"^(\d{3,6})(\d{4}/\d{1,2}/\d{1,2})$", date)
    if m and "S" in out.get("filing_no", ""):
        out["filing_no"] = out["filing_no"] + m.group(1)
        out["filing_date"] = m.group(2)

    no = out.get("filing_no", "")
    # 编号为「拼音-英文名数字串」时，在数字段前补回第二个连字符
    # 例：Shandong-LangChaoHaiRuoDaMoXing20231109 → ...-20231109
    if no.count("-") == 1:
        m = re.match(r"^([A-Za-z]+-[A-Za-z]+?)(\d{6,})(S\d+)?$", no)
        if m:
            out["filing_no"] = f"{m.group(1)}-{m.group(2)}{m.group(3) or ''}"

    # 编号数字段被归到日期字段开头（如 202312012023/12/22）
    # 前 8~10 位是编号数字，后面是日期
    date = out.get("filing_date", "")
    m = re.match(r"^(\d{8,10})(\d{4}/\d{1,2}/\d{1,2})$", date)
    if m and out.get("filing_no", "").endswith("-"):
        out["filing_no"] = out["filing_no"] + m.group(1)
        date = m.group(2)

    # 日期归一化 2025/9/26 → 2025-09-26
    m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})", date)
    if m:
        out["filing_date"] = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    else:
        out["filing_date"] = date

    # 最后统一重排编号片段（前面几条规则可能把数字段追加到编号末尾）
    out["filing_no"] = repair_number_segments(out.get("filing_no", ""))
    return out


# 章节标题 → 表格类型。顺序不能改：
# 「已备案变更信息」「已登记信息」「手机端侧」「拟人化互动」都比
# 通用的「已备案信息」更具体，必须先命中。
SECTION_TITLE_MARKERS = [
    ("备案变更信息", "change"),
    ("已登记信息", "registration"),
    ("手机端侧", "mobile"),
    ("拟人化互动", "persona"),
    ("已备案信息", "filing"),
]


def page_text(chars):
    return "".join(t for y, x, t in chars)


def detect_section_from_title(chars):
    """由章节标题判定类型；无标题的续页返回 None，保持上一节类型。

    2025-06 起官方把「已登记信息」的表头改成了与备案表完全相同的列名
    （序号/属地/大模型名称/备案单位/备案编号/备案时间），旧版靠
    「登记单位 / 应用/功能名称」判断类型的方式因此失效，会把登记记录
    全部误标成备案。章节标题始终存在且写法稳定，故以标题为准。
    """
    txt = page_text(chars)
    for marker, section in SECTION_TITLE_MARKERS:
        if marker in txt:
            return section
    return None


def detect_section_from_header_text(chars):
    """早期批次（2024-04 ~ 2025-03）没有章节标题，只能靠表头列名判断。"""
    txt = page_text(chars)
    if "变更时间" in txt:
        return "change"
    if any(k in txt for k in ("应用/功能名称", "登记单位", "上线编号", "登记时间")):
        return "registration"
    if "手机端侧" in txt:
        return "mobile"
    if "拟人化" in txt:
        return "persona"
    if any(k in txt for k in ("备案单位", "备案编号", "备案号",
                              "大模型名称", "模型名称", "大模型")):
        return "filing"
    return None


def parse_pdf(path):
    reader = PdfReader(str(path))
    records = []
    current_bounds = None
    seq_x = None
    section = "filing"

    pages_chars = [extract_chars(p) for p in reader.pages]
    # 新版 PDF 有章节标题，一律以标题为准；只有全篇都没有标题的老版
    # PDF 才退回「按表头列名」判断，避免续页表头把类型重置错。
    has_titles = any(detect_section_from_title(c) is not None for c in pages_chars)

    for chars in pages_chars:
        header = find_header(chars)
        sec = detect_section_from_title(chars)
        if sec is None and not has_titles and header:
            sec = detect_section_from_header_text(chars)
        if sec is not None:
            section = sec
        if header:
            current_bounds = col_bounds(header)
            seq_x = header[0][0]
        if not current_bounds or seq_x is None:
            continue
        anchors = find_seq_anchors(chars, seq_x)
        for y, seq in anchors:
            row = extract_row(chars, y, current_bounds, all_anchors=anchors)
            if row.get("model") or row.get("filing_no"):
                row["seq"] = seq
                row["type"] = section
                records.append(clean_record(row))
    return records


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="校验通过后替换 filings.json")
    args = ap.parse_args()

    history = load_json(DATA_DIR / "history.json", [])
    print(f"[coords] 处理 {len(history)} 个批次", flush=True)

    all_records = []
    for item in history:
        key = item["key"]
        path = RAW_DIR / f"filing_{key}.pdf"
        if not path.exists():
            print(f"[coords] 跳过（无 PDF）: {key}", flush=True)
            continue
        records = parse_pdf(path)
        for r in records:
            r["batch"] = key
            r["source"] = item["url"]
        print(f"[coords] {key}: {len(records)} 条", flush=True)
        all_records.extend(records)

    # 去重
    seen = {}
    no_key = 0
    for r in all_records:
        no = r.get("filing_no", "")
        if no and re.search(r"[A-Za-z]", no) and re.search(r"\d{4,}", no):
            key = no
        else:
            no_key += 1
            key = f"__NOKEY__{r.get('batch')}-{r.get('seq')}-{r.get('model')}"
        seen[key] = r
    deduped = sorted(seen.values(), key=lambda x: (x.get("filing_date", ""), x.get("filing_no", "")))

    out = DATA_DIR / "filings_coords.json"
    save_json(out, deduped)
    print(f"[coords] 解析 {len(all_records)} 条，去重后 {len(deduped)} 条（无编号 {no_key}）→ {out.name}", flush=True)

    # 质量报告
    pat = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-\d{6,}")
    ok = sum(1 for r in deduped if pat.match(r.get("filing_no", "")))
    dt = sum(1 for r in deduped if re.match(r"\d{4}-\d{2}-\d{2}", r.get("filing_date", "")))
    print(f"[coords] 备案号合规 {ok}/{len(deduped)} = {ok/len(deduped):.1%}", flush=True)
    print(f"[coords] 日期合规 {dt}/{len(deduped)} = {dt/len(deduped):.1%}", flush=True)

    print("[coords] 样例:", flush=True)
    for r in deduped[:3]:
        print(f"  {r.get('seq')} | {r.get('region')} | {r.get('model')} | "
              f"{r.get('unit')} | {r.get('filing_no')} | {r.get('filing_date')}", flush=True)

    if args.apply:
        save_json(FILINGS_FILE, deduped)
        print(f"[coords] 已替换 {FILINGS_FILE.name}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[coords] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
