# 生成式AI备案数据工具（本地 Excel 流水线版）

备案检索 + 一键跳转第三方平台 + 地方补贴匹配。纯静态站点，零现金支出。

- GitHub 仓库：`WesleyOne/genai-filing-index`
- 在线站点：`https://wesleyone.github.io/genai-filing-index/`
- 本地目录：`ai-filing-tool`（目录名与仓库名不同，不影响使用）

**数据链路**：本地 WorkBuddy 下载附件 → 坐标解析 → AI 对照 PDF 原文复核 → 生成**按官方 5 类分 sheet** 的可靠 Excel → 网页数据从 Excel 回读 → 推送 GitHub Pages 自动更新。

## 流程总览

```
网信办汇总页
   │  fetch：下载附件到 raw/attachments/，写 data/manifest.json（含 SHA256）
   ▼
PDF 附件（本地存档）
   │  build：字符坐标解析 + 章节类型识别 + 编号片段重排 + 属地归一化
   │         + 已确认修正（corrections.json） → Excel 草稿 + AI 复核队列
   ▼
Excel 草稿 + data/review_queue.json（含 PDF 原文片段）
   │  AI：逐条对照原文，输出 data/review_fixed.json
   ▼
finalize：规则校验 AI 修正 → Excel 终稿（5 张类型表 + 4 张辅助表）
   │  网页数据 data/filings.json 从 5 张类型表回读，保证同源
   ▼
publish：git commit + push → GitHub Actions 自动部署 Pages
```

## 目录结构

```
.
├── index.html / assets/app.js        静态检索页
├── data/
│   ├── excel/
│   │   ├── 生成式AI备案信息.xlsx      ★ 终稿（提交仓库，页面可直接下载）
│   │   └── 生成式AI备案信息_草稿.xlsx    草稿（gitignore）
│   ├── filings.json                  网页数据（由 Excel 回读生成）
│   ├── manifest.json                 附件清单：URL / SHA256 / 大小 / 下载时间
│   ├── corrections.json              已确认修正知识库（含官方 Excel 校准，长期沉淀）
│   ├── review_queue.json             AI 复核队列（每次重建，gitignore）
│   ├── review_fixed.json             AI 复核结果（gitignore）
│   ├── state.json                    已处理批次状态
│   ├── history.json                  汇总页全部批次
│   └── subsidies.json                地方补贴（人工维护：官方原文链接 + 有效期）
├── raw/attachments/                  原始 PDF 存档（本地保留，gitignore）
├── scripts/
│   ├── workflow.py                   ★ 统一入口
│   ├── fetch.py                      阶段 1：下载
│   ├── build_excel.py                阶段 2：解析 + Excel 草稿 + 复核队列
│   ├── excel_io.py                   Excel 分 sheet 读写（数据底座）
│   ├── finalize.py                   阶段 3：合并 AI 修正 + Excel 终稿
│   ├── publish.py                    阶段 4：提交并推送
│   ├── parse_coords.py               PDF 字符坐标解析引擎
│   ├── validate.py                   数据校验
│   └── common.py                     公共配置（含官方 sheet 结构与属地字典）
├── .github/workflows/deploy.yml      Pages 部署
└── .publish.json                     推送配置（gitignore，可含 token）
```

## 完整一轮操作

```bash
# 阶段 1+2：下载附件、解析、生成 Excel 草稿与 AI 复核队列
python3 scripts/workflow.py run

# 阶段 3a：AI（WorkBuddy）读取 data/review_queue.json，
#         对照每条的 raw_line 和 PDF 原文，生成 data/review_fixed.json

# 阶段 3b：应用修正、生成 Excel 终稿与网页数据、校验、推送
python3 scripts/workflow.py finish

# 只推送（不重跑解析）
python3 scripts/workflow.py publish
```

单独阶段：`fetch | build | finalize | validate | publish | status`。
常用参数：`fetch --dry-run`、`fetch --all`、`publish --dry-run`、`finish --skip-validate`。

## 页面功能

- **按类型区分展示**：顶部 6 个类型卡片（全部 / 已备案信息 / 已登记信息 / 手机端侧备案 / 拟人化互动 / 备案变更），显示各类数量与占比，点击即切换下方列表；统计随关键词和属地联动，但不受当前选中类型影响
- **两个标签页**：备案检索 / 地方补贴政策（补贴独立成 Tab）
- **补贴有效期置顶突出**：每张卡片顶部显示有效期截止日、状态徽标（现行有效 / 半年内到期 / 已过期或已截止）、政策期进度条与原文条款依据；Tab 内汇总各类数量，并按到期日由近到远排序
- **官方原文链接**：每条补贴链接到政府官网的**具体政策文件页**（不是门户首页），展示文件全称、文号、发布机构，并附政策解读 / 申报通知等辅助官方页面
- **属地下拉**：选项从数据动态生成并带记录数。属地残片已在**数据层**修复，下拉与筛选均为完整名称
- **分页**：默认每页 10 条，可切 20 / 100 条，支持页码跳转；默认按备案时间倒序
- **下载 Excel 数据附件**：直接下载仓库内 Excel 终稿
- **备案单位模型数 Top 10**：按当前筛选结果动态统计，点击单位名可直接筛选该单位
- 一键跳转企查查 / 天眼查 / 爱企查 / 启信宝

