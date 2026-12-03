"""公共配置与工具函数"""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
RAW_DIR = ROOT / "raw"
ATTACH_DIR = RAW_DIR / "attachments"
EXCEL_DIR = DATA_DIR / "excel"
STATE_FILE = DATA_DIR / "state.json"
FILINGS_FILE = DATA_DIR / "filings.json"

# 新流水线（Excel 为中心）
MANIFEST_FILE = DATA_DIR / "manifest.json"
HISTORY_FILE = DATA_DIR / "history.json"
PENDING_FILE = DATA_DIR / "pending.json"
EXCEL_DRAFT_FILE = EXCEL_DIR / "生成式AI备案信息_草稿.xlsx"
EXCEL_FILE = EXCEL_DIR / "生成式AI备案信息.xlsx"
REVIEW_QUEUE_FILE = DATA_DIR / "review_queue.json"
REVIEW_FIXED_FILE = DATA_DIR / "review_fixed.json"
CORRECTIONS_FILE = DATA_DIR / "corrections.json"
PUBLISH_CONFIG_FILE = ROOT / ".publish.json"

# Excel 主表列：(字段名, 中文表头, 列宽)
EXCEL_COLUMNS = [
    ("seq", "序号", 8),
    ("batch", "批次", 12),
    ("type", "类型", 14),
    ("region", "属地", 14),
    ("model", "模型/应用名称", 44),
    ("unit", "备案/登记单位", 40),
    ("filing_no", "备案/登记编号", 54),
    ("filing_date", "备案/登记时间", 16),
    ("scene", "适用场景", 30),
    ("change_date", "变更时间", 16),
    ("source", "来源公告", 62),
    ("review_status", "复核状态", 14),
    ("review_note", "复核说明", 40),
]
JSON_FIELDS = [c[0] for c in EXCEL_COLUMNS if c[0] not in ("review_status", "review_note")]
TYPE_LABELS = {
    "filing": "备案", "registration": "登记", "change": "变更",
    "mobile": "手机端侧", "persona": "拟人化互动",
}

# 网信办汇总公告页 —— 全部历史附件都在这一个页面
SOURCE_URL = "https://www.cac.gov.cn/2024-04/02/c_1713729983803145.htm"

# 附件标题匹配：「生成式人工智能服务已备案和已登记信息（YYYY年M月）」等
# 也兼容「附件N：xxx」前缀
ATTACHMENT_RE = re.compile(
    r"生成式人工智能服务已备案(?:和已登记)?信息[（(](\d{4})年(\d{1,2})月[)）]"
)

# 表头标记（在 PDF layout 文本中出现时切换当前表格类型）
SECTION_MARKERS = [
    ("已备案变更信息", "change"),
    ("已登记信息", "registration"),
    ("已备案信息", "filing"),
]

# 数据行首：序号（纯数字）
ROW_START_RE = re.compile(r"^\s*(\d{1,5})\s+")

# 日期：2026/9/8 或 2026/09/08
DATE_RE = re.compile(r"(\d{4})/(\d{1,2})/(\d{1,2})")


def load_json(path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def normalize_date(text):
    """把 2026/9/8 归一化为 2026-09-08"""
    m = DATE_RE.search(text)
    if not m:
        return ""
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def detect_section(line):
    """根据表格标题行判断当前表格类型。
    兼容新版（有「生成式人工智能服务已备案信息」标题）与旧版
    （只有表头「序号 属地 模型名称 备案单位 ...」）两种 PDF。
    """
    for marker, section in SECTION_MARKERS:
        if marker in line:
            return section
    return None


def detect_section_from_header(line):
    """从表头行判断表格类型（早期批次没有章节标题，只能靠列名）。

    2024-04 ~ 2025-10 的 PDF 没有「已备案信息/已登记信息」标题，
    只有「序号 属地 模型名称 备案单位 备案号 备案时间」这样的表头。
    登记表用「应用/功能名称 / 登记单位 / 上线编号 / 登记时间」。
    """
    if "序号" not in line or "属地" not in line:
        return None
    if "变更时间" in line or "变更" in line and "适用场景" in line:
        return "change"
    if ("应用/功能名称" in line or "登记单位" in line
            or "上线编号" in line or "登记时间" in line):
        return "registration"
    if ("备案单位" in line or "备案编号" in line or "备案号" in line
            or "模型名称" in line or "大模型名称" in line or "大模型" in line):
        return "filing"
    return None


HEADER_COLUMNS = [
    ("序号", "seq"),
    ("属地", "region"),
    ("大模型名称", "model"),
    ("模型名称", "model"),
    ("大模型", "model"),
    ("应用/功能名称", "model"),
    ("备案单位", "unit"),
    ("登记单位", "unit"),
    ("备案编号", "filing_no"),
    ("备案号", "filing_no"),
    ("上线编号", "filing_no"),
    ("登记编号", "filing_no"),
    ("备案时间", "filing_date"),
    ("登记时间", "filing_date"),
    ("适用场景", "scene"),
    ("变更时间", "change_date"),
]


def header_column_positions(line):
    """从表头行提取各列的起始位置，用于折行归列。
    返回 [(位置, 字段名), ...] 按位置排序；值为 -1 的列名不返回。
    """
    positions = []
    for name, key in HEADER_COLUMNS:
        idx = line.find(name)
        if idx >= 0:
            positions.append((idx, key))
    positions.sort()
    return positions


def province_from_region(region):
    """从属地文本提取省份/直辖市关键词，用于补贴匹配"""
    if not region:
        return ""
    text = re.sub(r"\s+", "", region)
    # 直辖市
    for city in ["北京", "上海", "天津", "重庆"]:
        if city in text:
            return city
    # 自治区（取简称）
    for name, short in [
        ("新疆维吾尔", "新疆"), ("广西壮族", "广西"), ("宁夏回族", "宁夏"),
        ("西藏", "西藏"), ("内蒙古", "内蒙古"),
    ]:
        if name in text:
            return short
    # 普通省份：取"省"字前
    m = re.search(r"^([\u4e00-\u9fa5]{2,4})省", text)
    if m:
        return m.group(1)
    return text
