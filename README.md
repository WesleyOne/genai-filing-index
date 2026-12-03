# 生成式AI备案数据工具（本地 Excel 流水线版）

备案检索 + 一键跳转第三方平台 + 地方补贴匹配。纯静态站点，零现金支出。

- GitHub 仓库：`WesleyOne/genai-filing-index`
- 在线站点：`https://wesleyone.github.io/genai-filing-index/`
- 本地目录：`ai-filing-tool`（目录名与仓库名不同，不影响使用）

**数据链路已重构**：本地 WorkBuddy 下载附件 → 坐标解析 → AI 对照 PDF 原文复核 → 生成可靠 Excel → 网页数据从 Excel 回读 → 推送 GitHub Pages 自动更新。

## 流程总览

```
网信办汇总页
   │  fetch：下载附件到 raw/attachments/，写 data/manifest.json（含 SHA256）
   ▼
PDF 附件（本地存档）
   │  build：字符坐标解析 + 已确认人工修正 → Excel 草稿 + AI 复核队列
   ▼
Excel 草稿 + data/review_queue.json（含 PDF 原文片段）
   │  AI：逐条对照原文，输出 data/review_fixed.json
   ▼
finalize：规则校验 AI 修正 → Excel 终稿（4 个工作表）
   │  网页数据 data/filings.json 从 Excel 回读，保证同源
   ▼
publish：git commit + push → GitHub Actions 自动部署 Pages
```

## 目录结构

```
.
├── index.html / assets/app.js        静态检索页
├── data/
│   ├── excel/
│   │   ├── 生成式AI备案信息.xlsx      ★ 终稿（提交仓库，可人工下载核对）
│   │   └── 生成式AI备案信息_草稿.xlsx    草稿（gitignore）
│   ├── filings.json                  网页数据（由 Excel 回读生成）
│   ├── manifest.json                 附件清单：URL / SHA256 / 大小 / 下载时间
│   ├── corrections.json              已确认修正知识库（长期沉淀）
│   ├── review_queue.json             AI 复核队列（每次重建，gitignore）
│   ├── review_fixed.json             AI 复核结果（gitignore）
│   ├── state.json                    已处理批次状态
│   ├── history.json                  汇总页全部批次
│   └── subsidies.json                地方补贴（人工维护）
├── raw/attachments/                  原始 PDF 存档（本地保留，gitignore）
├── scripts/
│   ├── workflow.py                   ★ 统一入口
│   ├── fetch.py                      阶段 1：下载
│   ├── build_excel.py                阶段 2：解析 + Excel 草稿
│   ├── excel_io.py                   Excel 读写（数据底座）
│   ├── finalize.py                   阶段 3：合并 AI 修正 + Excel 终稿
│   ├── publish.py                    阶段 4：提交并推送
│   ├── parse_coords.py               PDF 字符坐标解析引擎
│   ├── validate.py                   数据校验
│   └── common.py                     公共配置
├── .github/workflows/deploy.yml      Pages 部署
└── .publish.json                     推送配置（gitignore，可含 token）
```

## 完整一轮操作

```bash
# 阶段 1+2：下载附件、解析、生成 Excel 草稿与 AI 复核队列
python3 scripts/workflow.py run

# 阶段 3a：AI（WorkBuddy）读取 data/review_queue.json，
#         对照每条的 raw_line 和 PDF 原文，生成 data/review_fixed.json

# 阶段 3b：应用修正、生成 Excel 终稿与网页数据、校验
python3 scripts/workflow.py finish

# 只推送（不重跑解析）
python3 scripts/workflow.py publish
```

单独阶段：`fetch | build | finalize | validate | publish | status`。
常用参数：`fetch --dry-run`、`fetch --all`、`publish --dry-run`、`finish --skip-validate`。

## 页面功能

- **两个标签页**：备案检索 / 地方补贴政策（补贴独立成 Tab）
- **属地下拉**：选项从数据动态生成并带记录数；早期 PDF 折行造成的属地残片（如「族自治」「吾尔自」）在展示与筛选时归一化为完整名称
- **分页**：默认每页 10 条，可切 20 / 100 条，支持页码跳转
- **下载 Excel 数据附件**：直接下载仓库内的 Excel 终稿（含复核记录、批次清单、校验报告）
- **备案单位模型数 Top 10**：按当前筛选结果动态统计，点击单位名可直接筛选该单位
- 一键跳转企查查 / 天眼查 / 爱企查 / 启信宝

