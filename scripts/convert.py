#!/usr/bin/env python3
"""批量把微信 SILK 语音转为 MP3。

依赖: pip install pilk lameenc
    - pilk:     SILK v3 -> PCM (s16le)，原生支持微信 \\x02 头
    - lameenc:  PCM -> MP3，macOS 有预编译 wheel，无需 ffmpeg

用法:
    python3 convert.py --manifest <清单.json> --out <输出目录> [选项]
    python3 convert.py --input <文件或目录> --out <输出目录> [选项]

选项:
    --bitrate 128      MP3 比特率，默认 128
    --sample-rate 24000 PCM 采样率，默认 24000（微信语音标准）
    --overwrite        覆盖已存在的目标文件（默认跳过，保证幂等）
    --name date|orig   命名规则：date=日期_序号（默认），orig=保留原文件名
"""

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime

try:
    import pilk
    import lameenc
except ImportError as exc:
    print(
        f"依赖缺失：{exc}\n请先安装：python3 -m pip install pilk lameenc",
        file=sys.stderr,
    )
    sys.exit(2)


def decode_silk_to_pcm(silk_path, pcm_path, sample_rate):
    """用 pilk 解码 SILK 到 PCM，按 PCM 字节数精确计算时长（毫秒）。

    pilk.decode 的返回值单位是秒且对短语音不精确，故不用它；
    PCM 为 s16le 单声道，时长 = 字节数 / 2 / sample_rate。
    """
    pilk.decode(silk_path, pcm_path)
    pcm_size = os.path.getsize(pcm_path)
    return int(pcm_size / 2 / sample_rate * 1000)


def encode_pcm_to_mp3(pcm_path, mp3_path, bitrate, sample_rate):
    """用 lameenc 把 s16le PCM 编码为 MP3。"""
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(bitrate)
    encoder.set_in_sample_rate(sample_rate)
    encoder.set_channels(1)
    encoder.set_quality(2)
    encoder.silence()

    chunks = []
    with open(pcm_path, "rb") as fh:
        while True:
            data = fh.read(1152 * 2 * 16)  # 一帧约 1152 样本 * 2 字节 * 16
            if not data:
                break
            chunks.append(encoder.encode(data))
    tail = encoder.flush()
    if tail:
        chunks.append(tail)

    with open(mp3_path, "wb") as fh:
        for chunk in chunks:
            if chunk:
                fh.write(chunk)


def file_hash(path):
    """计算文件 MD5，用于去重报告。"""
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(65536), b""):
            h.update(block)
    return h.hexdigest()


def target_name(record, index, rule):
    """生成输出文件名。"""
    if rule == "orig":
        base = os.path.splitext(record["name"])[0]
        return f"{base}.mp3"
    # date 规则：从 mtime 取日期 + 三位序号
    try:
        dt = datetime.fromisoformat(record.get("mtime", ""))
        date_part = dt.strftime("%Y%m%d_%H%M%S")
    except (ValueError, TypeError):
        date_part = "unknown"
    return f"{date_part}_{index:03d}.mp3"


def convert_one(record, out_dir, bitrate, sample_rate, overwrite, rule, index):
    """转换单条，返回 (状态, 结果字典)。"""
    src = record["source"]
    name = target_name(record, index, rule)
    dst = os.path.join(out_dir, name)

    if not overwrite and os.path.exists(dst):
        return "skipped", {"source": src, "target": dst, "reason": "目标已存在"}

    tmp_pcm = dst + ".pcm.tmp"
    try:
        duration = decode_silk_to_pcm(src, tmp_pcm, sample_rate)
        encode_pcm_to_mp3(tmp_pcm, dst, bitrate, sample_rate)
        return "ok", {
            "source": src,
            "target": dst,
            "name": name,
            "duration_ms": duration,
            "size": os.path.getsize(dst),
            "md5": file_hash(src),
        }
    except Exception as exc:  # noqa: BLE001 - 单条失败不应中断批量
        # 失败兜底：清理半成品，保留原始文件不动
        for path in (tmp_pcm, dst):
            if os.path.exists(path):
                os.remove(path)
        return "failed", {
            "source": src,
            "target": dst,
            "reason": f"{type(exc).__name__}: {exc}",
        }
    finally:
        if os.path.exists(tmp_pcm):
            os.remove(tmp_pcm)


def load_records(args):
    """从清单或输入路径构建记录列表。"""
    if args.manifest:
        with open(args.manifest, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data["files"]

    records = []
    targets = [args.input] if os.path.isfile(args.input) else [
        os.path.join(r, f)
        for r, _d, files in os.walk(args.input)
        for f in files
    ]
    for path in targets:
        with open(path, "rb") as fh:
            head = fh.read(10)
        if not (head.startswith(b"\x02#!SILK_V3") or head.startswith(b"#!SILK_V3")):
            continue
        stat = os.stat(path)
        records.append({
            "source": os.path.abspath(path),
            "name": os.path.basename(path),
            "size": stat.st_size,
            "mtime": datetime.fromtimestamp(stat.st_mtime).isoformat(),
        })
    return records


def main():
    parser = argparse.ArgumentParser(description="微信 SILK 语音批量转 MP3")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--manifest", help="scan_voices.py 生成的 JSON 清单")
    group.add_argument("--input", help="单个语音文件或目录")
    parser.add_argument("--out", required=True, help="输出目录")
    parser.add_argument("--bitrate", type=int, default=128)
    parser.add_argument("--sample-rate", type=int, default=24000)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--name", choices=["date", "orig"], default="date")
    parser.add_argument("--report", help="转换结果 JSON 报告路径")
    args = parser.parse_args()

    os.makedirs(args.out, exist_ok=True)
    records = load_records(args)
    if not records:
        print("未发现可转换的 SILK 语音文件", file=sys.stderr)
        sys.exit(1)

    results = {"ok": [], "failed": [], "skipped": []}
    total = len(records)
    for i, record in enumerate(records, 1):
        status, item = convert_one(
            record, args.out, args.bitrate, args.sample_rate,
            args.overwrite, args.name, i,
        )
        results[status].append(item)
        print(f"[{i}/{total}] {status}: {record['source']}")

    summary = {
        "total": total,
        "ok": len(results["ok"]),
        "failed": len(results["failed"]),
        "skipped": len(results["skipped"]),
        "out_dir": os.path.abspath(args.out),
        "results": results,
    }
    payload = json.dumps(summary, ensure_ascii=False, indent=2)
    if args.report:
        with open(args.report, "w", encoding="utf-8") as fh:
            fh.write(payload)
    print(f"\n完成：成功 {summary['ok']}，失败 {summary['failed']}，跳过 {summary['skipped']}")
    if args.report:
        print(f"报告：{args.report}")


if __name__ == "__main__":
    main()
