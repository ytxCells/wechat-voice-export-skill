#!/usr/bin/env python3
"""扫描目录，识别微信 SILK 语音文件，输出 JSON 清单。

用法:
    python3 scan_voices.py <目录> [--output <清单.json>]

识别规则:
    微信/QQ 语音是 SILK v3 编码，文件头为 b'\\x02#!SILK_V3'（微信）
    或 b'#!SILK_V3'（标准），扩展名常见 .amr/.silk/.aud 或无扩展名。
    本脚本按文件头识别，不依赖扩展名。
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

SILK_HEADER_WECHAT = b"\x02#!SILK_V3"
SILK_HEADER_STANDARD = b"#!SILK_V3"
HEADER_LEN = max(len(SILK_HEADER_WECHAT), len(SILK_HEADER_STANDARD))


def is_silk(path):
    """读取文件头判断是否为 SILK v3，返回 (是否, 是否微信格式)。"""
    try:
        with open(path, "rb") as fh:
            head = fh.read(HEADER_LEN)
    except OSError:
        return False, False
    if head.startswith(SILK_HEADER_WECHAT):
        return True, True
    if head.startswith(SILK_HEADER_STANDARD):
        return True, False
    return False, False


def scan(directory):
    """递归扫描目录，返回 SILK 文件清单。"""
    records = []
    skipped = 0
    for root, _dirs, files in os.walk(directory):
        for name in files:
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                continue
            ok, wechat = is_silk(path)
            if not ok:
                skipped += 1
                continue
            stat = os.stat(path)
            records.append({
                "source": os.path.abspath(path),
                "name": name,
                "size": stat.st_size,
                "wechat_header": wechat,
                "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            })
    records.sort(key=lambda r: r["source"])
    return records, skipped


def main():
    parser = argparse.ArgumentParser(description="扫描微信 SILK 语音文件")
    parser.add_argument("directory", help="要扫描的目录")
    parser.add_argument("--output", "-o", help="输出 JSON 清单路径（默认打印到 stdout）")
    args = parser.parse_args()

    if not os.path.isdir(args.directory):
        print(f"错误：目录不存在 {args.directory}", file=sys.stderr)
        sys.exit(1)

    records, skipped = scan(args.directory)
    result = {
        "scanned_dir": os.path.abspath(args.directory),
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "total": len(records),
        "skipped_non_silk": skipped,
        "files": records,
    }
    payload = json.dumps(result, ensure_ascii=False, indent=2)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(payload)
        print(f"已扫描 {len(records)} 条语音，跳过 {skipped} 个非 SILK 文件")
        print(f"清单已写入 {args.output}")
    else:
        print(payload)


if __name__ == "__main__":
    main()
