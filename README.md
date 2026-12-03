# 生成式AI备案数据工具

备案检索 + 一键跳转第三方平台 + 地方补贴匹配。纯静态站点，零现金支出。

## 项目结构

```
.
├── index.html                      # 前端页面
├── assets/app.js                   # 检索、跳转、补贴匹配逻辑
├── data/
│   ├── filings.json                # 备案数据（2201 条，已修复）
│   ├── subsidies.json              # 补贴政策（人工维护）
│   ├── state.json                  # 已处理附件清单（自动生成）
│   ├── history.json                # 全部历史批次清单（14 批）
│   ├── pending.json                # 待处理附件（自动生成，可忽略）
│   ├── filings_coords.json         # 坐标解析中间产物（gitignore）
│   ├── ai_queue.json               # AI 待修队列（gitignore）
│   └── ai_queue_fixed.json         # AI 修复结果（gitignore）
├── raw/                            # 原始 PDF 附件存档（gitignore）
├── scripts/
│   ├── common.py                   # 公共配置 + 表头识别
│   ├── detect.py                   # 检测新附件（--all 全量回补）
│   ├── parse_coords.py             # ★ 坐标解析主力（确定性，修复折行错位）
│   ├── local_pipeline.py           # ★ 本地流水线（parse/export/apply）
│   ├── parse.py                    # 备用：文本切分解析器
│   ├── validate.py                 # 数据校验
│   ├── ai_repair.py                # 备用：API 版 AI 修复（默认关闭）
│   └── apply_repairs.py            # 备用：应用 API 版修复建议
├── .github/workflows/
│   ├── update-data.yml             # 每周自动更新 + 生成 PR
│   └── deploy.yml                  # 部署静态站
└── requirements.txt
```

## 本地运行

```bash
pip install -r requirements.txt
python3 -m http.server 8000
# 浏览器打开 http://localhost:8000
```

## 数据更新：本地 AI 流水线（推荐主力方案）

**核心思路**：PDF 字符坐标解析是确定性的（不靠猜、不花钱），只在极少数边角记录上用 AI 兜底。在 WorkBuddy 本地执行，不受 GitHub Actions 的 token 和 8K token 限制。

```bash
# 阶段 1：下载 PDF + 坐标解析全部批次 → data/filings_coords.json
python3 scripts/detect.py --all              # 列出全部历史批次 → data/history.json
python3 scripts/local_pipeline.py parse      # 坐标解析（约 2201 条）

# 阶段 2：导出仍异常的记录 → data/ai_queue.json（通常 <1%）
python3 scripts/local_pipeline.py export

# 阶段 3：让 AI 读取 ai_queue.json，生成 data/ai_queue_fixed.json（同 id 对应）
#         然后在 WorkBuddy 里说"应用修复"，或手动：
python3 scripts/local_pipeline.py apply      # 合并修复 → data/filings.json（自动备份）

# 校验
python3 scripts/validate.py
```

**为什么坐标解析比空格切分准**：PDF 每个字有精确 x 坐标，同一列字符 x 落在固定区间。
以前靠空格猜列，「星智X-intelligence 大模型」这种列内单空格会错；
坐标解析能准确分开模型名(x≈117-136)、单位(x≈199-235)、编号(x≈345)、日期(x≈487)。

## 备用：GitHub Actions 云端更新 + API 版 AI 修复

如果不想本地跑，workflow 每周一自动抓取新批次并生成 PR。AI 修复层默认关闭：

```bash
# 在仓库 Variables 设 AI_REPAIR_ENABLED=1 启用（用内置 GITHUB_TOKEN，零成本）
# 或本地手动调 API：
export GITHUB_TOKEN=ghp_xxx                  # 或 export DEEPSEEK_API_KEY=sk-xxx
export AI_REPAIR_ENABLED=1
python3 scripts/ai_repair.py --limit 100     # 生成修复建议 → data/ai_repairs.json
python3 scripts/apply_repairs.py --dry-run   # 预览将应用哪些修复
python3 scripts/apply_repairs.py             # 应用 high 置信度修复（自动备份原数据）
```

## 部署到 GitHub（完整步骤）

### 1. 创建仓库

在 GitHub 新建一个**私有仓库**（Public 也行，但私有可避免 60 天无活动禁用 cron）。
把本项目所有文件推上去。

### 2. 开启 Pages

仓库 → Settings → Pages → Source 选 `GitHub Actions`。

### 3. 配置 Secrets 和 Variables

仓库 → Settings → Secrets and variables → Actions：

**Secrets（New repository secret）**

| Secret | 说明 | 必填 |
|---|---|---|
| `REVIEWER_GITHUB_USERNAME` | 你的 GitHub 用户名，用于 PR 审核通知 | 建议 |
| `SCT_KEY` | Server 酱 SendKey，用于微信通知（sct.ftqq.com 获取） | 建议 |
| `CLOUDFLARE_API_TOKEN` | Cloudflare API Token（可选部署目标） | 可选 |
| `CLOUDFLARE_ACCOUNT_ID` | Cloudflare Account ID | 可选 |