## 补贴政策数据（data/subsidies.json）

人工维护，共 4 条。字段约定：

| 字段 | 含义 |
|---|---|
| `doc_no` / `doc_title` / `issuer` | 政策文号、文件全称、发布机构 |
| `source` / `source_label` | 政府官网**具体政策文件页** URL（禁止填门户首页）与来源说明 |
| `extra_links` | 政策解读、申报通知等辅助官方页面 |
| `valid_from` / `valid_until` | 生效日与失效日 |
| `valid_kind` | `policy` 表示政策有效期；`window` 表示该日期是某批申报窗口截止日，政策本身无固定失效日 |
| `valid_note` | 有效期条款的原文依据或申报窗口说明 |

有效期状态由前端按访问当天日期实时计算，无需手工维护状态字段：剩余 > 180 天为「现行有效」，≤ 180 天为「半年内到期」，已过截止日为「已过期 / 申报窗口已截止」。备案结果里的「可能符合 N 项补贴」只统计未过期政策，已截止的单独提示。

当前 4 条（官方原文核于 2026-12-03）：

| 城市 | 文号 | 有效期 / 申报窗口 |
|---|---|---|
| 广州海珠 | 海人工智能发展规字〔2026〕1号 | 至 2027-03-19 |
| 福州 | 榕政办规〔2026〕7号 | 至 2028-12-31 |
| 珠海 | 珠工信〔2026〕52号 | 至 2027-12-31 |
| 宁波高新区 | 甬高新工〔2025〕53号 | 2026 年第一批申报窗口 11-19 至 11-30，已截止 |

> 新增政策时必须给出可访问的官方文件页 URL，并从原文摘录有效期条款填入 `valid_note`；无明确失效日的填 `valid_kind: window` + 当年申报截止日，同时注明「以当年申报通知为准」。主链接不要退回门户首页。

## Excel 终稿结构（对齐官方公告附件）

前 5 张表与网信办公告《生成式人工智能服务已备案和已登记信息》的 5 个工作表**同名、同列名、同顺序**：

| 工作表 | 类型 | 记录数 | 官方列 |
|---|---|---|---|
| 已备案信息 | filing | 1277 | 序号 / 属地 / 大模型名称 / 备案单位 / 备案编号 / 备案时间 |
| 手机端侧备案信息 | mobile | 10 | 上述 6 列 + 适用场景 |
| 拟人化互动备案信息 | persona | 1 | 上述 6 列 + 适用场景 |
| 已登记信息 | registration | 912 | 同已备案信息 |
| 备案变更信息 | change | 1 | 上述 6 列（模型列名为「大模型」）+ 适用场景 + 变更时间 |

每张表的第 1 行是与官方一致的大标题（含全量批次范围与条数），第 2 行表头，第 3 行起为数据，冻结表头 + 自动筛选。日期按官方写法 `2026/9/8` 展示，回读 JSON 时归一化为 `2026-09-08`。

前 6~8 列之后追加 4 列流水线元数据（批次 / 来源公告 / 复核状态 / 复核说明），用于 JSON 回读与追溯；表头用灰色与官方列区分。被 AI 修订过的记录整行浅黄高亮。

另有 4 张辅助表：

| 工作表 | 内容 |
|---|---|
| 类型统计 | 5 类记录数、占比、与官方 sheet 的对应关系 |
| 复核记录 | 每个被改动字段一行：批次、序号、模型、字段、原值、修正值、依据、来源 |
| 批次清单 | 14 个批次的附件名、大小、SHA256、下载时间、记录数、URL |
| 校验报告 | 生成时间、记录数、修复数、仍存疑数、编号/日期合规率、各工作表条数 |

`filings.json` 严格从这 5 张类型表回读生成，Excel 与网页数据不会漂移。

## 解析规则要点

1. **章节类型识别**：以 PDF 章节标题（`已备案信息` / `已登记信息` / `备案变更信息` / `手机端侧` / `拟人化互动`）判定类型。2025-06 起官方把登记表表头改成与备案表完全相同的列名，靠列名判断会把登记误归为备案；旧版实现因此在 2025-06 之后的批次丢失了登记类型。早期批次无章节标题，才退回按表头列名判断。
2. **编号片段重排**：超长备案编号的数字段常被 PDF 排到主体上方一行，坐标拼接后变成 `202604130085ZheJiang-AnQiDaMoXing-` 这类乱序。`repair_number_segments()` 用确定性规则把数字段移到末尾、其余片段按「后段+前段」拼回，全库修复 530 条，无需 AI。
3. **属地归一化**：`族自治 → 广西壮族自治区`、`吾尔自 → 新疆维吾尔自治区` 等折行残片在 `build` 阶段直接改写，并写入复核记录；无法直接识别时用备案编号的地区前缀兜底。`国资委` 是官方对央企备案的合法属地写法，予以保留。
4. **官方 Excel 校准**：`data/corrections.json` 中 25 条记录（33 个字段）依据官方 2026 年 10 月公告附件 Excel 逐字段校准，主要修复英文模型名空格丢失（`WX CareerGPS`）、编号末位缺字、单位折行等坐标解析无法还原的细节。每次重跑自动套用。

