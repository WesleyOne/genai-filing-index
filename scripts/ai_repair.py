"""AI 修复层：用大模型修复 PDF 折行导致的字段错位。

设计原则（重要）：
1. 默认关闭 —— 必须显式设置 AI_REPAIR_ENABLED=1 才运行
2. 不覆盖原数据 —— 修复建议写入 data/ai_repairs.json，人工审核后再决定是否合并
3. 只修可疑记录 —— 只处理备案号格式不合规的记录，不碰已正确的数据
4. 提供原始行 —— 把 PDF 原始文本喂给模型，让它按语义重新切分字段
5. 禁止编造 —— prompt 明确要求：原文没有的信息留空，不确定就标记 low_confidence

用法:
    # 本地测试（需要 GITHUB_TOKEN，或用 --provider deepseek）
    export GITHUB_TOKEN=ghp_xxx
    export AI_REPAIR_ENABLED=1
    python scripts/ai_repair.py --limit 50

    # workflow 里由 GITHUB_TOKEN 自动提供
    python scripts/ai_repair.py --limit 200

输出: data/ai_repairs.json —— [{batch, seq, raw_line, original, repaired, confidence}, ...]
"""
import argparse
import json
import os
import re
import sys
import time

import requests

from common import DATA_DIR, FILINGS_FILE, load_json, save_json

# 备案号合规格式：拼音前缀-名称-数字串（如 ZheJiang-AnQiDaMoXing-202604130085）
FILING_NO_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-\d{6,}")
# 登记号带 S 后缀（如 Beijing-BianYing-20240428S0001）
REG_NO_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-\d{6,}S\d{3,}")

SYSTEM_PROMPT = """你是中国政府公开数据的整理助手。任务是把 PDF 表格中因排版折行而错位的字段重新归位。

背景：网信办公告的 PDF 表格有 6 列，列顺序固定为：
序号 | 属地 | 模型名称 | 备案单位 | 备案编号 | 备案时间

由于 PDF 排版，某些单元格内容会折行或与相邻列挤在一行（中间只有 1 个空格），
导致自动解析时字段错位。我会给你【原始行文本】和【当前解析结果】，请重新归位。

严格规则：
1. 属地：必须是「XX省」「XX市」「XX自治区」等行政区划名称。
2. 模型名称：产品/模型名，通常是中文或中英混合，不含公司后缀（有限公司等）。
3. 备案单位：公司或机构全称，通常含「有限公司」「股份有限公司」「研究院」「大学」等。
4. 备案编号：格式严格为「拼音-英文名称-数字串」，例如 Beijing-WenXinYiYan-20230821、
   ZheJiang-AnQiDaMoXing-202604130085。登记号末尾带 S0001 这样的序号。
5. 备案时间：格式 YYYY-MM-DD。
6. 【极其重要】原文中出现的信息才能填，绝对不要编造、猜测或补全不存在的字段。
   如果某个字段在原文中确实无法辨认，填空字符串 ""。
7. 只输出 JSON 对象，不要任何解释文字、不要 markdown 代码块。

输出格式（严格 JSON）:
{"region":"...","model":"...","unit":"...","filing_no":"...","filing_date":"YYYY-MM-DD","confidence":"high|medium|low"}

confidence 的含义：
- high: 所有字段都能从原文清晰辨认
- medium: 大部分字段可辨认，个别字段有疑问
- low: 原文信息严重错位，无法可靠归位（此时字段尽量填空，不要猜）
"""


def is_suspicious(record):
    """判断记录是否需要 AI 修复：备案号格式不合规。"""
    no = record.get("filing_no", "")
    if not no:
        return True
    if FILING_NO_RE.match(no) or REG_NO_RE.match(no):
        return False
    # 合法但带空格的编号也算可疑（会被清理）
    return True


def build_user_prompt(record):
    raw = record.get("raw_line", "")
    current = {k: record.get(k, "") for k in
               ("seq", "region", "model", "unit", "filing_no", "filing_date")}
    return (
        f"【原始行文本】\n{raw}\n\n"
        f"【当前解析结果（有错位）】\n{json.dumps(current, ensure_ascii=False)}\n\n"
        f"请重新归位，只输出 JSON："
    )