## Excel 终稿说明

| 工作表 | 内容 |
|---|---|
| 备案数据 | 2201 条，13 列，冻结表头 + 自动筛选；复核过的记录黄色高亮 |
| 复核记录 | 每个被改动字段一行：批次、序号、模型、字段、原值、修正值、依据、来源 |
| 批次清单 | 14 个批次的附件名、大小、SHA256、下载时间、记录数、URL |
| 校验报告 | 生成时间、记录数、修复数、仍存疑数、编号/日期合规率 |

`复核状态` 列：`自动解析` / `已复核` / `AI已修复`。所有人工确认过的修正同时沉淀到 `data/corrections.json`，下次解析自动套用，不会重复修。

## AI 复核规范

队列文件 `data/review_queue.json` 每条包含：

```json
{
  "id": 0,
  "batch": "2024-04", "seq": "2",
  "reasons": ["model括号不配对", "unit括号不配对"],
  "current": {"region": "北京市", "model": "智谱清言（ChatGLM", "...": "..."},
  "raw_line": "公司北京市智谱清言（ChatGLM）Beijing-...",
  "source": "https://www.cac.gov.cn/..."
}
```

AI 输出 `data/review_fixed.json`，只写需要改的字段：

```json
[{"id": 0, "model": "智谱清言（ChatGLM）", "unit": "北京智谱华章科技有限公司", "note": "依据原文"}]
```

不合格的修正会被规则拒绝并告警：属地不在已知省份列表、日期不是合法 `YYYY-MM-DD`、单位名过短或括号不配对、编号缺字母或数字段。`reasons` 只标记真实错位（括号不配对、日期残缺、编号混入日期等），不会把「实验室」「报社」这类合法机构误报为异常。

## 推送到 GitHub Pages

本项目已配置好 `origin` 指向 `https://github.com/WesleyOne/genai-filing-index.git`，`publish` 阶段会直接读取 `git remote get-url origin`，日常无需额外配置。

换仓库或换机器时，二选一：

```bash
# 方式 A：已有 remote（推荐，凭据走系统钥匙串）
git remote add origin https://github.com/<用户>/<仓库>.git

# 方式 B：本地 .publish.json（gitignore，可放带 token 的 HTTPS 地址）
# {"repo": "https://github.com/<用户>/<仓库>.git", "branch": "main"}
```

仓库侧只需做一次：Settings → Pages → Source 选 `GitHub Actions`。`deploy.yml` 监听 `main` 分支的 `data/**` 变更，推送后自动部署。

推送前先 `python3 scripts/workflow.py publish --dry-run` 预览待提交文件。推送动作会提交全部未跟踪变更（含 Excel 终稿与 JSON），提交信息自动带记录数。

**旧云端更新工作流已移除**：云端抓取与 AI 修复与本地流水线会双路写同一份数据，已删除 `.github/workflows/update-data.yml`，只保留部署。

## WorkBuddy 定时任务

已配置本地定时任务，每周一 09:00 自动执行完整链路。任务提示词自包含，无需会话上下文。若某周复核队列非空，任务会输出待修正记录清单，AI 修正后再执行 `finish`。

## 数据质量（2026-12-03 实测）

- 14 个历史批次（2024-04 ~ 2026-10），2201 条，字段完整率 100%
- AI 复核 18 条、修正 36 个字段，规则拒绝 0 个；修复后仍存疑 0 条
- 合法备案号 1510 条无重复；日期格式合规率 100%
- 编号格式合规率 68.6%：官方编号本身格式不统一（部分带 `S` 登记流水号、部分缺连字符），检索与跳转不受影响，严肃用途请回官方源核验

## 已知局限

1. AI 只修被规则标记的边角记录；坐标解析是确定性基线，不依赖模型幻觉。
2. 编号仍非权威源，约三成格式与标准正则不完全匹配。
3. 官方 PDF 排版变过多次（2025-06 加标题、2026 加手机端侧/拟人化章节）。格式大改时先 `fetch --dry-run` + `build` 看记录数是否合理，再决定是否放行。
4. 补贴匹配按备案属地做城市映射，不校验企业实际注册地址，不作代办承诺。
5. 原始 PDF 只存本地不入库，仓库里只有清单和 SHA256；换机器需重新 `fetch`。