## AI 复核规范

队列文件 `data/review_queue.json` 每条包含：

```json
{
  "id": 0,
  "batch": "2024-04", "seq": "2", "type": "filing",
  "reasons": ["model括号不配对", "unit括号不配对"],
  "current": {"region": "北京市", "model": "智谱清言（ChatGLM", "...": "..."},
  "raw_line": "公司北京市智谱清言（ChatGLM）Beijing-...",
  "source": "https://www.cac.gov.cn/..."
}
```

队列按 **Excel 草稿回读顺序**生成，与 `finalize` 阶段筛出的待复核记录严格同序，`review_fixed.json` 的 `id` 不会错配。AI 输出只写需要改的字段：

```json
[{"id": 0, "model": "智谱清言（ChatGLM）", "unit": "北京智谱华章科技有限公司", "note": "依据原文"}]
```

不合格的修正会被规则拒绝并告警：属地不是标准行政区名称、日期不是合法 `YYYY-MM-DD`、单位名过短或括号不配对、编号缺字母或数字段。`reasons` 只标记真实错位（括号不配对、日期残缺、编号混入日期、属地非标准名），不会把「实验室」「报社」这类合法机构误报为异常。

## 推送到 GitHub Pages

本项目已配置好 `origin` 指向 `https://github.com/WesleyOne/genai-filing-index.git`，`publish` 阶段会直接读取 `git remote get-url origin`，日常无需额外配置。

换仓库或换机器时，二选一：

```bash
# 方式 A：已有 remote（推荐，凭据走系统钥匙串）
git remote add origin https://github.com/<用户>/<仓库>.git

# 方式 B：本地 .publish.json（gitignore，可放带 token 的 HTTPS 地址）
# {"repo": "https://github.com/<用户>/<仓库>.git", "branch": "main"}
```

仓库侧只需做一次：Settings → Pages → Source 选 `GitHub Actions`。`deploy.yml` 监听 `main` 分支变更，推送后自动部署。

推送前先 `python3 scripts/workflow.py publish --dry-run` 预览待提交文件。

**旧云端更新工作流已移除**：云端抓取与 AI 修复与本地流水线会双路写同一份数据，已删除 `.github/workflows/update-data.yml`，只保留部署。

## WorkBuddy 定时任务

已配置本地定时任务，每周一 09:00 自动执行完整链路。任务提示词自包含，无需会话上下文。

## 数据质量（2026-12-03 实测）

- 14 个历史批次（2024-04 ~ 2026-10），2201 条，字段完整率 100%
- 类型分布：备案 1277 / 登记 912 / 手机端侧 10 / 拟人化互动 1 / 变更 1
- AI 复核 8 条、修正 15 个字段，规则拒绝 0 个；修复后仍存疑 0 条
- 属地 32 种取值全部为标准行政区名称（含官方合法的「国资委」16 条），无残片
- 编号格式合规率 **99.5%**（2190/2201），日期合规率 100%，合法备案号无重复
- **黄金校验**：以官方《生成式人工智能服务已备案和已登记信息（2026年10月）》Excel 为基准，2026-10 批次 358 条按 (类型, 序号) 逐字段比对属地/模型/单位/编号/日期，**差异 0**

## 已知局限

1. 坐标解析是确定性基线，AI 只修被规则标记的边角记录，不依赖模型幻觉。
2. 仍有 11 条编号因中文字符混入、片段缺失等原因不完全匹配标准正则；严肃用途请回官方源核验。
3. 英文模型名中的空格在字符坐标提取阶段会丢失（`WX CareerGPS → WXCareerGPS`），已用官方 Excel 校准 2026-10 批次；其他批次若遇到同类情况需人工补 `corrections.json`。
4. 官方 PDF 排版变过多次（2025-06 加章节标题、2026 加手机端侧/拟人化章节）。格式大改时先 `fetch --dry-run` + `build` 看记录数与类型分布是否合理，再决定是否放行。
5. 补贴匹配按备案属地做城市映射，不校验企业实际注册地址，不作代办承诺；有效期与申报窗口以各地官方原文及当年申报通知为准，页面状态仅作提示。
6. 原始 PDF 只存本地不入库，仓库里只有清单和 SHA256；换机器需重新 `fetch`。