def call_github_models(prompt, token, model="openai/gpt-4.1-mini"):
    """调用 GitHub Models 免费推理端点。"""
    resp = requests.post(
        "https://models.github.ai/inference/chat/completions",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "max_tokens": 500,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def call_deepseek(prompt, api_key, model="deepseek-chat"):
    """调用 DeepSeek API（备选，国内直连更稳）。"""
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0,
            "max_tokens": 500,
            "response_format": {"type": "json_object"},
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def parse_model_json(text):
    """从模型输出中提取 JSON，容错处理 markdown 代码块。"""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            return None
        try:
            obj = json.loads(m.group())
        except json.JSONDecodeError:
            return None
    if not isinstance(obj, dict):
        return None
    return obj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=100,
                    help="本次最多修复多少条（默认 100，控制免费额度消耗）")
    ap.add_argument("--provider", choices=["github", "deepseek"], default="github")
    ap.add_argument("--model", default=None, help="覆盖模型名")
    ap.add_argument("--force", action="store_true",
                    help="即使 AI_REPAIR_ENABLED 未设置也运行")
    args = ap.parse_args()

    # 默认关闭：必须显式开启
    if os.environ.get("AI_REPAIR_ENABLED") != "1" and not args.force:
        print("[ai-repair] AI 修复默认关闭。设置 AI_REPAIR_ENABLED=1 启用，"
              "或用 --force 强制运行。", flush=True)
        return

    # 获取 token
    if args.provider == "github":
        token = os.environ.get("GITHUB_TOKEN")
        if not token:
            print("[ai-repair] ERROR: 缺少 GITHUB_TOKEN 环境变量", file=sys.stderr, flush=True)
            sys.exit(1)
        model = args.model or "openai/gpt-4.1-mini"
        call = lambda p: call_github_models(p, token, model)
    else:
        key = os.environ.get("DEEPSEEK_API_KEY")
        if not key:
            print("[ai-repair] ERROR: 缺少 DEEPSEEK_API_KEY 环境变量", file=sys.stderr, flush=True)
            sys.exit(1)
        model = args.model or "deepseek-chat"
        call = lambda p: call_deepseek(p, key, model)

    records = load_json(FILINGS_FILE, [])
    suspicious = [r for r in records if is_suspicious(r) and r.get("raw_line")]
    print(f"[ai-repair] 总记录 {len(records)}，可疑 {len(suspicious)} 条", flush=True)

    targets = suspicious[:args.limit]
    repairs = []
    high_conf = 0
    medium_conf = 0
    low_conf = 0

    for i, r in enumerate(targets, 1):
        prompt = build_user_prompt(r)
        try:
            raw_response = call(prompt)
            parsed = parse_model_json(raw_response)
            if not parsed:
                print(f"[ai-repair] #{i} 输出解析失败: {raw_response[:80]}", flush=True)
                continue

            confidence = parsed.get("confidence", "low")
            if confidence == "high":
                high_conf += 1
            elif confidence == "medium":
                medium_conf += 1
            else:
                low_conf += 1

            repairs.append({
                "batch": r.get("batch", ""),
                "seq": r.get("seq", ""),
                "raw_line": r.get("raw_line", ""),
                "original": {k: r.get(k, "") for k in
                             ("region", "model", "unit", "filing_no", "filing_date")},
                "repaired": {k: parsed.get(k, "") for k in
                             ("region", "model", "unit", "filing_no", "filing_date")},
                "confidence": confidence,
                "model": model,
            })
        except Exception as e:
            print(f"[ai-repair] #{i} 调用失败: {e}", flush=True)
            # 429 限流时稍作等待
            if "429" in str(e):
                time.sleep(5)
            continue

        if i % 10 == 0:
            print(f"[ai-repair] 进度 {i}/{len(targets)}", flush=True)

    out = DATA_DIR / "ai_repairs.json"
    save_json(out, repairs)
    print(f"[ai-repair] 修复建议 {len(repairs)} 条 → {out.name}", flush=True)
    print(f"[ai-repair] 置信度: high={high_conf} medium={medium_conf} low={low_conf}", flush=True)
    print(f"REPAIR_COUNT={len(repairs)}", flush=True)
    print("[ai-repair] 注意：修复建议未自动合并，请人工审核后再决定是否应用。", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[ai-repair] ERROR: {e}", file=sys.stderr, flush=True)
        sys.exit(1)