**Variables（Variables 标签页，New repository variable）** —— AI 修复层开关：

| Variable | 值 | 说明 |
|---|---|---|
| `AI_REPAIR_ENABLED` | `1` 或不设置 | 设为 `1` 才启用 AI 修复；不设置则完全跳过（默认） |
| `AI_REPAIR_LIMIT` | `100` | 每次修复条数上限，控制免费额度消耗 |

AI 修复用的是 workflow 内置的 `GITHUB_TOKEN`（已配 `models: read` 权限），**不需要额外 API key，零成本**。免费额度约 15 次/分钟、150 次/天。

### 4. 开启邮件通知

GitHub 头像 → Settings → Notifications → 勾选 Email + Pull requests 下的 Review requested。
因为 workflow 会设你为 reviewer，新 PR 会给你发邮件。

### 5. 验证

在 Actions 页手动点 "Run workflow" 触发 `更新备案数据`，确认流程跑通、PR 生成、收到通知。审核 diff 后合并，站点会自动部署。

## 工作流程

```
每周一 02:00 UTC
  → detect.py 抓网信办汇总页，对比 state.json 找出新附件
  → parse.py 下载 PDF 并解析（pypdf layout 模式，兼容新旧两种表头格式）
  → validate.py 校验（完整率 95%、增量合理性、重复检查）
  → [可选] ai_repair.py 用 GitHub Models 修复折行错位字段
           → 输出 data/ai_repairs.json（不覆盖主数据）
  → 生成 PR，请求你审核（邮件 + 微信通知），PR 描述标注 AI 修复条数
  → 你扫 diff 确认 → 如需应用修复，本地跑 apply_repairs.py → 合并
  → deploy.yml 自动部署到 GitHub Pages
```

## 数据源

- 备案数据：[网信办汇总公告页](https://www.cac.gov.cn/2024-04/02/c_1713729983803145.htm)，全部历史附件挂在同一页面，命名规律固定。
- 补贴政策：地方工信局/网信办公示，人工维护 `data/subsidies.json`。

## 数据覆盖

已内置网信办汇总页全部 **14 个历史批次**（2024年4月 ~ 2026年10月），去重后 **2200 条**记录。批次分配：

| 时期 | 批次 | PDF 格式特点 |
|---|---|---|
| 2024-04 ~ 2025-10 | 7 批 | 无章节标题，靠表头列名区分备案/登记 |
| 2025-06 ~ 2026-10 | 7 批 | 有「已备案信息/已登记信息」标题，2026 起新增「手机端侧」「拟人化互动」章节 |

## 已知局限（如实标注）

1. **解析精度已大幅提升**：改用字符坐标解析后，字段完整率 100%，**模型名/单位错误从大量降到接近 0**，日期格式正确率 98%，编号格式合规率 84%。剩余约 0.1% 的极边角记录由 AI 兜底修复。
2. **AI 只做兜底**：坐标解析是确定性的（不花钱、不幻觉），只有极少数编号跨 3 行以上的记录需要 AI。AI 修复结果单独存放、需审核后应用，绝不覆盖主数据的确定性部分。
3. **编号仍非权威源**：约 16% 的编号格式与标准正则不完全匹配（多为编号分段顺序或罕见格式）。检索和跳转不受影响，但严肃用途请回官方源核验。
4. **记录数可能略少**：跨页折行合并会丢失个别记录。校验脚本会检测异常波动，但不会补全。
5. **人工审核不可省**：官方 PDF 排版历史上变过（2025-06 加标题、2026 加新章节）。格式一换，解析器可能"成功解析出错数据"。所以流程终点是生成 PR，不是直接上线。
6. **补贴匹配是"可能符合"**：按备案属地文本做城市映射，不校验企业实际注册地址，不做代办承诺。
7. **GitHub cron 可能延迟或漏跑**：官方承认高负载时会延迟。对本场景（每周查一次）影响有限，但如发现长期不更新，手动 Run workflow 即可。

## 字段说明（filings.json）

| 字段 | 说明 |
|---|---|
| `seq` | 公告中的序号 |
| `region` | 属地（省/市/自治区） |
| `model` | 大模型名称 |
| `unit` | 备案单位（企业名，用于跳转搜索） |
| `filing_no` | 备案编号（可能不完整，见局限 1） |
| `filing_date` | 备案时间（YYYY-MM-DD） |
| `type` | `filing` 备案 / `registration` 登记 / `mobile` 手机端侧 / `persona` 拟人化互动 / `change` 变更 |
| `batch` | 来源批次（YYYY-MM） |
| `source` | 公告附件 URL |
| `raw_line` | PDF 原始行文本（供 AI 修复回溯，前端不展示） |
| `ai_repaired_from` | 应用 AI 修复前的原值（仅修复过的记录有） |
| `ai_repair_confidence` | AI 修复置信度（high/medium/low） |
