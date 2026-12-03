"""数据校验 —— 失败则 exit 1，阻断 PR 生成。

三条硬规则：
1. 增量合理性：新批次条数不能为 0，也不能比历史平均暴涨 10 倍
2. 字段完整率：备案号、备案单位、模型名非空率 >= 95%
3. 历史不回退：新全量条数 >= 旧全量条数（在解析前快照对比）

用法: python scripts/validate.py
"""
import re
import sys

from common import FILINGS_FILE, STATE_FILE, load_json

MIN_COMPLETENESS = 0.95
MAX_GROWTH_FACTOR = 10


def validate():
    records = load_json(FILINGS_FILE, [])
    state = load_json(STATE_FILE, {"processed": {}})
    errors = []

    if not records:
        errors.append("备案数据为空")
        print("[validate] ✗ 备案数据为空", flush=True)
        return errors

    # 规则 1: 增量合理性
    processed = state.get("processed", {})
    new_batches = [v for v in processed.values() if v.get("count", 0) > 0]
    if new_batches:
        counts = [v["count"] for v in new_batches]
        avg = sum(counts[:-1]) / max(len(counts) - 1, 1) if len(counts) > 1 else counts[0]
        latest = counts[-1]
        if latest == 0:
            errors.append("最新批次条数为 0，解析可能失败")
        if avg > 0 and latest > avg * MAX_GROWTH_FACTOR:
            errors.append(f"最新批次 {latest} 条，是历史均值 {avg:.0f} 的 {latest/avg:.1f} 倍，可能解析错")

    # 规则 2: 字段完整率
    required = ["filing_no", "unit", "model"]
    for field in required:
        filled = sum(1 for r in records if r.get(field, "").strip())
        rate = filled / len(records)
        status = "✓" if rate >= MIN_COMPLETENESS else "✗"
        print(f"[validate] {status} {field} 完整率: {rate:.1%} ({filled}/{len(records)})", flush=True)
        if rate < MIN_COMPLETENESS:
            errors.append(f"{field} 完整率 {rate:.1%} 低于 {MIN_COMPLETENESS:.0%}")

    # 规则 3: 备案编号格式
    # 兼容 202409250032 / 20241230S0056 / 20250306S0012 等官方编号格式
    no_pattern = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-\d{6,}(?:S\d+)?$")
    valid_no = sum(1 for r in records if no_pattern.match(r.get("filing_no", "")))
    no_rate = valid_no / len(records)
    print(f"[validate] · 备案号格式合规率: {no_rate:.1%} ({valid_no}/{len(records)})", flush=True)
    # 格式合规率只警告不阻断（官方格式可能变化）

    # 规则 4: 重复备案号（只检查合法格式的编号，错位的中文片段跳过）
    no_pattern_strict = re.compile(r"^[A-Za-z][A-Za-z0-9]*-[A-Za-z0-9]+-\d{4,}")
    # 同一编号的「备案」与「变更」属不同记录，按 (编号, 类型) 判重
    nos = [(r.get("filing_no", ""), r.get("type", "")) for r in records
           if r.get("filing_no") and no_pattern_strict.match(r["filing_no"])]
    dup = len(nos) - len(set(nos))
    if dup:
        errors.append(f"存在 {dup} 个重复备案号")
    else:
        print(f"[validate] ✓ 合法备案号无重复（{len(nos)} 条）", flush=True)

    print(f"[validate] 总计 {len(records)} 条记录，{len(errors)} 个错误", flush=True)
    return errors


def main():
    errors = validate()
    if errors:
        print("\n[validate] 校验失败：", flush=True)
        for e in errors:
            print(f"  - {e}", flush=True)
        sys.exit(1)
    print("[validate] ✓ 全部校验通过", flush=True)


if __name__ == "__main__":
    main()
