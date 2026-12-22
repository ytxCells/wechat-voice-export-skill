#!/usr/bin/env python3
"""把 convert.py 的 JSON 报告渲染为 Markdown，便于 AI 展示给用户。

用法:
    python3 report.py <报告.json> [--output <报告.md>]
"""

import argparse
import json
import os
import sys


def render(data):
    lines = [
        "# 微信语音转换报告",
        "",
        f"- 输出目录：{data['out_dir']}",
        f"- 总计：{data['total']} 条",
        f"- 成功：{data['ok']} 条",
        f"- 失败：{data['failed']} 条",
        f"- 跳过：{data['skipped']} 条",
        "",
    ]

    results = data.get("results", {})

    if results.get("ok"):
        lines += ["## 成功", "", "| 文件 | 时长 | 大小 |", "|---|---|---|"]
        for item in results["ok"]:
            duration = item.get("duration_ms", 0)
            seconds = duration / 1000 if duration else 0
            size_kb = item.get("size", 0) / 1024
            lines.append(
                f"| {item['name']} | {seconds:.1f}s | {size_kb:.0f} KB |"
            )
        lines.append("")

    if results.get("skipped"):
        lines += ["## 跳过（已存在）", ""]
        for item in results["skipped"]:
            lines.append(f"- {item['source']}")
        lines.append("")

    if results.get("failed"):
        lines += ["## 失败（原始文件已保留）", "", "| 文件 | 原因 |", "|---|---|"]
        for item in results["failed"]:
            reason = item.get("reason", "").replace("|", "\\|")
            lines.append(f"- {item['source']}：{reason}")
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
