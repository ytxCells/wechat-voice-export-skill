#!/usr/bin/env python3
"""把 convert.py 的 JSON 报告渲染为 Markdown，便于 AI 展示给用户。

用法:
    python3 report.py <报告.json> [--output <报告.md>]

兼容旧版报告（无 duplicate / elapsed_s / error_type 字段）。
"""

import argparse
import json
import os
import sys
from collections import Counter

ERROR_LABELS = {
    "decode": "解码失败",
    "encode": "编码失败",
    "io": "文件读写错误",
    "other": "其他错误",
}


def fmt_seconds(value):
    """把秒数格式化为可读字符串。"""
    if not isinstance(value, (int, float)):
        return None
    if value < 60:
        return f"{value:.1f}s"
    minutes, secs = divmod(value, 60)
    return f"{int(minutes)}m{secs:.0f}s"


def render(data):
    lines = [
        "# 微信语音转换报告",
        "",
        f"- 输出目录：{data.get('out_dir', '未知')}",
        f"- 总计：{data.get('total', 0)} 条",
        f"- 成功：{data.get('ok', 0)} 条",
        f"- 失败：{data.get('failed', 0)} 条",
        f"- 跳过：{data.get('skipped', 0)} 条",
    ]

    duplicate_count = data.get("duplicate", 0)
    if duplicate_count:
        lines.append(f"- 重复：{duplicate_count} 条（内容与已处理项相同，已跳过）")

    elapsed = fmt_seconds(data.get("elapsed_s"))
    if elapsed:
        lines.append(f"- 总耗时：{elapsed}")
    if data.get("workers"):
        lines.append(f"- 并发数：{data['workers']}")
    if data.get("name_rule"):
        lines.append(f"- 命名规则：{data['name_rule']}")
    lines.append("")

    results = data.get("results", {})

    if results.get("ok"):
        lines += ["## 成功", "", "| 文件 | 时长 | 大小 | 耗时 |", "|---|---|---|---|"]
        for item in results["ok"]:
            duration = item.get("duration_ms", 0)
            seconds = duration / 1000 if duration else 0
            size_kb = item.get("size", 0) / 1024
            elapsed = fmt_seconds(item.get("elapsed_s"))
            elapsed_cell = elapsed if elapsed else "-"
            lines.append(
                f"| {item.get('name', '')} | {seconds:.1f}s | {size_kb:.0f} KB | {elapsed_cell} |"
            )
        lines.append("")

    if results.get("duplicate"):
        lines += [
            "## 重复（内容相同，已跳过）", "",
            "| 文件 | 与以下文件重复 |", "|---|---|",
        ]
        for item in results["duplicate"]:
            dup_of = os.path.basename(item.get("duplicate_of", "未知"))
            lines.append(f"| {os.path.basename(item.get('source', ''))} | {dup_of} |")
        lines.append("")

    if results.get("skipped"):
        lines += ["## 跳过（已存在 / 已完成）", ""]
        for item in results["skipped"]:
            reason = item.get("reason", "")
            lines.append(f"- {item.get('source', '')}" + (f" — {reason}" if reason else ""))
        lines.append("")

    if results.get("failed"):
        lines += ["## 失败（原始文件已保留）", "", "| 文件 | 原因 |", "|---|---|"]
        for item in results["failed"]:
            reason = item.get("reason", "").replace("|", "\\|")
            lines.append(f"- {item.get('source', '')}：{reason}")
        lines.append("")

        # 失败原因分类汇总
        counter = Counter(item.get("error_type", "other") for item in results["failed"])
        lines += ["### 失败原因分类", "", "| 类型 | 数量 |", "|---|---|"]
        for err_type, count in counter.most_common():
            lines.append(f"| {ERROR_LABELS.get(err_type, err_type)} | {count} |")
        lines.append("")

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="渲染转换报告为 Markdown")
    parser.add_argument("report", help="convert.py 生成的 JSON 报告")
    parser.add_argument("--output", "-o", help="输出 Markdown 路径（默认 stdout）")
    args = parser.parse_args()

    if not os.path.isfile(args.report):
        print(f"错误：报告文件不存在 {args.report}", file=sys.stderr)
        sys.exit(1)

    with open(args.report, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    content = render(data)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(content)
        print(f"报告已写入 {args.output}")
    else:
        print(content)


if __name__ == "__main__":
    main()
