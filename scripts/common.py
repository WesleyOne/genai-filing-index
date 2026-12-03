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


# ── 官方公告 Excel 的分 sheet 结构 ───────────────────────────────
# 对齐网信办公告附件《生成式人工智能服务已备案和已登记信息》的 5 个工作表。
# 每个 sheet 的前若干列与官方列名一致；末尾追加流水线元数据列，
# 保证 filings.json 仍能从 Excel 回读、两份数据不漂移。
SHEET_DEFS = [
    {
        "type": "filing", "sheet": "已备案信息",
        "title": "生成式人工智能服务已备案信息",
        "columns": [("seq", "序号", 8), ("region", "属地", 16),
                    ("model", "大模型名称", 42), ("unit", "备案单位", 40),
                    ("filing_no", "备案编号", 54), ("filing_date", "备案时间", 14)],
    },
    {
        "type": "mobile", "sheet": "手机端侧备案信息",
        "title": "提供手机端侧生成式人工智能服务已备案信息",
        "columns": [("seq", "序号", 8), ("region", "属地", 16),
                    ("model", "大模型名称", 42), ("unit", "备案单位", 40),
                    ("filing_no", "备案编号", 54), ("filing_date", "备案时间", 14),
                    ("scene", "适用场景", 18)],
    },
    {
        "type": "persona", "sheet": "拟人化互动备案信息",
        "title": "拟人化互动服务场景生成式人工智能服务已备案信息",
        "columns": [("seq", "序号", 8), ("region", "属地", 16),
                    ("model", "大模型名称", 42), ("unit", "备案单位", 40),
                    ("filing_no", "备案编号", 54), ("filing_date", "备案时间", 14),
                    ("scene", "适用场景", 24)],
    },
    {
        "type": "registration", "sheet": "已登记信息",
        "title": "生成式人工智能服务已登记信息",
        "columns": [("seq", "序号", 8), ("region", "属地", 16),
                    ("model", "大模型名称", 42), ("unit", "备案单位", 40),
                    ("filing_no", "备案编号", 54), ("filing_date", "备案时间", 14)],
    },
    {
        "type": "change", "sheet": "备案变更信息",
        "title": "生成式人工智能服务已备案变更信息",
        "columns": [("seq", "序号", 8), ("region", "属地", 16),
                    ("model", "大模型", 42), ("unit", "备案单位", 40),
                    ("filing_no", "备案编号", 54), ("filing_date", "备案时间", 14),
                    ("scene", "适用场景", 18), ("change_date", "变更时间", 14)],
    },
]
TYPE_TO_SHEET = {d["type"]: d["sheet"] for d in SHEET_DEFS}
SHEET_TO_TYPE = {d["sheet"]: d["type"] for d in SHEET_DEFS}
META_COLUMNS = [
    ("batch", "批次", 12), ("source", "来源公告", 62),
    ("review_status", "复核状态", 14), ("review_note", "复核说明", 40),
]
AUX_SHEETS = ("类型统计", "复核记录", "批次清单", "校验报告")

# ── 属地规范化 ──────────────────────────────────────────────────
# PDF 折行会把「广西壮族自治区」切成「族自治」、「新疆维吾尔自治区」
# 切成「吾尔自」。数据层直接修，不再只靠前端补丁。
REGION_CANONICAL = {
    "北京市", "天津市", "上海市", "重庆市",
    "河北省", "山西省", "辽宁省", "吉林省", "黑龙江省", "江苏省",
    "浙江省", "安徽省", "福建省", "江西省", "山东省", "河南省",
    "湖北省", "湖南省", "广东省", "海南省", "四川省", "贵州省",
    "云南省", "陕西省", "甘肃省", "青海省",
    "内蒙古自治区", "广西壮族自治区", "西藏自治区",
    "宁夏回族自治区", "新疆维吾尔自治区",
    "国资委",  # 央企备案在官方公告中属地即写作「国资委」，属合法值
}
REGION_FRAGMENT_FIX = {
    "族自治": "广西壮族自治区",
    "吾尔自": "新疆维吾尔自治区",
    "回族自治区": "宁夏回族自治区",
    "族自治区": "内蒙古自治区",
    "自治区": "",  # 无法判定，交给编号前缀
}
# 备案编号首字母段 → 标准属地（用于残片兜底推断）
REGION_BY_NO_PREFIX = {
    "guangxi": "广西壮族自治区",
    "xinjiang": "新疆维吾尔自治区",
    "ningxia": "宁夏回族自治区",
    "neimenggu": "内蒙古自治区",
    "innermongolia": "内蒙古自治区",
    "xizang": "西藏自治区", "tibet": "西藏自治区",
    "zhongyangqiye": "国资委",
}


def canonical_region(region, filing_no=""):
    """返回 (规范属地, 是否发生修正)。"""
    s = re.sub(r"\s+", "", str(region or ""))
    if s in REGION_CANONICAL:
        return s, False
    if s in REGION_FRAGMENT_FIX and REGION_FRAGMENT_FIX[s]:
        return REGION_FRAGMENT_FIX[s], True
    # 残片无法直接识别时，用备案编号的地区前缀兜底
    prefix = str(filing_no or "").split("-")[0].lower()
    if prefix in REGION_BY_NO_PREFIX:
        return REGION_BY_NO_PREFIX[prefix], True
    return s, False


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
